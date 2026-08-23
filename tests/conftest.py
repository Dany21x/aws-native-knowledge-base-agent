"""Shared pytest fixtures for the knowledge base foundation test suite.

Two explicitly labeled test scopes exist (Req 14.1):

- ``offline``: assertions against the synthesized CloudFormation template. Runs with
  no deployed AWS resources and no AWS credentials. This module provides its shared
  fixtures.
- ``deployed``: assertions against a deployed knowledge base. Skips (does not fail)
  when none is configured. Implemented in task 9; not set up here beyond the marker
  registered in ``pyproject.toml``.

The ``synth_template`` fixture synthesizes ``Candidate18KbFoundationStack`` exactly
once per test session with a deterministic, hermetic account/region so the template
is fully resolvable and identical across runs. It does NOT rely on
``CDK_DEFAULT_ACCOUNT`` / ``CDK_DEFAULT_REGION`` being set in the process
environment: the account and region are supplied explicitly to the stack ``env``.

Design reference: ``.kiro/specs/knowledge-base-foundation/design.md`` ("Testing
Strategy"). Requirements: 14.1, 14.2.
"""

from __future__ import annotations

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

from stacks.foundation_stack import Candidate18KbFoundationStack

# Deterministic synth environment. A fixed 12-digit account and a real region name
# make every derived resource name and ARN a concrete, reproducible string so the
# offline assertions are stable and hermetic (independent of the developer machine).
TEST_ACCOUNT = "123456789012"
TEST_REGION = "us-east-1"


@pytest.fixture(scope="session")
def synth_template() -> Template:
    """Synthesize the foundation stack once and expose its template to offline tests.

    Session-scoped so the stack is synthesized a single time and reused across the
    whole offline suite (the design says "synthesizes the stack once"). The account
    and region are injected via the stack ``env`` rather than read from the
    environment, keeping synthesis deterministic and credential-free.
    """
    app = cdk.App()
    stack = Candidate18KbFoundationStack(
        app,
        "Candidate18KbFoundationStack",
        env=cdk.Environment(account=TEST_ACCOUNT, region=TEST_REGION),
    )
    return Template.from_stack(stack)
