"""API key authentication via X-API-Key header."""

import os
import secrets

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from backend.applog import log

# Example values from the docs. They are public, so they protect nothing.
PLACEHOLDER_KEYS = {"change-me", "dev-secret-key-change-me"}

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _refuse(status: int, detail: str) -> HTTPException:
    log.warning("request refused: %s", detail)
    return HTTPException(status_code=status, detail=detail)


def require_api_key(api_key: str | None = Security(_api_key_header)) -> str:
    """FastAPI dependency that rejects requests without a valid API key."""
    expected = os.getenv("API_KEY")
    if not expected:
        raise _refuse(500, "API_KEY not configured on server")
    if expected in PLACEHOLDER_KEYS:
        raise _refuse(500, "API_KEY is still the example value; set your own in .env")
    if not api_key:
        raise _refuse(401, "missing X-API-Key header")
    # Constant-time comparison so response timing does not leak the key.
    if not secrets.compare_digest(api_key.encode(), expected.encode()):
        raise _refuse(403, "invalid API key")
    return api_key
