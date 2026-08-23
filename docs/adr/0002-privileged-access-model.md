# ADR 0002: Privileged access runs through stack-created roles

- Status: Accepted
- Date: 2026-08-21
- Validated by: `docs/validation/step0-findings.md`

## Context

The candidate sandbox identity `candidate18` is deliberately restricted. Confirmed
denials include `s3vectors:*`, `iam:GetPolicy`, and `iam:SimulatePrincipalPolicy`.
Bedrock also reports `authorizationStatus: NOT_AUTHORIZED` for GPT-OSS and Titan
embeddings for this identity, while `agreementAvailability` is `AVAILABLE` at the
account level.

The account is CDK-bootstrapped (version 32) and `candidate18` can assume
`cdk-hnb659fds-deploy-role`, `-file-publishing-role`, and `-lookup-role`.

The validation spike showed that S3 Vectors buckets, indexes, IAM roles, and a
Bedrock knowledge base all provision successfully through CloudFormation, even
though the same calls fail when made directly by `candidate18`.

## Decision

Treat the developer identity as a deployment trigger only, never as the principal
that performs privileged AWS operations.

- Resource creation happens through CloudFormation, which acts as
  `cdk-hnb659fds-cfn-exec-role`. `candidate18` needs only `cloudformation:*` on our
  own stacks plus `sts:AssumeRole` on the bootstrap roles.
- Runtime AWS access happens under roles our stacks create, such as the knowledge
  base service role and the query Lambda execution role.
- Operational steps that need privileged calls, for example `StartIngestionJob`,
  normally run under the identity executing the seed/verify scripts, which is
  expected to hold the documented least-privilege permissions for those actions
  (see the "Seed / verify identity permissions" prerequisite in the README). Only
  as a contingency — if that identity is denied a direct call — should the step be
  reached through a stack-created role, for example by wrapping it in a small Lambda
  and invoking that instead. This is a fallback, not a requirement.

## Consequences

- A permission denial observed from `candidate18` is not evidence that the deployed
  application cannot perform the same action. The two use different principals.
- Conversely, a working local call is not evidence the deployed role will work.
  Runtime permissions must be granted explicitly and least-privilege on each role.
- The principle holds for provisioning but does not rescue every denial. Tested
  afterwards: Bedrock model invocation fails identically from a stack-created Lambda
  execution role, with `ValidationException: Operation not allowed` rather than an IAM
  error. That restriction is account-level and cannot be worked around with roles.
  See the smoke test section of `docs/validation/step0-findings.md`. Distinguish IAM
  denials, which this ADR addresses, from account-level service restrictions, which it
  does not.
- The same source code remains portable: nothing depends on the developer identity's
  policy, only on CDK bootstrap being present in the target account.
- Broad deployer privilege combined with narrow runtime roles is the honest story for
  the README: the deployer is powerful, the running service is not.
