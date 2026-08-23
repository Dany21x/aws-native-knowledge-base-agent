#!/usr/bin/env python3
"""One-time retrieval verification script for the knowledge base foundation.

Resolves the Knowledge_Base id, validates the configured ``top_k`` against the
inclusive range 1-100, and queries the Bedrock Agent Runtime ``Retrieve`` operation
for the known evaluation questions. For each result it prints the retrieval score,
the source location, and a content excerpt; when a query returns zero results it
reports an INSUFFICIENT result indicating the vector index is not yet populated
rather than reporting success.

It is a CLI entry point run under an identity/role holding
``bedrock-agent-runtime:Retrieve`` on the knowledge base.

Design reference: ``.kiro/specs/knowledge-base-foundation/design.md`` ("Retrieval
verification script" and "Retrieve result shape"). Requirements: 7.1, 7.2, 7.4,
7.5, 7.6, 7.7.

This file implements tasks 8.1 and 8.2:

- 8.1: read the Knowledge_Base id from stack outputs/config/env (never hardcoded),
  read ``retrieval_top_k`` from ``FoundationConfig``, reject a ``top_k`` outside
  1-100 with an error naming the value BEFORE any query (Req 7.7), and call
  ``Retrieve`` with ``numberOfResults=top_k`` for known eval questions (Req 7.1).
- 8.2: print each result's score, source location, and content excerpt (Req 7.2,
  7.4, 7.5); if zero results are returned, report an insufficient result indicating
  the index is not yet populated rather than success (Req 7.6).

Never emit tokens, credentials, or secrets in any output (mirrors the seed script's
Req 6.11 discipline).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Mapping, Optional

# Ensure the repository root is importable when this script is run directly
# (e.g. `python scripts/verify_retrieval.py`), so `import src.*` resolves without
# requiring the caller to set PYTHONPATH. The repo root is the parent of scripts/.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.common.config import FoundationConfig  # noqa: E402  (import after sys.path bootstrap)

__all__ = [
    "TopKValidationError",
    "InsufficientResultsError",
    "validate_top_k",
    "resolve_knowledge_base_id",
    "load_known_questions",
    "retrieve",
    "verify_question",
    "main",
]

# The deployed stack name. Defined explicitly in infrastructure/app.py so
# `cdk destroy` is safe in the shared account; used here as the default source of
# stack outputs. Overridable via --stack-name or the KB_STACK_NAME env var so the
# same script works across accounts/deployments (Req 8 portability). Mirrors the
# seed script's default.
DEFAULT_STACK_NAME = "Candidate18KbFoundationStack"

# CloudFormation output key emitted by the Foundation stack (see
# infrastructure/stacks/foundation_stack.py). This is the authoritative source of
# the Knowledge_Base id; the script never hardcodes the value itself.
OUTPUT_KNOWLEDGE_BASE_ID = "KnowledgeBaseId"

# Direct environment-variable override for the Knowledge_Base id. When set (and
# non-empty) it takes precedence over the stack output, so the script can run
# against an id supplied out-of-band without a CloudFormation lookup. Mirrors the
# seed script's ENV_KNOWLEDGE_BASE_ID.
ENV_KNOWLEDGE_BASE_ID = "KB_KNOWLEDGE_BASE_ID"

# Inclusive bounds for the number of results requested from Retrieve (Req 7.1, 7.7).
TOP_K_MIN = 1
TOP_K_MAX = 100

# The evaluation question set lives in the top-level ``sample-docs/`` directory. This
# script is in ``scripts/``, a sibling of ``sample-docs/`` under the repo root, so the
# directory is resolved relative to this file rather than the current working
# directory -- the script works regardless of where it is invoked from. Mirrors the
# seed script's SAMPLE_DOCS_DIR.
SAMPLE_DOCS_DIR = Path(__file__).resolve().parent.parent / "sample-docs"
EVAL_QUESTIONS_FILE = SAMPLE_DOCS_DIR / "eval_questions.json"

# Maximum characters of a chunk's content printed as an excerpt, so long chunks
# don't flood the console. The full chunk still exists in the index; this is a
# display-only truncation.
EXCERPT_MAX_CHARS = 300

logger = logging.getLogger("verify_retrieval")


class TopKValidationError(Exception):
    """Raised when ``top_k`` falls outside the inclusive range 1-100 (Req 7.7).

    The message names the offending value so the operator can correct it. It is
    raised BEFORE any Retrieve query is issued, and never contains tokens,
    credentials, or secrets.
    """


class InsufficientResultsError(Exception):
    """Raised when a Retrieve query returns zero results (Req 7.6).

    Signals that the vector index is not yet populated (ingestion has not run or
    has not completed), so the verification must report an insufficient result
    rather than success.
    """


def validate_top_k(value: int) -> int:
    """Return ``value`` if it is within the inclusive range 1-100, else raise (Req 7.7).

    This is an explicit guard so that a ``top_k`` supplied directly to
    :func:`retrieve` is validated regardless of how it was obtained -- even though
    constructing :class:`~src.common.config.FoundationConfig` already enforces the
    same bounds on ``retrieval_top_k``. The error names the offending value and is
    raised before any query is issued.

    :param value: Requested number of results.
    :raises TopKValidationError: if ``value`` is outside ``[1, 100]``.
    """
    if not isinstance(value, int) or isinstance(value, bool):
        raise TopKValidationError(
            f"top_k must be an integer within [{TOP_K_MIN}, {TOP_K_MAX}]; "
            f"got {value!r}."
        )
    if value < TOP_K_MIN or value > TOP_K_MAX:
        raise TopKValidationError(
            f"top_k {value} is outside the allowed inclusive range "
            f"[{TOP_K_MIN}, {TOP_K_MAX}]; no query was issued."
        )
    return value


def _load_stack_outputs(
    stack_name: str,
    region: Optional[str],
    cfn_client: Optional[object] = None,
) -> dict[str, str]:
    """Return the CloudFormation outputs of ``stack_name`` as an ``{OutputKey: OutputValue}`` map.

    Uses ``describe_stacks``. A missing stack or any AWS error is treated as "no
    outputs available" and returns an empty map, so the caller falls back to the
    env-var identifier and ultimately to the missing-identifier guard rather than
    crashing with a raw traceback. Mirrors the seed script's helper.

    ``cfn_client`` is injectable for unit tests; in normal use a boto3 CloudFormation
    client is created lazily so importing this module needs no AWS credentials.
    """
    client = cfn_client
    if client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        client = boto3.client("cloudformation", region_name=region)

    try:
        response = client.describe_stacks(StackName=stack_name)
    except Exception:  # noqa: BLE001 - any lookup failure degrades to "no outputs"
        logger.warning(
            "Could not read outputs from stack '%s'; "
            "falling back to the KB_KNOWLEDGE_BASE_ID environment variable.",
            stack_name,
        )
        return {}

    stacks = response.get("Stacks") or []
    if not stacks:
        return {}

    outputs: dict[str, str] = {}
    for output in stacks[0].get("Outputs") or []:
        key = output.get("OutputKey")
        value = output.get("OutputValue")
        if key is not None and value is not None:
            outputs[key] = value
    return outputs


def _clean(value: Optional[str]) -> str:
    """Normalize a candidate identifier: ``None`` and whitespace-only become ``""``."""
    return value.strip() if value else ""


def resolve_knowledge_base_id(
    stack_name: str = DEFAULT_STACK_NAME,
    region: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    cfn_client: Optional[object] = None,
) -> str:
    """Resolve the Knowledge_Base id from env var or CloudFormation stack outputs.

    Precedence: the ``KB_KNOWLEDGE_BASE_ID`` environment variable, then the matching
    CloudFormation stack output. The value is never hardcoded. If it is missing or
    empty after resolution, a ``ValueError`` is raised naming what to supply, so the
    caller can exit non-zero before any query.

    :param stack_name: CloudFormation stack to read outputs from.
    :param region: AWS region for the CloudFormation client (falls back to SDK
        default resolution when ``None``).
    :param env: Environment mapping; defaults to ``os.environ`` (injectable for tests).
    :param cfn_client: Optional pre-built CloudFormation client (injectable for tests).
    :raises ValueError: if the Knowledge_Base id cannot be resolved.
    """
    environ = os.environ if env is None else env

    knowledge_base_id = _clean(environ.get(ENV_KNOWLEDGE_BASE_ID))
    if not knowledge_base_id:
        outputs = _load_stack_outputs(stack_name, region, cfn_client)
        knowledge_base_id = _clean(outputs.get(OUTPUT_KNOWLEDGE_BASE_ID))

    if not knowledge_base_id:
        raise ValueError(
            "Missing required identifier: Knowledge Base id. Provide it via stack "
            f"'{stack_name}' outputs or the {ENV_KNOWLEDGE_BASE_ID} environment variable."
        )
    return knowledge_base_id


def load_known_questions(
    eval_questions_file: Path = EVAL_QUESTIONS_FILE,
) -> list[str]:
    """Return the list of known-question strings from the eval question set.

    The eval file has shape ``{"known": [{"question", "expected_doc"}], "weak": [...]}``;
    only the ``known`` questions are used to verify retrieval (they have explicit
    answers in the sample documents).

    :param eval_questions_file: Path to ``eval_questions.json`` (defaults to the
        repo's ``sample-docs/eval_questions.json``).
    :raises FileNotFoundError: if the eval question file is absent.
    :raises ValueError: if the file contains no known questions.
    """
    data = json.loads(eval_questions_file.read_text(encoding="utf-8"))
    questions = [
        q["question"]
        for q in data.get("known", [])
        if isinstance(q, Mapping) and _clean(q.get("question"))
    ]
    if not questions:
        raise ValueError(
            f"No known questions found in {eval_questions_file}; nothing to verify."
        )
    return questions


def retrieve(
    knowledge_base_id: str,
    query_text: str,
    top_k: int,
    bedrock_agent_runtime_client: Optional[object] = None,
) -> list[dict[str, Any]]:
    """Query the Bedrock Agent Runtime ``Retrieve`` operation for ``query_text``.

    Validates ``top_k`` against the inclusive range 1-100 BEFORE issuing the query
    (Req 7.7), then calls ``retrieve`` with ``numberOfResults=top_k`` (Req 7.1) and
    returns the raw ``retrievalResults`` list (possibly empty).

    :param knowledge_base_id: Target Knowledge_Base id (a resolved, non-secret id).
    :param query_text: The question to retrieve context for.
    :param top_k: Maximum number of results to request; validated to ``[1, 100]``.
    :param bedrock_agent_runtime_client: Optional pre-built boto3
        ``bedrock-agent-runtime`` client (injectable for tests); created lazily
        otherwise so importing this module needs no AWS credentials.
    :returns: The ``retrievalResults`` list from the Retrieve response.
    :raises TopKValidationError: if ``top_k`` is outside ``[1, 100]``.
    """
    # Reject an out-of-bounds top_k before any query is issued (Req 7.7).
    validate_top_k(top_k)

    client = bedrock_agent_runtime_client
    if client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        client = boto3.client("bedrock-agent-runtime")

    response = client.retrieve(
        knowledgeBaseId=knowledge_base_id,
        retrievalQuery={"text": query_text},
        retrievalConfiguration={
            "vectorSearchConfiguration": {"numberOfResults": top_k}
        },
    )
    return response.get("retrievalResults") or []


def _source_location(result: Mapping[str, Any]) -> str:
    """Extract a human-readable source location from a Retrieve result, defensively.

    Prefers ``location.s3Location.uri`` (the S3 Vectors backend), falling back to the
    whole ``location`` object or a placeholder when the expected shape is absent, so
    a slightly different backend shape never crashes the printer (Req 7.2, 7.5).
    """
    location = result.get("location")
    if isinstance(location, Mapping):
        s3_location = location.get("s3Location")
        if isinstance(s3_location, Mapping) and _clean(s3_location.get("uri")):
            return s3_location["uri"]
        # Some location types (web, custom, confluence, ...) carry the uri elsewhere;
        # fall back to the raw location object rather than losing the attribution.
        return json.dumps(location, default=str)
    return "<unknown source location>"


def _excerpt(result: Mapping[str, Any]) -> str:
    """Extract and truncate a chunk's content text for display (Req 7.2, 7.5)."""
    content = result.get("content")
    text = ""
    if isinstance(content, Mapping):
        text = _clean(content.get("text"))
    if not text:
        return "<no content text>"
    if len(text) > EXCERPT_MAX_CHARS:
        return text[:EXCERPT_MAX_CHARS].rstrip() + "..."
    return text


def verify_question(
    knowledge_base_id: str,
    question: str,
    top_k: int,
    bedrock_agent_runtime_client: Optional[object] = None,
) -> list[dict[str, Any]]:
    """Retrieve for one question and print each result's score, source, and excerpt.

    Prints, per returned result, the retrieval score, the source location (e.g.
    ``location.s3Location.uri``), and a content excerpt (Req 7.2, 7.4, 7.5). If zero
    results are returned, raises :class:`InsufficientResultsError` so the caller
    reports an insufficient result indicating the index is not yet populated, rather
    than success (Req 7.6).

    :returns: The list of retrieval results (non-empty on success).
    :raises TopKValidationError: if ``top_k`` is outside ``[1, 100]``.
    :raises InsufficientResultsError: if the query returns zero results.
    """
    logger.info("Query: %s", question)
    results = retrieve(
        knowledge_base_id,
        question,
        top_k,
        bedrock_agent_runtime_client=bedrock_agent_runtime_client,
    )

    if not results:
        # Zero chunks: the index is not yet populated (ingestion has not run/completed).
        # Report an insufficient result rather than success (Req 7.6).
        raise InsufficientResultsError(
            f"INSUFFICIENT: query returned zero results for {question!r}. "
            "The vector index is not yet populated -- run the seed/ingestion step "
            "and wait for it to complete before verifying retrieval."
        )

    logger.info("Returned %d result(s):", len(results))
    for i, result in enumerate(results, start=1):
        score = result.get("score")
        logger.info(
            "  [%d] score=%s | source=%s",
            i,
            score,
            _source_location(result),
        )
        logger.info("      excerpt: %s", _excerpt(result))

    return results


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Verify knowledge base retrieval: resolve the Knowledge Base id, "
            "validate top_k, and query Retrieve for the known evaluation questions, "
            "printing each result's score, source location, and content excerpt."
        )
    )
    parser.add_argument(
        "--stack-name",
        default=os.environ.get("KB_STACK_NAME", DEFAULT_STACK_NAME),
        help=(
            "CloudFormation stack to read the Knowledge Base id from "
            f"(default: {DEFAULT_STACK_NAME}, or the KB_STACK_NAME env var)."
        ),
    )
    parser.add_argument(
        "--region",
        default=os.environ.get("CDK_DEFAULT_REGION") or os.environ.get("AWS_REGION"),
        help="AWS region for the CloudFormation lookup (default: SDK/environment resolution).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=None,
        help=(
            "Maximum number of results per query; must be within [1, 100]. "
            "Defaults to retrieval_top_k from the resolved FoundationConfig."
        ),
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point. Returns a process exit code (0 success, non-zero failure).

    Resolves the Knowledge_Base id (8.1), determines ``top_k`` from ``--top-k`` or the
    resolved ``FoundationConfig.retrieval_top_k`` and validates it before any query
    (Req 7.7), loads the known evaluation questions, then queries Retrieve and prints
    per-result score/source/excerpt for each (8.2). An out-of-bounds top_k, a missing
    Knowledge_Base id, or a zero-result (insufficient) query each map to a non-zero exit.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parse_args(argv)

    # Determine top_k: explicit --top-k wins, otherwise the resolved config default.
    if args.top_k is not None:
        top_k = args.top_k
    else:
        config = FoundationConfig.from_context()
        top_k = config.retrieval_top_k

    # Reject an out-of-bounds top_k naming the value, BEFORE any query (Req 7.7).
    try:
        validate_top_k(top_k)
    except TopKValidationError as exc:
        logger.error("%s", exc)
        return 1

    try:
        knowledge_base_id = resolve_knowledge_base_id(
            stack_name=args.stack_name,
            region=args.region,
        )
    except ValueError as exc:
        logger.error("%s", exc)
        return 1

    try:
        questions = load_known_questions()
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        logger.error("Could not load known evaluation questions: %s", exc)
        return 1

    # Only non-sensitive identifiers are logged.
    logger.info(
        "Verifying retrieval against knowledge base %s with top_k=%d over %d known question(s).",
        knowledge_base_id,
        top_k,
        len(questions),
    )

    insufficient = 0
    for question in questions:
        try:
            verify_question(knowledge_base_id, question, top_k)
        except InsufficientResultsError as exc:
            # Zero results for this question: report and keep the failing signal
            # so the overall run exits non-zero (Req 7.6).
            logger.error("%s", exc)
            insufficient += 1

    if insufficient:
        logger.error(
            "Retrieval verification failed: %d of %d known question(s) returned zero results.",
            insufficient,
            len(questions),
        )
        return 1

    logger.info(
        "Retrieval verification succeeded: all %d known question(s) returned results.",
        len(questions),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
