"""Deployed authenticated query smoke test (Spec 2, task 9.1).

Exercises the full deployed path end-to-end: an authenticated ``POST /query`` against
the deployed HTTP API with an in-corpus question, asserting a 200 whose body conforms
to the ``QueryResponse`` contract with a non-empty ``answer`` and at least one source.

Skip guard (Req 19.1, 19.6)
---------------------------
The whole API scope SKIPS -- it does not fail -- when ``API_BASE_URL`` / ``API_TOKEN``
are absent (handled at collection time in ``conftest.py`` and defensively by the
``deployed_api`` fixture). This mirrors the Spec 1 skip-guard contract so a reviewer
enables the test by configuring exactly the two values a local client needs. When the
API is reachable but Bedrock invocation is blocked, the API returns a 502 upstream
dependency error; that is treated as a clean skip rather than a failure, so the test
never fails merely because model access is unavailable in the target account.

Schema validation reuses the ``QueryResponse`` Pydantic model (the single definition of
the response contract) rather than re-describing the schema here.

Requirements: 19.1, 19.6.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from src.common.api_models import QueryResponse
from tests.deployed.conftest import DeployedApi

# Path to the shared evaluation questions; the "known" set is answerable from the
# seeded corpus, so its first entry is a safe in-corpus question for the smoke test.
_EVAL_QUESTIONS_PATH = (
    pathlib.Path(__file__).resolve().parents[2] / "sample-docs" / "eval_questions.json"
)

# HTTP status the API returns when an upstream dependency (retrieval / Bedrock) fails
# (see src/api/handler.py error mapping). Treated as a clean skip: the API itself is
# healthy and authenticated, but model access is unavailable in the target account.
_UPSTREAM_DEPENDENCY_STATUS = 502

# Generous timeout: a cold Lambda plus a retrieval and a Bedrock Converse call.
_REQUEST_TIMEOUT_SECONDS = 60


def _first_in_corpus_question() -> str:
    """Return an in-corpus question from the shared evaluation set (``known`` list)."""
    data = json.loads(_EVAL_QUESTIONS_PATH.read_text(encoding="utf-8"))
    known = data.get("known") or []
    assert known, "eval_questions.json must contain at least one 'known' question"
    return known[0]["question"]


def test_authenticated_query_returns_grounded_response(
    deployed_api: DeployedApi,
) -> None:
    """Authenticated POST /query returns a 200 QueryResponse with answer and sources.

    Sends an in-corpus question with a valid bearer token and asserts the response is
    a schema-conforming ``QueryResponse`` with a non-empty ``answer`` and at least one
    source. If the API reports an upstream Bedrock/retrieval failure the test SKIPS,
    so unavailable model access never turns into a red test (Req 19.6).
    """
    # Imported lazily so a credential-free environment without `requests` installed
    # still collects and SKIPS cleanly (the skip guard fires before this line runs).
    import requests

    question = _first_in_corpus_question()
    url = f"{deployed_api.base_url}/query"
    headers = {
        "Authorization": f"Bearer {deployed_api.token}",
        "Content-Type": "application/json",
    }

    response = requests.post(
        url,
        headers=headers,
        json={"question": question},
        timeout=_REQUEST_TIMEOUT_SECONDS,
    )

    # A healthy, authenticated API that cannot reach Bedrock returns a 502 upstream
    # dependency error. Treat that as a clean skip rather than a failure.
    if response.status_code == _UPSTREAM_DEPENDENCY_STATUS:
        pytest.skip(
            "Query API reachable and authenticated, but the upstream Bedrock/retrieval "
            "dependency returned an error (model access likely unavailable in this "
            "account). Skipping rather than failing."
        )

    assert response.status_code == 200, (
        f"expected 200, got {response.status_code}: {response.text[:200]}"
    )

    # Reuse the response contract model for schema validation (no re-described schema).
    result = QueryResponse.model_validate(response.json())

    assert result.answer.strip(), "answer must be non-empty for an in-corpus question"
    assert len(result.sources) >= 1, "an in-corpus answer must return at least one source"
