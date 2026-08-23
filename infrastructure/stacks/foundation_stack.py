"""Knowledge base foundation stack (Spec 1).

Promotes the validated Step 0 spike (``validation_stack.py``) into a named,
configurable ``Foundation_Stack``. It provisions the source-document bucket, the
Amazon S3 Vectors store (bucket + index), a least-privilege Bedrock service role,
and the Amazon Bedrock Knowledge Base plus its S3 data source. Ingestion and
retrieval are out of scope here; they live in ``scripts/`` (design Decision 1).

Everything account/region/model-specific is derived from ``FoundationConfig``
(``src/common/config.py``) and the shared constants (``src/common/constants.py``),
so nothing that already lives in configuration is hardcoded here (Req 8.1-8.3,
12.1). The only intentional behavior change from the spike is the data source
``DataDeletionPolicy`` (RETAIN -> DELETE) for clean teardown (design Decision 4).

Requirements: 1.x-4.x, 6.2, 7.1, 8.x, 9.x, 10.1, 10.2, 11.x, 12.1.
Design reference: ``.kiro/specs/knowledge-base-foundation/design.md``.
"""

from __future__ import annotations

import os

from aws_cdk import CfnOutput, RemovalPolicy, Stack, Tags
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3vectors as s3vectors
from constructs import Construct

from src.common.config import FoundationConfig
from src.common.constants import NON_FILTERABLE_METADATA_KEYS, PROJECT_TAGS

# S3 bucket names are capped at 63 characters. The docs bucket name embeds the
# account id and region, so it is the longest settable name; we assert it at synth.
_S3_BUCKET_NAME_MAX_LENGTH = 63


