"""RAG domain package for the query API (Spec 2).

Backend-agnostic-by-convention RAG workflow pieces: retrieval, generation,
grounding/confidence, and orchestration. Modules use lazy, injectable boto3 clients
so importing them needs no AWS credentials.

Design reference: ``.kiro/specs/rag-query-api/design.md`` ("RAG domain -- src/rag/").
"""
