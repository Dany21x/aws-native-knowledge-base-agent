"""Local configuration for the Streamlit reviewer client.

Reads only ``API_BASE_URL`` and ``API_TOKEN`` from the environment (Req 1.1, 1.2).
No AWS region, profile, or credential is read or required (Req 1.3), and no secret
is hardcoded anywhere (Req 1.6, 2.4).

``env`` is injectable so tests pass a plain dict instead of mutating ``os.environ``.
This module intentionally does not import ``streamlit``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

BASE_URL_ENV = "API_BASE_URL"
TOKEN_ENV = "API_TOKEN"


def _read(name: str, env: Mapping[str, str] | None) -> str | None:
    """Return the trimmed value of ``name``, or ``None`` when not usably present.

    Absent, empty, and whitespace-only values are all treated as not present.
    """
    source = os.environ if env is None else env
    raw = source.get(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def get_base_url(env: Mapping[str, str] | None = None) -> str | None:
    """Return the configured ``API_BASE_URL`` value, or ``None`` if not present."""
    return _read(BASE_URL_ENV, env)


def get_token(env: Mapping[str, str] | None = None) -> str | None:
    """Return the configured ``API_TOKEN`` value, or ``None`` if not present.

    The value is returned to callers for use in the ``Authorization`` header only;
    it is never rendered or logged.
    """
    return _read(TOKEN_ENV, env)


def base_url_present(env: Mapping[str, str] | None = None) -> bool:
    """Return True when ``API_BASE_URL`` is present (Req 1.4, startup gate)."""
    return get_base_url(env) is not None


def token_present(env: Mapping[str, str] | None = None) -> bool:
    """Return True when ``API_TOKEN`` is present (Req 1.5, submit gate)."""
    return get_token(env) is not None
