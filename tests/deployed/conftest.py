"""Deployed-integration scope fixtures and skip guard (task 9.1).

This package is the ``deployed`` test scope (Req 14.1): its tests run only when a
deployed Knowledge_Base is available, and the WHOLE scope SKIPS -- it does not fail
-- when none is configured. The offline scope (``tests/offline/``) is separate and
never touches AWS.

Signalling a deployed KB
------------------------
A deployed KB is signalled through the same configuration contract already used by
``scripts/seed_knowledge_base.py`` and ``scripts/verify_retrieval.py`` so a reviewer
configures one thing once. The Knowledge_Base id is resolved with this precedence:

1. ``KB_KNOWLEDGE_BASE_ID`` -- the Knowledge_Base id supplied directly.
2. Otherwise, the ``KnowledgeBaseId`` CloudFormation output of the stack named by
   ``KB_STACK_NAME`` (default ``Candidate18KbFoundationStack``), read via boto3
   ``describe_stacks``.

Supporting env vars (all optional):

- ``KB_STACK_NAME``     -- CloudFormation stack to read outputs from.
- ``KB_DATA_SOURCE_ID`` -- Data_Source id; else the ``DataSourceId`` stack output.
- ``CDK_DEFAULT_REGION`` / ``AWS_REGION`` -- region for the boto3 clients.

If, after this resolution, no Knowledge_Base id can be determined (env vars absent
or empty AND no readable stack output), the entire deployed scope is skipped at
collection time. In a credential-free environment the CloudFormation lookup simply
degrades to "no outputs" and the scope skips cleanly -- no AWS call is made unless a
KB is actually configured, and boto3 clients are created lazily.

Secrets discipline (Req 6.11 spirit): only identifiers and status are ever surfaced;
tokens, credentials, and secrets are never read or emitted here.

Design reference: ``.kiro/specs/knowledge-base-foundation/design.md`` ("Testing
Strategy"). Requirements: 14.1.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping, Optional

import pytest

# Configuration contract shared with the seed / verify scripts (see
# scripts/seed_knowledge_base.py and scripts/verify_retrieval.py) so the deployed
# KB is signalled the same way everywhere.
DEFAULT_STACK_NAME = "Candidate18KbFoundationStack"

ENV_STACK_NAME = "KB_STACK_NAME"
ENV_KNOWLEDGE_BASE_ID = "KB_KNOWLEDGE_BASE_ID"
ENV_DATA_SOURCE_ID = "KB_DATA_SOURCE_ID"

# CloudFormation output keys emitted by the Foundation stack (task 2.6). These are
# the authoritative source of the deployed identifiers; nothing is hardcoded.
OUTPUT_KNOWLEDGE_BASE_ID = "KnowledgeBaseId"
OUTPUT_DATA_SOURCE_ID = "DataSourceId"

# Reason surfaced when the whole scope is skipped, so a reviewer sees exactly how to
# enable the deployed tests. Contains only guidance, no secrets.
SKIP_REASON = (
    "No deployed Knowledge Base configured: set KB_KNOWLEDGE_BASE_ID, or set "
    f"{ENV_STACK_NAME} to a deployed stack exposing the '{OUTPUT_KNOWLEDGE_BASE_ID}' "
    "output. Deployed-integration tests are skipped (not failed)."
)


def _clean(value: Optional[str]) -> str:
    """Normalize a candidate identifier: ``None`` / whitespace-only become ``""``."""
    return value.strip() if value else ""


def _region(env: Mapping[str, str]) -> Optional[str]:
    """Resolve the AWS region for the boto3 clients, or ``None`` for SDK defaults."""
    return _clean(env.get("CDK_DEFAULT_REGION")) or _clean(env.get("AWS_REGION")) or None


def _load_stack_outputs(
    stack_name: str,
    region: Optional[str],
    cfn_client: Optional[Any] = None,
) -> dict[str, str]:
    """Return ``{OutputKey: OutputValue}`` for ``stack_name``, or ``{}`` on any failure.

    A missing stack, missing credentials, or any AWS/transport error degrades to an
    empty map so a credential-free environment never raises -- the scope simply skips.
    The boto3 client is created lazily so importing this module needs no credentials.
    """
    client = cfn_client
    if client is None:
        try:
            import boto3  # imported lazily so import-time has no AWS dependency

            client = boto3.client("cloudformation", region_name=region)
        except Exception:  # noqa: BLE001 - no boto3/creds -> treat as "no outputs"
            return {}

    try:
        response = client.describe_stacks(StackName=stack_name)
    except Exception:  # noqa: BLE001 - any lookup failure degrades to "no outputs"
        return {}

    stacks = response.get("Stacks") or []
    if not stacks:
        return {}

    outputs: dict[str, str] = {}
    for output in stacks[0].get("Outputs") or []:
        key = output.get("OutputKey")
        value = output.get("OutputValue")
        if key is not None and value is not None:
            outputs[key] = value
    return outputs


@dataclass(frozen=True)
class DeployedKnowledgeBase:
    """Resolved identifiers for a deployed Knowledge_Base used by the deployed scope.

    Carries only non-secret identifiers. boto3 clients are built lazily via the
    ``bedrock_agent`` / ``bedrock_agent_runtime`` helpers so no AWS call happens until
    a deployed test actually needs one.
    """

    knowledge_base_id: str
    data_source_id: str  # may be "" if only the KB id was configured
    stack_name: str
    region: Optional[str]

    def bedrock_agent(self) -> Any:
        """Lazily construct a ``bedrock-agent`` client (management-plane operations)."""
        import boto3

        return boto3.client("bedrock-agent", region_name=self.region)

    def bedrock_agent_runtime(self) -> Any:
        """Lazily construct a ``bedrock-agent-runtime`` client (Retrieve, etc.)."""
        import boto3

        return boto3.client("bedrock-agent-runtime", region_name=self.region)


def _resolve_deployed_kb(
    env: Optional[Mapping[str, str]] = None,
    cfn_client: Optional[Any] = None,
) -> Optional[DeployedKnowledgeBase]:
    """Resolve a deployed KB from configuration, or ``None`` if none is configured.

    Precedence for the KB id: ``KB_KNOWLEDGE_BASE_ID`` env var, then the
    ``KnowledgeBaseId`` CloudFormation output of ``KB_STACK_NAME``. Returns ``None``
    (rather than raising) when nothing is configured, which the skip guard turns into
    a scope-wide skip.
    """
    environ = os.environ if env is None else env
    stack_name = _clean(environ.get(ENV_STACK_NAME)) or DEFAULT_STACK_NAME
    region = _region(environ)

    knowledge_base_id = _clean(environ.get(ENV_KNOWLEDGE_BASE_ID))
    data_source_id = _clean(environ.get(ENV_DATA_SOURCE_ID))

    # Only reach for CloudFormation when an identifier still needs resolving. This
    # keeps credential-free environments from making AWS calls when the id was
    # already supplied directly, and avoids a lookup entirely when nothing is set
    # AND no stack override was given beyond the default (the lookup still degrades
    # to "no outputs" harmlessly if attempted).
    if not knowledge_base_id or not data_source_id:
        outputs = _load_stack_outputs(stack_name, region, cfn_client)
        knowledge_base_id = knowledge_base_id or _clean(
            outputs.get(OUTPUT_KNOWLEDGE_BASE_ID)
        )
        data_source_id = data_source_id or _clean(outputs.get(OUTPUT_DATA_SOURCE_ID))

    if not knowledge_base_id:
        return None

    return DeployedKnowledgeBase(
        knowledge_base_id=knowledge_base_id,
        data_source_id=data_source_id,
        stack_name=stack_name,
        region=region,
    )


# Resolve once at import/collection time. Every module in this package is marked
# ``deployed`` and inherits the collection-level skip below when nothing is configured.
_DEPLOYED_KB = _resolve_deployed_kb()


# ---------------------------------------------------------------------------
# Spec 2 (rag-query-api) deployed API configuration and skip guard.
#
# The Spec 2 deployed smoke test (task 9.1) exercises the deployed HTTP API rather
# than the Knowledge_Base directly, so it is signalled by a DIFFERENT configuration
# contract -- the same two values a local client needs (design.md / README):
#
#   - ``API_BASE_URL`` -- the API Gateway invoke URL.
#   - ``API_TOKEN``    -- the bearer token (retrieved from Secrets Manager by the
#     reviewer; never stored in the repo).
#
# When either is absent the API-scope test skips (does not fail), mirroring the KB
# skip guard above. Skipping is applied per-test-module below so the KB-scope tests
# and the API-scope tests each skip on their own missing configuration rather than
# on the other scope's.
# ---------------------------------------------------------------------------

ENV_API_BASE_URL = "API_BASE_URL"
ENV_API_TOKEN = "API_TOKEN"  # noqa: S105 - env var NAME, not a secret value

API_SKIP_REASON = (
    "No deployed query API configured: set API_BASE_URL and API_TOKEN to a deployed "
    "HTTP API invoke URL and its bearer token. Deployed API tests are skipped (not "
    "failed)."
)


@dataclass(frozen=True)
class DeployedApi:
    """Resolved connection details for the deployed query API (Spec 2, task 9.1).

    Carries only the invoke URL and the bearer token needed to call the public API --
    exactly what a local client needs and nothing more (no AWS resource identifiers,
    no credentials). The token is never logged or emitted; it is only placed in the
    ``Authorization`` header of the outbound request.
    """

    base_url: str
    token: str


def _resolve_deployed_api(
    env: Optional[Mapping[str, str]] = None,
) -> Optional[DeployedApi]:
    """Resolve the deployed API config from env vars, or ``None`` if not configured.

    Both ``API_BASE_URL`` and ``API_TOKEN`` must be present and non-blank; if either
    is missing the whole API scope skips. No AWS call is made -- the two values are
    the complete client contract.
    """
    environ = os.environ if env is None else env
    base_url = _clean(environ.get(ENV_API_BASE_URL)).rstrip("/")
    token = _clean(environ.get(ENV_API_TOKEN))
    if not base_url or not token:
        return None
    return DeployedApi(base_url=base_url, token=token)


_DEPLOYED_API = _resolve_deployed_api()


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Label the whole deployed scope and skip each test on its own missing config.

    Applied here in the package ``conftest`` (rather than per-module ``pytestmark``)
    so every deployed test is automatically tagged ``deployed`` (selectable with
    ``-m deployed``) AND skips, rather than fails, when its backing resource is not
    configured. Only items in this ``tests/deployed`` package are affected; the
    offline scope is untouched.

    The scope contains two independent contracts:

    - KB-scope tests (Spec 1) skip when no Knowledge_Base is configured.
    - API-scope tests (Spec 2, ``test_deployed_query_api``) skip when no
      ``API_BASE_URL`` / ``API_TOKEN`` is configured.

    Each test is skipped on its own missing configuration, so having one scope
    configured does not force the other to run (or fail).
    """
    package_dir = os.path.dirname(__file__)
    kb_skip = pytest.mark.skip(reason=SKIP_REASON)
    api_skip = pytest.mark.skip(reason=API_SKIP_REASON)
    for item in items:
        if os.path.commonpath([package_dir, str(item.fspath)]) != package_dir:
            continue
        item.add_marker(pytest.mark.deployed)
        is_api_test = os.path.basename(str(item.fspath)) == "test_deployed_query_api.py"
        if is_api_test:
            if _DEPLOYED_API is None:
                item.add_marker(api_skip)
        elif _DEPLOYED_KB is None:
            item.add_marker(kb_skip)


@pytest.fixture(scope="session")
def deployed_kb() -> DeployedKnowledgeBase:
    """Expose the resolved deployed Knowledge_Base identifiers to deployed tests.

    Depending on this fixture guarantees a deployed KB is configured: if it is not,
    the ``skipif`` above already skipped the test, and this fixture defensively skips
    too so it is safe to use directly. Later deployed tests (9.2-9.5) build their
    boto3 clients from the returned object's lazy client helpers.
    """
    if _DEPLOYED_KB is None:
        pytest.skip(SKIP_REASON)
    return _DEPLOYED_KB


@pytest.fixture(scope="session")
def deployed_api() -> DeployedApi:
    """Expose the resolved deployed query API config to the Spec 2 smoke test.

    Depending on this fixture guarantees ``API_BASE_URL`` / ``API_TOKEN`` are
    configured: if they are not, the collection-time skip above already skipped the
    test, and this fixture defensively skips too so it is safe to use directly.
    """
    if _DEPLOYED_API is None:
        pytest.skip(API_SKIP_REASON)
    return _DEPLOYED_API
