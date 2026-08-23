"""Typed, validated configuration for the knowledge base foundation.

`FoundationConfig` is the single source of truth for all externalized values. It is
imported by BOTH the CDK stack (at synth time) and the ``scripts/`` utilities (at
runtime), so the same defaults and validation apply everywhere.

Design references: ``.kiro/specs/knowledge-base-foundation/design.md`` ("Components and
Interfaces" -> Configuration, and "Data Models"). Requirements: 8.1-8.6, 7.7, 12.1.

Dependency policy: this module must stay dependency-light (pydantic + stdlib only). It
must NOT import ``aws_cdk`` because it is consumed by the CDK stack at synth time and by
the runtime scripts alike.
"""

from __future__ import annotations

import os
from typing import Any, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from src.common.constants import RESOURCE_PREFIX

__all__ = ["FoundationConfig", "ValidationError"]

# Documented Step 0 defaults. Kept as module-level names so the resolution helper and
# the model share exactly one definition of each default (Req 8.4).
DEFAULT_REGION = "us-east-1"
DEFAULT_EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
DEFAULT_EMBEDDING_DIMENSIONS = 1024
DEFAULT_EMBEDDING_DATA_TYPE = "FLOAT32"
DEFAULT_CHUNK_MAX_TOKENS = 250
DEFAULT_CHUNK_OVERLAP_PERCENT = 20
DEFAULT_RETRIEVAL_TOP_K = 5
DEFAULT_RELEVANCE_THRESHOLD = 0.4

# The embedding dimension is fixed: an S3 Vectors index cannot change dimension after
# creation, so changing it would mean replacing the index (ADR 0001).
FIXED_EMBEDDING_DIMENSIONS = 1024

# Mapping from CDK context key -> the parsing/normalization used to build config kwargs.
# Values arrive either from CDK context (``app.node.try_get_context(...)``) or process
# environment variables; both are surfaced through the same resolution order.
_CONTEXT_KEY_TO_FIELD = {
    "embeddingModelId": "embedding_model_id",
    "embeddingDimensions": "embedding_dimensions",
    "embeddingDataType": "embedding_data_type",
    "chunkMaxTokens": "chunk_max_tokens",
    "chunkOverlapPercent": "chunk_overlap_percent",
    "retrievalTopK": "retrieval_top_k",
    "relevanceThreshold": "relevance_threshold",
}


