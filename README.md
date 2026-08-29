# AWS-Native Knowledge Base Agent

An AWS-native Retrieval-Augmented Generation (RAG) service. This repository takes a
data-science RAG prototype and productionizes it as an engineering-owned AWS service:
CDK-defined infrastructure, an authenticated API, a pre-seeded sample knowledge base,
source-grounded answers, and a local Streamlit reviewer client.

The work is delivered in three specs, **all implemented**:

- **Spec 1 (Knowledge Base Foundation) is implemented**: an Amazon Bedrock Knowledge
  Base backed by Amazon S3 Vectors, a source-document bucket, a least-privilege service
  role, an S3 data source, sample documents, and reproducible seed and
  retrieval-verification scripts.
- **Spec 2 (RAG Query API) is implemented**: an Amazon API Gateway HTTP API with a
  public `GET /health` and a token-protected `POST /query`, a Lambda Authorizer that
  validates a bearer token against AWS Secrets Manager, and a query Lambda that runs the
  RAG workflow (Bedrock KB `Retrieve`, then a separate GPT-OSS `Converse` call) and
  returns a grounded, sourced JSON answer with a confidence/grounding signal.
- **Spec 3 (Streamlit reviewer client and evaluation) is implemented**: a local
  Streamlit client (`streamlit/app.py`) configured with only `API_BASE_URL` and
  `API_TOKEN` that talks solely to the deployed API over HTTPS, plus a lightweight
  evaluation dataset and table under `docs/evaluation.md`. The client holds no AWS
  credentials and never calls Bedrock, S3, or the retrieval backend directly.

## Architecture at a glance

The system is a serverless, cost-conscious RAG service. A local Streamlit client is the
only reviewer-facing surface; every AWS interaction happens behind the authenticated API
boundary.

```
Reviewer (browser)
  → Streamlit client (streamlit/app.py, local; only API_BASE_URL + API_TOKEN)
    → HTTPS + bearer token
      → Amazon API Gateway HTTP API
        → Lambda Authorizer (validates bearer token vs. Secrets Manager)  [POST /query only]
        → Query Lambda
            → RAG domain: Bedrock KB Retrieve  → context
                          Bedrock Converse (GPT-OSS)  → grounded answer
        → Amazon CloudWatch (structured logs, request_id)
      ← structured JSON (QueryResponse | safe error)
    ← classified outcome
  ← rendered answer / sources / confidence / request_id  (or a distinct safe message)
```

