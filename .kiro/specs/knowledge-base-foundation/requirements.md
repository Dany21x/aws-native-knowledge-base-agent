# Requirements Document

## Introduction

This is Spec 1 (the foundational slice) of the AWS-Native Knowledge Base Agent
assessment. It turns the Step 0 validated blueprint (see
`docs/validation/step0-findings.md`, `docs/adr/0001-retrieval-backend.md`, and
`docs/adr/0002-privileged-access-model.md`) into a production-quality, CDK-defined
knowledge base foundation with seeded sample documents.

The deliverable provisions an Amazon Bedrock Knowledge Base backed by Amazon S3
Vectors, along with the source-document store, a least-privilege service role, an
S3 data source, a set of realistic sample documents, and a one-time reproducible
seed/sync process. The exit condition is a deployed knowledge base that becomes
ACTIVE, ingests the sample documents, and returns relevant chunks with scores and
source metadata from the Bedrock `Retrieve` API.

This spec deliberately stops at retrieval. No API Gateway, query Lambda, authorizer,
Streamlit client, or generation call is included; those belong to later specs. See
the Non-Goals section.

## Glossary

- **Foundation_Stack**: The AWS CDK v2 (Python) stack defined by this spec that
  provisions all knowledge base foundation resources. All resource names are
  prefixed `candidate18`.
- **Docs_Bucket**: The Amazon S3 bucket that stores the source sample documents
  ingested by the knowledge base.
- **Vector_Bucket**: The Amazon S3 Vectors vector bucket that stores embeddings.
- **Vector_Index**: The Amazon S3 Vectors index inside the Vector_Bucket that holds
  the embedding vectors and chunk metadata.
- **KB_Service_Role**: The least-privilege IAM role assumed by the Amazon Bedrock
  Knowledge Bases service to read source documents, invoke the embedding model, and
  write to the Vector_Index.
- **Knowledge_Base**: The Amazon Bedrock Knowledge Base resource with storage type
  `S3_VECTORS`.
- **Data_Source**: The Amazon Bedrock knowledge base data source pointing at the
  Docs_Bucket, configured with `FIXED_SIZE` chunking.
- **Seed_Script**: The one-time, reproducible command in `scripts/` that uploads
  sample documents to the Docs_Bucket and triggers a Bedrock ingestion job.
- **Ingestion_Job**: The Bedrock `StartIngestionJob` execution that parses, chunks,
  embeds, and indexes the source documents.
- **Sample_Documents**: The realistic B2B SaaS document set under `sample-docs/`
  used to demonstrate and evaluate retrieval.
- **Embedding_Model**: `amazon.titan-embed-text-v2:0`, producing 1024-dimension
  `float32` vectors, used by the Knowledge_Base for ingestion embeddings.
- **Retrieve_API**: The Amazon Bedrock Agent Runtime `Retrieve` operation used to
  fetch relevant chunks with scores and source metadata.
- **Dev_Account**: The personal AWS account used for development and demonstration,
  where Bedrock model invocation is enabled.
- **Sandbox_Account**: The shared candidate sandbox account `452538045104`, where
  Bedrock model invocation is currently blocked account-wide.
- **Pre_Existing_Stacks**: Unrelated resources already present in the Sandbox_Account
  (`KbaStack`, `RagChatBackendStack`, and their buckets) that must not be modified,
  reused, or synced.

## Requirements

### Requirement 1: Documents bucket provisioning

**User Story:** As a reviewer, I want a secure source-document bucket provisioned by CDK, so that sample documents have a reproducible storage location for ingestion.

#### Acceptance Criteria

1. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL provision exactly one Docs_Bucket whose name is prefixed with `candidate18`, includes the account ID and region, and does not exceed 63 characters.
2. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL configure the Docs_Bucket so that every stored object is encrypted at rest using S3-managed server-side encryption (SSE-S3).
3. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL configure the Docs_Bucket public access block with BlockPublicAcls enabled, IgnorePublicAcls enabled, BlockPublicPolicy enabled, and RestrictPublicBuckets enabled.
4. IF a request to the Docs_Bucket is not made over SSL/TLS, THEN THE Foundation_Stack SHALL cause the Docs_Bucket to deny the request.
5. WHEN the Foundation_Stack is destroyed during teardown, THE Foundation_Stack SHALL apply a `DESTROY` removal policy to the Docs_Bucket.
6. WHEN the Foundation_Stack is destroyed and the Docs_Bucket is non-empty, THE Foundation_Stack SHALL remove all existing objects so that the Docs_Bucket deletion completes successfully.

