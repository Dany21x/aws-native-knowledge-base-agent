"""API Gateway HTTP API handler for the RAG query API (Spec 2).

Single Lambda entry point for both routes of the HTTP API (payload format 2.0), routed by
``event["routeKey"]`` (design "API adapter -- src/api/handler.py"; Requirements 1, 2, 5, 8,
11):

- ``GET /health``  -> HTTP 200 ``{"status": "ok"}`` immediately, with no auth, no config
  load, and no Bedrock call. No internal identifiers appear in the body (Req 2).
- ``POST /query`` -> establish a request id, validate the JSON body into a
  :class:`~src.common.api_models.QueryRequest`, resolve the effective ``top_k``, delegate
  the RAG workflow to :func:`src.rag.service.answer_query`, and serialize the returned
  :class:`~src.common.api_models.QueryResponse` to a JSON 200 (Req 5, 6, 7, 8).

Error mapping (design "Error Handling"; Req 11) is implemented inline in
:func:`_handle_query`. Every condition maps to a distinct, safe response, and every error
body is exactly ``{"error": "<category message>", "request_id": "<id>"}`` -- no stack trace,
secret, exception internals, or AWS resource identifier ever reaches the client:

======================================  ===========  ==========================
Condition                               HTTP status  Body
======================================  ===========  ==========================
Invalid request (bad JSON / bad field)  400          error naming the field + request_id
Insufficient context                    200          valid QueryResponse (NOT an error)
Retrieval / generation failure          502          upstream-dependency error + request_id
Config invalid / unexpected failure     500          generic internal error + request_id
======================================  ===========  ==========================

Insufficient context is a SUCCESS: :func:`~src.rag.service.answer_query` returns a valid
``QueryResponse`` for it, so it serializes to 200 exactly like any other success and is
never represented as an error status (Req 11.5).

Configuration is obtained lazily inside the handler via :func:`src.common.config.get_config`
so a configuration ``ValidationError`` is caught here and mapped to the safe 500, rather
than crashing the invocation at import time (Req 14.5, 11.2).

Structured JSON logs (one line per lifecycle event) always include the ``request_id``. The
handler never logs the bearer token, full document content, or secrets -- only chunk
ids/locations/scores are ever logged, and those are logged downstream in ``src/rag/``
(Req 11.2-11.4, 12.2-12.4).

This module stays dependency-light and must NOT import ``aws_cdk``.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Optional

from pydantic import ValidationError

from src.common.api_models import QueryRequest, QueryResponse
from src.common.config import QueryConfig, get_config
from src.rag.generation import GenerationError
from src.rag.retrieval import RetrievalError
from src.rag.service import answer_query

__all__ = ["handler"]

logger = logging.getLogger("api.handler")
if not logger.handlers:
    # In Lambda the root logger is configured by the runtime; guard so local imports and
    # tests still emit records without duplicate handlers.
    logging.basicConfig(level=logging.INFO)

# Route keys for the HTTP API (payload format 2.0), matched against ``event["routeKey"]``.
_ROUTE_HEALTH = "GET /health"
_ROUTE_QUERY = "POST /query"

_JSON_HEADERS = {"Content-Type": "application/json"}

# Safe, category-level error messages. These are the ONLY error text returned to clients;
# they carry no stack trace, secret, exception internals, or AWS resource identifier
# (Req 11.2, 11.4).
_MSG_INTERNAL = "Internal server error."
_MSG_UPSTREAM = "Upstream dependency failure."


def _log(event_name: str, request_id: str, **fields: Any) -> None:
    """Emit one structured JSON log line for a request-lifecycle event.

    The line always includes ``request_id`` for tracing (Req 12.1, 12.2). Callers pass
    only non-sensitive fields; the token, secrets, and full document content are never
    passed here (Req 11.2-11.4).
    """
    record = {"event": event_name, "request_id": request_id, **fields}
    logger.info(json.dumps(record, default=str))


def _response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    """Build an API Gateway HTTP API payload-2.0 proxy response with a JSON body."""
    return {
        "statusCode": status_code,
        "headers": dict(_JSON_HEADERS),
        "body": json.dumps(body),
    }


def _error_response(status_code: int, message: str, request_id: str) -> dict[str, Any]:
    """Build a safe error response body ``{"error": ..., "request_id": ...}`` (Req 11.4)."""
    return _response(status_code, {"error": message, "request_id": request_id})


def _resolve_request_id(event: dict[str, Any]) -> str:
    """Return the request id from the request context, falling back to a fresh UUID.

    Uses ``event["requestContext"]["requestId"]`` when present and non-blank; otherwise
    generates a UUID so every request is traceable even if the context is missing
    (Req 12.1).
    """
    request_context = event.get("requestContext")
    if isinstance(request_context, dict):
        rid = request_context.get("requestId")
        if isinstance(rid, str) and rid.strip():
            return rid
    return str(uuid.uuid4())


def _invalid_field_from(error: ValidationError) -> str:
    """Name the offending request field from a pydantic ``ValidationError`` (Req 5.4, 5.5).

    Returns the top-level field name of the first error (e.g. ``"question"`` or
    ``"top_k"``). Falls back to ``"body"`` when no field location is available (for example
    an ``extra="forbid"`` violation naming an unexpected key still yields that key).
    """
    for err in error.errors():
        loc = err.get("loc") or ()
        if loc:
            return str(loc[0])
    return "body"


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    """Parse the request body into a JSON object.

    Handles the string body of a payload-2.0 event (and a possibly-missing body).

    :raises ValueError: when the body is absent, not valid JSON, or not a JSON object.
    """
    raw = event.get("body")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise ValueError("request body must be a JSON object")
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        parsed = json.loads(raw)  # raises json.JSONDecodeError (a ValueError subclass)
    else:
        parsed = raw
    if not isinstance(parsed, dict):
        raise ValueError("request body must be a JSON object")
    return parsed


def _handle_health(request_id: str) -> dict[str, Any]:
    """Handle ``GET /health``: return HTTP 200 ``{"status": "ok"}`` immediately (Req 2).

    No auth, no config load, no Bedrock call, and no internal identifiers in the body. The
    health route has no request id involved in its body; ``request_id`` is used only for the
    log line.
    """
    _log("health", request_id)
    return _response(200, {"status": "ok"})


def _handle_query(event: dict[str, Any], request_id: str) -> dict[str, Any]:
    """Handle ``POST /query``: validate, run the RAG workflow, and map errors (Req 5, 11).

    Validation failures (bad JSON, missing/blank ``question``, out-of-range ``top_k``,
    over-length question) return HTTP 400 naming the field and make NO Bedrock call
    (Req 5.3-5.5, 5.7). On success the :class:`QueryResponse` (including the
    insufficient-context outcome) serializes to a JSON 200 (Req 8, 10.3). Upstream
    retrieval/generation failures map to 502 and any other failure -- including a config
    ``ValidationError`` -- to a safe 500 (Req 11.2, 11.3).
    """
    # --- Configuration (lazy). A ValidationError here maps to the safe 500 (Req 14.5). ---
    try:
        cfg: QueryConfig = get_config()
    except ValidationError:
        # Do not leak the offending config value; log only that config is invalid.
        _log("config_invalid", request_id)
        return _error_response(500, _MSG_INTERNAL, request_id)

    # --- Request parsing + validation. NO Bedrock call on any 400 path (Req 5.3-5.5). ---
    try:
        body = _parse_body(event)
    except ValueError:
        # Invalid or malformed JSON: name the body/JSON as the problem (Req 5.3).
        _log("invalid_request", request_id, field="body")
        return _error_response(
            400, "Invalid request: body must be valid JSON.", request_id
        )

    try:
        request = QueryRequest(**body)
    except ValidationError as exc:
        field = _invalid_field_from(exc)
        _log("invalid_request", request_id, field=field)
        return _error_response(
            400, f"Invalid request: field '{field}' is invalid.", request_id
        )

    # Enforce the configured maximum question length in the handler (config-driven, so it
    # is not a static model constraint) -> 400 naming the field, no Bedrock call (Req 5.7).
    if len(request.question) > cfg.max_question_chars:
        _log(
            "invalid_request",
            request_id,
            field="question",
            reason="too_long",
            max_question_chars=cfg.max_question_chars,
        )
        return _error_response(
            400,
            f"Invalid request: field 'question' exceeds the maximum length of "
            f"{cfg.max_question_chars} characters.",
            request_id,
        )

    # Resolve the effective top_k: the request value, or the configured default (Req 5.6).
    effective_top_k = request.top_k if request.top_k is not None else cfg.default_top_k
    _log("query_received", request_id, top_k=effective_top_k)

    # --- RAG workflow. Retrieval/generation failures propagate here (Req 6.5, 7.5). ---
    try:
        response: QueryResponse = answer_query(
            cfg,
            request.question,
            effective_top_k,
            request_id,
        )
    except (RetrievalError, GenerationError):
        # Upstream dependency failure -> 502, no internals (Req 11.3). The distinct
        # exception types were already logged with detail downstream; here we log only the
        # category so no document text or secret is emitted.
        _log("upstream_failure", request_id)
        return _error_response(502, _MSG_UPSTREAM, request_id)
    except Exception:  # noqa: BLE001 - any other failure is an unexpected internal error
        # Log without the stack trace payload in the client body; the traceback stays in
        # the server-side log only (Req 11.2).
        logger.exception("Unexpected internal failure (request_id=%s)", request_id)
        return _error_response(500, _MSG_INTERNAL, request_id)

    # Success (including the insufficient-context outcome, which is a valid 200; Req 11.5).
    _log(
        "query_answered",
        request_id,
        source_count=len(response.sources),
        confidence=response.confidence,
        latency_ms=response.metadata.latency_ms,
    )
    return _response(200, response.model_dump())


def handler(event: dict[str, Any], context: Optional[Any] = None) -> dict[str, Any]:
    """Lambda entry point for the HTTP API (payload format 2.0).

    Routes on ``event["routeKey"]``: ``GET /health`` returns 200 immediately, ``POST /query``
    runs the validated RAG workflow. An unrecognized route returns a safe 404. A failure in
    the outermost dispatch (before per-route handling) maps to a safe 500 so no unexpected
    exception ever escapes as a raw error (Req 11.2).

    :param event: API Gateway HTTP API payload-2.0 event.
    :param context: Lambda context (unused; accepted for the runtime signature).
    :returns: A payload-2.0 proxy response dict
        (``{"statusCode", "headers", "body"}``).
    """
    request_id = _resolve_request_id(event if isinstance(event, dict) else {})
    try:
        route_key = event.get("routeKey") if isinstance(event, dict) else None

        if route_key == _ROUTE_HEALTH:
            return _handle_health(request_id)
        if route_key == _ROUTE_QUERY:
            return _handle_query(event, request_id)

        # Unknown route: safe 404 without invoking any downstream logic (Req 1.5).
        _log("route_not_found", request_id, route_key=route_key)
        return _error_response(404, "Not found.", request_id)
    except Exception:  # noqa: BLE001 - last-resort guard so nothing raw escapes
        logger.exception("Unhandled failure in dispatch (request_id=%s)", request_id)
        return _error_response(500, _MSG_INTERNAL, request_id)
