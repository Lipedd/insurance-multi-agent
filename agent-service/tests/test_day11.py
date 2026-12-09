"""真实 LangGraph 调度/检查点测试，模型和业务写入可控，不消耗 API 配额。"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.chitchat import ChitchatAgent, LIMIT_REPLY
from app.agents.history import pending_interrupts
from app.agents.intent_router import IntentRouter, match_social_intent
from app.agents.orchestrator import init_insurance_orchestrator
from app.agents.schemas import InsuranceAgentContext, RouteResult, merge_additional_info
from app.agents.tools import save_insurance_plan
from app.modules.chat.schemas import ChatRequest
from app.modules.chat.service import ChatService, ChatStateConflict
from app.modules.chat_thread.service import ChatThreadService


class ToolModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def placeholder(state):
    return {"messages": [AIMessage(content="业务回复")]}


def build_graph(saver, router, **kwargs):
    defaults = dict(chitchat=placeholder, advisor=placeholder, claim=placeholder)
    defaults.update(kwargs)
    return init_insurance_orchestrator(saver, intent_router=router, **defaults)


class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_router_rules_and_fallback(self):
        model = SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("offline")))
        router = IntentRouter(model)
        self.assertIn("您好", await router.route("你好！", ""))
        model.ainvoke.assert_not_awaited()
        self.assertIsNone(match_social_intent("好"))
        self.assertIsNone(match_social_intent("你好，我要理赔"))
        self.assertEqual((await router.route("我要理赔", "")).intent, "fallback")

    async def test_chitchat_limit_and_reset_survive_graph_rebuild(self):
        saver = InMemorySaver()
        model = SimpleNamespace(ainvoke=AsyncMock(side_effect=lambda *a, **k: AIMessage(content="闲聊回复")))
        router = SimpleNamespace(route=AsyncMock(return_value=RouteResult(intent="chitchat", reason="闲聊")))
        config = {"configurable": {"thread_id": str(uuid4())}}
        for index in range(4):
            graph = build_graph(saver, router, chitchat=ChitchatAgent(model).build())
            result = await graph.ainvoke({"messages": [HumanMessage("聊聊") ]}, config)
            self.assertEqual(result["messages"][-1].text, "闲聊回复" if index < 3 else LIMIT_REPLY)
        self.assertEqual(model.ainvoke.await_count, 3)
        router.route.return_value = RouteResult(intent="recommendation_plan", reason="产品")
        await graph.ainvoke({"messages": [HumanMessage("推荐保险")]}, config)
        router.route.return_value = RouteResult(intent="chitchat", reason="闲聊")
        result = await graph.ainvoke({"messages": [HumanMessage("讲个故事")]}, config)
        self.assertEqual(result["messages"][-1].text, "闲聊回复")
        self.assertEqual(model.ainvoke.await_count, 4)
        self.assertEqual(result["previous_workflow"], "recommendation_plan")

    async def test_greeting_skips_child(self):
        child = AsyncMock(side_effect=AssertionError("不应该进入闲聊子图"))
        graph = build_graph(InMemorySaver(), IntentRouter(SimpleNamespace()), chitchat=child)
        result = await graph.ainvoke({"messages": [HumanMessage("谢谢")]},
                                    {"configurable": {"thread_id": str(uuid4())}})
        self.assertEqual(result["active_workflow"], "chitchat")
        self.assertIn("不客气", result["messages"][-1].text)
        child.assert_not_awaited()

    async def test_multiple_tool_sources_persist_and_history_restores(self):
        @tool
        def clauses(number: int) -> str:
            """测试条款来源。"""
            return json.dumps({f"ref-test-{number}": {"content": f"条款{number}", "clause_name": "测试"}})
        model = ToolModel(responses=[
            AIMessage(content="", tool_calls=[{"name": "clauses", "args": {"number": n}, "id": f"call{n}"}
                                               for n in (1, 2)]),
            AIMessage(content="回答[ref-test-1]以及[ref-test-2]", id="final-answer"),
        ])
        saver = InMemorySaver()
        router = SimpleNamespace(route=AsyncMock(return_value=RouteResult(intent="recommendation_plan", reason="条款")))
        graph = build_graph(saver, router, advisor=create_agent(model, [clauses], checkpointer=True))
        thread_id = uuid4()
        config = {"configurable": {"thread_id": str(thread_id)}}
        result = await graph.ainvoke({"messages": [HumanMessage("查条款")]}, config)
        self.assertEqual(set(result["additional_info"]["final-answer"]), {"ref-test-1", "ref-test-2"})
        # 新Graph实例重新从检查点读取，相当于页面刷新/后端重建。
        restored = build_graph(saver, router)
        service = ChatThreadService(None, restored)
        service.repository.find_owned = AsyncMock(return_value=object())
        history = await service.get_history(thread_id, 1)
        self.assertEqual(len(history.messages), 2)
        self.assertEqual(set(history.messages[-1].additional_info), {"ref-test-1", "ref-test-2"})
        self.assertIsNone(history.interrupt)

    async def test_interrupt_approve_reject_and_rebuild(self):
        for action in ("approve", "reject"):
            with self.subTest(action=action):
                saver = InMemorySaver()
                model = ToolModel(responses=[
                    AIMessage(content="", tool_calls=[{"name": "save_insurance_plan", "id": "save-one",
                        "args": {"plan": {"plan_name": "测试方案", "items": [{"product_id": 6}]}}}]),
                    AIMessage(content="处理完成", id="after-confirm"),
                ])
                router = SimpleNamespace(route=AsyncMock(return_value=RouteResult(intent="recommendation_plan", reason="保存")))
                def make():
                    return build_graph(saver, router, advisor=create_agent(model, [save_insurance_plan],
                        context_schema=InsuranceAgentContext, checkpointer=True))
                graph = make()
                thread_id = uuid4()
                config = {"configurable": {"thread_id": str(thread_id)}}
                context = InsuranceAgentContext(user_id=7)
                session = AsyncMock()
                with patch("app.agents.tools.AsyncSessionFactory") as sessions, \
                     patch("app.agents.tools.InsurancePlanService") as service_class:
                    sessions.return_value.__aenter__ = AsyncMock(return_value=session)
                    sessions.return_value.__aexit__ = AsyncMock(return_value=False)
                    service = SimpleNamespace(preview=AsyncMock(return_value={"plan_name": "测试方案"}),
                                              create_plan=AsyncMock())
                    service_class.return_value = service
                    await graph.ainvoke({"messages": [HumanMessage("保存方案")]}, config, context=context)
                    service.create_plan.assert_not_awaited()
                    snapshot = await graph.aget_state(config)
                    self.assertEqual(pending_interrupts(snapshot)[0].value["plan"]["plan_name"], "测试方案")
                    graph = make()
                    result = await graph.ainvoke(Command(resume={"action": action, "reject_reason": "预算高"}),
                                                config, context=context)
                    self.assertFalse(pending_interrupts(await graph.aget_state(config)))
                    self.assertEqual(result["messages"][-1].text, "处理完成")
                    if action == "approve":
                        service.create_plan.assert_awaited_once()
                        self.assertEqual(service.create_plan.call_args.args[0], 7)
                    else:
                        service.create_plan.assert_not_awaited()

    async def test_decision_requires_pending_and_pending_rejects_new_message(self):
        agent = SimpleNamespace(aget_state=AsyncMock(return_value=SimpleNamespace(interrupts=())))
        service = ChatService(None, agent)
        service.repository.try_lock = AsyncMock(return_value=True)
        service.repository.find_owned = AsyncMock(return_value=object())
        with self.assertRaises(ChatStateConflict):
            await service.chat_stream(1, ChatRequest(thread_id=uuid4(), decision={"action": "approve"}))
        agent.aget_state.return_value = SimpleNamespace(interrupts=(SimpleNamespace(value={}),))
        with self.assertRaises(ChatStateConflict):
            await service.chat_stream(1, ChatRequest(thread_id=uuid4(), message="新问题"))


class SchemaTests(unittest.TestCase):
    def test_reference_merge_keeps_previous_answers_without_mutation(self):
        original = {"a": {"ref-1": {"content": "1"}}}
        result = merge_additional_info(original, {"a": {"ref-2": {}}, "b": {"ref-3": {}}})
        self.assertEqual(set(result["a"]), {"ref-1", "ref-2"})
        self.assertEqual(set(original["a"]), {"ref-1"})
        self.assertIn("b", result)

    def test_chat_request_rejects_ambiguous_and_forged_decisions(self):
        for body in ({}, {"message": " "}, {"decision": {"action": "invalid"}},
                     {"message": "同意", "decision": {"action": "approve"}},
                     {"decision": {"action": "approve", "user_id": 2}}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                ChatRequest(thread_id=uuid4(), **body)

    def test_uncited_and_grouped_sources_remain_recoverable(self):
        from langchain_core.messages import ToolMessage
        from app.agents.history import collect_references
        messages = [HumanMessage("问题"), ToolMessage(tool_call_id="x",
            content=json.dumps({"ref-a": {"content": "a"}, "ref-b": {"content": "b"}})),
            AIMessage(content="结论[ref-a, ref-b]", id="answer")]
        self.assertEqual(set(collect_references(messages)["answer"]), {"ref-a", "ref-b"})


if __name__ == "__main__":
    unittest.main()
