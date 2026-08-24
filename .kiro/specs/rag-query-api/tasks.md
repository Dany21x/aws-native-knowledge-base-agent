# Implementation Plan: RAG Query API (Spec 2)

## Overview

This plan implements the authenticated RAG query API from `design.md`: an API Gateway HTTP
API with a public `GET /health` and a token-protected `POST /query`, a Lambda Authorizer that
validates a bearer token against Secrets Manager, and a query Lambda that runs the RAG
workflow (Bedrock KB `Retrieve` → separate GPT-OSS Converse call) and returns a structured,
sourced, grounded JSON response.

Build sequence: shared config + API models → RAG domain (retrieval, generation, grounding,
service) → API handler + authorizer → Query_Stack + app wiring → offline tests → docs/ADR →
deployed smoke test. Each step is wired into the previous one so there is no orphaned code.

Scope is fixed by the requirements and design: Python + AWS CDK v2 (Python), a single Bedrock
KB retrieval implementation (no backend abstraction), a simple provisional confidence
heuristic (clamped top score, formula not locked), and insufficient-context handling using
retrieval signals + prompt only. Retrieval and generation are two separate Bedrock calls; no
`RetrieveAndGenerate`. The code reuses the Spec 1 patterns: `FoundationConfig`-style Pydantic
config, lazy/injectable boto3 clients, and the `tests/offline` + `tests/deployed` scopes with
a skip guard.

Test scopes (Req 19):
- Offline: mocked AWS clients + `aws_cdk.assertions.Template`, no deployed resources.
- Deployed smoke: skips (does not fail) when no API URL/token is configured or Bedrock is
  blocked, mirroring the Spec 1 `pytest_collection_modifyitems` skip pattern.

Correctness Properties 1–6 come from the design's "Correctness Properties" section; the
optional test sub-tasks below reference the property each verifies.

## Tasks

- [x] 1. Shared configuration and API models (`src/common/`)
  - [x] 1.1 Add `QueryConfig` Pydantic model and lazy `get_config()` to `src/common/config.py`
    - Fields and documented defaults per design "Configuration": `region` (`us-east-1`),
      `knowledge_base_id` (required, no default), `generation_model_id`
      (`openai.gpt-oss-20b-1:0`), `max_output_tokens` (512, 1–8192), `default_top_k` (5, 1–10),
      `max_top_k` (10, 1–10), `max_question_chars` (1000, ≥1), `relevance_threshold`
      (`None`, `ge=0.0`, NOT clamped to ≤1.0), `log_level` (`INFO`). `extra="forbid"`.
    - Add `from_env(...)` reading environment variables, and a module-level cached
      `get_config()` that builds `QueryConfig` on first call and caches it; a `ValidationError`
      propagates to the caller (the handler) rather than being raised at import.
    - Do NOT initialize config at module import. Keep `FoundationConfig` untouched.
    - _Requirements: 13.2, 14.1, 14.2, 14.3, 14.4, 14.5, 5.2, 5.6, 5.7, 10.2_

  - [x] 1.2 Add request/response models in `src/common/api_models.py`
    - `QueryRequest` (`question` non-blank str, optional `top_k` 1–10, `extra="forbid"`,
      blank-question validator), `Source` (`document_id`, `location`, `score`, `excerpt`),
      `ResponseMetadata` (`model`, `retrieval_strategy`, `request_id`, `latency_ms`),
      `QueryResponse` (`answer`, `confidence` 0.0–1.0, `sources`, `metadata`).
    - These are the single definition of the request/response contract, consumed by the
      handler and the tests.
    - _Requirements: 5.1, 5.2, 5.4, 8.1, 8.2, 8.3, 8.4, 8.5_

