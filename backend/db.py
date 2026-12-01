"""Neon Postgres connection pool, schema and demo seed data."""
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout  # noqa: F401  (PoolTimeout used by main.py)

IDLE_RECHECK_SECONDS = 60


def _check_if_idle(conn) -> None:
    """Neon can drop idle connections (e.g. when the compute suspends). Ping a
    connection only if it sat unused for a while, so busy periods don't pay an
    extra network round trip on every request."""
    now = time.monotonic()
    if now - getattr(conn, "_last_checked", 0) > IDLE_RECHECK_SECONDS:
        ConnectionPool.check_connection(conn)
    conn._last_checked = now


pool = ConnectionPool(
    os.environ.get("DATABASE_URL", ""),  # main.py reports it if missing
    # Serverless instances on Vercel come and go, so keep fewer idle connections there.
    min_size=1 if os.environ.get("VERCEL") else 2,
    max_size=5,
    open=False,
    kwargs={
        "row_factory": dict_row,
        # Each statement commits on its own; multi-step writes are written as
        # single statements, so no extra BEGIN/COMMIT round trips.
        "autocommit": True,
        # Safe with Neon's pooled (PgBouncer) connection string.
        "prepare_threshold": None,
    },
    check=_check_if_idle,
    timeout=15,  # how long a request waits for a connection before failing
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS stands (
    id            TEXT PRIMARY KEY,
    name          TEXT    NOT NULL,
    price         INTEGER NOT NULL CHECK (price >= 0),
    row_count     INTEGER NOT NULL CHECK (row_count BETWEEN 1 AND 26),
    seats_per_row INTEGER NOT NULL CHECK (seats_per_row >= 1),
    sort_order    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS matches (
    id        TEXT PRIMARY KEY,
    home      TEXT NOT NULL,
    away      TEXT NOT NULL,
    format    TEXT NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS bookings (
    id           TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL,          -- Neon Auth user id (JWT "sub")
    user_email   TEXT,
    match_id     TEXT NOT NULL REFERENCES matches(id),
    total        INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS bookings_user_idx ON bookings (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS booking_seats (
    booking_id TEXT    NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
    match_id   TEXT    NOT NULL REFERENCES matches(id),
    seat_id    TEXT    NOT NULL,
    stand_id   TEXT    NOT NULL REFERENCES stands(id),
    price      INTEGER NOT NULL,
    active     BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (booking_id, seat_id)
);
-- The database itself guarantees a seat can only be held by one active booking.
CREATE UNIQUE INDEX IF NOT EXISTS booking_seats_one_active
    ON booking_seats (match_id, seat_id) WHERE active;
"""

DEMO_STANDS = [
    ("north", "North Stand", 500, 6, 14, 1),
    ("east", "East Pavilion", 1200, 5, 12, 2),
    ("vip", "VIP Box", 3000, 3, 8, 3),
]

# (days from today, hour, minute, home, away, format)
DEMO_FIXTURES = [
    (3, 19, 30, "Riverside Royals", "Harbour Hawks", "T20"),
    (8, 15, 0, "Riverside Royals", "Valley Strikers", "T20"),
    (14, 10, 0, "Hill Town Lions", "Harbour Hawks", "One-Day"),
    (21, 18, 0, "Riverside Royals", "Hill Town Lions", "T20 · League Final"),
]


def init_db() -> None:
    """Create tables and add demo stands / fixtures when there are none."""
    with pool.connection() as conn, conn.transaction():
        conn.execute(SCHEMA)

        if conn.execute("SELECT count(*) AS n FROM stands").fetchone()["n"] == 0:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO stands (id, name, price, row_count, seats_per_row, sort_order) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    DEMO_STANDS,
                )

        upcoming = conn.execute(
            "SELECT count(*) AS n FROM matches WHERE starts_at > now()"
        ).fetchone()["n"]
        if upcoming == 0:
            # Uses local time of the server for the demo kick-off times.
            today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
            rows = []
            for days, hour, minute, home, away, fmt in DEMO_FIXTURES:
                starts = today + timedelta(days=days, hours=hour, minutes=minute)
                rows.append(("m-" + secrets.token_hex(4), home, away, fmt, starts.astimezone(timezone.utc)))
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO matches (id, home, away, format, starts_at) VALUES (%s, %s, %s, %s, %s)",
                    rows,
                )
