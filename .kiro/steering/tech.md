# Technology Stack

## Primary Language

Use Python 3.13 for application code.

AWS CDK should also use Python to keep the project consistent and reduce
unnecessary language switching.

If a required dependency or AWS runtime is incompatible with Python 3.13,
Python 3.12 may be used and the reason must be documented.

## Lambda Runtime

Use the `python3.13` Lambda runtime.

Start with the `x86_64` architecture. Only move to `arm64` if a concrete
technical requirement justifies it, and document the reason.

Any compiled dependency must be packaged for the Lambda runtime and
architecture, not for the local development machine. Verify that the deployed
function imports successfully rather than treating a successful deploy as
proof.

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
- Amazon S3 Vectors
- Amazon Bedrock
- Amazon Bedrock Knowledge Bases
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

GPT-OSS models do not support the Bedrock Knowledge Bases feature, so they
cannot be used as the generation model in `RetrieveAndGenerate`. Retrieve
context from the knowledge base, then generate in a separate Converse call.
Re-verify this against the current model card before assuming it still holds.

The Bedrock model ID must be configurable and must not be hardcoded in
application logic. Verify the exact model ID against AWS documentation before
use.

## Embeddings

The embedding model must be configurable.

Embedding generation is not necessarily an application responsibility. With the
preferred retrieval backend it is a knowledge base configuration value rather
than application logic. Application code should only generate embeddings if the
selected backend requires it.

Prefer an embedding model available through AWS services when practical.

The final embedding model should be selected based on:

- availability in the target AWS region,
- compatibility with the retrieval backend,
- cost,
- dimensionality requirements,
- and permissions available in the target AWS account.

Do not hardcode embedding model identifiers in domain logic.

## Retrieval

Selected backend: Amazon Bedrock Knowledge Bases with Amazon S3 Vectors.

Validated configuration: `amazon.titan-embed-text-v2:0` embeddings at 1024
dimensions, `float32`, cosine distance, `FIXED_SIZE` chunking at 250 max tokens
with 20% overlap.

An S3 Vectors index cannot change dimension, distance metric, or non-filterable
metadata keys after creation. Changing the embedding model means replacing the
index.

The retrieval backend is configurable so a fallback can be selected without
changing the API contract or the RAG interface.

See architecture.md for the selected backend, the fallback order, and the
isolation requirement.

## Documents

Sample knowledge base documents should live under:

`sample-docs/`

Amazon S3 should be used as the AWS source-document storage layer where
appropriate.

A complete document ingestion or user-upload workflow is not required for the
assessment.

## RAG

Keep the RAG implementation simple and explainable.

Retrieval and generation are separate concerns. The conceptual query pipeline is
defined in rag-guidelines.md.

LangChain may be used if it materially simplifies implementation, but it is
not required.

Do not introduce LangGraph, multi-agent orchestration, or autonomous agent
loops unless a concrete requirement justifies them.

## API

Expose the backend through an AWS-hosted HTTP API.

Preferred implementation:

- Amazon API Gateway HTTP API (not a REST API)
- AWS Lambda

Required endpoints:

- `GET /health`
- `POST /query`

Requests and responses must use JSON.

Use Pydantic where useful for request, response, and domain validation.

## Authentication

Implement the authentication flow defined in architecture.md: a bearer token
validated by an API Gateway Lambda Authorizer.

The token must be stored in AWS Secrets Manager or SSM Parameter Store and
supplied to the Streamlit client through local configuration.

Tokens and secrets must never be hardcoded in source code, and token values must
not be emitted as CDK/CloudFormation outputs.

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

Verify AWS-specific behavior as required by aws-constraints.md before
implementing against it.

## Testing

Use `pytest`.

Focus testing on behavior required by the assessment rather than exhaustive
coverage.

## Dependencies

Keep dependencies minimal.

Dependency-free Lambda code is not a requirement. Useful libraries such as
Pydantic may be packaged with the function provided packaging is handled
correctly for the Lambda runtime.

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

Account-specific values must be supplied through the configuration mechanisms
above so the same source code deploys to a different account by changing
configuration only.

See architecture.md for the environment portability rules.

## Engineering Principle

Prefer the simplest technology choice that satisfies the assessment.

A small, complete, testable, and explainable system is preferred over a
larger or more complex implementation.