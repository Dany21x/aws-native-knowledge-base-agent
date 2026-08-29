# Design Document

## Overview

This design turns the Spec 3 requirements into an implementation plan for the local
Streamlit reviewer client (`streamlit/app.py`) and the lightweight evaluation deliverable.
It is the last slice of the assessment and adds **no AWS infrastructure**: no CDK stack, no
backend, no change to the Spec 2 API contract. The client is a thin, resilient presentation
layer that runs on the reviewer's machine and speaks only to the deployed Spec 2
`Query_Api` over HTTPS.

Spec 3 sits on top of two implemented, deployed specs:

- **Spec 1 `knowledge-base-foundation`** — a Bedrock Knowledge Base backed by S3 Vectors,
  seeded with six sample B2B SaaS documents under `sample-docs/`, plus the known/weak
  question set `sample-docs/eval_questions.json` (six `known` + two `weak` = eight
  questions today).
- **Spec 2 `rag-query-api`** — a deployed API Gateway HTTP API with a public `GET /health`
  and a bearer-protected `POST /query` that runs the RAG workflow and returns the structured
  `QueryResponse` (`answer`, `confidence`, `sources[]`, `metadata`).

The runtime path this spec completes is the reviewer-facing end of the same pipeline:

```
Reviewer (browser)
  → Streamlit client (streamlit/app.py, local)
    → HTTPS + bearer token
      → API Gateway HTTP API (Spec 2)
        → Lambda Authorizer / Query Lambda → RAG → Bedrock
      ← structured JSON (QueryResponse | error)
    ← classified outcome
  ← rendered answer / sources / confidence / request_id  (or a distinct safe message)
```

Two guiding constraints from the requirements and steering shape every decision:

1. **The API contract is fixed and consumed as-is (Environment Constraints, Non-Goals).**
   The client does not modify the API; it reuses the Spec 2 `QueryResponse` Pydantic model
   from `src/common/api_models.py` to parse and validate the success body rather than
   redefining the schema. The repo already puts the repo root on `sys.path` for tests
   (`pyproject.toml` `pythonpath = [".", "infrastructure"]`), so the client imports the
   contract with `from src.common.api_models import QueryResponse, Source` — the same import
   path the handler and tests use, keeping the client and API on one definition.

2. **The client is a boundary, never an AWS principal (Req 2).** It holds only `API_BASE_URL`
   and `API_TOKEN`, uses `requests` for every call, imports no AWS SDK in the request path,
   and never calls Bedrock, S3, or the retrieval backend directly. The token is a bearer
   credential on `POST /query` only and is never displayed, logged, or written to disk.

The exit condition: a runnable local Streamlit client a reviewer configures with two env
vars and uses end-to-end against the deployed API; a completed `Evaluation_Table` over a
5–10 question dataset (with ≥2 weak examples) captured in `docs/`; and README consolidation
(Req 14.6–14.9, Req 16) that distinguishes implemented capabilities from proposed production
work.

### Data-egress fact verified for this design

Req 16.3 requires an accurate statement of where application data flows. Verified against
the implemented code before asserting it:

- The client's only outbound calls are `requests.get(.../health)` and
  `requests.post(.../query)` to `API_BASE_URL` (Req 2.1); it imports no boto3 and no
  third-party API client.
- The Spec 2 handler (`src/rag/*`) calls only Amazon Bedrock (`Retrieve`, `Converse`) — AWS
  services — with no non-AWS API client anywhere in the request path (confirmed in the Spec 2
  design and `src/rag`).
- ADR 0001 records that the selected backend (Bedrock KB + S3 Vectors) was chosen partly to
  keep document text inside AWS; the rejected Pinecone fallback is **not** in the
  implementation.

Therefore the README's Req 16.3 statement is: **application data is sent only to AWS services
(API Gateway, Lambda, Bedrock) and to no external, non-AWS API.** This is re-verified against
the implemented client and handler, not assumed.

## Architecture

### End-to-end flow

```mermaid
flowchart TB
    subgraph local["Reviewer's machine (no AWS credentials)"]
        rv["Reviewer (browser)"]
        subgraph app["streamlit/app.py"]
            ui["Rendering / UI (Streamlit widgets)"]
            client["api_client.py<br/>health() / query()"]
            classify["classify_* (pure)<br/>outcome mapping"]
        end
        cfg["Config from env:<br/>API_BASE_URL, API_TOKEN"]
    end

    subgraph aws["AWS (Spec 2, deployed, unchanged)"]
        api["API Gateway HTTP API"]
        authz["Lambda Authorizer"]
        qfn["Query Lambda → RAG → Bedrock"]
    end

    rv --> ui
    cfg --> app
    ui -->|"Check health"| client
    ui -->|"Ask question"| client
    client -->|"GET /health (no token)"| api
    client -->|"POST /query (Bearer token)"| api
    api --> authz
    authz --> qfn
    qfn -->|"200 QueryResponse / 4xx/5xx"| client
    client --> classify
    classify --> ui
    ui --> rv
```

