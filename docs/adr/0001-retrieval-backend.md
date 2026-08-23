# ADR 0001: Retrieval backend

- Status: Accepted
- Date: 2026-08-21
- Validated by: `docs/validation/step0-findings.md`

## Context

The solution needs semantic retrieval over a small, pre-seeded document set, inside
a $20 budget, in a shared candidate sandbox account (`452538045104`, `us-east-1`).

Amazon OpenSearch Serverless and dedicated OpenSearch domains are excluded by the
assessment because of their continuous base-capacity charge.

Two account-level facts shaped the decision:

- The candidate IAM identity `candidate18` is denied `s3vectors:*` directly, which
  initially appeared to rule out Amazon S3 Vectors.
- GPT-OSS models do not support the Bedrock Knowledge Bases generation feature, so
  `RetrieveAndGenerate` cannot be used with the mandated model.

## Decision

Use **Amazon Bedrock Knowledge Bases with Amazon S3 Vectors** as the vector store.

Retrieval and generation stay separate: the application calls the knowledge base
`Retrieve` API for context, then makes its own Bedrock `Converse` call to GPT-OSS.

The knowledge base owns parsing, chunking, and embedding. Chunking is `FIXED_SIZE`
at 250 max tokens with 20% overlap. Embeddings use `amazon.titan-embed-text-v2:0`
at 1024 dimensions, cosine distance, `float32`.

## Alternatives considered

**Amazon S3 Vectors queried directly, without Bedrock Knowledge Bases.** Rejected:
we would own chunking, embedding, and ingestion code for no functional gain.

**Pinecone serverless free tier via Bedrock Knowledge Bases.** Seriously considered
while `s3vectors` appeared blocked, and explicitly sanctioned by the brief. Rejected
for the current implementation because it sends document text outside AWS, requires a
third-party account and API key that a reviewer would also need, and weakens the
"AWS-native" premise. Retained as the first fallback: switching is a change to one
CloudFormation property plus a Secrets Manager secret.

**FAISS with a pre-built index on Lambda.** Recommended by the brief and the cheapest
option, but it removes managed ingestion and requires a separate code path. Retained
as the last-resort fallback.

## Consequences

- The vector store is fully CDK-managed; no manual console steps.
- Retrieval is semantic only. S3 Vectors does not support hybrid search, which is
  acceptable given steering already defers hybrid search and reranking.
- `Retrieve` returns a per-result `score`, which is the input to the grounding signal.
  The exact confidence formula stays undefined until real scores are observed.
- Retrieval stays behind the RAG domain interface, so the fallback ladder
  (Pinecone, then FAISS) can be taken without touching the API contract or client.
