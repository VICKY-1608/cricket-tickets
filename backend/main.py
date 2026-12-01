"""Cricket ticket booking API (FastAPI + Neon Postgres + Neon Auth).

Run from the project folder:
    .venv\\Scripts\\python -m uvicorn main:app --app-dir backend --port 8000

Serves the API under /api and the website from ../public.

Every network round trip to Neon costs time (hundreds of ms if the database
region is far away), so each endpoint is written to use as few as possible:
related reads are sent together in a pipeline, and multi-table writes are single
SQL statements (atomic on their own, no BEGIN/COMMIT round trips).
"""
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ON_VERCEL = bool(os.environ.get("VERCEL"))

load_dotenv(ROOT / ".env")  # local only; on Vercel, env vars come from project settings

REQUIRED_SETTINGS = ("DATABASE_URL", "NEON_AUTH_URL")
MISSING_SETTINGS = [name for name in REQUIRED_SETTINGS if not os.environ.get(name)]

import psycopg  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

# Normal package imports on Vercel (backend.main, so Vercel bundles these
# files); plain imports when run locally with `uvicorn main:app --app-dir backend`.
try:
    from . import auth, db
except ImportError:
    import auth  # type: ignore[no-redef]
    import db  # type: ignore[no-redef]

pool = db.pool
log = logging.getLogger("tickets")

MAX_SEATS_PER_BOOKING = 6
STADIUM = {"name": "Riverside Cricket Ground", "city": "Your City"}
ROW_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SEAT_RE = re.compile(r"^([a-z0-9_]+)-([A-Z])(\d{1,3})$")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if MISSING_SETTINGS:
        log.error("Missing settings: %s", ", ".join(MISSING_SETTINGS))
        yield
        return
    pool.open(wait=False)
    try:
        db.init_db()
    except Exception:
        # Don't crash the whole server: requests will return a clear
        # "cannot reach the database" error instead, and logs show the cause.
        log.exception("Database setup failed")
    auth.warm_up()
    yield
    pool.close()


app = FastAPI(title="Cricket Tickets API", lifespan=lifespan)


@app.middleware("http")
async def require_settings(request: Request, call_next):
    """Explain a missing setting on the page instead of crashing with a bare 500."""
    if MISSING_SETTINGS and request.url.path.startswith("/api"):
        return JSONResponse(
            status_code=500,
            content={
                "detail": (
                    f"The server is missing settings: {', '.join(MISSING_SETTINGS)}. "
                    "Add them in Vercel → Settings → Environment Variables, then redeploy."
                )
            },
        )
    return await call_next(request)


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(db.PoolTimeout)
async def database_unavailable(_request: Request, exc: Exception):
    log.error("Database unavailable: %s", exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Cannot reach the database right now. Check DATABASE_URL and try again shortly."},
    )


# ---------------------------------------------------------------- helpers ----

STANDS_SQL = "SELECT * FROM stands ORDER BY sort_order, id"

BOOKINGS_SQL = """
SELECT b.id, b.user_id, b.match_id, b.total, b.status, b.created_at, b.cancelled_at,
       m.home, m.away, m.format, m.starts_at,
       bs.seat_id, bs.price AS seat_price, s.name AS stand_name
FROM bookings b
JOIN matches m        ON m.id = b.match_id
JOIN booking_seats bs ON bs.booking_id = b.id
JOIN stands s         ON s.id = bs.stand_id
WHERE {where}
ORDER BY b.created_at DESC, b.id, s.sort_order, bs.seat_id
"""


def seat_list(stand: dict) -> list[dict]:
    seats = []
    for r in range(stand["row_count"]):
        row = ROW_LETTERS[r]
        for n in range(1, stand["seats_per_row"] + 1):
            label = f"{row}{n}"
            seats.append({"id": f"{stand['id']}-{label}", "row": row, "number": n, "label": label})
    return seats


def parse_seat(seat_id: str, stands_by_id: dict) -> dict | None:
    """Return the stand for a valid seat id like 'north-A7', else None."""
    m = SEAT_RE.match(seat_id or "")
    if not m:
        return None
    stand = stands_by_id.get(m.group(1))
    if not stand:
        return None
    row_index = ROW_LETTERS.find(m.group(2))
    number = int(m.group(3))
    if row_index < 0 or row_index >= stand["row_count"] or not 1 <= number <= stand["seats_per_row"]:
        return None
    return stand


def seat_label(seat_id: str) -> str:
    return seat_id.split("-", 1)[1]


def match_info(match: dict) -> dict:
    return {
        "id": match["id"],
        "home": match["home"],
        "away": match["away"],
        "format": match["format"],
        "startsAt": match["starts_at"].isoformat(),
        "title": f"{match['home']} vs {match['away']}",
    }