- [x] 2. RAG domain (`src/rag/`)
  - [x] 2.1 Implement retrieval in `src/rag/retrieval.py`
    - `RetrievedChunk` frozen dataclass (`document_id`, `location`, `score`, `excerpt`,
      `metadata`) and `retrieve(kb_id, question, top_k, client=None)` calling
      `bedrock-agent-runtime.retrieve` with the `vectorSearchConfiguration.numberOfResults`
      shape proven in `scripts/verify_retrieval.py`. Lazy/injectable client.
    - Normalize each result: `content.text` → excerpt, `location.s3Location.uri` (defensively
      parsed) → location, `score`, `metadata`, and `document_id` derived from the location
      filename. Wrap a boto3 `ClientError` as a `RetrievalError`, distinct from insufficiency.
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

  - [x] 2.2 Implement grounding + confidence in `src/rag/grounding.py`
    - `is_insufficient(chunks, threshold)`: True when `chunks` empty; also True when a
      `threshold` is set and every chunk scores below it; with `threshold=None` only the empty
      case is insufficient.
    - `confidence_from(chunks, threshold)`: `0.0` for the insufficient case, else the top
      chunk score clamped to `[0.0, 1.0]`. Pure computation; no model/judge. Docstring states
      the formula is provisional (Req 9.4) and confidence is a heuristic, not a calibrated
      probability.
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 10.1, 10.2, 10.5_

  - [x] 2.3 Implement generation in `src/rag/generation.py`
    - `generate(model_id, region, question, chunks, max_tokens, client=None)` building a
      grounded prompt (system instruction: answer only from context, do not invent, state when
      insufficient) and calling `bedrock-runtime.converse` with `system`, a single user
      message, and `inferenceConfig.maxTokens`. Lazy/injectable client.
    - Extract only `{"text": ...}` blocks from `output.message.content`, ignoring any
      `reasoningContent` block. Wrap a boto3 `ClientError` as a `GenerationError`, distinct
      from retrieval failure and insufficiency. Log `stopReason`/`usage` counts only.
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

  - [x] 2.4 Implement orchestration in `src/rag/service.py`
    - `answer_query(cfg, question, top_k, request_id, clients=None)`: retrieve → if
      insufficient (empty, or all sub-threshold) return an explicit insufficient-context
      `QueryResponse` (HTTP-200 shaped, `confidence=0.0`, sources = only retrieved chunks,
      never fabricated) and do NOT call Converse when chunks are empty; otherwise generate,
      compute confidence, build `sources` from the retrieved chunks, and return a
      `QueryResponse`. Build every `Source` from the same `chunks` list so fabrication is
      structurally impossible.
    - _Requirements: 6.1, 7.1, 8.4, 8.6, 9.1, 10.1, 10.3, 10.4_

  - [ ]* 2.5 Unit tests for the RAG domain with mocked boto3 clients
    - **Property 1 (sources actually retrieved)**, **Property 2 (no generation without
      context)**, **Property 3 (valid provisional confidence)**. Cover: retrieve normalization;
      zero-chunk insufficiency (no Converse call, no fabricated sources); sub-threshold
      insufficiency when a threshold is set; confidence clamping; RetrievalError/GenerationError
      wrapping.
    - _Requirements: 8.6, 9.2, 9.3, 10.1, 10.3, 10.4, 6.5, 7.5_

- [x] 3. API adapter (`src/api/`)
  - [x] 3.1 Implement the query handler in `src/api/handler.py`
    - Single `handler(event, context)` (payload format 2.0). Route on `event["routeKey"]`:
      `GET /health` → 200 `{"status": "ok"}` immediately (no auth/Bedrock, no internal ids);
      `POST /query` → establish `request_id` from the request context (fallback UUID), parse +
      validate `QueryRequest` (400 naming the field on bad JSON / missing-blank question /
      out-of-range top_k / over-length question, with NO Bedrock call), resolve effective
      `top_k`, call `rag.service.answer_query(...)`, serialize `QueryResponse` to JSON 200.
    - Obtain config via `get_config()` (lazy) inside the handler; catch config `ValidationError`
      and map to the safe 500. Structured JSON logs including `request_id`; never log the token,
      full documents, or secrets — chunk ids/locations/scores only.
    - _Requirements: 1.2, 1.4, 2.1, 2.2, 5.1, 5.3, 5.4, 5.5, 5.7, 8.1, 8.7, 11.1, 11.2, 11.4, 14.5_

  - [x] 3.2 Implement error mapping in the handler
    - Map to distinct safe responses: 400 invalid request (field named); 200 insufficient
      context (valid `QueryResponse`, explicit answer, never an error status); 502
      retrieval/generation failure (upstream dependency, no internals); 500 unexpected internal
      failure. Every error body is `{"error": "<category>", "request_id": "<id>"}` with no stack
      trace, secret, or AWS resource identifier.
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 6.5, 7.5_

  - [x] 3.3 Implement the Lambda Authorizer in `src/api/authorizer.py`
    - Payload-format-2.0 simple-response `handler(event, context) -> {"isAuthorized": bool}`.
      Extract the bearer value from the `Authorization` header (case-insensitive scheme strip);
      load the expected token from Secrets Manager `get_secret_value`, cached at module scope
      for the warm lifetime; compare with `hmac.compare_digest` (constant-time).
    - Return `isAuthorized: false` for a present-but-wrong or bearer-less token, and for a
      secret-read failure (log a diagnostic with no token material). Never log/return/context
      the token.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.6, 3.7, 11.3_

  - [ ]* 3.4 Unit tests for the handler and authorizer with mocked dependencies
    - **Property 4 (invalid input never reaches Bedrock)**, **Property 5 (no secret/internal
      detail escapes)**. Cover: `/health` 200 no-auth; invalid payloads → 400 with no
      Retrieve/Converse call; valid query → schema-conforming `QueryResponse` with sources
      matching mocked chunks; internal failure → safe 500 with request_id and no leakage;
      authorizer invalid-token → `{"isAuthorized": false}`; authorizer secret-read failure →
      false with no token in output.
    - _Requirements: 19.2, 19.3, 19.4, 19.5, 3.6, 11.2, 11.4_

