#!/usr/bin/env python3
"""One-time seed and ingestion script for the knowledge base foundation.

Resolves the required resource identifiers, uploads the sample documents to the
docs bucket, triggers a Bedrock ingestion job, and polls it to a terminal state.
It is a CLI entry point run under an identity/role holding ``s3:PutObject`` on the
docs bucket and ``bedrock-agent:StartIngestionJob`` on the data source.

Design reference: ``.kiro/specs/knowledge-base-foundation/design.md`` ("Seed
script"). Requirements: 6.1-6.11.

This file is built incrementally across tasks 7.1-7.3:

- 7.1 (done): identifier resolution + pre-upload guard.
- 7.2 (done): idempotent document upload.
- 7.3 (done): StartIngestionJob + polling to a terminal state.

Identifier resolution reads the Docs_Bucket name, Knowledge_Base id, and Data_Source
id from CloudFormation stack outputs (via ``describe_stacks``) or explicit config/env
-- never hardcoded -- and if any is missing/empty, reports which one and exits
non-zero BEFORE any upload (Req 6.2, 6.3). Document upload writes each file in
``sample-docs/`` to the docs bucket with a stable key equal to the filename, so
re-runs overwrite in place and leave exactly one copy per document (Req 6.4, 6.5).
Never emit tokens, credentials, or secrets in any output (Req 6.11).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional

__all__ = [
    "ResolvedIdentifiers",
    "MissingIdentifierError",
    "NoDocumentsError",
    "IngestionError",
    "resolve_identifiers",
    "upload_documents",
    "run_ingestion",
    "main",
]

# The deployed stack name. Defined explicitly in infrastructure/app.py so
# `cdk destroy` is safe in the shared account; used here as the default source of
# stack outputs. Overridable via --stack-name or the KB_STACK_NAME env var so the
# same script works across accounts/deployments (Req 8 portability).
DEFAULT_STACK_NAME = "Candidate18KbFoundationStack"

# CloudFormation output keys emitted by the Foundation stack (see
# infrastructure/stacks/foundation_stack.py). These are the authoritative source of
# the runtime identifiers; the script never hardcodes the values themselves.
OUTPUT_DOCS_BUCKET = "DocsBucketName"
OUTPUT_KNOWLEDGE_BASE_ID = "KnowledgeBaseId"
OUTPUT_DATA_SOURCE_ID = "DataSourceId"

# Direct environment-variable overrides for each identifier. When set (and
# non-empty) these take precedence over stack outputs, so the script can run
# against identifiers supplied out-of-band without a CloudFormation lookup.
ENV_DOCS_BUCKET = "KB_DOCS_BUCKET_NAME"
ENV_KNOWLEDGE_BASE_ID = "KB_KNOWLEDGE_BASE_ID"
ENV_DATA_SOURCE_ID = "KB_DATA_SOURCE_ID"

# The sample documents live in the top-level ``sample-docs/`` directory. This
# script is in ``scripts/``, a sibling of ``sample-docs/`` under the repo root,
# so the directory is resolved relative to this file rather than the current
# working directory -- the seed script works regardless of where it is invoked
# from.
SAMPLE_DOCS_DIR = Path(__file__).resolve().parent.parent / "sample-docs"

# Only these file types are business documents to ingest into the knowledge base
# corpus. Evaluation artifacts (e.g. ``eval_questions.json``) live alongside the
# documents in ``sample-docs/`` but must NOT be ingested: they are not corpus
# content and would leak evaluation questions into retrieval results.
DOCUMENT_EXTENSIONS = frozenset({".md", ".pdf", ".txt"})

# Bedrock ingestion job terminal states (see IngestionJob "status" valid values:
# STARTING | IN_PROGRESS | COMPLETE | FAILED | STOPPING | STOPPED). COMPLETE is
# success; FAILED and STOPPED are non-success terminal states.
INGESTION_STATUS_COMPLETE = "COMPLETE"
INGESTION_STATUS_FAILED = "FAILED"
INGESTION_TERMINAL_STATUSES = frozenset(
    {INGESTION_STATUS_COMPLETE, INGESTION_STATUS_FAILED, "STOPPED"}
)

# Polling defaults: interval must not exceed 30s and total polling must stop at
# 900s (Req 6.7, 6.10). Both are injectable so tests can drive the branches fast.
DEFAULT_POLL_INTERVAL_SECONDS = 30
DEFAULT_INGESTION_TIMEOUT_SECONDS = 900

logger = logging.getLogger("seed_knowledge_base")


@dataclass(frozen=True)
class ResolvedIdentifiers:
    """The three identifiers the seed script needs before any upload (Req 6.2).

    All fields are guaranteed non-empty once an instance is successfully produced
    by :func:`resolve_identifiers`.
    """

    docs_bucket_name: str
    knowledge_base_id: str
    data_source_id: str


class MissingIdentifierError(Exception):
    """Raised when a required identifier is missing or empty at startup (Req 6.3).

    The message names exactly which identifier(s) are missing. It never contains
    tokens, credentials, or secrets (Req 6.11).
    """


class NoDocumentsError(Exception):
    """Raised when the sample-docs directory is missing or contains no files.

    Upload is required by Req 6.4, so having nothing to upload is a hard error:
    the caller reports it and exits non-zero rather than silently proceeding to
    an ingestion job over an unchanged (or empty) bucket.
    """


class IngestionError(Exception):
    """Raised when the ingestion job does not complete successfully.

    Covers a failed terminal state (Req 6.9) and a polling timeout (Req 6.10).
    The message carries only the job id, status, and failure reasons -- never
    tokens, credentials, or secrets (Req 6.11) -- so the caller can report it and
    exit non-zero.
    """


def _load_stack_outputs(
    stack_name: str,
    region: Optional[str],
    cfn_client: Optional[object] = None,
) -> dict[str, str]:
    """Return the CloudFormation outputs of ``stack_name`` as an ``{OutputKey: OutputValue}`` map.

    Uses ``describe_stacks`` (Req 6.2). A missing stack or any AWS error is treated
    as "no outputs available" and returns an empty map, so the caller falls back to
    env-var identifiers and ultimately to the missing-identifier guard (Req 6.3)
    rather than crashing with a raw traceback.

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
            "falling back to environment-variable identifiers.",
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


