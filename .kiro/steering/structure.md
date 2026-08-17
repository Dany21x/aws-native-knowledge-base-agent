# Project Structure

Use the following repository organization.

aws-native-knowledge-base-agent/
├── .kiro/
│   ├── steering/
│   └── specs/
│
├── infrastructure/
│   ├── app.py
│   └── stacks/
│
├── src/
│   ├── api/
│   ├── rag/
│   └── common/
│
├── streamlit/
│   └── app.py
│
├── sample-docs/
│
├── scripts/
│
├── tests/
│
├── docs/
│
├── README.md
├── requirements.txt
└── requirements-dev.txt

## Responsibilities

### infrastructure/

AWS CDK application and stacks.

Infrastructure definitions must not contain RAG business logic.

### src/api/

AWS API adapters.

Responsibilities may include:

- Lambda handlers
- request validation
- authentication-related request handling
- response serialization
- error mapping

API code should delegate RAG behavior to the domain layer.

### src/rag/

Core RAG implementation.

Responsibilities:

- retrieval through a backend-agnostic interface
- context construction
- prompt construction
- Bedrock invocation
- grounding logic
- confidence calculation
- source construction

Document parsing, chunking, and embedding belong here only if the selected
retrieval backend does not provide them. Do not create modules for
responsibilities the managed backend already owns.

This layer should not depend directly on API Gateway.

### src/common/

Shared components such as:

- configuration
- Pydantic models
- logging utilities
- constants
- shared exceptions

Avoid creating generic utility modules without a clear purpose.

### streamlit/

Local reviewer client.

The Streamlit application must only communicate with the AWS API.

It must not invoke Bedrock, S3 or other AWS services directly.

### sample-docs/

Small realistic business documents used for RAG demonstration and evaluation.

### scripts/

One-time or developer utilities such as:

- the one-time knowledge base seed and synchronization command,
- indexing sample documents when required by the selected retrieval backend,
- smoke tests,
- environment validation scripts.

The seed/sync step is expected to live here rather than in application or
infrastructure code, and must be documented in the README.

### tests/

Unit and integration-oriented tests.

### docs/

Supporting project documentation such as:

- original candidate project brief
- architecture decisions
- diagrams if needed

## General Rules

Keep files focused.

Prefer explicit modules over large monolithic files.

Do not create additional top-level directories without a clear architectural
reason.

Do not mix infrastructure and application code.