# Implementation Plan: Knowledge Base Foundation (Spec 1)

## Overview

This plan promotes the validated Step 0 spike (`infrastructure/stacks/validation_stack.py`)
into a production-quality, tested, configurable `Foundation_Stack`, plus a one-time seed
script and a retrieval verification script.

The build sequence is: shared config model → Foundation stack constructs → CDK app wiring →
offline synth/template tests → sample documents + eval questions → seed script → retrieval
verification script → deployed-integration tests → integration-validation command and
teardown docs. Each step produces working, testable output and is wired into the previous
steps, so there is no orphaned code.

Language and stack are fixed by design and steering: Python 3.13, AWS CDK v2 (Python),
`pytest`, `hypothesis`, `boto3`, `pydantic`. The existing spike is reused/adapted rather
than rewritten from scratch.

Test scopes (Req 14):
- Offline scope: `aws_cdk.assertions.Template` assertions + `hypothesis` config-model
  property tests. No deployed resources required.
- Deployed-integration scope: skips (does not fail) when no deployed Knowledge_Base is
  configured.

Correctness Properties 1–9 come from the design's "Correctness Properties" section and are
each implemented by their own test sub-task below.

## Tasks

- [x] 1. Shared configuration model and constants (`src/common/`)
  - [x] 1.1 Implement `FoundationConfig` Pydantic model in `src/common/config.py`
    - Fields and documented Step 0 defaults per design "Data Models": `region`
      (default `us-east-1`), `account` (resolved from CDK env, may be None at construction),
      `resource_prefix` (`candidate18`, fixed), `embedding_model_id`
      (`amazon.titan-embed-text-v2:0`), `embedding_dimensions` (1024, fixed),
      `embedding_data_type` (`FLOAT32`), `chunk_max_tokens` (250, 1–8192),
      `chunk_overlap_percent` (20, 1–99), `retrieval_top_k` (5, 1–100),
      `relevance_threshold` (0.4, 0.0–1.0).
    - Enforce the documented type/bounds with native Pydantic field constraints
      (`Field(ge=..., le=...)` for the configurable numeric fields; `Literal` for the fixed
      `resource_prefix`, `embedding_dimensions`, and `embedding_data_type`). Prefer built-in
      validation over custom validators. A value that fails its type/bounds raises a
      `ValidationError` naming the offending key; a required value with no supplied value and
      no documented default likewise fails naming the key.
    - Add a resolution helper (`from_context`) reading CDK context then environment variables,
      falling back to documented defaults, with a single predictable precedence
      (context -> env var -> default). Resolve `account`/`region` from `CDK_DEFAULT_ACCOUNT` /
      `CDK_DEFAULT_REGION`. Rely on Pydantic to parse override strings rather than adding
      custom coercion.
    - Add derived-value helpers (properties/methods, not stored fields): `docs_bucket_name`,
      `vector_bucket_name`, `index_name`, `embedding_model_arn`, `vector_bucket_arn`,
      `index_arn` per design "Data Models".
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 7.7, 12.1_

  - [x] 1.2 Add shared constants in `src/common/constants.py`
    - Project tag keys/values (`Project=aws-native-kb-agent`, `Environment=dev`,
      `ManagedBy=CDK`, `Owner=candidate18`), the fixed non-filterable metadata keys
      (`AMAZON_BEDROCK_METADATA`, `AMAZON_BEDROCK_TEXT`), and the resource-name prefix.
    - Consumed by both the stack and the tests so values are defined once.
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 2.6, 12.1_

  - [ ]* 1.3 Property test — settable resource names carry prefix, account, region
    - **Property 1: Settable resource names always carry prefix, account, and region**
    - Use `hypothesis` (min 100 iterations) over valid account ids and regions; assert
      `docs_bucket_name`, `vector_bucket_name`, `index_name` begin with `candidate18` and
      contain both the account id and the region.
    - Tag: `# Feature: knowledge-base-foundation, Property 1`.
    - **Validates: Requirements 1.1, 2.1, 12.1**

  - [ ]* 1.4 Property test — docs bucket name never exceeds 63 characters
    - **Property 2: Docs bucket name never exceeds 63 characters**
    - `hypothesis` (min 100 iterations) over valid account/region formats; assert derived
      docs bucket name length <= 63.
    - **Validates: Requirements 1.1**

  - [ ]* 1.5 Property test — validation rejects out-of-bounds / wrong-typed values
    - **Property 3: Configuration validation rejects out-of-bounds values**
    - `hypothesis` (min 100 iterations) generating values outside documented bounds for
      `chunk_max_tokens`, `chunk_overlap_percent`, `retrieval_top_k`, `relevance_threshold`
      and wrong types; assert construction fails with an error naming the offending key and
      no usable config is produced.
    - **Validates: Requirements 7.7, 8.5**

  - [ ]* 1.6 Property test — absent values resolve to documented defaults
    - **Property 4: Absent configuration values resolve to documented defaults**
    - `hypothesis` (min 100 iterations) over subsets of optional keys left unset; assert
      each unset key takes exactly its documented Step 0 default while supplied values are
      honored.
    - **Validates: Requirements 8.4**

