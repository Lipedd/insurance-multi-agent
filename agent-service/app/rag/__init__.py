"""RAG 资源由 FastAPI 生命周期初始化；导入模块本身不建立连接。"""
import asyncio

from .retriever import ParentChunkRetriever
from .vector_store import create_vector_store

_vector_store = None
_retriever: ParentChunkRetriever | None = None


async def init_rag():
    global _vector_store, _retriever
    _vector_store = await asyncio.to_thread(create_vector_store)
    _retriever = ParentChunkRetriever(_vector_store)


def get_retriever() -> ParentChunkRetriever:
    if _retriever is None:
        raise RuntimeError("RAG 尚未初始化")
    return _retriever


async def close_rag():
    global _vector_store, _retriever
    if _vector_store is not None:
        await asyncio.to_thread(_vector_store.client.close)
        await _vector_store.aclient.close()
    _vector_store = None
    _retriever = None
