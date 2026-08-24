# Requirements Document

## Introduction

This is Spec 2 (the authenticated query slice) of the AWS-Native Knowledge Base Agent
assessment. It builds directly on the Spec 1 knowledge base foundation
(`.kiro/specs/knowledge-base-foundation/`), which provisions a Bedrock Knowledge Base
backed by S3 Vectors, seeds sample documents, and verifies that the Bedrock `Retrieve`
API returns scored, attributable chunks.

Spec 2 exposes that knowledge base through an authenticated AWS-hosted HTTP API. It adds
an Amazon API Gateway HTTP API, a Lambda Authorizer that validates a bearer token, and a
query Lambda that runs the RAG workflow: retrieve context from the knowledge base, then
make a separate Amazon Bedrock Converse call to OpenAI GPT-OSS to generate a grounded
answer. The response is structured JSON containing the answer, a simple grounding/confidence
signal, the sources actually retrieved, and request metadata. Every request is traceable
through a request ID and CloudWatch logs.

The exit condition is a deployed API where `GET /health` returns a healthy status without
authentication, and an authenticated `POST /query` returns a grounded, sourced answer for a
question answerable from the sample documents, an explicit insufficient-context response
when the knowledge base does not support the answer, and safe error responses for
unauthenticated, invalid, and internal-failure conditions.

Scope is intentionally minimal and aligned with the take-home. Retrieval uses the existing
Bedrock KB `Retrieve` call behind the RAG domain; generation is a single separate Converse
call. Confidence is a simple, explainable signal derived from retrieval scores, not a
calibrated probability or a learned model. Insufficient-context handling uses retrieval
signals and prompt instructions only, with no additional evaluator model or judge layer.

This spec deliberately stops at the deployed API. The Streamlit client, the evaluation
dataset and demonstration evidence, and the final production-readiness documentation belong
to Spec 3. See the Non-Goals section.

## Glossary

- **Query_Stack**: The AWS CDK v2 (Python) stack defined by this spec that provisions the
  HTTP API, the Lambda Authorizer, the query Lambda, their IAM roles, log groups, and the
  authentication token secret. All settable resource names are prefixed `candidate18`.
- **Foundation_Stack**: The Spec 1 stack (`Candidate18KbFoundationStack`) that owns the
  Knowledge_Base. Query_Stack consumes its `KnowledgeBaseId` output and must not modify it.
- **Knowledge_Base**: The Amazon Bedrock Knowledge Base provisioned by the Foundation_Stack.
- **Http_Api**: The Amazon API Gateway HTTP API (payload format 2.0) that fronts the service.
- **Query_Lambda**: The AWS Lambda function that handles `POST /query`, runs the RAG
  workflow, and returns the structured JSON response.
- **Health_Lambda**: The handler for `GET /health`. It MAY be the same Lambda as the
  Query_Lambda routed by path, or a separate function; either satisfies this spec.
- **Lambda_Authorizer**: The API Gateway Lambda Authorizer that validates the bearer token
  on protected routes.
- **Auth_Token**: The bearer token secret value that authorizes `POST /query`, stored in
  AWS Secrets Manager (or SSM Parameter Store) and supplied to clients through local
  configuration.
- **Token_Secret**: The AWS Secrets Manager secret (or SSM SecureString parameter) that
  holds the Auth_Token.
- **RAG_Service**: The application/domain logic in `src/rag/` responsible for retrieval,
  context construction, prompt construction, generation, sources, and the
  grounding/confidence signal. It implements Bedrock Knowledge Base retrieval only; no
  abstraction for alternative retrieval backends is required.
- **Retrieve_API**: The Amazon Bedrock Agent Runtime `Retrieve` operation used to fetch
  relevant chunks with scores and source metadata from the Knowledge_Base.
- **Converse_API**: The Amazon Bedrock Runtime `Converse` operation used for generation.
- **Generation_Model**: OpenAI GPT-OSS accessed through Amazon Bedrock. The default model ID
  is `openai.gpt-oss-20b-1:0` (Bedrock runtime), which supports the Converse API and is
  available in `us-east-1`. The model ID is configurable and MUST be verified against current
  Bedrock model availability before deployment (see Environment Constraints and Assumptions).