The client never reaches AWS internals: it only knows the public URL and the token (Req 2.5).
`GET /health` is sent without a token (Req 3.1); `POST /query` carries the bearer token in the
`Authorization` header (Req 2.6).

### Module decomposition inside `streamlit/`

The whole client lives under `streamlit/` (structure.md). The design keeps three concerns
**separable enough to unit-test with a stubbed HTTP client, without running Streamlit or the
network** (Req 15) while staying deliberately small — a thin API-client module plus pure
classification/formatting helpers, with all Streamlit widget code in `app.py`. No framework,
no class hierarchy, no dependency-injection layer.

```
streamlit/
├── app.py            # Streamlit entrypoint: reads config, draws widgets, calls
│                     #   api_client + classifier, renders the outcome. The only module
│                     #   that imports `streamlit`.
├── api_client.py     # Transport: build_url(), health(), query(). Uses `requests` with
│                     #   bounded timeouts. Returns raw HTTP results / raises typed
│                     #   transport errors. No `streamlit` import.
├── outcomes.py       # Pure logic: the ClientOutcome result type + classify_health() and
│                     #   classify_query() that map (status, body/exception) → outcome.
│                     #   No `streamlit`, no `requests` call. Fully unit-testable.
└── config.py         # Read API_BASE_URL / API_TOKEN from env; validation helpers
                      #   (missing-URL, missing-token). No `streamlit` import.
```

Why this split:

- **Testability without Streamlit or the network.** `outcomes.py` is pure functions over a
  status code plus a parsed body (or a raised exception), so tests feed it literals. `api_client.py`
  is exercised with a **stubbed `requests`** (monkeypatched or an injected session) so no
  socket is opened and no AWS call happens (Req 15.1). Streamlit itself is never driven in
  tests; the UI is exercised only through these extracted functions (Testing Strategy).
- **Rendering stays in `app.py`.** Streamlit's `st.*` calls are inherently
  side-effect-on-a-running-server and are not unit-tested; keeping them in one thin module
  that delegates all decisions to `outcomes.py` means the untested surface has no branching
  logic worth testing.
- **Contract reuse, not redefinition.** `outcomes.py` parses a 200 body by constructing the
  Spec 2 `QueryResponse` (imported from `src.common.api_models`); a `pydantic.ValidationError`
  or JSON error becomes the malformed-response outcome (Req 5.3, 10.2) rather than a crash.

### Request/response sequence

```mermaid
sequenceDiagram
    participant R as Reviewer
    participant A as app.py
    participant C as api_client
    participant O as outcomes (pure)
    participant Q as Query_Api

    R->>A: enter question, submit
    A->>A: config.require_token() (Req 1.5)
    alt token missing/empty
        A-->>R: config error, no request sent (Req 1.5, 4.3-via-blank too)
    else token present, question non-blank
        A->>C: query(base_url, token, question, top_k)
        C->>Q: POST /query (Bearer, bounded timeout)
        Q-->>C: HTTP status + body  (or timeout/conn error)
        C-->>A: raw result / typed transport error
        A->>O: classify_query(status, body/exc)
        O-->>A: ClientOutcome(kind, answer?, response?, message, request_id?)
        A-->>R: render per outcome kind (Req 5-10)
    end
```

## Components and Interfaces

### `streamlit/config.py` — local configuration (Req 1, 2)

```python
def get_base_url(env: Mapping[str, str] | None = None) -> str | None: ...
def get_token(env: Mapping[str, str] | None = None) -> str | None: ...
def base_url_present(env=None) -> bool: ...   # Req 1.4 (startup)
def token_present(env=None) -> bool: ...      # Req 1.5 (on submit)
```

- Reads `API_BASE_URL` / `API_TOKEN` from the environment only (Req 1.1, 1.2); no AWS
  region/profile/credential is read or required (Req 1.3). `env` is injectable so tests pass
  a dict instead of mutating `os.environ`.
- No secret is hardcoded anywhere in `streamlit/` (Req 1.6, 2.4). The token value is returned
  to callers for use in the `Authorization` header only and is never rendered or logged.

### `streamlit/api_client.py` — transport (Req 1.7, 2, 3, 4, 9)

