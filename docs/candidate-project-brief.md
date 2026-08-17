# AWS-Native Knowledge Base Agent Productionization

## Candidate Project Brief 1) Project goal

Build an AWS-native Knowledge Base Agent solution based on the sample RAG project provided here:

*[https://github.com/abhishek-RG/Knowledge-Base-Agent-using-RAG*](https://github.com/abhishek-RG/Knowledge-Base-Agent-using-RAG*)

The sample project should be treated as a reference implementation that shows how a data science or prototype team might build an early RAG application. It includes concepts such as document upload, chunking, embeddings, vector retrieval, source-grounded answers, confidence scoring, and a simple Streamlit user experience.

Your task is to propose and implement a lightweight production-oriented AWS architecture for this kind of solution.

The solution should expose an authenticated API hosted in AWS. A local Streamlit application should be able to call that AWS-hosted agent/API using a token and allow a reviewer to interact with the knowledge base agent from their machine.

This is a practical architecture and engineering exercise. We care more about clean system design, AWS judgment, secure API boundaries, infrastructure-as-code discipline, and clear production-readiness thinking than about building a large or fully polished product.

Please treat this as a scoped take-home project that could reasonably be completed in about 8–12 hours.

### Tooling freedom:

- You may use the sample project as a starting point, fork it, refactor it, or replace parts of it if you explain your decisions.
- You may use AWS-native services such as Amazon Bedrock, Amazon Bedrock Knowledge Bases, Amazon Bedrock AgentCore, Amazon S3, Amazon OpenSearch Serverless, Amazon DynamoDB, AWS Lambda, Amazon API Gateway, Amazon ECS/Fargate, AWS Secrets Manager, Amazon CloudWatch, and AWS CDK.
- You may use AWS CDK in TypeScript or Python. CDK is strongly preferred for this exercise.
- You may use a framework such as LangChain, LangGraph, LlamaIndex, Semantic Kernel, or lightweight custom orchestration.
- You may use AI coding assistants such as Copilot, Cursor, ChatGPT, Claude, or similar tools.

- You should keep cloud usage reasonable. Expensive multi-model, always-on, or high-scale infrastructure is not necessary for a strong submission.
- You should clearly explain what you changed from the sample project and why.
### AWS Environment & Budget Guidelines

To remove the friction of using your own resources, we will provide you with a dedicated IAM user and console credentials to our sandbox AWS environment for this project.

Because this is a shared environment, we ask that you strictly adhere to the following architectural and budget constraints:

- **Strict $20 Budget Limit:** Please architect your solution to be highly cost-effective. Rely on serverless compute (like AWS Lambda or small ECS Fargate tasks) and pay- per-token managed LLMs via Amazon Bedrock. **To keep inference costs near zero,** **please default to highly efficient models like Anthropic Claude 3 Haiku.** Avoid provisioning dedicated, always-on ML infrastructure like Amazon SageMaker.
- **The IAM "Honor System":** To allow you to deploy seamlessly using AWS CDK, your IAM user has been granted the necessary permissions to create and pass execution roles. We operate on an honor system—please do not use these permissions to escalate privileges or bypass the intended resource constraints (e.g., launching large EC2 instances).
- **A Note on Vector Databases:** While the tooling section above mentions Amazon OpenSearch, please **do not** use Amazon OpenSearch Serverless (AOSS) or dedicated OpenSearch domains. AOSS incurs a continuous base-capacity charge that will quickly exhaust the project budget. Instead, please use a budget-friendly alternative for your RAG memory, such as: o An in-memory vector store (like FAISS or ChromaDB) running on ECS or
Lambda *(Highly Recommended)*.

o A third-party free-tier serverless index (like Pinecone) connected via AWS Secrets Manager.

o A micro Amazon RDS PostgreSQL instance running pgvector.

- **Resource Teardown:** Once your evaluation is fully complete and reviewed, please ensure you run cdk destroy (and manually empty any persistent S3 buckets) to leave the environment clean.
### Expected explanation:

- README length: aim for about 2–4 pages. Bullet points are fine.
- Design explanation: include a concise architecture summary and key tradeoffs.

- Infrastructure: explain the CDK stacks and AWS services provisioned.
- API contract: document the available endpoints, authentication method, request/response schema, and local Streamlit connection flow.
- AI/RAG behavior: explain retrieval, prompting, grounding, source citation behavior, and confidence handling.
- AI tools usage: include a short section on how you used coding assistants or LLMs while building the project.
- Evidence: include at least one example run showing a local Streamlit question, the AWS API request, the structured response, and any retrieved sources.
## 2) Business scenario

A data science team has built a promising prototype knowledge base agent. The prototype works locally and demonstrates the value of retrieval-augmented generation, but it is not yet production-ready.

The engineering team now needs to help move the prototype toward a production architecture that is:

- deployable through infrastructure as code,
- accessible through a secure API,
- usable from a lightweight local or internal UI,
- observable enough for debugging and review,
- structured enough to support future production hardening,
- and realistic for enterprise operation.
Your goal is to show how you would take a sample RAG application and turn it into a credible AWS-native engineering solution.

This does not need to be a fully enterprise-hardened system, but it should demonstrate strong engineering judgment and a clear path to production.

## 3) Reference project

Use the following project as the reference sample:

*[https://github.com/abhishek-RG/Knowledge-Base-Agent-using-RAG*](https://github.com/abhishek-RG/Knowledge-Base-Agent-using-RAG*)

The sample demonstrates a knowledge base chatbot pattern with:

- document upload,
- document parsing,
- chunking,
- embedding generation,
- vector search,

- answer generation,
- source citations,
- confidence scoring,
- and a Streamlit-style interaction model.
You are not required to preserve the exact implementation. The sample repository is not a strict template; it is a reference for the kind of prototype an engineering team may receive from a data science team. You may change the application structure, replace FAISS with an AWS-native retrieval option, replace the LLM provider, change the API framework, significantly refactor the code, or simplify the UI if you preserve the core RAG use case and explain your decisions.

The important requirement is that you explain how the prototype concepts map into your AWS architecture.

You should also include a small sample knowledge base document set as part of the final solution. The solution does not need to include a full document ingestion workflow or user- facing upload process. It is acceptable to create or seed a knowledge base with a few sample PDFs, Markdown files, text files, policy documents, FAQs, or other lightweight business documents and use those documents for the production-style demo and evaluation. The sample documents do not need to be large, but they should be realistic enough to demonstrate retrieval, grounding, and source citation behavior.

### Examples of acceptable approaches:

- Amazon Bedrock Knowledge Bases with S3 as the document source and API Gateway/Lambda as the query API.
- A custom RAG service using S3 for documents, a vector store such as OpenSearch Serverless, and Amazon Bedrock for generation.
- A containerized FastAPI service on ECS/Fargate with CDK-managed infrastructure and a local Streamlit client.
- A Lambda-based API for a small scoped implementation, with clear notes on when you would move to containers.
- An Amazon Bedrock AgentCore-based approach for hosting or operating the agent runtime, memory, tools, gateway, or observability components, if the candidate believes it is a good fit and can explain the tradeoffs.
## 4) Required system capabilities

Your solution should demonstrate the following core capabilities:

### A minimum strong submission should include:

- CDK-defined AWS infrastructure.
- An authenticated AWS-hosted API.

- A pre-seeded or sample knowledge base using included sample documents.
- A local Streamlit client that calls the AWS API with a token.
- Structured JSON responses with an answer, sources, and metadata.
- README instructions and at least one successful demo run.
We do not expect a fully hardened production platform within this timeframe. Document ingestion, document management, and user upload workflows are optional extensions and should not be prioritized over the core API, CDK, and Streamlit-to-AWS flow.

1. Infrastructure as Code o Use AWS CDK to define the main AWS resources. o Include clear deployment instructions. o The CDK app should synthesize successfully. o Ideally, it should deploy successfully in a reviewer-owned AWS account,
subject to model/service availability.

2. Authenticated API o Expose an API endpoint in AWS. o Require a token or API authentication mechanism for calls from the local
Streamlit app. o Document how the token is configured and passed. o Avoid hardcoding secrets in source code.

3. Knowledge base query flow o Include or generate a small sample document set for the knowledge base. o Create or seed a knowledge base using those sample documents. o A full document ingestion pipeline or user-facing upload process is not
required. o Accept a user question through an API request. o Retrieve relevant knowledge base context. o Generate a grounded answer. o Return a structured JSON response.

4. Local Streamlit client o Provide a simple local Streamlit app or equivalent lightweight UI. o The local app should connect to the AWS API endpoint using the configured
token. o The app should show the user question, generated answer, confidence or grounding signal, and sources if available.

5. Productionization explanation

o Explain how the sample project would need to change to become production-ready. o Discuss security, deployment, observability, cost, scaling, and operational risks. o Include practical production tradeoffs such as authentication model, rate limiting, private networking, document lifecycle, monitoring, cost controls, logging redaction, model access, and failure handling.

## 5) Suggested architecture

You may choose your own architecture, but a strong submission will usually include some version of the following:

- Local Streamlit client o Runs on the reviewer’s machine. o Reads *API_BASE_URL* and *API_TOKEN* from local environment variables or
Streamlit secrets. o Calls the AWS-hosted query API.

- API layer o Amazon API Gateway or an equivalent AWS-managed entry point. o Token-based authentication using an API key, Lambda authorizer,
Cognito/JWT, or another clearly explained method. o Endpoints such as */health*, */query*, and optionally */ingest*.

- Agent or orchestration layer o AWS Lambda, ECS/Fargate, Amazon Bedrock AgentCore Runtime, or
another AWS compute/agent runtime layer. o Handles request validation, retrieval, prompt construction, LLM invocation, response formatting, and error handling.

- Retrieval layer o Amazon Bedrock Knowledge Bases, OpenSearch Serverless, or another
documented retrieval mechanism. o Should support source-grounded responses.

- Storage layer o Amazon S3 for uploaded/source documents. o Optional metadata store such as DynamoDB.
- Observability layer
### o CloudWatch logs at minimum.

o Optional request IDs, structured logs, latency metrics, cost notes, tracing, or Amazon Bedrock AgentCore observability features.

- Secrets/configuration o AWS Secrets Manager, SSM Parameter Store, CDK context, or environment
variables. o No plaintext production secrets committed to the repository.

You do not need to implement every production feature, but your README should make clear what is implemented versus what is proposed for a production version.

## 6) API contract

Your API should return structured JSON. You may extend the schema, but it should be documented.

### Example request:

{ "question": "What is the refund policy for enterprise customers?", "session_id": "optional-session-id", "top_k": 5 }

### Example response:

{ "answer": "Enterprise customers can request a refund within the documented refund window, subject to contract terms...", "confidence": 0.84, "sources": [ { "document_id": "refund_policy.pdf", "chunk_id": "refund_policy.pdf#chunk-4", "score": 0.91, "excerpt": "Enterprise refund requests must be reviewed..." }], "metadata": { "model": "anthropic.claude-3-5-sonnet", "retrieval_strategy": "bedrock_knowledge_base", "request_id": "abc-123", "latency_ms": 1240 } }

Basic error responses should also be handled and documented:

{ "error": "unauthorized",

"message":

npm install cdk synth cdk deploy

### or the Python equivalent.

Candidates should make a best effort to deploy the solution in AWS. If deployment is not possible due to account, region, model-access, or service-availability constraints, clearly document what works, what is mocked, what can still be tested locally, and what would be needed to complete deployment.

Please also include cleanup instructions, such as *cdk destroy*, and call out any resources that may incur ongoing cost if they are not removed.

## 9) RAG and agent behavior

Your solution should demonstrate a reasonable knowledge base query pattern.

### At minimum, document:

- what sample documents are included in the final solution,
- how those documents are used to create or seed the knowledge base,
- whether document ingestion is intentionally out of scope,
- how text is chunked or indexed,
- how retrieval is performed,
- how the prompt is constructed,
- how the answer is grounded in retrieved context,
- how sources are returned,
- and how confidence or uncertainty is represented.
You may implement a simple one-step RAG pipeline or a more agentic workflow.

### Examples of optional components:

- query rewriting,
- retrieval confidence scoring,
- answer quality validation,
- citation checking,
- fallback response when context is insufficient,
- conversation memory,
- or human-review flags.
Keep the implementation simple and explainable. A clear small system is better than a large unfinished system.

## 10) Demo expectations

Your submission should demonstrate the following flow:

1. Deploy or synthesize the AWS infrastructure using CDK.
2. Create or verify the knowledge base that uses the included sample documents.
3. Configure the local environment with API URL and token.
4. Start the local Streamlit app.
5. Ask a question through the local UI.
6. Show that the request is sent to the AWS-hosted API.
7. Return and display the answer, sources, and metadata.
8. Show logs or request IDs that help debug the flow.
A complete demo may be a README walkthrough, screenshots, short screen recording, or notebook-style evidence.

## 11) Evaluation

### Please include a lightweight evaluation section.

This does not need to be a full ML benchmark. A simple table is enough.

Include at least 5–10 sample questions and assess:

- whether the answer was grounded in the retrieved documents,
- whether the answer included useful sources,
- whether the confidence or uncertainty looked reasonable,
- whether the API behaved correctly,
- and whether the local Streamlit client handled the response cleanly.
### Please include:

- at least a few examples where the system performs well,
- at least 2 examples where retrieval or generation was weak, ambiguous, or incomplete,
- and a short reflection on what you would improve next.
Please also include at least one basic test, script, or documented command that validates the query API contract, authentication behavior, and a successful sample query. A full test suite is not required.

## 12) What we’re evaluating

### We care most about:

- Architecture judgment: sensible AWS service choices and clear production path.

- Infrastructure quality: usable CDK, clear stacks, reproducible setup, practical IAM/security decisions.
- API design: clean request/response schema, authentication, error handling, and local client integration.
- RAG design: grounded responses, useful retrieval, sources, and uncertainty handling.
- Production thinking: observability, cost, scaling, deployment, secrets, and operational tradeoffs.
- Code quality: readable structure, minimal unnecessary complexity, clear setup instructions.
- Communication: README clarity, assumptions, tradeoffs, and explanation of changes from the sample project.
### We are not evaluating:

- a highly polished UI,
- perfect retrieval quality,
- exhaustive AWS production hardening,
- use of one specific framework,
- or building a large-scale enterprise system in a take-home timeframe.
## 13) Review rubric

### We will review submissions primarily on:

- AWS architecture clarity.
- CDK and infrastructure-as-code quality.
- API design, authentication, and error handling.
- Local Streamlit-to-AWS integration.
- Knowledge base setup using included sample documents.
- RAG grounding, source handling, and uncertainty behavior.
- Production-readiness thinking around security, observability, cost, scaling, and operations.
- Code quality, reproducibility, and README clarity.
The strongest submissions will clearly separate what is implemented for the take-home from what would be added for a production deployment.

## 14) Deliverables

Please submit a GitHub repository or ZIP file containing:

1. Working solution code

o o o o

2. o o o o o o
3. README o o o o o o o o o o o o o
4. o o o
5. o o
AWS service/API code. CDK infrastructure code. Local Streamlit app or equivalent lightweight client. Sample knowledge base documents used for demo and evaluation, preferably in a */sample-docs* or equivalent folder.

Local setup. Required environment variables. CDK synth/deploy commands. Streamlit startup command. Example API call using curl or Postman. Cleanup instructions, including how to tear down AWS resources and avoid ongoing cost.

Architecture summary.

Diagram or text-based architecture flow.

Explanation of AWS services used, including whether Amazon Bedrock AgentCore was considered or used. API contract. Authentication approach. RAG/agent behavior. Description of the included sample documents and how they are used in the knowledge base. Clear statement that a full document ingestion workflow is not required, unless the candidate chooses to add one as an optional extension. Changes made from the sample project. AI tools used during development. Assumptions and known limitations. Whether data is sent to external APIs or only AWS services. Basic testing or validation approach for the API contract, authentication behavior, and one successful sample query.

At least one successful query from local Streamlit to AWS API. Example request/response JSON. Screenshot, logs, or short walkthrough.

Simple quality assessment. Good examples.

### Run instructions

### Evidence of execution

### Evaluation summary

o Failure or disagreement examples. o Improvement plan.

## 15) Optional extensions

These are optional and should only be attempted if time allows:

- CI/CD pipeline for CDK deployment.
- Separate dev/prod environments.
- Cognito or enterprise SSO integration.
- Streaming responses from the API to Streamlit.
- Upload or ingestion endpoint for new documents.
- Admin workflow for document management.
- DynamoDB-backed chat/session history.
- CloudWatch dashboard or alarms.
- Tracing with AWS X-Ray or OpenTelemetry.
- Guardrails or safety filters.
- Human feedback collection.
- Cost controls and token usage tracking.
- Automated integration tests for the API.
- Load testing notes or scaling analysis.
## 16) Closing note

The goal of this project is to show how you think about taking a useful AI prototype and moving it toward a production AWS architecture.

### A strong submission will be:

- easy to deploy or review,
- secure enough for a realistic demo,
- clear about architecture and tradeoffs,
- grounded in practical AWS choices,
- transparent about what is implemented versus what is proposed,
- and thoughtful about how a data science prototype becomes an engineering-owned production service.
Do not over-engineer the solution. A small, clean, well-explained implementation is better than a large unfinished one.