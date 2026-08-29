"""Transport layer for the local Streamlit reviewer client.

This module speaks only to the deployed Spec 2 ``Query_Api`` over HTTPS using
``requests``. It imports no ``streamlit`` and no AWS SDK: the client is a
boundary, never an AWS principal.

``health()`` and ``query()`` transport the raw HTTP result back to the caller
as an ``HttpResult``; they do not decide success vs error (that is the
classifier's job in ``outcomes.py``). Transport failures are wrapped as
``TransportError`` so no ``requests`` stack trace leaks. The module references
``requests`` at call time so tests can stub ``requests.get`` / ``requests.post``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

# Route paths on the deployed Query_Api (Spec 2 contract).
HEALTH_PATH = "/health"
QUERY_PATH = "/query"

# (connect, read) seconds. Bounded so the client never waits indefinitely
# (Req 3.4, 4.6).
DEFAULT_TIMEOUT = (5, 30)


class TransportError(Exception):
    """Raised on a connection failure or timeout when calling the Query_Api.

    Transport failures are wrapped in this typed error so callers never see a
    leaked ``requests`` stack trace (Req 3.3, 9.6).
    """


@dataclass(frozen=True)
class HttpResult:
    """A minimal, transport-only view of an HTTP response.

    ``api_client`` does not decide success vs error; it only transports. The
    classifier (``outcomes.py``) interprets these fields.

    Attributes:
        status_code: The HTTP status code returned by the Query_Api.
        json: The parsed JSON body, or ``None`` if the body was not JSON.
        raw_text_len: The length of the raw response body, so the classifier
            can detect an empty/non-JSON body without holding large payloads.
    """

    status_code: int
    json: Any | None
    raw_text_len: int


def build_url(base_url: str, path: str) -> str:
    """Join ``base_url`` and ``path`` without producing a duplicate separator.

    Any number of trailing slashes on ``base_url`` and an optional leading
    slash on ``path`` collapse to exactly one ``/`` separator (Req 1.7).
    """
    return base_url.rstrip("/") + "/" + path.lstrip("/")


def _to_result(response: requests.Response) -> HttpResult:
    """Build an :class:`HttpResult` from a ``requests`` response.

    The body is parsed as JSON when possible; a non-JSON body yields ``json =
    None`` so the classifier can detect a malformed response (Req 5.3, 10.2).
    Only the length of the raw text is retained, not the payload itself.
    """
    try:
        parsed: Any | None = response.json()
    except ValueError:
        parsed = None
    return HttpResult(
        status_code=response.status_code,
        json=parsed,
        raw_text_len=len(response.text or ""),
    )


def health(base_url: str, *, timeout: Any = DEFAULT_TIMEOUT) -> HttpResult:
    """Send ``GET /health`` with no ``Authorization`` header (Req 3.1, 3.4).

    Returns the raw HTTP result; success vs failure is decided by the
    classifier. A connection error or timeout is re-raised as
    :class:`TransportError` (Req 9.6) without leaking a stack trace.
    """
    url = build_url(base_url, HEALTH_PATH)
    try:
        response = requests.get(url, timeout=timeout)
    except requests.RequestException as exc:
        raise TransportError("Could not reach the API.") from exc
    return _to_result(response)


def query(
    base_url: str,
    token: str,
    question: str,
    top_k: int | None = None,
    *,
    timeout: Any = DEFAULT_TIMEOUT,
) -> HttpResult:
    """Send ``POST /query`` with a bearer credential (Req 2.6, 3.4, 4.2, 4.4-4.6).

    The bearer token is sent in the ``Authorization`` header and the body is
    JSON ``{"question": ...}`` plus ``"top_k"`` only when a value is supplied
    (Req 4.5). Returns the raw HTTP result; success vs error is decided by the
    classifier. A connection error or timeout is re-raised as
    :class:`TransportError` (Req 9.6) without leaking a stack trace.
    """
    url = build_url(base_url, QUERY_PATH)
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {"question": question}
    if top_k is not None:
        body["top_k"] = top_k
    try:
        response = requests.post(url, json=body, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise TransportError("Could not reach the API.") from exc
    return _to_result(response)
