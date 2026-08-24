"""Grounded generation for the RAG query API (Spec 2).

Turns retrieved context plus a user question into a single grounded answer via one
Amazon Bedrock ``Converse`` call to the Generation_Model (OpenAI GPT-OSS). Generation
is deliberately separate from retrieval: this module never calls ``Retrieve`` and never
uses ``RetrieveAndGenerate`` (Req 7.2, 7.3).

The prompt instructs the model to answer ONLY from the supplied context, to not invent
facts, and to state explicitly when the context is insufficient (Req 7.1). Output is
bounded by a configured maximum token count (Req 7.6). A boto3 ``ClientError`` from the
Converse call is surfaced as a :class:`GenerationError`, distinct from a retrieval
failure and from an insufficient-context outcome (Req 7.5).

Design reference: ``.kiro/specs/rag-query-api/design.md`` ("RAG domain -- src/rag/",
``src/rag/generation.py``). Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6.

AWS facts (verified for the design; not re-verified here): GPT-OSS 20B
(``openai.gpt-oss-20b-1:0``) supports the Bedrock Converse API on the ``bedrock-runtime``
endpoint in ``us-east-1``; the Converse call is authorized by ``bedrock:InvokeModel``.

This module stays dependency-light and must NOT import ``aws_cdk``. boto3 is imported
lazily so importing this module needs no AWS credentials.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids runtime coupling to the sibling
    from src.rag.retrieval import RetrievedChunk

__all__ = ["GenerationError", "generate"]

logger = logging.getLogger("rag.generation")

# System instruction: keep the model grounded in the supplied context only. It must not
# answer from outside knowledge, must not invent missing facts, and must say so when the
# context does not support an answer (Req 7.1).
SYSTEM_INSTRUCTION = (
    "You are a knowledge base assistant. Answer the user's question using ONLY the "
    "information in the provided context. Do not use any outside or prior knowledge, "
    "and do not invent, guess, or assume facts that are not present in the context. "
    "If the context does not contain enough information to answer the question, reply "
    "explicitly that the provided context does not contain enough information to answer. "
    "When you do answer, base every statement on the context."
)


class GenerationError(Exception):
    """Raised when the Bedrock Converse generation call fails with a service error.

    Distinct from a retrieval failure (``RetrievalError``) and from an
    insufficient-context outcome, so the API layer can categorize it separately
    (Req 7.5). It never carries a token, credential, or secret.
    """


def _build_user_prompt(question: str, chunks: Sequence[Any]) -> str:
    """Build the user message: numbered context chunks followed by the question.

    Each chunk is rendered with a 1-based number, a source label (``document_id`` and
    ``location``), and its excerpt, so the model can ground its answer and the reader
    can trace it. Only ``.document_id``, ``.location``, and ``.excerpt`` are accessed on
    each chunk (Req 7.1).
    """
    blocks: list[str] = []
    for i, chunk in enumerate(chunks, start=1):
        source_label = f"{chunk.document_id} ({chunk.location})"
        blocks.append(f"[{i}] Source: {source_label}\n{chunk.excerpt}")
    context = "\n\n".join(blocks)

    return (
        "Context:\n"
        f"{context}\n\n"
        "Question:\n"
        f"{question}\n\n"
        "Answer using only the context above."
    )


def _extract_answer_text(response: Any) -> str:
    """Concatenate the text of every ``{\"text\": ...}`` block in the Converse output.

    Iterates ``response['output']['message']['content']`` defensively and keeps only
    blocks that contain a ``"text"`` key. Any ``reasoningContent`` (or other non-text)
    block is ignored so the model's chain-of-thought never leaks into the answer.
    """
    output = response.get("output") if isinstance(response, dict) else None
    message = output.get("message") if isinstance(output, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return ""

    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and "text" in block:
            text = block.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)


def generate(
    model_id: str,
    region: str,
    question: str,
    chunks: "Sequence[RetrievedChunk]",
    max_tokens: int,
    client: Any = None,
) -> str:
    """Generate a grounded answer from ``question`` and retrieved ``chunks``.

    Builds a grounded prompt (system instruction + a single user message with the
    numbered context chunks and the question) and issues one Bedrock ``Converse`` call
    to ``model_id``, bounding output with ``max_tokens`` (Req 7.1, 7.2, 7.6). Returns
    only the concatenated ``text`` blocks of the response; any ``reasoningContent`` is
    ignored (Req 7.4). ``RetrieveAndGenerate`` is not used (Req 7.3).

    :param model_id: Generation_Model id (e.g. ``openai.gpt-oss-20b-1:0``); configurable,
        never hardcoded in domain logic (Req 7.4).
    :param region: AWS region for the ``bedrock-runtime`` client when one is created lazily.
    :param question: The user's question.
    :param chunks: Retrieved context chunks; only ``.excerpt``, ``.location``, and
        ``.document_id`` are read on each.
    :param max_tokens: Maximum output tokens for the Converse ``inferenceConfig`` (Req 7.6).
    :param client: Optional pre-built boto3 ``bedrock-runtime`` client (injectable for
        tests); created lazily otherwise so importing this module needs no AWS credentials.
    :returns: The generated answer text (possibly empty if the model returns no text block).
    :raises GenerationError: if the Converse call fails with a boto3 ``ClientError``.
    """
    if client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        client = boto3.client("bedrock-runtime", region_name=region)

    user_prompt = _build_user_prompt(question, chunks)

    try:
        response = client.converse(
            modelId=model_id,
            system=[{"text": SYSTEM_INSTRUCTION}],
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            inferenceConfig={"maxTokens": max_tokens},
        )
    except Exception as exc:  # noqa: BLE001 - narrowed to ClientError below
        # Import here so the module imports without botocore installed at type-check time
        # and so the client-injection path (tests) needs no botocore either.
        from botocore.exceptions import ClientError

        if isinstance(exc, ClientError):
            # Surface as a distinct generation failure (Req 7.5). Do not include any
            # prompt content, document text, or secret material in the message.
            raise GenerationError("Bedrock Converse generation call failed.") from exc
        raise

    # Log only non-sensitive call metadata: the stop reason and token COUNTS. Never log
    # the prompt, document contents, the answer text, or any secret (Req 11.2-11.4).
    stop_reason = response.get("stopReason") if isinstance(response, dict) else None
    usage = response.get("usage") if isinstance(response, dict) else None
    logger.info(
        "Converse completed: stopReason=%s inputTokens=%s outputTokens=%s totalTokens=%s",
        stop_reason,
        (usage or {}).get("inputTokens") if isinstance(usage, dict) else None,
        (usage or {}).get("outputTokens") if isinstance(usage, dict) else None,
        (usage or {}).get("totalTokens") if isinstance(usage, dict) else None,
    )

    return _extract_answer_text(response)
