from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from .schemas import ChatThreadCreate, ChatThreadResponse
from .service import ChatThreadService


router = APIRouter(prefix="/api/v1/chat-threads", tags=["会话管理"])


def get_service(
    session: AsyncSession = Depends(get_session),
) -> ChatThreadService:
    return ChatThreadService(session)


@router.post("", response_model=ChatThreadResponse, summary="创建会话")
async def create_chat_thread(
    request: ChatThreadCreate,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
) -> ChatThreadResponse:
    return await service.add(user_id, request.title)


@router.get("", response_model=list[ChatThreadResponse], summary="查询会话列表")
async def list_chat_threads(
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
) -> list[ChatThreadResponse]:
    return await service.list_by_user(user_id)


@router.patch("/{thread_id}", response_model=ChatThreadResponse, summary="重命名会话")
async def rename_chat_thread(
    thread_id: UUID,
    request: ChatThreadCreate,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
) -> ChatThreadResponse:
    return await service.rename(thread_id, user_id, request.title)


@router.delete(
    "/{thread_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除会话"
)
async def delete_chat_thread(
    thread_id: UUID,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
) -> Response:
    await service.delete(thread_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
