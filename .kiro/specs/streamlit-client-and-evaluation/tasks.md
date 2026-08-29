# Implementation Plan: Streamlit Client and Evaluation (Spec 3)

## Overview

This plan implements the local Streamlit reviewer client and the lightweight evaluation
deliverable from `design.md`. It adds **no AWS infrastructure**: no CDK stack, no backend, no
change to the Spec 2 API contract. The client is a thin, resilient presentation layer that
runs on the reviewer's machine and speaks only to the deployed Spec 2 `Query_Api` over HTTPS,
holding only `API_BASE_URL` and `API_TOKEN`.

Build sequence: dependency wiring → `streamlit/config.py` (env config) → `streamlit/api_client.py`
(transport, bounded timeouts, `TransportError`, `HttpResult`) → `streamlit/outcomes.py` (pure
classification reusing the Spec 2 `QueryResponse` model) → `streamlit/app.py` (Streamlit UI
dispatching on `outcome.kind`) → offline tests → evaluation dataset + `docs/evaluation.md`
(+ optional `scripts/run_eval.py`) → README consolidation (Req 14.6–14.9, Req 16). Each step
is wired into the previous one so no code is orphaned.

Scope is fixed by the requirements and design. Two just-applied design corrections are treated
as settled and MUST NOT be re-decided:

- A 200 body whose `sources` are invalid or incomplete fails `QueryResponse` validation and is
  classified `MALFORMED_RESPONSE` — **no partial source rendering**.
- Insufficient-context detection is **fixed** as `confidence == 0.0` AND `sources == []`,
  matching the current Spec 2 behavior (the relevance threshold is disabled). Do NOT add a
  task to tune this predicate.

Implementation language is **Python 3.13** (the design and code samples are Python throughout;
the client reuses the Spec 2 Pydantic models via `from src.common.api_models import ...`).

Test scope (Req 15): all client tests are **offline/unit** under `tests/offline/` with the
existing `offline` marker — no network, no AWS, Streamlit never driven. The HTTP layer is
exercised with a **stubbed `requests`**. `hypothesis` (already a dev dependency) implements the
seven correctness properties at ≥100 iterations. The live end-to-end query and evidence
capture are **manual** developer/reviewer steps (the deployed API + Bedrock and a readable
token are required and are not available to the offline suite).

Correctness Properties 1–7 come from the design's "Correctness Properties" section; the
optional test sub-tasks below reference the property each verifies.

## Tasks

- [x] 1. Dependency wiring for the client
  - [x] 1.1 Add `streamlit` to the project dependencies
    - Add a pinned `streamlit` entry to `requirements.txt` (the client is a runtime
      deliverable a reviewer runs locally); keep the list minimal. `requests` is already
      present and is reused as the HTTP client. Do not add any AWS SDK to the client path.
    - _Requirements: 2.3_

- [x] 2. Local configuration (`streamlit/config.py`)
  - [x] 2.1 Implement env-config readers and presence checks
    - Create `streamlit/config.py` with `get_base_url(env=None)`, `get_token(env=None)`,
      `base_url_present(env=None)`, `token_present(env=None)` reading only `API_BASE_URL` /
      `API_TOKEN` from the environment (default to `os.environ`, injectable dict for tests).
      Treat absent, empty, or whitespace-only values as not present. No AWS region/profile/
      credential is read. No `streamlit` import. No hardcoded secret anywhere.
    - _Requirements: 1.1, 1.2, 1.3, 1.5, 1.6, 2.4_