```python
DEFAULT_TIMEOUT = (5, 30)  # (connect, read) seconds; bounded (Req 3.4, 4.6)

class TransportError(Exception):        # connection failure or timeout (Req 3.3, 9.6)
    ...

def build_url(base_url: str, path: str) -> str: ...   # trailing-slash-safe (Req 1.7)

def health(base_url: str, *, timeout=DEFAULT_TIMEOUT) -> HttpResult: ...
def query(base_url: str, token: str, question: str, top_k: int | None = None,
          *, timeout=DEFAULT_TIMEOUT) -> HttpResult: ...
```

- `build_url` joins the base and path without duplicate slashes for any number of trailing
  slashes on `API_BASE_URL` (Req 1.7). Implemented with `base_url.rstrip("/") + "/" + path.lstrip("/")`.
- `health` sends `GET /health` with **no** `Authorization` header (Req 3.1) and a bounded
  timeout (Req 3.4).
- `query` sends `POST /query` with `Authorization: Bearer <token>`, `Content-Type:
  application/json`, a JSON body `{"question": ...}` plus `"top_k"` only when a value is
  supplied (Req 4.2, 4.4, 4.5, 2.6), and a bounded timeout (Req 4.6).
- A `requests` connection error or timeout is caught and re-raised as `TransportError`
  (never leaking a stack trace); any other `requests.RequestException` is likewise wrapped.
  The raw HTTP response (status + text/JSON) is returned as `HttpResult` for the classifier
  to interpret — `api_client` does not decide success vs error, it only transports.

`HttpResult` is a tiny value object: `status_code: int`, `json: Any | None` (parsed, or
`None` if the body was not JSON), `raw_text_len: int` (length only, so the classifier can
detect an empty/non-JSON body without holding large payloads).

### `streamlit/outcomes.py` — response classification (Req 5–10)

This is the deterministic core. It maps every documented API result to exactly one outcome so
rendering and tests are unambiguous.

```python
class OutcomeKind(str, Enum):
    HEALTHY = "healthy"                    # GET /health 200 (Req 3.2)
    UNHEALTHY = "unhealthy"                # GET /health non-200 / unreachable (Req 3.3)
    SUCCESS = "success"                    # POST 200, valid QueryResponse (Req 5.1)
    INSUFFICIENT_CONTEXT = "insufficient"  # POST 200, grounded-negative (Req 6) *
    MALFORMED_RESPONSE = "malformed"       # 200 but bad/invalid JSON (Req 5.3, 10.2)
    AUTH_MISSING = "auth_missing"          # 401 (Req 9.1)
    AUTH_INVALID = "auth_invalid"          # 403 (Req 9.2)
    INVALID_REQUEST = "invalid_request"    # 400 (Req 9.3)
    UPSTREAM_FAILURE = "upstream_failure"  # 502 (Req 9.4)
    INTERNAL_ERROR = "internal_error"      # 500 (Req 9.5)
    CONNECTIVITY = "connectivity"          # timeout / connection error (Req 9.6)

@dataclass(frozen=True)
class ClientOutcome:
    kind: OutcomeKind
    message: str                     # human-readable, safe (no token/trace/AWS id)
    response: QueryResponse | None = None   # populated for SUCCESS / INSUFFICIENT_CONTEXT
    request_id: str | None = None    # from metadata.request_id or error body request_id
    shows_answer: bool = False       # True only for SUCCESS / INSUFFICIENT_CONTEXT
```