def resolve_identifiers(
    stack_name: str = DEFAULT_STACK_NAME,
    region: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    cfn_client: Optional[object] = None,
) -> ResolvedIdentifiers:
    """Resolve the docs bucket, knowledge base id, and data source id (Req 6.2, 6.3).

    Precedence for each identifier: explicit environment variable, then the matching
    CloudFormation stack output. Values are never hardcoded. If any identifier is
    missing or empty after this resolution, a :class:`MissingIdentifierError` is
    raised naming exactly which one(s), so the caller can exit non-zero before any
    upload (Req 6.3).

    :param stack_name: CloudFormation stack to read outputs from.
    :param region: AWS region for the CloudFormation client (falls back to the SDK
        default resolution when ``None``).
    :param env: Environment mapping; defaults to ``os.environ`` (injectable for tests).
    :param cfn_client: Optional pre-built CloudFormation client (injectable for tests).
    :raises MissingIdentifierError: if any required identifier is missing/empty.
    """
    environ = os.environ if env is None else env

    outputs = _load_stack_outputs(stack_name, region, cfn_client)

    docs_bucket = _clean(environ.get(ENV_DOCS_BUCKET)) or _clean(
        outputs.get(OUTPUT_DOCS_BUCKET)
    )
    knowledge_base_id = _clean(environ.get(ENV_KNOWLEDGE_BASE_ID)) or _clean(
        outputs.get(OUTPUT_KNOWLEDGE_BASE_ID)
    )
    data_source_id = _clean(environ.get(ENV_DATA_SOURCE_ID)) or _clean(
        outputs.get(OUTPUT_DATA_SOURCE_ID)
    )

    # Report every missing identifier by its human name, not the raw resolved value,
    # so nothing sensitive is echoed (Req 6.11) and the operator sees exactly what to
    # supply (Req 6.3).
    missing = [
        name
        for name, value in (
            ("Docs bucket name", docs_bucket),
            ("Knowledge Base id", knowledge_base_id),
            ("Data Source id", data_source_id),
        )
        if not value
    ]
    if missing:
        raise MissingIdentifierError(
            "Missing required identifier(s): "
            + ", ".join(missing)
            + f". Provide them via stack '{stack_name}' outputs "
            "or the KB_DOCS_BUCKET_NAME / KB_KNOWLEDGE_BASE_ID / KB_DATA_SOURCE_ID "
            "environment variables."
        )

    return ResolvedIdentifiers(
        docs_bucket_name=docs_bucket,
        knowledge_base_id=knowledge_base_id,
        data_source_id=data_source_id,
    )