- [x] 3. Transport layer (`streamlit/api_client.py`)
  - [x] 3.1 Implement `build_url` and the `HttpResult` / `TransportError` types
    - Create `streamlit/api_client.py` with `DEFAULT_TIMEOUT = (5, 30)`, `TransportError`,
      a small `HttpResult` value object (`status_code: int`, `json: Any | None`,
      `raw_text_len: int`), and `build_url(base_url, path)` implemented as
      `base_url.rstrip("/") + "/" + path.lstrip("/")` so any number of trailing slashes never
      produces a duplicate separator. No `streamlit` import.
    - _Requirements: 1.7_

  - [ ]* 3.2 Property test for `build_url`
    - **Property 1: Trailing-slash-safe URL join**
    - **Validates: Requirements 1.7**
    - hypothesis, ≥100 iterations, over base URLs with random trailing-slash counts and the
      `health` / `query` paths (with/without leading slash): result has exactly one separator
      and equals the normalized join. Tag with the design property comment.

  - [x] 3.3 Implement `health()` and `query()` over stubbable `requests`
    - `health(base_url, *, timeout=DEFAULT_TIMEOUT)` sends `GET /health` with **no**
      `Authorization` header and a bounded timeout, returning `HttpResult`.
      `query(base_url, token, question, top_k=None, *, timeout=DEFAULT_TIMEOUT)` sends
      `POST /query` with `Authorization: Bearer <token>`, `Content-Type: application/json`, a
      JSON body `{"question": ...}` plus `"top_k"` only when supplied, and a bounded timeout.
      Catch `requests` connection errors/timeouts (and any other `RequestException`) and
      re-raise as `TransportError` without leaking a stack trace. Return the raw status/body as
      `HttpResult`; do not decide success vs error here. Reference `requests` so tests can stub
      `requests.get`/`requests.post` (or an injected session).
    - _Requirements: 2.1, 2.6, 3.1, 3.4, 4.2, 4.4, 4.5, 4.6, 9.6_

  - [ ]* 3.4 Property test for bearer-credential handling
    - **Property 6: A present token is always sent as a bearer credential on POST /query**
    - **Validates: Requirements 2.6, 3.1**
    - hypothesis, ≥100 iterations, over non-empty tokens with a stubbed `requests`:
      `query` sends `Authorization: Bearer <token>`; `health` sends no `Authorization` header.

- [x] 4. Response classification (`streamlit/outcomes.py`)
  - [x] 4.1 Implement `OutcomeKind`, `ClientOutcome`, and `classify_health`
    - Create `streamlit/outcomes.py` with the `OutcomeKind` str-enum (HEALTHY, UNHEALTHY,
      SUCCESS, INSUFFICIENT_CONTEXT, MALFORMED_RESPONSE, AUTH_MISSING, AUTH_INVALID,
      INVALID_REQUEST, UPSTREAM_FAILURE, INTERNAL_ERROR, CONNECTIVITY) and the frozen
      `ClientOutcome` dataclass (`kind`, `message`, `response=None`, `request_id=None`,
      `shows_answer=False`). Implement `classify_health(result, error)`: 200 → HEALTHY;
      any other status or a `TransportError` → UNHEALTHY; never raises. No `streamlit`/
      `requests` import. Messages are fixed, safe strings (no token/trace/AWS id).
    - _Requirements: 3.2, 3.3, 9.7_

  - [ ]* 4.2 Property test for health classification
    - **Property 7: Health status maps cleanly to healthy/unhealthy**
    - **Validates: Requirements 3.2, 3.3**
    - hypothesis, ≥100 iterations, over statuses and simulated transport errors: HEALTHY iff
      status 200, else UNHEALTHY; never presents a failure as a successful answer.

  - [x] 4.3 Implement `classify_query` reusing the Spec 2 `QueryResponse` model
    - Add `classify_query(result, error)` mapping every documented result per the design's
      Error-Handling table: `TransportError` → CONNECTIVITY; 401 → AUTH_MISSING; 403 →
      AUTH_INVALID; 400 → INVALID_REQUEST; 502 → UPSTREAM_FAILURE; 500 → INTERNAL_ERROR;
      200 → parse with `QueryResponse.model_validate(result.json)` (import
      `from src.common.api_models import QueryResponse`), a `ValidationError` or non-JSON body
      → MALFORMED_RESPONSE; a valid 200 → INSUFFICIENT_CONTEXT when `confidence == 0.0` AND
      `sources == []`, else SUCCESS. Set `shows_answer=True` only for SUCCESS /
      INSUFFICIENT_CONTEXT and attach the parsed `response`. Extract `request_id` from
      `metadata.request_id` on success and from the JSON error body for 400/502/500 when
      present; leave `None` for 401/403. Fixed safe messages; never echo the raw body. Never
      raises.
    - _Requirements: 5.1, 5.2, 5.3, 6.1, 6.2, 6.3, 8.5, 9.1, 9.2, 9.3, 9.4, 9.5, 9.7, 10.1, 10.2_

  - [ ]* 4.4 Property test — no outcome fabricates an answer or a source
    - **Property 2: No client outcome fabricates an answer or a source**
    - **Validates: Requirements 5.3, 6.3, 7.3, 10.2**
    - hypothesis, ≥100 iterations, over generated valid/malformed 200 bodies: rendered answer
      and sources equal those carried by the parsed `QueryResponse` (empty for every
      non-success-family outcome); a 200 failing validation yields no answer.

  - [ ]* 4.5 Property test — exhaustive distinct outcome mapping
    - **Property 3: Every documented API result maps to exactly one distinct outcome, and only the success family renders an answer**
    - **Validates: Requirements 5.1, 5.2, 6.1, 6.2, 9.1, 9.2, 9.3, 9.4, 9.5, 9.6**
    - hypothesis, ≥100 iterations, over the documented statuses/exceptions: exactly one
      `OutcomeKind`, the kinds are pairwise distinct, and `shows_answer` is True iff SUCCESS or
      INSUFFICIENT_CONTEXT.

  - [ ]* 4.6 Property test — token never leaks through an outcome
    - **Property 4: The token never appears in rendered output, logs, or disk**
    - **Validates: Requirements 2.4, 9.7**
    - hypothesis, ≥100 iterations, over token values and classified outcomes: the token
      substring never appears in `message` or any renderer-derived field; messages come from
      the fixed safe set and never echo the raw body.

