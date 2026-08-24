# Design Document

## Overview

This design turns the Spec 2 requirements into an implementation plan for the authenticated
RAG query API. It builds on the Spec 1 Foundation_Stack
(`.kiro/specs/knowledge-base-foundation/`), which already provisions a Bedrock Knowledge
Base backed by S3 Vectors, seeds the sample documents, and proves that the Bedrock
`Retrieve` API returns scored, attributable chunks (`scripts/verify_retrieval.py`).

Spec 2 adds one new CDK stack, `Candidate18RagQueryStack` (the Query_Stack), and one new
application package, `src/rag/` (the RAG_Service), plus the API adapter in `src/api/`. The
runtime path is:

```
Streamlit/curl (Spec 3)
  → API Gateway HTTP API  (GET /health public, POST /query protected)
    → Lambda Authorizer  (bearer token vs Secrets Manager)
      → Query Lambda  (src/api handler)
        → RAG_Service  (src/rag)
          → Bedrock KB Retrieve           (context)
          → Bedrock Converse to GPT-OSS   (grounded answer)
        → structured JSON: answer, confidence, sources, metadata
```

The design keeps the scope intentionally small (product.md, tech.md): a single Bedrock KB
retrieval implementation with no alternative-backend abstraction, a simple documented
confidence heuristic rather than a scoring model, and insufficient-context handling that
uses only retrieval signals plus prompt instructions. Retrieval and generation are two
separate Bedrock calls; `RetrieveAndGenerate` is not used, both because the requirements
forbid it and because GPT-OSS cannot be the generation model for the managed Knowledge Bases
feature (tech.md).

The exit condition: a deployed API where `GET /health` returns healthy without auth, and an
authenticated `POST /query` returns a grounded, sourced answer for an in-corpus question, an
explicit insufficient-context answer for an out-of-corpus question, and safe categorized
errors otherwise.

### AWS facts verified for this design

Verified against current AWS documentation via the AWS documentation MCP server before
writing this design (aws-constraints.md requires this rather than relying on memory):

- **GPT-OSS 20B supports the Converse API.** The `gpt-oss-20b` model card and the
  model API-compatibility matrix list `Converse` as supported on the `bedrock-runtime`
  endpoint, with model ID `openai.gpt-oss-20b-1:0`, available in `us-east-1`. The Converse
  call is authorized by the `bedrock:InvokeModel` IAM action; there is no IAM action named
  after Converse. (The "GPT-OSS does not support Converse" warning applies only to
  *custom-model-import* GPT-OSS, not this native Bedrock model.)
- **HTTP API Lambda authorizer, missing identity source → 401 before invocation.** When a
  Lambda authorizer declares an identity source (here `$request.header.Authorization`) and
  the client omits it, API Gateway returns `401` and does not invoke the authorizer. This is
  exactly the behavior Requirement 3.2 / 19.2 describe.
- **Simple-response authorizer format (payload 2.0).** A payload-format-2.0 authorizer may
  return `{"isAuthorized": true|false, "context": {...}}` instead of an IAM policy. This is
  the simplest correct shape for a single protected route and is what this design uses.

## Architecture

### Stack and component boundaries

Following structure.md: infrastructure holds no RAG logic, the API layer delegates to the
RAG domain, and the RAG domain does not depend on API Gateway types.

