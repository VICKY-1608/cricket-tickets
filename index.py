"""Vercel entrypoint. Vercel looks for a top-level `app` in index.py.

Locally you can keep running:
    .venv\\Scripts\\python -m uvicorn main:app --app-dir backend --port 8000
"""
from backend.main import app  # noqa: F401
