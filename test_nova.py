import asyncio, unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect
from fakeredis.aioredis import FakeRedis
import server as s
from google.genai import types

origin = {"origin": "http://testserver"}


class Sessions(unittest.TestCase):
    def setUp(self):
        for k, v in [
            ("KEY", None),
            ("CODE", ""),
            ("redis", FakeRedis()),
            ("trace", None),
        ]:
            self.enterContext(patch.object(s, k, v))
        self.c = self.enterContext(TestClient(s.app))

    def open(self):
        token = self.c.post("/session", headers=origin).json()["token"]
        ws = self.enterContext(self.c.websocket_connect("/voice", headers=origin))
        ws.send_text(token)
        return ws

    def test_limit(self):
        a = self.open()
        self.assertEqual(a.receive_json()["type"], "ready")
        b = self.open()
        self.assertEqual(b.receive_json()["type"], "ready")
        with self.assertRaises(WebSocketDisconnect) as e:
            self.open().receive_json()
        self.assertEqual(e.exception.code, 4429)
        for w, q, expect in [
            (a, "interview", "Python"),
            (b, "morning routine", "water"),
        ]:
            w.send_json({"text": q})
            self.assertIn(expect, w.receive_json()["text"])

    def test_jwt(self):
        self.assertEqual(self.c.post("/session").status_code, 403)
        with self.c.websocket_connect("/voice", headers=origin) as ws:
            ws.send_text("invalid")
            with self.assertRaises(WebSocketDisconnect) as e:
                ws.receive_json()
            self.assertEqual(e.exception.code, 4401)


class Audio(unittest.IsolatedAsyncioTestCase):
    async def test_bridge(self):
        s.config()
        ready = asyncio.Event()

        async def receive():
            await ready.wait()
            yield types.LiveServerMessage(server_content={"interrupted": True})
            yield types.LiveServerMessage(
                server_content={
                    "model_turn": {
                        "parts": [
                            {"inline_data": {"data": b"xx", "mime_type": "audio/pcm"}}
                        ]
                    }
                }
            )
            yield types.LiveServerMessage(
                tool_call={
                    "function_calls": [{"name": "local_time", "args": {}, "id": "t1"}]
                }
            )
            raise WebSocketDisconnect()

        live = SimpleNamespace(
            receive=receive,
            send_realtime_input=AsyncMock(side_effect=lambda **kw: ready.set()),
            send_tool_response=AsyncMock(),
        )
        ws = AsyncMock()

        async def frame():
            if ready.is_set():
                await asyncio.Event().wait()
            return b"yy"

        ws.receive_bytes.side_effect = frame
        with self.assertRaises(WebSocketDisconnect):
            await asyncio.wait_for(s.bridge(ws, live), 3)
        self.assertEqual(live.send_realtime_input.call_args.kwargs["audio"].data, b"yy")
        ws.send_bytes.assert_awaited_with(b"xx")
        ws.send_json.assert_any_await({"type": "stop"})
        live.send_tool_response.assert_awaited_once()

    async def test_pool(self):
        p = s.Pool()
        p.open = AsyncMock(side_effect=[(AsyncMock(), object()) for _ in range(3)])
        with patch.object(s, "active", {"a"}):
            async with p.lease() as a:
                await asyncio.sleep(0.02)
                standby = p.idle[1]
            async with p.lease() as b:
                self.assertIsNot(a, b)
                self.assertIs(b, standby)
        await p.close()

    async def test_language(self):
        self.assertIn("नमस्ते", await s.demo("hello", "hi"))
        self.assertIn("Aap", await s.demo("hello", "mix"))
        self.assertIn("IST", await s.demo("समय", "hi"))
