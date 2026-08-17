# Architecture Principles

## Target Architecture

The default target architecture is:

Local Streamlit
    |
    | HTTPS + bearer token
    v
Amazon API Gateway (HTTP API)
    |
    +--> Lambda Authorizer (bearer token validation)
    |
    v
Query Lambda
    |
    +--> Retrieval Layer <-- Amazon S3 (seeded sample documents)
    |
    +--> Amazon Bedrock / GPT-OSS
    |
    +--> Amazon CloudWatch

Amazon S3 is the source-document store feeding the retrieval layer. The query
path reaches documents through retrieval, so the query Lambda should not be
granted direct document-bucket access unless a concrete requirement appears.

The preferred compute implementation is AWS Lambda unless the selected
retrieval approach or runtime requirements justify another AWS compute option.

The preferred retrieval layer is Amazon Bedrock Knowledge Bases backed by
Amazon S3 Vectors. See Retrieval Architecture below.

The implementation should remain simple, cost-conscious, and serverless-first.

## Architecture Goals

The architecture must demonstrate:

- reproducible infrastructure,
- authenticated access,
- separation between UI and backend,
- separation between API and RAG domain logic,
- isolation of retrieval-specific implementation details,
- least-privilege AWS access,
- observable request execution,
- cost-conscious AWS design,
- clean teardown,
- future production extensibility.

## API Boundary

The AWS-hosted API is the system boundary.

The Streamlit client must not:

- invoke Amazon Bedrock directly,
- access Amazon S3 directly,
- access the retrieval backend directly,
- contain AWS credentials,
- know internal AWS resource identifiers.

The local client should only know:

- the public API base URL,
- the authentication token required to call it.

## RAG Boundary

The RAG service owns the query workflow:

question
→ retrieval
→ context construction
→ prompt construction
→ generation
→ grounding
→ sources
→ confidence

The API layer should not contain retrieval implementation details.

The RAG domain should expose a stable interface so that the underlying
retrieval backend can evolve without requiring changes to the API contract or
Streamlit client.

## Retrieval Architecture

The preferred retrieval backend is Amazon Bedrock Knowledge Bases with Amazon
S3 Vectors as the vector store.

FAISS with a pre-built index remains a documented fallback. It is not the
default and should only be adopted if the preferred option cannot be used.

The retrieval decision may be revisited if the target AWS account does not
support the preferred option. Any change must be recorded as an architecture
decision with its tradeoffs.

Retrieval-specific implementation details must remain isolated behind the RAG
domain interface so the backend can change without affecting the API contract,
the Streamlit client, or unrelated application code.

Any retrieval solution must satisfy the following requirements:

- remain within the assessment budget,
- support semantic retrieval over the included sample documents,
- preserve document and chunk metadata required for source attribution,
- integrate cleanly with the RAG domain,
- be deployable or reproducible,
- avoid unnecessary always-on infrastructure.

Forbidden retrieval infrastructure is listed in aws-constraints.md.

## Authentication

The authentication architecture is:

Streamlit client
→ bearer token in the request
→ API Gateway HTTP API
→ Lambda Authorizer validating the token
→ Query Lambda

Authentication is intentionally simple for the take-home scope. Do not add
mechanisms beyond what this flow requires.

An API Gateway API key must not be used as the authentication mechanism. API
keys may only be considered for metering, throttling, or quota purposes, and
only in addition to the authorizer.

Amazon Cognito is out of scope unless a later concrete requirement justifies
it. Do not add it purely to make the architecture appear more
production-oriented.

Enterprise identity or SSO can be described as a future production improvement.

## Knowledge Base

The knowledge base is intentionally pre-seeded with a small set of sample
documents.

A complete document ingestion or user-facing document management workflow is
not required.

The architecture must support:

- storing or packaging sample documents,
- preparing them for the selected retrieval backend,
- retrieving relevant context,
- preserving source metadata.

A one-time seed and synchronization process is sufficient for the assessment.
It must be reproducible and documented, but it does not need to be event-driven
or continuous.

Do not implement user-facing document upload or a complete ingestion platform.

The design must preserve a documented future path toward automated ingestion so
that the seed process can be replaced without redesigning the retrieval layer.

Document lifecycle, automated ingestion, re-indexing, and document management
should be discussed as production-readiness improvements rather than
implemented unless core requirements are complete and time remains.

## Compute

Prefer AWS Lambda for the hosted query service because the assessment favors
serverless and cost-efficient infrastructure.

The design may select another compute option only when a concrete runtime
requirement justifies it.

Examples include:

- dependency size,
- initialization characteristics,
- retrieval backend requirements,
- execution duration,
- memory requirements.

Any deviation from Lambda should be documented with its tradeoffs.

## Scaling Philosophy

Design major components so they can evolve independently.

Examples:

Cost-optimized semantic-only vector store
→ a vector retrieval service supporting hybrid search, reranking, and higher
query throughput when scale or relevance requirements justify it

Simple token authentication
→ Cognito or enterprise identity integration

AWS Lambda
→ containerized service if workload or runtime requirements justify it

Pre-seeded knowledge base
→ automated ingestion and document lifecycle pipeline

Basic CloudWatch logging
→ metrics, alarms, tracing, dashboards, and centralized observability

These evolutions should be documented as future options and should not be
implemented unless required by the assessment.

## Failure Handling

The API must distinguish at least:

- unauthorized requests,
- invalid requests,
- insufficient retrieval context,
- retrieval failures,
- Amazon Bedrock failures,
- unexpected internal failures.

Internal implementation details and stack traces must not be returned to
clients.

Failures should be logged with enough structured context to diagnose the
request without exposing secrets or sensitive information.

## Environment Portability

The architecture must remain portable across AWS accounts.

The initial implementation may be developed and deployed in a personal AWS
account. Candidate sandbox credentials are not available yet.

Do not make claims about the candidate sandbox's IAM permissions, service
quotas, Bedrock model access, or service availability until that account can
actually be inspected. Treat those as unknown and unverified.

When sandbox credentials become available, validate:

- target AWS region,
- IAM permissions,
- Bedrock model availability and model access,
- embedding model availability,
- retrieval service availability,
- quotas,
- CDK deployment permissions.

Avoid architectural assumptions tied to the personal development account.

Account-specific configuration must remain externalized. The same source code
should be deployable across accounts wherever practical, with differences
resolved through configuration rather than application-code changes.

## Implemented vs Proposed

Project documentation must clearly distinguish between:

### Implemented

Features actually built, deployed, tested, and demonstrated as part of the
take-home assessment.

### Production Recommendation

Features that would be appropriate for a larger enterprise deployment but were
intentionally excluded because of scope, time, cost, or operational complexity.

Do not present proposed production capabilities as if they were implemented.