- **Query_Request**: The JSON request body of `POST /query`.
- **Query_Response**: The JSON success response body of `POST /query`.
- **Confidence_Signal**: A simple, documented retrieval-grounding heuristic derived from
  retrieval scores. It is not a calibrated probability of answer correctness. The exact
  transformation is selected after observing real retrieval scores from the deployed
  Knowledge_Base; Bedrock retrieval scores are not assumed to be normalized to [0.0, 1.0].
- **Insufficient_Context_Response**: The explicit response returned when retrieval does not
  provide enough relevant context to answer the question from the Knowledge_Base.
- **Request_Id**: A unique identifier attached to each request, used for tracing across the
  response and CloudWatch logs.
- **Sample_Documents**: The Spec 1 B2B SaaS document set under `sample-docs/`.
- **Eval_Questions**: The `sample-docs/eval_questions.json` set of known and weak questions
  authored in Spec 1.
- **Dev_Account**: The personal AWS account used for development and demonstration, where
  Bedrock model invocation is enabled.
- **Sandbox_Account**: The shared candidate sandbox account where Bedrock model invocation
  is currently blocked account-wide.
- **Pre_Existing_Stacks**: Unrelated resources already present in the Sandbox_Account that
  must not be modified, reused, or referenced.

## Requirements

### Requirement 1: HTTP API and routes

**User Story:** As a reviewer, I want an AWS-hosted HTTP API with a health route and a query route, so that I can call the service over HTTPS using JSON.

#### Acceptance Criteria

1. WHEN the Query_Stack is deployed, THE Query_Stack SHALL provision exactly one Amazon API Gateway HTTP API (not a REST API) that serves the service over HTTPS.
2. THE Http_Api SHALL expose a route `GET /health` and a route `POST /query`.
3. WHEN a client sends a request to `POST /query` with a JSON body and the `Content-Type` set to `application/json`, THE Http_Api SHALL route the request to the Query_Lambda.
4. WHEN the Query_Lambda returns a response, THE Http_Api SHALL return a JSON response body with `Content-Type` set to `application/json`.
5. IF a request is made to a route or method that the Http_Api does not define, THEN THE Http_Api SHALL return an HTTP 404 or 405 status without invoking the Query_Lambda.
6. THE Http_Api SHALL NOT expose any internal AWS resource identifier, IAM role ARN, Knowledge_Base identifier, or stack name in a client-facing response body.

### Requirement 2: Public health endpoint

**User Story:** As a reviewer, I want an unauthenticated health check, so that I can confirm the service is reachable before configuring a token.

#### Acceptance Criteria

1. WHEN a client sends `GET /health` without any authentication credential, THE Http_Api SHALL return an HTTP 200 status.
2. WHEN `GET /health` returns HTTP 200, THE response body SHALL be JSON containing a status field whose value indicates the service is healthy.
3. THE `GET /health` route SHALL NOT require the Lambda_Authorizer and SHALL NOT require the Auth_Token.
4. THE `GET /health` response SHALL NOT include the Auth_Token, AWS credentials, secrets, or internal resource identifiers.

### Requirement 3: Authenticated query endpoint

**User Story:** As a security-conscious reviewer, I want the query endpoint to require a valid bearer token, so that only authorized callers can consume Bedrock.

#### Acceptance Criteria

1. THE `POST /query` route SHALL be protected by the Lambda_Authorizer.
2. IF a request to `POST /query` omits the bearer token (no `Authorization` header, or an `Authorization` header without a bearer value), THEN THE Http_Api SHALL deny the request with an HTTP 401 status and SHALL NOT invoke the Query_Lambda.
3. IF a request to `POST /query` presents a bearer token that does not match the Auth_Token, THEN THE Http_Api SHALL deny the request with an HTTP 401 or 403 status and SHALL NOT invoke the Query_Lambda.
4. WHEN a request to `POST /query` presents a bearer token that matches the Auth_Token, THE Lambda_Authorizer SHALL authorize the request and THE Http_Api SHALL invoke the Query_Lambda.
5. THE Lambda_Authorizer SHALL read the expected Auth_Token from the Token_Secret at runtime and SHALL NOT contain the token value in source code, environment variables, or CDK/CloudFormation outputs.
6. THE Lambda_Authorizer SHALL NOT emit the Auth_Token or any presented token value in any log entry, response header, or response body.
7. WHEN comparing a presented token to the expected Auth_Token, THE Lambda_Authorizer SHALL use a constant-time comparison.

