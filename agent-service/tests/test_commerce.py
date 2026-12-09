"""真实 PostgreSQL + HTTP 接口，外层事务回滚全部测试数据。"""

import os
import unittest
from uuid import uuid4
from unittest.mock import patch
import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy import text


@unittest.skipUnless(os.getenv("RUN_DATABASE_TESTS") == "1", "需要 PostgreSQL")
class CommerceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.main import app
        from app.infra.database import engine, get_session

        self.app, self.engine = app, engine
        self.conn = await engine.connect()
        self.tx = await self.conn.begin()
        factory = async_sessionmaker(
            self.conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )

        async def dependency():
            async with factory() as s:
                yield s

        self.original = app.dependency_overrides.copy()
        app.dependency_overrides[get_session] = dependency
        self.patches = [
            patch("app.modules.auth.service.AsyncSessionFactory", factory),
            patch("app.modules.auth.dependencies.AsyncSessionFactory", factory),
        ]
        for p in self.patches:
            p.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        self.name = "test_" + uuid4().hex[:12]
        r = await self.client.post(
            "/api/v1/auth/register",
            json={
                "username": self.name,
                "password": "test-password",
                "email": self.name + "@example.com",
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        self.uid = r.json()["user"]["id"]
        self.token = r.json()["access_token"]
        self.client.headers["Authorization"] = "Bearer " + self.token

    async def asyncTearDown(self):
        await self.client.aclose()
        self.app.dependency_overrides.clear()
        self.app.dependency_overrides.update(self.original)
        for p in self.patches:
            p.stop()
        await self.tx.rollback()
        await self.conn.close()
        await self.engine.dispose()

    async def quote(self, pid=6):
        r = await self.client.post(
            "/api/v1/premium/quote",
            json={
                "product_id": pid,
                "answers": {
                    "plan_code": "standard",
                    "insured.age": 30,
                    "insured.social_security": "yes",
                    "coverage.deductible": 10000,
                    "coverage.coverage_amount": 1000000,
                },
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["annual_premium"], "300.00")
        return r.json()["quote_id"]

    async def order(self, qid, key=None, **extra):
        r = await self.client.post(
            "/api/v1/orders",
            json={"quote_ids": [qid], "idempotency_key": key or uuid4().hex, **extra},
        )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    async def test_quote_order_payment_idempotency_and_policy(self):
        qid = await self.quote()
        key = uuid4().hex
        order = await self.order(qid, key)
        same = await self.order(qid, key)
        self.assertEqual(order["id"], same["id"])
        self.assertEqual(float(order["total_premium"]), 300)
        body = {
            "holder_name": "测试用户",
            "insured_name": "测试用户",
            "insured_id_no": "110101199001011234",
            "insured_phone": "13800138000",
            "accepted_notice": True,
            "accepted_health": True,
        }
        for _ in range(2):
            r = await self.client.post(f"/api/v1/orders/{order['id']}/pay", json=body)
            self.assertEqual(r.status_code, 200, r.text)
        policies = (await self.client.get("/api/v1/policies")).json()["items"]
        self.assertEqual(len(policies), 1)
        self.assertIn("*", policies[0]["insured_id_no_masked"])
        self.assertNotIn(body["insured_id_no"], str(policies))
        r = await self.client.post(f"/api/v1/orders/{order['id']}/cancel")
        self.assertEqual(r.status_code, 409)

    async def test_ownership_spoofing_refresh_and_logout(self):
        oid = (await self.order(await self.quote()))["id"]
        self.client.headers.pop("Authorization")
        r = await self.client.get(
            "/api/v1/orders", headers={"x-user-id": str(self.uid)}
        )
        self.assertEqual(r.status_code, 401)
        r = await self.client.post("/api/v1/auth/refresh")
        self.assertEqual(r.status_code, 200)
        self.client.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        self.assertEqual(
            (await self.client.get("/api/v1/orders/" + oid)).status_code, 200
        )
        await self.client.post("/api/v1/auth/logout")
        self.assertEqual((await self.client.get("/api/v1/orders")).status_code, 401)
        other = await self.client.post(
            "/api/v1/auth/register",
            json={
                "username": self.name + "b",
                "email": self.name + "b@example.com",
                "password": "test-password",
            },
        )
        self.client.headers["Authorization"] = "Bearer " + other.json()["access_token"]
        self.assertEqual(
            (await self.client.get("/api/v1/orders/" + oid)).status_code, 404
        )
        self.assertEqual(
            (await self.client.get("/api/v1/insurance-plans")).json()["items"], []
        )

    async def test_plan_edit_and_enrollment_updates_item(self):
        data = {"plan_name": "测试方案", "items": [{"product_id": 6}]}
        r = await self.client.put("/api/v1/insurance-plans/current", json=data)
        self.assertEqual(r.status_code, 200, r.text)
        plan = r.json()
        pid = plan["id"]
        r = await self.client.put(
            "/api/v1/insurance-plans/" + pid,
            json={**data, "plan_name": "修改后", "version": plan["version"]},
        )
        self.assertEqual(r.status_code, 200, r.text)
        updated = r.json()
        stale = await self.client.put(
            "/api/v1/insurance-plans/" + pid, json={**data, "version": plan["version"]}
        )
        self.assertEqual(stale.status_code, 409)
        order = await self.order(
            await self.quote(), plan_id=pid, item_id=updated["items"][0]["id"]
        )
        r = await self.client.post(
            "/api/v1/orders/" + order["id"] + "/pay",
            json={
                "holder_name": "测试用户",
                "insured_name": "测试用户",
                "insured_id_no": "110101199001011234",
                "insured_phone": "13800138000",
                "accepted_notice": True,
                "accepted_health": True,
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(
            (await self.client.get("/api/v1/insurance-plans/" + pid)).json()["status"],
            "insured",
        )

    async def test_invalid_quotes_and_cancel(self):
        r = await self.client.post(
            "/api/v1/premium/quote",
            json={"product_id": 6, "answers": {"plan_code": "standard"}},
        )
        self.assertEqual(r.status_code, 400)

        qid = await self.quote()
        order = await self.order(qid)
        r = await self.client.post("/api/v1/orders/" + order["id"] + "/cancel")
        self.assertEqual(r.status_code, 200)
        await self.conn.execute(
            text(
                "UPDATE premium_quotes SET expires_at=now()-interval '1 minute' WHERE id=CAST(:id AS uuid)"
            ),
            {"id": qid},
        )
        r = await self.client.post(
            "/api/v1/orders", json={"quote_ids": [qid], "idempotency_key": uuid4().hex}
        )
        self.assertEqual(r.status_code, 400)

    async def test_admin_boundary_and_job_deduplication(self):
        self.assertEqual((await self.client.get("/api/v1/knowledge")).status_code, 403)
        from app.rag.maintenance import enqueue
        from sqlalchemy.ext.asyncio import AsyncSession

        async with (
            AsyncSession(bind=self.conn, join_transaction_mode="create_savepoint") as s,
            s.begin(),
        ):
            await s.execute(text("DELETE FROM rag_jobs WHERE product_id=6"))
            self.assertIsNotNone(await enqueue(s, 6, "ingest"))
            self.assertIsNone(await enqueue(s, 6, "ingest"))

    async def test_cross_connection_thread_lock(self):
        from app.modules.chat_thread.repository import ChatThreadRepository
        from sqlalchemy.ext.asyncio import AsyncSession

        key = uuid4()
        async with self.engine.connect() as other:
            async with (
                AsyncSession(
                    bind=self.conn, join_transaction_mode="create_savepoint"
                ) as s1,
                AsyncSession(bind=other) as s2,
            ):
                self.assertTrue(await ChatThreadRepository(s1).try_lock(key))
                self.assertFalse(await ChatThreadRepository(s2).try_lock(key))

    async def test_legacy_placeholder_cannot_login(self):
        await self.conn.execute(
            text(
                "UPDATE users SET password_hash='$2a$12$demo.password.hash.placeholder' WHERE id=:id"
            ),
            {"id": self.uid},
        )
        r = await self.client.post(
            "/api/v1/auth/login", json={"username": self.name, "password": "anything"}
        )
        self.assertEqual(r.status_code, 400)
