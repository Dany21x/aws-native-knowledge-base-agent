"""Shared, dependency-free constants for the knowledge base foundation.

This module is intentionally stdlib-only (no third-party imports) because it is
imported by ``src/common/config.py``, the CDK stack, and the tests. Defining
these values in one place keeps the stack and its tests in agreement.

Scope is deliberately narrow: project tags, the fixed S3 Vectors non-filterable
metadata keys, and the resource-name prefix. Do not add unrelated constants
here.
"""

from typing import Final

# ---------------------------------------------------------------------------
# Resource-name prefix (Req 12.1)
# ---------------------------------------------------------------------------
# Every resource whose name can be set is prefixed with this exact string so
# the project's resources are isolated and identifiable in the shared account.
# Imported by config.py as the fixed ``resource_prefix`` value.
RESOURCE_PREFIX: Final[str] = "candidate18"

# ---------------------------------------------------------------------------
# Project tags (Req 9.1-9.4)
# ---------------------------------------------------------------------------
# Applied to every taggable resource via ``Tags.of(...)`` so this project's
# resources are separable from unrelated work in the shared account. Exposed
# both as individual key/value constants and as the ``PROJECT_TAGS`` mapping so
# callers can pick whichever is convenient.
TAG_PROJECT_KEY: Final[str] = "Project"
TAG_PROJECT_VALUE: Final[str] = "aws-native-kb-agent"

TAG_ENVIRONMENT_KEY: Final[str] = "Environment"
TAG_ENVIRONMENT_VALUE: Final[str] = "dev"

TAG_MANAGED_BY_KEY: Final[str] = "ManagedBy"
TAG_MANAGED_BY_VALUE: Final[str] = "CDK"

TAG_OWNER_KEY: Final[str] = "Owner"
TAG_OWNER_VALUE: Final[str] = "candidate18"

# Single mapping of all project tags, suitable for iterating and applying with
# ``Tags.of(scope).add(key, value)``.
PROJECT_TAGS: Final[dict[str, str]] = {
    TAG_PROJECT_KEY: TAG_PROJECT_VALUE,
    TAG_ENVIRONMENT_KEY: TAG_ENVIRONMENT_VALUE,
    TAG_MANAGED_BY_KEY: TAG_MANAGED_BY_VALUE,
    TAG_OWNER_KEY: TAG_OWNER_VALUE,
}

# ---------------------------------------------------------------------------
# S3 Vectors index non-filterable metadata keys (Req 2.6)
# ---------------------------------------------------------------------------
# The exact, ordered set of non-filterable metadata keys required for the
# Bedrock Knowledge Base S3 Vectors index. Both the strings and their order are
# significant: the index configuration is immutable once created, so these must
# match the validated Step 0 configuration exactly.
NON_FILTERABLE_METADATA_KEYS: Final[list[str]] = [
    "AMAZON_BEDROCK_METADATA",
    "AMAZON_BEDROCK_TEXT",
]
