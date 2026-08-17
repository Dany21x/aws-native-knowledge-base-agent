# Technology Stack

## Primary Language

Use Python 3.13 for application code.

AWS CDK should also use Python to keep the project consistent and reduce
unnecessary language switching.

If a required dependency or AWS runtime is incompatible with Python 3.13,
Python 3.12 may be used and the reason must be documented.

## Infrastructure as Code

Use AWS CDK v2.

All primary AWS infrastructure must be reproducible through CDK.

The project should support:

- `cdk synth`
- `cdk deploy`
- `cdk destroy`

Avoid manually creating infrastructure that can reasonably be managed by CDK.

## AWS Services

The preferred AWS services are:

- Amazon API Gateway
- AWS Lambda
- Amazon S3
- Amazon Bedrock
- Amazon CloudWatch
- AWS IAM
- AWS Systems Manager Parameter Store or AWS Secrets Manager when appropriate

Additional AWS services should only be introduced when justified by a
requirement or architectural decision.

## LLM

Use OpenAI GPT-OSS through Amazon Bedrock.

Do not use Anthropic Claude or other Anthropic models.

Although the candidate brief mentions Claude Haiku as a low-cost example,
separate assessment instructions explicitly require GPT-OSS. Those
instructions take precedence.

Prefer GPT-OSS 20B initially. A larger GPT-OSS variant may be adopted later if
answer quality justifies the additional cost.

Use the Amazon Bedrock Converse API for generation so the message format stays
provider-neutral and the model remains replaceable.

The Bedrock model ID must be configurable and must not be hardcoded in
application logic. Verify the exact model ID against AWS documentation before
use.

## Embeddings

The embedding model must be configurable.

Prefer an embedding model available through AWS services when practical.

The final embedding model should be selected based on:

- availability in the target AWS region,
- compatibility with the retrieval backend,
- cost,
- dimensionality requirements,
- and permissions available in the target AWS account.

Do not hardcode embedding model identifiers in domain logic.

## Retrieval

Use a lightweight and cost-efficient vector retrieval solution.

Candidate approaches include:

1. Amazon Bedrock Knowledge Bases with Amazon S3 Vectors.
2. FAISS with a pre-built vector index.
3. Another lightweight option explicitly allowed by the candidate brief if
   technically justified.

Do not use:

- Amazon OpenSearch Serverless
- dedicated OpenSearch domains

The final retrieval backend should not be selected based on assumptions about
the candidate sandbox.

The retrieval implementation should remain isolated from the rest of the
application so that the backend can be replaced with minimal impact.

## Documents

Sample knowledge base documents should live under:

`sample-docs/`

Amazon S3 should be used as the AWS source-document storage layer where
appropriate.

A complete document ingestion or user-upload workflow is not required for the
assessment.

## RAG

Keep the RAG implementation simple and explainable.

Expected conceptual flow:

question
→ embedding
→ retrieval
→ top-k context
→ grounded prompt
→ Amazon Bedrock GPT-OSS
→ structured response

LangChain may be used if it materially simplifies implementation, but it is
not required.

Do not introduce LangGraph, multi-agent orchestration, or autonomous agent
loops unless a concrete requirement justifies them.

## API

Expose the backend through an AWS-hosted HTTP API.

Preferred implementation:

- Amazon API Gateway
- AWS Lambda

Required endpoints:

- `GET /health`
- `POST /query`

Requests and responses must use JSON.

Use Pydantic where useful for request, response, and domain validation.

## Authentication

Use a simple token-based authentication mechanism appropriate for the
take-home scope.

Tokens and secrets must never be hardcoded in source code.

Do not introduce Amazon Cognito unless a requirement clearly justifies the
additional complexity.

## Local Client

Use Streamlit for the local reviewer UI.

The Streamlit application must:

- run locally,
- call the AWS-hosted API,
- use `API_BASE_URL` and `API_TOKEN` configuration,
- never require AWS credentials,
- never call Bedrock or S3 directly.

## AWS SDK

Use `boto3` for direct AWS service interactions unless another library provides
a clear technical benefit.

For AWS-specific implementation details, verify current behavior using official
AWS documentation and the configured AWS documentation MCP server.

Do not rely on remembered model IDs, deprecated APIs, or assumed service
availability.

## Testing

Use `pytest`.

Focus testing on behavior required by the assessment rather than exhaustive
coverage.

## Dependencies

Keep dependencies minimal.

Preferred baseline libraries include:

- `boto3`
- `pydantic`
- `pytest`
- `streamlit`
- `requests` or `httpx`

Add FAISS, LangChain, or other libraries only when required by the selected
architecture.

## Configuration

Environment-specific values must not be hardcoded.

Examples include:

- AWS region
- Bedrock model ID
- embedding model ID
- retrieval backend
- API URL
- API token

Use Secrets Manager, environment variables, CDK context or CDK outputs as appropriate.

## Portability

The solution may initially be developed and tested in a personal AWS account.

It must remain portable so it can later be deployed to the candidate sandbox
with minimal configuration changes.

Account-specific assumptions should not be embedded in application code.

## Engineering Principle

Prefer the simplest technology choice that satisfies the assessment.

A small, complete, testable, and explainable system is preferred over a
larger or more complex implementation.