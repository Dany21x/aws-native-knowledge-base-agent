"""Unit tests for the seed script's ingestion polling and upload filtering.

These exercise :func:`scripts.seed_knowledge_base.run_ingestion` (task 7.3) and the
document-upload exclusion using stubbed AWS clients -- no deployed resources and no
real waiting (the sleep function is injected). They cover the COMPLETE, FAILED, and
timeout branches (Req 6.8, 6.9, 6.10) and confirm ``eval_questions.json`` is excluded
from upload (corpus correctness for Req 6.4/6.5).
"""

from __future__ import annotations

import pytest

from scripts import seed_knowledge_base as seed


class _FakeBedrockAgentClient:
    """Minimal stub of the boto3 ``bedrock-agent`` client for ingestion polling.

    ``get_ingestion_job`` returns each queued response in order; the last response
    is repeated if polled more times than responses were supplied.
    """

    def __init__(self, get_responses: list[dict]):
        self._get_responses = get_responses
        self._get_index = 0
        self.start_calls: list[dict] = []
        self.get_calls: list[dict] = []

    def start_ingestion_job(self, **kwargs):
        self.start_calls.append(kwargs)
        return {"ingestionJob": {"ingestionJobId": "job0000001", "status": "STARTING"}}

    def get_ingestion_job(self, **kwargs):
        self.get_calls.append(kwargs)
        idx = min(self._get_index, len(self._get_responses) - 1)
        self._get_index += 1
        return self._get_responses[idx]


def _job(status: str, **extra) -> dict:
    job = {"ingestionJobId": "job0000001", "status": status}
    job.update(extra)
    return {"ingestionJob": job}


def test_run_ingestion_completes_successfully():
    client = _FakeBedrockAgentClient(
        [
            _job("IN_PROGRESS"),
            _job(
                "COMPLETE",
                statistics={
                    "numberOfDocumentsScanned": 6,
                    "numberOfNewDocumentsIndexed": 6,
                },
            ),
        ]
    )
    sleeps: list[float] = []

    # Returns None on success (no exception).
    seed.run_ingestion(
        "kb00000001",
        "ds00000001",
        bedrock_agent_client=client,
        poll_interval_seconds=1,
        sleep=sleeps.append,
    )

    assert client.start_calls == [
        {"knowledgeBaseId": "kb00000001", "dataSourceId": "ds00000001"}
    ]
    # Polled until COMPLETE; one sleep between the two polls.
    assert len(client.get_calls) == 2
    assert sleeps == [1]


def test_run_ingestion_failed_raises_with_reason():
    client = _FakeBedrockAgentClient(
        [_job("FAILED", failureReasons=["embedding model access denied"])]
    )

    with pytest.raises(seed.IngestionError) as exc_info:
        seed.run_ingestion(
            "kb00000001",
            "ds00000001",
            bedrock_agent_client=client,
            poll_interval_seconds=1,
            sleep=lambda _s: None,
        )

    message = str(exc_info.value)
    assert "FAILED" in message
    assert "embedding model access denied" in message


def test_run_ingestion_timeout_raises_and_stops_polling():
    # Never reaches a terminal state.
    client = _FakeBedrockAgentClient([_job("IN_PROGRESS")])

    with pytest.raises(seed.IngestionError) as exc_info:
        seed.run_ingestion(
            "kb00000001",
            "ds00000001",
            bedrock_agent_client=client,
            poll_interval_seconds=30,
            timeout_seconds=60,  # small budget so the loop stops quickly
            sleep=lambda _s: None,
        )

    assert "timeout" in str(exc_info.value).lower()


def test_run_ingestion_interval_never_exceeds_30s():
    client = _FakeBedrockAgentClient([_job("IN_PROGRESS"), _job("COMPLETE")])
    sleeps: list[float] = []

    seed.run_ingestion(
        "kb00000001",
        "ds00000001",
        bedrock_agent_client=client,
        poll_interval_seconds=120,  # caller asks for too-long an interval
        sleep=sleeps.append,
    )

    # Clamped to the 30s ceiling (Req 6.7).
    assert all(s <= 30 for s in sleeps)


class _RecordingS3Client:
    def __init__(self):
        self.uploaded: list[tuple[str, str, str]] = []

    def upload_file(self, filename, bucket, key):
        self.uploaded.append((filename, bucket, key))


def test_upload_documents_excludes_eval_questions_json(tmp_path):
    (tmp_path / "policy.md").write_text("doc", encoding="utf-8")
    (tmp_path / "overview.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "notes.txt").write_text("txt", encoding="utf-8")
    # Evaluation artifact that must NOT be ingested.
    (tmp_path / "eval_questions.json").write_text("{}", encoding="utf-8")

    client = _RecordingS3Client()
    keys = seed.upload_documents("bucket-name", docs_dir=tmp_path, s3_client=client)

    assert "eval_questions.json" not in keys
    assert set(keys) == {"policy.md", "overview.pdf", "notes.txt"}


def test_upload_documents_no_documents_after_exclusion_raises(tmp_path):
    # Only a non-document artifact present -> nothing to seed.
    (tmp_path / "eval_questions.json").write_text("{}", encoding="utf-8")

    with pytest.raises(seed.NoDocumentsError):
        seed.upload_documents(
            "bucket-name", docs_dir=tmp_path, s3_client=_RecordingS3Client()
        )
