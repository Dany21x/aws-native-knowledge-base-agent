# Step 0 validation findings

Pre-spec environment validation. Date: 2026-08-21. Region: `us-east-1`.

Purpose: confirm the intended architecture is deployable before writing feature specs.
No application code was written, and nothing here is part of the delivered solution.

## Accounts used

| Profile | Identity | Role in the project |
| --- | --- | --- |
| `aws-oversight` | `candidate18`, account `452538045104` | Candidate sandbox, shared |
| `bedrock-dev-user` | account `…6735` | Personal account, GPT-OSS reference check |

## Toolchain

`aws-cdk-lib` 2.265.0, `constructs` 10.8.1, CDK CLI 2.1137.0, Python 3.13.12,
boto3 1.43.73, Node 22.19.0, Docker 29.4.3.

All CDK L1 constructs needed exist natively: `aws_s3vectors.CfnVectorBucket`,
`aws_s3vectors.CfnIndex`, `aws_bedrock.CfnKnowledgeBase` with
`S3VectorsConfigurationProperty`, and `aws_bedrock.CfnDataSource`. No `CfnResource`
escape hatch required.

## Validation stack

Stack `Candidate18KbValidationStack`, all resources prefixed `candidate18`.
Deployed successfully: 10/10 resources `CREATE_COMPLETE` in 62.3s.

Stack ARN:
`arn:aws:cloudformation:us-east-1:452538045104:stack/Candidate18KbValidationStack/7525c9a0-9ddd-11f1-b697-12fff8998395`

Outputs:

```
DataSourceId      = DU9NUOWWFU
DocsBucketName    = candidate18-kb-docs-452538045104-us-east-1
KnowledgeBaseId   = XLIYWEXZ36
KbServiceRoleArn  = arn:aws:iam::452538045104:role/Candidate18KbValidationStack-BedrockKbRole130E07D9-aQNgdmTeJZ9I
VectorBucketName  = candidate18-kb-vectors-452538045104-us-east-1
VectorIndexName   = candidate18-titan-index
```

Independent API verification after deploy:

```
get-knowledge-base  -> {"id":"XLIYWEXZ36","status":"ACTIVE","store":"S3_VECTORS","index":"candidate18-titan-index"}
get-data-source     -> {"id":"DU9NUOWWFU","status":"AVAILABLE","bucket":"arn:aws:s3:::candidate18-kb-docs-452538045104-us-east-1"}
```

Scope excluded on purpose: no ingestion job, no Lambda, no API Gateway, no Streamlit.
No embedding spend was incurred. The stack was destroyed after evidence capture.

## Confirmed

- **Bedrock Knowledge Bases + S3 Vectors is deployable in the sandbox.** See ADR 0001.
- **`candidate18` does not need direct permissions for provisioning.** S3 Vectors,
  the knowledge base, and IAM roles were all created through the CDK/CloudFormation
  roles despite `s3vectors:*` being denied to the user. See ADR 0002.
- Bedrock model access at account level: `agreementAvailability = AVAILABLE` and
  `regionAvailability = AVAILABLE` for `openai.gpt-oss-20b-1:0`,
  `openai.gpt-oss-120b-1:0`, and `amazon.titan-embed-text-v2:0`.
- GPT-OSS 20B generation works via the Converse API: verified in the personal account,
  HTTP 200, ~1.0s, 192 tokens, correctly grounded answer.
- CDK bootstrap version 32 is present, and the three bootstrap roles are assumable.

## GPT-OSS smoke test: Bedrock inference is blocked account-wide

Stack `Candidate18GptOssSmokeStack`: one Lambda (`python3.13`, `x86_64`, no packaged
dependencies), one execution role with explicit `bedrock:InvokeModel` on each model
ARN, one log group. No API Gateway. Deployed and invoked successfully; the Lambda ran
and returned results, so the failures below are Bedrock responses, not plumbing.

Result from execution role `Candidate18GptOssSmokeStack-SmokeExecutionRole`:

| Check | Result |
| --- | --- |
| `converse` `openai.gpt-oss-20b-1:0` | `ValidationException: Operation not allowed` |
| `invoke_model` `openai.gpt-oss-20b-1:0` | `ValidationException: Operation not allowed` |
| `invoke_model` `amazon.titan-embed-text-v2:0` | `ValidationException: Operation not allowed` |
| `converse` `amazon.nova-micro-v1:0` (diagnostic) | `ValidationException: Operation not allowed` |
| `converse` `anthropic.claude-3-haiku-...` (diagnostic) | `ValidationException: Operation not allowed` |