def upload_documents(
    docs_bucket_name: str,
    docs_dir: Path = SAMPLE_DOCS_DIR,
    s3_client: Optional[object] = None,
) -> list[str]:
    """Upload the business documents in ``docs_dir`` to ``docs_bucket_name`` (Req 6.4, 6.5).

    Each object key equals the source filename, so the key is stable across runs.
    S3 ``PutObject`` with the same key overwrites in place, which makes the upload
    idempotent: re-running with unchanged documents yields exactly one stored copy
    per document rather than duplicates (Req 6.5). Keys never include timestamps or
    hashes, which would create a new object every run.

    Only regular files at the top level of ``docs_dir`` are uploaded; nested
    directories are not walked (the sample set is flat by design). Only actual
    document files are uploaded -- those whose extension is in
    :data:`DOCUMENT_EXTENSIONS` (``.md``, ``.pdf``, ``.txt``). Non-document
    artifacts such as ``eval_questions.json`` are excluded so evaluation questions
    are never ingested into the retrieval corpus.

    :param docs_bucket_name: Target S3 bucket (a resolved, non-secret identifier).
    :param docs_dir: Directory holding the sample documents (defaults to the
        repo's ``sample-docs/``).
    :param s3_client: Optional pre-built boto3 S3 client (injectable for tests);
        created lazily otherwise so importing this module needs no AWS credentials.
    :returns: The list of object keys uploaded, in upload order.
    :raises NoDocumentsError: if ``docs_dir`` is missing or has no files to upload.
    """
    if not docs_dir.is_dir():
        raise NoDocumentsError(
            f"Sample documents directory not found: {docs_dir}. "
            "Upload is required (Req 6.4); nothing to seed."
        )

    files = sorted(
        path
        for path in docs_dir.iterdir()
        if path.is_file() and path.suffix.lower() in DOCUMENT_EXTENSIONS
    )
    if not files:
        raise NoDocumentsError(
            f"No documents found in {docs_dir}. "
            "Upload is required (Req 6.4); nothing to seed."
        )

    client = s3_client
    if client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        client = boto3.client("s3")

    uploaded_keys: list[str] = []
    for path in files:
        # Stable key = filename, so re-runs overwrite the same object (Req 6.5).
        key = path.name
        # Only non-sensitive info (filename, key, bucket) is logged (Req 6.11).
        logger.info("Uploading %s -> s3://%s/%s", path.name, docs_bucket_name, key)
        client.upload_file(str(path), docs_bucket_name, key)
        uploaded_keys.append(key)

    logger.info(
        "Uploaded %d document(s) to bucket %s.",
        len(uploaded_keys),
        docs_bucket_name,
    )
    return uploaded_keys


