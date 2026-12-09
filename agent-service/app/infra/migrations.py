"""幂等的增量迁移：不删除用户、方案、保单或知识库。"""

from sqlalchemy import text
from app.infra.database import engine

STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS rag_jobs (
        id UUID PRIMARY KEY, product_id BIGINT NOT NULL REFERENCES products(id),
        action TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued', result JSONB, error TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE UNIQUE INDEX IF NOT EXISTS rag_jobs_one_active ON rag_jobs(product_id)
        WHERE status IN ('queued','running')""",
    """CREATE TABLE IF NOT EXISTS auth_sessions (
        id UUID PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        refresh_hash VARCHAR(64) UNIQUE NOT NULL, expires_at TIMESTAMPTZ NOT NULL,
        revoked BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    "ALTER TABLE insurance_plans ADD COLUMN IF NOT EXISTS version INT NOT NULL DEFAULT 1",
    "ALTER TABLE insurance_plans ADD COLUMN IF NOT EXISTS budget_note TEXT",
    "ALTER TABLE policies ADD COLUMN IF NOT EXISTS plan_item_id UUID UNIQUE REFERENCES insurance_plan_items(id)",
    "ALTER TABLE policies ADD COLUMN IF NOT EXISTS order_id UUID REFERENCES orders(id)",
    "ALTER TABLE orders ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64)",
    """CREATE TABLE IF NOT EXISTS rag_ingestion_manifest (
        product_id BIGINT PRIMARY KEY REFERENCES products(id), file_hash VARCHAR(64) NOT NULL,
        clause_name TEXT NOT NULL, pipeline_version VARCHAR(40) NOT NULL,
        parents INT NOT NULL, children INT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
]


async def migrate():
    async with engine.begin() as connection:
        await connection.execute(text("SELECT pg_advisory_xact_lock(8829202601)"))
        for statement in STATEMENTS:
            await connection.execute(text(statement))
