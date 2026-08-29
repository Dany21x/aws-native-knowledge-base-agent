"""Mandatory offline Streamlit-client tests (spec 3, task 7.1-7.6).

These are the small, mandatory verification set required by Req 15.1-15.5 (plus the
malformed-200 case for Req 5.3 / 10.2). They run entirely offline: no network, no AWS,
and the Streamlit runtime is never driven. The HTTP layer is exercised with a stubbed
``requests`` (``requests.get`` / ``requests.post`` monkeypatched to return canned
responses or to raise, simulating a timeout / connection error), so ``api_client`` and
``outcomes`` are tested without opening a socket.

The client package lives under ``streamlit/`` (a namespace package on ``sys.path``; the
real Streamlit library is not what these modules import). The pure classifier
(``streamlit.outcomes``) and the transport layer (``streamlit.api_client``) are imported
directly and reuse the Spec 2 ``QueryResponse`` contract from ``src.common.api_models``,
so client and API share one definition.

``streamlit/app.py`` itself imports ``streamlit as st`` and draws UI, so it is not
imported here (Streamlit is never driven, per Req 15). The submit-precondition guard that
``app.py`` applies inline before a POST -- "token present AND question non-blank" -- is
mirrored faithfully in ``_should_submit`` below and exercised against the real
``streamlit.config`` module (task 7.4).

Design reference: ``.kiro/specs/streamlit-client-and-evaluation/design.md``
("Testing Strategy", "Error Handling" table). Requirements: 5.3, 10.2, 15.1-15.5.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import requests

from src.common.api_models import QueryResponse

# ---------------------------------------------------------------------------
# Load the client modules by file path.
#
# The client package lives under ``streamlit/``, whose name collides with the
# installed Streamlit library (pinned in requirements.txt, so a reviewer has it).
# When the real library is installed, ``import streamlit.api_client`` resolves to
# the library and cannot see these sibling files -- the exact collision app.py
# documents and works around. Loading by absolute path is stable regardless of how
# ``streamlit`` resolves on ``sys.path`` and never drives the Streamlit runtime
# (app.py is intentionally not loaded here).
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLIENT_DIR = _REPO_ROOT / "streamlit"


def _load_client_module(unique_name: str, filename: str) -> ModuleType:
    """Load a sibling client module by absolute file path (mirrors app.py's loader)."""
    path = _CLIENT_DIR / filename
    spec = importlib.util.spec_from_file_location(unique_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique_name] = module
    spec.loader.exec_module(module)
    return module


# ``outcomes.py`` does ``from streamlit.api_client import HttpResult, TransportError``.
# Register the path-loaded api_client under that name first so outcomes resolves it to
# this local file rather than the installed library (same trick app.py uses).
api_client = _load_client_module("kb_client_api_client", "api_client.py")
sys.modules["streamlit.api_client"] = api_client
outcomes = _load_client_module("kb_client_outcomes", "outcomes.py")
config = _load_client_module("kb_client_config", "config.py")

HttpResult = api_client.HttpResult
TransportError = api_client.TransportError
ClientOutcome = outcomes.ClientOutcome
OutcomeKind = outcomes.OutcomeKind
classify_query = outcomes.classify_query

# Every test in this module belongs to the offline scope (Req 15). Applied at module
# scope so the whole file is selectable with ``-m offline`` and never touches AWS/network.
pytestmark = pytest.mark.offline


# ---------------------------------------------------------------------------
# Shared fixtures: canned response bodies and a stubbed ``requests``
# ---------------------------------------------------------------------------

# A deterministic, valid QueryResponse 200 body. Structure matches the Spec 2 contract
# (src/common/api_models.py) exactly so QueryResponse.model_validate accepts it.
_VALID_QUERY_BODY: dict[str, Any] = {
    "answer": "Refunds are issued within 14 days of purchase.",
    "confidence": 0.82,
    "sources": [
        {
            "document_id": "refund-policy.md",
            "location": "s3://kb-docs/refund-policy.md",
            "score": 0.91,
            "excerpt": "Refunds are issued within 14 days of purchase.",
        }
    ],
    "metadata": {
        "model": "openai.gpt-oss-20b-1:0",
        "retrieval_strategy": "bedrock-kb-s3vectors",
        "request_id": "req-success-123",
        "latency_ms": 1234,
    },
}

# A grounded-negative 200 body: the FIXED insufficient-context predicate is
# confidence == 0.0 AND sources == [] (Req 6). Do not tune this.
_INSUFFICIENT_CONTEXT_BODY: dict[str, Any] = {
    "answer": "The knowledge base does not contain enough information to answer this.",
    "confidence": 0.0,
    "sources": [],
    "metadata": {
        "model": "openai.gpt-oss-20b-1:0",
        "retrieval_strategy": "bedrock-kb-s3vectors",
        "request_id": "req-insufficient-456",
        "latency_ms": 987,
    },
}

# A base URL used only to build request paths; no socket is ever opened against it.
_BASE_URL = "https://example.invalid/prod"
_TOKEN = "unit-test-token-value"


class _FakeResponse:
    """A minimal stand-in for ``requests.Response`` used by the stubbed transport.

    ``api_client._to_result`` only calls ``.json()`` (raising ``ValueError`` on a
    non-JSON body), reads ``.status_code``, and reads ``.text``; this double supports
    exactly those.
    """

    def __init__(
        self, status_code: int, *, json_body: Any = None, text: str | None = None
    ) -> None:
        self.status_code = status_code
        self._json_body = json_body
        # ``raw_text_len`` is derived from ``.text``; keep it consistent with the body.
        if text is not None:
            self.text = text
        elif json_body is not None:
            import json as _json

            self.text = _json.dumps(json_body)
        else:
            self.text = ""

    def json(self) -> Any:
        if self._json_body is _NO_JSON:
            raise ValueError("not valid json")
        return self._json_body


# Sentinel marking a response whose body is not valid JSON (``.json()`` raises).
_NO_JSON = object()


# ---------------------------------------------------------------------------
# Task 7.1: Successful 200 rendering (stubbed requests) -- Req 15.1
# ---------------------------------------------------------------------------


def test_successful_200_classifies_as_success_and_surfaces_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid 200 QueryResponse classifies as SUCCESS and surfaces its fields (Req 15.1).

    ``requests.post`` is stubbed to return the canned valid body, so ``api_client.query``
    parses it into an ``HttpResult`` with no socket opened; the pure classifier then maps
    it to SUCCESS. The answer, sources, confidence, and request_id carried on the parsed
    ``QueryResponse`` / ``ClientOutcome`` are all present.
    """
    captured: dict[str, Any] = {}

    def _fake_post(url: str, **kwargs: Any) -> _FakeResponse:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _FakeResponse(200, json_body=_VALID_QUERY_BODY)

    monkeypatch.setattr(requests, "post", _fake_post)

    result = api_client.query(_BASE_URL, _TOKEN, "How long do refunds take?")
    outcome = classify_query(result, None)

    # The stub was used (no network); the bearer token was sent (Req 2.6).
    assert captured["url"] == "https://example.invalid/prod/query"
    assert captured["kwargs"]["headers"]["Authorization"] == f"Bearer {_TOKEN}"

    # SUCCESS is a success-family outcome that shows an answer.
    assert outcome.kind is OutcomeKind.SUCCESS
    assert outcome.shows_answer is True

    # Answer, sources, confidence, and request_id are all surfaced.
    parsed = outcome.response
    assert isinstance(parsed, QueryResponse)
    assert parsed.answer == _VALID_QUERY_BODY["answer"]
    assert parsed.confidence == 0.82
    assert len(parsed.sources) == 1
    assert parsed.sources[0].document_id == "refund-policy.md"
    assert outcome.request_id == "req-success-123"
    assert parsed.metadata.request_id == "req-success-123"


# ---------------------------------------------------------------------------
# Task 7.2: Insufficient-context 200 -- Req 15.2
# ---------------------------------------------------------------------------


def test_insufficient_context_200_is_success_family_not_error() -> None:
    """A grounded-negative 200 classifies as INSUFFICIENT_CONTEXT, not an error (Req 15.2).

    The FIXED predicate (confidence == 0.0 AND sources == []) is exercised directly
    through the pure classifier. INSUFFICIENT_CONTEXT is in the success family: it shows
    an answer and is not any error kind.
    """
    result = HttpResult(status_code=200, json=_INSUFFICIENT_CONTEXT_BODY, raw_text_len=200)
    outcome = classify_query(result, None)

    assert outcome.kind is OutcomeKind.INSUFFICIENT_CONTEXT
    assert outcome.shows_answer is True  # success-family, honest grounded-negative
    assert outcome.response is not None
    assert outcome.response.answer == _INSUFFICIENT_CONTEXT_BODY["answer"]
    assert outcome.response.confidence == 0.0
    assert outcome.response.sources == []
    assert outcome.request_id == "req-insufficient-456"

    # It is explicitly NOT presented as an error / connectivity / auth failure (Req 6.2).
    error_kinds = {
        OutcomeKind.MALFORMED_RESPONSE,
        OutcomeKind.AUTH_MISSING,
        OutcomeKind.AUTH_INVALID,
        OutcomeKind.INVALID_REQUEST,
        OutcomeKind.UPSTREAM_FAILURE,
        OutcomeKind.INTERNAL_ERROR,
        OutcomeKind.CONNECTIVITY,
    }
    assert outcome.kind not in error_kinds


# ---------------------------------------------------------------------------
# Task 7.3: Distinct error mapping -- Req 15.3
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status_code", "expected_kind"),
    [
        (401, OutcomeKind.AUTH_MISSING),
        (403, OutcomeKind.AUTH_INVALID),
        (400, OutcomeKind.INVALID_REQUEST),
        (502, OutcomeKind.UPSTREAM_FAILURE),
        (500, OutcomeKind.INTERNAL_ERROR),
    ],
)
def test_documented_error_statuses_map_to_expected_kind(
    status_code: int, expected_kind: OutcomeKind
) -> None:
    """Each documented error status maps to its expected OutcomeKind (Req 15.3)."""
    # A JSON error body carrying a request_id (Spec 2 handler errors for 400/502/500).
    body = {"error": "some_category", "request_id": f"req-{status_code}"}
    result = HttpResult(status_code=status_code, json=body, raw_text_len=64)
    outcome = classify_query(result, None)

    assert outcome.kind is expected_kind
    assert outcome.shows_answer is False  # no answer is ever shown for an error


def test_error_statuses_map_to_pairwise_distinct_kinds_and_show_no_answer() -> None:
    """401, 403, 400, 502, 500 map to five distinct kinds, none showing an answer (Req 15.3)."""
    statuses = [401, 403, 400, 502, 500]
    outcomes = [
        classify_query(HttpResult(status_code=s, json=None, raw_text_len=0), None)
        for s in statuses
    ]

    kinds = [o.kind for o in outcomes]
    # Pairwise distinct: five statuses -> five distinct OutcomeKinds.
    assert len(set(kinds)) == len(statuses)
    # None of the error outcomes shows an answer.
    assert all(o.shows_answer is False for o in outcomes)
    assert all(o.response is None for o in outcomes)


# ---------------------------------------------------------------------------
# Task 7.4: Missing token blocks POST -- Req 15.4
# ---------------------------------------------------------------------------


def _should_submit(env: dict[str, str], question: str) -> bool:
    """Mirror the submit-precondition guard ``app.py`` applies inline before a POST.

    ``app.py``'s ``main()`` sends ``POST /query`` only when the question is non-blank
    (``question.strip()``) AND the token is present (``config.token_present()``). This
    helper reproduces that exact conjunction against the real ``streamlit.config`` module
    with an injected ``env`` dict, so the guard is verified without driving Streamlit.
    """
    if not question.strip():
        return False
    if not config.token_present(env):
        return False
    return True


class _PostRecorder:
    """Records every ``requests.post`` call so a test can assert zero POSTs were issued."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append((url, kwargs))
        return _FakeResponse(200, json_body=_VALID_QUERY_BODY)


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"API_BASE_URL": _BASE_URL}, id="token-absent"),
        pytest.param({"API_BASE_URL": _BASE_URL, "API_TOKEN": ""}, id="token-empty"),
        pytest.param({"API_BASE_URL": _BASE_URL, "API_TOKEN": "   "}, id="token-whitespace"),
    ],
)
def test_missing_or_empty_token_blocks_post(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> None:
    """With API_TOKEN absent/empty/whitespace, the submit guard issues no POST (Req 15.4).

    A stubbed ``requests.post`` records every call. The guard must short-circuit before
    any transport call, so the recorder sees zero POSTs even for a non-blank question.
    """
    recorder = _PostRecorder()
    monkeypatch.setattr(requests, "post", recorder)

    question = "How long do refunds take?"
    assert _should_submit(env, question) is False

    # The guard blocked the submit; drive the transport only if the guard would allow it.
    if _should_submit(env, question):  # pragma: no cover - guard is False here
        api_client.query(config.get_base_url(env), config.get_token(env), question)

    assert recorder.calls == [], "no POST /query may be issued when the token is missing"


def test_present_token_and_nonblank_question_permits_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Positive control: with a present token and a non-blank question, a POST is issued.

    Confirms the missing-token assertion above is genuine (the guard can say yes), still
    entirely offline via the stubbed recorder.
    """
    recorder = _PostRecorder()
    monkeypatch.setattr(requests, "post", recorder)

    env = {"API_BASE_URL": _BASE_URL, "API_TOKEN": _TOKEN}
    question = "How long do refunds take?"

    assert _should_submit(env, question) is True
    if _should_submit(env, question):
        api_client.query(config.get_base_url(env), config.get_token(env), question)

    assert len(recorder.calls) == 1
    url, kwargs = recorder.calls[0]
    assert url == "https://example.invalid/prod/query"
    assert kwargs["headers"]["Authorization"] == f"Bearer {_TOKEN}"


# ---------------------------------------------------------------------------
# Task 7.5: Connectivity / timeout resilience -- Req 15.5
# ---------------------------------------------------------------------------


def test_timeout_surfaces_as_transport_error_then_classifies_connectivity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A simulated timeout becomes TransportError, then classifies as CONNECTIVITY (Req 15.5).

    ``requests.post`` is stubbed to raise ``requests.Timeout`` (a ``RequestException``).
    ``api_client.query`` wraps it as ``TransportError`` without leaking a stack trace; the
    classifier maps that to CONNECTIVITY with a distinct message and returns normally (does
    not raise), so another question can be submitted afterward.
    """

    def _raise_timeout(url: str, **kwargs: Any) -> Any:
        raise requests.Timeout("simulated read timeout")

    monkeypatch.setattr(requests, "post", _raise_timeout)

    with pytest.raises(TransportError):
        api_client.query(_BASE_URL, _TOKEN, "How long do refunds take?")

    # Mirror app.py's thin wrapping: on TransportError, classify with (None, error).
    try:
        api_client.query(_BASE_URL, _TOKEN, "How long do refunds take?")
        outcome = None  # pragma: no cover - the stub always raises
    except TransportError as exc:
        outcome = classify_query(None, exc)

    assert outcome is not None
    assert outcome.kind is OutcomeKind.CONNECTIVITY
    assert outcome.shows_answer is False
    # Distinct from every API-returned error message.
    assert outcome.message != ""

    # The classifier returned normally (did not raise): the client can accept another
    # question. Prove a subsequent successful classification still works.
    good = classify_query(
        HttpResult(status_code=200, json=_VALID_QUERY_BODY, raw_text_len=256), None
    )
    assert good.kind is OutcomeKind.SUCCESS


def test_connection_error_also_classifies_connectivity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A connection error (not a timeout) is likewise CONNECTIVITY (Req 15.5, 9.6)."""

    def _raise_conn_error(url: str, **kwargs: Any) -> Any:
        raise requests.ConnectionError("simulated connection refused")

    monkeypatch.setattr(requests, "get", _raise_conn_error)
    monkeypatch.setattr(requests, "post", _raise_conn_error)

    # health() wraps the connection error as TransportError (no stack trace leaks).
    with pytest.raises(TransportError):
        api_client.health(_BASE_URL)
    # query() wraps it identically.
    with pytest.raises(TransportError):
        api_client.query(_BASE_URL, _TOKEN, "q")

    # The classifier maps a transport failure to CONNECTIVITY on the query path.
    outcome = classify_query(None, TransportError("Could not reach the API."))
    assert outcome.kind is OutcomeKind.CONNECTIVITY


# ---------------------------------------------------------------------------
# Task 7.6: Malformed 200 -- Req 5.3, 10.2
# ---------------------------------------------------------------------------


def test_malformed_200_non_json_body_classifies_malformed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 200 whose body is not valid JSON classifies as MALFORMED_RESPONSE (Req 5.3, 10.2).

    ``requests.post`` returns a 200 whose ``.json()`` raises ``ValueError``; the transport
    records ``json=None``, and the classifier maps a JSON-less 200 to MALFORMED_RESPONSE
    with no answer.
    """

    def _fake_post(url: str, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse(200, json_body=_NO_JSON, text="<html>not json</html>")

    monkeypatch.setattr(requests, "post", _fake_post)

    result = api_client.query(_BASE_URL, _TOKEN, "How long do refunds take?")
    assert result.json is None  # transport detected the non-JSON body
    outcome = classify_query(result, None)

    assert outcome.kind is OutcomeKind.MALFORMED_RESPONSE
    assert outcome.shows_answer is False
    assert outcome.response is None  # no partial answer object


def test_malformed_200_invalid_source_fails_validation() -> None:
    """A 200 with an incomplete source fails QueryResponse validation -> MALFORMED (Req 5.3).

    The body is otherwise well-formed JSON, but one source object is missing the required
    ``excerpt`` field. Because the client reuses the strict Spec 2 ``Source`` model, this
    fails validation and is classified MALFORMED_RESPONSE -- no partial source rendering.
    """
    body_with_bad_source = {
        "answer": "Refunds are issued within 14 days.",
        "confidence": 0.7,
        "sources": [
            {
                "document_id": "refund-policy.md",
                "location": "s3://kb-docs/refund-policy.md",
                "score": 0.9,
                # "excerpt" is intentionally missing -> QueryResponse validation fails.
            }
        ],
        "metadata": {
            "model": "openai.gpt-oss-20b-1:0",
            "retrieval_strategy": "bedrock-kb-s3vectors",
            "request_id": "req-bad-source",
            "latency_ms": 100,
        },
    }
    result = HttpResult(status_code=200, json=body_with_bad_source, raw_text_len=256)
    outcome = classify_query(result, None)

    assert outcome.kind is OutcomeKind.MALFORMED_RESPONSE
    assert outcome.shows_answer is False
    assert outcome.response is None  # no partial rendering of the incomplete source


def test_malformed_200_missing_answer_field_fails_validation() -> None:
    """A 200 missing the required top-level ``answer`` field is MALFORMED (Req 5.3)."""
    body_missing_answer = {
        "confidence": 0.5,
        "sources": [],
        "metadata": {
            "model": "openai.gpt-oss-20b-1:0",
            "retrieval_strategy": "bedrock-kb-s3vectors",
            "request_id": "req-no-answer",
            "latency_ms": 50,
        },
    }
    result = HttpResult(status_code=200, json=body_missing_answer, raw_text_len=200)
    outcome = classify_query(result, None)

    assert outcome.kind is OutcomeKind.MALFORMED_RESPONSE
    assert outcome.shows_answer is False
    assert outcome.response is None