def _format_statistics(statistics: Mapping[str, object]) -> str:
    """Render the ingested-document counts from a job ``statistics`` map (Req 6.8).

    Reads the IngestionJobStatistics fields defensively -- any subset may be
    present -- and returns a compact human summary of the counts that are
    available. Only counts are read; nothing sensitive is involved (Req 6.11).
    """
    # Field names per the Bedrock IngestionJobStatistics data type. Read only the
    # ones useful for a seed summary; all are optional in the response.
    fields = (
        ("scanned", "numberOfDocumentsScanned"),
        ("new indexed", "numberOfNewDocumentsIndexed"),
        ("modified indexed", "numberOfModifiedDocumentsIndexed"),
        ("deleted", "numberOfDocumentsDeleted"),
        ("failed", "numberOfDocumentsFailed"),
    )
    parts = [
        f"{label}={statistics[key]}"
        for label, key in fields
        if statistics.get(key) is not None
    ]
    return ", ".join(parts) if parts else "no document statistics reported"


def run_ingestion(
    knowledge_base_id: str,
    data_source_id: str,
    bedrock_agent_client: Optional[object] = None,
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
    timeout_seconds: int = DEFAULT_INGESTION_TIMEOUT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Start a Bedrock ingestion job and poll it to a terminal state (Req 6.6-6.11).

    Starts an ingestion job for ``data_source_id`` on ``knowledge_base_id`` via
    ``StartIngestionJob`` (Req 6.6), then polls ``GetIngestionJob`` at an interval
    of at most ``poll_interval_seconds`` (<= 30s, Req 6.7), reporting the status on
    each poll. Terminal handling:

    - ``COMPLETE``: report completion and the ingested-document counts from the job
      ``statistics`` where available (Req 6.8), then return.
    - ``FAILED`` (or any other non-``COMPLETE`` terminal status such as ``STOPPED``):
      raise :class:`IngestionError` carrying the reported ``failureReasons`` (Req 6.9).
    - No terminal state within ``timeout_seconds`` (900s): stop polling and raise
      :class:`IngestionError` reporting the timeout (Req 6.10).

    Only ids, status, counts, and failure reasons are logged -- never tokens,
    credentials, or secrets (Req 6.11).

    :param knowledge_base_id: Target Knowledge_Base id (a resolved, non-secret id).
    :param data_source_id: Target Data_Source id (a resolved, non-secret id).
    :param bedrock_agent_client: Optional pre-built boto3 ``bedrock-agent`` client
        (injectable for tests); created lazily otherwise so importing this module
        needs no AWS credentials.
    :param poll_interval_seconds: Seconds between polls; must not exceed 30 (Req 6.7).
    :param timeout_seconds: Maximum total polling time before giving up (Req 6.10).
    :param sleep: Sleep function between polls (injectable so tests need not wait).
    :raises IngestionError: on a non-success terminal state or a polling timeout.
    """
    # Clamp the interval so it can never exceed the 30s ceiling (Req 6.7), even if a
    # caller passes a larger value.
    interval = min(poll_interval_seconds, DEFAULT_POLL_INTERVAL_SECONDS)

    client = bedrock_agent_client
    if client is None:
        import boto3  # imported lazily so import-time has no AWS dependency

        client = boto3.client("bedrock-agent")

    start_response = client.start_ingestion_job(
        knowledgeBaseId=knowledge_base_id,
        dataSourceId=data_source_id,
    )
    job = start_response.get("ingestionJob") or {}
    ingestion_job_id = job.get("ingestionJobId")
    logger.info(
        "Started ingestion job %s (knowledge base %s, data source %s); status=%s.",
        ingestion_job_id,
        knowledge_base_id,
        data_source_id,
        job.get("status"),
    )

    # Monotonic clock so the 900s budget is unaffected by wall-clock changes.
    deadline = time.monotonic() + timeout_seconds
    while True:
        get_response = client.get_ingestion_job(
            knowledgeBaseId=knowledge_base_id,
            dataSourceId=data_source_id,
            ingestionJobId=ingestion_job_id,
        )
        job = get_response.get("ingestionJob") or {}
        status = job.get("status")
        logger.info("Ingestion job %s status: %s", ingestion_job_id, status)

        if status == INGESTION_STATUS_COMPLETE:
            statistics = job.get("statistics") or {}
            logger.info(
                "Ingestion job %s completed successfully (%s).",
                ingestion_job_id,
                _format_statistics(statistics),
            )
            return

        if status in INGESTION_TERMINAL_STATUSES:
            # FAILED or STOPPED: report the reasons and signal a non-zero exit.
            reasons = job.get("failureReasons") or []
            reason_text = "; ".join(str(r) for r in reasons) or "no reason reported"
            raise IngestionError(
                f"Ingestion job {ingestion_job_id} ended in non-success state "
                f"'{status}': {reason_text}"
            )

        # Not terminal yet: stop if the polling budget is exhausted (Req 6.10),
        # otherwise wait one interval and poll again (Req 6.7).
        if time.monotonic() + interval >= deadline:
            raise IngestionError(
                f"Ingestion job {ingestion_job_id} did not reach a terminal state "
                f"within {timeout_seconds} seconds; stopping and reporting a timeout."
            )
        sleep(interval)


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Seed the knowledge base: resolve identifiers, upload the sample "
            "documents to the docs bucket, then trigger and poll a Bedrock "
            "ingestion job to a terminal state."
        )
    )
    parser.add_argument(
        "--stack-name",
        default=os.environ.get("KB_STACK_NAME", DEFAULT_STACK_NAME),
        help=(
            "CloudFormation stack to read identifiers from "
            f"(default: {DEFAULT_STACK_NAME}, or the KB_STACK_NAME env var)."
        ),
    )
    parser.add_argument(
        "--region",
        default=os.environ.get("CDK_DEFAULT_REGION") or os.environ.get("AWS_REGION"),
        help="AWS region for the CloudFormation lookup (default: SDK/environment resolution).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point. Returns a process exit code (0 success, non-zero failure).

    Resolves identifiers and enforces the pre-upload guard (7.1), uploads the
    sample documents idempotently (7.2), then triggers and polls a Bedrock
    ingestion job to a terminal state (7.3). A missing identifier, nothing to
    upload, or an ingestion failure/timeout each map to a non-zero exit.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parse_args(argv)

    try:
        identifiers = resolve_identifiers(
            stack_name=args.stack_name,
            region=args.region,
        )
    except MissingIdentifierError as exc:
        # Guard failure: report which identifier is missing and exit non-zero
        # BEFORE any upload (Req 6.3). No secrets are in this message (Req 6.11).
        logger.error("%s", exc)
        return 1

    # Only non-sensitive identifiers are logged (Req 6.11).
    logger.info(
        "Resolved identifiers -> docs bucket: %s | knowledge base: %s | data source: %s",
        identifiers.docs_bucket_name,
        identifiers.knowledge_base_id,
        identifiers.data_source_id,
    )

    # Upload the sample documents to the docs bucket with stable per-file keys, so
    # re-runs overwrite in place and leave exactly one copy per document (Req 6.4, 6.5).
    try:
        upload_documents(identifiers.docs_bucket_name)
    except NoDocumentsError as exc:
        # Upload is required (Req 6.4); nothing to seed means a hard, non-zero exit
        # before ingestion. No secrets are in this message (Req 6.11).
        logger.error("%s", exc)
        return 1

    # Trigger the Bedrock ingestion job and poll it to a terminal state. Success
    # returns; a failed terminal state or a timeout raises IngestionError, which
    # maps to a non-zero exit (Req 6.6-6.10). No secrets are logged (Req 6.11).
    try:
        run_ingestion(
            identifiers.knowledge_base_id,
            identifiers.data_source_id,
        )
    except IngestionError as exc:
        logger.error("%s", exc)
        return 1

    logger.info("Seed complete: documents uploaded and ingestion finished.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