```mermaid
flowchart TB
    subgraph client["Client (Spec 3 Streamlit / curl)"]
        c["POST /query  Authorization: Bearer <token>"]
        h["GET /health  (no auth)"]
    end

    subgraph QS["Candidate18RagQueryStack (this spec)"]
        api["API Gateway HTTP API<br/>routes: GET /health, POST /query"]
        authz["Lambda Authorizer<br/>src/api/authorizer.py<br/>identity source: Authorization header"]
        qfn["Query Lambda<br/>src/api/handler.py"]
        secret["Secrets Manager<br/>candidate18-rag-api-token"]
        lg1["CloudWatch Log Group (query)"]
        lg2["CloudWatch Log Group (authorizer)"]
    end

    subgraph APP["Application code (src/, packaged into the Query Lambda)"]
        rag["RAG_Service (src/rag/service.py)"]
        retr["Retriever (src/rag/retrieval.py)"]
        gen["Generator (src/rag/generation.py)"]
        grnd["grounding + confidence (src/rag/grounding.py)"]
        models["Pydantic models (src/common/api_models.py)"]
        cfg["QueryConfig (src/common/config.py)"]
    end

    subgraph FS["Candidate18KbFoundationStack (Spec 1, unchanged)"]
        kb["Knowledge_Base (S3 Vectors)"]
    end

    subgraph BR["Amazon Bedrock"]
        kbret["KB Retrieve"]
        conv["Converse → GPT-OSS 20B"]
    end

    h --> api
    c --> api
    api -->|"Authorization header"| authz
    authz -->|"read expected token"| secret
    authz -->|"isAuthorized"| api
    api -->|"authorized"| qfn
    qfn --> rag
    rag --> retr --> kbret --> kb
    rag --> gen --> conv
    rag --> grnd
    qfn --> lg1
    authz --> lg2
    qfn -. "KB id via env var" .-> kb
```

### Two Lambdas, not one

`GET /health` and `POST /query` are handled by the **same** Query Lambda, routed by path
inside the handler; the Lambda Authorizer is a **separate** Lambda. Rationale:

- A single query function keeps packaging and IAM simple, and `/health` needs no extra
  resources. The handler inspects the API Gateway v2 `routeKey` (`GET /health` vs
  `POST /query`) and dispatches. `/health` returns before any auth or Bedrock logic.
- The authorizer must be a distinct function because API Gateway invokes it separately, with
  a different event shape, a different IAM role (Secrets read only, no Bedrock), and its own
  log group. Combining them would over-grant permissions and blur the trust boundary.

`/health` is public because it is attached to a route with **no** authorizer; `/query` is
attached to the route configured with the Lambda Authorizer (Req 2, 3).

### Runtime vs provisioning (ADR 0002 continuity)

Runtime Bedrock and Secrets access happens under the two stack-created Lambda roles, never
the developer identity. Provisioning runs through the CDK/CloudFormation roles. A denial
observed from the developer identity is not evidence the deployed roles are blocked, and a
working local call is not evidence a deployed role has the permission (Req 13, Environment
Constraints). This is why the design grants each role explicit least-privilege statements and
verifies behavior through the deployed smoke test rather than local calls.

## Components and Interfaces

### Configuration — `src/common/config.py` (extend, Req 14)

Spec 1's `FoundationConfig` already owns `region`, `embedding_*`, `retrieval_top_k` (default
5), and `relevance_threshold` (default 0.4). Spec 2 adds a small sibling model for the
query/generation values so the two specs stay cohesive but the query stack does not depend on
foundation-only fields.

```python
class QueryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: str = Field(default="us-east-1", min_length=1)
    knowledge_base_id: str = Field(min_length=1)          # from env/output, no default
    generation_model_id: str = Field(default="openai.gpt-oss-20b-1:0", min_length=1)
    max_output_tokens: int = Field(default=512, ge=1, le=8192)
    default_top_k: int = Field(default=5, ge=1, le=10)     # public API cap (Req 5.2)
    max_top_k: int = Field(default=10, ge=1, le=10)        # hard ceiling (Req 5.2, 5.5)
    max_question_chars: int = Field(default=1000, ge=1)    # (Req 5.7)
    relevance_threshold: float | None = Field(default=None, ge=0.0)  # raw-score threshold; not clamped to [0,1] (Req 10.2, 14.1)
    log_level: str = Field(default="INFO")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "QueryConfig": ...
```

Key points:

- `top_k` bounds are **1–10** at the public API (Req 5.2/5.5), narrower than Spec 1's
  verification-script 1–100. `default_top_k` (5) applies when the request omits `top_k`
  (Req 5.6).
- `relevance_threshold` defaults to `None`, meaning "not used yet" (Req 10.2, 14.1): the
  system does zero-result insufficiency out of the box, and a numeric threshold is enabled
  only after real deployed scores are observed and documented. When set, sub-threshold
  results are treated as insufficient context.