### Requirement 2: Vector store provisioning

**User Story:** As a reviewer, I want an S3 Vectors vector bucket and index provisioned by CDK, so that the knowledge base has a managed vector store.

#### Acceptance Criteria

1. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL provision a Vector_Bucket whose name begins with the prefix `candidate18` and contains both the AWS account ID and the region identifier.
2. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL provision exactly one Vector_Index within the Vector_Bucket.
3. WHEN provisioning the Vector_Index, THE Foundation_Stack SHALL set its dimension to 1024.
4. WHEN provisioning the Vector_Index, THE Foundation_Stack SHALL set its data type to `float32`.
5. WHEN provisioning the Vector_Index, THE Foundation_Stack SHALL set its distance metric to `cosine`.
6. WHEN provisioning the Vector_Index, THE Foundation_Stack SHALL set its non-filterable metadata keys to exactly the set `AMAZON_BEDROCK_METADATA` and `AMAZON_BEDROCK_TEXT`.
7. THE Foundation_Stack SHALL set the removal policy of both the Vector_Bucket and the Vector_Index to `DESTROY`.
8. IF a Vector_Index already exists in the Vector_Bucket with a dimension, distance metric, data type, or non-filterable metadata key set that differs from the configured values, THEN THE Foundation_Stack SHALL fail the deployment with an error indicating that the immutable index configuration cannot be changed, and SHALL leave the existing Vector_Index unmodified.

### Requirement 3: Least-privilege knowledge base service role

**User Story:** As a security-conscious engineer, I want the knowledge base to run under a least-privilege role, so that the service holds only the permissions it needs.

#### Acceptance Criteria

1. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL provision a KB_Service_Role whose trust policy allows the `sts:AssumeRole` action only for the Amazon Bedrock service principal.
2. THE Foundation_Stack SHALL restrict the KB_Service_Role trust policy with an `aws:SourceAccount` condition equal to the deploying account ID and an `aws:SourceArn` condition matching the knowledge base source ARN.
3. THE Foundation_Stack SHALL grant the KB_Service_Role `bedrock:InvokeModel` scoped to exactly the Embedding_Model ARN and no other resource.
4. THE Foundation_Stack SHALL grant the KB_Service_Role the S3 Vectors actions required for ingestion scoped to exactly the Vector_Index ARN and no other resource.
5. THE Foundation_Stack SHALL grant the KB_Service_Role `s3:ListBucket` on the Docs_Bucket ARN and `s3:GetObject` on the Docs_Bucket object ARN pattern (bucket ARN followed by `/*`), and SHALL NOT grant write, delete, or configuration actions on the Docs_Bucket.
6. THE Foundation_Stack SHALL NOT grant the KB_Service_Role a policy statement pairing a wildcard action (`*`) with a wildcard resource (`*`), except where an AWS API requires a wildcard resource, in which case the action SHALL remain scoped.
7. IF assumption of the KB_Service_Role is attempted by a principal other than the Amazon Bedrock service principal, or with an absent or mismatched `aws:SourceAccount` or `aws:SourceArn` condition, THEN the assumption SHALL be denied.

### Requirement 4: Knowledge base and data source provisioning

**User Story:** As a reviewer, I want a Bedrock knowledge base and S3 data source provisioned by CDK, so that ingestion and retrieval can operate over the sample documents.

#### Acceptance Criteria

1. THE Foundation_Stack SHALL provision a Knowledge_Base with storage type `S3_VECTORS` referencing the Vector_Bucket and Vector_Index.
2. THE Foundation_Stack SHALL configure the Knowledge_Base to use the Embedding_Model with vector dimension equal to 1024 and embedding data type `FLOAT32`.
3. THE Foundation_Stack SHALL provision a Data_Source referencing the Docs_Bucket.
4. THE Foundation_Stack SHALL configure the Data_Source with `FIXED_SIZE` chunking at a maximum of 250 tokens per chunk and an overlap of 20 percent of the maximum token count.
5. WHEN `cdk deploy` completes, THE Knowledge_Base SHALL reach status `ACTIVE` within 900 seconds and the Data_Source SHALL reach status `AVAILABLE` within 900 seconds.
6. IF the Knowledge_Base or Data_Source does not reach its required status within 900 seconds of `cdk deploy` completing, THEN THE Foundation_Stack SHALL fail the deployment and report an error indicating which resource did not reach its required status.
7. IF provisioning of the Knowledge_Base or Data_Source fails, THEN THE Foundation_Stack SHALL roll back all resources created during the deployment and report an error indicating the resource that failed to provision.