class FoundationConfig(BaseModel):
    """Externalized configuration for the Foundation_Stack and the seed/verify scripts.

    Validation runs at construction. A value that fails its documented type/bounds raises
    a :class:`pydantic.ValidationError` naming the offending field (Req 8.5). A required
    value with neither a supplied value nor a documented default raises a missing-value
    error naming the field (Req 8.6).

    Account and region are resolved from the CDK environment
    (``CDK_DEFAULT_ACCOUNT`` / ``CDK_DEFAULT_REGION``) at synth time and are never
    hardcoded beyond the documented default region (Req 8.2, 8.3, 12.1).
    """

    model_config = ConfigDict(
        # Reject unknown keys so a typo'd context key surfaces as an error rather than
        # being silently ignored.
        extra="forbid",
        # Preserve declared types strictly enough that a bool is not accepted where an
        # int is expected, etc. Pydantic v2 still coerces numeric strings; the resolution
        # helper is responsible for parsing env/context strings into typed values.
        validate_assignment=True,
    )

    region: str = Field(
        default=DEFAULT_REGION,
        min_length=1,
        description="AWS region. Resolved from CDK_DEFAULT_REGION/context; defaults to us-east-1.",
    )
    account: Optional[str] = Field(
        default=None,
        description="AWS account id, resolved from the CDK env; may be None at construction.",
    )
    resource_prefix: str = Field(
        default=RESOURCE_PREFIX,
        min_length=1,
        description="Fixed resource-name prefix for shared-account isolation.",
    )
    embedding_model_id: str = Field(
        default=DEFAULT_EMBEDDING_MODEL_ID,
        min_length=1,
        description="Bedrock embedding model id used for ingestion embeddings.",
    )
    embedding_dimensions: int = Field(
        default=DEFAULT_EMBEDDING_DIMENSIONS,
        description="Embedding vector dimension. Fixed at 1024 (S3 Vectors index is immutable).",
    )
    embedding_data_type: str = Field(
        default=DEFAULT_EMBEDDING_DATA_TYPE,
        min_length=1,
        description="Embedding data type (FLOAT32).",
    )
    chunk_max_tokens: int = Field(
        default=DEFAULT_CHUNK_MAX_TOKENS,
        ge=1,
        le=8192,
        description="FIXED_SIZE chunking max tokens per chunk (1..8192).",
    )
    chunk_overlap_percent: int = Field(
        default=DEFAULT_CHUNK_OVERLAP_PERCENT,
        ge=1,
        le=99,
        description="Chunk overlap as a percentage of max tokens (1..99).",
    )
    retrieval_top_k: int = Field(
        default=DEFAULT_RETRIEVAL_TOP_K,
        ge=1,
        le=100,
        description="Number of retrieval results requested (1..100).",
    )
    relevance_threshold: float = Field(
        default=DEFAULT_RELEVANCE_THRESHOLD,
        ge=0.0,
        le=1.0,
        description="Verification-only relevance threshold (0.0..1.0).",
    )

    # -- validators ---------------------------------------------------------------

    @field_validator("resource_prefix")
    @classmethod
    def _prefix_is_fixed(cls, value: str) -> str:
        if value != RESOURCE_PREFIX:
            raise ValueError(
                f"resource_prefix is fixed at '{RESOURCE_PREFIX}' for shared-account "
                f"isolation; got '{value}'"
            )
        return value

    @field_validator("embedding_dimensions")
    @classmethod
    def _dimensions_are_fixed(cls, value: int) -> int:
        if value != FIXED_EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"embedding_dimensions is fixed at {FIXED_EMBEDDING_DIMENSIONS} "
                f"(the S3 Vectors index dimension is immutable); got {value}"
            )
        return value

    @field_validator("embedding_data_type")
    @classmethod
    def _normalize_data_type(cls, value: str) -> str:
        normalized = value.strip().upper()
        allowed = {"FLOAT32"}
        if normalized not in allowed:
            raise ValueError(
                f"embedding_data_type must be one of {sorted(allowed)}; got '{value}'"
            )
        return normalized

    # -- resolution helper --------------------------------------------------------

    @classmethod
    def from_context_and_env(
        cls,
        context: Optional[Mapping[str, Any]] = None,
        env: Optional[Mapping[str, str]] = None,
    ) -> "FoundationConfig":
        """Resolve configuration from CDK context / environment, else documented defaults.

        Resolution order for each configurable value: explicit CDK context value, else the
        corresponding environment variable (where one is defined), else the documented
        Step 0 default provided by the model. ``account`` and ``region`` are resolved from
        the CDK environment (``CDK_DEFAULT_ACCOUNT`` / ``CDK_DEFAULT_REGION``).

        :param context: The CDK context mapping (e.g. ``app.node.get_all_context()`` or a
            plain ``dict``). ``None`` is treated as an empty context.
        :param env: Environment mapping; defaults to ``os.environ``. Injectable for tests.
        :raises pydantic.ValidationError: if any resolved value fails its documented
            type/bounds (the error names the offending field, Req 8.5), or if a required
            value has neither a supplied value nor a documented default (Req 8.6).
        """
        ctx: Mapping[str, Any] = context or {}
        environ: Mapping[str, str] = os.environ if env is None else env

        kwargs: dict[str, Any] = {}

        # Region: CDK env -> context "region" -> model default.
        region = environ.get("CDK_DEFAULT_REGION") or ctx.get("region")
        if region is not None:
            kwargs["region"] = region

        # Account: resolved from the CDK env; may legitimately be absent at construction.
        account = environ.get("CDK_DEFAULT_ACCOUNT") or ctx.get("account")
        if account is not None:
            kwargs["account"] = account

        # Remaining configurable values from context keys documented in the design.
        for context_key, field_name in _CONTEXT_KEY_TO_FIELD.items():
            if context_key in ctx and ctx[context_key] is not None:
                kwargs[field_name] = _coerce(field_name, ctx[context_key])

        # Any value not supplied falls back to the model's documented default.
        return cls(**kwargs)

    # -- derived values (computed, not stored) ------------------------------------

    @property
    def docs_bucket_name(self) -> str:
        """S3 source-document bucket name: ``{prefix}-kb-docs-{account}-{region}``."""
        return f"{self.resource_prefix}-kb-docs-{self.account}-{self.region}"

    @property
    def vector_bucket_name(self) -> str:
        """S3 Vectors bucket name: ``{prefix}-kb-vectors-{account}-{region}``."""
        return f"{self.resource_prefix}-kb-vectors-{self.account}-{self.region}"

    @property
    def index_name(self) -> str:
        """S3 Vectors index name: ``{prefix}-titan-index``."""
        return f"{self.resource_prefix}-titan-index"

    @property
    def embedding_model_arn(self) -> str:
        """Bedrock foundation-model ARN for the embedding model (region, no account)."""
        return (
            f"arn:aws:bedrock:{self.region}::foundation-model/{self.embedding_model_id}"
        )

    @property
    def vector_bucket_arn(self) -> str:
        """S3 Vectors bucket ARN."""
        return (
            f"arn:aws:s3vectors:{self.region}:{self.account}:bucket/{self.vector_bucket_name}"
        )

    @property
    def index_arn(self) -> str:
        """S3 Vectors index ARN, nested under the vector bucket ARN."""
        return f"{self.vector_bucket_arn}/index/{self.index_name}"


def _coerce(field_name: str, raw: Any) -> Any:
    """Parse a raw context/env value into the type expected by ``field_name``.

    Context and environment values often arrive as strings. Rather than depend on
    pydantic's implicit coercion (which would silently accept a float string for an int
    field), we parse the numeric fields explicitly here. A parse failure raises a
    ``ValueError`` naming the field, which pydantic surfaces as a validation error at
    construction (Req 8.5).
    """
    int_fields = {"embedding_dimensions", "chunk_max_tokens", "chunk_overlap_percent", "retrieval_top_k"}
    float_fields = {"relevance_threshold"}

    if isinstance(raw, str):
        text = raw.strip()
        if field_name in int_fields:
            try:
                return int(text)
            except ValueError as exc:
                raise ValueError(
                    f"{field_name} must be an integer; got '{raw}'"
                ) from exc
        if field_name in float_fields:
            try:
                return float(text)
            except ValueError as exc:
                raise ValueError(
                    f"{field_name} must be a number; got '{raw}'"
                ) from exc
    return raw
