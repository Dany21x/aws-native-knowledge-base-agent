#!/usr/bin/env python3
"""CDK application entry point.

Step 0 spikes only. Feature stacks arrive with the first implementation spec.

`stacks/validation_stack.py` is retained as the validated blueprint for the
knowledge base stack (see docs/validation/step0-findings.md). It is intentionally
not instantiated here: it has already served its purpose and was destroyed.
"""

import os

import aws_cdk as cdk

from stacks.gpt_oss_smoke_stack import Candidate18GptOssSmokeStack

app = cdk.App()

env = cdk.Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("CDK_DEFAULT_REGION"),
)

Candidate18GptOssSmokeStack(
    app,
    "Candidate18GptOssSmokeStack",
    env=env,
    description="Step 0 spike: verify GPT-OSS invocation from a stack-created Lambda role.",
)

cdk.Tags.of(app).add("Project", "aws-native-kb-agent")
cdk.Tags.of(app).add("Environment", "dev")
cdk.Tags.of(app).add("ManagedBy", "CDK")
cdk.Tags.of(app).add("Owner", "candidate18")

app.synth()
