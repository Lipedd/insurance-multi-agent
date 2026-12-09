from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ParentChunk


class ParentChunkRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def delete_by_product(self, product_id: int):
        await self.session.execute(delete(ParentChunk).where(ParentChunk.product_id == product_id))

    def add_all(self, chunks: list[ParentChunk]):
        self.session.add_all(chunks)

    async def ids_by_product(self, product_id: int) -> list[str]:
        ids = await self.session.scalars(select(ParentChunk.id).where(ParentChunk.product_id == product_id))
        return [str(value) for value in ids]

    async def query_by_ids(self, ids: list[str], product_id: int):
        if not ids:
            return []
        result = await self.session.scalars(
            select(ParentChunk).where(
                ParentChunk.id.in_([UUID(value) for value in ids]),
                ParentChunk.product_id == product_id,
            )
        )
        return list(result)
