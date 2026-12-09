from typing import Annotated
from fastapi import Header
from app.modules.auth.dependencies import get_current_user_id

async def test_identity(user_id: Annotated[int, Header(alias="x-user-id", gt=0)]):
    return user_id

"""会话 CRUD 集成测试：设置 RUN_DATABASE_TESTS=1 后运行 unittest discover。

使用已配置的 PostgreSQL，通过外层事务与保存点隔离测试，结束时全部回滚。
"""

import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@unittest.skipUnless(os.getenv("RUN_DATABASE_TESTS") == "1", "需要启用数据库集成测试")
class ChatThreadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.main import app
        from app.infra.database import engine, get_session

        self.app = app
        self.engine = engine
        self.connection = await engine.connect()
        self.transaction = await self.connection.begin()
        self.original_overrides = app.dependency_overrides.copy()
        self.original_agent = getattr(app.state, "agent", None)
        self.agent = SimpleNamespace(
            aget_state=AsyncMock(return_value=SimpleNamespace(values={})),
            checkpointer=SimpleNamespace(adelete_thread=AsyncMock()),
        )
        app.state.agent = self.agent

        async def test_session():
            async with AsyncSession(
                bind=self.connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        app.dependency_overrides[get_session] = test_session
        app.dependency_overrides[get_current_user_id] = test_identity
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self.app.dependency_overrides.clear()
        self.app.dependency_overrides.update(self.original_overrides)
        if self.original_agent is None:
            del self.app.state.agent
        else:
            self.app.state.agent = self.original_agent
        try:
            await self.transaction.rollback()
        finally:
            await self.connection.close()
            await self.engine.dispose()

    async def test_titles_and_persisted_owner(self):
        cases = [
            ({}, "新会话", 1),
            ({"title": "  保险咨询  "}, "保险咨询", 1),
            ({"title": "另一个用户的会话"}, "另一个用户的会话", 2),
            ({"title": "  " + "保" * 200 + "  "}, "保" * 200, 1),
        ]
        ids = set()
        for body, title, user_id in cases:
            with self.subTest(body=body):
                response = await self.client.post(
                    "/api/v1/chat-threads", json=body,
                    headers={"x-user-id": str(user_id)},
                )
                self.assertEqual(response.status_code, 200)
                data = response.json()
                thread_id = UUID(data["id"])
                self.assertNotIn(thread_id, ids)
                ids.add(thread_id)
                self.assertEqual(set(data), {"id", "title", "created_at", "updated_at"})
                self.assertEqual(data["title"], title)
                for key in ("created_at", "updated_at"):
                    self.assertIsNotNone(datetime.fromisoformat(data[key]).tzinfo)
                row = (await self.connection.execute(
                    text("SELECT user_id, title FROM chat_threads WHERE id = :id"),
                    {"id": thread_id},
                )).mappings().one()
                self.assertEqual(row["user_id"], user_id)
                self.assertEqual(row["title"], title)

    async def test_invalid_titles(self):
        before = await self.connection.scalar(text("SELECT count(*) FROM chat_threads"))
        for title in ("", "   ", "保" * 201, None, 123, []):
            with self.subTest(title=title):
                response = await self.client.post(
                    "/api/v1/chat-threads", json={"title": title},
                    headers={"x-user-id": "1"},
                )
                self.assertEqual(response.status_code, 422)
        after = await self.connection.scalar(text("SELECT count(*) FROM chat_threads"))
        self.assertEqual(before, after)

    async def test_invalid_user_headers(self):
        for headers in ({}, {"x-user-id": "abc"}, {"x-user-id": "0"}, {"x-user-id": "-1"}):
            with self.subTest(headers=headers):
                response = await self.client.post(
                    "/api/v1/chat-threads", json={}, headers=headers,
                )
                self.assertEqual(response.status_code, 422)

                response = await self.client.get("/api/v1/chat-threads", headers=headers)
                self.assertEqual(response.status_code, 422)

    async def test_transaction_rolls_back_after_failure(self):
        from app.modules.chat_thread.repository import ChatThreadRepository

        before = await self.connection.scalar(text("SELECT count(*) FROM chat_threads"))

        async def fail_after_insert(repository, thread):
            repository.session.add(thread)
            await repository.session.flush()
            raise RuntimeError("模拟写入后发生异常")

        with patch.object(ChatThreadRepository, "add", fail_after_insert):
            response = await self.client.post(
                "/api/v1/chat-threads", json={"title": "回滚测试"},
                headers={"x-user-id": "1"},
            )
        self.assertEqual(response.status_code, 500)
        after = await self.connection.scalar(text("SELECT count(*) FROM chat_threads"))
        self.assertEqual(before, after)

    async def test_list_filters_owner_and_orders_timestamps(self):
        user_id = uuid4().int % (2**60) + 10000
        other_user_id = user_id + 1
        empty_user_id = user_id + 2
        now = datetime.now(timezone.utc)
        records = [
            {"id": uuid4(), "user_id": user_id, "title": "较早更新",
             "created_at": now - timedelta(days=2), "updated_at": now - timedelta(hours=1)},
            {"id": uuid4(), "user_id": user_id, "title": "相同更新时间但较早创建",
             "created_at": now - timedelta(days=3), "updated_at": now},
            {"id": uuid4(), "user_id": user_id, "title": "相同更新时间但较晚创建",
             "created_at": now - timedelta(days=1), "updated_at": now},
            {"id": uuid4(), "user_id": other_user_id, "title": "其他用户的会话",
             "created_at": now, "updated_at": now + timedelta(hours=1)},
        ]
        await self.connection.execute(text(
            "INSERT INTO chat_threads (id, user_id, title, created_at, updated_at) "
            "VALUES (:id, :user_id, :title, :created_at, :updated_at)"
        ), records)

        for owner, expected in (
            (user_id, [records[2], records[1], records[0]]),
            (other_user_id, [records[3]]),
            (empty_user_id, []),
        ):
            with self.subTest(owner=owner):
                response = await self.client.get(
                    "/api/v1/chat-threads", headers={"x-user-id": str(owner)}
                )
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertEqual([row["id"] for row in data], [str(row["id"]) for row in expected])
                for row in data:
                    self.assertEqual(set(row), {"id", "title", "created_at", "updated_at"})

    async def test_created_thread_can_be_loaded_by_next_request(self):
        owner = uuid4().int % (2**60) + 10000
        headers = {"x-user-id": str(owner)}
        created = await self.client.post(
            "/api/v1/chat-threads", json={"title": "重新加载测试"}, headers=headers
        )
        self.assertEqual(created.status_code, 200)
        response = await self.client.get("/api/v1/chat-threads", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [created.json()])

    async def test_route_documentation_and_existing_products(self):
        spec = (await self.client.get("/openapi.json")).json()
        operation = spec["paths"]["/api/v1/chat-threads"]["post"]
        self.assertEqual(operation['security'], [{'HTTPBearer': []}])
        listing = spec['paths']['/api/v1/chat-threads']['get']
        self.assertEqual(listing['security'], [{'HTTPBearer': []}])
        self.assertEqual((await self.client.get("/health")).status_code, 200)
        response = await self.client.get("/api/v1/products", params={"category": "medical"})
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)

    async def _seed_thread(self, user_id: int, title: str = "原始标题"):
        record = {
            "id": uuid4(), "user_id": user_id, "title": title,
            "created_at": datetime.now(timezone.utc) - timedelta(days=2),
            "updated_at": datetime.now(timezone.utc) - timedelta(days=1),
        }
        await self.connection.execute(text(
            "INSERT INTO chat_threads (id, user_id, title, created_at, updated_at) "
            "VALUES (:id, :user_id, :title, :created_at, :updated_at)"
        ), record)
        return record

    async def _stored_thread(self, thread_id: UUID):
        return (await self.connection.execute(
            text("SELECT * FROM chat_threads WHERE id = :id"), {"id": thread_id}
        )).mappings().one_or_none()

    async def test_rename_updates_title_and_timestamp(self):
        owner = uuid4().int % (2**60) + 10000
        thread = await self._seed_thread(owner)
        response = await self.client.patch(
            f"/api/v1/chat-threads/{thread['id']}",
            headers={"x-user-id": str(owner)}, json={"title": "  医疗险咨询  "},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["id"], str(thread["id"]))
        self.assertEqual(data["title"], "医疗险咨询")
        self.assertEqual(datetime.fromisoformat(data["created_at"]), thread["created_at"])
        self.assertGreater(datetime.fromisoformat(data["updated_at"]), thread["updated_at"])
        saved = await self._stored_thread(thread["id"])
        self.assertEqual(saved["title"], "医疗险咨询")
        self.assertEqual(saved["user_id"], owner)
        listing = await self.client.get("/api/v1/chat-threads", headers={"x-user-id": str(owner)})
        self.assertEqual(listing.json(), [data])

    async def test_missing_and_foreign_threads_have_identical_errors(self):
        owner = uuid4().int % (2**60) + 10000
        thread = await self._seed_thread(owner)
        expected = {"code": "CHAT_THREAD_NOT_FOUND", "message": "会话不存在或不属于当前用户"}
        for method in ("PATCH", "DELETE"):
            for thread_id in (thread["id"], uuid4()):
                with self.subTest(method=method, thread_id=thread_id):
                    response = await self.client.request(
                        method, f"/api/v1/chat-threads/{thread_id}",
                        headers={"x-user-id": str(owner + 1)},
                        **({"json": {"title": "不允许修改"}} if method == "PATCH" else {}),
                    )
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json(), expected)
        self.assertEqual(dict(await self._stored_thread(thread["id"])), thread)

    async def test_history_filters_messages_and_preserves_order(self):
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

        thread = await self._seed_thread(1)
        self.agent.aget_state.return_value = SimpleNamespace(values={"messages": [
            SystemMessage(content="内部提示词"),
            HumanMessage(content="我今年30岁"),
            AIMessage(content=""),
            ToolMessage(content="内部工具结果", tool_call_id="test-tool"),
            AIMessage(content="可以了解医疗险。"),
            HumanMessage(content="我多大？"),
            AIMessage(content="你今年30岁。"),
        ]})
        response = await self.client.get(
            f"/api/v1/chat-threads/{thread['id']}/messages", headers={"x-user-id": "1"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"thread_id": str(thread["id"]), "messages": [
            {"role": "user", "content": "我今年30岁", "additional_info": None},
            {"role": "assistant", "content": "可以了解医疗险。", "additional_info": None},
            {"role": "user", "content": "我多大？", "additional_info": None},
            {"role": "assistant", "content": "你今年30岁。", "additional_info": None},
        ], "interrupt": None})
        self.agent.aget_state.assert_awaited_once_with(
            {"configurable": {"thread_id": str(thread["id"])}}
        )

    async def test_history_without_checkpoints_is_empty(self):
        thread = await self._seed_thread(1)
        response = await self.client.get(
            f"/api/v1/chat-threads/{thread['id']}/messages", headers={"x-user-id": "1"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["messages"], [])

    async def test_history_rejects_foreign_missing_and_invalid_requests(self):
        thread = await self._seed_thread(1)
        responses = []
        for tid in (thread["id"], uuid4()):
            response = await self.client.get(
                f"/api/v1/chat-threads/{tid}/messages", headers={"x-user-id": "2"}
            )
            self.assertEqual(response.status_code, 400)
            responses.append(response.json())
        self.assertEqual(responses[0], responses[1])
        for tid, headers in [("invalid", {"x-user-id": "1"}), (thread["id"], {}),
                             (thread["id"], {"x-user-id": "0"})]:
            response = await self.client.get(f"/api/v1/chat-threads/{tid}/messages", headers=headers)
            self.assertEqual(response.status_code, 422)
        self.agent.aget_state.assert_not_awaited()
        self.agent.checkpointer.adelete_thread.assert_not_awaited()

    async def test_checkpoint_delete_failure_keeps_business_thread(self):
        thread = await self._seed_thread(1)
        self.agent.checkpointer.adelete_thread.side_effect = RuntimeError("模拟检查点删除失败")
        response = await self.client.delete(
            f"/api/v1/chat-threads/{thread['id']}", headers={"x-user-id": "1"}
        )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(dict(await self._stored_thread(thread["id"])), thread)

    async def test_delete_only_target_and_repeat_returns_business_error(self):
        owner = uuid4().int % (2**60) + 10000
        target = await self._seed_thread(owner)
        sibling = await self._seed_thread(owner, "保留的会话")
        foreign = await self._seed_thread(owner + 1, "其他用户的会话")
        url = f"/api/v1/chat-threads/{target['id']}"
        headers = {"x-user-id": str(owner)}
        response = await self.client.delete(url, headers=headers)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.agent.checkpointer.adelete_thread.assert_awaited_once_with(str(target["id"]))
        self.assertIsNone(await self._stored_thread(target["id"]))
        self.assertEqual(dict(await self._stored_thread(sibling["id"])), sibling)
        self.assertEqual(dict(await self._stored_thread(foreign["id"])), foreign)
        repeated = await self.client.delete(url, headers=headers)
        self.assertEqual(repeated.status_code, 400)
        self.assertEqual(repeated.json()["code"], "CHAT_THREAD_NOT_FOUND")
        listing = await self.client.get("/api/v1/chat-threads", headers=headers)
        self.assertEqual([row["id"] for row in listing.json()], [str(sibling["id"])])

    async def test_mutation_parameter_validation(self):
        thread = await self._seed_thread(1)
        url = f"/api/v1/chat-threads/{thread['id']}"
        for title in ("", "   ", "保" * 201, None, 123):
            response = await self.client.patch(url, headers={"x-user-id": "1"}, json={"title": title})
            self.assertEqual(response.status_code, 422)
        for method in ("PATCH", "DELETE"):
            kwargs = {"json": {"title": "修改"}} if method == "PATCH" else {}
            response = await self.client.request(
                method, "/api/v1/chat-threads/not-a-uuid", headers={"x-user-id": "1"}, **kwargs
            )
            self.assertEqual(response.status_code, 422)
            for headers in ({}, {"x-user-id": "abc"}, {"x-user-id": "0"}):
                response = await self.client.request(method, url, headers=headers, **kwargs)
                self.assertEqual(response.status_code, 422)
        self.assertEqual(dict(await self._stored_thread(thread["id"])), thread)

    async def test_rename_rolls_back_when_refresh_fails(self):
        thread = await self._seed_thread(1)

        async def fail_refresh(*args, **kwargs):
            raise RuntimeError("模拟 UPDATE 后加载失败")

        with patch.object(AsyncSession, "refresh", fail_refresh):
            response = await self.client.patch(
                f"/api/v1/chat-threads/{thread['id']}",
                headers={"x-user-id": "1"}, json={"title": "不应保存"},
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(dict(await self._stored_thread(thread["id"])), thread)

    async def test_delete_rolls_back_after_database_write_failure(self):
        from app.modules.chat_thread.repository import ChatThreadRepository

        thread = await self._seed_thread(1)

        async def fail_after_delete(repository, model):
            await repository.session.delete(model)
            await repository.session.flush()
            raise RuntimeError("模拟 DELETE 后发生异常")

        with patch.object(ChatThreadRepository, "delete", fail_after_delete):
            response = await self.client.delete(
                f"/api/v1/chat-threads/{thread['id']}", headers={"x-user-id": "1"}
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(dict(await self._stored_thread(thread["id"])), thread)