def match_json(match: dict, stands: list[dict], booked: int) -> dict:
    total = sum(s["row_count"] * s["seats_per_row"] for s in stands)
    return {
        **match_info(match),
        "seatsLeft": total - booked,
        "fromPrice": min((s["price"] for s in stands), default=0),
    }


def bookings_from_rows(rows: list[dict]) -> list[dict]:
    """Turn joined booking/seat rows (one per seat) into booking objects."""
    out: dict[str, dict] = {}
    for r in rows:
        b = out.get(r["id"])
        if b is None:
            b = out[r["id"]] = {
                "id": r["id"],
                "userId": r["user_id"],
                "matchId": r["match_id"],
                "seats": [],
                "total": r["total"],
                "status": r["status"],
                "createdAt": r["created_at"].isoformat(),
                "cancelledAt": r["cancelled_at"].isoformat() if r["cancelled_at"] else None,
                "stadium": STADIUM,
                "match": match_info({**r, "id": r["match_id"]}),
                "seatDetails": [],
            }
        b["seats"].append(r["seat_id"])
        b["seatDetails"].append(
            {"id": r["seat_id"], "label": seat_label(r["seat_id"]), "stand": r["stand_name"], "price": r["seat_price"]}
        )
    return list(out.values())


def new_reference() -> str:
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "CRK-" + "".join(secrets.choice(chars) for _ in range(6))


# -------------------------------------------------------------- endpoints ----

@app.get("/api/config")
def get_config():
    """Public settings the browser needs (the Auth URL is not a secret)."""
    return {"authUrl": auth.AUTH_URL}


@app.get("/api/stadium")
def get_stadium():
    with pool.connection() as conn:
        stands = conn.execute(STANDS_SQL).fetchall()
    return {**STADIUM, "stands": [{"id": s["id"], "name": s["name"], "price": s["price"]} for s in stands]}


@app.get("/api/matches")
def get_matches():
    with pool.connection() as conn:
        with conn.pipeline():  # both queries in one round trip
            c_stands = conn.execute(STANDS_SQL)
            c_matches = conn.execute(
                """SELECT m.*, (SELECT count(*) FROM booking_seats bs
                                WHERE bs.match_id = m.id AND bs.active) AS booked
                   FROM matches m WHERE m.starts_at > now() ORDER BY m.starts_at"""
            )
        stands, matches = c_stands.fetchall(), c_matches.fetchall()
    return [match_json(m, stands, m["booked"]) for m in matches]


@app.get("/api/matches/{match_id}/seats")
def get_seat_map(match_id: str):
    with pool.connection() as conn:
        with conn.pipeline():
            c_match = conn.execute("SELECT * FROM matches WHERE id = %s", (match_id,))
            c_stands = conn.execute(STANDS_SQL)
            c_taken = conn.execute(
                "SELECT seat_id FROM booking_seats WHERE match_id = %s AND active", (match_id,)
            )
        match, stands = c_match.fetchone(), c_stands.fetchall()
        taken = {r["seat_id"] for r in c_taken.fetchall()}
    if not match:
        raise HTTPException(404, "Match not found.")

    return {
        "match": match_json(match, stands, len(taken)),
        "maxSeats": MAX_SEATS_PER_BOOKING,
        "stands": [
            {
                "id": st["id"],
                "name": st["name"],
                "price": st["price"],
                "seats": [{**seat, "status": "sold" if seat["id"] in taken else "available"} for seat in seat_list(st)],
            }
            for st in stands
        ],
    }


class BookingRequest(BaseModel):
    matchId: str
    seatIds: list[str]


