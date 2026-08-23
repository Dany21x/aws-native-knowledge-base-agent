"""Minimal validation stack (Step 0 spike).

Purpose: prove that CloudFormation can create Amazon S3 Vectors resources and an
Amazon Bedrock knowledge base in the candidate sandbox account, even though the
candidate IAM identity cannot call `s3vectors:*` directly.

Deliberately out of scope: ingestion, Lambda, API Gateway, Streamlit.
All resources are prefixed `candidate18` and are independent of the pre-existing
`KbaStack` resources, which must not be modified, reused, or synced.
"""

from aws_cdk import CfnOutput, RemovalPolicy, Stack
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3vectors as s3vectors
from constructs import Construct

PREFIX = "candidate18"
EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
EMBEDDING_DIMENSION = 1024
CHUNK_MAX_TOKENS = 250
CHUNK_OVERLAP_PERCENT = 20


class Candidate18KbValidationStack(Stack):
    """Documents bucket, S3 Vectors store, knowledge base and S3 data source."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        account = self.account
        region = self.region

        docs_bucket_name = f"{PREFIX}-kb-docs-{account}-{region}"
        vector_bucket_name = f"{PREFIX}-kb-vectors-{account}-{region}"
        index_name = f"{PREFIX}-titan-index"

        embedding_model_arn = (
            f"arn:aws:bedrock:{region}::foundation-model/{EMBEDDING_MODEL_ID}"
        )
        vector_bucket_arn = f"arn:aws:s3vectors:{region}:{account}:bucket/{vector_bucket_name}"
        index_arn = f"{vector_bucket_arn}/index/{index_name}"

        # ------------------------------------------------------------------
        # Source documents
        # ------------------------------------------------------------------
        docs_bucket = s3.Bucket(
            self,
            "DocsBucket",
            bucket_name=docs_bucket_name,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
        )

        # ------------------------------------------------------------------
        # Vector store
        # ------------------------------------------------------------------
        vector_bucket = s3vectors.CfnVectorBucket(
            self,
            "VectorBucket",
            vector_bucket_name=vector_bucket_name,
        )
        vector_bucket.apply_removal_policy(RemovalPolicy.DESTROY)

        vector_index = s3vectors.CfnIndex(
            self,
            "VectorIndex",
            index_name=index_name,
            vector_bucket_name=vector_bucket_name,
            data_type="float32",
            dimension=EMBEDDING_DIMENSION,
            distance_metric="cosine",
            # Bedrock stores chunk text and metadata on each vector. Marking these
            # non-filterable keeps them outside the filterable-metadata size limit.
            metadata_configuration=s3vectors.CfnIndex.MetadataConfigurationProperty(
                non_filterable_metadata_keys=[
                    "AMAZON_BEDROCK_METADATA",
                    "AMAZON_BEDROCK_TEXT",
                ]
            ),
        )
        vector_index.add_dependency(vector_bucket)
        vector_index.apply_removal_policy(RemovalPolicy.DESTROY)

        # ------------------------------------------------------------------
        # Knowledge base service role
        # ------------------------------------------------------------------
        kb_role = iam.Role(
            self,
            "BedrockKbRole",
            description=f"{PREFIX} Bedrock Knowledge Bases service role (validation spike)",
            assumed_by=iam.ServicePrincipal(
                "bedrock.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": account},
                    "ArnLike": {
                        "aws:SourceArn": f"arn:aws:bedrock:{region}:{account}:knowledge-base/*"
                    },
                },
            ),
        )
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="InvokeEmbeddingModel",
                actions=["bedrock:InvokeModel"],
                resources=[embedding_model_arn],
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
                resources=[index_arn],
            )
        )
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="ListSourceBucket",
                actions=["s3:ListBucket"],
                resources=[docs_bucket.bucket_arn],
            )
        )
        kb_role.add_to_policy(
            iam.PolicyStatement(
                sid="ReadSourceObjects",
                actions=["s3:GetObject"],
                resources=[docs_bucket.arn_for_objects("*")],
            )
        )

        # ------------------------------------------------------------------
        # Knowledge base + data source
        # ------------------------------------------------------------------
        knowledge_base = bedrock.CfnKnowledgeBase(
            self,
            "KnowledgeBase",
            name=f"{PREFIX}-kb-validation",
            description="Validation spike: S3 Vectors backed knowledge base, not seeded.",
            role_arn=kb_role.role_arn,
            knowledge_base_configuration=bedrock.CfnKnowledgeBase.KnowledgeBaseConfigurationProperty(
                type="VECTOR",
                vector_knowledge_base_configuration=bedrock.CfnKnowledgeBase.VectorKnowledgeBaseConfigurationProperty(
                    embedding_model_arn=embedding_model_arn,
                    embedding_model_configuration=bedrock.CfnKnowledgeBase.EmbeddingModelConfigurationProperty(
                        bedrock_embedding_model_configuration=bedrock.CfnKnowledgeBase.BedrockEmbeddingModelConfigurationProperty(
                            dimensions=EMBEDDING_DIMENSION,
                            embedding_data_type="FLOAT32",
                        )
                    ),
                ),
            ),
            storage_configuration=bedrock.CfnKnowledgeBase.StorageConfigurationProperty(
                type="S3_VECTORS",
                s3_vectors_configuration=bedrock.CfnKnowledgeBase.S3VectorsConfigurationProperty(
                    vector_bucket_arn=vector_bucket_arn,
                    index_name=index_name,
                ),
            ),
        )
        knowledge_base.add_dependency(vector_index)
        knowledge_base.node.add_dependency(kb_role)

        data_source = bedrock.CfnDataSource(
            self,
            "DataSource",
            knowledge_base_id=knowledge_base.attr_knowledge_base_id,
            name=f"{PREFIX}-kb-doc-source",
            # RETAIN avoids delete-time vector operations during teardown of this spike.
            data_deletion_policy="RETAIN",
            data_source_configuration=bedrock.CfnDataSource.DataSourceConfigurationProperty(
                type="S3",
                s3_configuration=bedrock.CfnDataSource.S3DataSourceConfigurationProperty(
                    bucket_arn=docs_bucket.bucket_arn,
                ),
            ),
            vector_ingestion_configuration=bedrock.CfnDataSource.VectorIngestionConfigurationProperty(
                chunking_configuration=bedrock.CfnDataSource.ChunkingConfigurationProperty(
                    chunking_strategy="FIXED_SIZE",
                    fixed_size_chunking_configuration=bedrock.CfnDataSource.FixedSizeChunkingConfigurationProperty(
                        max_tokens=CHUNK_MAX_TOKENS,
                        overlap_percentage=CHUNK_OVERLAP_PERCENT,
                    ),
                )
            ),
        )
        data_source.add_dependency(knowledge_base)

        # ------------------------------------------------------------------
        # Outputs
        # ------------------------------------------------------------------
        CfnOutput(self, "DocsBucketName", value=docs_bucket.bucket_name)
        CfnOutput(self, "VectorBucketName", value=vector_bucket_name)
        CfnOutput(self, "VectorIndexName", value=index_name)
        CfnOutput(self, "KnowledgeBaseId", value=knowledge_base.attr_knowledge_base_id)
        CfnOutput(self, "DataSourceId", value=data_source.attr_data_source_id)
        CfnOutput(self, "KbServiceRoleArn", value=kb_role.role_arn)
