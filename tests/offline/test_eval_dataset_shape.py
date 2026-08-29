"""Dataset-shape test for the evaluation question set (task 8.2, Req 15.6).

Validates the structure of ``sample-docs/eval_questions.json`` -- the
Evaluation_Dataset reused and extended from Spec 1 -- without any network or AWS
call. Per Req 11 / 15.6 the dataset must hold between five and ten questions in
total with at least two weak examples, each ``known`` entry must identify the
supporting document via ``expected_doc`` (Req 11.5), and each ``weak`` entry must
record why it is weak via ``reason`` (Req 11.6).

Design reference: ``.kiro/specs/streamlit-client-and-evaluation/design.md``
("Evaluation dataset shape"). Requirements: 11.2, 11.4, 11.5, 11.6, 15.6.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

# Repo root is two levels up from tests/offline/.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_EVAL_QUESTIONS_PATH = _REPO_ROOT / "sample-docs" / "eval_questions.json"


@pytest.fixture(scope="module")
def eval_dataset() -> dict:
    """Load the evaluation dataset JSON from ``sample-docs/eval_questions.json``."""
    with _EVAL_QUESTIONS_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


@pytest.mark.offline
def test_dataset_has_known_and_weak_lists(eval_dataset: dict) -> None:
    """The dataset exposes ``known`` and ``weak`` arrays (Req 11.1)."""
    assert isinstance(eval_dataset.get("known"), list)
    assert isinstance(eval_dataset.get("weak"), list)


@pytest.mark.offline
def test_total_question_count_within_bounds(eval_dataset: dict) -> None:
    """Total questions are between five and ten inclusive (Req 11.2, 15.6)."""
    total = len(eval_dataset["known"]) + len(eval_dataset["weak"])
    assert 5 <= total <= 10, f"expected 5-10 total questions, found {total}"


@pytest.mark.offline
def test_at_least_two_weak_examples(eval_dataset: dict) -> None:
    """The dataset includes at least two weak examples (Req 11.4, 15.6)."""
    assert len(eval_dataset["weak"]) >= 2


@pytest.mark.offline
def test_each_known_has_question_and_expected_doc(eval_dataset: dict) -> None:
    """Every successful example names its supporting document (Req 11.5)."""
    for entry in eval_dataset["known"]:
        assert entry.get("question", "").strip(), "known entry missing question"
        assert entry.get("expected_doc", "").strip(), "known entry missing expected_doc"


@pytest.mark.offline
def test_each_weak_has_question_and_reason(eval_dataset: dict) -> None:
    """Every weak example records why it is weak (Req 11.6)."""
    for entry in eval_dataset["weak"]:
        assert entry.get("question", "").strip(), "weak entry missing question"
        assert entry.get("reason", "").strip(), "weak entry missing reason"
