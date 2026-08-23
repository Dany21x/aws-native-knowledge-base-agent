# Design Document

## Overview

This design turns the Step 0 validated blueprint into the production-quality Spec 1
implementation of the AWS-Native Knowledge Base Agent: a CDK-defined knowledge base
foundation with seeded sample documents, stopping at retrieval.

The design is not speculative. A working CDK stack was deployed and independently
verified in Step 0 (see `infrastructure/stacks/validation_stack.py`,
`docs/validation/step0-findings.md`, `docs/adr/0001-retrieval-backend.md`,
`docs/adr/0002-privileged-access-model.md`). That spike provisioned 10/10 resources to
`CREATE_COMPLETE` in 62.3s, the knowledge base reached `ACTIVE`, and the data source
reached `AVAILABLE`. This design treats the validation stack as the proven blueprint and
promotes it to a named, tested, configurable `Foundation_Stack` plus a documented one-time
seed and a retrieval verification step.

Scope for this spec (from `requirements.md`):

- Provision an Amazon Bedrock Knowledge Base backed by Amazon S3 Vectors, the source
  document bucket, a least-privilege service role, and an S3 data source (Req 1–4).
- Ship 5–7 realistic B2B SaaS sample documents (Req 5).
- Provide a reproducible one-time seed/ingestion script and a retrieval verification
  script (Req 6, 7).
- Externalize configuration, tag every resource, stay pay-per-request, and support clean
  deploy/teardown in a shared account (Req 8–13).
- Ship offline synth tests and deployed-integration tests (Req 14).

Explicitly out of scope (later specs): API Gateway, query Lambda, Lambda Authorizer,
Streamlit client, GPT-OSS generation, the confidence formula, and the full API response
model. The GPT-OSS reasoning-model behavior noted in Step 0 informs Spec 2 only.

The exit condition: a deployed knowledge base that reaches `ACTIVE`, ingests the sample
documents via a one-time job, and returns relevant chunks with scores and source metadata
from the Bedrock `Retrieve` API.

## Architecture

### Provisioning and runtime split

Provisioning runs through the CDK bootstrap roles (deploy-role assuming the
CloudFormation execution role), never the developer identity. The developer identity
(`candidate18`) is a deployment trigger only; it does not need `s3vectors:*` or Bedrock
create permissions (ADR 0002). Runtime access to the knowledge base happens under the
stack-created `KB_Service_Role`. The seed and retrieval scripts run under a separate
appropriately-permissioned identity/role (see Security below).

```mermaid
flowchart TB
    dev["Developer identity (candidate18)<br/>deployment trigger only"]
    cfn["CloudFormation exec role<br/>(cdk-hnb659fds-cfn-exec-role)"]
    dev -->|"cdk deploy → sts:AssumeRole"| cfn

    subgraph FS["Foundation_Stack (CloudFormation)"]
        docs["Docs_Bucket<br/>candidate18-kb-docs-&lt;acct&gt;-&lt;region&gt;<br/>SSE-S3, block public, enforce SSL"]
        vb["Vector_Bucket<br/>candidate18-kb-vectors-&lt;acct&gt;-&lt;region&gt;"]
        vi["Vector_Index<br/>candidate18-titan-index<br/>dim 1024, float32, cosine"]
        role["KB_Service_Role<br/>least-privilege, confused-deputy conditions"]
        kb["Knowledge_Base<br/>storage S3_VECTORS"]
        ds["Data_Source<br/>FIXED_SIZE 250 tok / 20% overlap"]
        out["CfnOutputs: bucket names, index name,<br/>KB id, data source id, role arn"]
    end

    cfn --> FS
    vb --> vi
    role -. "assumed by bedrock.amazonaws.com" .-> kb
    kb --> vi
    kb --> vb
    ds --> kb
    ds --> docs

    subgraph SEED["Seed + verify (scripts/, one-time, out of the stack)"]
        seed["seed_knowledge_base.py<br/>upload docs → StartIngestionJob → poll"]
        verify["verify_retrieval.py<br/>Retrieve → print scores + sources"]
    end

    out -->|"read identifiers"| seed
    out -->|"read identifiers"| verify
    seed -->|"s3:PutObject"| docs
    seed -->|"bedrock-agent:StartIngestionJob"| ds
    verify -->|"bedrock-agent-runtime:Retrieve"| kb

    subgraph FUTURE["Future specs (OUT OF SCOPE here)"]
        api["API Gateway HTTP API"]
        authz["Lambda Authorizer"]
        qlambda["Query Lambda"]
        gen["Bedrock GPT-OSS generation"]
        ui["Streamlit client"]
    end
    ui -.-> api -.-> authz -.-> qlambda -.-> kb
    qlambda -.-> gen

    style FUTURE stroke-dasharray: 5 5
```