- [x] 4. Query_Stack (`infrastructure/stacks/rag_query_stack.py`)
  - [x] 4.1 Create `Candidate18RagQueryStack` skeleton driven by config
    - Stack resolving account/region from the CDK env; read the Foundation `KnowledgeBaseId`
      from CDK context / `KB_KNOWLEDGE_BASE_ID` env var (no hard CloudFormation cross-stack
      export) to keep the stacks independently deploy/destroyable. Fail synth clearly if the KB
      id is absent.
    - _Requirements: 14.2, 14.3, 16.1, 17.6, 18.3_

  - [x] 4.2 Provision the Token_Secret
    - `aws_secretsmanager.Secret` named `candidate18-rag-api-token` with a CDK-generated secret
      string (no literal token in source or template). Not emitted as an output.
    - _Requirements: 3.1, 3.2, 3.3_

  - [x] 4.3 Provision the Authorizer Lambda and its least-privilege role
    - `aws_lambda.Function` (currently supported Python runtime), handler
      `src/api/authorizer.handler`, env `TOKEN_SECRET_ARN`. Grant `secretsmanager:GetSecretValue`
      on exactly the Token_Secret. Own log group with bounded retention and only its own-log-group
      Logs actions. No wildcard action+resource.
    - _Requirements: 13.3, 13.5, 13.6, 12.5, 16.4_

  - [x] 4.4 Provision the Query Lambda and its least-privilege role
    - `aws_lambda.Function` (same runtime), handler `src/api/handler.handler`, env
      `KB_KNOWLEDGE_BASE_ID`, `GENERATION_MODEL_ID`, and the tunables. Grant `bedrock:Retrieve`
      on exactly the Knowledge_Base ARN and `bedrock:InvokeModel` on exactly the
      Generation_Model ARN (plus any required inference-profile ARN). NO docs-bucket / vector
      access. Own log group with bounded retention and only its own-log-group Logs actions. No
      wildcard action+resource.
    - _Requirements: 13.1, 13.2, 13.4, 13.5, 13.6, 12.5, 16.4_

  - [x] 4.5 Provision the HTTP API, routes, integration, authorizer, and output
    - `aws_apigatewayv2.HttpApi` (not REST). `GET /health` → Lambda integration, no authorizer.
      `POST /query` → same integration with an `HttpLambdaAuthorizer` (simple-response,
      identity source `$request.header.Authorization`). Emit a `ApiInvokeUrl` output. Confirm
      the synthesized template contains only pay-per-request services and none of the forbidden
      services.
    - _Requirements: 1.1, 1.2, 2.3, 3.1, 16.1, 16.2, 16.3, 17.3_

- [x] 5. CDK app wiring (`infrastructure/app.py`)
  - [x] 5.1 Instantiate the Query_Stack with explicit name, env, and tags
    - Add `Candidate18RagQueryStack` alongside the Foundation stack, explicit name, same `env`,
      inheriting the app-scope project tags (`Project`, `Environment`, `ManagedBy`, `Owner`).
      Both stacks remain independently targetable by name for deploy/destroy.
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 17.1, 17.4, 17.6_

- [x] 6. Checkpoint — synth succeeds and offline structure is sane
  - Ensure `cdk synth` produces a template for both stacks with success status and existing
    tests still pass. Ask the user if questions arise.
  - _Requirements: 16.1_

