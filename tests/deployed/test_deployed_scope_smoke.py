"""Deployed-scope skip-guard smoke test (task 9.1).

Minimal placeholder proving the deployed scope is wired: it depends on the
``deployed_kb`` fixture, so with no deployed Knowledge_Base configured the whole
scope SKIPS (does not fail, does not error) and with one configured it confirms a
non-empty Knowledge_Base id was resolved. It exists so the deployed suite is
runnable and reports a clean SKIP in a credential-free environment; the real
deployed assertions arrive in subtasks 9.2-9.5, which reuse the same fixtures and
inherit the same skip.

Requirements: 14.1.
"""

from __future__ import annotations

from tests.deployed.conftest import DeployedKnowledgeBase


def test_deployed_kb_is_configured(deployed_kb: DeployedKnowledgeBase) -> None:
    """When reached (a KB is configured), the resolved id is present and non-empty."""
    assert deployed_kb.knowledge_base_id
