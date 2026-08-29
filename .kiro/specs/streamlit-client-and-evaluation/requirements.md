# Requirements Document

## Introduction

This is Spec 3 (the local reviewer client and lightweight evaluation slice) of the
AWS-Native Knowledge Base Agent assessment. It builds on the two implemented and deployed
specs:

- Spec 1 `knowledge-base-foundation`: a Bedrock Knowledge Base backed by S3 Vectors, seeded
  with six sample B2B SaaS documents under `sample-docs/`, including the known/weak
  question set `sample-docs/eval_questions.json`.
- Spec 2 `rag-query-api`: a deployed Amazon API Gateway HTTP API with a public `GET /health`
  route and a bearer-token-protected `POST /query` route that runs the RAG workflow and
  returns a structured JSON answer with sources, a confidence/grounding signal, and request
  metadata.

Spec 3 delivers the two remaining reviewer-facing deliverables that Spec 2 explicitly
deferred:

1. A local Streamlit reviewer client (`streamlit/app.py`) that a reviewer configures with
   only `API_BASE_URL` and `API_TOKEN`, uses to check connectivity, ask questions about the
   sample knowledge base, and see the grounded answer, its retrieved sources, its
   confidence/grounding signal, and the request ID for tracing. The client calls only the
   AWS-hosted API. It never holds AWS credentials and never calls Bedrock, S3, or the
   retrieval backend directly. It handles each documented API response shape, including the
   insufficient-context case, which is a successful grounded-negative answer rather than an
   error.

2. A lightweight evaluation deliverable that reuses and extends the existing
   `sample-docs/eval_questions.json` set into an evaluation dataset of roughly five to ten
   questions covering successful and weak examples, records a simple per-example evaluation
   table across documented dimensions, and documents deeper production evaluation as a future
   improvement without implementing it.

The exit condition is a runnable local Streamlit client that a reviewer can configure and
use end to end against the deployed API, a completed evaluation table over the dataset, and
documentation distinguishing what was implemented from what is proposed for production.

Scope is intentionally minimal and aligned with the take-home. There is no chat memory, no
streaming, no multi-page navigation, no document upload, and no direct AWS access from the
client. The client is a thin, resilient presentation layer over the existing API contract.

## Glossary

- **Streamlit_Client**: The local Streamlit application defined by this spec at
  `streamlit/app.py`. It is the reviewer-facing UI and runs on the reviewer's machine.
- **Reviewer**: The technical reviewer who configures and operates the Streamlit_Client to
  evaluate the assessment.
- **Query_Api**: The deployed Spec 2 Amazon API Gateway HTTP API that the Streamlit_Client
  calls. It exposes `GET /health` (public) and `POST /query` (bearer-token protected).
- **Api_Base_Url**: The public invoke URL of the Query_Api, supplied to the Streamlit_Client
  through the `API_BASE_URL` local configuration value.
- **Api_Token**: The bearer token that authorizes `POST /query`, supplied to the
  Streamlit_Client through the `API_TOKEN` local configuration value. It is the same
  Auth_Token stored in the Spec 2 secret; the Streamlit_Client receives only its value
  through local configuration.
- **Http_Client**: The HTTP library used by the Streamlit_Client to call the Query_Api. It
  is `requests`, already present as a dependency.
- **Query_Request**: The JSON request body the Streamlit_Client sends to `POST /query`,
  a JSON object with a required string field `question` and an optional integer field
  `top_k` in the inclusive range 1 to 10.
- **Query_Response**: The JSON success (HTTP 200) response body of `POST /query`, containing
  `answer` (string), `confidence` (number 0.0 to 1.0), `sources` (array of source objects),
  and `metadata` (object). Each source object contains `document_id`, `location`, `score`,
  and `excerpt`. The `metadata` object contains at least `model`, `retrieval_strategy`,
  `request_id`, and `latency_ms`.
- **Error_Response**: A non-2xx response from the Query_Api. For `POST /query` handler
  errors (HTTP 400, 502, 500) the body is a JSON object containing an `error` category and a
  `request_id`. For authorization rejections (HTTP 401 missing token, HTTP 403 invalid
  token) the body is the API Gateway default and may not contain a `request_id`.
