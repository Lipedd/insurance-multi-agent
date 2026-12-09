from uuid import UUID
from typing import Annotated
from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.infra.database import get_session
from app.modules.auth.dependencies import CurrentUser, optional_user_id
from . import service
from .schemas import QuoteRequest, OrderRequest, Enrollment

router = APIRouter(prefix="/api/v1", tags=["商城业务"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/products/{product_id}")
async def detail(product_id: int, session: Session):
    return jsonable_encoder(await service.product(session, product_id))


@router.get("/products/{product_id}/pricing-schema")
async def schema(product_id: int, session: Session):
    row = await service.pricing_schema(session, product_id)
    return {
        "product_id": product_id,
        "schema_version": row["schema_version"],
        "schema": row["schema_json"],
    }


@router.post("/premium/quote")
async def quote(
    data: QuoteRequest,
    session: Session,
    user_id: Annotated[int | None, Depends(optional_user_id)],
):
    return await service.quote(session, user_id, data)


@router.post("/orders", status_code=201)
async def create_order(data: OrderRequest, user_id: CurrentUser, session: Session):
    return jsonable_encoder(await service.create_order(session, user_id, data))


@router.get("/orders")
async def orders(user_id: CurrentUser, session: Session):
    rows = (
        (
            await session.execute(
                text(
                    "SELECT * FROM orders WHERE user_id=:uid ORDER BY created_at DESC"
                ),
                {"uid": user_id},
            )
        )
        .mappings()
        .all()
    )
    return {"items": jsonable_encoder(rows)}


@router.get("/orders/{order_id}")
async def order(order_id: UUID, user_id: CurrentUser, session: Session):
    return jsonable_encoder(await service.owned(session, "orders", user_id, order_id))


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: UUID, user_id: CurrentUser, session: Session):
    async with session.begin():
        row = await service.owned(session, "orders", user_id, order_id, True)
        if row["status"] not in ("pending_payment", "cancelled"):
            service.fail("当前订单不能取消", "ORDER_STATE_CONFLICT", 409)
        await session.execute(
            text("UPDATE orders SET status='cancelled',updated_at=now() WHERE id=:id"),
            {"id": order_id},
        )
    return {"id": str(order_id), "status": "cancelled"}


@router.post("/orders/{order_id}/pay", summary="模拟支付并生成教学保单，不发生扣款")
async def pay(order_id: UUID, data: Enrollment, user_id: CurrentUser, session: Session):
    return jsonable_encoder(await service.pay(session, user_id, order_id, data))


@router.get("/policies")
async def policies(user_id: CurrentUser, session: Session):
    rows = (
        (
            await session.execute(
                text("""SELECT x.*,p.name AS product_name FROM policies x JOIN products p ON p.id=x.product_id
        WHERE x.user_id=:uid ORDER BY x.created_at DESC"""),
                {"uid": user_id},
            )
        )
        .mappings()
        .all()
    )
    return {"items": jsonable_encoder(rows)}


@router.get("/policies/{policy_id}")
async def policy(policy_id: UUID, user_id: CurrentUser, session: Session):
    return jsonable_encoder(
        await service.owned(session, "policies", user_id, policy_id)
    )