\* **Insufficient-context is a SUCCESS-family outcome, not an error (Req 6).** It is a
distinct `kind` so rendering can label it honestly ("the knowledge base does not contain
enough information"), but it still carries a parsed `QueryResponse` and `shows_answer=True`.

```python
def classify_health(result: HttpResult | None, error: TransportError | None) -> ClientOutcome:
    # 200 → HEALTHY; anything else or a transport error → UNHEALTHY (Req 3.2, 3.3)

def classify_query(result: HttpResult | None, error: TransportError | None) -> ClientOutcome:
    # transport error            → CONNECTIVITY            (Req 9.6, 10.1)
    # 401/403/400/502/500        → the matching error kind (Req 9.1-9.5)
    # 200 + invalid QueryResponse→ MALFORMED_RESPONSE      (Req 5.3, 10.2)
    # 200 + valid QueryResponse  → SUCCESS or INSUFFICIENT_CONTEXT
```

**Success vs insufficient-context split (Req 6).** Both are HTTP 200 with a valid
`QueryResponse`. The classifier treats a 200 as `INSUFFICIENT_CONTEXT` when the response
carries the grounded-negative signal Spec 2 emits for that case — fixed as
`confidence == 0.0` **and** an empty `sources` array (`sources == []`) — and `SUCCESS`
otherwise. This matches the current Spec 2 implementation: the relevance threshold is
currently disabled, so Spec 2 returns the insufficient-context answer only for the
zero-retrieval case, with `confidence` 0.0 and an empty `sources` array. Both kinds render
the `answer`; the split only changes the label, so a false split can never fabricate or
hide an answer. A 200 whose body fails `QueryResponse` validation is `MALFORMED_RESPONSE`,
never a fabricated answer (Req 5.3).

**Error `request_id` extraction (Req 8.5, 9.3–9.5).** For 400/502/500 the classifier reads
`request_id` from the JSON error body when present (Spec 2 handler errors carry it) and leaves
it `None` for 401/403 (API Gateway default bodies may omit it). Messages are fixed, safe
strings per kind; the raw body is never echoed, so stack traces, secrets, and AWS ids cannot
leak (Req 9.7).

### Rendering in `streamlit/app.py` (Req 3, 5, 6, 7, 8, 9, 10)

`app.py` reads config, draws the widgets, calls `api_client` + `outcomes`, and renders the
returned `ClientOutcome`. It contains no classification branching beyond a dispatch on
`outcome.kind`:

- **Config gate.** On start, if `API_BASE_URL` is missing/empty, show a config error naming
  `API_BASE_URL` and send nothing (Req 1.4). On submit, if `API_TOKEN` is missing/empty, show
  a config error naming `API_TOKEN` and do not POST (Req 1.5).
- **Health control** (Req 3): a button that calls `health()` and shows a distinct
  healthy/unhealthy indicator (Req 3.2, 3.3).
- **Question input** (Req 4): a text input and submit control; blank/whitespace-only input
  shows a validation message and sends nothing (Req 4.3). An optional `top_k` control, if
  shown, is constrained to 1–10 (Req 4.4); when omitted the field is left out so the API
  default applies (Req 4.5). A spinner indicates a pending request (Req 4.6).
- **Answer** (Req 5, 6): for `SUCCESS` and `INSUFFICIENT_CONTEXT`, render `answer` as a normal
  result (insufficient-context labeled as an honest grounded-negative, not an error).
- **Sources** (Req 7): for each element of `response.sources`, show `document_id`, `location`,
  `score`, `excerpt`; an empty array renders "no sources returned" (Req 7.4). Because the
  client reuses the strict Spec 2 `Source` model, every element of a parsed
  `QueryResponse.sources` already has all required fields, so the renderer shows them
  directly. A 200 body whose sources are invalid or incomplete never reaches rendering: it
  fails `QueryResponse` validation and is classified `MALFORMED_RESPONSE` (see below).
  Because the parsed `QueryResponse.sources` is the only source of truth, nothing is
  fabricated (Req 7.3).
- **Confidence & metadata** (Req 8): show `confidence` labeled as a retrieval-grounding signal,
  never a calibrated probability (Req 8.2); show `metadata.request_id`, `metadata.model`,
  `metadata.retrieval_strategy`, `metadata.latency_ms` (Req 8.3, 8.4). For error outcomes that
  carry a `request_id`, show it alongside the error (Req 8.5).
- **Resilience** (Req 10): every outcome returns control to the input so the reviewer can
  retry without restarting; no unhandled exception escapes the outcome mapping (Req 10.1).

### Evaluation deliverable (Req 11, 12, 13)

- **Dataset — `sample-docs/eval_questions.json` (extended in place, Req 11).** The existing
  file already holds six `known` and two `weak` questions (eight total, within 5–10 and ≥2
  weak). The dataset **reuses and extends this same file** rather than creating a parallel set
  (Req 11.1): `known` entries keep their `expected_doc` (the supporting `Sample_Documents`
  source, Req 11.5) and `weak` entries keep their `reason` (`absent`/`ambiguous`, Req 11.6).
  If more successful examples are wanted, they are added to `known` with an `expected_doc`,
  keeping the total ≤10.
- **Table location and shape (Req 12).** The `Evaluation_Table` lives in the project
  documentation under `docs/` (structure.md: supporting docs live in `docs/`), as
  `docs/evaluation.md`. One row per dataset question (Req 12.1); columns are the five
  `Evaluation_Dimensions` (Req 12.2): *answer grounded in documents*, *useful source
  returned*, *confidence reasonable*, *API response correct*, *Streamlit rendering correct*.
  Each weak row records that the observed behavior was an `Insufficient_Context_Answer` or an
  otherwise safe non-hallucinated outcome (Req 12.3). The table is a simple Markdown table
  (Req 12.4).
- **Reproducibility (Req 12.5).** `docs/evaluation.md` documents the manual procedure: with
  `API_BASE_URL`/`API_TOKEN` set and Bedrock enabled in the target account, run each dataset
  question through the Streamlit client (or the same `POST /query`) and fill the row from the
  observed response and rendering. An **optional** small helper `scripts/run_eval.py` MAY
  print each question's raw API outcome to make filling the table faster — kept minimal (reads
  the dataset, calls `api_client.query`, prints status + parsed fields), not a scoring harness.
  No LLM-as-judge, no metrics computation.