### Requirement 5: Sample documents

**User Story:** As a reviewer, I want a small realistic sample document set, so that retrieval and grounding can be evaluated against believable business content.

#### Acceptance Criteria

1. THE Sample_Documents SHALL reside under `sample-docs/`.
2. THE Sample_Documents SHALL consist of 5 to 7 documents in Markdown or plain-text format, with at most one document in PDF format.
3. THE Sample_Documents SHALL represent a single fictional B2B SaaS company and include a refund and billing policy, a service level agreement, a security and data-handling FAQ, an onboarding guide, and a support escalation guide.
4. THE Sample_Documents SHALL each contain between 300 and 3,000 words of business content.
5. THE Sample_Documents SHALL contain content sufficient to answer at least one known question per document, where the answer is explicitly stated in that document's text.
6. THE Sample_Documents SHALL collectively support at least two weak-retrieval evaluation cases, where a weak case is a question whose answer is ambiguous across documents, absent from all documents, or only partially stated.

### Requirement 6: Seed and ingestion script

**User Story:** As a reviewer, I want a documented one-time seed command, so that I can populate the knowledge base reproducibly.

#### Acceptance Criteria

1. THE Seed_Script SHALL reside under `scripts/`.
2. WHEN the Seed_Script starts, THE Seed_Script SHALL read the Docs_Bucket name, Knowledge_Base identifier, and Data_Source identifier from configuration or stack outputs rather than hardcoded values before performing any upload.
3. IF any required identifier among the Docs_Bucket name, Knowledge_Base identifier, or Data_Source identifier is missing or empty at startup, THEN THE Seed_Script SHALL report which identifier is missing and exit with a non-zero status before uploading any Sample_Documents.
4. WHEN the required identifiers are present, THE Seed_Script SHALL upload the Sample_Documents to the Docs_Bucket.
5. WHEN the Seed_Script is re-run with unchanged Sample_Documents, THE Seed_Script SHALL produce exactly one stored copy per document in the Docs_Bucket rather than creating duplicate copies.
6. WHEN the upload completes, THE Seed_Script SHALL trigger a Bedrock Ingestion_Job for the Data_Source using `StartIngestionJob`.
7. WHILE the Ingestion_Job is running, THE Seed_Script SHALL poll and report the job status at an interval not exceeding 30 seconds until the job reaches a terminal state or the elapsed polling time reaches 900 seconds.
8. WHEN the Ingestion_Job completes successfully, THE Seed_Script SHALL report completion and the count of ingested documents where available.
9. IF the Ingestion_Job reaches a failed terminal state, THEN THE Seed_Script SHALL report the failure reason and exit with a non-zero status.
10. IF the Ingestion_Job has not reached a terminal state within 900 seconds of polling, THEN THE Seed_Script SHALL stop polling, report a timeout indicating the job did not complete, and exit with a non-zero status.
11. THE Seed_Script SHALL NOT emit authentication tokens, AWS credentials, or secrets in any console output, status report, or error message.

### Requirement 7: Retrieval verification

**User Story:** As a reviewer, I want a retrieval sanity check, so that I can confirm the knowledge base returns relevant, attributable results.

#### Acceptance Criteria

1. WHEN the Retrieve_API is queried with a known question drawn from the Sample_Documents after successful ingestion, THE Knowledge_Base SHALL return between 1 and the configured maximum number of results, where the maximum defaults to 5 and is constrained to the inclusive range 1 to 100.
2. WHEN the Retrieve_API is queried with a known question drawn from the Sample_Documents after successful ingestion, THE Knowledge_Base SHALL return, for each result, a non-empty content excerpt, a source location, a retrieval score, and metadata.
3. WHEN the Retrieve_API is queried with a known question, THE Knowledge_Base SHALL return at least one chunk originating from the Sample_Document known to contain the answer.
4. WHEN the Retrieve_API is queried with a known question, THE Knowledge_Base SHALL return, for each chunk, a retrieval score expressed as a number between 0.0 and 1.0 inclusive.
5. WHEN the Retrieve_API is queried with a known question, THE Knowledge_Base SHALL return, for each chunk, a non-empty originating document identifier and a non-empty source location.
6. IF the Retrieve_API is queried before ingestion has populated the Vector_Index, THEN THE Knowledge_Base SHALL return zero chunks, and the retrieval verification SHALL report an insufficient result rather than success, indicating that the Vector_Index is not yet populated.
7. IF the configured maximum number of results is specified outside the inclusive range 1 to 100, THEN THE Knowledge_Base SHALL reject the query and return an error indication identifying the out-of-bounds result count, without returning any chunks.