### Ingestion is a separate one-time step

The `Foundation_Stack` deploys the knowledge base empty. Ingestion is triggered by the
seed script via `bedrock-agent StartIngestionJob`, not by a CDK custom resource. The
knowledge base incurs effectively no cost until seeded. See Design Decisions.

### Component boundaries (structure.md)

- `infrastructure/` — the `Foundation_Stack` and CDK app. No RAG or business logic.
- `scripts/` — the seed script and retrieval verification script.
- `sample-docs/` — the 5–7 sample documents.
- `src/common/` — shared configuration model and constants consumed by the stack and
  scripts. No API or generation code in this spec.
- `tests/` — offline synth tests and deployed-integration tests.

## Components and Interfaces

### Configuration (`src/common/config.py`) — Req 8

A single typed configuration object is the source of truth for all externalized values.
It is imported by both the CDK stack (at synth time) and the scripts (at runtime), so the
same defaults and validation apply everywhere.

Resolution order for each value: explicit CDK context / environment variable, else the
documented Step 0 default. Account and region are resolved from the CDK environment
(`CDK_DEFAULT_ACCOUNT` / `CDK_DEFAULT_REGION`) at synth time; they are never hardcoded
(Req 8.2, 8.3, 12.1).

| Config key | Source / context key | Documented default (Step 0) | Bounds / validation |
| --- | --- | --- | --- |
| `region` | `CDK_DEFAULT_REGION` / context | `us-east-1` | non-empty AWS region string |
| `embedding_model_id` | context `embeddingModelId` | `amazon.titan-embed-text-v2:0` | non-empty |
| `embedding_dimensions` | context `embeddingDimensions` | `1024` | fixed at 1024 (index immutable) |
| `embedding_data_type` | context `embeddingDataType` | `FLOAT32` (`float32` for index) | enum |
| `chunk_max_tokens` | context `chunkMaxTokens` | `250` | int, 1–8192 |
| `chunk_overlap_percent` | context `chunkOverlapPercent` | `20` | int, 1–99 |
| `retrieval_top_k` | context `retrievalTopK` | `5` | int, 1–100 (Req 7.1, 7.7) |
| `resource_prefix` | constant | `candidate18` | fixed (Req 12.1) |
| `relevance_threshold` | context `relevanceThreshold` | (verification-only, tunable) | float 0.0–1.0 |

Validation runs at construction. On a value that fails its documented type/bounds, config
construction raises a descriptive error naming the offending key; the stack propagates
this so synthesis halts and produces no template (Req 8.5, 10.2). A required key with no
supplied value and no documented default raises a missing-value error naming the key
(Req 8.6). `retrieval_top_k` outside 1–100 is rejected before any query is issued
(Req 7.7).

Config is validated as a Pydantic model (steering allows Pydantic; it gives typed bounds
and clear error messages). Defaults live in the model; CDK context overrides them.

### The Foundation stack (`infrastructure/stacks/foundation_stack.py`) — Req 1–4, 9, 11, 12

