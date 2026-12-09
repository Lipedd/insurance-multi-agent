from uuid import UUID

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from .exceptions import ChatThreadNotFoundError
from .models import ChatThread
from .repository import ChatThreadRepository
from .schemas import ChatHistoryResponse, ChatMessageResponse
from app.agents.history import collect_references, pending_interrupts
from app.agents.schemas import merge_additional_info


class ChatThreadService:
    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.session = session
        self.repository = ChatThreadRepository(session)
        self.agent = agent

    async def add(self, user_id: int, title: str) -> ChatThread:
        async with self.session.begin():
            chat_thread = ChatThread(user_id=user_id, title=title)
            await self.repository.add(chat_thread)
        # 成功退出事务后才返回，UUID 和数据库生成的时间已加载。
        return chat_thread

    async def list_by_user(self, user_id: int) -> list[ChatThread]:
        return await self.repository.list_by_user(user_id)

    async def get_history(self, thread_id: UUID, user_id: int) -> ChatHistoryResponse:
        thread = await self.repository.find_owned(thread_id, user_id)
        if thread is None:
            raise ChatThreadNotFoundError()

        snapshot = await self.agent.aget_state(
            {"configurable": {"thread_id": str(thread_id)}}
        )
        additional_infos = merge_additional_info(
            collect_references(snapshot.values.get("messages", [])),
            snapshot.values.get("additional_info", {}),
        )
        messages = []
        for message in snapshot.values.get("messages", []):
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                if message.tool_calls:
                    continue
                role = "assistant"
            else:
                continue
            if message.text:
                messages.append(ChatMessageResponse(role=role, content=message.text,
                    additional_info=additional_infos.get(message.id)))
        interrupts = pending_interrupts(snapshot)
        return ChatHistoryResponse(thread_id=thread_id, messages=messages,
                                   interrupt=interrupts[0].value if interrupts else None)

    async def rename(self, thread_id: UUID, user_id: int, title: str) -> ChatThread:
        async with self.session.begin():
            thread = await self.repository.find_owned(thread_id, user_id)
            if thread is None:
                raise ChatThreadNotFoundError()

            thread.title = title
            # 先执行 UPDATE，再加载 updated_at，避免异步响应序列化时隐式查库。
            await self.session.flush()
            await self.session.refresh(thread)
        return thread

    async def delete(self, thread_id: UUID, user_id: int) -> None:
        async with self.session.begin():
            if not await self.repository.try_lock(thread_id):
                from app.core.exceptions import BusinessError
                raise BusinessError("CHAT_BUSY", "会话正在生成回复，请稍后删除", 409)
            thread = await self.repository.find_owned(thread_id, user_id)
            if thread is None:
                raise ChatThreadNotFoundError()
            # 两套存储使用不同连接：Checkpointer 清理失败时，保留业务会话以便重试。
            await self.agent.checkpointer.adelete_thread(str(thread_id))
            await self.repository.delete(thread)
