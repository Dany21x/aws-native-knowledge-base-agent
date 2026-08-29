"""Streamlit reviewer client entrypoint for the AWS-Native Knowledge Base Agent.

This is the only module in the client that imports ``streamlit``. It wires the
three pure/transport modules together — ``config`` (env), ``api_client``
(transport), and ``outcomes`` (classification) — and renders the classified
result. All classification decisions are delegated to ``outcomes``; this module
contains no classification branching beyond a dispatch on ``outcome.kind``.

The client is a boundary, never an AWS principal (Req 2): it holds only
``API_BASE_URL`` / ``API_TOKEN``, imports no AWS SDK, and never calls Bedrock or
S3 directly. The token is used only as a bearer credential on ``POST /query`` and
is never displayed, logged, or written to disk.

Run it with ``streamlit run streamlit/app.py`` from the repository root.

Import note: the client package directory is itself named ``streamlit``, which
collides with the installed Streamlit library. When Streamlit runs this script,
``import streamlit`` resolves to the real library (needed for the ``st.*`` API),
so the sibling modules cannot be imported as ``streamlit.config`` / ``.api_client``
/ ``.outcomes``. They are loaded by file path instead (see ``_load_client_module``),
which is stable regardless of how ``streamlit`` resolves on ``sys.path``. The
three sibling modules are used unmodified.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from types import ModuleType

import streamlit as st

_CLIENT_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_CLIENT_DIR)

# The sibling modules import ``from src.common.api_models import ...`` and
# ``from streamlit.api_client import ...``; the repo root must be importable so
# ``src.*`` resolves when Streamlit runs the script.
if _REPO_ROOT not in sys.path:
    sys.path.append(_REPO_ROOT)


def _load_client_module(unique_name: str, filename: str) -> ModuleType:
    """Load a sibling client module by absolute file path.

    Loading by path sidesteps the package-name collision between this
    ``streamlit`` directory and the installed Streamlit library, so the modules
    resolve to their real files whether or not the real library occupies the
    ``streamlit`` name on ``sys.path``.
    """
    path = os.path.join(_CLIENT_DIR, filename)
    spec = importlib.util.spec_from_file_location(unique_name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise ImportError(f"Could not load client module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique_name] = module
    spec.loader.exec_module(module)
    return module


# Load ``api_client`` first and also register it under the name ``outcomes.py``
# imports it by (``streamlit.api_client``), so that module's internal import
# resolves to this same local file rather than the installed library.
api_client = _load_client_module("kb_client_api_client", "api_client.py")
sys.modules["streamlit.api_client"] = api_client
outcomes = _load_client_module("kb_client_outcomes", "outcomes.py")
config = _load_client_module("kb_client_config", "config.py")

ClientOutcome = outcomes.ClientOutcome
OutcomeKind = outcomes.OutcomeKind

# Session-state keys used to keep the last results visible across reruns.
_HEALTH_OUTCOME_KEY = "health_outcome"
_QUERY_OUTCOME_KEY = "query_outcome"

# The success family: the only kinds that render an answer (Req 5, 6).
_SUCCESS_FAMILY = frozenset({OutcomeKind.SUCCESS, OutcomeKind.INSUFFICIENT_CONTEXT})


def _run_health(base_url: str) -> ClientOutcome:
    """Call ``GET /health`` and classify the result.

    ``api_client.health`` raises ``TransportError`` rather than returning it, so
    the call is wrapped thinly: on failure the classifier is called with
    ``(None, exc)``, on success with ``(result, None)`` (Req 3.1-3.3).
    """
    try:
        result = api_client.health(base_url)
    except api_client.TransportError as exc:
        return outcomes.classify_health(None, exc)
    return outcomes.classify_health(result, None)


def _run_query(base_url: str, token: str, question: str) -> ClientOutcome:
    """Call ``POST /query`` and classify the result.

    ``top_k`` is intentionally omitted so the Query_Api applies its documented
    default (Req 4.5). Transport failures are wrapped thinly and turned into a
    classified outcome; no unhandled exception escapes the mapping (Req 10.1).
    """
    try:
        result = api_client.query(base_url, token, question)
    except api_client.TransportError as exc:
        return outcomes.classify_query(None, exc)
    return outcomes.classify_query(result, None)


def _render_sources(sources: list) -> None:
    """Render each retrieved source, or note that none were returned (Req 7).

    Only the sources carried by the parsed ``QueryResponse`` are shown; nothing
    is fabricated (Req 7.3). An empty array renders an explicit note (Req 7.4).
    """
    st.subheader("Sources")
    if not sources:
        st.info("No sources returned.")
        return
    for index, source in enumerate(sources, start=1):
        with st.container(border=True):
            st.markdown(f"**Source {index} — {source.document_id}**")
            st.caption(f"Location: {source.location}")
            st.caption(f"Retrieval score: {source.score}")
            st.write(source.excerpt)


def _render_answer(outcome: ClientOutcome) -> None:
    """Render a success-family outcome: answer, sources, confidence, metadata.

    Insufficient-context is an honest grounded-negative result, not an error
    (Req 6). Confidence is labeled as a retrieval-grounding signal, never a
    calibrated probability (Req 8.2).
    """
    response = outcome.response
    if outcome.kind is OutcomeKind.INSUFFICIENT_CONTEXT:
        st.warning(outcome.message)
    else:
        st.success(outcome.message)

    st.subheader("Answer")
    st.write(response.answer)

    _render_sources(response.sources)

    st.subheader("Confidence and metadata")
    st.metric("Confidence (retrieval-grounding signal)", f"{response.confidence:.2f}")
    st.caption(
        "Confidence is a retrieval-grounding signal, not a calibrated probability "
        "of answer correctness."
    )
    metadata = response.metadata
    st.caption(f"Request ID: {metadata.request_id}")
    st.caption(f"Model: {metadata.model}")
    st.caption(f"Retrieval strategy: {metadata.retrieval_strategy}")
    st.caption(f"Latency: {metadata.latency_ms} ms")


def _render_error(outcome: ClientOutcome) -> None:
    """Render a non-success outcome: the fixed safe message and any request id.

    The message is a fixed, safe string from the classifier; no token, stack
    trace, or AWS identifier is ever shown (Req 9.7, 2.5). Control returns to the
    input so the reviewer can retry without restarting (Req 10.1).
    """
    st.error(outcome.message)
    if outcome.request_id is not None:
        st.caption(f"Request ID: {outcome.request_id}")


def _render_query_outcome(outcome: ClientOutcome) -> None:
    """Dispatch on ``outcome.kind`` to render the classified query result.

    The only branching in the render path is this dispatch: the success family
    renders an answer, everything else renders a safe error (Req 5-10).
    """
    if outcome.kind in _SUCCESS_FAMILY:
        _render_answer(outcome)
    else:
        _render_error(outcome)


def main() -> None:
    """Draw the reviewer UI and wire config, transport, and classification."""
    st.set_page_config(page_title="Knowledge Base Agent", page_icon=":books:")
    st.title("AWS-Native Knowledge Base Agent")
    st.caption("Local reviewer client. Talks only to the deployed API over HTTPS.")

    # Config gate at startup: without API_BASE_URL nothing can be sent (Req 1.4).
    if not config.base_url_present():
        st.error(
            "Configuration error: API_BASE_URL is not set. "
            "Set the API_BASE_URL environment variable before starting the client."
        )
        return
    base_url = config.get_base_url()

    # --- Health control (Req 3) ---------------------------------------------
    st.header("Service health")
    if st.button("Check health"):
        with st.spinner("Checking service health..."):
            st.session_state[_HEALTH_OUTCOME_KEY] = _run_health(base_url)

    health_outcome = st.session_state.get(_HEALTH_OUTCOME_KEY)
    if health_outcome is not None:
        if health_outcome.kind is OutcomeKind.HEALTHY:
            st.success(health_outcome.message)
        else:
            st.error(health_outcome.message)

    # --- Question input + submit (Req 4) ------------------------------------
    st.header("Ask a question")
    question = st.text_input("Your question", key="question_input")
    submitted = st.button("Submit question")

    if submitted:
        # Blank/whitespace-only input is a validation error; send nothing (Req 4.3).
        if not question.strip():
            st.warning("Please enter a question before submitting.")
        # Submit-time token gate: without API_TOKEN, do not POST (Req 1.5).
        elif not config.token_present():
            st.error(
                "Configuration error: API_TOKEN is not set. "
                "Set the API_TOKEN environment variable to ask a question."
            )
        else:
            token = config.get_token()
            with st.spinner("Querying the knowledge base..."):
                st.session_state[_QUERY_OUTCOME_KEY] = _run_query(
                    base_url, token, question
                )

    query_outcome = st.session_state.get(_QUERY_OUTCOME_KEY)
    if query_outcome is not None:
        _render_query_outcome(query_outcome)


# Streamlit runs the script top-to-bottom; guard so a plain import (e.g. a
# compile/import check) does not draw the UI. ``st.runtime`` is present only when
# executed under ``streamlit run``.
if st.runtime.exists():
    main()
