"""Offline template assertions for Query_Stack least-privilege and cost (task 7.3).

These verify **Correctness Property 6** from ``.kiro/specs/rag-query-api/design.md``
against the synthesized ``Candidate18RagQueryStack`` CloudFormation template — no
deployed resources and no AWS credentials required. They reuse the session-scoped
``query_synth_template`` fixture from ``tests/conftest.py``.

Property 6 (two parts):

1. **Least privilege (Req 13.5)** — no IAM policy statement created by the stack
   pairs a wildcard action (``*``) with a wildcard resource (``*``). A scoped action
   on a wildcard resource (where an AWS API requires it) is allowed; the forbidden
   case is specifically ``Action == "*"`` AND ``Resource == "*"`` in the same
   ``Allow`` statement.

2. **Cost / forbidden infrastructure (Req 16.2, 16.3)** — none of the forbidden
   always-on / provisioned resource types appear in the template (OpenSearch
   Serverless, OpenSearch domains, SageMaker, EC2 instances, always-on ECS services,
   NAT Gateways).

A third, cheap-and-useful check (aligned with Req 16.1) asserts the stack only uses
pay-per-request service resource types.

Requirements: 13.5, 16.1, 16.2, 16.3. Design reference:
``.kiro/specs/rag-query-api/design.md`` ("Correctness Properties", "Query_Stack").
"""

from __future__ import annotations

from typing import Any

import pytest
from aws_cdk.assertions import Template

# Every test in this module belongs to the offline scope (Req 19.1). Applied at module
# scope so the whole file is selectable with ``-m offline``.
pytestmark = pytest.mark.offline


# CloudFormation resource types that must NEVER appear in the template. These are the
# forbidden always-on / provisioned services from aws-constraints.md and Req 16.2/16.3.
_FORBIDDEN_RESOURCE_TYPES: tuple[str, ...] = (
    "AWS::OpenSearchServerless::Collection",
    "AWS::OpenSearchServerless::SecurityPolicy",
    "AWS::OpenSearchServerless::AccessPolicy",
    "AWS::OpenSearchServerless::VpcEndpoint",
    "AWS::OpenSearchService::Domain",
    "AWS::SageMaker::Domain",
    "AWS::SageMaker::NotebookInstance",
    "AWS::SageMaker::Endpoint",
    "AWS::SageMaker::EndpointConfig",
    "AWS::SageMaker::Model",
    "AWS::EC2::Instance",
    "AWS::ECS::Service",
    "AWS::EC2::NatGateway",
)

# The complete set of resource types the pay-per-request Query_Stack is expected to
# use: API Gateway v2, Lambda, Secrets Manager, CloudWatch Logs, and IAM. Anything
# outside this set would signal an accidental (and likely provisioned-capacity)
# service creeping in. This is intentionally a prefix allow-list so incidental
# CDK-managed helper types under these namespaces are tolerated.
_ALLOWED_TYPE_PREFIXES: tuple[str, ...] = (
    "AWS::ApiGatewayV2::",
    "AWS::Lambda::",
    "AWS::SecretsManager::",
    "AWS::Logs::",
    "AWS::IAM::",
    # CDK metadata / custom-resource plumbing that carries no provisioned capacity.
    "AWS::CDK::Metadata",
)


def _as_list(value: Any) -> list[Any]:
    """Normalize a scalar-or-list IAM field into a list for uniform inspection."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _iter_policy_statements(template: Template) -> list[tuple[str, dict]]:
    """Yield ``(source, statement)`` for every IAM statement synthesized by the stack.

    Covers both standalone ``AWS::IAM::Policy`` documents and any inline ``Policies``
    attached directly to ``AWS::IAM::Role`` resources, so no statement escapes the
    least-privilege check.
    """
    statements: list[tuple[str, dict]] = []

    for logical_id, resource in template.find_resources("AWS::IAM::Policy").items():
        doc = resource.get("Properties", {}).get("PolicyDocument", {})
        for stmt in _as_list(doc.get("Statement")):
            if isinstance(stmt, dict):
                statements.append((f"Policy/{logical_id}", stmt))

    for logical_id, resource in template.find_resources("AWS::IAM::Role").items():
        for policy in _as_list(resource.get("Properties", {}).get("Policies")):
            if not isinstance(policy, dict):
                continue
            doc = policy.get("PolicyDocument", {})
            for stmt in _as_list(doc.get("Statement")):
                if isinstance(stmt, dict):
                    statements.append((f"Role/{logical_id}", stmt))

    return statements


def _pairs_wildcard_action_and_resource(stmt: dict) -> bool:
    """True iff an ``Allow`` statement pairs action ``*`` with resource ``*``.

    A scoped action on a wildcard resource is allowed (some AWS APIs require it); the
    forbidden pairing is specifically ``Action`` containing ``*`` AND ``Resource``
    containing ``*`` in the same allow statement (Req 13.5).
    """
    if stmt.get("Effect") != "Allow":
        return False
    actions = _as_list(stmt.get("Action"))
    resources = _as_list(stmt.get("Resource"))
    return "*" in actions and "*" in resources


def test_no_wildcard_action_with_wildcard_resource(query_synth_template: Template) -> None:
    """Property 6a: no stack policy grants Action ``*`` on Resource ``*`` (Req 13.5)."""
    offenders = [
        source
        for source, stmt in _iter_policy_statements(query_synth_template)
        if _pairs_wildcard_action_and_resource(stmt)
    ]
    assert not offenders, (
        "least-privilege violation: statement(s) pair Action '*' with Resource '*': "
        f"{offenders}"
    )


@pytest.mark.parametrize("resource_type", _FORBIDDEN_RESOURCE_TYPES)
def test_forbidden_service_absent(query_synth_template: Template, resource_type: str) -> None:
    """Property 6b: no forbidden always-on/provisioned service appears (Req 16.2, 16.3)."""
    query_synth_template.resource_count_is(resource_type, 0)


def test_only_pay_per_request_service_types(query_synth_template: Template) -> None:
    """Property 6c (Req 16.1): every resource type is a pay-per-request service.

    Guards against a provisioned-capacity service slipping in even if it is not on the
    explicit forbidden list above.
    """
    resources = query_synth_template.to_json().get("Resources", {})
    assert resources, "expected the Query_Stack to synthesize at least one resource"

    unexpected = sorted(
        {
            body.get("Type", "")
            for body in resources.values()
            if not any(body.get("Type", "").startswith(p) for p in _ALLOWED_TYPE_PREFIXES)
        }
    )
    assert not unexpected, (
        "unexpected (possibly provisioned-capacity) resource type(s) in the "
        f"Query_Stack template: {unexpected}"
    )
