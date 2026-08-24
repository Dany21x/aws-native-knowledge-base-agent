"""Mandatory offline API / auth behavior tests (task 7.2).

These are the small, mandatory verification set required by Req 19.2-19.5 (see
testing.md and the tasks.md notes). They run entirely offline: the CloudFormation
template assertions use the session-scoped ``query_synth_template`` fixture from
``tests/conftest.py``, and the runtime behavior assertions mock/stub the boto3 clients
at the injectable seams so NO real AWS call is made and no AWS credentials are needed.

Mandatory cases:

1. Unauthenticated -> 401 (Req 19.2): the ``POST /query`` route is protected by a Lambda
   authorizer whose identity source is ``$request.header.Authorization`` (so API Gateway
   401s a missing header before invoking anything), AND the authorizer unit returns
   ``{"isAuthorized": False}`` for an empty/missing Authorization header.
2. Invalid token -> authorizer returns ``{"isAuthorized": False}`` (Req 19.2).
3. Invalid payload -> handler returns 400 naming the field, with NO Bedrock call
   (Req 19.3, 19.4).
4. Valid query -> 200 whose body validates against ``QueryResponse`` and whose every
   ``sources`` element corresponds to a mocked retrieved chunk (Req 19.5).

Design reference: ``.kiro/specs/rag-query-api/design.md`` ("Testing Strategy",
"Correctness Properties" 4 and 5). Requirements: 19.1, 19.2, 19.3, 19.4, 19.5.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from aws_cdk.assertions import Template

from src.api import authorizer as authorizer_mod
from src.api import handler as handler_mod
from src.common.api_models import QueryResponse

# Every test in this module belongs to the offline scope (Req 14.1/19.1). Applied at
# module scope so the whole file is selectable with ``-m offline``.
pytestmark = pytest.mark.offline


# ---------------------------------------------------------------------------
# Shared test doubles and fixtures
# ---------------------------------------------------------------------------

# A deterministic expected token. Not a real secret; only used to drive the
# constant-time comparison in the authorizer against a stubbed Secrets Manager read.
_EXPECTED_TOKEN = "unit-test-expected-token"

# Known retrieved chunks the mocked Retrieve client returns. The valid-query assertions
# check that every response source maps back to one of these.
_MOCK_RETRIEVE_RESULTS = [
    {
        "content": {"text": "Refunds are issued within 14 days of purchase."},
        "location": {"s3Location": {"uri": "s3://kb-docs/refund-policy.md"}},
        "score": 0.91,
        "metadata": {"x-amz-bedrock-kb-source-uri": "s3://kb-docs/refund-policy.md"},
    },
    {
        "content": {"text": "Billing questions go to billing@example.com."},
        "location": {"s3Location": {"uri": "s3://kb-docs/billing-faq.md"}},
        "score": 0.72,
        "metadata": {},
    },
]

# Known generated answer text the mocked Converse client returns.
_MOCK_ANSWER_TEXT = "Refunds are issued within 14 days of purchase."


class _StubSecretsClient:
    """Minimal Secrets Manager stub returning a fixed ``SecretString``."""

    def __init__(self, secret_string: str) -> None:
        self._secret_string = secret_string
        self.calls: list[dict[str, Any]] = []

    def get_secret_value(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"SecretString": self._secret_string}


class _SpyRetrieveClient:
    """bedrock-agent-runtime stub recording whether ``retrieve`` was called."""

    def __init__(self, results: list[dict[str, Any]]) -> None:
        self._results = results
        self.called = False

    def retrieve(self, **kwargs: Any) -> dict[str, Any]:
        self.called = True
        return {"retrievalResults": self._results}


class _SpyConverseClient:
    """bedrock-runtime stub recording whether ``converse`` was called."""

    def __init__(self, answer_text: str) -> None:
        self._answer_text = answer_text
        self.called = False

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.called = True
        return {
            "output": {"message": {"content": [{"text": self._answer_text}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": 10, "outputTokens": 8, "totalTokens": 18},
        }


@pytest.fixture(autouse=True)
def _reset_authorizer_module_cache() -> Any:
    """Reset the authorizer's module-scope caches around every test.

    The authorizer caches the boto3 client and the resolved token at module scope for
    the warm Lambda lifetime; reset both so each test starts from a cold state and one
    test's stub never leaks into another.
    """
    authorizer_mod._secrets_client = None
    authorizer_mod._cached_token = None
    yield
    authorizer_mod._secrets_client = None
    authorizer_mod._cached_token = None


@pytest.fixture
def query_config_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide the minimal env for ``get_config()`` and reset its module cache.

    ``KB_KNOWLEDGE_BASE_ID`` is required by ``QueryConfig``; set it (and a region) so the
    handler can build a valid config without touching AWS. The cached config in
    ``src.common.config`` is reset so this env is actually read.
    """
    import src.common.config as config_mod

    monkeypatch.setenv("KB_KNOWLEDGE_BASE_ID", "TESTKB123456")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setattr(config_mod, "_QUERY_CONFIG", None)
    yield
    monkeypatch.setattr(config_mod, "_QUERY_CONFIG", None)