- **Production evaluation notes (Req 13).** `docs/evaluation.md` ends with a
  `Production_Evaluation_Notes` section listing larger datasets, retrieval metrics,
  answer-correctness evaluation, citation validation, LLM-as-a-judge, human feedback, and
  latency/cost monitoring — explicitly labeled **proposed, not implemented** (Req 13.1–13.3).

### README consolidation (Req 14.6–14.9, Req 16)

This is a **review/edit of the single existing top-level `README.md`**, not a new doc system
and not ADR duplication (Req 14.6, 14.8, 16.4). The existing README already covers Specs 1–2
deploy/token/query/teardown, the confidence signal, and environment/security notes; the
consolidation step **edits it in place** to:

- Update the status line so all three specs read as implemented, and add the Streamlit local
  setup (`API_BASE_URL`/`API_TOKEN`, the `streamlit run streamlit/app.py` command) and the
  Streamlit-to-AWS end-to-end flow (Req 14.1–14.3, 14.7 e/f/j).
- Verify each Req 14.7 (a)–(o) item is present and current, filling any gap: overview &
  architecture summary (a); a concise flow/diagram (b); AWS services + rationale/tradeoffs (c);
  CDK stack structure & deploy (d); local setup & env vars (e); `cdk synth`/`deploy`/Streamlit
  start/`cdk destroy` (f); the `GET /health` + `POST /query` contract (g); auth approach + how
  the client supplies the bearer token (h); RAG behavior — sample docs, KB retrieval, the
  separate Retrieve + GPT-OSS Converse flow, grounding, sources, the confidence signal and its
  limits, insufficient-context (i); the Streamlit-to-AWS flow (j); testing/validation (k); the
  lightweight evaluation summary linking `docs/evaluation.md` (l); known limitations &
  environment constraints (m); implemented vs proposed production improvements (n); and the
  security/observability/cost/scaling/operational tradeoffs (o).
- Summarize and **link** ADRs 0001/0002/0003 rather than reproducing them (Req 14.8).
- Add the Req 16 narrative: (16.1) main changes vs the `Reference_Project` and why; (16.2) how
  AI coding assistants/LLMs were used; (16.3) the verified data-egress statement above.
- Add the **final demo/evidence walkthrough** the reviewer follows to capture visual evidence
  **manually** (Req 14.9). The spec prepares the repo and the documented walkthrough only; it
  does **not** require this agent to capture screenshots or recordings.

## Data Models

### Reused: `QueryResponse` and friends (`src/common/api_models.py`)

The success contract is **not redefined**. The client imports and reuses the Spec 2 models:

```python
from src.common.api_models import QueryResponse, Source, ResponseMetadata
```

- `QueryResponse`: `answer: str`, `confidence: float` (0.0–1.0), `sources: list[Source]`,
  `metadata: ResponseMetadata`.
- `Source`: `document_id`, `location`, `score`, `excerpt`.
- `ResponseMetadata`: `model`, `retrieval_strategy`, `request_id`, `latency_ms`.

Parsing a 200 body is `QueryResponse.model_validate(result.json)`; a `ValidationError` (or a
non-JSON body) becomes `MALFORMED_RESPONSE`. Because the client reuses the strict Spec 2
`QueryResponse` / `Source` models, a 200 body with an invalid or incomplete source (a source
missing a required field) fails validation and is classified `MALFORMED_RESPONSE` (Req 5.3,
10.2) rather than being partially rendered; the shared model is not relaxed.

### New: client-side result types (`streamlit/`)

Small, client-only value objects, defined in the client and never crossing into `src/`:

- `HttpResult` (`api_client.py`): `status_code: int`, `json: Any | None`, `raw_text_len: int`.
- `TransportError` (`api_client.py`): raised for connection failure / timeout.
- `OutcomeKind` (`outcomes.py`): the enum of outcome categories above.
- `ClientOutcome` (`outcomes.py`): `kind`, `message`, `response?`, `request_id?`,
  `shows_answer`.

### Evaluation dataset shape (`sample-docs/eval_questions.json`)

