"""Offline-scope smoke test proving the synth fixture works (task 5.1).

This is intentionally minimal: it confirms the shared ``synth_template`` fixture
synthesizes ``Candidate18KbFoundationStack`` without error and yields a usable
CloudFormation template. The full resource-count and property assertions live in
the separate optional sub-tasks (5.2-5.7) and are not implemented here.

Requirements: 14.1 (offline scope labeling), 14.2 (assert against the synth template).
"""

from __future__ import annotations

import pytest
from aws_cdk.assertions import Template

# Every test in this module belongs to the offline scope (Req 14.1). Applied at
# module scope so the whole file is selectable with ``-m offline``.
pytestmark = pytest.mark.offline


def test_stack_synthesizes_to_a_template(synth_template: Template) -> None:
    """The fixture returns an aws_cdk.assertions.Template (synth succeeded)."""
    assert isinstance(synth_template, Template)


def test_template_contains_resources(synth_template: Template) -> None:
    """The synthesized template is non-empty, proving the stack produced resources."""
    resources = synth_template.to_json().get("Resources", {})
    assert resources, "expected the foundation stack to synthesize at least one resource"