### Requirement 4: Authentication token provisioning and storage

**User Story:** As an operator, I want the bearer token stored in a managed secret store, so that it is never hardcoded and can be rotated.

#### Acceptance Criteria

1. WHEN the Query_Stack is deployed, THE Query_Stack SHALL provision a Token_Secret in AWS Secrets Manager or AWS SSM Parameter Store (SecureString) whose name is prefixed `candidate18`.
2. THE Query_Stack SHALL NOT set, hardcode, or embed a literal Auth_Token value in source code, CDK context, or the synthesized template.
3. THE Query_Stack SHALL NOT emit the Auth_Token value as a CDK or CloudFormation output.
4. THE Query_Stack SHALL grant the Lambda_Authorizer read access scoped to exactly the Token_Secret and no other secret.
5. THE Query_Stack documentation SHALL describe how a reviewer sets or retrieves the Auth_Token value and supplies it to a client through local configuration, without printing the token into the repository.
6. IF the Token_Secret cannot be read at authorization time, THEN THE Lambda_Authorizer SHALL deny the request and log a diagnostic without exposing the secret name's value contents or any partial token.

### Requirement 5: Query request validation

**User Story:** As a reviewer, I want malformed query requests rejected with clear errors, so that the service fails safely on bad input.

#### Acceptance Criteria

1. THE Query_Request SHALL be a JSON object containing a required string field `question`.
2. THE Query_Request MAY contain an optional integer field `top_k` constrained to the inclusive range 1 to 10, kept intentionally small for cost, prompt size, and latency in this assessment scope.
3. IF the request body is not valid JSON, THEN THE Query_Lambda SHALL return an HTTP 400 status with a JSON error response and SHALL NOT call the Retrieve_API or the Converse_API.
4. IF the `question` field is missing, not a string, empty, or contains only whitespace, THEN THE Query_Lambda SHALL return an HTTP 400 status with a JSON error response identifying the invalid field and SHALL NOT call the Retrieve_API or the Converse_API.
5. IF `top_k` is present but is not an integer or falls outside the inclusive range 1 to 10, THEN THE Query_Lambda SHALL return an HTTP 400 status with a JSON error response identifying the invalid field and SHALL NOT call the Retrieve_API or the Converse_API.
6. WHERE `top_k` is absent, THE Query_Lambda SHALL apply the configured default retrieval result count validated in Spec 1 (default 5).
7. IF the `question` field exceeds a configured maximum length, THEN THE Query_Lambda SHALL return an HTTP 400 status with a JSON error response identifying the invalid field and SHALL NOT call the Retrieve_API or the Converse_API.

### Requirement 6: Retrieval through the RAG domain

**User Story:** As an engineer, I want retrieval isolated in the RAG domain, so that the API layer contains no retrieval implementation details.

#### Acceptance Criteria

1. WHEN a valid Query_Request is received, THE RAG_Service SHALL retrieve context from the Knowledge_Base using the Retrieve_API with `numberOfResults` equal to the effective `top_k`.
2. THE Query_Lambda SHALL delegate retrieval to the RAG_Service and SHALL NOT call the Retrieve_API directly from API-layer request-handling code.
3. THE RAG_Service SHALL read the Knowledge_Base identifier from configuration or stack outputs and SHALL NOT hardcode it.
4. WHEN retrieval returns results, THE RAG_Service SHALL preserve, for each retrieved chunk, its content excerpt, source location, retrieval score, and source metadata.
5. IF the Retrieve_API call fails with a service error, THEN THE RAG_Service SHALL surface a retrieval-failure condition distinct from an insufficient-context condition.
6. THE RAG_Service SHALL be defined so that the query workflow does not depend on API Gateway types, and SHALL implement Bedrock Knowledge Base retrieval only, without an abstraction layer for alternative retrieval backends.

### Requirement 7: Grounded generation with GPT-OSS

**User Story:** As a reviewer, I want answers generated only from retrieved context, so that the system does not invent facts.

#### Acceptance Criteria

