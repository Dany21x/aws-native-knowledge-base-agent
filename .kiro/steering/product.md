# Product Overview

## Product

AWS-Native Knowledge Base Agent Productionization.

This project takes the concepts demonstrated by the reference RAG prototype
and implements a lightweight, production-oriented AWS architecture.

The primary goal is not to reproduce the reference repository exactly.
The goal is to demonstrate how a data science RAG prototype can be transformed
into an engineering-owned AWS service.

## Primary User

The primary user is a technical reviewer evaluating the take-home assessment.

The reviewer must be able to:

1. Deploy the AWS infrastructure using AWS CDK.
2. Configure a local Streamlit application.
3. Authenticate against the AWS-hosted API using a token.
4. Ask questions about the included sample knowledge base.
5. Receive a grounded answer.
6. See the retrieved sources.
7. See confidence or grounding metadata.
8. Trace the request using request IDs and CloudWatch logs.

## Core Flow

Local Streamlit client
→ authenticated AWS API
→ RAG query service
→ vector retrieval
→ Amazon Bedrock
→ structured JSON response
→ Streamlit display

## Required Capabilities

The solution must include:

- AWS CDK-defined infrastructure.
- Authenticated AWS-hosted API.
- Pre-seeded sample knowledge base documents.
- Retrieval-augmented generation.
- Amazon Bedrock for generation.
- OpenAI GPT-OSS through Amazon Bedrock.
- Source-grounded answers.
- Confidence or grounding signal.
- Structured JSON responses.
- Local Streamlit client.
- CloudWatch logging.
- Basic API and authentication testing.
- Deployment and teardown documentation.
- Lightweight evaluation with successful and weak examples.

## Explicitly Out of Scope

Do not prioritize:

- user-facing document uploads,
- complete document management,
- enterprise SSO,
- multi-agent systems,
- complex workflow orchestration,
- chat memory,
- large-scale ingestion pipelines,
- admin interfaces,
- multi-region infrastructure,
- production CI/CD,
- streaming responses,
- expensive vector databases.

These may be described as future production improvements.

## Engineering Principle

A small, complete, secure and explainable implementation is preferred over
a larger unfinished solution.

Avoid over-engineering.

## Simplicity and Scope

This is a time-boxed take-home project. Prefer the simplest implementation that
fully satisfies the documented requirements.

- Do not design for hypothetical future requirements.
- Avoid framework-level or library-level abstractions unless the current
  requirements justify them.
- Prefer native capabilities of existing libraries over custom wrappers,
  parsers, validators, or helpers.
- Introduce abstractions only when they remove real duplication or complexity
  in the current codebase.
- Prefer straightforward, readable code over highly defensive or overly generic
  implementations.
- Optimize for a clear, maintainable MVP.
- Do not sacrifice correctness or explicit project requirements for simplicity.
