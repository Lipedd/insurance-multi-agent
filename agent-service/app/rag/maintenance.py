"""持久化任务队列；单个 PostgreSQL advisory lock 选出维护 worker。

扫描由管理员显式触发。文件变更不自动触发付费模型调用。
运行中断后重排队；内容 hash 相同则跳过，移出索引不删除原始 PDF。
"""

import asyncio
import hashlib
import json
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text, select
from app.core.config import APP_ROOT, settings
from app.core.exceptions import BusinessError
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, engine
from app.modules.auth.dependencies import get_current_user_id
from app.modules.product.models import Product
from .pipeline import RAGPipeline

router = APIRouter(prefix="/api/v1/knowledge", tags=["知识库维护"])
logger = get_logger(__name__)
VERSION = "parent-child-v2"


async def admin(user_id=Depends(get_current_user_id)):
    if user_id not in settings.auth.admin_user_ids:
        raise BusinessError("FORBIDDEN", "仅管理员可以维护知识库", 403)
    if not settings.rag.maintenance_enabled:
        raise BusinessError(
            "MAINTENANCE_DISABLED",
            "知识库维护请使用虚拟机上的完整部署入口，开发实例不修改知识库文件",
            503,
        )
    return user_id


def document_path(name):
    root = (APP_ROOT / "data/raw/kb").resolve()
    path = (root / name).resolve()
    if path.parent != root or path.suffix.lower() != ".pdf":
        raise BusinessError("INVALID_DOCUMENT", "条款文件名必须是当前目录内的 PDF", 400)
    return path


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


async def enqueue(session, pid, action):
    jid = uuid4()
    result = await session.execute(
        text("""INSERT INTO rag_jobs(id,product_id,action) VALUES (:id,:pid,:action)
        ON CONFLICT (product_id) WHERE status IN ('queued','running') DO NOTHING RETURNING id"""),
        {"id": jid, "pid": pid, "action": action},
    )
    return result.scalar_one_or_none()


@router.get("", dependencies=[Depends(admin)])
async def overview():
    async with AsyncSessionFactory() as s:
        rows = (
            (
                await s.execute(
                    text("""SELECT p.id,p.name,p.clause_name,m.file_hash,m.updated_at,
            (SELECT count(*) FROM parent_chunks pc WHERE pc.product_id=p.id) AS parents
            FROM products p LEFT JOIN rag_ingestion_manifest m ON m.product_id=p.id ORDER BY p.id""")
                )
            )
            .mappings()
            .all()
        )
        products = []
        for row in rows:
            path = document_path(row["clause_name"])
            products.append(
                {
                    **dict(row),
                    "file_exists": path.is_file(),
                    "changed": await asyncio.to_thread(file_hash, path)
                    != row["file_hash"],
                }
            )
        jobs = (
            (
                await s.execute(
                    text("SELECT * FROM rag_jobs ORDER BY created_at DESC LIMIT 50")
                )
            )
            .mappings()
            .all()
        )
        return jsonable_encoder({"products": products, "jobs": jobs})


@router.post("/scan", dependencies=[Depends(admin)])
async def scan():
    queued = []
    async with AsyncSessionFactory() as s, s.begin():
        products = (await s.scalars(select(Product))).all()
        for p in products:
            digest = await asyncio.to_thread(file_hash, document_path(p.clause_name))
            manifest = (
                (
                    await s.execute(
                        text(
                            "SELECT * FROM rag_ingestion_manifest WHERE product_id=:id"
                        ),
                        {"id": p.id},
                    )
                )
                .mappings()
                .first()
            )
            parents = await s.scalar(
                text("SELECT count(*) FROM parent_chunks WHERE product_id=:id"),
                {"id": p.id},
            )
            if not digest or p.status != "active":
                if parents:
                    jid = await enqueue(s, p.id, "purge")
                else:
                    continue
            elif (
                not manifest
                or manifest["file_hash"] != digest
                or manifest["pipeline_version"] != VERSION
                or not parents
            ):
                jid = await enqueue(s, p.id, "ingest")
            else:
                continue
            if jid:
                queued.append(str(jid))
    return {"queued": queued}


@router.post("/{product_id}/rebuild", dependencies=[Depends(admin)])
async def rebuild(product_id: int):
    async with AsyncSessionFactory() as s, s.begin():
        p = await s.get(Product, product_id)
        if not p:
            raise BusinessError("NOT_FOUND", "产品不存在", 404)
        if not document_path(p.clause_name).is_file():
            raise BusinessError("NO_DOCUMENT", "请先上传条款 PDF", 400)
        jid = await enqueue(s, product_id, "ingest")
        if not jid:
            raise BusinessError("JOB_BUSY", "该产品已有待处理任务", 409)
    return {"job_id": str(jid)}


@router.delete("/{product_id}", dependencies=[Depends(admin)])
async def remove(product_id: int):
    async with AsyncSessionFactory() as s, s.begin():
        if not await s.get(Product, product_id):
            raise BusinessError("NOT_FOUND", "产品不存在", 404)
        jid = await enqueue(s, product_id, "purge")
        if not jid:
            raise BusinessError("JOB_BUSY", "该产品已有待处理任务", 409)
    return {
        "job_id": str(jid),
        "message": "仅移除检索数据，保留 PDF。再次扫描或重建可重新入库。",
    }