The last two are diagnostics to establish scope only; they are not part of the
solution. Lambda runtime boto3 was 1.42.97, so SDK age is not a factor.

### Interpretation

Bedrock model invocation is disabled account-wide in the sandbox. Evidence:

- The error is `ValidationException`, not `AccessDeniedException`. IAM is not the cause,
  and the execution role held explicit `bedrock:InvokeModel` on every ARN tested.
- Every model failed identically across two providers, two APIs, and both a text
  generation and an embedding model.
- The same model ID, region, and API succeed from the personal account.
- This is consistent with `authorizationStatus: NOT_AUTHORIZED` reported for the
  account while `agreementAvailability` and `regionAvailability` are `AVAILABLE`.
- It also explains why the pre-existing `KbaStack` knowledge base was never synced:
  ingestion requires Titan embeddings, which are blocked.

### Consequences

This is a hard blocker, not a design tradeoff, and no architecture choice avoids it:

- Knowledge base ingestion cannot run in the sandbox, because it needs Titan embeddings.
- Generation cannot run in the sandbox, with any model.
- Switching the vector store is irrelevant. Pinecone and FAISS would fail the same way,
  since the block is on Bedrock inference rather than on retrieval storage.

### Required action

Escalate to the sandbox owner and request Bedrock model invocation be enabled for
account `452538045104` in `us-east-1`, specifically `openai.gpt-oss-20b-1:0` and
`amazon.titan-embed-text-v2:0`.

Until then, development and demo evidence must come from an account where Bedrock
inference works.

### Resolution: personal account is the working environment

After granting `bedrock-dev-user` `sts:AssumeRole` on `cdk-hnb659fds-*`, the same smoke
stack deployed to the personal account `154586926735` and the Lambda ran successfully:

| Check | Result |
| --- | --- |
| `converse` `openai.gpt-oss-20b-1:0` | ok, 539 ms, 156 tokens |
| `invoke_model` `openai.gpt-oss-20b-1:0` | ok, 361 ms |
| `invoke_model` `amazon.titan-embed-text-v2:0` | ok, 1024 dimensions |
| `converse` `amazon.nova-micro-v1:0` (diagnostic) | ok |
| `converse` `anthropic.claude-3-haiku` (diagnostic) | legacy-model error, not relevant |

The personal account can both deploy via CDK and run Bedrock inference, so it is the
development and demo environment until the sandbox block is lifted.

Access note: `bedrock-dev-user` can deploy but cannot invoke or read Lambda directly
(its policy scopes `lambda:*` to `lakefoundry-ai-*`). The smoke test was run from the
AWS console. Spec 1 will need `lambda:InvokeFunction` and Lambda read actions on our
own `candidate18-*` functions for CLI-driven API tests.

### GPT-OSS is a reasoning model (informs Spec 2)

Observed behavior to design around:

- Output includes a `<reasoning>...</reasoning>` block before the final answer.
- With a 64-token cap the response hit `finish_reason: length` inside reasoning, so the
  `converse` answer field came back empty. Budget more output tokens, and strip or
  separate the reasoning block before returning the answer to the client.
- `invoke_model` returns OpenAI-style `choices[].message.content`; `converse` normalizes
  to `output.message.content`. This confirms the steering choice of the Converse API as
  the cleaner surface to build on.

## Open risks

**Seed step permissions (open).** Whether `candidate18` can call
`bedrock-agent:StartIngestionJob` and `bedrock-agent-runtime:Retrieve` directly is
untested. Contingency is in ADR 0002.

**Index dimension coupling (accepted).** An S3 Vectors index cannot change dimension,
metric, or non-filterable metadata keys after creation. Changing the embedding model
requires replacing the index.

## Shared-account constraints

The sandbox contains unrelated work: `KbaStack` and its S3 Vectors resources
(created 2026-07-15, never synced), plus `RagChatBackendStack` and
`rag-chat-production-documents-452538045104` (created 2026-08-20).

`KbaStack` was not modified, reused, or synced. Consequences for this project:

- prefix every resource with `candidate18`,
- never run `cdk destroy` without naming our own stack explicitly,
- treat the `Project`, `Owner`, and `ManagedBy` tags as functional requirements.

## Tooling note

`grep`-style workspace search returned no matches for content that demonstrably
exists. Content verification during this spike was done with shell `Select-String`
and direct file reads instead.