### Requirement 8: Configuration and portability

**User Story:** As an engineer deploying to a different account, I want account-specific values externalized, so that the same source code deploys elsewhere by changing configuration only.

#### Acceptance Criteria

1. THE Foundation_Stack SHALL derive the AWS region, Embedding_Model identifier, embedding dimensions, and chunking parameters from configuration rather than values hardcoded in application logic.
2. THE Foundation_Stack SHALL derive account-specific resource names from the deploying account identifier and region at synthesis time.
3. THE Foundation_Stack SHALL NOT contain hardcoded AWS account identifiers, region identifiers, or Embedding_Model identifiers in application logic.
4. WHERE a configuration value is absent, THE Foundation_Stack SHALL apply the corresponding documented default value validated in Step 0.
5. IF a supplied configuration value fails validation against its documented type and bounds, THEN THE Foundation_Stack SHALL halt synthesis without creating resources and return an error indicating which configuration value is invalid.
6. IF a required configuration value has neither a supplied value nor a documented default, THEN THE Foundation_Stack SHALL halt synthesis without creating resources and return an error indicating which configuration value is missing.

### Requirement 9: Resource tagging

**User Story:** As an operator of a shared account, I want all resources tagged, so that this project's resources are identifiable and separable from unrelated work.

#### Acceptance Criteria

1. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL apply the tag `Project` set to the exact value `aws-native-kb-agent` to every provisioned resource that supports tagging.
2. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL apply the tag `Environment` set to the exact value `dev` to every provisioned resource that supports tagging.
3. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL apply the tag `ManagedBy` set to the exact value `CDK` to every provisioned resource that supports tagging.
4. WHEN the Foundation_Stack is deployed, THE Foundation_Stack SHALL apply the tag `Owner` set to the exact value `candidate18` to every provisioned resource that supports tagging.
5. IF a provisioned resource type does not support tagging, THEN THE Foundation_Stack SHALL complete deployment without failure and SHALL omit tags only for that resource.

### Requirement 10: Synthesis, deployment, and teardown

**User Story:** As a reviewer, I want reproducible deploy and teardown, so that I can provision and remove the foundation cleanly.

#### Acceptance Criteria

1. WHEN `cdk synth` is run, THE Foundation_Stack SHALL produce a CloudFormation template and exit with a success status code without emitting synthesis errors.
2. IF `cdk synth` encounters a synthesis or validation error, THEN THE Foundation_Stack SHALL exit with a non-zero status code and produce no CloudFormation template.
3. WHEN `cdk deploy` is run against the Dev_Account, THE Foundation_Stack SHALL provision every declared foundation resource and reach stack status `CREATE_COMPLETE` within 30 minutes.
4. IF `cdk deploy` fails to provision any declared resource, THEN THE Foundation_Stack SHALL report a terminal failure status and SHALL NOT report `CREATE_COMPLETE`.
5. WHEN `cdk destroy` is run naming the Foundation_Stack explicitly, THE Foundation_Stack SHALL remove all resources it created and reach stack status `DELETE_COMPLETE` within 30 minutes, leaving no resources it created except any whose removal is intentionally retained by an explicit retention policy.
6. THE Foundation_Stack teardown documentation SHALL state that the Docs_Bucket and Vector_Bucket must be emptied of all objects before destruction where a non-empty bucket would otherwise block deletion.

### Requirement 11: Cost-conscious design

**User Story:** As a budget-constrained reviewer, I want the foundation to avoid always-on infrastructure, so that the assessment stays within the $20 budget.

#### Acceptance Criteria

1. THE Foundation_Stack SHALL provision only services billed on a pay-per-request or on-demand basis with no provisioned minimum capacity and no continuously running compute for all foundation resources.
2. THE Foundation_Stack SHALL NOT provision any of the following: Amazon OpenSearch Serverless, dedicated Amazon OpenSearch domains, Amazon SageMaker, continuously running compute instances (including EC2 instances and always-on ECS services), or NAT Gateways.
3. IF a synthesized template contains any resource from the prohibited list in criterion 2, THEN THE Foundation_Stack SHALL be treated as failing validation and SHALL NOT be deployed.

### Requirement 12: Shared-account safety

**User Story:** As an operator of a shared account, I want strict isolation from existing work, so that unrelated resources are never affected.

#### Acceptance Criteria

