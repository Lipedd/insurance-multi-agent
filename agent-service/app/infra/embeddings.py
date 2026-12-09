"""项目统一使用百炼的千问向量模型，不依赖本机 Ollama。"""

from langchain_community.embeddings import DashScopeEmbeddings

from app.core.config import settings


def get_embeddings() -> DashScopeEmbeddings:
    """创建客户端；实际调用 embed_documents/embed_query 时才请求模型。"""
    api_key = settings.rag.dashscope_api_key.get_secret_value()
    if not api_key:
        raise ValueError("请先在 agent-service/.env 配置 DASHSCOPE_API_KEY")
    return DashScopeEmbeddings(
        model=settings.rag.embedding_model,
        dashscope_api_key=api_key,
        max_retries=2,
    )
