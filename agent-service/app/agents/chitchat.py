from typing import NotRequired

from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import StateGraph, START, END

from app.agents.schemas import InsuranceAgentState
from app.core.config import settings

MAX_CHITCHAT_COUNT = 3
LIMIT_REPLY = "我主要协助处理保险产品、投保和理赔咨询，请告诉我想办理或了解的事项。"
SYSTEM_MESSAGE = """你是保险智能客服，负责普通闲聊。回复友好自然，最多两句话，
自然引导回保险业务。不假装有个人经历或实时信息，不给医疗、法律、投资专业建议。"""


class ChitchatState(InsuranceAgentState):
    chitchat_count: NotRequired[int]


class ChitchatAgent:
    def __init__(self, model=None):
        self.model = model if model is not None else init_chat_model(
            model=settings.llm.chat_model, model_provider="deepseek",
            api_key=settings.llm.api_key,
            extra_body={"thinking": {"type": "disabled"}},
        )

    async def handle_chitchat(self, state: ChitchatState):
        count = state.get("chitchat_count", 0)
        if state.get("previous_workflow") != "chitchat":
            count = 0
        if count >= MAX_CHITCHAT_COUNT:
            return {"messages": [AIMessage(content=LIMIT_REPLY)]}
        # 不向闲聊模型传入其他Agent的工具调用，保留可读会话即可。
        messages = [m for m in state["messages"]
                    if m.type in ("human", "ai") and not getattr(m, "tool_calls", None) and m.text]
        response = await self.model.ainvoke([SystemMessage(content=SYSTEM_MESSAGE), *messages])
        return {"messages": [response], "chitchat_count": count + 1}

    def build(self):
        builder = StateGraph(ChitchatState)
        builder.add_node("handle_chitchat", self.handle_chitchat)
        builder.add_edge(START, "handle_chitchat")
        builder.add_edge("handle_chitchat", END)
        return builder.compile(checkpointer=True)


def init_chitchat_agent():
    return ChitchatAgent().build()