A single stack, `Candidate18KbFoundationStack`, promoted from the validated
`validation_stack.py`. Construct-by-construct:

**Docs_Bucket** (`aws_s3.Bucket`) — Req 1
- `bucket_name = f"{prefix}-kb-docs-{account}-{region}"`, asserted ≤ 63 chars at synth.
- `encryption = S3_MANAGED` (SSE-S3) (Req 1.2).
- `block_public_access = BLOCK_ALL` (all four flags) (Req 1.3).
- `enforce_ssl = True` → adds the deny-non-TLS bucket policy (Req 1.4).
- `removal_policy = DESTROY` and `auto_delete_objects = True` so a non-empty bucket is
  emptied on teardown (Req 1.5, 1.6). `auto_delete_objects` provisions a CDK-managed
  custom resource; this is acceptable and is the standard way to satisfy Req 1.6.

**Vector_Bucket** (`aws_s3vectors.CfnVectorBucket`) — Req 2
- `vector_bucket_name = f"{prefix}-kb-vectors-{account}-{region}"`.
- `apply_removal_policy(DESTROY)` (Req 2.7).

**Vector_Index** (`aws_s3vectors.CfnIndex`) — Req 2
- `index_name = f"{prefix}-titan-index"`, `vector_bucket_name` = the vector bucket.
- `dimension = 1024`, `data_type = "float32"`, `distance_metric = "cosine"` (Req 2.3–2.5).
- `metadata_configuration.non_filterable_metadata_keys = ["AMAZON_BEDROCK_METADATA",
  "AMAZON_BEDROCK_TEXT"]` (Req 2.6).
- `add_dependency(vector_bucket)`, `apply_removal_policy(DESTROY)` (Req 2.7).
- The index configuration is immutable in S3 Vectors. Req 2.8 is satisfied by the service:
  attempting to change dimension/metric/data-type/non-filterable keys against an existing
  index fails the deployment and leaves the index unmodified. The design does not attempt
  in-place mutation; changing the embedding model means replacing the index (ADR 0001,
  Step 0 accepted risk).

**KB_Service_Role** (`aws_iam.Role`) — Req 3
- Trust: `ServicePrincipal("bedrock.amazonaws.com")` with confused-deputy conditions
  `StringEquals aws:SourceAccount = account` and `ArnLike aws:SourceArn =
  arn:aws:bedrock:{region}:{account}:knowledge-base/*` (Req 3.1, 3.2, 3.7).
- Policy statements, each scoped to one resource, no wildcard action+resource pair
  (Req 3.6):
  - `bedrock:InvokeModel` on exactly the embedding model ARN
    `arn:aws:bedrock:{region}::foundation-model/{embedding_model_id}` (Req 3.3).
  - `s3vectors:PutVectors|GetVectors|DeleteVectors|QueryVectors|GetIndex` on exactly the
    index ARN (Req 3.4).
  - `s3:ListBucket` on the docs bucket ARN (Req 3.5).
  - `s3:GetObject` on the docs bucket object ARN pattern (`arn.../*`) (Req 3.5). No write,
    delete, or configuration actions on the bucket.

**Knowledge_Base** (`aws_bedrock.CfnKnowledgeBase`) — Req 4
- `role_arn = KB_Service_Role.role_arn`.
- `knowledge_base_configuration`: `type = "VECTOR"`,
  `vector_knowledge_base_configuration` with `embedding_model_arn` = embedding model ARN
  and `embedding_model_configuration.bedrock_embedding_model_configuration` with
  `dimensions = 1024`, `embedding_data_type = "FLOAT32"` (Req 4.2).
- `storage_configuration`: `type = "S3_VECTORS"`, `s3_vectors_configuration` with
  `vector_bucket_arn` and `index_name` (Req 4.1).
- `add_dependency(vector_index)` and node dependency on the role.