Unchanged schema, reused: an object with `known` (each `{question, expected_doc}`) and `weak`
(each `{question, reason}`) arrays; total questions between 5 and 10 with at least two `weak`
(Req 11.2, 11.4). A dataset-shape test asserts these bounds (Req 15.6).


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid
executions of a system — a formal statement about what the system should do. Properties
serve as the bridge between human-readable specifications and machine-verifiable correctness
guarantees.*

Spec 3's testable core is the client's **pure logic**: the trailing-slash-safe URL join, the
outcome classifier, and the request-precondition guards. These are pure functions over a
large input space (arbitrary base URLs, status codes, response bodies, tokens, questions), so
property-based testing fits them well. The Streamlit rendering surface and the documentation
artifacts (evaluation table, README, production notes) are **not** property-based — they are
covered by example/edge tests and manual review (see Testing Strategy). The properties below
are kept small and align with testing.md and Req 15; each is implemented by a single
property-based test.

### Property 1: Trailing-slash-safe URL join

*For any* base URL with any number of trailing `/` characters and *any* route path
(`health`, `query`, with or without a leading `/`), `build_url` produces a URL with exactly
one `/` separator between the base host portion and the path, equal to the normalized join,
never introducing a duplicate `//` separator.

**Validates: Requirements 1.7**

### Property 2: No client outcome fabricates an answer or a source

*For any* API result, the rendered answer and the rendered sources are exactly those carried
by the parsed `QueryResponse` (empty for every non-success-family outcome): the client never
produces an `answer` string or a `Source` that was not present in the API response, and a 200
body that fails `QueryResponse` validation yields no answer at all.

**Validates: Requirements 5.3, 6.3, 7.3, 10.2**

### Property 3: Every documented API result maps to exactly one distinct outcome, and only the success family renders an answer

*For any* documented `POST /query` result — HTTP 401, 403, 400, 502, 500, a connectivity
failure or timeout, a malformed 200 body, an insufficient-context 200, or a successful 200 —
`classify_query` returns exactly one `OutcomeKind`, the ten kinds are pairwise distinct, and
`shows_answer` is `True` **iff** the kind is `SUCCESS` or `INSUFFICIENT_CONTEXT`.

**Validates: Requirements 5.1, 5.2, 6.1, 6.2, 9.1, 9.2, 9.3, 9.4, 9.5, 9.6**

### Property 4: The token never appears in rendered output, logs, or disk

*For any* token value and *any* classified outcome, the token substring does not appear in the
outcome's `message`, in any field the renderer derives from the outcome, or in anything the
client writes to a log or to disk; error messages are drawn from a fixed safe set and never
echo the raw response body.

**Validates: Requirements 2.4, 9.7**

### Property 5: No `POST /query` is issued when the token is missing or the question is blank

*For any* configuration whose `API_TOKEN` is absent, empty, or whitespace, and *for any*
whitespace-only question, the submit path issues zero `POST /query` requests; a request is
issued only when both the token is present and the question is non-blank.

**Validates: Requirements 1.5, 4.3**

### Property 6: A present token is always sent as a bearer credential on `POST /query`

*For any* non-empty token, `query` sends an `Authorization` header equal to `Bearer <token>`
and sends no `Authorization` header on `GET /health`.

**Validates: Requirements 2.6, 3.1**

### Property 7: Health status maps cleanly to healthy/unhealthy

*For any* `GET /health` result, `classify_health` returns `HEALTHY` iff the HTTP status is
200, and returns `UNHEALTHY` for every other status and for every connectivity failure or
timeout — never presenting a failure as a successful answer.

**Validates: Requirements 3.2, 3.3**

## Error Handling

The client maps every documented API outcome to exactly one distinct, safe client message.
No branch surfaces a stack trace, an exception's internals, an AWS resource identifier, or the
token (Req 9.7). The table is the authoritative mapping the classifier and tests share.