- [x] 5. Streamlit UI (`streamlit/app.py`)
  - [x] 5.1 Implement the app: config gate, health control, question input, outcome dispatch
    - Create `streamlit/app.py` (the only module importing `streamlit`). Wire `config`,
      `api_client`, and `outcomes` together with all decisions delegated to the classifier:
      - Config gate: on start, if `API_BASE_URL` is missing/empty show a config error naming
        `API_BASE_URL` and send nothing (Req 1.4); on submit, if `API_TOKEN` is missing/empty
        show a config error naming `API_TOKEN` and do not POST (Req 1.5).
      - Health control: a button calling `health()` then `classify_health(...)`, rendering a
        distinct healthy/unhealthy indicator (Req 3.2, 3.3).
      - Question input + submit; blank/whitespace-only input shows a validation message and
        sends nothing (Req 4.3). Per the design's default-to-omit decision, do **not** expose a
        `top_k` control so the API default applies (Req 4.5); leave `top_k` omitted. Show a
        spinner while the request is pending (Req 4.6).
      - Dispatch on `outcome.kind`: for SUCCESS / INSUFFICIENT_CONTEXT render `answer` as a
        normal successful result (insufficient-context labeled as an honest grounded-negative,
        not an error); render each `response.sources` element with `document_id`, `location`,
        `score`, `excerpt`, and "no sources returned" for an empty array; render `confidence`
        labeled as a retrieval-grounding signal (never a calibrated probability) plus
        `metadata.request_id`/`model`/`retrieval_strategy`/`latency_ms`; for error outcomes
        render the fixed safe message and any `request_id`, returning control to the input for
        retry. No unhandled exception escapes the outcome mapping.
    - _Requirements: 1.4, 1.5, 2.1, 2.5, 3.1, 4.1, 4.3, 4.5, 4.6, 5.1, 5.2, 6.1, 6.4, 7.1, 7.2, 7.3, 7.4, 8.1, 8.2, 8.3, 8.4, 8.5, 9.7, 10.1_

  - [ ]* 5.2 Property test — submit preconditions block POST
    - **Property 5: No POST /query is issued when the token is missing or the question is blank**
    - **Validates: Requirements 1.5, 4.3**
    - hypothesis, ≥100 iterations, over missing/empty/whitespace tokens and whitespace-only
      questions, exercising the extracted submit-precondition guard with a stubbed session that
      records POSTs: zero POSTs unless both the token is present and the question is non-blank.

- [ ] 6. Checkpoint — client modules complete, offline tests pass
  - Ensure the client imports cleanly, `classify_*` never raises, and the offline client tests
    (mandatory + any property tests written so far) pass with no network/AWS call. Ask the user
    if questions arise.
  - _Requirements: 15.1_

