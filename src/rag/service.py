"""RAG query orchestration for the query API (Spec 2).

Ties the RAG domain together: retrieve context from the Knowledge_Base, decide whether
that context is sufficient, generate a grounded answer when it is, and assemble the
structured :class:`~src.common.api_models.QueryResponse`. The API handler
(``src/api/handler.py``) delegates the whole query workflow here and stays free of
retrieval/generation details (design "src/rag/service.py -- orchestration"; Requirements
6.1, 7.1, 8.4, 8.6, 9.1, 10.1, 10.3, 10.4).

Workflow:

1. Retrieve chunks for the question (:func:`src.rag.retrieval.retrieve`).
2. If the context is insufficient (empty results, or -- when a relevance threshold is
   configured -- all sub-threshold), return an explicit insufficient-context response with
   ``confidence=0.0`` and WITHOUT calling Converse (Req 10.1). This response is
   HTTP-200-shaped; the handler maps it to 200 (Req 10.3).
3. Otherwise generate a grounded answer, compute the provisional confidence, and return it.

CRITICAL invariant (Req 8.6, 10.4): every ``Source`` is built by mapping fields from the
retrieved ``chunks`` list, in BOTH the insufficient and sufficient paths, so a source can
only exist if its chunk was actually retrieved -- fabrication is structurally impossible.
See :func:`_sources_from`.

Failure isolation: retrieval and generation failures (:class:`RetrievalError` /
:class:`GenerationError`) are NOT caught here -- they propagate to the handler, which maps
them to a safe HTTP 502. This service only distinguishes the insufficient-context path
(returns a valid response) from the failure paths (propagate).

This module stays dependency-light and must NOT import ``aws_cdk``. It creates no boto3
clients itself: it passes ``client=None`` down so the sibling retrieval/generation modules
create their own lazily, which keeps module import free of any AWS dependency.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional, Sequence

from src.common.api_models import QueryResponse, ResponseMetadata, Source
from src.common.config import QueryConfig
from src.rag.generation import generate
from src.rag.grounding import confidence_from, is_insufficient
from src.rag.retrieval import RetrievedChunk, retrieve

__all__ = ["RagClients", "answer_query"]

# The retrieval-strategy label surfaced in response metadata (design "Data Models"). It
# names the backend actually used: Bedrock Knowledge Bases over S3 Vectors.
RETRIEVAL_STRATEGY = "bedrock-kb-s3vectors"

# Answer text for the insufficient-context outcome. Explicitly states the knowledge base
# does not contain enough information to answer, rather than guessing (Req 10.3).
INSUFFICIENT_CONTEXT_ANSWER = (
    "The knowledge base does not contain enough information to answer this question."
)


@dataclass(frozen=True)
class RagClients:
    """Optional boto3 client injection for :func:`answer_query` (test seam).

    A small immutable holder so tests can inject stubbed boto3 clients without any AWS
    credentials. ``retrieval`` is passed to :func:`src.rag.retrieval.retrieve` and
    ``generation`` to :func:`src.rag.generation.generate`. Either may be ``None``, in
    which case the corresponding sibling module creates its own client lazily.

    In production the handler passes ``clients=None`` and both clients are created lazily
    downstream; this class exists purely to make the two calls injectable for unit tests.
    """

    retrieval: Optional[object] = None
    generation: Optional[object] = None


def _sources_from(chunks: Sequence[RetrievedChunk]) -> list[Source]:
    """Map retrieved chunks 1:1 to public :class:`Source` objects.

    Used by BOTH the insufficient and sufficient return paths so that every source
    corresponds to an actually-retrieved chunk and fabrication is structurally impossible
    (Req 8.6, 10.4). When ``chunks`` is empty the result is an empty list.
    """
    return [
        Source(
            document_id=chunk.document_id,
            location=chunk.location,
            score=chunk.score,
            excerpt=chunk.excerpt,
        )
        for chunk in chunks
    ]


def _latency_ms(start: float) -> int:
    """Elapsed milliseconds since ``start`` (a ``time.perf_counter()`` reading)."""
    return int(round((time.perf_counter() - start) * 1000))


def answer_query(
    cfg: QueryConfig,
    question: str,
    top_k: int,
    request_id: str,
    clients: Optional[RagClients] = None,
) -> QueryResponse:
    """Run the RAG query workflow and return a structured :class:`QueryResponse`.

    Retrieves context for ``question``; if the context is insufficient, returns an
    explicit insufficient-context response (``confidence=0.0``, sources from the retrieved
    chunks only) WITHOUT calling Converse (Req 10.1, 10.3, 10.4). Otherwise generates a
    grounded answer, computes the provisional confidence, and returns the response
    (Req 7.1, 8.4). Every ``Source`` is built from the same retrieved ``chunks`` list in
    both paths (Req 8.6, 10.4).

    :param cfg: Validated query configuration (region, KB id, model id, tunables).
    :param question: The user's question (already validated by the handler).
    :param top_k: Effective number of chunks to retrieve (resolved by the handler).
    :param request_id: Request identifier for response metadata / tracing (Req 12.1).
    :param clients: Optional :class:`RagClients` injecting boto3 clients for tests. When
        ``None``, ``client=None`` is passed to retrieve/generate so they create their own
        lazily; this is the production path.
    :returns: A :class:`QueryResponse` (HTTP-200-shaped for both the answered and the
        insufficient-context outcomes).
    :raises RetrievalError: propagated from :func:`retrieve` on a retrieval service error.
    :raises GenerationError: propagated from :func:`generate` on a generation service error.
    """
    start = time.perf_counter()

    retrieval_client = clients.retrieval if clients is not None else None
    generation_client = clients.generation if clients is not None else None

    chunks = retrieve(
        cfg.knowledge_base_id,
        question,
        top_k,
        client=retrieval_client,
    )

    if is_insufficient(chunks, cfg.relevance_threshold):
        # Insufficient context: never call Converse (Req 10.1). Sources come only from the
        # (possibly empty) retrieved chunks -- never fabricated (Req 10.4).
        return QueryResponse(
            answer=INSUFFICIENT_CONTEXT_ANSWER,
            confidence=0.0,
            sources=_sources_from(chunks),
            metadata=ResponseMetadata(
                model=cfg.generation_model_id,
                retrieval_strategy=RETRIEVAL_STRATEGY,
                request_id=request_id,
                latency_ms=_latency_ms(start),
            ),
        )

    # Sufficient context: generate a grounded answer from the retrieved chunks.
    answer = generate(
        cfg.generation_model_id,
        cfg.region,
        question,
        chunks,
        cfg.max_output_tokens,
        client=generation_client,
    )
    confidence = confidence_from(chunks, cfg.relevance_threshold)

    return QueryResponse(
        answer=answer,
        confidence=confidence,
        sources=_sources_from(chunks),
        metadata=ResponseMetadata(
            model=cfg.generation_model_id,
            retrieval_strategy=RETRIEVAL_STRATEGY,
            request_id=request_id,
            latency_ms=_latency_ms(start),
        ),
    )