@app.post("/api/bookings", status_code=201)
def create_booking(body: BookingRequest, user: dict = Depends(auth.current_user)):
    seat_ids = list(dict.fromkeys(body.seatIds))  # de-duplicate, keep order
    if not seat_ids:
        raise HTTPException(400, "Select at least one seat.")
    if len(seat_ids) > MAX_SEATS_PER_BOOKING:
        raise HTTPException(400, f"You can book at most {MAX_SEATS_PER_BOOKING} seats at a time.")

    with pool.connection() as conn:
        with conn.pipeline():
            c_match = conn.execute(
                "SELECT *, starts_at <= now() AS started FROM matches WHERE id = %s", (body.matchId,)
            )
            c_stands = conn.execute(STANDS_SQL)
        match, stands = c_match.fetchone(), c_stands.fetchall()
        if not match:
            raise HTTPException(404, "Match not found.")
        if match["started"]:
            raise HTTPException(400, "This match has already started.")

        stands_by_id = {s["id"]: s for s in stands}
        seats = []
        for sid in seat_ids:
            stand = parse_seat(sid, stands_by_id)
            if not stand:
                raise HTTPException(400, "One or more seats do not exist.")
            seats.append((sid, stand))

        # The server decides the price — never trust a total from the browser.
        total = sum(stand["price"] for _, stand in seats)
        ref = new_reference()

        # One statement inserts the booking and all its seats, so it either
        # fully succeeds or fully fails. The unique index on active seats makes
        # it fail if anyone else already holds one of these seats.
        try:
            created = conn.execute(
                """WITH b AS (
                       INSERT INTO bookings (id, user_id, user_email, match_id, total)
                       VALUES (%s, %s, %s, %s, %s)
                       RETURNING id, created_at
                   ), s AS (
                       INSERT INTO booking_seats (booking_id, match_id, seat_id, stand_id, price)
                       SELECT b.id, %s, x.seat_id, x.stand_id, x.price
                       FROM b, unnest(%s::text[], %s::text[], %s::int[]) AS x(seat_id, stand_id, price)
                   )
                   SELECT created_at FROM b""",
                (
                    ref, user["id"], user["email"], body.matchId, total,
                    body.matchId,
                    [sid for sid, _ in seats], [st["id"] for _, st in seats], [st["price"] for _, st in seats],
                ),
            ).fetchone()
        except psycopg.errors.UniqueViolation:
            clash = conn.execute(
                "SELECT seat_id FROM booking_seats WHERE match_id = %s AND active AND seat_id = ANY(%s)",
                (body.matchId, seat_ids),
            ).fetchall()
            labels = ", ".join(seat_label(r["seat_id"]) for r in clash) or "you picked"
            raise HTTPException(409, f"Sorry, seat(s) {labels} were just taken. Please pick others.")

    # Build the response from what we already know — no extra query needed.
    return {
        "id": ref,
        "userId": user["id"],
        "matchId": body.matchId,
        "seats": [sid for sid, _ in seats],
        "total": total,
        "status": "confirmed",
        "createdAt": created["created_at"].isoformat(),
        "cancelledAt": None,
        "stadium": STADIUM,
        "match": match_info(match),
        "seatDetails": [
            {"id": sid, "label": seat_label(sid), "stand": st["name"], "price": st["price"]} for sid, st in seats
        ],
    }


@app.get("/api/bookings/{ref}")
def get_booking(ref: str, user: dict = Depends(auth.current_user)):
    with pool.connection() as conn:
        rows = conn.execute(
            BOOKINGS_SQL.format(where="b.id = %s AND b.user_id = %s"), (ref, user["id"])
        ).fetchall()
    bookings = bookings_from_rows(rows)
    if not bookings:
        raise HTTPException(404, "Booking not found.")
    return bookings[0]


@app.get("/api/me/bookings")
def get_my_bookings(user: dict = Depends(auth.current_user)):
    with pool.connection() as conn:
        rows = conn.execute(BOOKINGS_SQL.format(where="b.user_id = %s"), (user["id"],)).fetchall()
    return bookings_from_rows(rows)


@app.post("/api/bookings/{ref}/cancel")
def cancel_booking(ref: str, user: dict = Depends(auth.current_user)):
    with pool.connection() as conn:
        with conn.pipeline():
            # One atomic statement: cancel the booking (only if it's yours, still
            # confirmed, and the match hasn't started) and release its seats.
            c_cancel = conn.execute(
                """WITH b AS (
                       UPDATE bookings SET status = 'cancelled', cancelled_at = now()
                       WHERE id = %s AND user_id = %s AND status = 'confirmed'
                         AND match_id IN (SELECT id FROM matches WHERE starts_at > now())
                       RETURNING id
                   ), s AS (
                       UPDATE booking_seats SET active = false
                       WHERE booking_id IN (SELECT id FROM b)
                   )
                   SELECT count(*) AS n FROM b""",
                (ref, user["id"]),
            )
            # Runs after the update in the same round trip, so it sees the result.
            c_rows = conn.execute(
                BOOKINGS_SQL.format(where="b.id = %s AND b.user_id = %s"), (ref, user["id"])
            )
        cancelled = c_cancel.fetchone()["n"] == 1
        bookings = bookings_from_rows(c_rows.fetchall())

    if cancelled:
        return bookings[0]
    if not bookings:
        raise HTTPException(404, "Booking not found.")
    if bookings[0]["status"] == "cancelled":
        raise HTTPException(400, "Booking is already cancelled.")
    raise HTTPException(400, "Bookings cannot be cancelled after the match starts.")


# The website. On Vercel the CDN serves public/ itself, so only mount it locally.
# Mounted last so /api routes take priority.
if not ON_VERCEL:
    app.mount("/", StaticFiles(directory=ROOT / "public", html=True), name="site")