- [x] 7. Mandatory offline client tests (`tests/offline/`)
  - [x] 7.1 Successful 200 rendering test (stubbed `requests`)
    - Assert a valid `QueryResponse` 200 classifies as SUCCESS and the answer, sources,
      confidence, and `request_id` are surfaced — no AWS/network call. Use the `offline` marker.
    - _Requirements: 15.1_

  - [x] 7.2 Insufficient-context 200 test
    - A grounded-negative 200 (`confidence == 0.0`, `sources == []`) classifies as
      INSUFFICIENT_CONTEXT (success-family, `shows_answer=True`), not an error.
    - _Requirements: 15.2_

  - [x] 7.3 Distinct error-mapping test
    - 401, 403, 400, 502, 500 each map to a distinct `OutcomeKind`, and none has
      `shows_answer=True`.
    - _Requirements: 15.3_

  - [x] 7.4 Missing-token-blocks-POST test
    - With `API_TOKEN` absent/empty (injected env), the submit-precondition guard issues no
      `POST /query` (stubbed session records zero POSTs).
    - _Requirements: 15.4_

  - [x] 7.5 Connectivity/timeout resilience test
    - A simulated timeout/connection error surfaces as `TransportError` and classifies as
      CONNECTIVITY (distinct message); the classifier returns normally so another question can
      be submitted.
    - _Requirements: 15.5_

  - [x] 7.6 Malformed-200 test
    - A 200 whose body is invalid JSON or fails `QueryResponse` validation (including an
      invalid/incomplete source) classifies as MALFORMED_RESPONSE with no answer and no partial
      source rendering.
    - _Requirements: 5.3, 10.2_

- [x] 8. Evaluation dataset (`sample-docs/eval_questions.json`)
  - [x] 8.1 Reuse and extend the evaluation dataset in place
    - Edit the existing `sample-docs/eval_questions.json` (do not create a parallel file):
      keep 5–10 total questions with ≥2 `weak` entries; each `known` entry keeps its
      `expected_doc` (a `sample-docs/` source) and each `weak` entry keeps its `reason`
      (`absent`/`ambiguous`). The current eight questions already satisfy the bounds; add
      `known` entries only if more successful examples are wanted, keeping the total ≤10.
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6_

  - [x] 8.2 Dataset-shape test (`tests/offline/`)
    - Load `sample-docs/eval_questions.json` and assert 5–10 total questions with ≥2 weak
      examples, and that each `known` has `expected_doc` and each `weak` has `reason`.
    - _Requirements: 15.6_

- [x] 9. Evaluation documentation (`docs/evaluation.md`)
  - [x] 9.1 Create `docs/evaluation.md` with the table, procedure, and production notes
    - One row per dataset question; columns are the five Evaluation_Dimensions (answer grounded
      in documents, useful source returned, confidence reasonable, API response correct,
      Streamlit rendering correct) as a simple Markdown table. Each weak row records that the
      observed behavior was an `Insufficient_Context_Answer` or an otherwise safe
      non-hallucinated outcome. Add the reproducibility procedure: with `API_BASE_URL`/
      `API_TOKEN` set and Bedrock enabled, run each question through the Streamlit client (or
      the same `POST /query`) and fill the row from the observed response/rendering. End with a
      `Production_Evaluation_Notes` section listing larger datasets, retrieval metrics,
      answer-correctness evaluation, citation validation, LLM-as-a-judge, human feedback, and
      latency/cost monitoring, explicitly labeled proposed-not-implemented.
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 13.1, 13.2, 13.3_

  - [ ]* 9.2 Optional thin evaluation printer (`scripts/run_eval.py`)
    - A minimal helper that reads `sample-docs/eval_questions.json`, calls
      `streamlit.api_client.query` for each question, and prints the status + parsed fields to
      make filling the table faster. Not a scoring harness; no LLM-as-judge, no metrics
      computation.
    - _Requirements: 12.5_

