from app.modules.auth.dependencies import CurrentUser
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession
from app.infra.database import get_session
from .service import InsurancePlanService, PlanNotFound
from .schemas import PlanUpdate, InsurancePlanCreate
from app.modules.commerce.schemas import Enrollment, OrderRequest
from app.modules.commerce import service as commerce
from sqlalchemy import text
from uuid import uuid4

router = APIRouter(prefix="/api/v1/insurance-plans", tags=["保险方案"])
UserId = CurrentUser


@router.get("")
async def list_plans(user_id: UserId, session: AsyncSession = Depends(get_session)):
    return {"items": await InsurancePlanService(session).list_owned(user_id)}


@router.get("/current")
async def current_plan(user_id: UserId, session: AsyncSession = Depends(get_session)):
    plans = await InsurancePlanService(session).list_owned(user_id)
    for plan in plans:
        if plan["status"] != "insured":
            return plan
    raise PlanNotFound


@router.get("/{plan_id}")
async def get_plan(
    plan_id: UUID, user_id: UserId, session: AsyncSession = Depends(get_session)
):
    return await InsurancePlanService(session).get(user_id, plan_id)


@router.put("/current")
async def put_current(
    data: InsurancePlanCreate,
    user_id: UserId,
    session: AsyncSession = Depends(get_session),
):
    service = InsurancePlanService(session)
    async with session.begin():
        row = (
            (
                await session.execute(
                    text(
                        "SELECT id,version FROM insurance_plans WHERE user_id=:uid AND status='uninsured' ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"uid": user_id},
                )
            )
            .mappings()
            .first()
        )
    if row:
        return await service.update(
            user_id, row["id"], PlanUpdate(**data.model_dump(), version=row["version"])
        )
    pid = await service.create_plan(user_id, data, uuid4())
    return await service.get(user_id, pid)


@router.put("/{plan_id}")
async def update_plan(
    plan_id: UUID,
    data: PlanUpdate,
    user_id: UserId,
    session: AsyncSession = Depends(get_session),
):
    return await InsurancePlanService(session).update(user_id, plan_id, data)


class InsureItem(Enrollment):
    quote_id: UUID


@router.patch(
    "/{plan_id}/items/{item_id}/insured", summary="使用有效报价模拟投保，生成订单和保单"
)
async def insure_item(
    plan_id: UUID,
    item_id: UUID,
    data: InsureItem,
    user_id: UserId,
    session: AsyncSession = Depends(get_session),
):
    order = await commerce.create_order(
        session,
        user_id,
        OrderRequest(
            quote_ids=[data.quote_id],
            idempotency_key=f"item-{item_id}",
            plan_id=plan_id,
            item_id=item_id,
        ),
    )
    await commerce.pay(session, user_id, order["id"], data)
    return await InsurancePlanService(session).get(user_id, plan_id)
