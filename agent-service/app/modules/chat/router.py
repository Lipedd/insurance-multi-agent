from app.modules.auth.dependencies import CurrentUser
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from .schemas import ChatRequest
from .service import ChatService

router = APIRouter(prefix="/api/v1/chat", tags=["与AI对话接口"])


def get_chat_service(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatService:
    return ChatService(session, request.app.state.agent)


async def get_chat_stream(
    request: ChatRequest,
    user_id: CurrentUser,
    service: ChatService = Depends(get_chat_service),
) -> AsyncIterator[ServerSentEvent]:
    # 普通异步依赖会先运行；无效会话在创建 SSE 响应前返回业务错误。
    return await service.chat_stream(user_id, request)


@router.post("", response_class=EventSourceResponse, summary="流式对话")
async def chat(
    stream: Annotated[AsyncIterator[ServerSentEvent], Depends(get_chat_stream)],
) -> AsyncIterator[ServerSentEvent]:
    async with aclosing(stream):
        async for event in stream:
            yield event