- [x] 2. Promote the validation spike into the Foundation stack (`infrastructure/stacks/foundation_stack.py`)
  - [x] 2.1 Create `Candidate18KbFoundationStack` skeleton driven by `FoundationConfig`
    - Adapt from `infrastructure/stacks/validation_stack.py`. Construct a `FoundationConfig`
      (resolving account/region from the CDK env), and assert the derived docs bucket name
      is <= 63 chars at synth, failing synth with a naming-length error otherwise.
    - Propagate config construction errors so synthesis halts and produces no template on
      invalid/missing config.
    - _Requirements: 8.1, 8.2, 8.3, 8.5, 8.6, 1.1, 10.1, 10.2_

  - [x] 2.2 Provision the Docs_Bucket
    - `aws_s3.Bucket` named `{prefix}-kb-docs-{account}-{region}`, `encryption=S3_MANAGED`,
      `block_public_access=BLOCK_ALL`, `enforce_ssl=True`, `removal_policy=DESTROY`,
      `auto_delete_objects=True`.
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

  - [x] 2.3 Provision the Vector_Bucket and Vector_Index
    - `aws_s3vectors.CfnVectorBucket` named `{prefix}-kb-vectors-{account}-{region}` with
      `apply_removal_policy(DESTROY)`.
    - `aws_s3vectors.CfnIndex` named `{prefix}-titan-index`: `dimension=1024`,
      `data_type="float32"`, `distance_metric="cosine"`, non-filterable metadata keys
      exactly `AMAZON_BEDROCK_METADATA` and `AMAZON_BEDROCK_TEXT`,
      `add_dependency(vector_bucket)`, `apply_removal_policy(DESTROY)`.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8_

  - [x] 2.4 Provision the least-privilege KB_Service_Role
    - `aws_iam.Role` trusted by `bedrock.amazonaws.com` with confused-deputy conditions
      `StringEquals aws:SourceAccount = account` and `ArnLike aws:SourceArn =
      arn:aws:bedrock:{region}:{account}:knowledge-base/*`.
    - Scoped statements only: `bedrock:InvokeModel` on the embedding model ARN;
      `s3vectors:PutVectors|GetVectors|DeleteVectors|QueryVectors|GetIndex` on the index ARN;
      `s3:ListBucket` on the docs bucket ARN; `s3:GetObject` on the docs bucket object ARN
      pattern. No bucket write/delete/config actions and no wildcard action+resource pair.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7_

  - [x] 2.5 Provision the Knowledge_Base and Data_Source
    - `aws_bedrock.CfnKnowledgeBase`: `role_arn` = KB_Service_Role, `type=VECTOR`,
      embedding model ARN with `dimensions=1024` and `embedding_data_type=FLOAT32`,
      `storage_configuration.type=S3_VECTORS` referencing vector bucket ARN and index name,
      `add_dependency(vector_index)` + node dependency on the role.
    - `aws_bedrock.CfnDataSource`: `knowledge_base_id` from KB attr, S3 source = docs bucket,
      `FIXED_SIZE` chunking at `max_tokens=250` / `overlap_percentage=20`,
      `data_deletion_policy="DELETE"` (Spec 1 differs from spike's RETAIN — see design
      Decision 4), `add_dependency(knowledge_base)`.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7_

  - [x] 2.6 Emit CloudFormation Outputs
    - `DocsBucketName`, `VectorBucketName`, `VectorIndexName`, `KnowledgeBaseId`,
      `DataSourceId`, `KbServiceRoleArn`. No token/secret values emitted as outputs.
    - _Requirements: 6.2, 7.1_