1. WHEN retrieval returns at least one relevant chunk, THE RAG_Service SHALL construct a prompt that includes the retrieved context and instructs the Generation_Model to answer only from that context, to avoid inventing missing facts, and to state when the context is insufficient.
2. THE RAG_Service SHALL generate the answer with a single Amazon Bedrock Converse_API call to the Generation_Model, separate from the Retrieve_API call.
3. THE RAG_Service SHALL NOT use the Bedrock Knowledge Bases `RetrieveAndGenerate` operation for generation.
4. THE RAG_Service SHALL read the Generation_Model identifier and the AWS region from configuration and SHALL NOT hardcode the model identifier in domain logic.
5. IF the Converse_API call fails with a service error, THEN THE RAG_Service SHALL surface a generation-failure condition distinct from a retrieval-failure condition and distinct from an insufficient-context condition.
6. THE RAG_Service SHALL bound generation output using a configured maximum output token count.

### Requirement 8: Structured query response

**User Story:** As a reviewer, I want a documented JSON response schema, so that a client can render the answer, its sources, and its grounding signal.

#### Acceptance Criteria

1. WHEN the Query_Lambda answers a valid authenticated query successfully, THE Query_Response SHALL be a JSON object containing the fields `answer`, `confidence`, `sources`, and `metadata`.
2. THE `answer` field SHALL be a string.
3. THE `confidence` field SHALL be a number in the inclusive range 0.0 to 1.0.
4. THE `sources` field SHALL be an array in which each element contains a document identifier, a chunk identifier or source location, a retrieval score, and a content excerpt.
5. THE `metadata` field SHALL be a JSON object containing at least the Generation_Model identifier, a retrieval-strategy label, the Request_Id, and a latency measurement in milliseconds.
6. EVERY element of the `sources` array SHALL correspond to a chunk actually returned by the Retrieve_API for that query, and THE Query_Response SHALL NOT contain a fabricated or non-retrieved source.
7. WHEN the Query_Lambda returns a successful Query_Response, THE HTTP status SHALL be 200.

### Requirement 9: Confidence and grounding signal

**User Story:** As a reviewer, I want a simple explainable confidence value, so that I can gauge grounding without over-trusting it.

#### Acceptance Criteria

1. THE Confidence_Signal SHALL be derived from the retrieval scores of the chunks used for the answer, using a simple documented heuristic, and SHALL NOT require an additional model or judge to compute.
2. THE Confidence_Signal SHALL be a number in the inclusive range 0.0 to 1.0. THE derivation SHALL NOT assume that raw Bedrock retrieval scores are already normalized to that range.
3. WHEN retrieval returns zero chunks, THE Confidence_Signal SHALL take the value assigned to an insufficient-context outcome.
4. THE exact confidence transformation SHALL be selected after observing real retrieval scores from the deployed Knowledge_Base and SHALL be documented once chosen; this spec does not lock in a formula.
5. THE Query_Stack documentation SHALL describe what the Confidence_Signal represents and its limitation that it is a retrieval-grounding heuristic and not a calibrated probability of answer correctness.

### Requirement 10: Insufficient-context handling

**User Story:** As a reviewer, I want out-of-scope questions handled honestly, so that the system does not hallucinate when the knowledge base cannot answer.

#### Acceptance Criteria

1. WHEN retrieval returns zero chunks, THE RAG_Service SHALL return an Insufficient_Context_Response and SHALL NOT call the Converse_API.
2. THE RAG_Service MAY use a configurable relevance threshold to treat low-scoring retrieval as insufficient context. WHERE such a threshold is used, its default SHALL be chosen based on observed retrieval behavior from the deployed Knowledge_Base and SHALL be documented; no fixed threshold value is assumed by this spec.
3. THE Insufficient_Context_Response SHALL be returned with HTTP status 200 and SHALL conform to the Query_Response schema, with the `answer` explicitly stating that the knowledge base does not contain enough information to answer.
4. WHEN an Insufficient_Context_Response is returned, THE `sources` array SHALL contain only chunks actually retrieved, if any, and SHALL NOT contain fabricated sources.
5. THE insufficient-context determination SHALL use retrieval signals and prompt instructions only, and SHALL NOT introduce an additional evaluator model, judge model, or agent loop.

### Requirement 11: Error handling and safe responses

**User Story:** As a reviewer, I want failures returned as safe, categorized errors, so that clients never see stack traces or secrets.