- `knowledge_base_id` has **no** default and is required at handler init; it is injected as
  a Lambda environment variable by the stack (a cross-stack import of the Spec 1
  `KnowledgeBaseId` output), never hardcoded (Req 14.2).
- Configuration is initialized **lazily** by a `get_config()` helper called from inside the
  handler (not at module import), and the validated instance is cached at module scope after
  the first successful build. This way a `ValidationError` from bad configuration is raised
  while the handler is running, so the handler catches it and maps it to the existing safe
  HTTP 500 internal-error response (Req 14.5, 11.2) — the error never leaks the offending
  config value verbatim beyond its key name. Building at import time is deliberately avoided
  because a failure there would crash the invocation before the handler could format a safe
  error.
- The model ID is configurable and must be re-verified against the current Bedrock model card
  before deployment (Environment Constraints); the default is the verified `openai.gpt-oss-20b-1:0`.

### API request/response models — `src/common/api_models.py` (new, Req 5, 8)

Pydantic models are the single definition of the request and response contract, used by the
handler for validation and by tests for schema assertions.

```python
class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=10)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("question must not be blank")
        return v

class Source(BaseModel):
    document_id: str          # derived from the S3 location (filename)
    location: str             # s3 uri / chunk source location
    score: float              # raw Bedrock retrieval score (not renormalized)
    excerpt: str

class ResponseMetadata(BaseModel):
    model: str                # generation_model_id
    retrieval_strategy: str   # "bedrock-kb-s3vectors"
    request_id: str
    latency_ms: int

class QueryResponse(BaseModel):
    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    sources: list[Source]
    metadata: ResponseMetadata
```

`question` length beyond `max_question_chars` is checked in the handler (config-driven, so it
is not a static model constraint) to return the field-naming 400 of Req 5.7. The `top_k`
model bound (`le=10`) plus the handler's explicit check together satisfy Req 5.5.

### RAG domain — `src/rag/` (new, Req 6, 7, 9, 10)

Plain functions/classes with injectable boto3 clients (mirroring the Spec 1 scripts’ testable
style: lazy client creation, client injectable for unit tests). No API Gateway types cross
this boundary (Req 6.6). Single Bedrock KB retrieval implementation, no backend abstraction
layer.

**`src/rag/retrieval.py`**

```python
def retrieve(kb_id: str, question: str, top_k: int,
            client=None) -> list[RetrievedChunk]: ...
```

- Calls `bedrock-agent-runtime.retrieve` with
  `retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": top_k}}`
  (same call shape proven in `scripts/verify_retrieval.py`).
- Normalizes each `retrievalResults` element into a `RetrievedChunk` dataclass carrying
  `excerpt` (`content.text`), `location` (`location.s3Location.uri`, defensively parsed as in
  the Spec 1 script), `score`, `metadata`, and a `document_id` derived from the location's
  filename (Req 6.4).
- A boto3 `ClientError` propagates as a `RetrievalError` (Req 6.5), distinct from
  insufficient context.

**`src/rag/generation.py`**

```python
def generate(model_id: str, region: str, question: str,
            chunks: list[RetrievedChunk], max_tokens: int,
            client=None) -> str: ...
```

- Builds a grounded prompt: a system instruction telling GPT-OSS to answer **only** from the
  supplied context, to not invent facts, and to say when the context is insufficient
  (Req 7.1); a user turn containing the numbered context chunks and the question.
- Calls `bedrock-runtime.converse` with `modelId=model_id`,
  `messages=[{"role": "user", "content": [{"text": prompt}]}]`,
  `system=[{"text": system_instruction}]`,
  `inferenceConfig={"maxTokens": max_tokens}` (Req 7.2, 7.6).
- Extracts the assistant text from `output.message.content`. GPT-OSS may emit a
  `reasoningContent` block in addition to `text`; the generator selects only `text` blocks and
  concatenates them, ignoring reasoning content, so the answer never leaks chain-of-thought.
