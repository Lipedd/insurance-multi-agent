from uuid import UUID

from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator


class PlanDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "reject"]
    reject_reason: str | None = Field(default=None, max_length=2000)


class ChatRequest(BaseModel):
    """前端提交的会话 ID 与本轮消息。"""

    thread_id: UUID
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str | None = Field(default=None, min_length=1, max_length=20000)
    decision: PlanDecision | None = None

    @model_validator(mode="after")
    def exactly_one_input(self):
        if (self.message is None) == (self.decision is None):
            raise ValueError("message 和 decision 必须且只能提供一个")
        return self
