"""API key authentication via X-API-Key header."""

import os
from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(api_key: str | None = Security(_api_key_header)) -> str:
    """FastAPI dependency that rejects requests without a valid API key."""
    expected = os.getenv("API_KEY")
    if not expected:
        raise HTTPException(status_code=500, detail="API_KEY not configured on server")
    if not api_key:
        raise HTTPException(status_code=401, detail="missing X-API-Key header")
    if api_key != expected:
        raise HTTPException(status_code=403, detail="invalid API key")
    return api_key
