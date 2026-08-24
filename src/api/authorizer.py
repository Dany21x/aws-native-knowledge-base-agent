"""Lambda Authorizer for the query API (Spec 2).

A payload-format-2.0 *simple-response* API Gateway Lambda Authorizer for the
``POST /query`` route. It validates the presented bearer token against the expected
Auth_Token stored in AWS Secrets Manager and returns ``{"isAuthorized": bool}``
(design "Lambda Authorizer -- src/api/authorizer.py"; Requirements 3.1, 3.2, 3.3, 3.4,
3.6, 3.7, 11.3).

Behavior:

- API Gateway enforces the missing-``Authorization``-header 401 BEFORE invoking this
  function (identity source ``$request.header.Authorization``), so this function
  primarily decides present-token validity: a present-but-wrong token returns
  ``isAuthorized: false`` (which API Gateway turns into 403). A missing/empty header is
  still handled defensively here by returning ``isAuthorized: false``.
- The presented bearer value is extracted from the ``Authorization`` header, stripping
  the ``Bearer `` scheme case-insensitively. HTTP API v2 may lowercase header names, so
  the lookup is case-insensitive.
- The expected token is read from Secrets Manager ``get_secret_value`` (secret id from
  the ``TOKEN_SECRET_ARN`` environment variable) and cached at module scope for the
  function's warm lifetime, so warm invocations do not re-call Secrets Manager (Req 3.5).
- Comparison uses :func:`hmac.compare_digest` (constant-time, Req 3.7).
- A present-but-wrong token, a bearer-less/empty token, and a secret-read failure all
  yield ``isAuthorized: false`` (Req 3.6). On a secret-read failure a diagnostic is
  logged that contains NO token material and NO secret value.
- The token value never appears in source, env vars, logs, the response, or the
  authorizer context (Req 3.6, 11.3).

The boto3 client is created lazily at module scope so importing this module needs no AWS
credentials (matching the lazy-boto3 style in ``src/rag/retrieval.py`` and
``src/rag/generation.py``). This module must not import ``aws_cdk``; it stays
dependency-light (stdlib + lazy boto3).
"""

from __future__ import annotations

import hmac
import json
import logging
import os
from typing import Any, Mapping, Optional

__all__ = ["handler"]

logger = logging.getLogger("api.authorizer")

# Environment variable holding the Token_Secret ARN/id (injected by the Query_Stack).
_TOKEN_SECRET_ARN_ENV = "TOKEN_SECRET_ARN"

# Common JSON key when the secret is stored as a JSON object rather than a raw string.
_JSON_TOKEN_KEY = "token"

# Module-scope caches for the warm Lambda lifetime.
_secrets_client: Any = None  # lazily created boto3 Secrets Manager client
_cached_token: Optional[str] = None  # cached expected Auth_Token value


def _get_secrets_client() -> Any:
    """Return a lazily created, cached boto3 Secrets Manager client.

    Created on first use so importing this module needs no AWS credentials and unit
    tests can import it freely. Reused across warm invocations.
    """
    global _secrets_client
    if _secrets_client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        _secrets_client = boto3.client("secretsmanager")
    return _secrets_client


def _parse_secret(secret_string: str) -> str:
    """Extract the token from a raw or JSON secret string, defensively.

    The secret may be stored as a raw token string or as a JSON object. If it parses as
    JSON with a ``"token"`` field, that value is used; otherwise the raw string is used
    as-is. Kept intentionally simple.
    """
    stripped = secret_string.strip()
    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError):
        return secret_string
    if isinstance(parsed, Mapping) and isinstance(parsed.get(_JSON_TOKEN_KEY), str):
        return parsed[_JSON_TOKEN_KEY]
    # JSON that is not a {"token": "..."} object: fall back to the raw secret string.
    return secret_string


def _load_token() -> Optional[str]:
    """Load and cache the expected Auth_Token from Secrets Manager (Req 3.5, 3.6).

    Reads the secret id from ``TOKEN_SECRET_ARN``, calls ``get_secret_value``, and
    caches the parsed token at module scope so warm invocations skip the Secrets call.
    Returns ``None`` on any failure (missing env var, boto3 ``ClientError``, missing
    ``SecretString``, or parse failure); the diagnostic logged on failure contains no
    token material and no secret value (Req 3.6).
    """
    global _cached_token
    if _cached_token is not None:
        return _cached_token

    secret_arn = os.environ.get(_TOKEN_SECRET_ARN_ENV)
    if not secret_arn:
        # Log the missing configuration key, never a value.
        logger.error("Authorizer misconfigured: %s is not set.", _TOKEN_SECRET_ARN_ENV)
        return None

    try:
        response = _get_secrets_client().get_secret_value(SecretId=secret_arn)
        secret_string = response.get("SecretString")
        if not isinstance(secret_string, str) or not secret_string:
            # Binary-only or empty secret is unusable for a bearer token.
            logger.error("Auth token secret has no usable SecretString.")
            return None
        token = _parse_secret(secret_string)
    except Exception:  # noqa: BLE001 - deny on ANY secret-read/parse failure (Req 3.6)
        # Do NOT log the exception body or any secret material; a bare diagnostic only.
        logger.error("Failed to read the auth token secret; denying the request.")
        return None

    if not token:
        logger.error("Auth token secret resolved to an empty value.")
        return None

    _cached_token = token
    return _cached_token


def _extract_bearer(event: Mapping[str, Any]) -> str:
    """Extract the bearer value from the ``Authorization`` header, case-insensitively.

    Looks the header up case-insensitively (HTTP API v2 may lowercase header names) and
    strips a leading ``Bearer `` scheme case-insensitively. Returns ``""`` when the
    header is absent, empty, or carries no bearer value.
    """
    headers = event.get("headers")
    if not isinstance(headers, Mapping):
        return ""

    raw = ""
    for name, value in headers.items():
        if isinstance(name, str) and name.lower() == "authorization":
            raw = value if isinstance(value, str) else ""
            break

    raw = raw.strip()
    if not raw:
        return ""

    # Strip the "Bearer " scheme case-insensitively; accept a bare token otherwise.
    parts = raw.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    if len(parts) == 1 and parts[0].lower() == "bearer":
        # "Bearer" with no value.
        return ""
    # No recognized scheme prefix: treat the whole header as the presented token.
    return raw


def handler(event: Mapping[str, Any], context: Any) -> dict:
    """Authorize a ``POST /query`` request (simple-response format; Req 3.1-3.7).

    Returns ``{"isAuthorized": True}`` only when a non-empty bearer token is presented
    and matches the expected Auth_Token under a constant-time comparison; otherwise
    ``{"isAuthorized": False}``. Never logs, returns, or places in context the presented
    token, the expected token, credentials, or the secret value.

    :param event: API Gateway payload-format-2.0 authorizer event.
    :param context: Lambda context (unused).
    :returns: ``{"isAuthorized": bool}``.
    """
    presented = _extract_bearer(event)
    if not presented:
        # Missing/empty/bearer-less header: deny defensively (Req 3.2 handled here too).
        return {"isAuthorized": False}

    expected = _load_token()
    if not expected:
        # Secret-read failure or misconfiguration: deny (Req 3.6). Already logged above.
        return {"isAuthorized": False}

    authorized = hmac.compare_digest(presented, expected)
    return {"isAuthorized": bool(authorized)}