- **Insufficient_Context_Answer**: A successful HTTP 200 Query_Response whose `answer`
  explicitly states that the knowledge base does not contain enough information to answer,
  typically with `confidence` 0.0 and `sources` containing only chunks actually retrieved,
  if any. It is a successful grounded-negative answer, not an error.
- **Request_Id**: The identifier attached to a request by the Query_Api, surfaced in the
  `metadata.request_id` field of a Query_Response and in the `request_id` field of a handler
  Error_Response, used to trace the request in CloudWatch.
- **Confidence_Signal**: The `confidence` number in a Query_Response, a retrieval-grounding
  heuristic produced by Spec 2, not a calibrated probability of answer correctness.
- **Sample_Documents**: The Spec 1 B2B SaaS document set under `sample-docs/`.
- **Eval_Questions_File**: The existing `sample-docs/eval_questions.json` file authored in
  Spec 1, containing a `known` list of six answerable questions and a `weak` list of two
  unsupported or ambiguous questions.
- **Evaluation_Dataset**: The evaluation question set for this spec, derived by reusing and
  extending the Eval_Questions_File, containing between five and ten questions including
  successful examples and at least two weak examples.
- **Evaluation_Table**: The simple per-example results table that records, for each
  Evaluation_Dataset question, the assessed evaluation dimensions.
- **Evaluation_Dimensions**: The per-example assessment criteria: answer grounded in
  documents, useful source returned, confidence reasonable, API response correct, and
  Streamlit rendering correct.
- **Production_Evaluation_Notes**: The documentation section describing evaluation
  capabilities appropriate for production that are intentionally not implemented in this
  spec.
- **Project_Readme**: The single top-level repository `README.md`. It is the primary
  consolidated project documentation for the whole assessment across Specs 1, 2, and 3.
  This spec reviews and updates it rather than creating a separate documentation system.
- **Reference_Project**: The original reference RAG prototype that this assessment
  productionizes. The Project_Readme explains the main changes made relative to it and why.

## Requirements

### Requirement 1: Local configuration

**User Story:** As a reviewer, I want to configure the client with only an API URL and a
token, so that I can run it locally without AWS credentials.

#### Acceptance Criteria

1. THE Streamlit_Client SHALL read the Api_Base_Url from the `API_BASE_URL` local
   environment variable.
2. THE Streamlit_Client SHALL read the Api_Token from the `API_TOKEN` local environment
   variable.
3. THE Streamlit_Client SHALL NOT require any AWS credential, AWS profile, or AWS region
   value to start or to call the Query_Api.
4. IF the `API_BASE_URL` value is absent or empty when the Streamlit_Client starts, THEN THE
   Streamlit_Client SHALL display a configuration error identifying the missing
   `API_BASE_URL` value and SHALL NOT send a request to the Query_Api.
5. IF the `API_TOKEN` value is absent or empty when the Reviewer submits a question, THEN
   THE Streamlit_Client SHALL display a configuration error identifying the missing
   `API_TOKEN` value and SHALL NOT send a request to `POST /query`.
6. THE Streamlit_Client SHALL NOT contain a hardcoded Api_Token, Api_Base_Url, AWS
   credential, or other secret value in its source code.
7. WHERE the Api_Base_Url ends with one or more trailing slash characters, THE
   Streamlit_Client SHALL construct request URLs for `GET /health` and `POST /query` without
   producing duplicate slash separators.

### Requirement 2: Security and AWS-access boundary

**User Story:** As a security-conscious reviewer, I want the client confined to the public
API, so that it can never reach AWS internals directly.

#### Acceptance Criteria

1. THE Streamlit_Client SHALL send requests only to the Api_Base_Url host and its `GET
   /health` and `POST /query` routes.
2. THE Streamlit_Client SHALL NOT call Amazon Bedrock, Amazon S3, the Knowledge Base, the
   vector store, or any other AWS service directly.
3. THE Streamlit_Client SHALL NOT import or use an AWS SDK for service calls in its request
   path.
4. THE Streamlit_Client SHALL NOT display, log, or write to disk the Api_Token value.
5. THE Streamlit_Client SHALL NOT require knowledge of any internal AWS resource identifier,
   and SHALL depend only on the Api_Base_Url and the Api_Token.
6. WHEN the Streamlit_Client sends a request to `POST /query`, THE Streamlit_Client SHALL
   include the Api_Token as a bearer token in the `Authorization` request header.

