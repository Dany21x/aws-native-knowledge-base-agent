"""Typed configuration for the knowledge base foundation.

``FoundationConfig`` is the single source of truth for all externalized values. It is
imported by BOTH the CDK stack (at synth time) and the ``scripts/`` utilities (at
runtime), so the same defaults and validation apply everywhere.

Design reference: ``.kiro/specs/knowledge-base-foundation/design.md`` ("Configuration"
and "Data Models"). Requirements: 8.1-8.6, 7.7, 12.1.

This module stays dependency-light (pydantic + stdlib only). It must NOT import
``aws_cdk`` because it is consumed at CDK synth time and at script runtime alike.
"""

from __future__ import annotations

import os
from typing import Any, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.common.constants import RESOURCE_PREFIX

__all__ = ["FoundationConfig", "QueryConfig", "get_config", "ValidationError"]

# Configurable fields and where their overrides come from, in precedence order:
# CDK context key -> environment variable -> the field default declared on the model.
# Account and region are handled separately (they resolve from the CDK environment).
_OVERRIDES: tuple[tuple[str, str, str], ...] = (
    ("embedding_model_id", "embeddingModelId", "KB_EMBEDDING_MODEL_ID"),
    ("chunk_max_tokens", "chunkMaxTokens", "KB_CHUNK_MAX_TOKENS"),
    ("chunk_overlap_percent", "chunkOverlapPercent", "KB_CHUNK_OVERLAP_PERCENT"),
    ("retrieval_top_k", "retrievalTopK", "KB_RETRIEVAL_TOP_K"),
    ("relevance_threshold", "relevanceThreshold", "KB_RELEVANCE_THRESHOLD"),
)


class FoundationConfig(BaseModel):
    """Externalized configuration for the foundation stack and the seed/verify scripts.

    Validation runs at construction. Pydantic raises a ``ValidationError`` naming the
    offending field when a value is out of bounds or the wrong type (Req 8.5). Fields
    with defaults fall back to the documented Step 0 value when unset (Req 8.4).
    """

    # Reject unknown keys so a typo'd override surfaces instead of being silently ignored.
    model_config = ConfigDict(extra="forbid")

    region: str = Field(default="us-east-1", min_length=1)
    account: Optional[str] = None

    # Fixed values. Modeled as constants via Literal so Pydantic enforces them with no
    # custom validator: resource_prefix isolates our resources in a shared account, and
    # the embedding dimension / data type are locked because the S3 Vectors index is
    # immutable once created (ADR 0001).
    resource_prefix: Literal["candidate18"] = RESOURCE_PREFIX
    embedding_dimensions: Literal[1024] = 1024
    embedding_data_type: Literal["FLOAT32"] = "FLOAT32"

    # Configurable values with documented Step 0 defaults and bounds.
    embedding_model_id: str = Field(default="amazon.titan-embed-text-v2:0", min_length=1)
    chunk_max_tokens: int = Field(default=250, ge=1, le=8192)
    chunk_overlap_percent: int = Field(default=20, ge=1, le=99)
    retrieval_top_k: int = Field(default=5, ge=1, le=100)
    relevance_threshold: float = Field(default=0.4, ge=0.0, le=1.0)

    @classmethod
    def from_context(
        cls,
        context: Optional[Mapping[str, Any]] = None,
        env: Optional[Mapping[str, str]] = None,
    ) -> "FoundationConfig":
        """Build a config using precedence: CDK context -> environment variable -> default.

        ``account`` and ``region`` resolve from the CDK environment
        (``CDK_DEFAULT_ACCOUNT`` / ``CDK_DEFAULT_REGION``). Every other configurable
        field is read from its CDK context key, then its environment variable, then left
        unset so the model default applies. Collected string values are parsed and
        validated by Pydantic at construction (Req 8.5).

        :param context: CDK context mapping (e.g. ``app.node.get_all_context()``).
        :param env: Environment mapping; defaults to ``os.environ`` (injectable for tests).
        """
        ctx = context or {}
        environ = os.environ if env is None else env

        kwargs: dict[str, Any] = {}

        region = environ.get("CDK_DEFAULT_REGION") or ctx.get("region")
        if region is not None:
            kwargs["region"] = region

        account = environ.get("CDK_DEFAULT_ACCOUNT") or ctx.get("account")
        if account is not None:
            kwargs["account"] = account

        for field, context_key, env_var in _OVERRIDES:
            value = ctx.get(context_key)
            if value is None:
                value = environ.get(env_var)
            if value is not None:
                kwargs[field] = value

        return cls(**kwargs)

    # -- derived values (computed at synth, not stored) ---------------------------

    @property
    def docs_bucket_name(self) -> str:
        return f"{self.resource_prefix}-kb-docs-{self.account}-{self.region}"

    @property
    def vector_bucket_name(self) -> str:
        return f"{self.resource_prefix}-kb-vectors-{self.account}-{self.region}"

    @property
    def index_name(self) -> str:
        return f"{self.resource_prefix}-titan-index"

    @property
    def embedding_model_arn(self) -> str:
        return f"arn:aws:bedrock:{self.region}::foundation-model/{self.embedding_model_id}"

    @property
    def vector_bucket_arn(self) -> str:
        return f"arn:aws:s3vectors:{self.region}:{self.account}:bucket/{self.vector_bucket_name}"

    @property
    def index_arn(self) -> str:
        return f"{self.vector_bucket_arn}/index/{self.index_name}"


