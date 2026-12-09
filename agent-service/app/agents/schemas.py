"""主图共享状态与后端注入的执行上下文。"""
from dataclasses import dataclass
from typing import Annotated, Any, Literal, NotRequired

from langgraph.graph import MessagesState
from pydantic import BaseModel, Field

Intent = Literal["chitchat", "recommendation_plan", "claim", "human_handoff", "fallback"]
AdditionalInfo = dict[str, Any]


def merge_additional_info(left: dict, right: dict) -> dict:
    # 不原地修改检查点中的旧对象；同一回答多次更新时也保留已有引用。
    merged = dict(left or {})
    for message_id, sources in (right or {}).items():
        merged[message_id] = {**merged.get(message_id, {}), **sources}
    return merged


class RouteResult(BaseModel):
    intent: Intent = Field(description="本轮消息应该进入的工作流")
    reason: str = Field(description="判断该意图的理由")


class InsuranceAgentState(MessagesState):
    previous_workflow: NotRequired[Intent]
    active_workflow: NotRequired[Intent]
    additional_info: Annotated[dict[str, AdditionalInfo], merge_additional_info]


@dataclass
class InsuranceAgentContext:
    # 由已校验会话归属的后端传入，模型不能指定用户身份。
    user_id: int