### Requirement 3: Connectivity and health check

**User Story:** As a reviewer, I want to confirm the service is reachable, so that I can
distinguish a configuration problem from a query problem.

#### Acceptance Criteria

1. THE Streamlit_Client SHALL provide a control that sends a `GET /health` request to the
   Query_Api without a bearer token.
2. WHEN the `GET /health` response has HTTP status 200, THE Streamlit_Client SHALL display a
   reachable/healthy indication to the Reviewer.
3. IF the `GET /health` request fails to connect, times out, or returns a non-200 status,
   THEN THE Streamlit_Client SHALL display an unreachable/unhealthy indication distinct from
   the healthy indication and SHALL NOT present the failure as a successful answer.
4. WHEN the Streamlit_Client sends a `GET /health` request, THE Streamlit_Client SHALL apply
   a bounded request timeout rather than waiting indefinitely.

### Requirement 4: Asking a question

**User Story:** As a reviewer, I want to type a question and submit it, so that I can query
the sample knowledge base through the API.

#### Acceptance Criteria

1. THE Streamlit_Client SHALL provide a text input for the Reviewer to enter a question and
   a control to submit it.
2. WHEN the Reviewer submits a non-blank question, THE Streamlit_Client SHALL send a `POST
   /query` request whose JSON body contains the `question` field set to the entered text and
   the `Authorization` header set to the bearer Api_Token.
3. IF the Reviewer submits a blank or whitespace-only question, THEN THE Streamlit_Client
   SHALL display an input-validation message and SHALL NOT send a request to `POST /query`.
4. WHERE the Streamlit_Client exposes a `top_k` control, THE Streamlit_Client SHALL
   constrain the selectable value to the inclusive range 1 to 10 and SHALL include the
   chosen value as the `top_k` field in the Query_Request.
5. WHERE the Streamlit_Client does not expose a `top_k` control, THE Streamlit_Client SHALL
   omit the `top_k` field so that the Query_Api applies its documented default.
6. WHEN a `POST /query` request is in progress, THE Streamlit_Client SHALL indicate that the
   request is pending and SHALL apply a bounded request timeout rather than waiting
   indefinitely.

### Requirement 5: Rendering a successful answer

**User Story:** As a reviewer, I want to read the generated answer clearly, so that I can
judge whether it addresses my question.

#### Acceptance Criteria

1. WHEN the Query_Api returns an HTTP 200 Query_Response, THE Streamlit_Client SHALL display
   the value of the `answer` field to the Reviewer.
2. WHEN the Query_Api returns an HTTP 200 Query_Response, THE Streamlit_Client SHALL render
   the answer as a normal successful result rather than as an error.
3. IF an HTTP 200 response body is not valid JSON or is missing the `answer` field, THEN THE
   Streamlit_Client SHALL display a response-format error and SHALL NOT display a fabricated
   answer.

### Requirement 6: Rendering the insufficient-context answer

**User Story:** As a reviewer, I want out-of-scope questions shown honestly, so that I can
see the system decline rather than hallucinate.

#### Acceptance Criteria

1. WHEN the Query_Api returns an Insufficient_Context_Answer with HTTP status 200, THE
   Streamlit_Client SHALL display the `answer` text as a successful grounded-negative
   result.
2. THE Streamlit_Client SHALL NOT present an Insufficient_Context_Answer as an HTTP error,
   a connectivity failure, or an authentication failure.
3. WHEN an Insufficient_Context_Answer contains an empty `sources` array, THE
   Streamlit_Client SHALL indicate that no sources were returned rather than displaying a
   fabricated source.
4. WHEN an Insufficient_Context_Answer reports a `confidence` value, THE Streamlit_Client
   SHALL display that value using the same rendering it uses for any other Query_Response.

### Requirement 7: Rendering sources

**User Story:** As a reviewer, I want to see the retrieved sources, so that I can verify the
answer is grounded in the sample documents.

#### Acceptance Criteria

1. WHEN a Query_Response contains a non-empty `sources` array, THE Streamlit_Client SHALL
   display each source element to the Reviewer.
2. FOR each displayed source, THE Streamlit_Client SHALL display the `document_id`, the
   `location`, the `score`, and the `excerpt` fields.
3. THE Streamlit_Client SHALL display only the sources present in the Query_Response and
   SHALL NOT add, synthesize, or fabricate any source.