**AWS services and why.** Amazon API Gateway HTTP API + AWS Lambda give a pay-per-request,
no-idle-compute front door (cheaper and simpler than a REST API or always-on compute).
Amazon Bedrock provides both retrieval (Knowledge Bases) and generation (GPT-OSS via the
Converse API) without managing model infrastructure. Amazon S3 stores the source documents;
Amazon S3 Vectors is the vector store behind the Knowledge Base, chosen over Amazon
OpenSearch Serverless to avoid a continuous base-capacity charge and stay inside the budget.
AWS Secrets Manager holds the bearer token so no secret is in source or a stack output.
Amazon CloudWatch captures structured logs keyed by `request_id`. IAM roles are
least-privilege and stack-created. These decisions and their tradeoffs are recorded in the
ADRs — see [Architecture decision records](#architecture-decision-records).

## Prerequisites

- Python 3.13
- AWS CDK v2 CLI (`npm install -g aws-cdk`)
- AWS credentials for the target account, with a CDK-bootstrapped environment
  (`cdk bootstrap`) in the region you deploy to
- The account must have Amazon Bedrock model access enabled for the embedding model
  (`amazon.titan-embed-text-v2:0`); ingestion cannot complete without it

## Setup

Install runtime dependencies (CDK + boto3 + pydantic + the Streamlit client and its
`requests` HTTP client), and dev dependencies for the offline test suite:

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# bash/zsh:          source .venv/bin/activate

pip install -r requirements.txt        # runtime / infrastructure
pip install -r requirements-dev.txt    # adds pytest + hypothesis (offline tests)
```

Account and region are read from the CDK environment, never hardcoded. Export them
before deploying so the same source deploys to any account by changing configuration
only:

```bash
export CDK_DEFAULT_ACCOUNT=<your-account-id>
export CDK_DEFAULT_REGION=us-east-1
```

## Knowledge Base Foundation: deploy → seed → retrieve

The CDK app lives in `infrastructure/` and is invoked as `python app.py` (see
`infrastructure/cdk.json`), so run the CDK commands from that directory. The single
stack it defines is named explicitly: **`Candidate18KbFoundationStack`**.

### 1. Synthesize

```bash
cd infrastructure
cdk synth
```

Produces the CloudFormation template (written under `../cdk.out`) and exits non-zero
without a template if configuration or synthesis fails.

### 2. Deploy the Foundation stack

```bash
# from infrastructure/
cdk deploy Candidate18KbFoundationStack
```

Naming the stack explicitly keeps the operation scoped to this project's stack and
leaves any unrelated stacks in a shared account untouched. On success the stack emits
these CloudFormation outputs, which the scripts read automatically:
`DocsBucketName`, `VectorBucketName`, `VectorIndexName`, `KnowledgeBaseId`,
`DataSourceId`, `KbServiceRoleArn`.

### 3. Seed the knowledge base

Upload the sample documents from `sample-docs/` and trigger + poll a Bedrock ingestion
job to a terminal state. Run from the repository root:

```bash
python scripts/seed_knowledge_base.py
```

By default the script reads the Docs bucket name, Knowledge Base id, and Data Source id
from the `Candidate18KbFoundationStack` CloudFormation outputs. Nothing is hardcoded.
Optional overrides:

- `--stack-name <name>` (or `KB_STACK_NAME`) to read outputs from a different stack
- `--region <region>` (or `CDK_DEFAULT_REGION` / `AWS_REGION`) for the CloudFormation lookup
- `KB_DOCS_BUCKET_NAME`, `KB_KNOWLEDGE_BASE_ID`, `KB_DATA_SOURCE_ID` to supply
  identifiers directly, bypassing the stack lookup

The script uploads each document with a stable key equal to its filename (re-runs
overwrite in place, so there is exactly one copy per document), then starts the
ingestion job and polls until it completes, fails, or times out. It exits non-zero on a
missing identifier, a failed ingestion, or a timeout.

### 4. Verify retrieval

Confirm the index returns scored, attributable chunks for the known evaluation
questions in `sample-docs/eval_questions.json`. Run from the repository root:

```bash
python scripts/verify_retrieval.py
```

For each result it prints the retrieval score, the source location, and a content
excerpt. If a query returns zero results it reports an insufficient result (the index
is not yet populated) and exits non-zero rather than reporting success. Optional
overrides:

- `--stack-name <name>` (or `KB_STACK_NAME`) to read the Knowledge Base id from a
  different stack
- `--region <region>` for the CloudFormation lookup
- `--top-k <n>` (1–100) to override the number of results per query; defaults to
  `retrieval_top_k` from the resolved configuration
- `KB_KNOWLEDGE_BASE_ID` to supply the Knowledge Base id directly

## Teardown

Destroy the stack by naming it explicitly, so the operation affects only this project's
stack in a shared account:

```bash
cd infrastructure
cdk destroy Candidate18KbFoundationStack
```

### Emptying buckets before destruction

Both S3 buckets are created with a `DESTROY` removal policy, but a non-empty S3 bucket
blocks its own deletion:

- **Docs bucket** — created with `auto_delete_objects=True`, so CDK empties it
  automatically during `cdk destroy`. No manual step is normally required.
- **Vector bucket** — has no auto-delete helper. If it still contains objects (vectors
  written during ingestion), delete all objects from it before running `cdk destroy`,
  otherwise the stack deletion will fail on the non-empty bucket.

## RAG Query API: deploy → token → query → teardown

Spec 2 adds a second stack, **`Candidate18RagQueryStack`**, on top of the Foundation
stack. It provisions the HTTP API, the Lambda Authorizer, the query Lambda, their
least-privilege roles and log groups, and the bearer-token secret. The two stacks are
independently deployable and destroyable: the Query stack consumes the Foundation
`KnowledgeBaseId` through configuration (an environment variable / CDK context), not a
hard CloudFormation cross-stack export.

### 1. Supply the Foundation Knowledge Base id

The Query stack requires the Foundation `KnowledgeBaseId` at synth time and fails fast
if it is absent (it is only instantiated once the id is provided, so `cdk synth` without
it still synthesizes the Foundation stack alone). Read the id from the deployed
Foundation stack outputs and export it:

```bash
# from the repository root; reads the KnowledgeBaseId output
aws cloudformation describe-stacks \
  --stack-name Candidate18KbFoundationStack \
  --query "Stacks[0].Outputs[?OutputKey=='KnowledgeBaseId'].OutputValue" \
  --output text

export KB_KNOWLEDGE_BASE_ID=<knowledge-base-id-from-above>
```

The id may instead be supplied through CDK context
(`-c queryApi='{"knowledgeBaseId": "<id>"}'` or `-c knowledgeBaseId=<id>`).

### 2. Deploy the Query stack

Deploy after the Foundation stack, naming the stack explicitly so the operation stays
scoped to this project in a shared account:

```bash
cd infrastructure
cdk deploy Candidate18RagQueryStack
```

On success the stack emits an `ApiInvokeUrl` CloudFormation output — the base URL of the
HTTP API. No token, secret, or internal identifier is emitted as an output. Capture the
URL:

```bash
export API_BASE_URL=$(aws cloudformation describe-stacks \
  --stack-name Candidate18RagQueryStack \
  --query "Stacks[0].Outputs[?OutputKey=='ApiInvokeUrl'].OutputValue" \
  --output text)
```

### 3. Retrieve the bearer token

CDK generates the token value into an AWS Secrets Manager secret named
**`candidate18-rag-api-token`**; the value never appears in source, the synthesized
template, or a stack output. Retrieve it for local client configuration — do **not**
paste the value into the repository or commit it:

```bash
export API_TOKEN=$(aws secretsmanager get-secret-value \
  --secret-id candidate18-rag-api-token \
  --query SecretString --output text)
```

`API_BASE_URL` and `API_TOKEN` are the only two values a local client (the Spec 3
Streamlit app, or `curl`) needs; the client never uses AWS credentials and never calls
Bedrock or S3 directly.

### 4. Call the API

`GET /health` is public and needs no token:

```bash
curl "$API_BASE_URL/health"
# {"status": "ok"}
```

`POST /query` requires the bearer token. Send a JSON body with a `question` (and an
optional `top_k`, 1–10):

```bash
curl -X POST "$API_BASE_URL/query" \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question": "How long do customers have to request a refund?"}'
```

A successful call returns HTTP 200 with the documented response schema:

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

A request with no `Authorization` header is rejected with HTTP 401 before the Lambda
runs; a present-but-wrong token is rejected by the authorizer. An out-of-scope question
returns HTTP 200 with an explicit insufficient-context answer and `confidence` 0.0
rather than a fabricated answer. Invalid input (bad JSON, missing/blank `question`,
out-of-range `top_k`, over-length question) returns HTTP 400 naming the field, and
upstream retrieval/generation failures return HTTP 502; error bodies carry only a
category message and the `request_id`, never a stack trace, secret, or AWS resource
identifier.

### 5. Teardown

Destroy the Query stack by naming it explicitly. Because the KB id is consumed through
configuration rather than a hard cross-stack export, destroying either stack never
blocks the other:

```bash
cd infrastructure
cdk destroy Candidate18RagQueryStack
```

This removes only the Query stack's resources (HTTP API, both Lambdas, their log groups
and roles, and the token secret) and leaves the Foundation stack and any unrelated
stacks untouched.

## Streamlit reviewer client (Spec 3): configure → run → query

The local reviewer client lives in `streamlit/` and is the only reviewer-facing surface.
It is a thin, resilient presentation layer over the Spec 2 API contract: it reads only
`API_BASE_URL` and `API_TOKEN`, uses `requests` for every call, imports no AWS SDK in its
request path, and never calls Bedrock, S3, or the retrieval backend directly. It reuses the
Spec 2 `QueryResponse` Pydantic model (`src/common/api_models.py`) so the client and API
share one contract and cannot drift.

### 1. Install the client dependency

`streamlit` is pinned in `requirements.txt`; `requests` is already present and is reused as
the HTTP client. Installing runtime dependencies (see [Setup](#setup)) installs both. No AWS
credentials are needed to run the client.

### 2. Configure the two local values

The client needs exactly two values — the public API URL and the bearer token — and nothing
else. Set them as environment variables **without printing the token into the repository or a
shared terminal transcript**. Assign the value directly from Secrets Manager rather than
echoing it:

```bash
# PowerShell
$env:API_BASE_URL = "https://<your-api-id>.execute-api.<region>.amazonaws.com"
# assign from the secret without displaying it
$env:API_TOKEN = (aws secretsmanager get-secret-value `
  --secret-id candidate18-rag-api-token --query SecretString --output text)
```

```bash
# bash / zsh
export API_BASE_URL="https://<your-api-id>.execute-api.<region>.amazonaws.com"
export API_TOKEN=$(aws secretsmanager get-secret-value \
  --secret-id candidate18-rag-api-token --query SecretString --output text)
```

Do not paste the token value into any file in the repository. The client never displays,
logs, or writes the token to disk; it sends it only as a bearer credential on `POST /query`.

### 3. Start the client

Run from the repository root:

```bash
streamlit run streamlit/app.py
```

If `API_BASE_URL` is missing when the app starts, it shows a configuration error naming
`API_BASE_URL` and sends nothing. If `API_TOKEN` is missing when a question is submitted, it
shows a configuration error naming `API_TOKEN` and does not POST.

### 4. Streamlit → AWS end-to-end flow

```
Reviewer types a question in the Streamlit client
  → client POST /query with Authorization: Bearer <token>  (GET /health carries no token)
    → API Gateway HTTP API
      → Lambda Authorizer validates the token against Secrets Manager
      → Query Lambda → RAG (Bedrock KB Retrieve → GPT-OSS Converse)
    ← HTTP 200 QueryResponse (or a documented 4xx/5xx / connectivity failure)
  → client classifies the result into exactly one outcome
← Streamlit renders the answer, each source, the confidence signal, and request_id
  (or a distinct, safe message for each error, keeping the client usable for a retry)
```

The client maps every documented API result to exactly one outcome: HTTP 200 to a
successful answer; the grounded-negative 200 (`confidence` 0.0, empty sources) to an honest
insufficient-context result rendered as a success, not an error; 401/403/400/502/500 and a
connectivity/timeout failure each to a distinct, safe message. A 200 body that fails
`QueryResponse` validation is shown as a response-format error with no fabricated answer or
source. Error messages never include a token, stack trace, or AWS resource identifier.

## The confidence / grounding signal

Every `POST /query` response includes a `confidence` value in the range 0.0–1.0. It is a
**retrieval-grounding heuristic**, not a calibrated probability of answer correctness —
do not read it as "the model is 83% sure the answer is right."

What it represents today (a deliberately provisional formula):

- **0.0** when retrieval returns no usable context, i.e. the insufficient-context case.
  The API then returns an explicit "the knowledge base does not contain enough
  information" answer rather than generating one.
- **Otherwise** the top retrieved chunk's raw Bedrock retrieval score, clamped into
  `[0.0, 1.0]`. Raw Bedrock/S3 Vectors scores are not assumed to be normalized to that
  range, so the clamp keeps the response contract valid without pretending the number is
  calibrated.

Limitations and rationale:

- It is derived purely from retrieval scores; no second model or judge computes it.
- The exact transformation is intentionally **not locked**. A richer transformation
  (for example a min–max over the retrieved batch, or a scaled function) will be chosen
  only after observing real retrieval scores from the deployed Knowledge Base, and then
  documented here.
- A configurable relevance threshold for treating low-scoring retrieval as insufficient
  context is supported but defaults to **unused** (`None`), so only the zero-result case
  is insufficient out of the box. A numeric default will be selected from observed
  scores before it is enabled.

## Tests

The suite is split into two scopes (see `pyproject.toml` markers):

```bash
# Offline scope: no deployed resources or AWS credentials required. Covers the
# synthesized CloudFormation template assertions AND the Spec 3 client tests,
# which exercise the HTTP layer with a stubbed `requests` (no network, no AWS,
# Streamlit never driven).
pytest -m offline

# Deployed-integration scope: runs only when a deployed knowledge base is
# configured, and skips (does not fail) otherwise.
pytest -m deployed
```

The offline scope is the primary verification for the take-home. For the Spec 3 client it
includes the mandatory behavior tests — a successful 200 renders answer/sources/confidence/
`request_id`; the insufficient-context 200 is a success-family result, not an error; 401/403/
400/502/500 each map to a distinct indication with no answer shown; a missing `API_TOKEN`
blocks `POST /query`; a connectivity/timeout failure is a distinct message that leaves the
client usable; and a malformed 200 shows a response-format error with no partial source
rendering — plus the dataset-shape check. Seven `hypothesis` property tests cover the client's
pure logic (URL join, outcome classification, bearer-credential handling, token non-leakage,
and the submit-precondition guard). The live end-to-end query and visual evidence capture are
**manual** reviewer steps, since they require the deployed API, Bedrock enabled, and a readable
token, which the offline suite deliberately does not use.

## Evaluation

A lightweight evaluation deliverable lives in **[`docs/evaluation.md`](docs/evaluation.md)**.
It reuses and extends `sample-docs/eval_questions.json` into a dataset of 8 questions — 6
successful (`known`) examples supported by the sample documents and 2 weak examples that are
absent or ambiguous — within the required 5–10 range with at least two weak examples. The
evaluation table records, per question, five dimensions: answer grounded in documents, useful
source returned, confidence reasonable, API response correct, and Streamlit rendering correct.
For weak examples, the correct, safe outcome is an insufficient-context (grounded-negative)
answer rather than a hallucination. The document also includes a reproducibility procedure for
filling the table from a live run, and a `Production_Evaluation_Notes` section listing larger
datasets, retrieval metrics, answer-correctness scoring, citation validation, LLM-as-a-judge,
human feedback, and latency/cost monitoring as **proposed, not implemented**.

## Repository layout

- `infrastructure/` — CDK v2 app (`app.py`) and stacks (`stacks/foundation_stack.py`,
  `stacks/rag_query_stack.py`)
- `src/api/` — API adapters: the query Lambda handler and the Lambda Authorizer
- `src/rag/` — RAG domain: retrieval, generation, grounding/confidence, orchestration
- `src/common/` — shared configuration models, API request/response models, constants
- `scripts/` — one-time seed and retrieval-verification utilities
- `sample-docs/` — sample B2B SaaS documents and the evaluation question set
- `tests/` — offline (template) and deployed-integration tests
- `docs/` — project brief, architecture decision records, and validation findings

## Environment & Security Notes

### Known environment limitation: Bedrock is blocked in the sandbox

Bedrock model invocation is currently blocked account-wide in the **Sandbox_Account**
(`452538045104`, `us-east-1`).

- **Symptom** — every Bedrock invocation returns a Bedrock access-denied condition
  (`ValidationException: Operation not allowed`), across multiple models and both the
  `Converse` and `InvokeModel` APIs, even from a role holding explicit
  `bedrock:InvokeModel`. This is an account-level restriction, not an IAM denial.
- **Consequence** — knowledge base ingestion cannot complete in the Sandbox_Account,
  because ingestion depends on `amazon.titan-embed-text-v2:0` embeddings, which are
  blocked along with every other model. Retrieval over an unpopulated index therefore
  returns nothing there.
- **Last confirmed** — during the Step 0 environment validation run on **2026-08-21**
  (see `docs/validation/step0-findings.md` and ADRs `0001`/`0002`). Treat the block as
  current until re-verified against the account itself; a later successful invocation
  would supersede this note.

### Demonstration environment: the Dev_Account

Development and demonstration run against the **Dev_Account** (the personal AWS
account, `154586926735`). Bedrock inference is confirmed enabled there — the Step 0
smoke test deployed the same stack and successfully ran GPT-OSS generation and Titan
embeddings — which is why it is the demonstration environment while the sandbox block
stands. Account and region stay externalized in configuration, so the same source
deploys to either account by changing configuration only.

### Provisioning vs. runtime: two different principals

Privileged provisioning runs through the CDK and CloudFormation execution roles, not
the developer identity. The developer identity is only a deployment trigger; resource
creation happens under the CloudFormation execution role, and runtime access happens
under stack-created roles (the knowledge base service role, and the Query stack's Lambda
execution and authorizer roles). The Query Lambda's runtime access to Bedrock
(`bedrock:Retrieve` on exactly the Knowledge Base, `bedrock:InvokeModel` on exactly the
generation model) and the authorizer's read access to exactly the token secret happen
under those stack-created roles, never the developer identity. See
`docs/adr/0002-privileged-access-model.md`.

Because provisioning and runtime use different principals, a permission denial observed
from the developer identity is **not** evidence that the deployed roles lack the same
permission — the sandbox denies `s3vectors:*` to the developer, yet the vector bucket,
index, and knowledge base all provision cleanly through CloudFormation. The converse
also holds: a working local call is not evidence a deployed role will work. Runtime
permissions are granted explicitly and least-privilege on each role.

### Seed / verify identity permissions (prerequisite)

Running the seed (`scripts/seed_knowledge_base.py`) and retrieval-verification
(`scripts/verify_retrieval.py`) scripts requires the identity you run them under to
hold a small set of AWS permissions. This is a plain prerequisite for those two
operations, not an architectural deviation — it does not imply developer identities
should be locked down.

Minimum required permissions:

- `cloudformation:DescribeStacks` — to read the stack outputs the scripts resolve
  identifiers from (scope to the `Candidate18KbFoundationStack` stack ARN)
- `s3:PutObject`, `s3:GetObject` — on the Docs bucket objects
  (`arn:aws:s3:::<docs-bucket>/*`), to upload the sample documents idempotently
- `s3:ListBucket` — on the Docs bucket (`arn:aws:s3:::<docs-bucket>`), to support
  idempotent re-runs
- `bedrock-agent:StartIngestionJob`, `bedrock-agent:GetIngestionJob` — on the
  Knowledge Base, to trigger and poll ingestion
- `bedrock-agent-runtime:Retrieve` — on the Knowledge Base, to verify retrieval

Scope these to the specific CloudFormation stack, the specific S3 documents bucket,
and the specific Bedrock Knowledge Base rather than granting an unrestricted
`Resource: "*"`. A copy-pasteable least-privilege inline policy (replace the
`<...>` placeholders with your account id, region, Docs bucket name, Knowledge Base
id, and stack name):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadStackOutputs",
      "Effect": "Allow",
      "Action": "cloudformation:DescribeStacks",
      "Resource": "arn:aws:cloudformation:<region>:<account-id>:stack/<stack-name>/*"
    },
    {
      "Sid": "UploadSampleDocuments",
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject"
      ],
      "Resource": "arn:aws:s3:::<docs-bucket>/*"
    },
    {
      "Sid": "ListDocsBucket",
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::<docs-bucket>"
    },
    {
      "Sid": "RunIngestion",
      "Effect": "Allow",
      "Action": [
        "bedrock-agent:StartIngestionJob",
        "bedrock-agent:GetIngestionJob"
      ],
      "Resource": "arn:aws:bedrock:<region>:<account-id>:knowledge-base/<knowledge-base-id>"
    },
    {
      "Sid": "VerifyRetrieval",
      "Effect": "Allow",
      "Action": "bedrock-agent-runtime:Retrieve",
      "Resource": "arn:aws:bedrock:<region>:<account-id>:knowledge-base/<knowledge-base-id>"
    }
  ]
}
```

### Generation model: configurable and verify-before-deploy

The generation model defaults to **`openai.gpt-oss-20b-1:0`** (OpenAI GPT-OSS through
Amazon Bedrock), invoked with the Converse API and authorized by `bedrock:InvokeModel`.
It is configurable through the `GENERATION_MODEL_ID` environment variable / `QueryConfig`
and is never hardcoded in domain logic. The model id must be **re-verified against the
current Bedrock model card and regional availability before deployment** rather than
assumed from memory — documented model availability establishes what the service
supports in general, not what a specific account can invoke.

The confidence / grounding signal produced by `POST /query` is described above under
[The confidence / grounding signal](#the-confidence--grounding-signal): a provisional
retrieval-grounding heuristic, not a calibrated probability, whose exact transformation
is intentionally left open until real deployed retrieval scores are observed.

## Architecture decision records

The key decisions are recorded as ADRs under [`docs/adr/`](docs/adr/). They are summarized
here and linked rather than reproduced:

- **[ADR 0001 — Retrieval backend](docs/adr/0001-retrieval-backend.md).** Use Amazon Bedrock
  Knowledge Bases with Amazon S3 Vectors as the vector store, inside the budget and without a
  continuous base-capacity charge (OpenSearch Serverless and dedicated domains were excluded
  for that reason). Retrieval and generation stay **separate**: the app calls the KB
  `Retrieve` API for context, then makes its own Bedrock `Converse` call to GPT-OSS, because
  GPT-OSS does not support the Knowledge Bases `RetrieveAndGenerate` generation feature. The
  KB owns parsing, chunking (`FIXED_SIZE`, 250 tokens, 20% overlap), and embeddings
  (`amazon.titan-embed-text-v2:0`, 1024 dims, cosine). Pinecone was considered and rejected
  for the current implementation partly because it would send document text outside AWS.
- **[ADR 0002 — Privileged access model](docs/adr/0002-privileged-access-model.md).** Treat
  the developer identity as a deployment trigger only. Resource creation happens through
  CloudFormation (the CDK execution role); runtime AWS access happens under least-privilege,
  stack-created roles (the KB service role, the Lambda execution and authorizer roles). A
  permission denial from the developer identity is not evidence the deployed roles are
  blocked, and vice versa.
- **[ADR 0003 — Query API auth, KB-id wiring, deferred confidence](docs/adr/0003-query-api-auth.md).**
  Authenticate `POST /query` with an HTTP API + a simple-response Lambda Authorizer that
  compares a bearer token (in Secrets Manager) using a constant-time comparison; a missing
  header is a `401` before the authorizer runs, a wrong token is a `403`. No API Gateway API
  key is used for auth and Cognito is out of scope. The Query stack learns the KB id through
  configuration (env var / CDK context), not a hard cross-stack export, so the stacks deploy
  and destroy independently. The `confidence` transformation is intentionally deferred until
  real deployed retrieval scores are observed.

## Implemented vs. proposed production improvements

**Implemented and demonstrable in this assessment:**

- CDK-defined infrastructure across two stacks (`cdk synth` / `deploy` / `destroy`).
- An authenticated AWS-hosted API: public `GET /health`, bearer-protected `POST /query`.
- A pre-seeded knowledge base over the `sample-docs/` set with a reproducible seed script.
- Retrieval-augmented generation: KB `Retrieve` + a separate GPT-OSS `Converse` call.
- Source-grounded answers, a confidence/grounding signal, and structured JSON responses.
- Explicit insufficient-context handling instead of hallucination.
- A local Streamlit reviewer client that talks only to the API and holds no AWS credentials.
- CloudWatch logging keyed by `request_id`; least-privilege, stack-created IAM roles.
- Offline client + template tests and a lightweight evaluation deliverable.

**Proposed for production, intentionally not built** (to keep the take-home small and
explainable):

- User-facing document upload, document management, and automated/continuous ingestion.
- Enterprise SSO / Amazon Cognito or any auth beyond the single bearer token.
- Hybrid search, reranking, query rewriting, multi-agent orchestration, chat memory, or
  streaming responses.
- Multi-region deployment and production CI/CD.
- The production evaluation systems listed in [`docs/evaluation.md`](docs/evaluation.md)
  (larger datasets, retrieval metrics, answer-correctness scoring, citation validation,
  LLM-as-a-judge, human feedback, latency/cost monitoring).

## Security, observability, cost, scaling, and operational tradeoffs

- **Security.** The API is the system boundary; the client holds only the URL and a bearer
  token and reaches no AWS internals. The token lives in Secrets Manager, is never a stack
  output, and is compared in constant time. Error bodies and client messages never leak a
  token, stack trace, or AWS resource identifier. IAM is least-privilege per role. Tradeoff:
  a single shared bearer token is deliberately simple for the take-home; production would use
  federated identity (see proposed improvements).
- **Observability.** Structured CloudWatch logs carry a `request_id` surfaced in every
  response and error, so a reviewer can trace a request end to end. Tradeoff: no metrics,
  alarms, dashboards, or tracing are wired up yet; those are proposed production work.
- **Cost.** Everything is pay-per-request with no idle compute: HTTP API + Lambda + Bedrock
  on demand + S3/S3 Vectors, keeping the assessment inside the budget. Tradeoff: cold starts
  and per-request Bedrock latency are accepted in exchange for zero standing cost.
- **Scaling.** Lambda scales horizontally per request; the retrieval backend sits behind the
  RAG domain interface so it can evolve (for example to a hybrid-search store) without
  changing the API contract or the Streamlit client. Tradeoff: the semantic-only vector store
  is chosen for simplicity and cost over higher-relevance retrieval features.
- **Operational.** Both stacks are independently deployable and destroyable; teardown is
  documented, including the manual vector-bucket empty step. Account and region stay in
  configuration so the same source deploys to a different account by changing configuration
  only.

## Take-home narrative

### Main changes relative to the reference project, and why

This repository turns a data-science RAG prototype into an engineering-owned AWS service. The
main changes:

- **Serverless AWS architecture instead of a local/notebook prototype** — CDK-defined
  infrastructure (API Gateway HTTP API, Lambda, S3, S3 Vectors, Bedrock, CloudWatch,
  Secrets Manager) so the whole system is reproducible with `cdk deploy` and removable with
  `cdk destroy`, and portable across accounts through configuration.
- **A hard API boundary with authentication** — the RAG workflow is exposed only behind a
  bearer-protected `POST /query` (plus a public `GET /health`), and the reviewer UI is a thin
  Streamlit client that never touches AWS directly. This separates the UI, the API adapter,
  and the RAG domain so each can evolve independently.
- **Separate Retrieve + Converse instead of a managed one-shot** — because the mandated
  GPT-OSS model is not usable with the Knowledge Bases `RetrieveAndGenerate` feature,
  retrieval and generation are explicit, controllable steps (see ADR 0001).
- **Explicit grounding, sources, an honest confidence signal, and insufficient-context
  handling** — the service returns structured JSON with the retrieved sources, declines
  out-of-scope questions rather than hallucinating, and labels confidence as a
  retrieval-grounding signal, not a calibrated probability.
- **Cost- and security-consciousness by construction** — S3 Vectors over OpenSearch to stay
  in budget, least-privilege stack-created roles, and a token kept out of source and stack
  outputs.

### How AI coding assistants / LLMs were used

Development used an AI coding assistant (Kiro) throughout, driven by a spec workflow:
requirements, design, and task documents under `.kiro/specs/` guided implementation, and the
assistant helped draft the CDK stacks, the RAG domain and API adapter code, the Streamlit
client, the tests, and this documentation. AWS-specific behavior (model IDs, API shapes, IAM
actions, regional availability) was verified against official AWS documentation rather than
assumed, and account-specific facts (Bedrock access, quotas) were treated as unverified until
confirmed against the account itself. All generated code and docs were reviewed before being
committed.

### Data egress: application data is sent only to AWS services

Verified against the implemented client and RAG code: **application data is sent only to AWS
services (Amazon API Gateway, AWS Lambda, and Amazon Bedrock) and to no external, non-AWS
API.**

- The Streamlit client's only outbound calls are `requests.get(.../health)` and
  `requests.post(.../query)` to `API_BASE_URL`; it imports no AWS SDK and no third-party API
  client.
- The Query Lambda's RAG path (`src/rag/*`) calls only Amazon Bedrock — the KB `Retrieve` API
  and the `Converse` API — through `boto3`. There is no `requests`/`httpx` or non-AWS API
  client anywhere in the request path.
- ADR 0001 records that the backend (Bedrock KB + S3 Vectors) was chosen partly to keep
  document text inside AWS; the rejected Pinecone alternative, which would have sent text to a
  non-AWS service, is not in the implementation.

## Manual demo / evidence walkthrough

This is the end-to-end demonstration a reviewer runs **by hand** to capture visual evidence.
It requires the Spec 2 API deployed and reachable, a valid bearer token, and Bedrock model
invocation enabled in the target account (the Dev_Account, per the environment notes). The
offline test suite deliberately does not perform these live steps.

1. **Configure the two values** as in
   [Streamlit reviewer client → step 2](#2-configure-the-two-local-values), assigning
   `API_TOKEN` from Secrets Manager without printing it.
2. **Start the client:** `streamlit run streamlit/app.py`.
3. **Run the health check:** click *Check health* and confirm a healthy indication (a
   successful `GET /health`).
4. **Ask a known question**, for example one of the `known` entries in
   `sample-docs/eval_questions.json` such as *"How many days do customers have to request a
   refund after a charge?"* Observe the grounded answer, the retrieved sources
   (`document_id`, `location`, `score`, `excerpt`), the confidence value labeled as a
   grounding signal, and the `request_id`.
5. **Ask a weak question**, for example *"What is Northwind Cloud's HIPAA compliance
   certification number?"* Observe the honest insufficient-context result (a successful
   grounded-negative answer with `confidence` 0.0 and no fabricated source), rendered as a
   result rather than an error.
6. **Optionally trace** a request in CloudWatch using the displayed `request_id`, and record
   the observations in [`docs/evaluation.md`](docs/evaluation.md).

Capturing screenshots or a screen recording of these steps is a manual reviewer action; the
repository and this walkthrough are prepared for it, but no captured media is required for the
implementation to be complete.
