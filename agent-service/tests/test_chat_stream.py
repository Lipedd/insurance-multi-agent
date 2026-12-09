from typing import Annotated
from fastapi import Header
from app.modules.auth.dependencies import get_current_user_id

async def test_identity(user_id: Annotated[int, Header(alias="x-user-id", gt=0)]):
    return user_id

"""通过真实 HTTP 连接验证 SSE，不调用付费模型或数据库。"""

import asyncio
import json
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI

from app.core.exceptions import ApplicationError
from app.main import handle_application_error
from app.modules.chat.router import get_chat_service, router
from app.modules.chat.service import ChatService


class FakeRun:
    def __init__(self):
        self.release = asyncio.Event()
        self.closed = asyncio.Event()
        self.fail = False
        self.finished = False
        self.first = '你好，"小明"\n'
        self.source_data = None

    @property
    def extensions(self):
        async def custom():
            if self.source_data:
                yield {"type": "additional_info", "data": self.source_data}
        return {"custom": custom()}

    @property
    def messages(self):
        async def text():
            yield ""
            yield self.first
            await self.release.wait()
            if self.fail:
                raise RuntimeError("internal-secret-must-not-leak")
            yield "今年30岁。"

        async def messages():
            yield SimpleNamespace(text=text())

        return messages()

    async def output(self):
        self.finished = True
        return {}

    async def interrupts(self):
        return []

    async def __aiter__(self):
        def event(data):
            return {"method": "messages", "params": {"namespace": ["recommendation_plan"],
                "data": (data, {"langgraph_node": "model"})}}
        yield event({"event": "message-start", "message_id": "answer-1"})
        yield event({"delta": {"text": self.first}})
        if self.source_data:
            yield {"method": "custom", "params": {"namespace": ["recommendation_plan"],
                "data": {"type": "additional_info", "data": self.source_data}}}
        await self.release.wait()
        if self.fail:
            raise RuntimeError("internal-secret-must-not-leak")
        yield event({"delta": {"text": "今年30岁。"}})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed.set()


async def read_events(response):
    lines = []
    async for line in response.aiter_lines():
        if line:
            lines.append(line)
        elif lines:
            fields = dict(line.split(": ", 1) for line in lines if ": " in line)
            lines = []
            if "data" in fields:
                yield fields["event"], json.loads(fields["data"])


class ChatStreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.thread_id = uuid4()
        self.run = FakeRun()
        self.agent = SimpleNamespace(astream_events=AsyncMock(return_value=self.run),
            aget_state=AsyncMock(return_value=SimpleNamespace(values={}, interrupts=())))
        self.service = ChatService(None, self.agent)
        self.service.repository.try_lock = AsyncMock(return_value=True)

        async def find_owned(thread_id, user_id):
            return object() if thread_id == self.thread_id and user_id == 1 else None

        self.service.repository.find_owned = AsyncMock(side_effect=find_owned)
        app = FastAPI()
        app.include_router(router)
        app.add_exception_handler(ApplicationError, handle_application_error)
        app.dependency_overrides[get_chat_service] = lambda: self.service
        app.dependency_overrides[get_current_user_id] = test_identity
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="off"))
        self.server_task = asyncio.create_task(self.server.serve(sockets=[self.sock]))
        async with asyncio.timeout(10):
            while not self.server.started:
                if self.server_task.done():
                    await self.server_task
                    self.fail("测试服务启动失败")
                await asyncio.sleep(0.01)
        self.client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{self.sock.getsockname()[1]}", timeout=5,
        )
        self.body = {"thread_id": str(self.thread_id), "message": "你好"}

    async def asyncTearDown(self):
        self.run.release.set()
        await self.client.aclose()
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.sock.close()

    async def test_owned_validation_before_sse_headers(self):
        foreign = await self.client.post("/api/v1/chat", headers={"x-user-id": "2"}, json=self.body)
        missing = await self.client.post(
            "/api/v1/chat", headers={"x-user-id": "1"},
            json={**self.body, "thread_id": str(uuid4())},
        )
        self.assertEqual(foreign.status_code, 400)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(foreign.json(), missing.json())
        self.assertIn("application/json", foreign.headers["content-type"])
        self.agent.astream_events.assert_not_awaited()

    async def test_request_validation(self):
        for headers, body in [
            ({}, self.body), ({"x-user-id": "0"}, self.body),
            ({"x-user-id": "1"}, {**self.body, "message": ""}),
            ({"x-user-id": "1"}, {**self.body, "thread_id": "bad"}),
        ]:
            r = await self.client.post("/api/v1/chat", headers=headers, json=body)
            self.assertEqual(r.status_code, 422)
        self.agent.astream_events.assert_not_awaited()

    async def test_first_chunk_arrives_before_generation_finishes(self):
        async with self.client.stream("POST", "/api/v1/chat", headers={"x-user-id": "1"}, json=self.body) as r:
            self.assertEqual(r.status_code, 200)
            self.assertIn("text/event-stream", r.headers["content-type"])
            self.assertEqual(r.headers["x-accel-buffering"], "no")
            events = read_events(r)
            first = await asyncio.wait_for(anext(events), 3)
            self.assertEqual(first, ("message", self.run.first))
            self.assertFalse(self.run.release.is_set())
            self.assertFalse(self.run.finished)
            self.run.release.set()
            rest = [event async for event in events]
            self.assertEqual(rest, [("message", "今年30岁。"), ("done", "[DONE]")])
        self.assertTrue(self.run.finished)
        self.assertTrue(self.run.closed.is_set())
        args, kwargs = self.agent.astream_events.call_args
        self.assertEqual(args[0]["messages"][0].content, "你好")
        self.assertEqual(kwargs["version"], "v3")
        self.assertEqual(kwargs["config"]["configurable"]["thread_id"], str(self.thread_id))

    async def test_midstream_error_is_not_success(self):
        self.run.fail = True
        self.run.release.set()
        async with self.client.stream("POST", "/api/v1/chat", headers={"x-user-id": "1"}, json=self.body) as r:
            events = [event async for event in read_events(r)]
        self.assertEqual([event for event, _ in events], ["message", "error"])
        self.assertEqual(events[-1][1]["code"], "CHAT_STREAM_ERROR")
        self.assertNotIn("internal-secret", str(events))
        self.assertFalse(self.run.finished)
        self.assertTrue(self.run.closed.is_set())

    async def test_sources_arrive_while_text_is_still_streaming(self):
        self.run.source_data = {"ref-test-001": {"content": "等待期180天", "section_path": ["等待期"]}}
        async with self.client.stream("POST", "/api/v1/chat", headers={"x-user-id": "1"}, json=self.body) as r:
            events = read_events(r)
            received = [await asyncio.wait_for(anext(events), 3) for _ in range(2)]
            self.assertEqual({name for name, _ in received}, {"message", "additional_info"})
            self.assertFalse(self.run.finished)
            self.run.release.set()
            rest = [event async for event in events]
            self.assertEqual(rest[-1], ("done", "[DONE]"))

    async def test_disconnect_closes_upstream(self):
        async with self.client.stream("POST", "/api/v1/chat", headers={"x-user-id": "1"}, json=self.body) as r:
            events = read_events(r)
            await asyncio.wait_for(anext(events), 3)
        await asyncio.wait_for(self.run.closed.wait(), 3)
        self.assertFalse(self.run.finished)


if __name__ == "__main__":
    unittest.main()