class Candidate18KbFoundationStack(Stack):
    """Foundation resources for the S3 Vectors backed Bedrock knowledge base.

    Provisions exactly six foundation resources: Docs_Bucket, Vector_Bucket,
    Vector_Index, KB_Service_Role, Knowledge_Base, and Data_Source. All settable
    names are prefixed ``candidate18`` for isolation in the shared account.
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # --------------------------------------------------------------
        # Configuration (Req 8.1-8.6, 10.2)
        # --------------------------------------------------------------
        # Resolve account/region from the CDK environment so derived resource
        # names are concrete strings at synth time (Req 8.2). ``self.account`` /
        # ``self.region`` are populated from the stack ``env`` after super().
        # ``FoundationConfig.from_context`` reads CDK context then env vars; we
        # inject the resolved account/region as env so the config's account/region
        # are concrete rather than unresolved CDK tokens. Any ValidationError or
        # missing-value error propagates, halting synthesis with no template
        # (Req 8.5, 8.6, 10.2).
        resolved_env = dict(os.environ)
        resolved_env.setdefault("CDK_DEFAULT_ACCOUNT", self.account)
        resolved_env.setdefault("CDK_DEFAULT_REGION", self.region)
        config = FoundationConfig.from_context(
            context=self.node.try_get_context("foundation") or {},
            env=resolved_env,
        )

        # Fail synth early with a clear naming-length error rather than emitting a
        # template that CloudFormation would later reject (Req 1.1, 10.2).
        docs_bucket_name = config.docs_bucket_name
        if len(docs_bucket_name) > _S3_BUCKET_NAME_MAX_LENGTH:
            raise ValueError(
                "Derived Docs_Bucket name exceeds the S3 63-character limit "
                f"({len(docs_bucket_name)} chars): {docs_bucket_name!r}. "
                "Shorten the resource prefix, account, or region configuration."
            )

        # --------------------------------------------------------------
        # Source documents (Req 1.1-1.6)
        # --------------------------------------------------------------
        docs_bucket = s3.Bucket(
            self,
            "DocsBucket",
            bucket_name=docs_bucket_name,
            encryption=s3.BucketEncryption.S3_MANAGED,  # SSE-S3 (Req 1.2)
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,  # all four flags (Req 1.3)
            enforce_ssl=True,  # deny non-TLS requests (Req 1.4)
            removal_policy=RemovalPolicy.DESTROY,  # (Req 1.5)
            auto_delete_objects=True,  # empty a non-empty bucket on teardown (Req 1.6)
        )

        # --------------------------------------------------------------
        # Vector store (Req 2.1-2.8)
        # --------------------------------------------------------------
        vector_bucket = s3vectors.CfnVectorBucket(
            self,
            "VectorBucket",
            vector_bucket_name=config.vector_bucket_name,
        )
        vector_bucket.apply_removal_policy(RemovalPolicy.DESTROY)  # (Req 2.7)

        vector_index = s3vectors.CfnIndex(
            self,
            "VectorIndex",
            index_name=config.index_name,
            vector_bucket_name=config.vector_bucket_name,
            data_type="float32",  # (Req 2.4)
            dimension=config.embedding_dimensions,  # 1024, fixed (Req 2.3)
            distance_metric="cosine",  # (Req 2.5)
            # Bedrock stores chunk text and metadata on each vector. Marking these
            # non-filterable keeps them outside the filterable-metadata size limit.
            # The index is immutable once created, so these values are fixed (Req 2.6).
            metadata_configuration=s3vectors.CfnIndex.MetadataConfigurationProperty(
                non_filterable_metadata_keys=list(NON_FILTERABLE_METADATA_KEYS),
            ),
        )
        vector_index.add_dependency(vector_bucket)
        vector_index.apply_removal_policy(RemovalPolicy.DESTROY)  # (Req 2.7)

        # --------------------------------------------------------------
        # Knowledge base service role (Req 3.1-3.7)
        # --------------------------------------------------------------
        # Trusted only by the Bedrock service principal, with confused-deputy
        # conditions binding assumption to this account and this account's
        # knowledge-base ARNs (Req 3.1, 3.2, 3.7).
        kb_role = iam.Role(
            self,
            "BedrockKbRole",
            description=(
                f"{config.resource_prefix} Bedrock Knowledge Bases service role "
                "(least-privilege, S3 Vectors backed)"
            ),
            assumed_by=iam.ServicePrincipal(
                "bedrock.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": config.account},
                    "ArnLike": {
                        "aws:SourceArn": (
                            f"arn:aws:bedrock:{config.region}:{config.account}"
                            ":knowledge-base/*"
                        )
                    },
                },
            ),
        )

        # Each statement is scoped to exactly one resource; no wildcard action is
        # ever paired with a wildcard resource (Req 3.6).
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="InvokeEmbeddingModel",
                actions=["bedrock:InvokeModel"],
                resources=[config.embedding_model_arn],  # (Req 3.3)
            )
        )
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="S3VectorsIndexAccess",
                actions=[
                    "s3vectors:PutVectors",
                    "s3vectors:GetVectors",
                    "s3vectors:DeleteVectors",
                    "s3vectors:QueryVectors",
                    "s3vectors:GetIndex",
                ],
                resources=[config.index_arn],  # (Req 3.4)
            )
        )
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="ListSourceBucket",
                actions=["s3:ListBucket"],
                resources=[docs_bucket.bucket_arn],  # (Req 3.5)
            )
        )
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="ReadSourceObjects",
                actions=["s3:GetObject"],
                # bucket ARN + "/*"; no write/delete/config actions granted (Req 3.5)
                resources=[docs_bucket.arn_for_objects("*")],
            )
        )

        # --------------------------------------------------------------
        # Knowledge base + data source (Req 4.1-4.7)
        # --------------------------------------------------------------
        knowledge_base = bedrock.CfnKnowledgeBase(
            self,
            "KnowledgeBase",
            name=f"{config.resource_prefix}-kb",
            description="S3 Vectors backed knowledge base for the sample document set.",
            role_arn=kb_role.role_arn,
            knowledge_base_configuration=bedrock.CfnKnowledgeBase.KnowledgeBaseConfigurationProperty(
                type="VECTOR",
                vector_knowledge_base_configuration=bedrock.CfnKnowledgeBase.VectorKnowledgeBaseConfigurationProperty(
                    embedding_model_arn=config.embedding_model_arn,
                    embedding_model_configuration=bedrock.CfnKnowledgeBase.EmbeddingModelConfigurationProperty(
                        bedrock_embedding_model_configuration=bedrock.CfnKnowledgeBase.BedrockEmbeddingModelConfigurationProperty(
                            dimensions=config.embedding_dimensions,  # 1024 (Req 4.2)
                            embedding_data_type=config.embedding_data_type,  # FLOAT32 (Req 4.2)
                        )
                    ),
                ),
            ),
            storage_configuration=bedrock.CfnKnowledgeBase.StorageConfigurationProperty(
                type="S3_VECTORS",  # (Req 4.1)
                s3_vectors_configuration=bedrock.CfnKnowledgeBase.S3VectorsConfigurationProperty(
                    vector_bucket_arn=config.vector_bucket_arn,
                    index_name=config.index_name,
                ),
            ),
        )
        knowledge_base.add_dependency(vector_index)
        knowledge_base.node.add_dependency(kb_role)

        data_source = bedrock.CfnDataSource(
            self,
            "DataSource",
            knowledge_base_id=knowledge_base.attr_knowledge_base_id,
            name=f"{config.resource_prefix}-kb-doc-source",
            # Spec 1 uses DELETE (spike used RETAIN) so ingested vectors are removed
            # on teardown for a clean destroy (design Decision 4).
            data_deletion_policy="DELETE",
            data_source_configuration=bedrock.CfnDataSource.DataSourceConfigurationProperty(
                type="S3",  # (Req 4.3)
                s3_configuration=bedrock.CfnDataSource.S3DataSourceConfigurationProperty(
                    bucket_arn=docs_bucket.bucket_arn,
                ),
            ),
            vector_ingestion_configuration=bedrock.CfnDataSource.VectorIngestionConfigurationProperty(
                chunking_configuration=bedrock.CfnDataSource.ChunkingConfigurationProperty(
                    chunking_strategy="FIXED_SIZE",  # (Req 4.4)
                    fixed_size_chunking_configuration=bedrock.CfnDataSource.FixedSizeChunkingConfigurationProperty(
                        max_tokens=config.chunk_max_tokens,  # 250 (Req 4.4)
                        overlap_percentage=config.chunk_overlap_percent,  # 20 (Req 4.4)
                    ),
                )
            ),
        )
        data_source.add_dependency(knowledge_base)

        # --------------------------------------------------------------
        # Tags (Req 9.1-9.5)
        # --------------------------------------------------------------
        # Applied at the stack scope so every taggable resource inherits them.
        # Resource types that do not support tagging are skipped by CDK without
        # failing the deployment (Req 9.5).
        for tag_key, tag_value in PROJECT_TAGS.items():
            Tags.of(self).add(tag_key, tag_value)

        # --------------------------------------------------------------
        # Outputs (Req 6.2, 7.1) — consumed by the seed/verify scripts.
        # Only resource identifiers are emitted; no tokens or secrets.
        # --------------------------------------------------------------
        CfnOutput(self, "DocsBucketName", value=docs_bucket.bucket_name)
        CfnOutput(self, "VectorBucketName", value=config.vector_bucket_name)
        CfnOutput(self, "VectorIndexName", value=config.index_name)
        CfnOutput(self, "KnowledgeBaseId", value=knowledge_base.attr_knowledge_base_id)
        CfnOutput(self, "DataSourceId", value=data_source.attr_data_source_id)
        CfnOutput(self, "KbServiceRoleArn", value=kb_role.role_arn)