- A boto3 `ClientError` propagates as a `GenerationError` (Req 7.5), distinct from retrieval
  failure and insufficient context.

**`src/rag/grounding.py`** — confidence + insufficiency (Req 9, 10)

```python
def is_insufficient(chunks, threshold: float | None) -> bool: ...
def confidence_from(chunks, threshold: float | None) -> float: ...
```

- `is_insufficient`: `True` when `chunks` is empty; also `True` when a `threshold` is
  configured and **every** chunk scores below it (Req 10.1, 10.2). With `threshold=None`
  (default), only the empty case is insufficient.
- `confidence_from`: a simple documented heuristic (Req 9.1, 9.4). Because raw Bedrock/S3
  Vectors scores are **not** assumed normalized to [0,1] (Req 9.2), the heuristic is:
  - empty/insufficient → `0.0` (Req 9.3);
  - otherwise the top chunk's score, **clamped** into `[0.0, 1.0]` (`max(0.0, min(1.0, top))`).
  This is deliberately provisional: the design does **not** lock the formula (Req 9.4). The
  exact transformation — clamp vs min-max over the batch vs a scaled function — is finalized
  after observing real deployed scores and then documented in the README. The clamp keeps the
  contract (a number in [0,1]) valid today without pretending to be calibrated.
- All of this is pure computation over retrieval scores; no extra model or judge is invoked
  (Req 9.1, 10.5).

**`src/rag/service.py`** — orchestration (Req 6, 7, 9, 10)

```python
def answer_query(cfg: QueryConfig, question: str, top_k: int,
                request_id: str, clients=None) -> QueryResponse: ...
```

Workflow:

1. `chunks = retrieve(cfg.knowledge_base_id, question, top_k)`.
2. If `is_insufficient(chunks, cfg.relevance_threshold)`:
   - Do **not** call Converse when `chunks` is empty (Req 10.1).
   - Return a `QueryResponse` with an explicit "the knowledge base does not contain enough
     information to answer" `answer`, `confidence=0.0`, `sources` = the (possibly empty)
     retrieved chunks only (never fabricated, Req 10.4), and metadata. HTTP 200 (Req 10.3).
   - Note: when a threshold is configured and only sub-threshold chunks exist, generation is
     also skipped and the insufficient answer is returned; this keeps the "answer only from
     sufficient context" contract and avoids spending a Converse call.
3. Otherwise `answer = generate(...)`, `confidence = confidence_from(chunks, threshold)`,
   `sources` built from the retrieved chunks (Req 8.4, 8.6), and return HTTP 200.

Every `Source` corresponds to an actually-retrieved chunk (Req 8.6, 10.4) — sources are built
from the same `chunks` list, so fabrication is structurally impossible.

### API adapter — `src/api/handler.py` (new, Req 1, 5, 8, 11)

Single Lambda entry `handler(event, context)` for both routes (payload format 2.0):

- Read `event["routeKey"]`.
  - `GET /health` → return `{"status": "ok"}` as 200 JSON immediately, no auth/Bedrock,
    no internal identifiers (Req 2).
  - `POST /query` → the flow below.
- Establish `request_id` from `event["requestContext"]["requestId"]` (fallback to a generated
  UUID), used in every log line and in the response metadata / error body (Req 11.1).
- Parse+validate the body into `QueryRequest`; catch JSON errors and Pydantic
  `ValidationError` → 400 naming the field, without calling Bedrock (Req 5.3–5.5). Enforce
  `max_question_chars` → 400 (Req 5.7).
- Resolve effective `top_k` (request value or `cfg.default_top_k`), delegate to
  `rag.service.answer_query(...)` (Req 5.1, 6.2, 7.2), serialize the `QueryResponse` to JSON 200
  (Req 8, 1.4).
- Map exceptions to safe categorized responses (Req 11) — see Error Handling.
- Structured JSON logs (one line per lifecycle event) including `request_id`; never log the
  token, full documents, or secrets (Req 11.2–11.4). Log chunk ids/locations/scores only.

