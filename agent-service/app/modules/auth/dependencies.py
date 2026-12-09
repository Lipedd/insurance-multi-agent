from typing import Annotated
from uuid import UUID
from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import text
from app.infra.database import AsyncSessionFactory
from app.core.exceptions import BusinessError
from .service import decode_access

bearer = HTTPBearer(auto_error=False)


async def optional_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if credentials is None:
        return None
    payload = decode_access(credentials.credentials)
    async with AsyncSessionFactory() as session:
        user_id = (
            await session.execute(
                text("""SELECT u.id FROM users u JOIN auth_sessions s ON s.user_id=u.id
            WHERE u.id=:uid AND s.id=:sid AND u.status='active' AND NOT s.revoked AND s.expires_at>now()"""),
                {"uid": int(payload["sub"]), "sid": UUID(payload["sid"])},
            )
        ).scalar_one_or_none()
    if user_id is None:
        raise BusinessError("UNAUTHORIZED", "登录已失效，请重新登录", 401)
    return user_id


async def get_current_user_id(
    user_id: Annotated[int | None, Depends(optional_user_id)],
):
    if user_id is None:
        raise BusinessError("UNAUTHORIZED", "请先登录", 401)
    return user_id


CurrentUser = Annotated[int, Depends(get_current_user_id)]
