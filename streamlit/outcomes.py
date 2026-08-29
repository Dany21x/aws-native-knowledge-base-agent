"""Pure response classification for the local Streamlit reviewer client.

This module maps a transport-only ``HttpResult`` (or a ``TransportError``) to a
single, safe ``ClientOutcome``. It is the deterministic core of the client: it
imports no ``streamlit`` and makes no ``requests`` call, so it is fully
unit-testable with plain literals.

It exposes the ``OutcomeKind`` enum, the frozen ``ClientOutcome`` value object,
and the two classifiers ``classify_health`` and ``classify_query``. The query
classifier reuses the Spec 2 ``QueryResponse`` model (``src.common.api_models``)
to parse and validate a 200 body so the client and API share one contract.

All messages are fixed, safe strings: no token, stack trace, exception internal,
or AWS resource identifier is ever interpolated (Req 9.7).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from pydantic import ValidationError

from src.common.api_models import QueryResponse
from streamlit.api_client import HttpResult, TransportError


class OutcomeKind(str, Enum):
    """The exhaustive set of client outcome categories.

    Each documented API result maps to exactly one kind so rendering and tests
    are unambiguous. A ``str`` enum keeps the values readable in logs and tests.
    """

    HEALTHY = "healthy"  # GET /health 200 (Req 3.2)
    UNHEALTHY = "unhealthy"  # GET /health non-200 / unreachable (Req 3.3)
    SUCCESS = "success"  # POST 200, valid QueryResponse (Req 5.1)
    INSUFFICIENT_CONTEXT = "insufficient"  # POST 200, grounded-negative (Req 6)
    MALFORMED_RESPONSE = "malformed"  # 200 but bad/invalid JSON (Req 5.3, 10.2)
    AUTH_MISSING = "auth_missing"  # 401 (Req 9.1)
    AUTH_INVALID = "auth_invalid"  # 403 (Req 9.2)
    INVALID_REQUEST = "invalid_request"  # 400 (Req 9.3)
    UPSTREAM_FAILURE = "upstream_failure"  # 502 (Req 9.4)
    INTERNAL_ERROR = "internal_error"  # 500 (Req 9.5)
    CONNECTIVITY = "connectivity"  # timeout / connection error (Req 9.6)


@dataclass(frozen=True)
class ClientOutcome:
    """The classified result of a Query_Api call, ready for rendering.

    Attributes:
        kind: The single ``OutcomeKind`` this result maps to.
        message: A human-readable, safe message (never a token, trace, or AWS id).
        response: The parsed ``QueryResponse``, populated only for SUCCESS /
            INSUFFICIENT_CONTEXT.
        request_id: From ``metadata.request_id`` on success, or an error body's
            ``request_id`` where present; ``None`` otherwise.
        shows_answer: True only for the success family (SUCCESS /
            INSUFFICIENT_CONTEXT).
    """

    kind: OutcomeKind
    message: str
    response: Any | None = None
    request_id: str | None = None
    shows_answer: bool = False


# Fixed, safe health messages. No dynamic content is interpolated (Req 9.7).
_HEALTHY_MESSAGE = "The API is reachable and healthy."
_UNHEALTHY_MESSAGE = "The API is unreachable or unhealthy."


def classify_health(
    result: HttpResult | None, error: TransportError | None
) -> ClientOutcome:
    """Classify a ``GET /health`` result as HEALTHY or UNHEALTHY.

    HTTP status 200 maps to HEALTHY; any other status and every transport
    failure or timeout maps to UNHEALTHY, never presenting a failure as a
    successful answer (Req 3.2, 3.3). This function never raises.
    """
    if error is None and result is not None and result.status_code == 200:
        return ClientOutcome(kind=OutcomeKind.HEALTHY, message=_HEALTHY_MESSAGE)
    return ClientOutcome(kind=OutcomeKind.UNHEALTHY, message=_UNHEALTHY_MESSAGE)


# Fixed, safe per-kind query messages. None interpolates the raw body, a token,
# a stack trace, or an AWS identifier (Req 9.7). request_id, when present, is
# carried on the ClientOutcome rather than baked into these strings.
_SUCCESS_MESSAGE = "Answer generated from the knowledge base."
_INSUFFICIENT_CONTEXT_MESSAGE = (
    "The knowledge base does not contain enough information to answer this question."
)
_MALFORMED_MESSAGE = "The API returned a response in an unexpected format."
_AUTH_MISSING_MESSAGE = "No valid token was supplied."
_AUTH_INVALID_MESSAGE = "The supplied token is invalid."
_INVALID_REQUEST_MESSAGE = "The request was invalid."
_UPSTREAM_FAILURE_MESSAGE = "An upstream dependency failed. Please try again."
_INTERNAL_ERROR_MESSAGE = "The API encountered an internal error. Please try again."
_CONNECTIVITY_MESSAGE = "Could not reach the API, or the request timed out."

# HTTP status → (OutcomeKind, message) for the documented error statuses. 401/403
# leave request_id None (API Gateway default bodies may omit it); 400/502/500
# extract request_id from the JSON error body when present.
_ERROR_STATUS_MAP: dict[int, tuple[OutcomeKind, str]] = {
    401: (OutcomeKind.AUTH_MISSING, _AUTH_MISSING_MESSAGE),
    403: (OutcomeKind.AUTH_INVALID, _AUTH_INVALID_MESSAGE),
    400: (OutcomeKind.INVALID_REQUEST, _INVALID_REQUEST_MESSAGE),
    502: (OutcomeKind.UPSTREAM_FAILURE, _UPSTREAM_FAILURE_MESSAGE),
    500: (OutcomeKind.INTERNAL_ERROR, _INTERNAL_ERROR_MESSAGE),
}

# Statuses whose JSON error body may carry a request_id worth surfacing (Req 9.3-9.5).
_REQUEST_ID_ERROR_STATUSES = frozenset({400, 502, 500})


def _error_request_id(result: HttpResult, status_code: int) -> str | None:
    """Extract ``request_id`` from a JSON error body for 400/502/500 when present.

    Returns ``None`` for any other status, a non-object body, or a missing/
    non-string ``request_id``. Never raises (Req 10.1).
    """
    if status_code not in _REQUEST_ID_ERROR_STATUSES:
        return None
    body = result.json
    if not isinstance(body, dict):
        return None
    request_id = body.get("request_id")
    return request_id if isinstance(request_id, str) else None


def classify_query(
    result: HttpResult | None, error: TransportError | None
) -> ClientOutcome:
    """Classify a ``POST /query`` result into exactly one safe ``ClientOutcome``.

    Implements the design's Error-Handling table (Req 5, 6, 8.5, 9, 10):

    - a ``TransportError`` (or a missing result) → CONNECTIVITY (Req 9.6, 10.1);
    - 401 → AUTH_MISSING, 403 → AUTH_INVALID, 400 → INVALID_REQUEST,
      502 → UPSTREAM_FAILURE, 500 → INTERNAL_ERROR (Req 9.1-9.5);
    - 200 that fails ``QueryResponse`` validation or has a non-JSON body →
      MALFORMED_RESPONSE (Req 5.3, 10.2);
    - a valid 200 → INSUFFICIENT_CONTEXT when ``confidence == 0.0`` AND
      ``sources == []``, else SUCCESS (Req 6).

    Only SUCCESS / INSUFFICIENT_CONTEXT set ``shows_answer=True`` and carry the
    parsed ``response``. ``request_id`` comes from ``metadata.request_id`` on
    success and from the JSON error body for 400/502/500 when present; it is
    ``None`` for 401/403. Messages are fixed, safe strings; the raw body is never
    echoed (Req 9.7). This function never raises (Req 10.1).
    """
    # Transport failure or a missing result: connectivity, distinct from any
    # API-returned error (Req 9.6, 10.1).
    if error is not None or result is None:
        return ClientOutcome(
            kind=OutcomeKind.CONNECTIVITY, message=_CONNECTIVITY_MESSAGE
        )

    # Documented HTTP error statuses (Req 9.1-9.5).
    mapped = _ERROR_STATUS_MAP.get(result.status_code)
    if mapped is not None:
        kind, message = mapped
        return ClientOutcome(
            kind=kind,
            message=message,
            request_id=_error_request_id(result, result.status_code),
        )

    # Any non-200 status that is not a documented error is treated as a
    # malformed/unexpected response rather than a fabricated answer (Req 5.3).
    if result.status_code != 200:
        return ClientOutcome(
            kind=OutcomeKind.MALFORMED_RESPONSE, message=_MALFORMED_MESSAGE
        )

    # 200: parse and validate against the shared Spec 2 contract. A non-JSON
    # body (json is None) or a ValidationError → MALFORMED_RESPONSE (Req 5.3,
    # 10.2); no partial rendering.
    if result.json is None:
        return ClientOutcome(
            kind=OutcomeKind.MALFORMED_RESPONSE, message=_MALFORMED_MESSAGE
        )
    try:
        response = QueryResponse.model_validate(result.json)
    except ValidationError:
        return ClientOutcome(
            kind=OutcomeKind.MALFORMED_RESPONSE, message=_MALFORMED_MESSAGE
        )

    # Valid 200: split success vs the grounded-negative insufficient-context
    # case. Predicate is FIXED as confidence == 0.0 AND sources == [] (Req 6).
    request_id = response.metadata.request_id
    if response.confidence == 0.0 and response.sources == []:
        return ClientOutcome(
            kind=OutcomeKind.INSUFFICIENT_CONTEXT,
            message=_INSUFFICIENT_CONTEXT_MESSAGE,
            response=response,
            request_id=request_id,
            shows_answer=True,
        )
    return ClientOutcome(
        kind=OutcomeKind.SUCCESS,
        message=_SUCCESS_MESSAGE,
        response=response,
        request_id=request_id,
        shows_answer=True,
    )