The `QueryConfig` and boto3 clients are created lazily on first use via cached accessors
(`get_config()` / cached client getters) called from inside the handler, then reused on warm
invocations. Lazy initialization (rather than module-load initialization) is what lets a
configuration `ValidationError` be caught by the handler and returned as the safe HTTP 500
response above, instead of crashing the invocation before the handler runs. No
dependency-injection framework or extra configuration layer is introduced.

### Lambda Authorizer — `src/api/authorizer.py` (new, Req 3, 4)

Payload-format-2.0 **simple response** authorizer:

```python
def handler(event, context) -> dict:
    presented = _extract_bearer(event)          # from Authorization header
    expected = _load_token()                     # cached Secrets Manager value
    ok = bool(presented) and hmac.compare_digest(presented, expected)
    return {"isAuthorized": ok}
```

- Identity source configured on the authorizer is `$request.header.Authorization`. A **missing**
  header therefore yields API Gateway's own `401` before this function runs (Req 3.2, 19.2);
  a present-but-wrong token reaches this function and returns `isAuthorized: false` → `403`
  (Req 3.3).
- `_extract_bearer` strips the `Bearer ` scheme case-insensitively; a header without a bearer
  value yields `isAuthorized: false`.
- `_load_token` reads the Token_Secret via Secrets Manager `get_secret_value`, caching the
  value at module scope for the function's warm lifetime to avoid a Secrets call per request.
  If the secret cannot be read, the function returns `isAuthorized: false` and logs a
  diagnostic containing no token material (Req 3.6).
- Comparison uses `hmac.compare_digest` (constant-time, Req 3.7). The token is never logged,
  returned, or placed in the authorizer `context` (Req 3.6, 11.3).
- No identity sources are combined with a direct 401 return here; because an identity source
  is declared, the missing-token path is handled by API Gateway, and the wrong-token path is
  handled by `isAuthorized: false`.

### Query_Stack — `infrastructure/stacks/rag_query_stack.py` (new, Req 1, 3, 12–18; IAM is Req 13)

`Candidate18RagQueryStack(Stack)`, instantiated in `infrastructure/app.py` with an explicit
name and the same `env`/tags wiring as the Foundation stack.

Resources:

- **Token_Secret** — `aws_secretsmanager.Secret` named `candidate18-rag-api-token`, value
  **generated** by CDK (`generate_secret_string`) so no literal token is in source or the
  template (Req 3.1, 3.2). Not emitted as an output (Req 3.3). README documents retrieving it
  with `aws secretsmanager get-secret-value` for local client config (Req 3.5).
- **Authorizer Lambda** — `aws_lambda.Function`, Python runtime (a currently supported version;
  `python3.13` is the intended choice, matching tech.md, but the requirement is only "currently
  supported", Req 16.4), handler `src/api/authorizer.handler`. Env: `TOKEN_SECRET_ARN`. Granted
  `secretsmanager:GetSecretValue` on exactly that secret (Req 13.3). Own log group with bounded
  retention (Req 12.5) and only its own-log-group Logs actions (Req 13.6).
- **Query Lambda** — `aws_lambda.Function`, same runtime, handler `src/api/handler.handler`.
  Env: `KB_KNOWLEDGE_BASE_ID` (cross-stack import of Spec 1 `KnowledgeBaseId` — see below),
  `GENERATION_MODEL_ID`, region is ambient, plus the tunables. IAM (Req 13):
  - `bedrock:Retrieve` on exactly the Knowledge_Base ARN (Req 13.1).
  - `bedrock:InvokeModel` on exactly the Generation_Model ARN
    `arn:aws:bedrock:{region}::foundation-model/{generation_model_id}` (Req 13.2).
  - **No** S3 docs-bucket or vector-store access (Req 13.4).
  - Own log group, bounded retention (Req 12.5), only its own-log-group Logs actions (Req 13.6).
- **HTTP API** — `aws_apigatewayv2.HttpApi` (not REST, Req 1.1). Routes:
  - `GET /health` → `HttpLambdaIntegration(query_fn)`, no authorizer (Req 2.3).
  - `POST /query` → same integration, `authorizer=HttpLambdaAuthorizer(...)` with
    `identity_source=["$request.header.Authorization"]`, simple-response mode, and response
    caching disabled or short (correctness over caching for the assessment). (Req 1.2, 3.1)
  - Output `ApiInvokeUrl` = the API's URL (Req 17.3).

No wildcard action+resource statements on any created role (Req 13.5). No forbidden services;
only HTTP API + Lambda + Secrets Manager + CloudWatch Logs, all pay-per-request (Req 16).

**Consuming the Foundation KB id.** The Query_Stack needs the Spec 1 `KnowledgeBaseId`. Two
supported paths, and the design chooses the env-var import to keep the stacks independently
deployable/destroyable (Req 17.6):

- Primary: at synth, read the KB id from CDK context / an environment variable
  (`KB_KNOWLEDGE_BASE_ID`) and set it as the Query Lambda env var. This creates **no**
  CloudFormation cross-stack export, so `cdk destroy` on either stack never blocks the other
  (a hard CDK export would block Foundation teardown while Query references it).
- The reviewer supplies the id the same way Spec 1's scripts already do (stack output or env
  var), so the contract is consistent across the repo.

