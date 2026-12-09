from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ChatThread


class ChatThreadRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def try_lock(self, thread_id):
        # 事务覆盖 SSE 生命周期；进程异常退出或连接关闭也会自动释放。
        return await self.session.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,42))"),
                                         {"key": str(thread_id)})

    async def add(self, chat_thread: ChatThread) -> None:
        """加入待保存对象；事务提交由 Service 管理。"""
        self.session.add(chat_thread)

    async def list_by_user(self, user_id: int) -> list[ChatThread]:
        """仅查询指定用户的会话，最近更新的排在前面。"""
        result = await self.session.scalars(
            select(ChatThread)
            .where(ChatThread.user_id == user_id)
            .order_by(ChatThread.updated_at.desc(), ChatThread.created_at.desc())
        )
        return list(result.all())

    async def find_owned(self, thread_id: UUID, user_id: int) -> ChatThread | None:
        return await self.session.scalar(
            select(ChatThread).where(
                ChatThread.id == thread_id,
                ChatThread.user_id == user_id,
            )
        )

    async def delete(self, thread: ChatThread) -> None:
        await self.session.delete(thread)