- [ ] 10. README consolidation (final; edit `README.md` in place)
  - [ ] 10.1 Update the README for the complete three-spec implementation
    - Edit the single existing top-level `README.md` (no separate doc system; do not duplicate
      ADRs). Update the status line so all three specs read as implemented; add the Streamlit
      local setup (`API_BASE_URL`/`API_TOKEN` without printing the token, the
      `streamlit run streamlit/app.py` command) and the Streamlit-to-AWS end-to-end flow.
      Verify each Req 14.7 (a)–(o) item is present and current, filling gaps: overview &
      architecture (a); flow/diagram (b); AWS services + rationale/tradeoffs (c); CDK stack
      structure & deploy (d); local setup & env vars (e); `cdk synth`/`deploy`/Streamlit
      start/`cdk destroy` (f); the `GET /health` + `POST /query` contract (g); auth approach +
      how the client supplies the bearer token (h); RAG behavior — sample docs, KB retrieval,
      the separate Retrieve + GPT-OSS Converse flow, grounding, sources, the confidence signal
      and its limits, insufficient-context (i); the Streamlit-to-AWS flow (j); testing/
      validation (k); the evaluation summary linking `docs/evaluation.md` (l); known
      limitations & environment constraints (m); implemented vs proposed production
      improvements (n); security/observability/cost/scaling/operational tradeoffs (o).
      Summarize and **link** ADRs 0001/0002/0003 rather than reproducing them.
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8_

  - [ ] 10.2 Add the take-home narrative and the manual demo walkthrough
    - Add the Req 16 narrative to the README: (16.1) the main changes vs the `Reference_Project`
      and why; (16.2) how AI coding assistants/LLMs were used; (16.3) the verified data-egress
      statement — application data is sent only to AWS services (API Gateway, Lambda, Bedrock)
      and to no external, non-AWS API. Add the final demo/evidence walkthrough the reviewer runs
      **manually** to capture visual evidence (config the two env vars → start Streamlit →
      health check → ask a known question → observe answer/sources/confidence/request_id → ask a
      weak question → observe the insufficient-context result). Do **not** create a task
      requiring this agent to capture screenshots or recordings.
    - _Requirements: 14.9, 16.1, 16.2, 16.3, 16.4_

- [ ] 11. Final checkpoint — offline suite green; manual end-to-end demo documented
  - Ensure the full offline test suite passes (client mandatory tests + dataset-shape test +
    any property tests) with no network/AWS call and Streamlit not driven. Then, as a
    developer-run manual step, configure `API_BASE_URL`/`API_TOKEN` against the deployed
    Dev_Account API and run the documented Streamlit end-to-end demo to confirm a live grounded
    answer with sources; fill `docs/evaluation.md` from the observed results. Ask the user if
    questions arise.
  - _Requirements: 12.5, 14.3, 15.1_

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP; core
  implementation and documentation tasks are never optional. Per testing.md and Req 15, the
  mandatory verification is the small set in tasks 7.1–7.6 and 8.2; the seven property tests
  (3.2, 3.4, 4.2, 4.4, 4.5, 4.6, 5.2) are the cheap-and-useful additions (Req 15.7).
- Each correctness Property 1–7 maps to one property-test sub-task: P1 → 3.2; P6 → 3.4;
  P7 → 4.2; P2 → 4.4; P3 → 4.5; P4 → 4.6; P5 → 5.2.
- The client reuses the Spec 2 `QueryResponse`/`Source` models via
  `from src.common.api_models import QueryResponse` (repo root is on `sys.path`), so the client
  and API share one contract and cannot drift.
- All client tests are offline: no network, no AWS, Streamlit never driven; the HTTP layer is
  stubbed. The only human-run actions are the manual live end-to-end demo and the manual
  evidence capture — the deployed API + Bedrock and a readable token are required and are not
  available to the offline suite.
- No AWS infrastructure, CDK, or API-contract change is introduced (design "Out of Scope"): no
  streaming, no multi-page app, no chat memory, no document upload, no AWS SDK in the client,
  no implemented production evaluation systems.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "8.1"] },
    { "id": 1, "tasks": ["2.1", "3.1", "8.2"] },
    { "id": 2, "tasks": ["3.2", "3.3", "4.1"] },
    { "id": 3, "tasks": ["3.4", "4.2", "4.3"] },
    { "id": 4, "tasks": ["4.4", "4.5", "4.6", "5.1"] },
    { "id": 5, "tasks": ["5.2", "7.1", "7.2", "7.3", "7.4", "7.5", "7.6", "9.1"] },
    { "id": 6, "tasks": ["9.2", "10.1"] },
    { "id": 7, "tasks": ["10.2"] }
  ]
}
```