**Data_Source** (`aws_bedrock.CfnDataSource`) — Req 4
- `knowledge_base_id = knowledge_base.attr_knowledge_base_id`.
- `data_source_configuration`: `type = "S3"`, `s3_configuration.bucket_arn` = docs bucket.
- `vector_ingestion_configuration.chunking_configuration`: `chunking_strategy =
  "FIXED_SIZE"`, `fixed_size_chunking_configuration` with `max_tokens = 250` and
  `overlap_percentage = 20` (Req 4.4).
- `data_deletion_policy = "DELETE"` for Spec 1 (see Design Decisions — differs from the
  spike's `RETAIN`).
- `add_dependency(knowledge_base)`.

Req 4.5–4.7 (ACTIVE/AVAILABLE within 900s, rollback on failure) are handled by
CloudFormation resource stabilization during `cdk deploy`: the L1 constructs block until
the KB and data source stabilize, and a provisioning failure rolls the stack back. The
900s expectation is verified by the deployed-integration tests and documented, not
re-implemented.

**Tags** — Req 9. Applied at the app/stack level with `Tags.of(...)`:
`Project=aws-native-kb-agent`, `Environment=dev`, `ManagedBy=CDK`, `Owner=candidate18`.
Resource types that do not support tagging (e.g., `CfnIndex`) are simply skipped by CDK
without failing deployment (Req 9.5).

**CloudFormation Outputs** — consumed by the scripts (Req 6.2, 7):
`DocsBucketName`, `VectorBucketName`, `VectorIndexName`, `KnowledgeBaseId`,
`DataSourceId`, `KbServiceRoleArn`.

### CDK app wiring (`infrastructure/app.py`)

Instantiate `Candidate18KbFoundationStack` with an explicit stack name and an `env` built
from `CDK_DEFAULT_ACCOUNT` / `CDK_DEFAULT_REGION`. The explicit name is what makes
`cdk destroy` safe in the shared account (Req 12.3). Existing app-level tags remain.

### Seed script (`scripts/seed_knowledge_base.py`) — Req 6

Interface: a CLI entry point run under an identity/role holding `s3:PutObject` on the docs
bucket and `bedrock-agent:StartIngestionJob` on the data source.

Flow:
1. Read `DocsBucketName`, `KnowledgeBaseId`, `DataSourceId` from CloudFormation stack
   outputs (via `describe_stacks`) or explicit config/env — never hardcoded (Req 6.2).
2. If any required identifier is missing/empty, print which one and exit non-zero before
   any upload (Req 6.3).
3. Upload each file in `sample-docs/` to the docs bucket using a stable key equal to the
   filename, so re-runs overwrite in place and produce exactly one copy per document
   (idempotent, Req 6.4, 6.5).
4. Call `StartIngestionJob` for the data source (Req 6.6).
5. Poll `GetIngestionJob` at an interval ≤ 30s until a terminal state or 900s elapsed
   (Req 6.7).
6. On success, report completion and the ingested-document count where the job statistics
   expose it (Req 6.8).
7. On a failed terminal state, report the failure reason and exit non-zero (Req 6.9).
8. On 900s timeout without a terminal state, stop polling, report the timeout, exit
   non-zero (Req 6.10).
9. Never print tokens, credentials, or secrets in any output (Req 6.11). Only identifiers
   and job status are logged.

### Retrieval verification script (`scripts/verify_retrieval.py`) — Req 7

Interface: a CLI entry point run under an identity/role holding
`bedrock-agent-runtime:Retrieve` on the knowledge base.

Flow:
1. Read `KnowledgeBaseId` from outputs/config; read `retrieval_top_k` from config.
2. Reject a `top_k` outside 1–100 with an error naming the out-of-bounds value, before any
   query (Req 7.7).
3. Call `Retrieve` with `numberOfResults = top_k` for one or more known questions from the
   sample documents.
4. Print, per result, the score, source location, and a content excerpt (Req 7.2).
5. If zero results are returned (e.g., queried before ingestion populated the index),
   report an insufficient result rather than success, indicating the index is not yet
   populated (Req 7.6).

## Data Models

### Configuration model (`src/common/config.py`)

```python
class FoundationConfig(BaseModel):
    region: str
    account: str | None            # resolved from CDK env at synth
    resource_prefix: str = "candidate18"
    embedding_model_id: str = "amazon.titan-embed-text-v2:0"
    embedding_dimensions: int = 1024      # fixed; index is immutable
    embedding_data_type: str = "FLOAT32"
    chunk_max_tokens: int = 250           # 1..8192
    chunk_overlap_percent: int = 20       # 1..99
    retrieval_top_k: int = 5              # 1..100
    relevance_threshold: float = 0.4      # 0.0..1.0, verification only
```

Bounds are enforced by validators; out-of-bounds or wrong-typed values raise a
key-naming error (Req 8.5). Derived values (not stored config) computed at synth:

- `docs_bucket_name = f"{prefix}-kb-docs-{account}-{region}"`
- `vector_bucket_name = f"{prefix}-kb-vectors-{account}-{region}"`
- `index_name = f"{prefix}-titan-index"`
- `embedding_model_arn = f"arn:aws:bedrock:{region}::foundation-model/{embedding_model_id}"`
- `vector_bucket_arn = f"arn:aws:s3vectors:{region}:{account}:bucket/{vector_bucket_name}"`
- `index_arn = f"{vector_bucket_arn}/index/{index_name}"`

### Retrieve result shape (this spec only)

The verification script consumes the Bedrock Agent Runtime `Retrieve` response. Only the
fields needed for verification are relied upon; the full normalized API response model
belongs to a later spec.

```
RetrieveResponse.retrievalResults[] :
  content.text        -> non-empty excerpt          (Req 7.2, 7.5)
  location            -> source location (e.g. s3Location.uri)  (Req 7.2, 7.5)
  score               -> float in [0.0, 1.0]         (Req 7.2, 7.4)
  metadata            -> dict, source attribution    (Req 7.2)
```

The originating document identifier is derived from `location` (the S3 URI / key), which
maps back to a file in `sample-docs/` (Req 7.5, 14.6).

### Seed known-question set (`scripts/` data or `sample-docs/eval_questions.json`)

A small list pairing each known question with the document expected to answer it, plus the
weak-retrieval cases. Consumed by the verification script and the deployed-integration
tests (Req 5.5, 5.6, 7.3, 14.5, 14.7).

```json
{
  "known": [
    {"question": "...", "expected_doc": "refund-billing-policy.md"}
  ],
  "weak": [
    {"question": "...", "reason": "absent|ambiguous|partial"}
  ]
}
```

## Sample Documents Plan — Req 5

A single fictional B2B SaaS company (working name "Northwind Cloud"). Six documents under
`sample-docs/`, Markdown except one PDF, each 300–3,000 words (Req 5.1, 5.2, 5.4):

| File | Format | Purpose | Known question (answer explicit in doc) |
| --- | --- | --- | --- |
| `refund-billing-policy.md` | Markdown | Refund & billing policy | "How many days do customers have to request a refund?" |
| `service-level-agreement.md` | Markdown | SLA | "What uptime percentage does the Enterprise plan guarantee?" |
| `security-data-handling-faq.md` | Markdown | Security & data-handling FAQ | "Where is customer data stored at rest?" |
| `onboarding-guide.md` | Markdown | Onboarding guide | "What is the first step to invite a team member?" |
| `support-escalation-guide.md` | Markdown | Support escalation | "How do I escalate a Severity 1 incident?" |
| `product-overview.pdf` | PDF | Product overview | "Which integrations are supported out of the box?" |

Weak-retrieval cases (Req 5.6, 14.7):

1. Absent: "What is Northwind Cloud's HIPAA compliance certification number?" — not present
   in any document.
2. Ambiguous/partial: "What are the pricing tiers and their exact prices?" — plans are
   referenced across SLA and billing docs but exact prices are not stated.

Each document states at least one answer explicitly (Req 5.3, 5.5). Full document text is
authored during implementation, not in this design.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid
executions of a system — essentially, a formal statement about what the system should do.
Properties serve as the bridge between human-readable specifications and machine-verifiable
correctness guarantees.*

The testable universal properties here concern pure synth-time logic: the configuration
model (validation and derived-name computation) and the synthesized CloudFormation
template. These vary meaningfully with input (config values, account/region) and are
cheap to check across many generated inputs, so property-based testing applies. The
deployed knowledge base behavior (ingestion, retrieval) is covered by
deployed-integration tests, not properties, because it exercises AWS services rather than
our logic and is expensive to run repeatedly.

### Property 1: Settable resource names always carry prefix, account, and region

*For any* valid account id and region, every derived settable resource name
(docs bucket, vector bucket, index) produced by the config begins with `candidate18` and
contains both the account id and the region.

**Validates: Requirements 1.1, 2.1, 12.1**

### Property 2: Docs bucket name never exceeds 63 characters

*For any* valid account id and region within their documented formats, the derived docs
bucket name is at most 63 characters.

**Validates: Requirements 1.1**

### Property 3: Configuration validation rejects out-of-bounds values

*For any* configuration input where a numeric value falls outside its documented bounds
(`chunk_max_tokens`, `chunk_overlap_percent`, `retrieval_top_k`, `relevance_threshold`) or
a value has the wrong type, config construction fails with an error naming the offending
key and produces no usable config.

**Validates: Requirements 7.7, 8.5**

### Property 4: Absent configuration values resolve to documented defaults

*For any* subset of optional configuration keys left unset, the resulting config takes
exactly the documented Step 0 default for each unset key while honoring supplied values
for the rest.

**Validates: Requirements 8.4**

### Property 5: The KB service role never pairs a wildcard action with a wildcard resource

*For any* synthesized template, no policy statement attached to the KB service role pairs
action `*` with resource `*`.

**Validates: Requirements 3.6, 14.3**

### Property 6: The vector index configuration equals the fixed validated values

*For any* synthesized template, the vector index resource has dimension 1024, data type
`float32`, distance metric `cosine`, and non-filterable metadata keys exactly
`{AMAZON_BEDROCK_METADATA, AMAZON_BEDROCK_TEXT}`.

**Validates: Requirements 2.3, 2.4, 2.5, 2.6**

### Property 7: Project tags are applied to every taggable resource

*For any* synthesized template, every resource that supports tagging carries
`Project=aws-native-kb-agent`, `Environment=dev`, `ManagedBy=CDK`, and `Owner=candidate18`.

**Validates: Requirements 9.1, 9.2, 9.3, 9.4**

### Property 8: No forbidden service appears in the template

*For any* synthesized template, no resource type belongs to the prohibited set (OpenSearch
Serverless, dedicated OpenSearch domains, SageMaker, EC2 instances, always-on ECS
services, NAT Gateways).

**Validates: Requirements 11.2, 11.3**

### Property 9: The KB service role grants only scoped, expected permissions

*For any* synthesized template, every KB-service-role policy statement's resource is one of
the expected scoped ARNs (embedding model ARN, index ARN, docs bucket ARN, docs bucket
object ARN pattern) and no statement grants bucket write/delete/config actions.

**Validates: Requirements 3.3, 3.4, 3.5**

## Error Handling

| Phase | Condition | Behavior | Requirement |
| --- | --- | --- | --- |
| Synth | Config value fails type/bounds | Halt synthesis, no template, error names the key | 8.5, 10.2 |
| Synth | Required config value missing, no default | Halt synthesis, no template, error names the key | 8.6, 10.2 |
| Synth | Derived docs bucket name > 63 chars | Fail synth with a naming-length error | 1.1 |
| Deploy | KB/data source not ACTIVE/AVAILABLE within 900s | CloudFormation reports terminal failure; stack does not report CREATE_COMPLETE | 4.5, 4.6, 10.4 |
| Deploy | Any declared resource fails to provision | CloudFormation rolls back all created resources, reports the failing resource | 4.7, 10.4 |
| Deploy | Existing index config differs (immutable) | Deployment fails indicating immutable index config cannot change; existing index left unmodified | 2.8 |
| Seed | Missing docs bucket / KB id / data source id | Report which identifier is missing, exit non-zero, no upload | 6.3 |
| Seed | Ingestion job reaches FAILED | Report failure reason, exit non-zero | 6.9 |
| Seed | No terminal state within 900s | Stop polling, report timeout, exit non-zero | 6.10 |
| Retrieve | Queried before ingestion (zero chunks) | Report insufficient result, indicate index not yet populated | 7.6 |
| Retrieve | top_k outside 1–100 | Reject before querying, error names the out-of-bounds value | 7.7 |

No stack traces or internal details are surfaced by the scripts beyond the diagnostic
identifiers and status; secrets are never logged (Req 6.11).

## Testing Strategy

Two explicitly labeled pytest scopes, selected by a marker/fixture; the deployed
scope skips (not fails) when no deployed knowledge base is configured (Req 14.1). A
deployed KB is signalled by an environment variable / config carrying the stack name or
KB id; absent it, deployed tests are skipped.

### Property-based testing

PBT applies to the pure synth-time logic (config model + template assertions). Use
`hypothesis` for the config properties, configured to a minimum of 100 iterations per
property. Each property test is tagged with a comment:
`# Feature: knowledge-base-foundation, Property {n}: {property text}`. Each correctness
property is implemented by a single property test. Template-shape properties (5–9) are
asserted once against the synthesized template (the template is a single deterministic
artifact, so these run as template assertions rather than 100-iteration generators, while
still expressing the universal claim).

### Offline scope (synth / template assertions, no deployed resources) — Req 14.2, 14.3

Built on `aws_cdk.assertions.Template.from_stack(...)`:

- Exactly the six foundation resources are present: Docs_Bucket, Vector_Bucket,
  Vector_Index, KB_Service_Role, Knowledge_Base, Data_Source (Req 14.2). (The CDK
  `auto_delete_objects` custom-resource helpers are acknowledged and excluded from the
  "six foundation resources" count by resource type.)
- KB service role has no wildcard action + wildcard resource pair and grants only the
  scoped permissions of Req 3 (Property 5, 9; Req 14.3).
- Vector index immutable config equals the validated values (Property 6).
- Tags present on taggable resources (Property 7).
- No forbidden service present (Property 8; Req 11.3).
- Config validation and default/naming properties (Properties 1–4).

### Deployed-integration scope (only with a deployed KB) — Req 14.4–14.7

- Ingestion reached a completed state for the data source (Req 14.4). Uses
  `bedrock-agent GetIngestionJob` / `ListIngestionJobs`.
- Retrieval for at least one known query returns ≥ 1 chunk with a non-empty excerpt and a
  numeric relevance score (Req 14.5; also exercises Req 7.2, 7.4).
- Every source identifier returned for a query corresponds to a chunk actually present in
  that query's retrieval results (Req 14.6).
- An out-of-corpus question returns either zero chunks or only chunks below the configured
  relevance threshold, with no fabricated chunk (Req 14.7; weak case from the sample-docs
  eval set).

### Integration validation (per testing.md)

A documented command chain demonstrates deploy → seed → retrieve: `cdk deploy` the
foundation stack, run `scripts/seed_knowledge_base.py`, then `scripts/verify_retrieval.py`
to show scored, attributable chunks. This is the Spec 1 slice of the end-to-end path (the
Streamlit → API → Lambda → Bedrock chain arrives in later specs).

## Security and Cost

Security:

- Least-privilege KB service role: confused-deputy `aws:SourceAccount` / `aws:SourceArn`
  trust conditions, per-resource scoped statements, no wildcard action+resource pair
  (Req 3, Property 5/9).
- Docs bucket: SSE-S3, block-all public access, enforce-SSL deny policy (Req 1.2–1.4).
- No AWS account ids, region ids, or model ids hardcoded in application logic; all derived
  from CDK env/context (Req 8.3, 12.1). Token values are never emitted as outputs and never
  logged (Req 6.11); no secrets exist in this spec.
- Provisioning runs under CloudFormation roles; runtime under the KB service role; seed and
  retrieval under a separate scoped identity (ADR 0002). A denial observed from the
  developer identity is not evidence the deployed roles are blocked, and vice versa.

Cost (Req 11):

- Only pay-per-request / on-demand services: S3, S3 Vectors, Bedrock Knowledge Bases,
  Bedrock embeddings on ingestion. No provisioned capacity, no always-on compute.
- Forbidden infra (OpenSearch Serverless, OpenSearch domains, SageMaker, EC2, always-on
  ECS, NAT Gateways) is absent and asserted absent (Property 8).
- The knowledge base deploys empty; embedding spend is incurred only when the seed script
  runs an ingestion job. Idle cost is effectively storage-only.

## Teardown

- `cdk destroy` naming the Foundation_Stack explicitly removes only this stack's resources
  and reaches `DELETE_COMPLETE` (Req 10.5, 12.3). The explicit name is mandatory in the
  shared account.
- Docs bucket uses `auto_delete_objects` so a non-empty bucket is emptied automatically
  (Req 1.6). Teardown documentation still states that the Docs_Bucket and Vector_Bucket
  must be emptied before destruction where a non-empty bucket would otherwise block
  deletion (Req 10.6).
- Shared-account safety: the stack never references, modifies, reuses, or ingests
  `KbaStack`, `RagChatBackendStack`, or their buckets (Req 12.2). Every settable resource
  name is prefixed `candidate18` (Req 12.1).

## Design Decisions

1. **StartIngestionJob is a script, not a CDK custom resource.** Ingestion is a one-time
   operational step, is slow (up to 900s), and needs polling and clear exit codes. Keeping
   it in `scripts/` keeps the stack declarative and fast, avoids a long-running custom
   resource in the deploy path, and matches steering (seed/sync lives in `scripts/`, not in
   infrastructure or application code). The stack deploys the KB empty; the seed script
   populates it (Req 6).

2. **S3 Vectors over Pinecone/FAISS.** The vector store is Amazon Bedrock Knowledge Bases
   with Amazon S3 Vectors, validated in the sandbox and fully CDK-managed. Pinecone (first
   fallback) sends text off-AWS and needs a third-party key; FAISS (last resort) drops
   managed ingestion. Neither is used unless the selected backend fails. See ADR 0001.

3. **Provisioning vs runtime split.** The developer identity is a deploy trigger only;
   creation runs through CloudFormation roles and runtime through stack-created roles. This
   is why the design does not assume the developer holds `s3vectors:*` or Bedrock create
   permissions, and why seed/retrieval run under a separately scoped identity. See ADR 0002.

4. **DataDeletionPolicy DELETE for Spec 1 (spike used RETAIN).** The Step 0 spike used
   `RETAIN` to avoid delete-time vector operations while iterating quickly. Spec 1 aims for
   clean teardown (Req 10.5), so the data source uses `DELETE` to remove ingested vectors
   on destroy. Combined with `DESTROY` removal policies on the buckets and index and
   `auto_delete_objects` on the docs bucket, `cdk destroy` leaves nothing behind. If a
   delete-time vector operation proves flaky in the target account, reverting this single
   property to `RETAIN` plus documented manual cleanup is the fallback.

5. **Default AWS region: `us-east-1`.** The Step 0 validation ran in `us-east-1` with
   confirmed model availability; it is the documented default when
   `CDK_DEFAULT_REGION`/context is unset. Region remains fully externalized (Req 8.1).
