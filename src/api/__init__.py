"""API adapter package for the query API (Spec 2).

AWS API Gateway adapters: the query Lambda handler and the Lambda Authorizer.
This layer delegates RAG behavior to ``src/rag/`` and does not contain retrieval
implementation details. Modules use lazy boto3 clients so importing them needs no
AWS credentials.

Design reference: ``.kiro/specs/rag-query-api/design.md`` ("API adapter -- src/api/").
"""
