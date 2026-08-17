# Testing and Evaluation Guidelines

## Goal

Testing should demonstrate that the assessment requirements work.

Do not pursue exhaustive coverage.

## Required API Tests

At minimum validate:

1. Request without authentication is rejected.
2. Request with invalid authentication is rejected.
3. Invalid query payload is rejected.
4. Valid query returns the documented response schema.
5. Successful query includes sources.
6. Internal errors return safe error responses.

## Required RAG Tests

Validate:

- the knowledge base is seeded and queryable,
- retrieval returns relevant chunks for at least one known query,
- sources correspond to retrieved chunks,
- insufficient-context questions are handled safely.

## Integration Validation

Provide a simple script, test, or documented command demonstrating:

Streamlit/curl
→ API Gateway
→ Lambda
→ retrieval
→ Bedrock
→ response

## Evaluation Dataset

Include approximately 5–10 evaluation questions.

Evaluation should contain:

### Successful examples

Questions where the included documents contain clear answers.

### Weak examples

At least two questions that are:

- ambiguous,
- unsupported,
- poorly retrieved,
- or intentionally outside the knowledge base.

## Evaluation Dimensions

For each example assess:

- answer grounded in documents,
- useful source returned,
- confidence reasonable,
- API response correct,
- Streamlit rendering correct.

A simple table is sufficient.

## Production Evaluation

Document what should be added later, such as:

- larger evaluation datasets,
- retrieval metrics,
- answer correctness evaluation,
- citation validation,
- LLM-as-a-judge,
- human feedback,
- latency and cost monitoring.

Do not implement these advanced systems unless core assessment requirements
are already complete.