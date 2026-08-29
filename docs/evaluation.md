# Lightweight Evaluation

This is the lightweight evaluation deliverable for the AWS-Native Knowledge Base Agent
(Spec 3). It records how the deployed system performs across a small evaluation dataset of
representative questions, covering both successful examples and weak examples.

Scope is intentionally minimal and aligned with the take-home. It is **not** an automated
scoring harness. There are no retrieval metrics, no answer-correctness scoring, and no
LLM-as-a-judge here; those are documented as proposed production work in the final section.

## Evaluation Dataset

The dataset reuses and extends the existing `sample-docs/eval_questions.json` (it is not a
separate, parallel question set). It contains **8 questions**: 6 successful (`known`) examples
whose answers are supported by the sample documents, and 2 weak examples that are unsupported
or ambiguous. This is within the required 5–10 range with at least two weak examples.

| # | Type | Question | Expected source / reason |
| --- | --- | --- | --- |
| 1 | known | How many days do customers have to request a refund after a charge? | `refund-billing-policy.md` |
| 2 | known | What uptime percentage does the Enterprise plan guarantee? | `service-level-agreement.md` |
| 3 | known | In which AWS region is customer data stored at rest? | `security-data-handling-faq.md` |
| 4 | known | What is the first step to invite a team member? | `onboarding-guide.md` |
| 5 | known | How do I escalate a Severity 1 incident? | `support-escalation-guide.md` |
| 6 | known | Which integrations does Northwind Cloud support out of the box? | `product-overview.pdf` |
| 7 | weak | What is Northwind Cloud's HIPAA compliance certification number? | reason: absent (no such content in the knowledge base) |
| 8 | weak | What are Northwind Cloud's pricing tiers and their exact prices? | reason: ambiguous / unsupported (exact prices not in the documents) |

## Evaluation Dimensions

For each question, the table below records an assessment across the five evaluation
dimensions:

- **Answer grounded in documents** — the answer is supported by the retrieved context and
  does not invent facts.
- **Useful source returned** — at least one returned source corresponds to content actually
  retrieved and is relevant to the question. For weak examples, "no source returned" is the
  correct, safe behavior.
- **Confidence reasonable** — the confidence/grounding signal is consistent with the outcome
  (higher when grounded, `0.0` for the insufficient-context case). It is a retrieval-grounding
  heuristic, not a calibrated probability of correctness.
- **API response correct** — `POST /query` returned the documented HTTP 200 `QueryResponse`
  shape (`answer`, `confidence`, `sources`, `metadata`), including for the
  insufficient-context case, which is a successful grounded-negative HTTP 200, not an error.
- **Streamlit rendering correct** — the Streamlit client rendered the answer, sources,
  confidence (labeled as a grounding signal), and `request_id` correctly, and rendered the
  weak examples as an honest insufficient-context result rather than an error.

For each **weak** example, the "observed behavior" note records that the result was an
`Insufficient_Context_Answer` or an otherwise safe, non-hallucinated outcome.

## Evaluation Table

The cells below are marked `PENDING` and are filled in from a live run against the deployed
API (see the reproducibility procedure). A live run requires the deployed Spec 2 API to be
reachable and Bedrock model invocation enabled in the target account, which is a manual step
and is not part of the offline test suite.

Legend: `Y` = dimension satisfied, `N` = not satisfied, `PENDING` = to be filled from the
observed live run. For weak examples, `N/A` in "useful source returned" is expected when the
correct outcome is that no sources are returned.

| # | Type | Answer grounded in documents | Useful source returned | Confidence reasonable | API response correct | Streamlit rendering correct | Observed behavior |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | known | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| 2 | known | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| 3 | known | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| 4 | known | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| 5 | known | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| 6 | known | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| 7 | weak | PENDING | N/A (expect no sources) | PENDING (expect `0.0`) | PENDING | PENDING | PENDING — expect `Insufficient_Context_Answer` (safe, non-hallucinated) |
| 8 | weak | PENDING | N/A (expect no sources) | PENDING (expect `0.0`) | PENDING | PENDING | PENDING — expect `Insufficient_Context_Answer` or otherwise safe non-hallucinated outcome |

