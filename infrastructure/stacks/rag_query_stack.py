"""RAG query API stack (Spec 2).

Provisions the authenticated query slice on top of the Spec 1 Foundation_Stack:
an Amazon API Gateway HTTP API with a public ``GET /health`` and a token-protected
``POST /query``, a Lambda Authorizer that validates a bearer token against AWS
Secrets Manager, and a query Lambda that runs the RAG workflow (Bedrock KB
``Retrieve`` then a separate GPT-OSS ``Converse`` call).

Everything account/region/model-specific is derived from the CDK environment and
from ``QueryConfig`` (``src/common/config.py``); nothing that already lives in
configuration is hardcoded here (Req 14.1-14.3). The Foundation ``KnowledgeBaseId``
is consumed through the ``KB_KNOWLEDGE_BASE_ID`` environment variable / CDK context
rather than a hard CloudFormation cross-stack export, so the two stacks stay
independently deploy/destroyable (Req 17.6, design Decision 3).

Only pay-per-request services are provisioned: HTTP API + Lambda + Secrets Manager
+ CloudWatch Logs. No forbidden always-on infrastructure (Req 16).

Requirements: 1.x, 2.3, 3.x, 12.5, 13.x, 14.2, 14.3, 15.x, 16.x, 17.3, 17.6, 18.3.
Design reference: ``.kiro/specs/rag-query-api/design.md`` ("Query_Stack").
"""

from __future__ import annotations

import os
from typing import Optional

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack, Tags
from aws_cdk import aws_apigatewayv2 as apigwv2
from aws_cdk import aws_apigatewayv2_authorizers as apigwv2_authorizers
from aws_cdk import aws_apigatewayv2_integrations as apigwv2_integrations
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from lambda_build import build_lambda_bundle
from src.common.config import QueryConfig
from src.common.constants import PROJECT_TAGS, RESOURCE_PREFIX

# CDK context key that may carry the query-API overrides, including the Foundation
# knowledge base id (e.g. ``-c queryApi='{"knowledgeBaseId": "ABCD1234"}'``).
_QUERY_CONTEXT_KEY = "queryApi"
_KB_ID_CONTEXT_KEY = "knowledgeBaseId"
_KB_ID_ENV_VAR = "KB_KNOWLEDGE_BASE_ID"

# Own-log-group retention: bounded rather than indefinite (Req 12.5).
_LOG_RETENTION = logs.RetentionDays.ONE_WEEK

# Query Lambda sizing for a Bedrock Retrieve + Converse round trip.
_QUERY_TIMEOUT = Duration.seconds(30)
_QUERY_MEMORY_MB = 512
_AUTHORIZER_TIMEOUT = Duration.seconds(10)
_AUTHORIZER_MEMORY_MB = 256

# The code lives under ``src/`` and imports itself as a top-level ``src`` package
# (e.g. ``from src.common...``). The deployment bundle keeps ``src`` a top-level
# package at the bundle root, so the handler strings ``src.api.authorizer.handler``
# and ``src.api.handler.handler`` resolve at runtime.
#
# The directories/paths under the repo root that are NOT needed by the functions
# (tests, .venv, cdk.out, infrastructure, docs, sample-docs, scripts, streamlit,
# __pycache__, .git, .pytest_cache) are stripped from the copied source by the
# no-Docker bundle builder (``lambda_build._SRC_EXCLUDES``), preserving the previous
# ``exclude`` intent.

# Only the runtime third-party dependencies NOT provided by the Lambda runtime are
# installed into the bundle (pydantic and its compiled pydantic-core). boto3/botocore
# ship with the python3.13 runtime and must NOT be bundled; aws-cdk-lib/constructs are
# synth-time only. Pinned in requirements-lambda.txt at the repo root.
_LAMBDA_REQUIREMENTS = "requirements-lambda.txt"


