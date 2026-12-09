"""使用教程已有的 insurance_plans / insurance_plan_items 表，不修改历史数据。"""

import json
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, text

from app.core.exceptions import ApplicationError
from app.modules.product.models import Product
from .schemas import InsurancePlanCreate


class PlanNotFound(ApplicationError):
    status_code = 404
    code = "INSURANCE_PLAN_NOT_FOUND"
    message = "保险方案不存在或不属于当前用户"


class InvalidPlan(ApplicationError):
    status_code = 400
    code = "INVALID_INSURANCE_PLAN"
    message = "方案中包含不存在或已下架的产品"


class InsurancePlanService:
    def __init__(self, session):
        self.session = session

    async def preview(self, data: InsurancePlanCreate):
        ids = [item.product_id for item in data.items]
        products = (
            await self.session.scalars(
                select(Product).where(Product.id.in_(ids), Product.status == "active")
            )
        ).all()
        by_id = {p.id: p for p in products}
        if len(by_id) != len(ids):
            raise InvalidPlan
        result = data.model_dump(mode="json")
        for item in result["items"]:
            product = by_id[item["product_id"]]
            item.update(name=product.name, category=product.category)
        return result

    async def create_plan(self, user_id: int, data: InsurancePlanCreate, plan_id: UUID):
        # 同一次工具调用使用稳定ID；崩溃恢复/重试不会重复生成方案。
        async with self.session.begin():
            await self.session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": str(plan_id)},
            )
            existing = (
                await self.session.execute(
                    text("SELECT user_id FROM insurance_plans WHERE id=:id"),
                    {"id": plan_id},
                )
            ).scalar_one_or_none()
            if existing is not None:
                if existing != user_id:
                    raise PlanNotFound
                return plan_id
            await self.preview(data)
            await self.session.execute(
                text("""
                INSERT INTO insurance_plans
                (id,user_id,plan_name,summary,insured_profile,annual_premium_budget,budget_note)
                VALUES (:id,:user_id,:plan_name,:summary,CAST(:profile AS jsonb),:budget,:note)
            """),
                {
                    "id": plan_id,
                    "user_id": user_id,
                    "plan_name": data.plan_name,
                    "summary": data.summary,
                    "profile": json.dumps(data.insured_profile, ensure_ascii=False),
                    "budget": data.annual_premium_budget,
                    "note": data.budget_note,
                },
            )
            for item in data.items:
                await self.session.execute(
                    text("""
                    INSERT INTO insurance_plan_items
                    (id,plan_id,product_id,priority,recommendation_reason,annual_premium_budget)
                    VALUES (:id,:plan_id,:product_id,:priority,:reason,:budget)
                """),
                    {
                        "id": uuid4(),
                        "plan_id": plan_id,
                        "product_id": item.product_id,
                        "priority": item.priority,
                        "reason": item.recommendation_reason,
                        "budget": item.annual_premium_budget,
                    },
                )
        return plan_id

    async def get(self, user_id: int, plan_id: UUID):
        plan = (
            (
                await self.session.execute(
                    text(
                        "SELECT * FROM insurance_plans WHERE id=:id AND user_id=:user_id"
                    ),
                    {"id": plan_id, "user_id": user_id},
                )
            )
            .mappings()
            .first()
        )
        if not plan:
            raise PlanNotFound
        items = (
            (
                await self.session.execute(
                    text("""
            SELECT i.*, p.name, p.category, jsonb_build_object('id', p.id, 'name', p.name,
            'category', p.category) AS product FROM insurance_plan_items i
            JOIN products p ON p.id=i.product_id WHERE i.plan_id=:id ORDER BY i.priority,i.id
        """),
                    {"id": plan_id},
                )
            )
            .mappings()
            .all()
        )
        return jsonable_encoder({**dict(plan), "items": [dict(item) for item in items]})

    async def list_owned(self, user_id: int):
        ids = (
            (
                await self.session.execute(
                    text(
                        "SELECT id FROM insurance_plans WHERE user_id=:user_id ORDER BY created_at DESC"
                    ),
                    {"user_id": user_id},
                )
            )
            .scalars()
            .all()
        )
        return [await self.get(user_id, plan_id) for plan_id in ids]

    async def update(self, user_id, plan_id, data):
        from app.core.exceptions import BusinessError

        async with self.session.begin():
            row = (
                (
                    await self.session.execute(
                        text(
                            "SELECT * FROM insurance_plans WHERE id=:id AND user_id=:uid FOR UPDATE"
                        ),
                        {"id": plan_id, "uid": user_id},
                    )
                )
                .mappings()
                .first()
            )
            if not row:
                raise PlanNotFound
            if row["version"] != data.version:
                raise BusinessError(
                    "PLAN_VERSION_CONFLICT", "方案已变化，请刷新后重试", 409
                )
            if row["status"] != "uninsured":
                raise BusinessError(
                    "PLAN_STATE_CONFLICT", "包含已投保产品的方案不能修改", 409
                )
            await self.preview(data)
            await self.session.execute(
                text("""UPDATE insurance_plans SET plan_name=:name,summary=:summary,
                insured_profile=CAST(:profile AS jsonb),annual_premium_budget=:budget,budget_note=:note,
                version=version+1,updated_at=now() WHERE id=:id"""),
                {
                    "id": plan_id,
                    "name": data.plan_name,
                    "summary": data.summary,
                    "profile": json.dumps(data.insured_profile),
                    "budget": data.annual_premium_budget,
                    "note": data.budget_note,
                },
            )
            await self.session.execute(
                text("DELETE FROM insurance_plan_items WHERE plan_id=:id"),
                {"id": plan_id},
            )
            for item in data.items:
                await self.session.execute(
                    text("""INSERT INTO insurance_plan_items
                    (id,plan_id,product_id,priority,recommendation_reason,annual_premium_budget)
                    VALUES (:id,:pid,:product,:priority,:reason,:budget)"""),
                    {
                        "id": uuid4(),
                        "pid": plan_id,
                        "product": item.product_id,
                        "priority": item.priority,
                        "reason": item.recommendation_reason,
                        "budget": item.annual_premium_budget,
                    },
                )
        return await self.get(user_id, plan_id)
