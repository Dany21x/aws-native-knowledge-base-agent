# RAG Engineering Guidelines

## Goal

Implement a small, understandable Retrieval-Augmented Generation pipeline.

Avoid unnecessary agentic behavior.

## Query Pipeline

Retrieval and generation are separate concerns. Retrieval supplies context;
generation is a distinct Bedrock call the application controls.

The conceptual query flow is:

user question
→ retrieval
→ retrieved context
→ grounded prompt
→ Bedrock Converse with GPT-OSS
→ structured answer with sources and a grounding signal

Do not assume that application code must generate query embeddings. Whether the
application embeds the question depends on the selected retrieval backend.

The retrieval backend is selected in architecture.md. The RAG design
specification must document how that backend is used, not re-decide it.

## Documents

Use the included documents under:

`sample-docs/`

Documents should be realistic enough to evaluate retrieval and grounding.

Avoid unnecessarily large datasets.

## Document Preparation

Document preparation must be explicit and documented.

Depending on the selected retrieval backend, parsing, chunking, embeddings, and
indexing may be:

- implemented by the application,
- configured through a managed AWS service,
- or performed through a one-time preparation process.

Do not reimplement capabilities already provided by the selected backend
without a clear reason.

## Metadata

Retrieved content must preserve enough metadata to identify its source.

Where available, retain:

- document identifier,
- source filename,
- section, page, or location,
- retrieved excerpt,
- retrieval score.

Do not invent metadata that the selected backend does not provide.

## Retrieval

Retrieval must return relevant context for the user's question.

The number of retrieved results should be configurable within safe bounds.

Prefer semantic retrieval.

Keep retrieval-specific implementation isolated from the API and UI layers.

Do not add hybrid search, reranking, or query rewriting unless the basic
solution is complete and there is a demonstrated benefit.

## Prompt Grounding

The generation prompt must instruct GPT-OSS to:

- answer only from the retrieved context,
- avoid inventing missing facts,
- state when the context is insufficient.

The model must not silently answer from general world knowledge when the
knowledge base does not support the answer.

## Sources

Every returned source must correspond to content actually retrieved for the
query.

Never generate or fabricate citations.

The application may normalize backend-specific metadata into the documented API
response format.

## Confidence

Confidence represents a retrieval and grounding signal.

It must never be described as a calibrated model probability.

Do not define the exact mathematical formula yet. The calculation will be
selected after observing actual retrieval scores from the deployed knowledge
base, and it must be explainable once chosen.

The README must explain what the confidence or grounding signal represents and
its limitations.

## Insufficient Context

When relevant information cannot be retrieved, the system should return an
explicit insufficient-context response instead of hallucinating an answer.

Insufficient-context handling may use retrieval signals, prompt instructions, or
both.

## Response Model

The RAG domain should provide enough information for an API response similar to:

```json
{
  "answer": "...",
  "confidence": 0.82,
  "sources": [
    {
      "document_id": "...",
      "chunk_id": "...",
      "score": 0.91,
      "excerpt": "..."
    }
  ],
  "metadata": {
    "model": "...",
    "retrieval_strategy": "...",
    "request_id": "...",
    "latency_ms": 1234
  }
}
```

The response must reflect the retrieval and generation technologies actually
used.

## Simplicity

Do not add:

- query rewriting,
- reranking,
- agent loops,
- multi-agent systems,
- conversational memory,
- reflection agents,

unless the required solution is already complete and there is a clearly
demonstrated benefit.