class Candidate18RagQueryStack(Stack):
    """Authenticated RAG query API: HTTP API + authorizer Lambda + query Lambda.

    All settable resource names are prefixed ``candidate18`` for isolation in the
    shared account (Req 18.1). Consumes only the Foundation ``KnowledgeBaseId`` (read,
    never modified) and never references pre-existing resources (Req 18.2, 18.3).
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # --------------------------------------------------------------
        # Configuration (Req 14.1-14.3, 16.1) — 4.1
        # --------------------------------------------------------------
        # Resolve account/region from the CDK environment so derived ARNs are concrete
        # strings at synth time. ``self.account`` / ``self.region`` are populated from
        # the stack ``env`` after super().
        knowledge_base_id = self._resolve_kb_id()

        # Build QueryConfig from the process env plus the resolved KB id so all defaults
        # (generation model id, tunables) come from one place. We construct it directly
        # rather than via ``from_env`` because ``from_env`` requires KB_KNOWLEDGE_BASE_ID
        # in the environment; here the id may instead arrive through CDK context.
        cfg_env = dict(os.environ)
        cfg_env[_KB_ID_ENV_VAR] = knowledge_base_id
        cfg_env.setdefault("CDK_DEFAULT_REGION", self.region)
        # ``from_env`` reads AWS_REGION/CDK_DEFAULT_REGION for region; ensure the synth
        # region wins so the generation-model ARN below matches the deployed region.
        cfg_env["CDK_DEFAULT_REGION"] = self.region
        config = QueryConfig.from_env(cfg_env)

        # Generation_Model ARN, same pattern as FoundationConfig.embedding_model_arn.
        generation_model_arn = (
            f"arn:aws:bedrock:{self.region}::foundation-model/{config.generation_model_id}"
        )
        # Knowledge_Base ARN scoped to exactly this KB (Req 13.1).
        knowledge_base_arn = (
            f"arn:aws:bedrock:{self.region}:{self.account}:knowledge-base/{knowledge_base_id}"
        )

        # --------------------------------------------------------------
        # Token_Secret (Req 3.1, 3.2, 3.3) — 4.2
        # --------------------------------------------------------------
        # CDK generates the secret string, so no literal token appears in source or the
        # synthesized template (Req 3.2). The authorizer accepts a raw string secret
        # (see src/api/authorizer.py::_parse_secret), so a plain generated password is
        # the simplest compatible shape. Not emitted as a CfnOutput (Req 3.3).
        # Stored on the stack (``self.token_secret``) so later constructs — the
        # authorizer grant and its ``TOKEN_SECRET_ARN`` env var — consume the same
        # reference (task 4.3).
        self.token_secret = secretsmanager.Secret(
            self,
            "TokenSecret",
            secret_name=f"{RESOURCE_PREFIX}-rag-api-token",
            description="Bearer token authorizing POST /query (CDK-generated).",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                exclude_punctuation=True,
                password_length=48,
            ),
            removal_policy=RemovalPolicy.DESTROY,  # clean teardown (Req 17.4)
        )

        # --------------------------------------------------------------
        # Shared Lambda code asset (repo root; ``src`` is a top-level package)
        # --------------------------------------------------------------
        # ``python3.13`` matches tech.md and is available in the installed aws-cdk-lib
        # (2.265.0). If a future aws-cdk-lib lacks PYTHON_3_13, fall back to 3.12 and the
        # reason is documented here per tech.md's runtime-fallback rule.
        runtime = lambda_.Runtime.PYTHON_3_13

        # The bundle must contain BOTH the ``src`` package AND the pip-installed runtime
        # deps (pydantic). pydantic v2 ships a COMPILED ``pydantic-core``, so the wheel
        # must target the Lambda runtime/architecture (linux/x86_64), not the local
        # Windows machine (tech.md: "Any compiled dependency must be packaged for the
        # Lambda runtime and architecture, not for the local development machine").
        #
        # NO DOCKER: ``lambda_build.build_lambda_bundle`` does a synth-time CROSS-PLATFORM
        # pip download (``--platform manylinux2014_x86_64 --only-binary=:all:
        # --python-version 3.13 --implementation cp --abi cp313``) so the LINUX
        # pydantic-core wheel is fetched without compiling locally, then copies the
        # ``src`` tree in as a top-level package (respecting _ASSET_EXCLUDES). The build
        # is idempotent/hash-gated so repeated synth/pytest runs are stable and fast.
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        bundle_output_root = os.path.join(repo_root, "cdk.out")
        staging_dir = build_lambda_bundle(
            repo_root=repo_root,
            output_root=bundle_output_root,
            requirements_filename=_LAMBDA_REQUIREMENTS,
        )
        code_asset = lambda_.Code.from_asset(staging_dir)

        # --------------------------------------------------------------
        # Authorizer Lambda + least-privilege role (Req 13.3, 13.6, 12.5, 16.4) — 4.3
        # --------------------------------------------------------------
        # Explicit own log group with bounded retention (Req 12.5) and a DESTROY removal
        # policy for clean teardown. The default Lambda basic-execution role writes only
        # to its own log group, so no broad Logs policy is added (Req 13.6).
        authorizer_log_group = logs.LogGroup(
            self,
            "AuthorizerLogGroup",
            log_group_name=f"/aws/lambda/{RESOURCE_PREFIX}-rag-authorizer",
            retention=_LOG_RETENTION,
            removal_policy=RemovalPolicy.DESTROY,
        )
        authorizer_fn = lambda_.Function(
            self,
            "AuthorizerFunction",
            function_name=f"{RESOURCE_PREFIX}-rag-authorizer",
            runtime=runtime,
            architecture=lambda_.Architecture.X86_64,
            handler="src.api.authorizer.handler",
            code=code_asset,
            timeout=_AUTHORIZER_TIMEOUT,
            memory_size=_AUTHORIZER_MEMORY_MB,
            log_group=authorizer_log_group,
            environment={
                "TOKEN_SECRET_ARN": self.token_secret.secret_arn,
                "LOG_LEVEL": config.log_level,
            },
        )
        # Grant secretsmanager:GetSecretValue on EXACTLY the Token_Secret (Req 13.3).
        self.token_secret.grant_read(authorizer_fn)

        # --------------------------------------------------------------
        # Query Lambda + least-privilege role (Req 13.1, 13.2, 13.4, 13.6, 12.5) — 4.4
        # --------------------------------------------------------------
        query_log_group = logs.LogGroup(
            self,
            "QueryLogGroup",
            log_group_name=f"/aws/lambda/{RESOURCE_PREFIX}-rag-query",
            retention=_LOG_RETENTION,
            removal_policy=RemovalPolicy.DESTROY,
        )
        # Env vars match exactly the names QueryConfig.from_env reads
        # (``_QUERY_ENV_OVERRIDES`` in src/common/config.py). RELEVANCE_THRESHOLD is
        # intentionally omitted so it defaults to None (threshold unused; Req 10.2, 14.1).
        query_environment = {
            _KB_ID_ENV_VAR: knowledge_base_id,
            "GENERATION_MODEL_ID": config.generation_model_id,
            "MAX_OUTPUT_TOKENS": str(config.max_output_tokens),
            "DEFAULT_TOP_K": str(config.default_top_k),
            "MAX_TOP_K": str(config.max_top_k),
            "MAX_QUESTION_CHARS": str(config.max_question_chars),
            "LOG_LEVEL": config.log_level,
        }
        query_fn = lambda_.Function(
            self,
            "QueryFunction",
            function_name=f"{RESOURCE_PREFIX}-rag-query",
            runtime=runtime,
            architecture=lambda_.Architecture.X86_64,
            handler="src.api.handler.handler",
            code=code_asset,
            timeout=_QUERY_TIMEOUT,
            memory_size=_QUERY_MEMORY_MB,
            log_group=query_log_group,
            environment=query_environment,
        )

        # bedrock:Retrieve on EXACTLY the Knowledge_Base ARN (Req 13.1). No wildcard
        # action is paired with a wildcard resource (Req 13.5).
        query_fn.add_to_role_policy(
            iam.PolicyStatement(
                sid="RetrieveFromKnowledgeBase",
                actions=["bedrock:Retrieve"],
                resources=[knowledge_base_arn],
            )
        )
        # bedrock:InvokeModel on EXACTLY the Generation_Model ARN (Req 13.2). Converse is
        # authorized by bedrock:InvokeModel; there is no IAM action named after Converse.
        # If GPT-OSS later requires an inference-profile ARN, add a second scoped resource
        # ``arn:aws:bedrock:{region}:{account}:inference-profile/<id>`` here — kept scoped,
        # never wildcarded.
        query_fn.add_to_role_policy(
            iam.PolicyStatement(
                sid="InvokeGenerationModel",
                actions=["bedrock:InvokeModel"],
                resources=[generation_model_arn],
            )
        )
        # Deliberately NO grant to the Foundation docs bucket or the vector store: the
        # query path reaches documents only through Retrieve (Req 13.4).

        # --------------------------------------------------------------
        # HTTP API, routes, integration, authorizer, output (Req 1.x, 2.3, 3.1, 17.3) — 4.5
        # --------------------------------------------------------------
        http_api = apigwv2.HttpApi(
            self,
            "HttpApi",
            api_name=f"{RESOURCE_PREFIX}-rag-query-api",
            description="Authenticated RAG query API (GET /health public, POST /query protected).",
        )

        # One Lambda integration reused by both routes (health + query in one function).
        query_integration = apigwv2_integrations.HttpLambdaIntegration(
            "QueryIntegration", handler=query_fn
        )

        # Simple-response Lambda authorizer over the Authorization header. A missing
        # header yields API Gateway's own 401 before the authorizer runs (Req 3.2); a
        # present-but-wrong token reaches the authorizer and returns isAuthorized:false.
        token_authorizer = apigwv2_authorizers.HttpLambdaAuthorizer(
            "TokenAuthorizer",
            handler=authorizer_fn,
            response_types=[apigwv2_authorizers.HttpLambdaResponseType.SIMPLE],
            identity_source=["$request.header.Authorization"],
        )

        # GET /health -> integration, NO authorizer (public health check; Req 2.3).
        http_api.add_routes(
            path="/health",
            methods=[apigwv2.HttpMethod.GET],
            integration=query_integration,
        )
        # POST /query -> same integration, WITH the token authorizer (Req 1.2, 3.1).
        http_api.add_routes(
            path="/query",
            methods=[apigwv2.HttpMethod.POST],
            integration=query_integration,
            authorizer=token_authorizer,
        )

        # --------------------------------------------------------------
        # Tags (Req 15.1-15.4) — applied at stack scope so every taggable resource
        # inherits them (Owner=candidate18 is in PROJECT_TAGS).
        # --------------------------------------------------------------
        for tag_key, tag_value in PROJECT_TAGS.items():
            Tags.of(self).add(tag_key, tag_value)

        # --------------------------------------------------------------
        # Outputs (Req 17.3) — the invoke URL only; no tokens or secrets.
        # --------------------------------------------------------------
        CfnOutput(self, "ApiInvokeUrl", value=http_api.url or http_api.api_endpoint)

    def _resolve_kb_id(self) -> str:
        """Resolve the Foundation ``KnowledgeBaseId`` from CDK context or the environment.

        Precedence: the ``queryApi`` CDK context object's ``knowledgeBaseId`` key, then a
        top-level ``knowledgeBaseId`` context key, then the ``KB_KNOWLEDGE_BASE_ID``
        environment variable. Deliberately avoids a hard CloudFormation cross-stack
        export so the Query_Stack and Foundation_Stack remain independently
        deploy/destroyable (Req 17.6). Raises a clear ``ValueError`` at synth naming
        ``KB_KNOWLEDGE_BASE_ID`` when absent, mirroring the fail-fast style in
        ``foundation_stack.py`` (Req 18.3).
        """
        query_ctx = self.node.try_get_context(_QUERY_CONTEXT_KEY) or {}
        kb_id: Optional[str] = None
        if isinstance(query_ctx, dict):
            kb_id = query_ctx.get(_KB_ID_CONTEXT_KEY)
        if not kb_id:
            kb_id = self.node.try_get_context(_KB_ID_CONTEXT_KEY)
        if not kb_id:
            kb_id = os.environ.get(_KB_ID_ENV_VAR)
        if not kb_id:
            raise ValueError(
                "Knowledge base id is required but was not provided. Set the "
                f"{_KB_ID_ENV_VAR} environment variable (or the '{_QUERY_CONTEXT_KEY}' "
                f"-> '{_KB_ID_CONTEXT_KEY}' CDK context value) to the Foundation stack's "
                "KnowledgeBaseId output before synthesizing the Query_Stack."
            )
        return str(kb_id)