| Outcome | Source | `OutcomeKind` | Answer shown? | `request_id` shown? | Client message intent |
| --- | --- | --- | --- | --- | --- |
| 200 valid QueryResponse (grounded) | Query Lambda | `SUCCESS` | Yes | Yes (`metadata.request_id`) | Normal successful answer (Req 5.1, 5.2, 8.3) |
| 200 grounded-negative (confidence 0.0, empty sources) | Query Lambda | `INSUFFICIENT_CONTEXT` | Yes | Yes (`metadata.request_id`) | Honest "not enough info in the knowledge base" — a success, not an error (Req 6.1, 6.2) |
| 200 body invalid/partial JSON | Query Lambda / transport | `MALFORMED_RESPONSE` | No | No | Safe response-format error; no fabricated answer (Req 5.3, 10.2) |
| 401 | API Gateway (missing identity source) | `AUTH_MISSING` | No | No (API GW default body) | "No valid token supplied" (Req 9.1) |
| 403 | Authorizer (`isAuthorized:false`) | `AUTH_INVALID` | No | No (API GW default body) | "Token invalid" — distinct from 401 (Req 9.2) |
| 400 | Handler validation | `INVALID_REQUEST` | No | Yes when body has it (Req 9.3) | "Invalid request" + request_id |
| 502 | Retrieval/generation failure | `UPSTREAM_FAILURE` | No | Yes when body has it (Req 9.4) | "Upstream dependency failure" + request_id |
| 500 | Unexpected handler failure | `INTERNAL_ERROR` | No | Yes when body has it (Req 9.5) | "Internal error" + request_id |
| Connection failure / timeout | Client transport | `CONNECTIVITY` | No | No | "Could not reach the API / timed out" — distinct from API-returned errors (Req 9.6) |
| `GET /health` 200 | API Gateway | `HEALTHY` | n/a | n/a | Reachable/healthy indicator (Req 3.2) |
| `GET /health` non-200 / unreachable | API Gateway / transport | `UNHEALTHY` | n/a | n/a | Distinct unreachable/unhealthy indicator (Req 3.3) |

Additional handling:

- **Resilience (Req 10.1).** `classify_query` and `classify_health` never raise: `api_client`
  converts transport failures into `TransportError`, and every parse/validation failure is a
  classified outcome. `app.py` renders the outcome and returns control to the input, so any
  failure leaves the client usable for another question without a restart.
- **Invalid source handling (Req 5.3, 10.2).** Because the strict Spec 2 `Source` model is
  reused, a 200 body with an invalid or incomplete source fails `QueryResponse` validation
  and is classified `MALFORMED_RESPONSE`; no partial source is rendered.
- **Message safety (Req 9.7).** Error messages are fixed per-kind strings; the raw response
  body is never interpolated into a message, so secrets, traces, and AWS ids cannot leak.

## Testing Strategy

Minimal and behavior-focused per testing.md and Req 15 — not exhaustive coverage. All client
tests are **offline/unit**: no network, no AWS, no running Streamlit. They live under
`tests/offline/` alongside the existing suite and carry the `offline` marker registered in
`pyproject.toml`. The HTTP layer is exercised with a **stubbed `requests`** (a fake session /
monkeypatched `requests.get`/`requests.post` that returns canned `HttpResult`s or raises to
simulate timeouts), so `api_client` and `outcomes` are tested without opening a socket. The
Streamlit UI is exercised only through the extracted `outcomes`/`config`/formatter functions;
the Streamlit runtime is never driven.

### Frameworks

- **pytest** for all tests (tech.md), reusing the existing `tests/offline/` layout and markers.
- **hypothesis** (already a dev dependency) for the property-based tests. Each property test
  runs **≥100 iterations** and is tagged with a comment
  `# Feature: streamlit-client-and-evaluation, Property N: <text>` referencing the design
  property. Each of the seven correctness properties is implemented by a **single** property
  test. Property-based testing is **not** implemented from scratch.

### Mandatory tests (Req 15.1–15.6)

1. **Successful 200 rendering (Req 15.1).** With a stubbed `requests` returning a valid
   `QueryResponse` 200 body, assert `classify_query` yields `SUCCESS` and the answer, sources,
   confidence, and `request_id` are surfaced — no AWS/network call. (Example-based; also
   covered generally by Property 3.)
2. **Insufficient-context 200 (Req 15.2).** A grounded-negative 200 (confidence 0.0, empty
   sources) classifies as `INSUFFICIENT_CONTEXT` (success-family), not an error. (Property 3
   plus a focused example.)
3. **Distinct error mapping (Req 15.3).** 401, 403, 400, 502, 500 each map to a distinct
   `OutcomeKind` and none shows an answer. (Property 3, plus an explicit example per status.)
4. **Missing token blocks POST (Req 15.4).** With `API_TOKEN` absent/empty, the submit path
   issues no `POST /query` (stubbed session records zero POSTs). (Property 5, plus an example.)
5. **Connectivity/timeout resilience (Req 15.5).** A simulated timeout/connection error
   classifies as `CONNECTIVITY` (distinct message) and the classifier returns normally so the
   client can accept another question. (Example; Property 3 covers the mapping.)
6. **Dataset shape (Req 15.6).** Load `sample-docs/eval_questions.json` and assert 5–10 total
   questions with ≥2 weak examples. (Smoke/schema check.)