4. WHEN a Query_Response contains an empty `sources` array, THE Streamlit_Client SHALL
   indicate that no sources were returned.
5. IF a source element is missing an expected field, THEN THE Streamlit_Client SHALL render
   the remaining fields of that source without failing the entire response display.

### Requirement 8: Rendering confidence, metadata, and request ID

**User Story:** As a reviewer, I want to see the confidence signal and request ID, so that I
can gauge grounding and trace the request in CloudWatch.

#### Acceptance Criteria

1. WHEN a Query_Response is displayed, THE Streamlit_Client SHALL display the `confidence`
   value from the response.
2. THE Streamlit_Client SHALL present the Confidence_Signal as a retrieval-grounding
   indication and SHALL NOT label it as a calibrated probability of answer correctness.
3. WHEN a Query_Response is displayed, THE Streamlit_Client SHALL display the
   `metadata.request_id` value so that the Reviewer can trace the request.
4. WHEN a Query_Response is displayed, THE Streamlit_Client SHALL display the
   `metadata.model`, `metadata.retrieval_strategy`, and `metadata.latency_ms` values.
5. WHEN a handler Error_Response contains a `request_id`, THE Streamlit_Client SHALL display
   that `request_id` to the Reviewer alongside the error indication.

### Requirement 9: Handling documented API error responses

**User Story:** As a reviewer, I want each API error shown as a clear, distinct message, so
that I understand what went wrong without seeing internal details.

#### Acceptance Criteria

1. IF `POST /query` returns HTTP 401, THEN THE Streamlit_Client SHALL display a
   missing-authentication message indicating that no valid token was supplied and SHALL NOT
   display an answer.
2. IF `POST /query` returns HTTP 403, THEN THE Streamlit_Client SHALL display an
   invalid-token message distinct from the HTTP 401 message and SHALL NOT display an answer.
3. IF `POST /query` returns HTTP 400, THEN THE Streamlit_Client SHALL display an
   invalid-request message and, WHERE the response body contains a `request_id`, SHALL
   display that `request_id`.
4. IF `POST /query` returns HTTP 502, THEN THE Streamlit_Client SHALL display an
   upstream-dependency-failure message and, WHERE the response body contains a `request_id`,
   SHALL display that `request_id`.
5. IF `POST /query` returns HTTP 500, THEN THE Streamlit_Client SHALL display an
   internal-error message and, WHERE the response body contains a `request_id`, SHALL
   display that `request_id`.
6. IF the request to `POST /query` fails to connect or exceeds the request timeout, THEN THE
   Streamlit_Client SHALL display a connectivity or timeout message distinct from the
   API-returned error messages.
7. THE Streamlit_Client SHALL NOT display a stack trace, an exception's internal detail, an
   AWS resource identifier, or the Api_Token in any error message.

### Requirement 10: Client resilience

**User Story:** As a reviewer, I want the client to stay usable after any failure, so that I
can retry without restarting it.

#### Acceptance Criteria

1. IF any `POST /query` request results in an error, timeout, or malformed response, THEN
   THE Streamlit_Client SHALL remain running and SHALL allow the Reviewer to submit another
   question.
2. IF a response body cannot be parsed as the expected JSON structure, THEN THE
   Streamlit_Client SHALL display a safe response-format message and SHALL NOT display raw
   unparsed internal detail beyond what is needed to convey the failure.

### Requirement 11: Evaluation dataset

**User Story:** As a reviewer, I want a small evaluation dataset of representative questions,
so that I can judge retrieval and grounding across clear and weak cases.

#### Acceptance Criteria

1. THE Evaluation_Dataset SHALL reuse and extend the existing Eval_Questions_File rather
   than introducing a separate, parallel question set.
2. THE Evaluation_Dataset SHALL contain between five and ten questions inclusive.
3. THE Evaluation_Dataset SHALL include successful examples whose answers are supported by
   the Sample_Documents.
4. THE Evaluation_Dataset SHALL include at least two weak examples that are ambiguous,
   unsupported, or outside the knowledge base.
5. FOR each successful example, THE Evaluation_Dataset SHALL identify the Sample_Documents
   source expected to support the answer.
6. FOR each weak example, THE Evaluation_Dataset SHALL record the reason it is weak, such as
   absent or ambiguous.

