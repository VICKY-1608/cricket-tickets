# Riverside Cricket Ground — Ticket Booking

Book seats for matches at your local cricket ground.

- **Frontend:** plain HTML/CSS/JS in `public/` (no build step)
- **Backend:** Python + FastAPI in `backend/`, also serves the website
- **Database:** [Neon](https://neon.com) Postgres
- **Sign-in:** Neon Auth (email + password)

```
public/            the website
  js/auth.js       Neon Auth sign-in / sign-up, gets a JWT for the API
  js/api.js        calls the backend at /api/...
  js/app.js        screens
backend/
  main.py          API endpoints + serves public/
  db.py            Neon connection, tables, demo matches
  auth.py          verifies Neon Auth JWTs
.env               your Neon secrets (create from .env.example; never share)
```

## 1. Set up Neon (one time)

1. Create a project at <https://console.neon.tech> (choose an **AWS** region —
   Neon Auth runs on AWS only).
2. **Database URL:** click **Connect**, copy the connection string.
3. **Auth:** open **Auth** in the sidebar and click **Enable**. Copy the
   **Auth URL** (looks like `https://ep-…neonauth….aws.neon.tech/neondb/auth`).
4. Still in Auth settings, add `http://localhost:8000` as a trusted domain,
   and decide whether new accounts must verify their email (off is easiest for testing).
5. Copy `.env.example` to `.env` and paste both values in.

## 2. Install and run

Requires Python 3.11+.

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn main:app --app-dir backend --port 8000
```

Open <http://localhost:8000>.

On first start the server creates its tables and adds 3 stands and 4 upcoming
demo matches. Whenever there are no upcoming matches left, it adds 4 new ones.

## 3. Deploy to Vercel

The repo is ready for Vercel as-is:

- `index.py` is the entrypoint Vercel looks for; it loads `backend/main.py`.
- `requirements.txt` (root) lists the Python packages; `.python-version` picks Python 3.13.
- `public/` is served by Vercel's CDN; `/api/...` goes to the Python function.

Steps:

1. <https://vercel.com/new> → import the `cricket-tickets` GitHub repo.
   Framework preset: **FastAPI** (or "Other"); no build command needed.
2. Before deploying, add **Environment Variables** (same values as your `.env`):
   `DATABASE_URL` and `NEON_AUTH_URL`.
3. Deploy. Every `git push` to `main` redeploys automatically.
4. In the Neon Console → **Auth** → trusted domains, add your Vercel URL
   (e.g. `https://cricket-tickets.vercel.app`), otherwise sign-in is refused.

Vercel runs functions in Washington, D.C. (`iad1`) by default — right next to a
Neon project in AWS US East, so database calls are fast.

## Troubleshooting

| Message on the site | Cause / fix |
| --- | --- |
| "The server is missing settings: …" | Add the named variables in Vercel → Settings → Environment Variables, then redeploy. |
| "Cannot reach the database right now" | Wrong `DATABASE_URL`, or your network can't reach Neon. Some ISPs' DNS refuse `*.neon.tech` (test: `nslookup <your-neon-host>` says "Query refused"). Switch your PC's DNS to `1.1.1.1` / `8.8.8.8`, or use another network. |
| "The server API was not found (404)" | Vercel didn't deploy the Python function — set Framework Preset to **FastAPI** and redeploy. |
| "This site is not allowed by Neon Auth yet" | Add the site's address in Neon Console → Auth → Configuration → Domains. |

## Database tables

| Table           | What it holds                                                    |
| --------------- | ---------------------------------------------------------------- |
| `stands`        | stand name, price per seat, rows × seats per row                 |
| `matches`       | teams, format, kick-off time                                     |
| `bookings`      | booking ref, Neon Auth user id, match, total, status             |
| `booking_seats` | one row per seat; a unique index stops a seat being sold twice   |
| `neon_auth.*`   | users and sessions — managed by Neon Auth, don't edit by hand    |

Add a match from the Neon SQL editor:

```sql
INSERT INTO matches (id, home, away, format, starts_at)
VALUES ('m-cup-final', 'Riverside Royals', 'Harbour Hawks', 'Cup Final', '2027-01-20 18:00+05:30');
```

## How sign-in works

1. The browser signs in with Neon Auth directly (`public/js/auth.js`).
2. Before each API call it gets a short-lived token (JWT, valid 15 minutes) from
   Neon Auth and sends it as `Authorization: Bearer …`.
3. The backend checks the token's signature against Neon Auth's public keys,
   then uses the user id inside it. The browser never tells the server who it is.

## API

| Method | Path                           | Sign-in | Notes                                  |
| ------ | ------------------------------ | ------- | -------------------------------------- |
| GET    | `/api/matches`                 |         | upcoming matches with seats left       |
| GET    | `/api/matches/:id/seats`       |         | seat map, each seat available / sold   |
| POST   | `/api/bookings`                | yes     | `{matchId, seatIds}`; 409 if taken     |
| GET    | `/api/bookings/:ref`           | yes     | your own bookings only                 |
| GET    | `/api/me/bookings`             | yes     |                                        |
| POST   | `/api/bookings/:ref/cancel`    | yes     | not after the match starts             |

Interactive API docs: <http://localhost:8000/docs>
