"""Lambda Authorizer for the query API (Spec 2).

A payload-format-2.0 *simple-response* API Gateway Lambda Authorizer for the
``POST /query`` route. It validates the presented bearer token against the expected
Auth_Token stored in AWS Secrets Manager and returns ``{"isAuthorized": bool}``
(design "Lambda Authorizer -- src/api/authorizer.py"; Requirements 3.1, 3.2, 3.3, 3.4,
3.6, 3.7, 11.3).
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
    """
    global _secrets_client

    if _secrets_client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        _secrets_client = boto3.client("secretsmanager")

    return _secrets_client


def _parse_secret(secret_string: str) -> str:
    """Extract the token from a raw string or {"token": "..."} JSON secret."""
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
    """Load and cache the expected Auth_Token from Secrets Manager (Req 3.5, 3.6)."""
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
    """Extract a Bearer token from the Authorization header."""
    headers = event.get("headers")

    if not isinstance(headers, Mapping):
        return ""

    authorization = ""

    for name, value in headers.items():
        if isinstance(name, str) and name.lower() == "authorization":
            if isinstance(value, str):
                authorization = value.strip()
            break

    if not authorization:
        return ""

    parts = authorization.split(None, 1)

    # Require exactly: Bearer <token>
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""

    return parts[1].strip()


def handler(event: Mapping[str, Any], context: Any) -> dict:
    """Authorize a ``POST /query`` request (simple-response format; Req 3.1-3.7).

    Returns ``{"isAuthorized": True}`` only when a non-empty bearer token is presented
    and matches the expected Auth_Token under a constant-time comparison; otherwise
    ``{"isAuthorized": False}``.

    :param event: API Gateway payload-format-2.0 authorizer event.
    :param context: Lambda context (unused).
    :returns: ``{"isAuthorized": bool}``.
    """
    presented = _extract_bearer(event)

    if not presented:
        return {"isAuthorized": False}

    expected = _load_token()

    if not expected:
        return {"isAuthorized": False}

    authorized = hmac.compare_digest(presented, expected)
    
    return {"isAuthorized": bool(authorized)}
