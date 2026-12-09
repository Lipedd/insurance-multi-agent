from fastapi import APIRouter, Request, Response
from app.core.config import settings
from .schemas import LoginRequest, RegisterRequest
from . import service

router = APIRouter(prefix="/api/v1/auth", tags=["登录认证"])
COOKIE = "insurance_refresh"


def set_cookie(response, token):
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=settings.auth.cookie_secure,
        samesite="strict",
        path="/api/v1/auth",
        max_age=settings.auth.refresh_days * 86400,
    )


@router.post("/register", status_code=201)
async def register(data: RegisterRequest, response: Response):
    result, token = await service.register(data)
    set_cookie(response, token)
    return result


@router.post("/login")
async def login(data: LoginRequest, response: Response):
    result, token = await service.login(data)
    set_cookie(response, token)
    return result


@router.post("/refresh")
async def refresh(request: Request, response: Response):
    result, token = await service.refresh_session(request.cookies.get(COOKIE))
    set_cookie(response, token)
    return result


@router.post("/logout")
async def logout(request: Request, response: Response):
    access = request.headers.get("authorization", "").removeprefix("Bearer ")
    await service.revoke_session(request.cookies.get(COOKIE), access)
    response.delete_cookie(COOKIE, path="/api/v1/auth")
    return {"ok": True}