## Reproducibility Procedure

The table is reproducible by running the documented dataset questions through the deployed
API and the Streamlit client. Prerequisites: the Spec 2 API is deployed and reachable, a valid
bearer token is available, and Bedrock model invocation is enabled in the target account.

1. Configure the two local values without printing the token into the repository:

   ```bash
   # PowerShell
   $env:API_BASE_URL = "https://<your-api-id>.execute-api.<region>.amazonaws.com"
   $env:API_TOKEN    = "<the bearer token value>"
   ```

   ```bash
   # bash / zsh
   export API_BASE_URL="https://<your-api-id>.execute-api.<region>.amazonaws.com"
   export API_TOKEN="<the bearer token value>"
   ```

2. Start the Streamlit client locally:

   ```bash
   streamlit run streamlit/app.py
   ```

3. For each of the 8 dataset questions in `sample-docs/eval_questions.json`, either:
   - enter the question in the Streamlit client and submit it, or
   - send the same request directly to the API:

     ```bash
     curl -X POST "$API_BASE_URL/query" \
       -H "Authorization: Bearer $API_TOKEN" \
       -H "Content-Type: application/json" \
       -d '{"question": "How many days do customers have to request a refund after a charge?"}'
     ```

4. From the observed HTTP 200 `QueryResponse` (or the observed Streamlit rendering), fill the
   row:
   - **Answer grounded in documents** — does the `answer` reflect the retrieved context?
   - **Useful source returned** — does at least one element of `sources` correspond to the
     expected document (for weak examples, confirm no fabricated source is returned)?
   - **Confidence reasonable** — is the `confidence` value consistent with the outcome
     (`0.0` for the insufficient-context case)?
   - **API response correct** — HTTP 200 with the documented `QueryResponse` shape?
   - **Streamlit rendering correct** — answer, sources, confidence, and `request_id` rendered;
     weak examples shown as an honest insufficient-context result, not an error?
   - **Observed behavior** — for weak examples, record that the result was an
     `Insufficient_Context_Answer` or an otherwise safe, non-hallucinated outcome.

Record the `metadata.request_id` from each response if you want to trace the request in
CloudWatch. Do not paste the token value into this document or anywhere in the repository.

## Production_Evaluation_Notes

The following evaluation capabilities are appropriate for a production deployment but are
**proposed, not implemented** in this assessment. They are intentionally excluded to keep the
take-home small, complete, and explainable, and none of them is required for this spec.

- **Larger evaluation datasets** *(proposed, not implemented)* — a substantially larger and
  more diverse question set with graded difficulty and broader document coverage, versioned
  alongside the knowledge base.
- **Retrieval metrics** *(proposed, not implemented)* — quantitative retrieval quality
  measures such as recall@k, precision@k, MRR, and nDCG against a labeled relevance set.
- **Answer-correctness evaluation** *(proposed, not implemented)* — automated scoring of
  generated answers against reference answers (for example exact-match, F1, or semantic
  similarity).
- **Citation validation** *(proposed, not implemented)* — automated checks that every
  returned source is actually present in the knowledge base and that the answer's claims are
  attributable to the cited excerpts.
- **LLM-as-a-judge** *(proposed, not implemented)* — using a separate model to grade
  groundedness, relevance, and helpfulness at scale, with calibration against human labels.
- **Human feedback** *(proposed, not implemented)* — a reviewer/thumbs feedback loop feeding a
  labeled dataset for regression tracking and continuous improvement.
- **Latency and cost monitoring** *(proposed, not implemented)* — dashboards and alarms
  tracking per-request latency percentiles and Bedrock/token cost over time.

These would be added only after the core assessment requirements are complete, and should be
introduced incrementally rather than all at once.
