# AWS Engineering Constraints

## Cost

The complete assessment must remain below the $20 AWS budget.

Prefer services with:

- pay-per-request pricing,
- no minimum capacity,
- no always-on compute.

Avoid unnecessary persistent infrastructure.

## Forbidden / Avoided Infrastructure

Do not use:

- Amazon OpenSearch Serverless
- dedicated OpenSearch domains
- Amazon SageMaker
- large EC2 instances
- always-on ECS services
- provisioned ML infrastructure

Do not introduce NAT Gateways unless absolutely required.

## Serverless First

Prefer:

API Gateway
+ Lambda
+ S3
+ Bedrock
+ CloudWatch

over persistent compute.

## IAM

Use least-privilege IAM.

Each Lambda should receive only the actions and resources required.

Avoid wildcard permissions such as:

Action: "*"
Resource: "*"

unless AWS requires a wildcard resource for a documented API limitation.

Do not create administrator roles.

Do not modify or escalate the permissions of the candidate IAM identity.

## Secrets

Never commit:

- AWS credentials,
- API tokens,
- account IDs when avoidable,
- secrets,
- private keys.

Use configuration through:

- CDK-generated values,
- environment variables,
- Secrets Manager,

depending on the sensitivity and use case.

## Logging

Use CloudWatch.

Logs should be structured where practical.

Each query request should include or generate a request ID.

Do not log:

- authentication tokens,
- AWS credentials,
- complete secrets.

Avoid logging full sensitive document contents.

## Bedrock

Model and API selection is defined in tech.md.

Before implementing Bedrock calls, verify current:

- model IDs,
- region availability,
- API choice,
- request format,
- IAM permissions,

using AWS official documentation through the configured AWS MCP server.

Do not assume model identifiers from memory.

## CDK

All primary AWS resources must be defined through AWS CDK.

The following must work:

cdk synth

and ideally:

cdk deploy

The project must also document:

cdk destroy

Persistent S3 buckets may require manual cleanup before destruction.

## Tags

Where practical, tag resources with project identification.

Suggested tags:

Project = aws-native-kb-agent
Environment = dev
ManagedBy = CDK

## Documentation Verification

When implementing AWS-specific behavior, prefer official AWS documentation
over model memory.

Use the configured AWS documentation / AWS Knowledge MCP server when
uncertain about:

- AWS service behavior,
- CDK constructs,
- IAM actions,
- Bedrock APIs,
- regional availability,
- quotas,
- pricing,
- security recommendations.

Do not rely on remembered model IDs, deprecated APIs, or assumed service
availability.

AWS documentation establishes what a service supports in general. It does not
establish what a specific AWS account can do. Never treat documented regional
availability as evidence of model access, IAM permissions, quotas, or service
enablement in a particular account. Those must be confirmed against the account
itself, and stated as unverified until they are.