### Requirement 12: Evaluation table and dimensions

**User Story:** As a reviewer, I want a simple per-example results table, so that I can see
how the system performed across each evaluation dimension.

#### Acceptance Criteria

1. THE Evaluation_Table SHALL contain one row per question in the Evaluation_Dataset.
2. FOR each Evaluation_Dataset question, THE Evaluation_Table SHALL record an assessment for
   each of the following Evaluation_Dimensions: answer grounded in documents, useful source
   returned, confidence reasonable, API response correct, and Streamlit rendering correct.
3. THE Evaluation_Table SHALL record, for each weak example, that the observed behavior is
   an Insufficient_Context_Answer or an otherwise safe non-hallucinated outcome.
4. THE Evaluation_Table SHALL be captured in the project documentation as a simple table.
5. THE Evaluation_Table SHALL be reproducible by running the documented evaluation questions
   through the deployed Query_Api and the Streamlit_Client.

### Requirement 13: Production evaluation documentation

**User Story:** As a reviewer, I want future evaluation work documented but not built, so
that I can see production-readiness thinking without scope creep.

#### Acceptance Criteria

1. THE Production_Evaluation_Notes SHALL document evaluation capabilities appropriate for
   production that are not implemented in this spec, including larger evaluation datasets,
   retrieval metrics, answer-correctness evaluation, citation validation, LLM-as-a-judge,
   human feedback, and latency and cost monitoring.
2. THE Production_Evaluation_Notes SHALL clearly distinguish these capabilities as proposed
   future improvements rather than implemented features.
3. THE Production_Evaluation_Notes SHALL NOT require any of the listed production evaluation
   capabilities to be implemented in this spec.

### Requirement 14: Documentation and reproducibility

**User Story:** As a reviewer, I want clear setup and run instructions, so that I can operate
the client and reproduce the evaluation without guesswork.

#### Acceptance Criteria

1. THE project documentation SHALL describe how the Reviewer sets the `API_BASE_URL` and
   `API_TOKEN` values for local configuration without printing the token into the
   repository.
2. THE project documentation SHALL provide the command used to start the Streamlit_Client
   locally.
3. THE project documentation SHALL describe the end-to-end demonstration path from the
   Streamlit_Client through the Query_Api to a grounded response with sources.
4. THE project documentation SHALL clearly separate implemented capabilities from proposed
   production improvements.
5. THE project documentation SHALL NOT contain the Api_Token value, an AWS credential, or
   any other secret.
6. WHEN Spec 3 is otherwise complete, THE Project_Readme SHALL be reviewed and updated as a
   final consolidation step so that it reflects the complete implementation across Specs 1,
   2, and 3 and satisfies the take-home deliverables. This SHALL be a consolidation and
   review of existing documentation, NOT a new architecture or implementation effort, and
   SHALL NOT introduce a separate documentation system or unnecessarily duplicate
   documentation.
7. THE Project_Readme SHALL, at minimum, include or already contain each of the following,
   updating it where any item is missing or stale: (a) project overview and architecture
   summary; (b) a concise architecture flow or diagram; (c) the AWS services used and the
   rationale/tradeoffs behind the main architecture decisions; (d) the CDK stack structure
   and deployment instructions; (e) local setup and required environment variables; (f) the
   `cdk synth`, `cdk deploy`, Streamlit startup, and cleanup/`cdk destroy` instructions;
   (g) the API contract for `GET /health` and `POST /query`; (h) the authentication approach
   and how the Streamlit_Client supplies the bearer Api_Token; (i) the RAG behavior covering
   the Sample_Documents, retrieval through Bedrock Knowledge Bases, the separate Retrieve
   plus GPT-OSS Converse flow, grounding behavior, source handling, the confidence/grounding
   signal and its limitations, and insufficient-context behavior; (j) the Streamlit-to-AWS
   end-to-end flow; (k) the basic testing and validation approach; (l) the lightweight
   evaluation summary including successful and weak examples; (m) known limitations and
   environment constraints; (n) implemented capabilities versus proposed production
   improvements; and (o) the security, observability, cost, scaling, and operational
   tradeoffs.
8. WHERE an architecture decision is already recorded in an existing ADR from Spec 1 or
   Spec 2 (for example under `docs/adr/`), THE Project_Readme SHALL summarize the decision
   and link or reference the ADR rather than reproducing the ADR in full, reusing the
   documentation and decisions already produced in Specs 1 and 2 wherever possible.