- [x] 3. CDK app wiring (`infrastructure/app.py`)
  - [x] 3.1 Instantiate the Foundation stack with explicit name, env, and tags
    - Build `env` from `CDK_DEFAULT_ACCOUNT` / `CDK_DEFAULT_REGION`; give the stack an
      explicit name so `cdk destroy` is safe in the shared account.
    - Apply app/stack-level tags with `Tags.of(...)`: `Project=aws-native-kb-agent`,
      `Environment=dev`, `ManagedBy=CDK`, `Owner=candidate18`.
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 10.1, 12.1, 12.3_

- [x] 4. Checkpoint — synth succeeds and offline structure is sane
  - Ensure `cdk synth` produces a template with success status and all tests pass; ask the
    user if questions arise.
  - _Requirements: 10.1, 10.2_

- [x] 5. Offline synth / template-assertion tests (`tests/`)
  - [x] 5.1 Test fixture that synthesizes the stack once into `aws_cdk.assertions.Template`
    - Shared fixture building the app/stack with a deterministic account/region and
      exposing the synthesized `Template` to the offline tests.
    - _Requirements: 14.1, 14.2_

  - [ ]* 5.2 Assert exactly the six foundation resources are present
    - Docs_Bucket, Vector_Bucket, Vector_Index, KB_Service_Role, Knowledge_Base,
      Data_Source; exclude the `auto_delete_objects` custom-resource helpers by resource
      type from the count.
    - _Requirements: 14.2_

  - [ ]* 5.3 Property test — KB role never pairs wildcard action with wildcard resource
    - **Property 5: The KB service role never pairs a wildcard action with a wildcard resource**
    - Template assertion over every KB-service-role policy statement.
    - **Validates: Requirements 3.6, 14.3**

  - [ ]* 5.4 Property test — vector index config equals the fixed validated values
    - **Property 6: The vector index configuration equals the fixed validated values**
    - Assert dimension 1024, data type `float32`, distance metric `cosine`, non-filterable
      metadata keys exactly `{AMAZON_BEDROCK_METADATA, AMAZON_BEDROCK_TEXT}`.
    - **Validates: Requirements 2.3, 2.4, 2.5, 2.6**

  - [ ]* 5.5 Property test — project tags applied to every taggable resource
    - **Property 7: Project tags are applied to every taggable resource**
    - Assert `Project`, `Environment`, `ManagedBy`, `Owner` on taggable resources.
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4**

  - [ ]* 5.6 Property test — no forbidden service appears in the template
    - **Property 8: No forbidden service appears in the template**
    - Assert absence of OpenSearch Serverless, OpenSearch domains, SageMaker, EC2 instances,
      always-on ECS services, NAT Gateways.
    - **Validates: Requirements 11.2, 11.3**

  - [ ]* 5.7 Property test — KB role grants only scoped, expected permissions
    - **Property 9: The KB service role grants only scoped, expected permissions**
    - Assert every KB-role statement resource is one of the expected scoped ARNs (embedding
      model, index, docs bucket, docs bucket objects) and no bucket write/delete/config
      actions are granted.
    - **Validates: Requirements 3.3, 3.4, 3.5**

