"""只初始化教程的占位密码，不重置已有有效密码。

python -m scripts.bootstrap_demo --output ../.runtime/demo-login.txt
"""

import argparse
import asyncio
import secrets
from pathlib import Path
from sqlalchemy import text
from app.infra.database import AsyncSessionFactory
from app.modules.auth.service import password_hasher


async def main(output):
    async with AsyncSessionFactory() as session, session.begin():
        row = (
            (
                await session.execute(
                    text(
                        "SELECT username,password_hash FROM users WHERE id=1 FOR UPDATE"
                    )
                )
            )
            .mappings()
            .first()
        )
        if not row or row["password_hash"] != "$2a$12$demo.password.hash.placeholder":
            print("Account already initialized; no password changed.")
            return
        password = "Demo-" + secrets.token_urlsafe(16)
        await session.execute(
            text("UPDATE users SET password_hash=:hash WHERE id=1"),
            {"hash": password_hasher.hash(password)},
        )
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"教程原有账号（保留历史会话与方案）\n用户名：{row['username']}\n初始密码：{password}\n仅本地保存，请勿提交 Git。\n",
            encoding="utf-8",
        )
        print("Placeholder initialized; credentials saved to local ignored file.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    asyncio.run(main(args.output))
