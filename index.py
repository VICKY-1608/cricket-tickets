"""Vercel entrypoint. Vercel looks for a top-level `app` in index.py.

Locally you can keep running:
    .venv\\Scripts\\python -m uvicorn main:app --app-dir backend --port 8000
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")  # no-op on Vercel

REQUIRED_SETTINGS = ("DATABASE_URL", "NEON_AUTH_URL")
missing = [name for name in REQUIRED_SETTINGS if not os.environ.get(name)]

if missing:
    # Instead of crashing with a bare "500", tell the site exactly what's wrong.
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    app = FastAPI()

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def missing_settings(path: str):
        return JSONResponse(
            status_code=500,
            content={
                "detail": (
                    f"The server is missing settings: {', '.join(missing)}. "
                    "Add them in Vercel → Settings → Environment Variables, then redeploy."
                )
            },
        )
else:
    from backend.main import app  # noqa: F401