def _make_query_event(body: Any, *, raw: bool = False) -> dict[str, Any]:
    """Build a payload-2.0 ``POST /query`` event with the given body.

    :param body: The body object (JSON-encoded here) or, when ``raw`` is True, the exact
        raw string to place in ``event["body"]`` (used for the invalid-JSON case).
    """
    return {
        "routeKey": "POST /query",
        "requestContext": {"requestId": "test-request-id-123"},
        "body": body if raw else json.dumps(body),
    }


# ---------------------------------------------------------------------------
# Case 1: Unauthenticated -> 401
# ---------------------------------------------------------------------------


def test_query_route_is_protected_by_authorizer_with_authorization_identity_source(
    query_synth_template: Template,
) -> None:
    """POST /query is guarded by a REQUEST authorizer keyed on the Authorization header.

    A missing ``Authorization`` header is 401'd by API Gateway before any Lambda runs
    because the authorizer's identity source is ``$request.header.Authorization`` (Req
    19.2). Assert (a) an authorizer exists with exactly that identity source, and (b) the
    POST /query route references it with authorization type CUSTOM.
    """
    # (a) The authorizer resource declares the Authorization-header identity source.
    query_synth_template.has_resource_properties(
        "AWS::ApiGatewayV2::Authorizer",
        {
            "AuthorizerType": "REQUEST",
            "IdentitySource": ["$request.header.Authorization"],
        },
    )

    # (b) The POST /query route is protected (CUSTOM authorization + an authorizer ref),
    # while GET /health is not. Inspect the synthesized routes directly.
    routes = query_synth_template.find_resources("AWS::ApiGatewayV2::Route")
    query_routes = [
        props
        for props in routes.values()
        if props.get("Properties", {}).get("RouteKey") == "POST /query"
    ]
    assert len(query_routes) == 1, "expected exactly one POST /query route"
    query_props = query_routes[0]["Properties"]
    assert query_props.get("AuthorizationType") == "CUSTOM"
    assert "AuthorizerId" in query_props

    health_routes = [
        props
        for props in routes.values()
        if props.get("Properties", {}).get("RouteKey") == "GET /health"
    ]
    assert len(health_routes) == 1, "expected exactly one GET /health route"
    health_props = health_routes[0]["Properties"]
    # Public health route must NOT carry a custom authorizer (Req 2.3).
    assert health_props.get("AuthorizationType", "NONE") != "CUSTOM"
    assert "AuthorizerId" not in health_props


