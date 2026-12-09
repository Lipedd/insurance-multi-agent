"""数据库写入测试全部回滚，不留下测试方案。"""
import os
import unittest
from types import SimpleNamespace
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.insurance_plan.schemas import InsurancePlanCreate
from app.modules.insurance_plan.service import InsurancePlanService, PlanNotFound, InvalidPlan


@unittest.skipUnless(os.getenv("RUN_DATABASE_TESTS") == "1", "需要启用数据库集成测试")
class PlanTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.infra.database import engine
        self.engine = engine
        self.connection = await engine.connect()
        self.transaction = await self.connection.begin()
        self.session = AsyncSession(bind=self.connection, expire_on_commit=False,
                                    join_transaction_mode="create_savepoint")
        self.service = InsurancePlanService(self.session)

    async def asyncTearDown(self):
        await self.session.close()
        await self.transaction.rollback()
        await self.connection.close()
        await self.engine.dispose()

    async def test_create_is_atomic_idempotent_and_owned(self):
        plan_id = uuid4()
        data = InsurancePlanCreate(plan_name="Day11回滚测试", items=[{"product_id": 6}, {"product_id": 10}])
        await self.service.create_plan(1, data, plan_id)
        await self.service.create_plan(1, data, plan_id)
        result = await self.service.get(1, plan_id)
        self.assertEqual(result["plan_name"], "Day11回滚测试")
        self.assertEqual(len(result["items"]), 2)
        self.assertTrue(all(item["name"] and item["status"] == "uninsured" for item in result["items"]))
        with self.assertRaises(PlanNotFound):
            await self.service.get(2, plan_id)
        count = (await self.session.execute(text(
            "SELECT count(*) FROM insurance_plan_items WHERE plan_id=:id"), {"id": plan_id})).scalar_one()
        self.assertEqual(count, 2)

    async def test_invalid_product_never_creates_partial_plan(self):
        plan_id = uuid4()
        with self.assertRaises(InvalidPlan):
            await self.service.create_plan(1, InsurancePlanCreate(plan_name="无效产品",
                items=[{"product_id": 6}, {"product_id": 999999999}]), plan_id)
        count = (await self.session.execute(text(
            "SELECT count(*) FROM insurance_plans WHERE id=:id"), {"id": plan_id})).scalar_one()
        self.assertEqual(count, 0)

    async def test_claim_queries_only_use_runtime_owner(self):
        from app.agents.tools import query_customer_claims, save_insurance_plan
        self.assertNotIn("runtime", query_customer_claims.args)
        self.assertNotIn("runtime", save_insurance_plan.args)
        result = await query_customer_claims.coroutine(SimpleNamespace(
            context=SimpleNamespace(user_id=1)))
        allowed = set((await self.session.execute(text(
            "SELECT id FROM policies WHERE user_id=1"))).scalars().all())
        self.assertTrue(all(str(p) in {str(a) for a in allowed} for p in
                            [record["id"] for record in result["policies"]]))
        other = await query_customer_claims.coroutine(SimpleNamespace(
            context=SimpleNamespace(user_id=999999999)))
        self.assertEqual(other, {"policies": [], "claims": []})
