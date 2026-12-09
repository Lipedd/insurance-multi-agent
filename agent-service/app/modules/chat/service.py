import asyncio
from collections.abc import AsyncIterator
from weakref import WeakValueDictionary

from fastapi.sse import ServerSentEvent
from langchain_core.messages import HumanMessage, AIMessage, AIMessageChunk
from langgraph.stream import CustomTransformer
from langgraph.types import Command

from app.agents.history import pending_interrupts
from app.agents.schemas import InsuranceAgentContext
from app.core.exceptions import ApplicationError
from app.core.logging import get_logger
from app.modules.chat_thread.exceptions import ChatThreadNotFoundError
from app.modules.chat_thread.repository import ChatThreadRepository
from .schemas import ChatRequest

logger = get_logger(__name__)
_thread_locks = WeakValueDictionary()


class ChatStateConflict(ApplicationError):
    status_code = 409
    code = "CHAT_STATE_CONFLICT"
    message = "当前会话状态已变化，请刷新会话后重试；待确认方案需先确认或取消"


def thread_lock(thread_id):
    key = str(thread_id)
    lock = _thread_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _thread_locks[key] = lock
    return lock


class ChatService:
    def __init__(self, session, agent):
        self.repository = ChatThreadRepository(session)
        self.agent = agent

    async def _check_pending(self, request):
        snapshot = await self.agent.aget_state(
            {"configurable": {"thread_id": str(request.thread_id)}})
        pending = pending_interrupts(snapshot)
        if bool(pending) != (request.decision is not None):
            raise ChatStateConflict
        if request.decision is not None and len(pending) != 1:
            raise ChatStateConflict

    async def chat_stream(self, user_id: int, request: ChatRequest) -> AsyncIterator[ServerSentEvent]:
        thread = await self.repository.find_owned(request.thread_id, user_id)
        if thread is None:
            raise ChatThreadNotFoundError
        if not await self.repository.try_lock(request.thread_id):
            raise ChatStateConflict
        lock = thread_lock(request.thread_id)
        if lock.locked():
            raise ChatStateConflict
        await self._check_pending(request)
        return self._stream_response(user_id, request, lock)

    async def _stream_response(self, user_id, request, lock):
        try:
            # 数据库锁负责跨进程互斥，本地锁避免同进程重复恢复。
            async with lock:
                await self._check_pending(request)
                config = {"configurable": {"thread_id": str(request.thread_id)}}
                inputs = (Command(resume=request.decision.model_dump()) if request.decision is not None
                          else {"messages": [HumanMessage(content=request.message)]})
                stream = await self.agent.astream_events(
                    inputs, config=config, version="v3", transformers=[CustomTransformer],
                    context=InsuranceAgentContext(user_id=user_id),
                )
                async with stream:
                    # 协议事件包含所有深度子图；不能只读取根层 stream.messages。
                    seen_messages, streamed_ids = set(), set()
                    async for event in stream:
                        params = event.get("params", {})
                        if event["method"] == "custom":
                            data = params.get("data")
                            if isinstance(data, dict) and data.get("type") == "additional_info":
                                yield ServerSentEvent(data=data.get("data", {}), event="additional_info")
                        elif event["method"] == "messages":
                            data, metadata = params["data"]
                            if "internal_intent_router" in metadata.get("tags", []):
                                continue
                            if isinstance(data, AIMessage) and not isinstance(data, AIMessageChunk):
                                if not data.tool_calls and data.text and data.id not in seen_messages | streamed_ids:
                                    seen_messages.add(data.id)
                                    yield ServerSentEvent(data=data.text, event="message")
                            elif isinstance(data, dict):
                                if metadata.get("langgraph_node") == "route":
                                    continue
                                if data.get("event") == "message-start":
                                    streamed_ids.add(data.get("message_id", data.get("id")))
                                delta = data.get("delta", {})
                                if isinstance(delta, dict) and delta.get("text"):
                                    yield ServerSentEvent(data=delta["text"], event="message")
                    # 引用已经由图内节点保存，检查点成功后才发送 done。
                    await stream.output()
                    for item in await stream.interrupts():
                        yield ServerSentEvent(data=item.value, event="interrupt")
        except Exception:
            logger.exception("保险顾问流式对话失败", thread_id=str(request.thread_id))
            yield ServerSentEvent(data={"code": "CHAT_STREAM_ERROR",
                "message": "回复生成失败，请刷新会话后重试"}, event="error")
            return
        yield ServerSentEvent(data="[DONE]", event="done")
