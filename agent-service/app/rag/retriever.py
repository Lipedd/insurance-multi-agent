from langchain_milvus import Milvus

from app.infra.database import AsyncSessionFactory
from .repository import ParentChunkRepository
from .vector_store import create_cross_encoder_ranker
from app.core.logging import get_logger
logger = get_logger(__name__)


class ParentChunkRetriever:
    def __init__(self, vector_store: Milvus):
        self._vector_store = vector_store

    async def retrieve(self, query: str, k: int, product_id: int):
        if not query.strip() or not 1 <= k <= 10 or product_id <= 0:
            raise ValueError("query 不能为空，k 必须在 1～10，product_id 必须为正整数")
        try:
            children = await self._vector_store.asimilarity_search(
                query, k=k, fetch_k=max(10, k), expr=f"product_id == {product_id}",
                reranker=create_cross_encoder_ranker(query),
            )
        except Exception:
            # 不吞掉最终检索错误；备用检索失败仍向上抛出。过滤条件始终不变。
            logger.warning("语义重排路径失败，尝试 RRF 混合检索", product_id=product_id)
            children = await self._vector_store.asimilarity_search(
                query, k=k, fetch_k=max(10, k), expr=f"product_id == {product_id}", ranker_type="rrf")
        parent_ids = list(dict.fromkeys(
            str(child.metadata["parent_id"]) for child in children
            if child.metadata.get("parent_id")
        ))
        if not parent_ids:
            return []
        async with AsyncSessionFactory() as session:
            parents = await ParentChunkRepository(session).query_by_ids(parent_ids, product_id)
        by_id = {str(parent.id): parent for parent in parents}
        return [by_id[key] for key in parent_ids if key in by_id]