@router.put("/{product_id}/document", dependencies=[Depends(admin)])
async def upload(product_id: int, request: Request):
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > 30 * 1024 * 1024:
            raise BusinessError("FILE_TOO_LARGE", "PDF 最大 30 MB", 413)
    if not data.startswith(b"%PDF-"):
        raise BusinessError("INVALID_PDF", "请上传 PDF 文件", 400)
    async with AsyncSessionFactory() as s, s.begin():
        p = await s.scalar(
            select(Product).where(Product.id == product_id).with_for_update()
        )
        if not p:
            raise BusinessError("NOT_FOUND", "产品不存在", 404)
        active = await s.scalar(
            text(
                "SELECT count(*) FROM rag_jobs WHERE product_id=:id AND status IN ('queued','running')"
            ),
            {"id": product_id},
        )
        if active:
            raise BusinessError("JOB_BUSY", "请等待当前维护任务完成", 409)
        path = document_path(p.clause_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            archive = APP_ROOT / "data/archive"
            archive.mkdir(exist_ok=True)
            (
                archive / (hashlib.sha256(path.read_bytes()).hexdigest() + ".pdf")
            ).write_bytes(path.read_bytes())
        temporary = path.with_suffix("." + uuid4().hex + ".tmp")
        temporary.write_bytes(data)
        temporary.replace(path)
        jid = await enqueue(s, product_id, "ingest")
    return {"job_id": str(jid)}


async def process(vector_store, job):
    async with AsyncSessionFactory() as s:
        p = await s.get(Product, job["product_id"])
    if job["action"] == "purge":
        await asyncio.to_thread(vector_store.delete, expr=f"product_id == {p.id}")
        async with AsyncSessionFactory() as s, s.begin():
            await s.execute(
                text("DELETE FROM parent_chunks WHERE product_id=:id"), {"id": p.id}
            )
            await s.execute(
                text("DELETE FROM rag_ingestion_manifest WHERE product_id=:id"),
                {"id": p.id},
            )
        return {"removed": True}
    digest = await asyncio.to_thread(file_hash, document_path(p.clause_name))
    if not digest:
        raise FileNotFoundError("条款 PDF 不存在")
    pipeline = RAGPipeline(vector_store)
    try:
        result = await pipeline.ingest(p)
    finally:
        pipeline.close()
    # 外部人工改文件时不记录新的 hash，下次扫描仍能发现未处理版本。
    async with AsyncSessionFactory() as s, s.begin():
        await s.execute(
            text("""INSERT INTO rag_ingestion_manifest(product_id,file_hash,clause_name,pipeline_version,parents,children)
            VALUES (:pid,:hash,:name,:version,:parents,:children) ON CONFLICT(product_id) DO UPDATE SET
            file_hash=EXCLUDED.file_hash,clause_name=EXCLUDED.clause_name,pipeline_version=EXCLUDED.pipeline_version,
            parents=EXCLUDED.parents,children=EXCLUDED.children,updated_at=now()"""),
            {
                "pid": p.id,
                "hash": digest,
                "name": p.clause_name,
                "version": VERSION,
                **result,
            },
        )
    return result


async def worker(vector_store, stop):
    while not stop.is_set():
        try:
            async with engine.connect() as leader:
                acquired = await leader.scalar(
                    text("SELECT pg_try_advisory_lock(8829202602)")
                )
                await leader.commit()
                if acquired:
                    try:
                        async with AsyncSessionFactory() as s, s.begin():
                            await s.execute(
                                text(
                                    "UPDATE rag_jobs SET status='queued' WHERE status='running'"
                                )
                            )
                        while not stop.is_set():
                            async with AsyncSessionFactory() as s, s.begin():
                                job = (
                                    (
                                        await s.execute(
                                            text(
                                                "SELECT * FROM rag_jobs WHERE status='queued' ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED"
                                            )
                                        )
                                    )
                                    .mappings()
                                    .first()
                                )
                                if job:
                                    await s.execute(
                                        text(
                                            "UPDATE rag_jobs SET status='running',updated_at=now() WHERE id=:id"
                                        ),
                                        {"id": job["id"]},
                                    )
                            if not job:
                                try:
                                    await asyncio.wait_for(stop.wait(), 3)
                                except TimeoutError:
                                    pass
                                continue
                            try:
                                result = await process(vector_store, job)
                                error = None
                                status = "completed"
                            except Exception:
                                logger.exception(
                                    "知识库维护失败", job_id=str(job["id"])
                                )
                                result = None
                                error = (
                                    "任务失败，请检查服务端日志，修正连接或文档后重试"
                                )
                                status = "failed"
                            async with AsyncSessionFactory() as s, s.begin():
                                await s.execute(
                                    text(
                                        "UPDATE rag_jobs SET status=:status,result=CAST(:result AS jsonb),error=:error,updated_at=now() WHERE id=:id"
                                    ),
                                    {
                                        "status": status,
                                        "result": json.dumps(result),
                                        "error": error,
                                        "id": job["id"],
                                    },
                                )
                    finally:
                        await leader.execute(
                            text("SELECT pg_advisory_unlock(8829202602)")
                        )
                        await leader.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("知识库维护 worker 连接中断")
        if not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), 5)
            except TimeoutError:
                pass
