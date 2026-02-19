"""
Simple API key auth dependency for dashboard routes.

If DEALFLOW_API_KEY is set in the environment, requests must include:
  X-API-Key: <DEALFLOW_API_KEY>

If not set, auth is effectively disabled (local/dev friendly default).
"""
import os
from typing import Optional

from fastapi import Header, HTTPException


def _is_truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_api_key() -> str:
    """Read API key, preferring DEALFLOW_ prefix with MOLTBOT_ fallback."""
    return (os.getenv("DEALFLOW_API_KEY") or os.getenv("MOLTBOT_API_KEY") or "").strip()


def is_api_key_auth_enabled() -> bool:
    """Return True when dashboard API-key auth is enabled."""
    return bool(_get_api_key())


def is_health_protection_enabled() -> bool:
    """Return True when /api/health should require API key."""
    val = os.getenv("DEALFLOW_PROTECT_HEALTH") or os.getenv("MOLTBOT_PROTECT_HEALTH") or "false"
    return _is_truthy(val)


def api_key_length() -> int:
    """Return configured API key length (0 when not configured)."""
    return len(_get_api_key())


def require_api_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    expected = _get_api_key()
    if not expected:
        return
    if (x_api_key or "").strip() != expected:
        raise HTTPException(status_code=401, detail="Unauthorized")


def require_api_key_for_health(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    """
    Optionally protect /api/health when DEALFLOW_PROTECT_HEALTH is truthy.
    """
    if not is_health_protection_enabled():
        return
    require_api_key(x_api_key=x_api_key)