9. THE Project_Readme SHALL include instructions for the final demo/evidence flow that the
   Reviewer follows to capture visual evidence manually. THE spec SHALL prepare the
   repository and the documented walkthrough only, and SHALL NOT require capturing
   screenshots or screen recordings as part of its own completion.

### Requirement 15: Client and evaluation testing

**User Story:** As a reviewer, I want a small set of tests demonstrating required client and
evaluation behavior, so that it is verified rather than assumed, without exhaustive coverage.

#### Acceptance Criteria

1. THE test suite SHALL assert, using a mocked or stubbed Http_Client, that a successful
   HTTP 200 Query_Response is rendered with its `answer`, its `sources`, and its
   `confidence` and `request_id` values, without calling any AWS service or the network.
2. THE test suite SHALL assert that an Insufficient_Context_Answer with HTTP status 200 is
   handled as a successful grounded-negative result and not as an error.
3. THE test suite SHALL assert that HTTP 401, 403, 400, 502, and 500 responses each map to a
   distinct client error indication and that no answer is displayed for them.
4. THE test suite SHALL assert that a missing `API_TOKEN` prevents a `POST /query` request
   from being sent.
5. THE test suite SHALL assert that a connectivity failure or request timeout is handled as
   a distinct message and leaves the Streamlit_Client able to accept another question.
6. THE test suite SHALL validate that the Evaluation_Dataset contains between five and ten
   questions and includes at least two weak examples.
7. Additional client, rendering, or evaluation tests MAY be added where they are cheap and
   useful, but they are not mandatory scope for this spec.

### Requirement 16: Take-home narrative documentation

**User Story:** As a reviewer, I want the README to explain the project's origins, tooling,
and data handling, so that I can assess the take-home submission on its own terms.

#### Acceptance Criteria

1. THE Project_Readme SHALL include a short explanation of the main changes made relative to
   the Reference_Project and why they were made.
2. THE Project_Readme SHALL include a short section describing how AI coding assistants or
   LLMs were used during development.
3. THE Project_Readme SHALL state whether application data is sent only to AWS services or
   also to any external (non-AWS) APIs, and SHALL be accurate for the implemented system.
4. THE content required by this requirement SHALL live in the Project_Readme and SHALL NOT
   create a separate documentation system or unnecessarily duplicate existing documentation.

## Environment Constraints and Assumptions

These are environment observations and design assumptions, not functional acceptance
criteria. They belong in the README and do not impose behavior beyond the requirements above.

- **Deployed API dependency.** The Streamlit_Client requires the Spec 2 Query_Api to be
  deployed and reachable, and a valid Api_Token, to complete a `POST /query`. Health checks
  and input validation work without a token.
- **Bedrock availability.** Producing a live successful answer for the Evaluation_Table
  requires Bedrock model invocation to be enabled in the target account. Per Spec 2, this is
  enabled in the Dev_Account and was blocked account-wide in the Sandbox_Account; re-confirm
  before relying on it.
- **API contract is fixed.** The Streamlit_Client consumes the Spec 2 response and error
  shapes as documented and does not modify the Query_Api. Any change to the API contract is
  out of scope for this spec.
- **Local execution.** The Streamlit_Client runs on the Reviewer's machine and is not
  deployed to AWS.

## Non-Goals

The following are explicitly out of scope for this spec and may be described as future
production improvements rather than implemented:

- No user-facing document upload, document management, or automated ingestion.
- No enterprise SSO, Amazon Cognito, or any authentication mechanism beyond supplying the
  existing bearer Api_Token from local configuration.
- No multi-agent systems, workflow orchestration, agent loops, reflection, query rewriting,
  or reranking.
- No chat memory or conversational history.
- No streaming responses.
- No multi-page Streamlit application or admin interface unless a concrete requirement
  justifies it.
- No changes to the Spec 1 Foundation stack or the Spec 2 Query_Api, their resources, or the
  API contract.
- No multi-region deployment and no production CI/CD.
- No implemented production evaluation systems (larger datasets, retrieval metrics,
  answer-correctness evaluation, citation validation, LLM-as-a-judge, human feedback,
  latency/cost monitoring); these are documented as future improvements only.
