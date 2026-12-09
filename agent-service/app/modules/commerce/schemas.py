from uuid import UUID
from typing import Any
from pydantic import BaseModel, Field, ConfigDict


class QuoteRequest(BaseModel):
    product_id: int = Field(gt=0)
    scenario: str = "default"
    answers: dict[str, Any]


class OrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote_ids: list[UUID] = Field(min_length=1, max_length=20)
    idempotency_key: str = Field(min_length=8, max_length=100)
    plan_id: UUID | None = None
    item_id: UUID | None = None


class Enrollment(BaseModel):
    holder_name: str = Field(min_length=2, max_length=60)
    insured_name: str = Field(min_length=2, max_length=60)
    insured_id_no: str = Field(pattern=r"^\d{17}[\dXx]$")
    insured_phone: str = Field(pattern=r"^1\d{10}$")
    accepted_notice: bool
    accepted_health: bool
