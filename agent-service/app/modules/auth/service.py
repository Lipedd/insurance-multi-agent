import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4, UUID

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.exceptions import BusinessError
from app.infra.database import AsyncSessionFactory

password_hasher = PasswordHash((Argon2Hasher(), BcryptHasher()))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def decode_access(token):
    try:
        payload = jwt.decode(
            token,
            settings.auth.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer="insurance-mall",
            audience="insurance-web",
            options={"require": ["exp", "iat", "sub", "sid"]},
        )
        UUID(payload["sid"])
        if int(payload["sub"]) < 1:
            raise ValueError()
        return payload
    except jwt.InvalidTokenError, ValueError, KeyError, TypeError:
        raise BusinessError("UNAUTHORIZED", "登录已失效，请重新登录", 401) from None


def auth_result(user, session_id):
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": str(user["id"]),
            "sid": str(session_id),
            "iat": now,
            "exp": now + timedelta(minutes=settings.auth.access_minutes),
            "iss": "insurance-mall",
            "aud": "insurance-web",
        },
        settings.auth.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return {
        "access_token": token,
        "token_type": "Bearer",
        "user": {key: user[key] for key in ["id", "username", "email", "display_name"]},
    }


async def issue_session(session, user):
    sid, refresh = uuid4(), secrets.token_urlsafe(48)
    await session.execute(
        text("""INSERT INTO auth_sessions (id,user_id,refresh_hash,expires_at)
        VALUES (:id,:uid,:hash,:expires)"""),
        {
            "id": sid,
            "uid": user["id"],
            "hash": digest(refresh),
            "expires": datetime.now(timezone.utc)
            + timedelta(days=settings.auth.refresh_days),
        },
    )
    return auth_result(user, sid), refresh


async def register(data):
    hashed = await run_in_threadpool(password_hasher.hash, data.password)
    try:
        async with AsyncSessionFactory() as session, session.begin():
            user = (
                (
                    await session.execute(
                        text("""INSERT INTO users
                (username,email,password_hash,display_name) VALUES (:name,:email,:hash,:name) RETURNING *"""),
                        {"name": data.username, "email": data.email, "hash": hashed},
                    )
                )
                .mappings()
                .one()
            )
            return await issue_session(session, user)
    except IntegrityError:
        raise BusinessError("USER_EXISTS", "用户名或邮箱已存在", 409) from None


async def login(data):
    async with AsyncSessionFactory() as session, session.begin():
        user = (
            (
                await session.execute(
                    text("SELECT * FROM users WHERE username=:name OR email=:name"),
                    {"name": data.username.strip()},
                )
            )
            .mappings()
            .first()
        )
        valid = False
        if user:
            try:
                valid = await run_in_threadpool(
                    password_hasher.verify, data.password, user["password_hash"]
                )
            except ValueError, TypeError, UnknownHashError:
                # 旧数据中不可识别的密码哈希不能被当作成功登录。
                valid = False
        if not valid or user["status"] != "active":
            raise BusinessError("INVALID_CREDENTIALS", "用户名/邮箱或密码错误", 400)
        return await issue_session(session, user)


async def refresh_session(token):
    if not token:
        raise BusinessError("INVALID_REFRESH_TOKEN", "登录已过期", 401)
    async with AsyncSessionFactory() as session, session.begin():
        row = (
            (
                await session.execute(
                    text("""SELECT s.id AS sid,u.* FROM auth_sessions s
            JOIN users u ON u.id=s.user_id WHERE s.refresh_hash=:hash AND NOT s.revoked
            AND s.expires_at>now() AND u.status='active' FOR UPDATE OF s"""),
                    {"hash": digest(token)},
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise BusinessError("INVALID_REFRESH_TOKEN", "登录已过期", 401)
        new_token = secrets.token_urlsafe(48)
        await session.execute(
            text(
                "UPDATE auth_sessions SET refresh_hash=:hash,expires_at=:exp WHERE id=:id"
            ),
            {
                "hash": digest(new_token),
                "id": row["sid"],
                "exp": datetime.now(timezone.utc)
                + timedelta(days=settings.auth.refresh_days),
            },
        )
        return auth_result(row, row["sid"]), new_token


async def revoke_session(refresh, access):
    sid = None
    if access:
        try:
            sid = UUID(decode_access(access)["sid"])
        except BusinessError:
            pass
    async with AsyncSessionFactory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE auth_sessions SET revoked=TRUE WHERE refresh_hash=:hash OR id=:sid"
            ),
            {"hash": digest(refresh or ""), "sid": sid},
        )
