"""Grounding + confidence for the RAG query workflow.

Two pure functions decide whether retrieval produced enough context to answer, and
compute a provisional confidence signal from the retrieved chunks. They operate purely
on retrieval scores: no model, no LLM-as-a-judge, no boto3, and no AWS credentials.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:  # pragma: no cover - annotations only, no runtime import
    from src.rag.retrieval import RetrievedChunk  # noqa: F401

def is_insufficient(chunks: Sequence[Any], threshold: float | None) -> bool:
    """Return whether retrieval failed to supply enough context to ground an answer.

    Args:
        chunks: The retrieved chunks; any objects exposing a ``.score`` float attribute.
        threshold: Optional minimum score. ``None`` disables sub-threshold detection.

    Returns:
        ``True`` when the retrieved context is insufficient, ``False`` otherwise.
    """
    if not chunks:
        return True
    if threshold is None:
        return False
    # Insufficient when no chunk reaches the threshold.
    return all(chunk.score < threshold for chunk in chunks)


def confidence_from(chunks: Sequence[Any], threshold: float | None) -> float:
    """Compute a provisional retrieval-grounding confidence signal in ``[0.0, 1.0]``.

    The heuristic is:

    - ``0.0`` for the insufficient case (empty results, or all sub-threshold when a
      threshold is set), reusing :func:`is_insufficient` (Req 9.3, 10.1);
    - otherwise the top (maximum) chunk score, clamped into ``[0.0, 1.0]`` via
      ``max(0.0, min(1.0, top_score))``.

    Args:
        chunks: The retrieved chunks; any objects exposing a ``.score`` float attribute.
        threshold: Optional minimum score, forwarded to :func:`is_insufficient`.

    Returns:
        A confidence value in ``[0.0, 1.0]``.
    """
    if is_insufficient(chunks, threshold):
        return 0.0
    top_score = max(chunk.score for chunk in chunks)
    return max(0.0, min(1.0, top_score))