#### Acceptance Criteria

1. THE Query_Lambda SHALL map the following conditions to distinct client responses: unauthorized request, invalid request, insufficient retrieval context, retrieval failure, generation failure, and unexpected internal failure.
2. IF an unexpected internal failure occurs, THEN THE Query_Lambda SHALL return an HTTP 500 status with a JSON error response and SHALL NOT include a stack trace, exception message internals, or any AWS resource identifier in the response body.
3. IF a retrieval failure or a generation failure occurs, THEN THE Query_Lambda SHALL return an HTTP 502 or 503 status with a JSON error response indicating an upstream dependency failure without exposing internal details.
4. EVERY error response SHALL be a JSON object containing an error indication and the Request_Id, and SHALL NOT contain the Auth_Token, AWS credentials, secrets, or internal stack identifiers.
5. THE insufficient-context outcome SHALL be represented as a successful HTTP 200 Query_Response per Requirement 10 and SHALL NOT be represented as an HTTP error status.

### Requirement 12: Observability and request tracing

**User Story:** As a reviewer, I want each request traceable, so that I can follow a query through CloudWatch using a request ID.

#### Acceptance Criteria

1. WHEN the Query_Lambda handles a request, THE Query_Lambda SHALL generate or propagate a Request_Id and SHALL include it in the Query_Response metadata or error response.
2. THE Query_Lambda SHALL write structured log entries to Amazon CloudWatch that include the Request_Id for the request lifecycle.
3. THE Query_Lambda and Lambda_Authorizer SHALL NOT log the Auth_Token, any presented bearer token, AWS credentials, or complete secret values.
4. THE Query_Lambda SHALL NOT log the full content of retrieved documents; it MAY log chunk identifiers, source locations, and scores.
5. WHEN the Query_Stack is deployed, THE Query_Stack SHALL provision a CloudWatch log group for the Query_Lambda and for the Lambda_Authorizer with a bounded retention period rather than indefinite retention.

### Requirement 13: Least-privilege IAM

**User Story:** As a security-conscious engineer, I want each Lambda scoped to only what it needs, so that no function holds excess permissions.

#### Acceptance Criteria

1. THE Query_Stack SHALL grant the Query_Lambda execution role `bedrock:Retrieve` scoped to exactly the Knowledge_Base ARN and no other knowledge base.
2. THE Query_Stack SHALL grant the Query_Lambda execution role `bedrock:InvokeModel` scoped to exactly the configured Generation_Model ARN (and any required inference-profile ARN) and no other model. THE Converse_API call is authorized by `bedrock:InvokeModel`; no IAM action named after the Converse API is used.
3. THE Query_Stack SHALL grant the Lambda_Authorizer execution role read access scoped to exactly the Token_Secret and no other secret.
4. THE Query_Stack SHALL NOT grant the Query_Lambda direct read or write access to the Foundation_Stack document bucket or the vector store, because the query path reaches documents only through retrieval.
5. THE Query_Stack SHALL NOT attach a policy statement pairing a wildcard action (`*`) with a wildcard resource (`*`) to any role it creates, except where an AWS API requires a wildcard resource, in which case the action SHALL remain scoped.
6. THE Query_Stack SHALL grant each Lambda only the CloudWatch Logs actions required to write to its own log group.

### Requirement 14: Configuration and portability

**User Story:** As an engineer deploying to a different account, I want account-specific values externalized, so that the same source code deploys elsewhere by changing configuration only.

#### Acceptance Criteria

1. THE Query_Stack and RAG_Service SHALL derive the AWS region, Generation_Model identifier, maximum output tokens, effective retrieval result count, and maximum question length from configuration rather than values hardcoded in application logic. WHERE a relevance threshold is used for insufficient-context detection (Requirement 10), it SHALL likewise be externalized to configuration; no fixed threshold value is assumed by this spec, and its default, if used, is selected after observing real retrieval scores.
2. THE Query_Lambda SHALL obtain the Knowledge_Base identifier from configuration, an environment variable, or the Foundation_Stack output, and SHALL NOT hardcode it.
3. THE Query_Stack SHALL NOT contain hardcoded AWS account identifiers, region identifiers, Generation_Model identifiers, or token values in application logic.
4. WHERE a configuration value is absent, THE Query_Stack SHALL apply the corresponding documented default, reusing the Spec 1 configuration model where a value already exists there.
5. IF a supplied configuration value fails validation against its documented type and bounds, THEN synthesis or handler initialization SHALL fail with an error identifying the invalid configuration value rather than proceeding with an invalid value.