- [x] 6. Sample documents and evaluation question set (`sample-docs/`)
  - [x] 6.1 Author the six sample documents
    - Single fictional B2B SaaS company ("Northwind Cloud"), Markdown except one PDF, each
      300–3,000 words: `refund-billing-policy.md`, `service-level-agreement.md`,
      `security-data-handling-faq.md`, `onboarding-guide.md`, `support-escalation-guide.md`,
      `product-overview.pdf`. Each states at least one known-question answer explicitly.
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [x] 6.2 Author the evaluation question set `sample-docs/eval_questions.json`
    - `known` list pairing each question with its `expected_doc`; `weak` list with at least
      two cases (one absent, one ambiguous/partial) and a `reason`. Consumed by the
      verification script and deployed-integration tests.
    - _Requirements: 5.5, 5.6, 7.3, 14.5, 14.7_

- [x] 7. Seed and ingestion script (`scripts/seed_knowledge_base.py`)
  - [x] 7.1 Implement identifier resolution and pre-upload guard
    - Read Docs_Bucket name, Knowledge_Base id, Data_Source id from CloudFormation stack
      outputs (`describe_stacks`) or explicit config/env — never hardcoded. If any is
      missing/empty, report which one and exit non-zero before any upload.
    - _Requirements: 6.1, 6.2, 6.3_

  - [x] 7.2 Implement idempotent document upload
    - Upload each file in `sample-docs/` to the docs bucket with a stable key equal to the
      filename, so re-runs overwrite in place (exactly one copy per document).
    - _Requirements: 6.4, 6.5_

  - [x] 7.3 Trigger ingestion and poll to a terminal state
    - Call `StartIngestionJob`; poll `GetIngestionJob` at an interval <= 30s until a terminal
      state or 900s elapsed. On success, report completion and ingested-document count where
      available. On FAILED, report the reason and exit non-zero. On 900s timeout, stop, report
      timeout, exit non-zero. Never emit tokens/credentials/secrets in any output.
    - _Requirements: 6.6, 6.7, 6.8, 6.9, 6.10, 6.11_

  - [ ]* 7.4 Unit tests for the seed script with mocked AWS clients
    - Cover missing-identifier guard (exit non-zero, no upload), idempotent-key upload, and
      the success / FAILED / timeout polling branches using stubbed boto3 responses.
    - _Requirements: 6.3, 6.5, 6.8, 6.9, 6.10_

- [x] 8. Retrieval verification script (`scripts/verify_retrieval.py`)
  - [x] 8.1 Implement top_k validation and Retrieve query
    - Read Knowledge_Base id from outputs/config and `retrieval_top_k` from config; reject a
      `top_k` outside 1–100 with an error naming the value before any query. Call `Retrieve`
      with `numberOfResults=top_k` for known questions from the eval set.
    - _Requirements: 7.1, 7.7_

  - [x] 8.2 Print per-result score, source location, excerpt; handle empty results
    - Print each result's score, source location, and content excerpt. If zero results are
      returned, report an insufficient result indicating the index is not yet populated
      rather than reporting success.
    - _Requirements: 7.2, 7.4, 7.5, 7.6_

  - [ ]* 8.3 Unit tests for verification script with mocked Retrieve responses
    - Cover out-of-bounds top_k rejection, normal result printing, and the zero-results
      insufficient path using stubbed boto3 responses.
    - _Requirements: 7.6, 7.7_

