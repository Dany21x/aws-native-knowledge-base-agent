"""Pydantic models defining the RAG query API request/response contract.

These models are the single definition of the ``POST /query`` request and response
contract. They are consumed by the API handler (``src/api/handler.py``) for request
validation and response serialization, and by the tests for schema assertions. Keeping
the contract in one place ensures the handler and tests never drift apart.

Design reference: ``.kiro/specs/rag-query-api/design.md`` ("API request/response models").
Requirements: 5.1, 5.2, 5.4 (request validation), 8.1, 8.2, 8.3, 8.4, 8.5 (structured
response schema).

This module stays dependency-light (pydantic + stdlib only). It must NOT import
``aws_cdk``; it is packaged into the query Lambda and imported by offline tests alike,
mirroring the style of ``src/common/config.py``.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = ["QueryRequest", "Source", "ResponseMetadata", "QueryResponse"]


class QueryRequest(BaseModel):
    """The JSON body of ``POST /query`` (Req 5.1, 5.2, 5.4).

    ``question`` is a required non-blank string. ``top_k`` is an optional integer bounded
    to the inclusive range 1-10 (Req 5.2); when absent the handler applies the configured
    default. Unknown keys are rejected so a malformed request surfaces as a 400 naming the
    field rather than being silently accepted.
    """

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=10)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        """Reject a question that is empty or only whitespace (Req 5.4)."""
        if not v.strip():
            raise ValueError("question must not be blank")
        return v


class Source(BaseModel):
    """A single retrieved chunk surfaced as an answer source (Req 8.4).

    Every ``Source`` corresponds to a chunk actually returned by the Retrieve API for the
    query; the RAG service builds these from the retrieved chunks so a source can never be
    fabricated (Req 8.6, 10.4).
    """

    document_id: str  # derived from the S3 location (filename)
    location: str  # s3 uri / chunk source location
    score: float  # raw Bedrock retrieval score (not renormalized)
    excerpt: str


class ResponseMetadata(BaseModel):
    """Request-tracing and generation metadata attached to every response (Req 8.5)."""

    model: str  # generation_model_id
    retrieval_strategy: str  # "bedrock-kb-s3vectors"
    request_id: str
    latency_ms: int


class QueryResponse(BaseModel):
    """The structured ``POST /query`` success response (Req 8.1-8.5).

    ``confidence`` is a retrieval-grounding heuristic bounded to ``[0.0, 1.0]``; it is not
    a calibrated probability of answer correctness (Req 9.2, 9.5).
    """

    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    sources: list[Source]
    metadata: ResponseMetadata