### Requirement 15: Resource tagging

**User Story:** As an operator of a shared account, I want all resources tagged, so that this project's resources are identifiable and separable.

#### Acceptance Criteria

1. WHEN the Query_Stack is deployed, THE Query_Stack SHALL apply the tag `Project` set to `aws-native-kb-agent` to every provisioned resource that supports tagging.
2. WHEN the Query_Stack is deployed, THE Query_Stack SHALL apply the tag `Environment` set to `dev` to every provisioned resource that supports tagging.
3. WHEN the Query_Stack is deployed, THE Query_Stack SHALL apply the tag `ManagedBy` set to `CDK` to every provisioned resource that supports tagging.
4. WHEN the Query_Stack is deployed, THE Query_Stack SHALL apply the tag `Owner` set to `candidate18` to every provisioned resource that supports tagging.
5. IF a provisioned resource type does not support tagging, THEN THE Query_Stack SHALL complete deployment without failure and SHALL omit tags only for that resource.

### Requirement 16: Cost-conscious design

**User Story:** As a budget-constrained reviewer, I want the API to avoid always-on infrastructure, so that the assessment stays within the $20 budget.

#### Acceptance Criteria

1. THE Query_Stack SHALL provision only services billed on a pay-per-request or on-demand basis with no provisioned minimum capacity and no continuously running compute.
2. THE Query_Stack SHALL NOT provision any of the following: Amazon OpenSearch Serverless, dedicated Amazon OpenSearch domains, Amazon SageMaker, continuously running compute instances (including EC2 instances and always-on ECS services), or NAT Gateways.
3. IF a synthesized template contains any resource from the prohibited list in criterion 2, THEN THE Query_Stack SHALL be treated as failing validation and SHALL NOT be deployed.
4. THE Query_Stack SHALL use a currently supported Lambda Python runtime for its functions. The specific runtime version and architecture are implementation/design choices.

### Requirement 17: Synthesis, deployment, and teardown

**User Story:** As a reviewer, I want reproducible deploy and teardown, so that I can provision and remove the API cleanly.

#### Acceptance Criteria

1. WHEN `cdk synth` is run with a valid configuration, THE Query_Stack SHALL produce a CloudFormation template and exit with a success status code.
2. WHEN `cdk deploy` is run against the Dev_Account with the Foundation_Stack already deployed, THE Query_Stack SHALL provision every declared resource and reach stack status `CREATE_COMPLETE`.
3. WHEN `cdk deploy` completes, THE Query_Stack SHALL emit a CloudFormation output containing the invoke URL of the Http_Api.
4. WHEN `cdk destroy` is run naming the Query_Stack explicitly, THE Query_Stack SHALL remove all resources it created and reach stack status `DELETE_COMPLETE`, leaving the Foundation_Stack and all Pre_Existing_Stacks unchanged.
5. THE Query_Stack SHALL be deployable and destroyable independently of the Foundation_Stack, consuming the Foundation_Stack's Knowledge_Base identifier through configuration or a cross-stack reference without modifying the Foundation_Stack.

### Requirement 18: Shared-account safety

**User Story:** As an operator of a shared account, I want strict isolation from existing work, so that unrelated resources are never affected.

#### Acceptance Criteria

1. WHEN the Query_Stack provisions a resource whose name can be set, THE Query_Stack SHALL prefix that resource name with the exact string `candidate18`.
2. THE Query_Stack SHALL NOT reference, modify, reuse, or delete the Pre_Existing_Stacks or any resource belonging to the Pre_Existing_Stacks.
3. THE Query_Stack SHALL NOT modify, reconfigure, or delete any resource owned by the Foundation_Stack; it SHALL only read the Knowledge_Base identifier and invoke the Retrieve_API against it.
4. WHERE teardown is performed, THE Query_Stack SHALL be identified by an explicit stack name so that destruction affects only the Query_Stack.

### Requirement 19: API and authentication testing