- [x] 7. Offline tests (`tests/offline/`)
  - [x]* 7.1 Template fixture synthesizing the Query_Stack once
    - Session-scoped fixture building the app/stack with a deterministic account/region and a
      test KB id, exposing the synthesized `aws_cdk.assertions.Template` (mirrors the Spec 1
      `synth_template` fixture).
    - _Requirements: 19.1_

  - [x]* 7.2 Mandatory API/auth behavior tests (mocked clients)
    - Unauthenticated → 401 (assert the `POST /query` route has an authorizer with identity
      source `$request.header.Authorization`, and the authorizer unit returns false for an
      empty/missing token); invalid token → authorizer false; invalid payload → 400 with no
      Bedrock call; valid query → schema-conforming response with sources matching mocked
      chunks.
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5_

  - [x]* 7.3 Property tests for stack least-privilege and cost (template assertions)
    - **Property 6**: no role created by the Query_Stack pairs a wildcard action with a wildcard
      resource, and no forbidden service (OpenSearch Serverless/domains, SageMaker, EC2,
      always-on ECS, NAT Gateway) appears in the template.
    - _Requirements: 13.5, 16.2, 16.3_

- [x] 8. Documentation and ADR
  - [x] 8.1 Document setup, token retrieval, deploy/destroy, and the confidence signal in the README
    - Document: deploying the Query_Stack after the Foundation_Stack (supplying the KB id),
      retrieving the token with `aws secretsmanager get-secret-value` for local client config
      (never printed into the repo), calling `GET /health` and an authenticated `POST /query`
      (curl example), `cdk destroy` naming the stack explicitly, and what the confidence signal
      represents and its limitations (heuristic, not calibrated). Record the environment
      constraints (Sandbox Bedrock block + last-confirmed date, Dev_Account demo, provisioning
      vs runtime, configurable/verify-before-deploy model ID).
    - _Requirements: 3.5, 9.5, 17.4, 17.5_

  - [x] 8.2 Record ADR `docs/adr/0003-query-api-auth.md`
    - Capture the HTTP API + Lambda Authorizer + Secrets Manager choice, the env-var KB-id
      decision (independent deploy/destroy), and the deferred-confidence/threshold decision,
      with tradeoffs.
    - _Requirements: 9.4, 17.6_

- [x] 9. Deployed smoke test (`tests/deployed/`, skips when unconfigured)
  - [x]* 9.1 Authenticated query smoke test with skip guard
    - When an API invoke URL and token are configured (env vars, mirroring the Spec 1
      skip-guard contract) and Bedrock invocation is available, send an authenticated
      `POST /query` with an in-corpus question and assert a 200 whose body conforms to
      `QueryResponse` with a non-empty `answer` and at least one source. Skip (do not fail) the
      whole scope when the API/token are absent.
    - _Requirements: 19.1, 19.6_

- [x] 10. Final checkpoint — offline suite passes; deployed smoke runnable
  - Ensure all offline tests pass and the deployed smoke test skips cleanly without an API
    configured; run a real deploy + authenticated query against the Dev_Account as a
    developer-run validation step. Ask the user if questions arise.
  - _Requirements: 19.1, 19.6_

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP;
  core implementation and documentation tasks are never optional. Per testing.md and Req 19,
  the mandatory verification is the small set in 7.2 and the deployed smoke in 9.1; the
  property/unit tests in 2.5, 3.4, and 7.3 are the cheap-and-useful additions (Req 19.7).
- Each correctness Property 1–6 maps to a test sub-task: 1 and 2 → 2.5; 3 → 2.5; 4 and 5 →
  3.4; 6 → 7.3.
- The RAG domain and handler use lazy, injectable boto3 clients so unit tests need no AWS
  credentials, matching the Spec 1 scripts' style.
- No new retrieval-backend abstraction, reranking, query rewriting, memory, streaming, or
  agent loops are introduced (design "Out of Scope").
- The only human-run action is the optional real deploy + query validation in the final
  checkpoint; there are no manual AWS console steps as tasks.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3"] },
    { "id": 2, "tasks": ["2.4"] },
    { "id": 3, "tasks": ["2.5", "3.1", "3.3"] },
    { "id": 4, "tasks": ["3.2", "3.4"] },
    { "id": 5, "tasks": ["4.1"] },
    { "id": 6, "tasks": ["4.2", "4.3", "4.4"] },
    { "id": 7, "tasks": ["4.5"] },
    { "id": 8, "tasks": ["5.1"] },
    { "id": 9, "tasks": ["6"] },
    { "id": 10, "tasks": ["7.1", "8.1", "8.2"] },
    { "id": 11, "tasks": ["7.2", "7.3", "9.1"] },
    { "id": 12, "tasks": ["10"] }
  ]
}
```