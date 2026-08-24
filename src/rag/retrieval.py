"""Knowledge_Base retrieval for the RAG domain (``src/rag/``).

Implements the retrieval step of the Spec 2 query workflow: call the Bedrock
Agent Runtime ``Retrieve`` operation against the Knowledge_Base and normalize
each result into a backend-agnostic :class:`RetrievedChunk`. The API layer
delegates here and never calls ``Retrieve`` itself (design "RAG domain —
src/rag/"; Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 6.6).

Key properties:

- The call shape matches the one proven in ``scripts/verify_retrieval.py``
  (``retrievalConfiguration.vectorSearchConfiguration.numberOfResults``), and the
  defensive S3-location parsing mirrors that script's ``_source_location``.
- The boto3 client is lazy and injectable: importing this module needs no AWS
  credentials, and unit tests can pass a stubbed client.
- A boto3 ``ClientError`` from the retrieve call is wrapped as a
  :class:`RetrievalError`, a retrieval-failure condition kept distinct from the
  insufficient-context case (which is a valid empty list, handled elsewhere).

This module must not import ``aws_cdk``; it stays dependency-light (lazy boto3,
stdlib, dataclasses).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

__all__ = [
    "RetrievedChunk",
    "RetrievalError",
    "retrieve",
]


class RetrievalError(Exception):
    """Raised when the Bedrock ``Retrieve`` call fails with a service error (Req 6.5).

    This is a retrieval-failure condition, deliberately distinct from an
    insufficient-context outcome: an empty result set is a valid return (an empty
    list), whereas a ``ClientError`` from the API is surfaced as this exception.
    """


@dataclass(frozen=True)
class RetrievedChunk:
    """A single normalized retrieval result (design "Internal retrieval model").

    Maps 1:1 to the public ``Source`` model so the service can build a source
    only from an actually-retrieved chunk (Req 6.4).

    :param document_id: Identifier derived from the source location's filename
        (e.g. ``"refund-billing-policy.md"``), best-effort when the location is
        not an S3 URI.
    :param location: Source location, typically the ``location.s3Location.uri``.
    :param score: Raw Bedrock retrieval score, not renormalized.
    :param excerpt: The chunk's content text (``content.text``).
    :param metadata: Backend metadata passed through unchanged.
    """

    document_id: str
    location: str
    score: float
    excerpt: str
    metadata: dict = field(default_factory=dict)


def _clean(value: Optional[str]) -> str:
    """Normalize a candidate string: ``None`` and whitespace-only become ``""``."""
    return value.strip() if value else ""


def _source_location(result: Mapping[str, Any]) -> str:
    """Extract a source location from a Retrieve result, defensively.

    Prefers ``location.s3Location.uri`` (the S3 Vectors backend), falling back to
    the whole ``location`` object or a placeholder when the expected shape is
    absent, so a slightly different backend shape never crashes normalization.
    Mirrors ``scripts/verify_retrieval.py._source_location``.
    """
    location = result.get("location")
    if isinstance(location, Mapping):
        s3_location = location.get("s3Location")
        if isinstance(s3_location, Mapping) and _clean(s3_location.get("uri")):
            return s3_location["uri"]
        # Some location types (web, custom, confluence, ...) carry the uri
        # elsewhere; fall back to a stable string form rather than losing the
        # attribution entirely.
        return str(location)
    return "<unknown source location>"


def _excerpt(result: Mapping[str, Any]) -> str:
    """Extract the chunk content text, with an empty-string fallback (Req 6.4)."""
    content = result.get("content")
    if isinstance(content, Mapping):
        return _clean(content.get("text"))
    return ""


def _score(result: Mapping[str, Any]) -> float:
    """Coerce the retrieval score to float, defaulting to ``0.0`` when absent."""
    raw = result.get("score")
    if raw is None:
        return 0.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def _document_id(location: str) -> str:
    """Derive a document identifier from a source location.

    For an S3 URI (``s3://bucket/key``) or any URL-like location, this is the
    basename of the path with any query/fragment stripped. When the location is
    not URI-like, the location string itself is used as a best-effort id.
    """
    parsed = urlparse(location)
    # ``path`` already excludes query/fragment; for s3 URIs the key is the path.
    path = parsed.path if parsed.scheme else location
    basename = path.rstrip("/").rsplit("/", 1)[-1]
    return basename or location


def retrieve(
    kb_id: str,
    question: str,
    top_k: int,
    client: Optional[object] = None,
) -> list[RetrievedChunk]:
    """Retrieve context chunks for ``question`` from the Knowledge_Base (Req 6.1).

    Calls the Bedrock Agent Runtime ``Retrieve`` operation with the exact call
    shape proven in ``scripts/verify_retrieval.py`` and normalizes each result
    into a :class:`RetrievedChunk`. An empty result set is returned as an empty
    list (a valid outcome; insufficiency is handled by the caller), while a boto3
    ``ClientError`` is wrapped as a :class:`RetrievalError`.

    :param kb_id: Target Knowledge_Base id (resolved from configuration; Req 6.3).
    :param question: The user's question to retrieve context for.
    :param top_k: Effective number of results to request (``numberOfResults``).
    :param client: Optional pre-built boto3 ``bedrock-agent-runtime`` client
        (injectable for tests); created lazily otherwise so importing this module
        needs no AWS credentials.
    :returns: The normalized retrieval results, possibly empty.
    :raises RetrievalError: if the ``Retrieve`` call fails with a service error.
    """
    if client is None:
        import boto3  # imported lazily so import-time has no AWS dependency
        from botocore.exceptions import ClientError  # noqa: F401 (referenced below)

        client = boto3.client("bedrock-agent-runtime")

    # Import ClientError for the except clause regardless of how the client was
    # supplied, so an injected client's errors are wrapped too. botocore is a
    # boto3 dependency; the import is local to keep module import AWS-free.
    from botocore.exceptions import ClientError

    try:
        response = client.retrieve(
            knowledgeBaseId=kb_id,
            retrievalQuery={"text": question},
            retrievalConfiguration={
                "vectorSearchConfiguration": {"numberOfResults": top_k}
            },
        )
    except ClientError as exc:
        # A service error is a retrieval failure, distinct from insufficiency.
        raise RetrievalError(
            f"Bedrock Retrieve failed for knowledge base {kb_id}."
        ) from exc

    results = response.get("retrievalResults") or []

    chunks: list[RetrievedChunk] = []
    for result in results:
        if not isinstance(result, Mapping):
            continue
        location = _source_location(result)
        metadata = result.get("metadata")
        chunks.append(
            RetrievedChunk(
                document_id=_document_id(location),
                location=location,
                score=_score(result),
                excerpt=_excerpt(result),
                metadata=metadata if isinstance(metadata, dict) else {},
            )
        )
    return chunks