- [x] 9. Deployed-integration tests (`tests/`, skip when no KB configured)
  - [x] 9.1 Deployed-scope fixture and skip guard
    - Detect a deployed KB via an env var / config carrying stack name or KB id; skip (not
      fail) the whole deployed scope when absent.
    - _Requirements: 14.1_

  - [ ]* 9.2 Assert ingestion reached a completed state
    - Use `bedrock-agent GetIngestionJob` / `ListIngestionJobs` for the data source.
    - _Requirements: 14.4_

  - [ ]* 9.3 Assert a known query returns an attributable, scored chunk
    - For at least one known query, assert >= 1 chunk with a non-empty excerpt and a numeric
      relevance score, and that at least one chunk originates from the expected document.
    - _Requirements: 14.5, 7.2, 7.3, 7.4, 7.5_

  - [ ]* 9.4 Assert returned source identifiers correspond to retrieved chunks
    - Every source identifier returned for a query corresponds to a chunk actually present in
      that query's retrieval results.
    - _Requirements: 14.6_

  - [ ]* 9.5 Assert weak/out-of-corpus question is handled safely
    - An out-of-corpus question returns either zero chunks or only chunks below the configured
      relevance threshold, with no fabricated chunk.
    - _Requirements: 14.7_

- [x] 10. Integration-validation command and teardown / limitation docs
  - [x] 10.1 Document the deploy → seed → retrieve command chain in the README
    - Documented command sequence: `cdk synth`, `cdk deploy` the Foundation stack, run
      `scripts/seed_knowledge_base.py`, then `scripts/verify_retrieval.py` to show scored,
      attributable chunks. Document `cdk destroy` naming the stack explicitly, and that the
      Docs_Bucket / Vector_Bucket must be emptied before destruction where a non-empty bucket
      would block deletion.
    - _Requirements: 10.3, 10.5, 10.6_

  - [x] 10.2 Document the sandbox limitation, provisioning-vs-runtime split, and seed permissions
    - Record: Bedrock invocation blocked account-wide in the Sandbox_Account (symptom +
      consequence + last-confirmed date); Dev_Account is the demo environment with Bedrock
      confirmed enabled; privileged provisioning runs through CDK/CloudFormation roles (a
      developer-identity denial is not evidence deployed roles are blocked); the exact seed
      identity permissions (`s3:PutObject` on Docs_Bucket, `bedrock-agent:StartIngestionJob`
      on Data_Source, `bedrock-agent-runtime:Retrieve` on Knowledge_Base); and what the
      confidence/grounding signal is deferred to later specs.
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5_

- [x] 11. Final checkpoint — full offline suite passes; deployed suite runnable
  - Ensure all offline tests pass and the deployed-integration suite skips cleanly without a
    KB; run a real deploy+seed+retrieve against the Dev_Account as a developer-run validation
    step. Ask the user if questions arise.
  - _Requirements: 14.1, 14.2, 14.3_

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP;
  core implementation and doc tasks are never optional.
- Each correctness Property 1–9 from the design maps to exactly one test sub-task (1.3, 1.4,
  1.5, 1.6, 5.3, 5.4, 5.5, 5.6, 5.7).
- Config-model properties (1–4) use `hypothesis` at >= 100 iterations; template properties
  (5–9) are asserted once against the deterministic synthesized template.
- Deployed-integration tests (task 9) always skip rather than fail when no KB is configured.
- The stack is promoted/adapted from `infrastructure/stacks/validation_stack.py`; the only
  intentional behavior change is `DataDeletionPolicy` RETAIN → DELETE (design Decision 4).
- No manual AWS console steps appear as tasks; the only human-run action is the optional
  real deploy+seed+retrieve validation in the final checkpoint.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "6.1", "6.2"] },
    { "id": 1, "tasks": ["1.3", "1.4", "1.5", "1.6", "2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "2.4"] },
    { "id": 3, "tasks": ["2.5"] },
    { "id": 4, "tasks": ["2.6"] },
    { "id": 5, "tasks": ["3.1", "7.1", "8.1"] },
    { "id": 6, "tasks": ["5.1", "7.2", "7.3", "8.2"] },
    { "id": 7, "tasks": ["5.2", "5.3", "5.4", "5.5", "5.6", "5.7", "7.4", "8.3", "9.1", "10.1", "10.2"] },
    { "id": 8, "tasks": ["9.2", "9.3", "9.4", "9.5"] }
  ]
}
```