**User Story:** As a reviewer, I want a small set of tests demonstrating the required API and authentication behavior, so that it is verified rather than assumed, without pursuing exhaustive coverage.

#### Acceptance Criteria

1. THE Query_Stack test suite SHALL include an offline scope that runs with mocked AWS clients without any deployed resources, and a deployed smoke scope that runs only when a deployed Http_Api and a usable token are configured, and SHALL skip the deployed smoke scope when they are not configured rather than failing.
2. THE test suite SHALL assert that an unauthenticated request to `POST /query` is rejected with HTTP 401, whether API Gateway rejects the missing `Authorization` identity source before invoking the Lambda_Authorizer or the Lambda_Authorizer rejects it when evaluated directly.
3. WHEN the offline scope runs, THE test suite SHALL assert that a request with an invalid bearer token is rejected by the Lambda_Authorizer logic.
4. WHEN the offline scope runs, THE test suite SHALL assert that an invalid Query_Request (invalid JSON, missing or empty `question`, or out-of-range `top_k`) is rejected with an HTTP 400 response and does not call the Retrieve_API or the Converse_API.
5. WHEN the offline scope runs with mocked Retrieve and Converse clients, THE test suite SHALL assert that a valid query returns a response conforming to the documented Query_Response schema, including a `sources` array whose elements correspond to the mocked retrieved chunks.
6. WHEN a deployed Http_Api and token are configured and Bedrock invocation is available, THE deployed smoke scope SHALL demonstrate a successful authenticated `POST /query` returning a schema-conforming response.
7. Additional unit, CDK-template, IAM, failure-path, or integration tests MAY be added where they are cheap and useful, but they are not mandatory scope for this spec.

## Environment Constraints and Assumptions

These are environment observations and design assumptions, not functional acceptance
criteria. They are recorded here and belong in the README / ADR documentation; they do not
impose behavior the Query_Stack must implement beyond what the requirements above state.

- **Sandbox_Account Bedrock limitation.** Bedrock model invocation is currently blocked
  account-wide in the Sandbox_Account, so `POST /query` cannot complete generation there.
  This limitation, and the date it was last confirmed, should be recorded in the README so a
  resolved condition can be distinguished later. (Confirmed during Spec 1; re-confirm before
  relying on it.)
- **Dev_Account is the demonstration environment.** Development and demonstration run against
  the Dev_Account, where Bedrock inference is confirmed enabled.
- **Provisioning vs runtime split.** Runtime Bedrock and Secrets access happens under the
  stack-created Lambda execution and authorizer roles, not the developer identity. A
  permission denial observed from the developer identity is not evidence that the deployed
  roles lack the permission, and a working local call is not evidence a deployed role has it.
  Runtime permissions are granted explicitly and least-privilege per Requirement 13.
- **Generation model.** The Generation_Model default is `openai.gpt-oss-20b-1:0`, invoked
  through the Converse_API (`bedrock:InvokeModel`). The model ID is configurable and MUST be
  re-verified against the current Bedrock model card and regional availability before
  deployment; it is not assumed from memory.
- **Retrieval scores.** Raw Bedrock KB retrieval scores are not assumed to be normalized to
  [0.0, 1.0]. The Confidence_Signal transformation and any relevance threshold default are
  chosen after observing real scores from the deployed Knowledge_Base and then documented.

## Non-Goals

The following are explicitly out of scope for this spec and belong to later specs:

- No Streamlit client. The reviewer UI is Spec 3.
- No evaluation dataset scoring, evaluation table, or demonstration evidence capture. Spec 3.
- No final production-readiness documentation (larger eval datasets, retrieval metrics,
  answer-correctness evaluation, citation validation, LLM-as-a-judge, human feedback,
  latency/cost monitoring). Spec 3 and beyond.
- No changes to the Foundation_Stack or its Knowledge_Base, buckets, index, or service role.
- No new retrieval-backend abstraction layer beyond the single Bedrock KB retrieval
  implementation; alternative backends remain a documented future option, not code.
- No calibrated confidence model, reranking, query rewriting, conversational memory,
  streaming responses, agent loops, or multi-agent orchestration.
- No user-facing document upload, document management, or automated ingestion.
- No Amazon Cognito, enterprise SSO, or API-key-based authentication; the bearer-token
  Lambda Authorizer is the only authentication mechanism.
