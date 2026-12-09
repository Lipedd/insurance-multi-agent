"""PostgreSQL Checkpointer，由 FastAPI 生命周期统一初始化和关闭。"""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 每个应用进程共用一个连接池；导入模块时不建立数据库连接。
checkpoint_pool = AsyncConnectionPool(
    conninfo=settings.db.checkpoint_url,
    min_size=1,
    max_size=5,
    timeout=settings.db.pool_timeout,
    kwargs={
        "autocommit": True,
        "prepare_threshold": 0,  # 立即使用预备语句；None 才是禁用。
        "row_factory": dict_row,
    },
    open=False,
)


async def init_checkpointer() -> AsyncPostgresSaver:
    """打开连接池，等待就绪，并初始化检查点表结构。"""
    await checkpoint_pool.open()
    await checkpoint_pool.wait(timeout=settings.db.pool_timeout)
    checkpointer = AsyncPostgresSaver(checkpoint_pool)
    await checkpointer.setup()
    logger.info("Checkpointer初始化成功~✅️")
    return checkpointer


async def close_checkpointer() -> None:
    """释放连接，不删除已经保存的会话状态。"""
    await checkpoint_pool.close()
    logger.info("Checkpointer连接池已关闭")