The Query_Stack never references, modifies, or deletes Foundation or pre-existing resources
(Req 18.2, 18.3); it only reads the id and calls Retrieve against it.

### CDK app wiring — `infrastructure/app.py` (extend, Req 15, 17)

Add the Query_Stack instantiation alongside the Foundation stack, explicit name
`Candidate18RagQueryStack`, same `env`, inheriting the app-scope project tags (Req 15.1–15.4).
Both stacks remain independently targetable by name for `deploy`/`destroy` (Req 17.4, 17.6).

## Data Models

### Internal retrieval model (`src/rag/retrieval.py`)

```python
@dataclass(frozen=True)
class RetrievedChunk:
    document_id: str   # filename derived from location, e.g. "refund-billing-policy.md"
    location: str      # s3 uri
    score: float       # raw Bedrock score, not renormalized
    excerpt: str       # content.text
    metadata: dict     # backend metadata, passed through
```

This maps 1:1 to the public `Source` model; the service builds `Source(**chunk fields)` so a
source can only exist if its chunk was retrieved (Req 8.6, 10.4).

### Bedrock Converse request/response (shape relied upon)

Request: `modelId`, `system=[{"text": ...}]`, `messages=[{"role":"user","content":[{"text": ...}]}]`,
`inferenceConfig={"maxTokens": N}`.

Response: `output.message.content` is a list of blocks; the generator keeps `{"text": ...}`
blocks and ignores any `{"reasoningContent": ...}` block. `stopReason` and `usage` are logged
(counts only) but not returned to the client.

### Response contract (example)

