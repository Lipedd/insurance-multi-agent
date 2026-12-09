from langchain_core.messages import AIMessage
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command

from app.agents.schemas import InsuranceAgentState, InsuranceAgentContext, Intent
from app.agents.intent_router import IntentRouter
from app.agents.chitchat import init_chitchat_agent
from app.agents.insurance_advisor import init_insurance_advisor
from app.agents.claim import init_claim_agent
from app.agents.history import collect_references


def find_previous_ai_message(messages):
    for message in reversed(messages[:-1]):
        if isinstance(message, AIMessage) and not message.tool_calls and message.text:
            return message.text
    return ""


def init_insurance_orchestrator(checkpointer, *, intent_router=None, chitchat=None,
                                advisor=None, claim=None):
    router = intent_router if intent_router is not None else IntentRouter()

    async def route_node(state: InsuranceAgentState) -> Command[Intent]:
        previous = state.get("active_workflow", "")
        context = f"上轮工作流：{previous}\n上轮AI回复：{find_previous_ai_message(state['messages'])}"
        result = await router.route(state["messages"][-1].text, context)
        if isinstance(result, str):
            return Command(update={"messages": [AIMessage(content=result)],
                                   "previous_workflow": previous, "active_workflow": "chitchat"}, goto=END)
        return Command(update={"previous_workflow": previous, "active_workflow": result.intent},
                       goto=result.intent)

    def save_references(state):
        # 在图内更新，引用随该节点检查点保存；不依赖浏览器连接仍然存活。
        return {"additional_info": collect_references(state["messages"])}

    builder = StateGraph(InsuranceAgentState, context_schema=InsuranceAgentContext)
    builder.add_node("route", route_node)
    builder.add_node("chitchat", chitchat if chitchat is not None else init_chitchat_agent())
    builder.add_node("recommendation_plan", advisor if advisor is not None else init_insurance_advisor())
    builder.add_node("claim", claim if claim is not None else init_claim_agent())
    builder.add_node("human_handoff", lambda state: {"messages": [AIMessage(
        content="当前演示系统尚未接入人工客服，请通过保险公司官方客服渠道联系人工处理。") ]})
    builder.add_node("fallback", lambda state: {"messages": [AIMessage(
        content="我还不能确定您的需求，请说明是想咨询保险、推荐方案还是了解理赔。") ]})
    builder.add_node("save_references", save_references)
    builder.add_edge(START, "route")
    for name in ("chitchat", "recommendation_plan", "claim", "human_handoff", "fallback"):
        builder.add_edge(name, "save_references")
    builder.add_edge("save_references", END)
    return builder.compile(checkpointer=checkpointer)