### Property tests (implement the correctness properties)

One hypothesis test per property in the Correctness Properties section:

- **P1** — `build_url` over generated base URLs (with random trailing-slash counts) and paths:
  no duplicate separator, equals normalized join.
- **P2** — no fabrication: generated `QueryResponse`s and malformed bodies; rendered
  answer/sources are exactly the response's (empty for non-success outcomes).
- **P3** — over the set of documented statuses/exceptions: exactly one distinct kind each,
  `shows_answer` iff success-family.
- **P4** — over generated token values and outcomes: token never in message/derived output.
- **P5** — over missing/empty/whitespace tokens and whitespace questions: zero POSTs.
- **P6** — over non-empty tokens: `Authorization: Bearer <token>` present on POST, absent on
  health GET.
- **P7** — over generated statuses/exceptions: `classify_health` HEALTHY iff 200 else UNHEALTHY.

### Not property-tested (rationale)

- **Streamlit rendering (Req 8.x, layout, spinners).** Side-effect calls on a running server;
  covered by asserting the extracted formatter's output contains the required fields, not by
  driving Streamlit. Behavior does not vary meaningfully with input in a way 100 iterations
  would probe.
- **Evaluation table and README (Req 12, 14, 16) and production notes (Req 13).**
  Documentation artifacts; reviewed manually. Only the dataset **shape** is asserted.
- **Live end-to-end query.** Requires the deployed API and Bedrock enabled; run manually via
  the README demo walkthrough and the optional `scripts/run_eval.py`, not in the offline suite.

## Design Decisions

1. **Reuse the Spec 2 `QueryResponse` model, don't redefine it.** The client imports
   `src.common.api_models` (the repo root is already on `sys.path` for tests), so the client
   and API share one contract definition and cannot drift. Parsing failures become the
   `MALFORMED_RESPONSE` outcome rather than a crash.

2. **Three small modules + `app.py`, no framework.** `config` / `api_client` / `outcomes` are
   pure or transport-only and unit-testable without Streamlit or the network; `app.py` holds
   all `st.*` calls and only dispatches on `outcome.kind`. This satisfies the isolation the
   testing requirements need while staying minimal (product.md simplicity principle) — no
   class hierarchy, no DI layer, no multi-page app.

3. **A single typed `ClientOutcome` + `OutcomeKind` enum.** Making the classification result
   an explicit value with a fixed set of kinds is what makes Req 9's "each error a distinct
   message" and Req 15.3's "distinct indication" verifiable and deterministic, and lets the
   error-handling table double as the test oracle.

4. **Insufficient-context is a distinct success-family kind, not an error.** It carries a
   parsed `QueryResponse` and `shows_answer=True`, detected from Spec 2's grounded-negative
   signal (confidence 0.0 + empty sources). This honors Req 6 without adding a separate code
   path that could accidentally suppress a real answer.

5. **Extend `eval_questions.json` in place; table in `docs/evaluation.md`.** Reuses the Spec 1
   dataset rather than a parallel set (Req 11.1) and keeps supporting docs under `docs/`
   (structure.md). The optional `scripts/run_eval.py` is a convenience printer, not a scoring
   harness (Req 12/13 keep evaluation lightweight).

6. **README consolidation is an edit/review of the one existing README.** No new doc system,
   ADRs summarized-and-linked not duplicated (Req 14.6, 14.8). The demo/evidence capture is a
   documented manual walkthrough for the reviewer; the spec does not require this agent to
   capture screenshots (Req 14.9).

## Open Decisions for the Tasks Phase

These are intentionally deferred to implementation, not left ambiguous:

- **Whether to expose a `top_k` control in the UI.** Req 4.4/4.5 allow either; the default
  plan is to omit it (let the API default apply) for simplicity, but a bounded 1–10 slider is
  acceptable if it aids the demo. Decide during tasks.
- **Whether `scripts/run_eval.py` is built or the procedure stays fully manual.** Both satisfy
  Req 12.5; choose based on time remaining. If built, keep it a thin printer.
- **Exact confidence phrasing/threshold wording in the README** follows whatever Spec 2's
  deployed scores show; the client only labels it as a grounding signal (Req 8.2).

## Out of Scope (Spec 3)

No AWS infrastructure or CDK changes, no backend or API-contract change, no streaming, no
multi-page Streamlit app, no chat memory, no document upload, no AWS SDK in the client, and no
implemented production evaluation systems (larger datasets, retrieval metrics,
answer-correctness evaluation, citation validation, LLM-as-a-judge, human feedback,
latency/cost monitoring) — all documented as future improvements only.
