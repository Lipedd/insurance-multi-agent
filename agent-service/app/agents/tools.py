"""保险顾问使用的工具，复用业务 Service 查询真实产品。"""

from decimal import Decimal
import json
from typing import Annotated
from uuid import uuid4, uuid5, NAMESPACE_URL

from fastapi.encoders import jsonable_encoder
from langchain.tools import tool, ToolRuntime
from langgraph.config import get_stream_writer
from langgraph.types import interrupt
from pydantic import Field
from sqlalchemy import text

from app.agents.schemas import InsuranceAgentContext
from app.modules.insurance_plan.schemas import InsurancePlanCreate
from app.modules.insurance_plan.service import InsurancePlanService, InvalidPlan

from app.infra.database import AsyncSessionFactory
from app.modules.product.service import ProductService


@tool
async def query_candidate_products(
    categories: list[str],
    premium_min: Decimal | None = None,
    limit_per_category: int = 5,
) -> list[dict]:
    """根据险种和保费条件查询真实候选保险产品，供产品咨询和推荐使用。

    Args:
        categories: 产品分类列表，可选 medical、critical_illness、life、accident。
        premium_min: 最低保费上限，只返回最低保费严格小于该值的产品；不传则不限制。
        limit_per_category: 每个险种最多返回的产品数量，默认 5。
    """
    # 工具调用独立创建 Session，结束后自动释放数据库连接。
    async with AsyncSessionFactory() as session:
        products = await ProductService(session).list_candidates(
            categories=categories,
            premium_min=premium_min,
            limit_per_category=limit_per_category,
        )
        return jsonable_encoder(products)


@tool
async def query_product_clause(
    query: Annotated[str, Field(min_length=1)],
    product_id: Annotated[int, Field(gt=0)],
    k: Annotated[int, Field(ge=1, le=10)] = 3,
) -> str:
    """查询指定产品的保险条款，返回可引用的原文；产品 ID 应先通过产品查询工具确认。

    Args:
        query: 需要查询的条款问题，例如等待期、保障责任、免责条件。
        product_id: 平台真实产品 ID。
        k: 召回的子块数量，默认 3，范围 1～10；父块会去重。
    """
    from app.rag import get_retriever

    chunks = await get_retriever().retrieve(query, k, product_id)
    if not chunks:
        return "没有查询到相关保险条款，请如实告知用户，不能编造。"
    # 每次调用使用独立编号，避免同一回复查询多个产品时 ref-001 相互覆盖。
    call_prefix = uuid4().hex[:12]
    sources = {
        f"ref-{call_prefix}-{index:03d}": {
            "product_id": chunk.product_id, "clause_name": chunk.clause_name,
            "section_path": chunk.section_path, "content": chunk.content,
        }
        for index, chunk in enumerate(chunks, 1)
    }
    get_stream_writer()({"type": "additional_info", "data": sources})
    return json.dumps(sources, ensure_ascii=False)


@tool
async def save_insurance_plan(plan: InsurancePlanCreate,
                              runtime: ToolRuntime[InsuranceAgentContext]) -> dict:
    """将完整保险方案交给用户点击确认，确认后保存。只能使用查询到的真实产品ID。

    预算是参考值，不是正式报价；用户信息不足时先询问。不要自行假设用户已确认。
    """
    async with AsyncSessionFactory() as session:
        try:
            preview = await InsurancePlanService(session).preview(plan)
        except InvalidPlan:
            return {"message": "方案包含无效产品，请重新查询产品并调整方案。"}
    decision = interrupt({"plan": preview, "confirm_info": "是否确认保存这份保险推荐方案？",
                          "action": ["approve", "reject"]})
    if not isinstance(decision, dict) or decision.get("action") != "approve":
        reason = decision.get("reject_reason", "用户取消") if isinstance(decision, dict) else "用户取消"
        return {"message": f"用户取消保存保险方案，原因：{reason}"}
    user_id = runtime.context.user_id
    thread_id = runtime.config["configurable"]["thread_id"]
    plan_id = uuid5(NAMESPACE_URL, f"insurance-plan:{user_id}:{thread_id}:{runtime.tool_call_id}")
    async with AsyncSessionFactory() as session:
        try:
            await InsurancePlanService(session).create_plan(user_id, plan, plan_id)
        except InvalidPlan:
            return {"message": "产品状态已变化，未保存方案，请重新查询产品。"}
    return {"plan_id": str(plan_id), "message": "保险方案保存成功；保存不代表已经投保。"}


@tool
async def query_customer_claims(runtime: ToolRuntime[InsuranceAgentContext]) -> dict:
    """查询当前用户的保单和理赔进度；不接收模型传入的用户ID，不创建理赔申请。"""
    async with AsyncSessionFactory() as session:
        params = {"user_id": runtime.context.user_id}
        policies = (await session.execute(text("""
            SELECT p.id,p.product_id,p.policy_number,p.status,p.effective_at,p.expires_at,
                   pr.name AS product_name FROM policies p JOIN products pr ON pr.id=p.product_id
            WHERE p.user_id=:user_id ORDER BY p.created_at DESC LIMIT 50
        """), params)).mappings().all()
        claims = (await session.execute(text("""
            SELECT id,product_id,policy_id,claim_number,claim_type,description,status,amount,
                   submitted_at,updated_at FROM claims WHERE user_id=:user_id
            ORDER BY updated_at DESC LIMIT 50
        """), params)).mappings().all()
        return jsonable_encoder({"policies": [dict(p) for p in policies],
                                 "claims": [dict(c) for c in claims]})