1. WHEN the Foundation_Stack provisions a resource whose name can be set, THE Foundation_Stack SHALL prefix that resource name with the exact string `candidate18`.
2. THE Foundation_Stack SHALL NOT reference, modify, reuse, or ingest the Pre_Existing_Stacks or any resource belonging to the Pre_Existing_Stacks.
3. WHERE teardown is performed, THE Foundation_Stack SHALL be identified by an explicit stack name so that the destruction operation affects only the Foundation_Stack and leaves all Pre_Existing_Stacks and their resources unchanged.

### Requirement 13: Known environment limitation

**User Story:** As a reviewer, I want the sandbox limitation documented, so that I understand why the demonstration environment is the personal account.

#### Acceptance Criteria

1. THE Foundation_Stack documentation SHALL record that Bedrock model invocation is currently blocked account-wide in the Sandbox_Account, and SHALL state the observable symptom (a Bedrock access-denied condition on invocation) and the consequence that knowledge base ingestion cannot complete in the Sandbox_Account.
2. THE Foundation_Stack documentation SHALL record that development and demonstration run against the Dev_Account, and SHALL state that Bedrock inference is confirmed enabled in the Dev_Account as the reason for using it as the demonstration environment.
3. THE Foundation_Stack documentation SHALL record that privileged provisioning runs through CDK and CloudFormation execution roles rather than the developer identity, and SHALL state that a permission denial observed from the developer identity is not evidence that the deployed roles lack the same permission.
4. THE Foundation_Stack documentation SHALL record that the identity running the Seed_Script requires exactly the following permissions: `s3:PutObject` on the Docs_Bucket, `bedrock-agent:StartIngestionJob` on the Data_Source, and `bedrock-agent-runtime:Retrieve` on the Knowledge_Base.
5. THE Foundation_Stack documentation SHALL record the date or account-verification event on which the Sandbox_Account Bedrock limitation was last confirmed, so the limitation can be distinguished from a resolved condition.

### Requirement 14: Foundation and seed testing

**User Story:** As a reviewer, I want tests demonstrating the foundation behavior, so that seeding and retrieval are verified rather than assumed.

#### Acceptance Criteria

1. THE Foundation_Stack test suite SHALL separate its tests into two explicitly labeled scopes: an offline scope that runs against the synthesized CloudFormation template without any deployed resources, and a deployed-integration scope that runs only when a deployed Knowledge_Base is available, and SHALL skip the deployed-integration scope when no deployed Knowledge_Base is configured rather than failing.
2. WHEN the offline scope runs, THE Foundation_Stack test suite SHALL assert with `pytest`, against the `cdk synth` template, that exactly the six expected foundation resources are present: Docs_Bucket, Vector_Bucket, Vector_Index, KB_Service_Role, Knowledge_Base, and Data_Source.
3. WHEN the offline scope runs, THE Foundation_Stack test suite SHALL assert, against the `cdk synth` template, that the KB_Service_Role contains no policy statement pairing a wildcard action (`*`) with a wildcard resource (`*`), and grants only the scoped permissions defined in Requirement 3.
4. WHEN the deployed-integration scope runs against a deployed Knowledge_Base, THE Foundation_Stack test suite SHALL assert that Data_Source ingestion reached a completed state.
5. WHEN the deployed-integration scope runs against a deployed Knowledge_Base, THE Foundation_Stack test suite SHALL assert that retrieval for at least one known query drawn from the Sample_Documents returns at least one chunk that has a non-empty excerpt and a numeric relevance score.
6. WHEN the deployed-integration scope runs against a deployed Knowledge_Base, THE Foundation_Stack test suite SHALL assert that every source identifier returned for a query corresponds to a chunk actually present in that query's retrieval results.
7. WHEN the deployed-integration scope runs against a deployed Knowledge_Base with a question whose subject matter is outside the Sample_Documents, THE Foundation_Stack test suite SHALL assert that retrieval returns either zero chunks or only chunks whose relevance scores fall below the configured relevance threshold, and SHALL assert that no fabricated chunk is returned.

## Non-Goals

The following are explicitly out of scope for this spec and belong to later specs:

- No Amazon API Gateway, query Lambda, Lambda Authorizer, or Streamlit client.
- No generation or GPT-OSS invocation.
- No confidence formula or grounding score computation.
- No user-facing document upload and no automated or continuous ingestion. A one-time
  seed is sufficient; a documented future path to automated ingestion is preserved.
- No changes to the Pre_Existing_Stacks or their resources.
