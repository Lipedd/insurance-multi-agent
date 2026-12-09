from decimal import Decimal
from typing import Annotated, Any
from pydantic import BaseModel, ConfigDict, Field, model_validator

Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


class PlanItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    product_id: int = Field(gt=0)
    category: str | None = None
    priority: int = Field(default=1, ge=1)
    recommendation_reason: str | None = Field(default=None, max_length=2000)
    annual_premium_budget: Money | None = None


class InsurancePlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    plan_name: str = Field(min_length=1, max_length=120)
    summary: str | None = Field(default=None, max_length=4000)
    budget_note: str | None = Field(default=None, max_length=2000)
    insured_profile: dict[str, Any] = Field(default_factory=dict)
    annual_premium_budget: Money | None = None
    items: list[PlanItemCreate] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_products(self):
        ids = [item.product_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("方案中的产品不能重复")
        return self


class PlanUpdate(InsurancePlanCreate):
    version: int = Field(ge=1)
