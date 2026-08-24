"""Grounding + confidence for the RAG query workflow.

Two pure functions decide whether retrieval produced enough context to answer, and
compute a provisional confidence signal from the retrieved chunks. They operate purely
on retrieval scores: no model, no LLM-as-a-judge, no boto3, and no AWS credentials.

Design reference: ``.kiro/specs/rag-query-api/design.md`` ("grounding + confidence
(src/rag/grounding.py)"). Requirements: 9.1, 9.2, 9.3, 9.4, 10.1, 10.2, 10.5.

Both functions take a sequence of retrieved chunks. They are type-hinted structurally
against any object exposing a ``.score: float`` attribute so this module does not need to
import ``src.rag.retrieval`` at runtime (that sibling module is written in parallel, and a
structural hint also avoids a circular-import concern). The concrete ``RetrievedChunk``
frozen dataclass lives in ``src/rag/retrieval.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:  # pragma: no cover - annotations only, no runtime import
    from src.rag.retrieval import RetrievedChunk  # noqa: F401

__all__ = ["is_insufficient", "confidence_from"]


def is_insufficient(chunks: Sequence[Any], threshold: float | None) -> bool:
    """Return whether retrieval failed to supply enough context to ground an answer.

    The knowledge base is treated as unable to answer the question when:

    - ``chunks`` is empty (no results were retrieved), or
    - a numeric ``threshold`` is configured and **every** chunk scores strictly below it
      (i.e. no chunk has ``score >= threshold``).

    With ``threshold=None`` (the default until real deployed scores are observed, Req
    10.2), only the empty case is treated as insufficient. Insufficient context is a
    normal, handled outcome, not an error (Req 10.5).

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

    Important caveats, documented here and in the README:

    - This formula is **PROVISIONAL and not locked** (Req 9.4). The final transformation
      (clamp vs min-max over the batch vs a scaled function) is selected only after
      observing real retrieval scores from the deployed knowledge base, and is then
      documented in the README.
    - Confidence is a **retrieval-grounding heuristic, NOT a calibrated probability** of
      answer correctness (Req 9.2, 9.5). It reflects how strongly retrieval matched the
      question, nothing more.
    - Raw Bedrock retrieval scores are **not** assumed to be normalized to ``[0, 1]``
      (Req 9.2), which is precisely why the top score is clamped before it is returned.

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