```json
{
  "answer": "Customers can request a refund within 30 days of the charge.",
  "confidence": 0.83,
  "sources": [
    {
      "document_id": "refund-billing-policy.md",
      "location": "s3://candidate18-kb-docs-<acct>-<region>/refund-billing-policy.md",
      "score": 0.83,
      "excerpt": "Refunds may be requested within 30 days..."
    }
  ],
  "metadata": {
    "model": "openai.gpt-oss-20b-1:0",
    "retrieval_strategy": "bedrock-kb-s3vectors",
    "request_id": "abc-123",
    "latency_ms": 1420
  }
}
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid
executions of a system — a formal statement about what the system should do.*

Spec 2's testing is intentionally minimal (testing.md, Req 19), not exhaustive property-based
testing. The invariants below are the ones that matter for a grounded, safe API; each is
verified by one of the mandatory or cheap-and-useful tests in the Testing Strategy rather than
by 100-iteration generators. They are recorded here so implementation and review share the
same notion of "correct".

### Property 1: Every returned source was actually retrieved

*For any* successful or insufficient-context response, every element of `sources` corresponds
to a chunk returned by the `Retrieve` call for that query; no source is fabricated. This holds
structurally because the service builds `sources` from the same `chunks` list it retrieved.

**Validates: Requirements 8.6, 10.4**

### Property 2: No answer is generated without sufficient context

*For any* query where retrieval returns zero chunks, no Converse call is made and an explicit
insufficient-context answer is returned with HTTP 200.

**Validates: Requirements 10.1, 10.3, 11.5**

### Property 3: Confidence is always a valid, provisional signal

*For any* response, `confidence` is a number in `[0.0, 1.0]`: `0.0` for the insufficient case,
otherwise the top retrieval score clamped into range. It is never presented as a calibrated
probability.

**Validates: Requirements 9.2, 9.3, 9.5**

### Property 4: Invalid input never reaches Bedrock

*For any* request with invalid JSON, a missing/blank `question`, an out-of-range `top_k`, or an
over-length question, the handler returns HTTP 400 naming the field and makes no `Retrieve` or
`Converse` call.

**Validates: Requirements 5.3, 5.4, 5.5, 5.7, 19.4**

### Property 5: No secret or internal detail escapes

*For any* response or log line, the bearer token, AWS credentials, complete secrets, stack
traces, and internal AWS resource identifiers are absent; error bodies carry only a category
message and the request id.

**Validates: Requirements 3.6, 11.2, 11.3, 11.4**

### Property 6: No created role pairs a wildcard action with a wildcard resource

*For any* synthesized Query_Stack template, no role it creates has a policy statement pairing
action `*` with resource `*`, and no forbidden service appears.

**Validates: Requirements 13.5, 16.2, 16.3**

## Error Handling

The handler maps each condition to a distinct, safe response (Req 11). No stack traces,
exception internals, secrets, or AWS resource identifiers appear in any client body; every
error body is `{"error": "<category message>", "request_id": "<id>"}` (Req 11.2, 11.4).

| Condition | Source | HTTP status | Client body |
| --- | --- | --- | --- |
| Missing bearer token | API Gateway (identity source) | 401 | API Gateway default |
| Invalid bearer token | Authorizer `isAuthorized:false` | 403 | API Gateway default |
| Invalid JSON / missing/blank `question` / bad `top_k` / oversized question | Handler validation | 400 | error + field name + request_id |
| Insufficient context (zero or sub-threshold chunks) | RAG_Service | 200 | valid QueryResponse, explicit answer (Req 10.3) |
| Retrieval failure (`RetrievalError`) | Retrieve ClientError | 502 | upstream dependency error + request_id |
| Generation failure (`GenerationError`) | Converse ClientError | 502 | upstream dependency error + request_id |
| Unexpected internal failure | any other exception | 500 | generic internal error + request_id |

Insufficient context is a **success** (200), never an error status (Req 11.5). Retrieval and
generation failures are distinct exception types so they are logged and categorized
separately (Req 6.5, 11.1, 11.3), even though both map to 502 for the client.

## Testing Strategy

Minimal and useful per testing.md and Req 19; not exhaustive. Two scopes, reusing the Spec 1
pattern (`pyproject.toml` markers, `tests/offline/` and `tests/deployed/` with a skip guard).

### Offline scope (`tests/offline/`, mocked clients, no deployed resources)

Mandatory (Req 19.2–19.5):

1. **Unauthenticated → 401.** Because the missing-header 401 is enforced by API Gateway (not
   our code), this is asserted at the design/template level: a test asserts the `POST /query`
   route has an authorizer with identity source `$request.header.Authorization` (so API
   Gateway returns 401 on a missing header), and the authorizer unit returns
   `isAuthorized:false` for an empty/missing token — covering "rejected with 401 whether by
   API Gateway or the authorizer" (Req 19.2).
2. **Invalid token → rejected by authorizer.** `authorizer.handler` with a wrong token and a
   stubbed secret returns `{"isAuthorized": false}` (Req 19.3).
3. **Invalid payload → 400, no Bedrock.** Handler with invalid JSON, missing/blank
   `question`, and out-of-range `top_k`; assert 400, field named, and the (mocked) Retrieve
   and Converse clients were never called (Req 19.4).
4. **Valid query → schema + sources.** Handler with mocked Retrieve (returning known chunks)
   and mocked Converse (returning known text); assert the body validates against
   `QueryResponse` and every `sources` element corresponds to a mocked chunk (Req 19.5).

Cheap-and-useful additions (allowed, not mandatory, Req 19.7): a zero-chunk insufficient-context
unit (200, no Converse call, no fabricated sources); a template assertion that no created role
pairs wildcard action+resource and that no forbidden service appears; a `QueryConfig`/`QueryRequest`
validation unit. These follow the same style but are explicitly optional.

### Deployed smoke scope (`tests/deployed/`, skips when unconfigured)

Mandatory single smoke test (Req 19.1, 19.6): when an API URL and token are configured
(env vars, mirroring the Spec 1 skip-guard contract) **and** Bedrock invocation is available,
send an authenticated `POST /query` with an in-corpus question and assert a 200 whose body
conforms to `QueryResponse` with a non-empty `answer` and at least one source. The whole scope
skips (does not fail) when the API/token are absent or Bedrock is blocked (matching the Spec 1
`pytest_collection_modifyitems` skip pattern), so the suite is green in the Sandbox_Account
where Bedrock is blocked (Environment Constraints).

## Design Decisions

1. **One query Lambda for both routes; separate authorizer Lambda.** Simplicity and a clean
   trust boundary: the query function needs Bedrock, the authorizer needs Secrets; keeping
   them separate keeps each role least-privilege (Req 13) while path-routing `/health` and
   `/query` in one function avoids a needless third function.

2. **Simple-response authorizer with an Authorization identity source.** This gets the
   Req 19.2 behavior "for free": API Gateway returns 401 on a missing header before invoking
   the authorizer, and the authorizer only decides present-token validity. It is the least
   code that satisfies the auth requirements, and constant-time comparison plus no-logging
   satisfy Req 3.6/3.7.

3. **KB id via env var, not a hard CloudFormation export.** Keeps the two stacks independently
   deployable and destroyable (Req 17.6) — a CDK cross-stack export would block Foundation
   teardown while the Query stack references it. It also reuses the exact id-resolution
   contract the Spec 1 scripts and deployed tests already use.

4. **Provisional confidence = clamped top score; formula not locked.** Raw Bedrock scores are
   not assumed to be in [0,1] (Req 9.2), and the requirements forbid locking a formula now
   (Req 9.4). Clamping the top chunk's score keeps the response contract valid immediately
   while deferring the real transformation until deployed scores are observed and documented.
   Confidence is documented as a retrieval-grounding heuristic, not a calibrated probability
   (Req 9.5).

5. **Relevance threshold defaults to unused (`None`).** Insufficient-context detection works
   out of the box on the zero-result case (Req 10.1). A numeric threshold is an opt-in tunable
   selected after observing real scores (Req 10.2, 14.1), avoiding a guessed constant that
   could wrongly suppress valid answers.

6. **GPT-OSS via Converse, reasoning content dropped.** Converse is provider-neutral
   (tech.md) and verified supported for `openai.gpt-oss-20b-1:0`; `RetrieveAndGenerate` is not
   used (Req 7.3, tech.md). The generator returns only `text` blocks so GPT-OSS reasoning
   output never reaches the client.

7. **New ADR for the query/auth architecture.** An ADR (`docs/adr/0003-query-api-auth.md`)
   records the HTTP API + Lambda Authorizer + Secrets Manager choice, the env-var KB-id
   decision, and the deferred-confidence decision, per aws-constraints.md's "record backend/
   architecture decisions" guidance. Written during implementation.

## Out of Scope (Spec 3 and beyond)

Streamlit client, evaluation dataset/scoring/evidence, production-readiness documentation
(larger eval sets, retrieval metrics, answer-correctness eval, citation validation,
LLM-as-a-judge, human feedback, latency/cost monitoring), any new retrieval-backend
abstraction, reranking/query-rewriting, conversational memory, streaming, agent loops, and any
change to the Foundation_Stack. Confidence-formula finalization and threshold selection are
documented follow-ups once deployed retrieval scores are observed.