"""教学报价、订单和模拟出单；不连接支付网关或保险公司。"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from app.core.exceptions import BusinessError


def fail(message, code="INVALID_REQUEST", status=400):
    raise BusinessError(code, message, status)


def encode(value):
    return json.dumps(jsonable_encoder(value), ensure_ascii=False)


async def one(session, sql, **params):
    row = (await session.execute(text(sql), params)).mappings().first()
    return dict(row) if row else None


async def product(session, product_id):
    row = await one(
        session,
        "SELECT * FROM products WHERE id=:id AND status='active'",
        id=product_id,
    )
    if not row:
        fail("产品不存在或已下架", "PRODUCT_NOT_FOUND", 404)
    return row


async def pricing_schema(session, product_id):
    p = await product(session, product_id)
    row = await one(
        session,
        """SELECT s.*,b.mock_config FROM product_pricing_schemas s
        JOIN product_pricing_bindings b ON b.pricing_schema_id=s.id
        WHERE s.product_id=:id AND s.status='active' AND b.status='active'
        ORDER BY s.created_at DESC LIMIT 1""",
        id=product_id,
    )
    if row:
        return row
    # 教程只有三个产品的模板，其余使用明确标为演示的通用模板。
    return {
        "id": None,
        "schema_version": "demo-1",
        "mock_config": {
            "base_premium_by_plan": {"demo": float(p["min_premium"] or 100)},
            "age_factor": [{"min": 0, "max": 100, "factor": 1}],
            "coverage_unit": 100000,
            "coverage_factor_enabled": True,
        },
        "schema_json": {
            "title": p["name"] + "（教学演示试算）",
            "plan_options": [{"value": "demo", "label": "演示计划"}],
            "fields": [
                {
                    "key": "plan_code",
                    "label": "保障计划",
                    "type": "plan_select",
                    "required": True,
                    "options_ref": "plan_options",
                },
                {
                    "key": "insured.age",
                    "label": "被保人年龄",
                    "type": "integer",
                    "min": 0,
                    "max": 100,
                    "required": True,
                },
                {
                    "key": "coverage.coverage_amount",
                    "label": "演示保额",
                    "type": "money",
                    "options": [100000, 300000, 500000],
                    "required": True,
                },
            ],
        },
    }


def calculate(schema, config, answers):
    allowed = {field["key"] for field in schema["fields"]}
    if set(answers) - allowed:
        fail("试算参数中存在未定义的字段")
    for field in schema["fields"]:
        value = answers.get(field["key"])
        if value is None:
            if field.get("required"):
                fail(f"请填写{field['label']}")
            continue
        options = field.get("options") or schema.get(field.get("options_ref", ""), [])
        if options and value not in [
            o.get("value") if isinstance(o, dict) else o for o in options
        ]:
            fail(f"{field['label']}选项无效")
        if field["type"] in ("integer", "money"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                fail(f"{field['label']}必须是数字")
            if field["type"] == "integer" and int(value) != value:
                fail(f"{field['label']}必须是整数")
            if value < field.get("min", 0) or value > field.get("max", 100000000):
                fail(f"{field['label']}超出范围")
    bases = config["base_premium_by_plan"]
    plan = answers.get("plan_code")
    if plan not in bases:
        fail("保障计划无效")
    amount = Decimal(str(bases[plan]))
    age = answers.get("insured.age", 0)
    factors = [f for f in config.get("age_factor", []) if f["min"] <= age <= f["max"]]
    if config.get("age_factor") and not factors:
        fail("年龄超出试算范围")
    detail = {"基础保费": str(amount)}
    if factors:
        amount *= Decimal(str(factors[0]["factor"]))
        detail["年龄系数"] = factors[0]["factor"]
    for key, field in {
        "gender_factor": "insured.gender",
        "social_security_factor": "insured.social_security",
        "occupation_factor": "insured.occupation_class",
        "deductible_factor": "coverage.deductible",
    }.items():
        if key in config:
            factor = config[key][str(answers[field])]
            amount *= Decimal(str(factor))
            detail[key] = factor
    if config.get("coverage_factor_enabled"):
        ratio = Decimal(str(answers["coverage.coverage_amount"])) / Decimal(
            str(config["coverage_unit"])
        )
        amount *= ratio
        detail["保额系数"] = str(ratio)
    return amount.quantize(Decimal("0.01")), detail


async def quote(session, uid, data):
    async with session.begin():
        schema = await pricing_schema(session, data.product_id)
        amount, detail = calculate(
            schema["schema_json"], schema["mock_config"], data.answers
        )
        qid = uuid4()
        expires = datetime.now(timezone.utc) + timedelta(minutes=30)
        result = {
            "quote_id": str(qid),
            "product_id": data.product_id,
            "plan_code": data.answers["plan_code"],
            "pricing_mode": "demo_formula",
            "annual_premium": str(amount),
            "payment_frequency": "annual",
            "breakdown": detail,
            "expires_at": expires.isoformat(),
            "warnings": ["仅供教学演示，不是保险公司正式报价，不构成承保承诺"],
        }
        await session.execute(
            text("""INSERT INTO premium_quotes
            (id,user_id,product_id,request_params,answers,result,total_premium,pricing_mode,expires_at,pricing_schema_id,schema_version)
            VALUES (:id,:uid,:pid,CAST(:answers AS jsonb),CAST(:answers AS jsonb),CAST(:result AS jsonb),:amount,'demo_formula',:exp,:sid,:version)"""),
            {
                "id": qid,
                "uid": uid,
                "pid": data.product_id,
                "answers": encode(data.answers),
                "result": encode(result),
                "amount": amount,
                "exp": expires,
                "sid": schema["id"],
                "version": schema["schema_version"],
            },
        )
        return result


async def create_order(session, uid, data):
    key = hashlib.sha256(f"{uid}:{data.idempotency_key}".encode()).hexdigest()
    fingerprint = hashlib.sha256(
        encode(data.model_dump(exclude={"idempotency_key"})).encode()
    ).hexdigest()
    async with session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": key}
        )
        old = await one(
            session,
            "SELECT * FROM orders WHERE idempotency_key=:key AND user_id=:uid",
            key=key,
            uid=uid,
        )
        if old:
            if old["idempotency_fingerprint"] != fingerprint:
                fail("同一请求编号对应的订单内容已改变", "IDEMPOTENCY_CONFLICT", 409)
            return old
        if len(set(data.quote_ids)) != len(data.quote_ids):
            fail("报价不能重复")
        if bool(data.plan_id) != bool(data.item_id) or (
            data.item_id and len(data.quote_ids) != 1
        ):
            fail("方案与方案项必须一起提供，且对应一个报价")
        item = None
        if data.item_id:
            item = await one(
                session,
                """SELECT i.* FROM insurance_plan_items i JOIN insurance_plans p ON p.id=i.plan_id
                WHERE i.id=:iid AND p.id=:pid AND p.user_id=:uid FOR UPDATE OF i,p""",
                iid=data.item_id,
                pid=data.plan_id,
                uid=uid,
            )
            if not item:
                fail("方案项不存在", "PLAN_ITEM_NOT_FOUND", 404)
            if item["status"] == "insured":
                fail("该方案项已投保", "ALREADY_INSURED", 409)
        items, total = [], Decimal(0)
        for qid in data.quote_ids:
            q = await one(
                session,
                "SELECT * FROM premium_quotes WHERE id=:id AND user_id=:uid",
                id=qid,
                uid=uid,
            )
            if not q or q["expires_at"] <= datetime.now(timezone.utc):
                fail("报价不存在或已过期，请登录后重新试算", "QUOTE_EXPIRED")
            p = await product(session, q["product_id"])
            if item and item["product_id"] != p["id"]:
                fail("报价与方案产品不匹配")
            total += q["total_premium"]
            items.append(
                {
                    "product_id": p["id"],
                    "name": p["name"],
                    "quote_id": str(qid),
                    "premium": str(q["total_premium"]),
                    "answers": q["answers"],
                    "item_id": str(data.item_id) if item else None,
                }
            )
        oid = uuid4()
        await session.execute(
            text("""INSERT INTO orders
            (id,user_id,order_number,idempotency_key,idempotency_fingerprint,items,quote_ids,total_premium,recommendation_snapshot)
            VALUES (:id,:uid,:number,:key,:fp,CAST(:items AS jsonb),:quotes,:total,CAST(:snapshot AS jsonb))"""),
            {
                "id": oid,
                "uid": uid,
                "number": "DEMO-" + oid.hex[:20],
                "key": key,
                "fp": fingerprint,
                "items": encode(items),
                "quotes": data.quote_ids,
                "total": total,
                "snapshot": encode({"plan_id": data.plan_id}),
            },
        )
        return await one(session, "SELECT * FROM orders WHERE id=:id", id=oid)


async def owned(session, table, uid, identifier, lock=False):
    assert table in ("orders", "policies")
    row = await one(
        session,
        f"SELECT * FROM {table} WHERE id=:id AND user_id=:uid"
        + (" FOR UPDATE" if lock else ""),
        id=identifier,
        uid=uid,
    )
    if not row:
        fail("记录不存在", "NOT_FOUND", 404)
    return row


async def pay(session, uid, oid, data):
    if not data.accepted_notice or not data.accepted_health:
        fail("请确认教学演示说明和健康告知")
    async with session.begin():
        order = await owned(session, "orders", uid, oid, True)
        if order["status"] == "completed":
            return order
        if order["status"] != "pending_payment":
            fail("当前订单不能支付", "ORDER_STATE_CONFLICT", 409)
        for item in order["items"]:
            await product(session, item["product_id"])
            q = await one(
                session,
                "SELECT expires_at FROM premium_quotes WHERE id=:id",
                id=UUID(item["quote_id"]),
            )
            if q["expires_at"] <= datetime.now(timezone.utc):
                fail("报价已过期，请取消订单并重新试算", "QUOTE_EXPIRED")
            iid = UUID(item["item_id"]) if item.get("item_id") else None
            if iid:
                plan_item = await one(
                    session,
                    """SELECT i.* FROM insurance_plan_items i JOIN insurance_plans p ON p.id=i.plan_id
                    WHERE i.id=:iid AND p.user_id=:uid FOR UPDATE OF i,p""",
                    iid=iid,
                    uid=uid,
                )
                if not plan_item or plan_item["status"] == "insured":
                    fail(
                        "方案项已投保或已变更，请取消此订单", "PLAN_STATE_CONFLICT", 409
                    )
            pid = uuid4()
            # 订单与保单、方案状态在同一个事务中提交。
            await session.execute(
                text("""INSERT INTO policies
                (id,user_id,product_id,policy_number,status,effective_at,expires_at,holder_name,insured_name,
                 insured_id_no_masked,insured_phone,coverage_amount,premium_amount,payment_frequency,policy_snapshot,
                 coverage_snapshot,paid_at,issued_at,plan_item_id,order_id)
                VALUES (:id,:uid,:product,:number,'active',now(),now()+interval '1 year',:holder,:insured,
                :identity,:phone,:coverage,:premium,'annual',CAST(:snapshot AS jsonb),CAST(:answers AS jsonb),now(),now(),:iid,:oid)"""),
                {
                    "id": pid,
                    "uid": uid,
                    "product": item["product_id"],
                    "number": "DEMO-P-" + pid.hex[:20],
                    "holder": data.holder_name,
                    "insured": data.insured_name,
                    "identity": data.insured_id_no[:3]
                    + "***********"
                    + data.insured_id_no[-4:],
                    "phone": data.insured_phone,
                    "coverage": item["answers"].get("coverage.coverage_amount", 0),
                    "premium": Decimal(item["premium"]),
                    "snapshot": encode(
                        {
                            "demo": True,
                            "product_name": item["name"],
                            "notice": "教学模拟保单，无保险效力",
                        }
                    ),
                    "answers": encode(item["answers"]),
                    "iid": iid,
                    "oid": oid,
                },
            )
            if iid:
                await session.execute(
                    text(
                        "UPDATE insurance_plan_items SET status='insured',updated_at=now() WHERE id=:id"
                    ),
                    {"id": iid},
                )
                await session.execute(
                    text("""UPDATE insurance_plans SET version=version+1,updated_at=now(),status=CASE
                    WHEN EXISTS(SELECT 1 FROM insurance_plan_items WHERE plan_id=:id AND status!='insured') THEN 'applying'
                    ELSE 'insured' END WHERE id=:id"""),
                    {"id": plan_item["plan_id"]},
                )
        await session.execute(
            text("UPDATE orders SET status='completed',updated_at=now() WHERE id=:id"),
            {"id": oid},
        )
        return await owned(session, "orders", uid, oid)
