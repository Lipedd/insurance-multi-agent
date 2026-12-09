"""在项目根目录执行 uv run python scripts/ingest_rag.py --all。"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from app.infra.database import AsyncSessionFactory, engine
from app.modules.product.models import Product
from app.rag.models import ParentChunk
from app.rag.pipeline import RAGPipeline
from app.rag.vector_store import create_vector_store


async def run(args):
    store = None
    pipeline = None
    try:
        async with engine.begin() as connection:
            await connection.run_sync(lambda conn: ParentChunk.__table__.create(conn, checkfirst=True))
        async with AsyncSessionFactory() as session:
            query = select(Product).where(Product.status == "active").order_by(Product.id)
            if args.product_id:
                query = query.where(Product.id.in_(args.product_id))
            products = list(await session.scalars(query))
        if not products:
            raise SystemExit("未找到要处理的产品")
        store = await asyncio.to_thread(create_vector_store)
        pipeline = RAGPipeline(store)
        failures = []
        for product in products:
            print(f"开始处理产品 {product.id}: {product.name}", flush=True)
            try:
                result = await pipeline.ingest(product)
                print(json.dumps(result, ensure_ascii=False), flush=True)
            except Exception as exc:
                # 显式报告失败产品，不把部分成功误报为全部成功。
                print(f"产品 {product.id} 入库失败：{type(exc).__name__}: {exc}", flush=True)
                failures.append(product.id)
        if failures:
            raise SystemExit(f"未完成的产品：{failures}；修复后可用 --product-id 指定重试")
    finally:
        if pipeline:
            pipeline.close()
        if store:
            store.client.close()
            await store.aclient.close()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true")
    group.add_argument("--product-id", type=int, nargs="+")
    args = parser.parse_args()
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None) as runner:
        runner.run(run(args))
