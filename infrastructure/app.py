#!/usr/bin/env python3
"""CDK application entry point.

Instantiates the knowledge base Foundation stack (Spec 1). The stack is given an
explicit, stable name so ``cdk destroy`` targets only this stack in the shared
account, and account/region are derived from ``CDK_DEFAULT_ACCOUNT`` /
``CDK_DEFAULT_REGION`` so the same source deploys to any account by changing
configuration only.

The Step 0 spike stacks (``stacks/validation_stack.py``,
``stacks/gpt_oss_smoke_stack.py``) were validated and destroyed; they are
retained as blueprints only and are intentionally not instantiated here so
``cdk synth`` and the offline test suite operate on the foundation template
cleanly.
"""

import os
import sys

import aws_cdk as cdk

# The Foundation stack imports the shared ``src`` package (config + constants).
# cdk runs ``python app.py`` from ``infrastructure/`` (see cdk.json), so the repo
# root must be on the import path for ``import src.*`` to resolve at synth time.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stacks.foundation_stack import Candidate18KbFoundationStack  # noqa: E402

from src.common.constants import PROJECT_TAGS  # noqa: E402

app = cdk.App()

# Account/region come from the CDK environment, never hardcoded (Req 9.5, 12.1).
env = cdk.Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("CDK_DEFAULT_REGION"),
)

# Explicit stack name so `cdk destroy Candidate18KbFoundationStack` affects only
# this stack and leaves unrelated pre-existing stacks untouched (Req 10.1, 12.3).
Candidate18KbFoundationStack(
    app,
    "Candidate18KbFoundationStack",
    env=env,
    description="Spec 1: S3 Vectors backed Bedrock knowledge base foundation.",
)

# Project tags applied at the app scope so every taggable resource inherits them.
# Values come from the shared constants so they are defined once (Req 9.1-9.4).
for tag_key, tag_value in PROJECT_TAGS.items():
    cdk.Tags.of(app).add(tag_key, tag_value)

app.synth()
