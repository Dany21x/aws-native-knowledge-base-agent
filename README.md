# AWS-Native Knowledge Base Agent

An AWS-native Retrieval-Augmented Generation (RAG) service. This repository takes a
data-science RAG prototype and productionizes it as an engineering-owned AWS service:
CDK-defined infrastructure, an authenticated API, a pre-seeded sample knowledge base,
source-grounded answers, and a local Streamlit reviewer client.

The work is delivered in specs.

- **Spec 1 (Knowledge Base Foundation) is implemented**: an Amazon Bedrock Knowledge
  Base backed by Amazon S3 Vectors, a source-document bucket, a least-privilege service
  role, an S3 data source, sample documents, and reproducible seed and
  retrieval-verification scripts.
- **Spec 2 (RAG Query API) is implemented**: an Amazon API Gateway HTTP API with a
  public `GET /health` and a token-protected `POST /query`, a Lambda Authorizer that
  validates a bearer token against AWS Secrets Manager, and a query Lambda that runs the
  RAG workflow (Bedrock KB `Retrieve`, then a separate GPT-OSS `Converse` call) and
  returns a grounded, sourced JSON answer with a confidence/grounding signal.

The Streamlit reviewer client and the evaluation dataset belong to Spec 3.

## Prerequisites

- Python 3.13
- AWS CDK v2 CLI (`npm install -g aws-cdk`)
- AWS credentials for the target account, with a CDK-bootstrapped environment
  (`cdk bootstrap`) in the region you deploy to
- The account must have Amazon Bedrock model access enabled for the embedding model
  (`amazon.titan-embed-text-v2:0`); ingestion cannot complete without it

## Setup

Install runtime dependencies (CDK + boto3 + pydantic), and dev dependencies for the
offline test suite:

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
# Offline scope: assertions against the synthesized CloudFormation template.
# No deployed resources or AWS credentials required.
pytest -m offline

# Deployed-integration scope: runs only when a deployed knowledge base is
# configured, and skips (does not fail) otherwise.
pytest -m deployed
```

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