# Query API (Spec 2) configuration. A small sibling to FoundationConfig for the
# query/generation values so the query stack does not depend on foundation-only fields.
# Design reference: ``.kiro/specs/rag-query-api/design.md`` ("Configuration").

# Configurable QueryConfig fields and the environment variable each is read from, in
# precedence order (environment variable -> the field default declared on the model).
# ``region`` and ``knowledge_base_id`` are handled separately in ``from_env`` because
# region resolves from the CDK/Lambda environment and knowledge_base_id is required.
_QUERY_ENV_OVERRIDES: tuple[tuple[str, str], ...] = (
    ("generation_model_id", "GENERATION_MODEL_ID"),
    ("max_output_tokens", "MAX_OUTPUT_TOKENS"),
    ("default_top_k", "DEFAULT_TOP_K"),
    ("max_top_k", "MAX_TOP_K"),
    ("max_question_chars", "MAX_QUESTION_CHARS"),
    ("relevance_threshold", "RELEVANCE_THRESHOLD"),
    ("log_level", "LOG_LEVEL"),
)


class QueryConfig(BaseModel):
    """Externalized configuration for the RAG query API Lambda (Spec 2).

    Validation runs at construction. Pydantic raises a ``ValidationError`` naming the
    offending field when a value is out of bounds or the wrong type; the handler catches
    that error (via :func:`get_config`) and maps it to a safe HTTP 500 (Req 14.5, 11.2).
    Fields with defaults fall back to the documented value when unset (Req 14.1).
    """

    # Reject unknown keys so a typo'd override surfaces instead of being silently ignored.
    model_config = ConfigDict(extra="forbid")

    region: str = Field(default="us-east-1", min_length=1)
    # No default: injected as a Lambda env var by the stack, never hardcoded (Req 14.2).
    knowledge_base_id: str = Field(min_length=1)
    generation_model_id: str = Field(default="openai.gpt-oss-20b-1:0", min_length=1)
    max_output_tokens: int = Field(default=512, ge=1, le=8192)
    default_top_k: int = Field(default=5, ge=1, le=10)  # public API cap (Req 5.2, 5.6)
    max_top_k: int = Field(default=10, ge=1, le=10)  # hard ceiling (Req 5.2, 5.5)
    max_question_chars: int = Field(default=1000, ge=1)  # (Req 5.7)
    # Raw-score threshold; deliberately NOT clamped to <= 1.0. ``None`` means "not used
    # yet": only zero-result insufficiency out of the box (Req 10.2, 14.1).
    relevance_threshold: Optional[float] = Field(default=None, ge=0.0)
    log_level: str = Field(default="INFO")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "QueryConfig":
        """Build a config using precedence: environment variable -> field default.

        ``region`` resolves from the Lambda/CDK environment (``AWS_REGION``, falling back
        to ``CDK_DEFAULT_REGION`` for local/synth parity with Spec 1). ``knowledge_base_id``
        is read from ``KB_KNOWLEDGE_BASE_ID`` and is required. Every other configurable
        field is read from its environment variable, then left unset so the model default
        applies. Collected string values are parsed and validated by Pydantic at
        construction; a ``ValidationError`` propagates to the caller (Req 14.5).

        :param env: Environment mapping; defaults to ``os.environ`` (injectable for tests).
        """
        environ = os.environ if env is None else env

        kwargs: dict[str, Any] = {}

        region = environ.get("AWS_REGION") or environ.get("CDK_DEFAULT_REGION")
        if region is not None:
            kwargs["region"] = region

        knowledge_base_id = environ.get("KB_KNOWLEDGE_BASE_ID")
        if knowledge_base_id is not None:
            kwargs["knowledge_base_id"] = knowledge_base_id

        for field, env_var in _QUERY_ENV_OVERRIDES:
            value = environ.get(env_var)
            if value is not None:
                kwargs[field] = value

        return cls(**kwargs)


# Module-scope cache for the validated QueryConfig. Populated lazily on first successful
# get_config() call so a ValidationError is raised at handler runtime (catchable) rather
# than at import time, which would crash the invocation before a safe error could form.
_QUERY_CONFIG: Optional[QueryConfig] = None


def get_config(env: Optional[Mapping[str, str]] = None) -> QueryConfig:
    """Return the process-wide :class:`QueryConfig`, building and caching it on first use.

    The instance is built via :meth:`QueryConfig.from_env` on the first call and cached at
    module scope; subsequent calls return the cached instance. A pydantic ``ValidationError``
    from bad configuration is NOT caught here — it propagates to the caller (the Lambda
    handler) so it can be mapped to a safe HTTP 500 (Req 14.5, 11.2). Config is never built
    at import time (Req 10.2).

    :param env: Optional environment mapping forwarded to ``from_env`` on the first build;
        ignored once the config is cached.
    """
    global _QUERY_CONFIG
    if _QUERY_CONFIG is None:
        _QUERY_CONFIG = QueryConfig.from_env(env)
    return _QUERY_CONFIG
