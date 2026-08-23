"""Minimal GPT-OSS Lambda smoke test stack (Step 0 spike).

Purpose: determine whether GPT-OSS can be invoked from a stack-created Lambda
execution role, given that the developer identity `candidate18` reports
`authorizationStatus: NOT_AUTHORIZED`. See ADR 0002.

Deliberately out of scope: API Gateway, authentication, retrieval, Streamlit.
The Lambda has no packaged dependencies; boto3 ships with the Lambda runtime.
"""

import json

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

PREFIX = "candidate18"
MODEL_ID = "openai.gpt-oss-20b-1:0"
EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
FUNCTION_NAME = f"{PREFIX}-gpt-oss-smoke"

# Diagnostic probes only. Not part of the solution; steering mandates GPT-OSS.
DIAGNOSTIC_MODEL_IDS = [
    "amazon.nova-micro-v1:0",
    "anthropic.claude-3-haiku-20240307-v1:0",
]

HANDLER_CODE = '''
import json
import os
import time

import boto3

MODEL_ID = os.environ["MODEL_ID"]
EMBEDDING_MODEL_ID = os.environ["EMBEDDING_MODEL_ID"]

PROMPT = (
    "Context: Enterprise refunds must be requested within 30 days of the "
    "invoice date.\\n\\nQuestion: What is the enterprise refund window?"
)


def attempt(name, fn):
    started = time.perf_counter()
    try:
        value = fn()
        return {
            "check": name,
            "ok": True,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "detail": value,
        }
    except Exception as exc:  # noqa: BLE001 - spike wants the exact failure surfaced
        return {
            "check": name,
            "ok": False,
            "error_type": type(exc).__name__,
            "error": str(exc)[:400],
        }


def handler(event, context):
    client = boto3.client("bedrock-runtime")

    def converse_gpt_oss():
        r = client.converse(
            modelId=MODEL_ID,
            messages=[{"role": "user", "content": [{"text": PROMPT}]}],
            inferenceConfig={"maxTokens": 64, "temperature": 0.0},
        )
        text = "".join(b.get("text", "") for b in r["output"]["message"]["content"])
        return {"usage": r["usage"], "answer": text.strip()[:200]}

    def invoke_gpt_oss():
        r = client.invoke_model(
            modelId=MODEL_ID,
            body=json.dumps({"messages": [{"role": "user", "content": PROMPT}], "max_tokens": 64}),
        )
        return {"raw": json.loads(r["body"].read())}

    def invoke_titan_embedding():
        r = client.invoke_model(
            modelId=EMBEDDING_MODEL_ID,
            body=json.dumps({"inputText": "refund policy"}),
        )
        payload = json.loads(r["body"].read())
        return {"dimensions": len(payload.get("embedding", []))}

    def converse_probe(model_id):
        def run():
            r = client.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": "Say ready."}]}],
                inferenceConfig={"maxTokens": 8, "temperature": 0.0},
            )
            return {"usage": r["usage"]}

        return run

    results = [
        attempt("converse:gpt-oss-20b", converse_gpt_oss),
        attempt("invoke_model:gpt-oss-20b", invoke_gpt_oss),
        attempt("invoke_model:titan-embed-v2", invoke_titan_embedding),
    ]

    # Diagnostic only: establish whether ANY Bedrock model is invokable in this
    # account. These models are not part of the solution; steering mandates GPT-OSS.
    for probe_model in json.loads(os.environ.get("DIAGNOSTIC_MODEL_IDS", "[]")):
        results.append(attempt(f"converse:{probe_model}", converse_probe(probe_model)))

    out = {
        "boto3_version": boto3.__version__,
        "request_id": context.aws_request_id,
        "results": results,
    }
    print(json.dumps(out))
    return out
'''


class Candidate18GptOssSmokeStack(Stack):
    """One Lambda, one execution role, one log group."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        model_arn = f"arn:aws:bedrock:{self.region}::foundation-model/{MODEL_ID}"
        embedding_model_arn = (
            f"arn:aws:bedrock:{self.region}::foundation-model/{EMBEDDING_MODEL_ID}"
        )

        log_group = logs.LogGroup(
            self,
            "SmokeLogGroup",
            log_group_name=f"/aws/lambda/{FUNCTION_NAME}",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )

        execution_role = iam.Role(
            self,
            "SmokeExecutionRole",
            description=f"{PREFIX} GPT-OSS smoke test Lambda execution role",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        execution_role.add_to_policy(
            iam.PolicyStatement(
                sid="WriteOwnLogs",
                actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[log_group.log_group_arn, f"{log_group.log_group_arn}:*"],
            )
        )
        execution_role.add_to_policy(
            iam.PolicyStatement(
                sid="InvokeGptOssAndEmbeddings",
                actions=["bedrock:InvokeModel"],
                resources=[model_arn, embedding_model_arn],
            )
        )
        # Diagnostic-only grant: determines whether any Bedrock model is invokable
        # in this account. Removed together with this spike stack.
        execution_role.add_to_policy(
            iam.PolicyStatement(
                sid="InvokeDiagnosticModels",
                actions=["bedrock:InvokeModel"],
                resources=[
                    f"arn:aws:bedrock:{self.region}::foundation-model/{m}"
                    for m in DIAGNOSTIC_MODEL_IDS
                ],
            )
        )

        function = lambda_.Function(
            self,
            "SmokeFunction",
            function_name=FUNCTION_NAME,
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.X86_64,
            handler="index.handler",
            code=lambda_.Code.from_inline(HANDLER_CODE),
            role=execution_role,
            log_group=log_group,
            timeout=Duration.seconds(30),
            memory_size=256,
            environment={
                "MODEL_ID": MODEL_ID,
                "EMBEDDING_MODEL_ID": EMBEDDING_MODEL_ID,
                "DIAGNOSTIC_MODEL_IDS": json.dumps(DIAGNOSTIC_MODEL_IDS),
            },
        )

        CfnOutput(self, "FunctionName", value=function.function_name)
        CfnOutput(self, "ExecutionRoleArn", value=execution_role.role_arn)
        CfnOutput(self, "ModelArn", value=model_arn)
