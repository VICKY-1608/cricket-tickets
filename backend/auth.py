"""Verifies Neon Auth (Managed Better Auth) JWTs sent as `Authorization: Bearer <token>`.

Neon Auth signs tokens with EdDSA (Ed25519). The public keys are published at
<NEON_AUTH_URL>/.well-known/jwks.json, and both `iss` and `aud` are the origin
of the Auth URL (scheme + host, no path).
"""
import os
from urllib.parse import urlparse

import jwt
from fastapi import Header, HTTPException

AUTH_URL = os.environ.get("NEON_AUTH_URL", "").rstrip("/")  # main.py reports it if missing
_parsed = urlparse(AUTH_URL)
AUTH_ORIGIN = f"{_parsed.scheme}://{_parsed.netloc}"

# Caches keys; refetches automatically when it sees an unknown key id (kid).
_jwks = jwt.PyJWKClient(
    # Placeholder when unset so the server still starts and can report the missing setting.
    f"{AUTH_URL or 'https://neon-auth-url-not-set.invalid'}/.well-known/jwks.json",
    cache_keys=True,
    lifespan=3600,
    timeout=10,
)


def warm_up() -> None:
    """Fetch the public keys at startup so the first sign-in request is fast."""
    try:
        _jwks.get_signing_keys()
    except jwt.PyJWKClientError as e:
        print(f"Warning: could not fetch Neon Auth keys yet ({e}); will retry on first request.")


def _signing_key(token: str):
    try:
        return _jwks.get_signing_key_from_jwt(token).key
    except jwt.PyJWKClientConnectionError:
        # One retry for a brief network hiccup.
        return _jwks.get_signing_key_from_jwt(token).key


def current_user(authorization: str | None = Header(default=None)) -> dict:
    """FastAPI dependency: returns {id, email, name} or raises 401."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Please sign in.")
    token = authorization[7:].strip()

    try:
        key = _signing_key(token)
        claims = jwt.decode(
            token,
            key,
            algorithms=["EdDSA"],
            audience=AUTH_ORIGIN,
            issuer=AUTH_ORIGIN,
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Could not reach the sign-in service. Try again shortly.")
    except (jwt.InvalidTokenError, jwt.PyJWKClientError):
        raise HTTPException(401, "Your session has expired. Please sign in again.")

    if claims.get("banned"):
        raise HTTPException(403, "This account is not allowed to book tickets.")

    return {"id": claims["sub"], "email": claims.get("email"), "name": claims.get("name")}
