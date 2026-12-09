from langchain_milvus import BM25BuiltInFunction, Milvus
from pymilvus import Function, FunctionType

from app.core.config import settings
from app.infra.embeddings import get_embeddings


class InsuranceVectorStore(Milvus):
    def _remove_forbidden_fields(self, fields: list[str]) -> list[str]:
        # 0.4.0 上游实现 extend() 了原来的 vector_field 列表，导致多次检索后
        # sparse 被重复追加，融合权重数量与检索路数不匹配。仅在副本上过滤。
        forbidden = set(self.vector_fields)
        return [field for field in fields if field not in forbidden]


def create_vector_store(collection_name: str | None = None) -> Milvus:
    """百炼稠密向量 + Milvus 内置 BM25；不会删除已有 collection。"""
    return InsuranceVectorStore(
        embedding_function=get_embeddings(),
        collection_name=collection_name or settings.rag.collection_name,
        builtin_function=BM25BuiltInFunction(analyzer_params={"type": "chinese"}),
        vector_field=["dense", "sparse"],
        connection_args={"uri": settings.rag.milvus_url},
        index_params=[
            {"index_type": "AUTOINDEX", "metric_type": "COSINE"},
            {"index_type": "SPARSE_INVERTED_INDEX", "metric_type": "BM25"},
        ],
        consistency_level="Strong",
        auto_id=True,
        # langchain-milvus 0.4.0 首次建库时会重复传递构造参数 timeout，
        # 此处使用 SDK 默认超时，避免首次 add_documents 触发 TypeError。
    )


def create_cross_encoder_ranker(query: str, text_field: str = "text") -> Function:
    """重排由 Milvus 调用百炼；服务端需要配置 dashscope_apikey。"""
    return Function(
        name="dashscope_semantic_ranker",
        input_field_names=[text_field],
        function_type=FunctionType.RERANK,
        params={
            "reranker": "model", "provider": "ali",
            "model_name": settings.rag.rerank_model,
            "queries": [query], "max_client_batch_size": 5,
            "credential": "dashscope_apikey",
        },
    )