def test_authorizer_denies_missing_authorization_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The authorizer unit returns isAuthorized:false for a missing/empty header (Req 19.2).

    Defensive check backing the API Gateway 401: even if invoked with no Authorization
    header, the authorizer denies. The Secrets Manager read is stubbed so no AWS call is
    made (and here it should not even be reached, since there is no presented token).
    """
    stub = _StubSecretsClient(_EXPECTED_TOKEN)
    monkeypatch.setattr(authorizer_mod, "_get_secrets_client", lambda: stub)
    monkeypatch.setenv(authorizer_mod._TOKEN_SECRET_ARN_ENV, "arn:aws:secretsmanager:x")

    # No headers at all.
    assert authorizer_mod.handler({}, None) == {"isAuthorized": False}
    # Present but empty Authorization header.
    empty_header_event = {"headers": {"Authorization": "   "}}
    assert authorizer_mod.handler(empty_header_event, None) == {"isAuthorized": False}
    # A bearer scheme with no value.
    bearer_only_event = {"headers": {"authorization": "Bearer"}}
    assert authorizer_mod.handler(bearer_only_event, None) == {"isAuthorized": False}


# ---------------------------------------------------------------------------
# Case 2: Invalid token -> authorizer false; valid token -> authorizer true
# ---------------------------------------------------------------------------


def test_authorizer_denies_invalid_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """A present-but-wrong bearer token yields isAuthorized:false (Req 19.2).

    The stubbed secret returns the expected token; the presented token differs, so the
    constant-time comparison fails and the authorizer denies.
    """
    stub = _StubSecretsClient(_EXPECTED_TOKEN)
    monkeypatch.setattr(authorizer_mod, "_get_secrets_client", lambda: stub)
    monkeypatch.setenv(authorizer_mod._TOKEN_SECRET_ARN_ENV, "arn:aws:secretsmanager:x")

    event = {"headers": {"Authorization": "Bearer a-different-wrong-token"}}
    assert authorizer_mod.handler(event, None) == {"isAuthorized": False}


def test_authorizer_allows_valid_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """A matching bearer token yields isAuthorized:true (positive control for Req 19.2).

    Confirms the deny cases above are genuine (the authorizer can say yes), using the same
    stubbed Secrets read so no AWS call occurs.
    """
    stub = _StubSecretsClient(_EXPECTED_TOKEN)
    monkeypatch.setattr(authorizer_mod, "_get_secrets_client", lambda: stub)
    monkeypatch.setenv(authorizer_mod._TOKEN_SECRET_ARN_ENV, "arn:aws:secretsmanager:x")

    event = {"headers": {"Authorization": f"Bearer {_EXPECTED_TOKEN}"}}
    assert authorizer_mod.handler(event, None) == {"isAuthorized": True}


# ---------------------------------------------------------------------------
# Case 3: Invalid payload -> 400 with NO Bedrock call
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "raw", "expected_field"),
    [
        pytest.param("{not valid json", True, "body", id="invalid-json"),
        pytest.param({"top_k": 5}, False, "question", id="missing-question"),
        pytest.param({"question": "   "}, False, "question", id="blank-question"),
        pytest.param({"question": "hi", "top_k": 0}, False, "top_k", id="top_k-too-low"),
        pytest.param({"question": "hi", "top_k": 11}, False, "top_k", id="top_k-too-high"),
        pytest.param(
            {"question": "x" * 5000}, False, "question", id="question-too-long"
        ),
    ],
)
def test_invalid_payload_returns_400_and_never_calls_bedrock(
    monkeypatch: pytest.MonkeyPatch,
    query_config_env: None,
    body: Any,
    raw: bool,
    expected_field: str,
) -> None:
    """Invalid payloads return 400 naming the field, with NO Retrieve/Converse call.

    Covers invalid JSON, missing/blank question, out-of-range top_k (0 and 11), and an
    over-length question (Req 19.3). The mocked Retrieve and Converse clients are wired
    into the RAG service via injection; asserting neither was called proves invalid input
    never reaches Bedrock (Req 19.4, Correctness Property 4).
    """
    retrieve_spy = _SpyRetrieveClient(_MOCK_RETRIEVE_RESULTS)
    converse_spy = _SpyConverseClient(_MOCK_ANSWER_TEXT)

    # Inject the spy clients at the service seam so the handler's answer_query would use
    # them IF it ever got past validation. It must not.
    _patch_answer_query_clients(monkeypatch, retrieve_spy, converse_spy)

    event = _make_query_event(body, raw=raw)
    response = handler_mod.handler(event, None)

    assert response["statusCode"] == 400
    payload = json.loads(response["body"])
    assert "error" in payload
    assert payload["request_id"] == "test-request-id-123"
    # The error message names the offending field (Req 5.4/5.5/5.7).
    assert expected_field in payload["error"] or expected_field == "body"

    # The critical property: no Bedrock call was made on any 400 path (Req 19.4).
    assert retrieve_spy.called is False, "Retrieve must not be called on invalid input"
    assert converse_spy.called is False, "Converse must not be called on invalid input"


# ---------------------------------------------------------------------------
# Case 4: Valid query -> 200, schema-conforming, sources match mocked chunks
# ---------------------------------------------------------------------------


def test_valid_query_returns_schema_conforming_response_with_matching_sources(
    monkeypatch: pytest.MonkeyPatch,
    query_config_env: None,
) -> None:
    """A valid query returns 200 whose body validates against QueryResponse (Req 19.5).

    Retrieve is mocked to return known chunks and Converse to return known text. The
    response body must parse into ``QueryResponse`` (schema conformance), and every source
    must correspond to one of the mocked retrieved chunks (Correctness Property 1: sources
    are actually retrieved, never fabricated).
    """
    retrieve_spy = _SpyRetrieveClient(_MOCK_RETRIEVE_RESULTS)
    converse_spy = _SpyConverseClient(_MOCK_ANSWER_TEXT)
    _patch_answer_query_clients(monkeypatch, retrieve_spy, converse_spy)

    event = _make_query_event({"question": "How long do refunds take?", "top_k": 2})
    response = handler_mod.handler(event, None)

    assert response["statusCode"] == 200
    # Body validates against the documented schema (raises if it does not).
    parsed = QueryResponse.model_validate_json(response["body"])

    # Both Bedrock steps were exercised for a sufficient-context query.
    assert retrieve_spy.called is True
    assert converse_spy.called is True

    # The answer is the mocked generation text.
    assert parsed.answer == _MOCK_ANSWER_TEXT

    # Confidence is the clamped top score, within [0, 1] (schema already enforces bounds).
    assert 0.0 <= parsed.confidence <= 1.0

    # Every source corresponds to a mocked retrieved chunk (Req 19.5, Property 1).
    expected_locations = {r["location"]["s3Location"]["uri"] for r in _MOCK_RETRIEVE_RESULTS}
    expected_excerpts = {r["content"]["text"] for r in _MOCK_RETRIEVE_RESULTS}
    assert len(parsed.sources) == len(_MOCK_RETRIEVE_RESULTS)
    for source in parsed.sources:
        assert source.location in expected_locations
        assert source.excerpt in expected_excerpts

    # Metadata carries the request id and the real retrieval strategy.
    assert parsed.metadata.request_id == "test-request-id-123"
    assert parsed.metadata.retrieval_strategy == "bedrock-kb-s3vectors"


# ---------------------------------------------------------------------------
# Injection helper
# ---------------------------------------------------------------------------


def _patch_answer_query_clients(
    monkeypatch: pytest.MonkeyPatch,
    retrieve_client: _SpyRetrieveClient,
    converse_client: _SpyConverseClient,
) -> None:
    """Route the handler's ``answer_query`` call through injected boto3 stubs.

    The handler calls ``src.rag.service.answer_query(cfg, question, top_k, request_id)``
    without a ``clients`` argument (production path). To mock at the correct seam without a
    real AWS call, wrap the real ``answer_query`` so it is always invoked with a
    ``RagClients`` carrying the stub clients. ``retrieve`` and ``generate`` accept these
    via their ``client=`` parameter, so no boto3 client is ever created and no credentials
    are needed.
    """
    from src.rag.service import RagClients
    from src.rag.service import answer_query as real_answer_query

    injected = RagClients(retrieval=retrieve_client, generation=converse_client)

    def _wrapped(cfg: Any, question: str, top_k: int, request_id: str, clients: Any = None) -> Any:
        return real_answer_query(cfg, question, top_k, request_id, clients=injected)

    # The handler imported ``answer_query`` by name into its module namespace, so patch it
    # there (the seam the handler actually calls).
    monkeypatch.setattr(handler_mod, "answer_query", _wrapped)
