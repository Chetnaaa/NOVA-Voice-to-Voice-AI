import asyncio, os, time, secrets, re, json
from contextlib import asynccontextmanager
from functools import lru_cache
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import jwt, httpx
from fastapi import FastAPI, WebSocket, Request, HTTPException, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from redis.asyncio import Redis

ROOT = Path(__file__).parent
KEY = os.getenv("GEMINI_API_KEY")
SECRET = os.getenv("NOVA_SECRET") or secrets.token_hex(32)
CODE = os.getenv("NOVA_ACCESS_CODE", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-live-preview")
TTL = 600
redis = Redis.from_url(os.environ["REDIS_URL"]) if os.getenv("REDIS_URL") else None
active = set()
trace = None
if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
    from langfuse import get_client

    trace = get_client()


@lru_cache(maxsize=1)
def prompt():
    return (ROOT / "prompt.txt").read_text()


def terms(q):
    return set(re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", q.lower())) - set(
        "a i my me is the what for in are to and please tell about your do".split()
    )


def search(q):
    hits = []
    for path in sorted((ROOT / "notes").glob("*.txt")):
        for paragraph in path.read_text().strip().split("\n\n"):
            score = len(terms(q) & terms(paragraph))
            if score:
                hits.append((score, path.name, paragraph[:900]))
    return [{"source": n, "text": p} for _, n, p in sorted(hits, reverse=True)[:2]]


async def tool(name, args):
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    if name == "local_time":
        return {"time": now.strftime("%I:%M %p IST, %d %B %Y")}
    if name == "search_notes":
        return {"notes": search(str(args.get("query", "")))}
    if name == "weather":
        try:
            async with httpx.AsyncClient(timeout=4) as client:
                r = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": 12.97,
                        "longitude": 77.59,
                        "current": "temperature_2m",
                    },
                )
                r.raise_for_status()
                return {
                    "Bengaluru °C": float(r.json()["current"]["temperature_2m"]),
                    "source": "Open-Meteo",
                }
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
    return {"error": "No verified results available."}


async def demo(q, lang):
    i = {"hi": 1, "mix": 2}.get(lang, 0)
    if terms(q) & {"time", "samay", "समय", "बजे"}:
        return (await tool("local_time", {}))["time"]
    if terms(q) & {"weather", "temperature", "मौसम"}:
        return json.dumps(await tool("weather", {}), ensure_ascii=False)
    hits = search(q)
    if hits:
        h = hits[0]
        return (
            ["From your notes", "आपके नोट्स से", "Aapke notes se"][i]
            + ": "
            + h["text"].split("\n")[-1]
            + " ["
            + h["source"]
            + "]"
        )
    return [
        "Hi, I’m Nova. Ask about your morning routine, interview prep or the time in India.",
        "नमस्ते, मैं नोवा हूँ। सुबह की दिनचर्या या समय पूछिए।",
        "Hi, main Nova hoon. Aap morning routine ya India ka time pooch sakte hain.",
    ][i]


def config():
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=prompt(),
        input_audio_transcription={},
        output_audio_transcription={},
        speech_config={
            "voice_config": {
                "prebuilt_voice_config": {
                    "voice_name": os.getenv("NOVA_VOICE", "Charon")
                }
            }
        },
        tools=[
            {
                "function_declarations": [
                    {
                        "name": "local_time",
                        "description": "Current date and time in India",
                    },
                    {
                        "name": "weather",
                        "description": "Current Bengaluru temperature",
                    },
                    {
                        "name": "search_notes",
                        "description": "Retrieve personal notes by keywords",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {"query": {"type": "STRING"}},
                            "required": ["query"],
                        },
                    },
                ]
            }
        ],
    )


class Pool:
    """One untouched standby socket. Never reuse a user's conversation."""

    def __init__(self):
        self.lock = asyncio.Lock()
        self.idle = None
        self.client = None

    async def open(self):
        if self.client is None:
            self.client = genai.Client(api_key=KEY).aio
        cm = self.client.live.connect(model=MODEL, config=config())
        return cm, await cm.__aenter__()

    async def expire(self, pair):
        await asyncio.sleep(25)
        async with self.lock:
            if self.idle is pair:
                self.idle = None
                await pair[0].__aexit__(None, None, None)

    async def warm(self):
        async with self.lock:
            if self.idle or len(active) != 1:
                return
            try:
                self.idle = await asyncio.wait_for(self.open(), 10)
                self.timer = asyncio.create_task(self.expire(self.idle))
            except Exception:
                return

    @asynccontextmanager
    async def lease(self):
        async with self.lock:
            pair = self.idle
            if pair:
                self.idle = None
                self.timer.cancel()
        cm, session = pair or await self.open()
        task = asyncio.create_task(self.warm())
        try:
            yield session
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await cm.__aexit__(None, None, None)

    async def close(self):
        if self.idle:
            self.timer.cancel()
            await self.idle[0].__aexit__(None, None, None)
        if self.client:
            await self.client.aclose()


pool = Pool()


@asynccontextmanager
async def lifespan(app):
    yield
    await pool.close()
    if redis:
        await redis.aclose()
    if trace:
        trace.flush()


app = FastAPI(lifespan=lifespan)


def origin_ok(conn):
    return conn.headers.get("origin") in (
        "http://" + conn.headers["host"],
        "https://" + conn.headers["host"],
    )


@app.post("/session")
async def session(request: Request):
    if not origin_ok(request) or (
        CODE
        and not secrets.compare_digest(
            request.headers.get("x-access-code", "").encode(), CODE.encode()
        )
    ):
        raise HTTPException(403)
    sid = secrets.token_hex(16)
    token = jwt.encode(
        {"sub": sid, "exp": int(time.time()) + 60, "aud": "nova"},
        SECRET,
        algorithm="HS256",
    )
    return {"token": token, "live": bool(KEY)}


async def bridge(ws, live):
    async def upstream():
        while True:
            data = await ws.receive_bytes()
            if not data or len(data) > 32000 or len(data) % 2:
                raise ValueError()
            await live.send_realtime_input(
                audio=types.Blob(data=data, mime_type="audio/pcm;rate=16000")
            )

    async def downstream():
        while True:
            async for msg in live.receive():
                sc = msg.server_content
                if sc:
                    if sc.interrupted:
                        await ws.send_json({"type": "stop"})
                    for who, part in [
                        ("You", sc.input_transcription),
                        ("NOVA", sc.output_transcription),
                    ]:
                        if part and part.text:
                            await ws.send_json(
                                {"type": "caption", "who": who, "text": part.text}
                            )
                    if sc.model_turn and not sc.interrupted:
                        for p in sc.model_turn.parts or []:
                            if p.inline_data and p.inline_data.data:
                                await ws.send_bytes(p.inline_data.data)
                    if sc.turn_complete:
                        await ws.send_json({"type": "end"})
                if msg.tool_call:
                    replies = []
                    for call in msg.tool_call.function_calls:
                        output = await tool(call.name, call.args or {})
                        replies.append(
                            types.FunctionResponse(
                                id=call.id, name=call.name, response=output
                            )
                        )
                        await ws.send_json({"type": "tool", "text": call.name})
                    if replies:
                        await live.send_tool_response(function_responses=replies)

    tasks = [asyncio.create_task(fn()) for fn in (upstream, downstream)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@app.websocket("/voice")
async def voice(ws: WebSocket):
    if not origin_ok(ws):
        return await ws.close(code=1008)
    await ws.accept()
    try:
        token = await asyncio.wait_for(ws.receive_text(), 5)
        sid = jwt.decode(
            token,
            SECRET,
            algorithms=["HS256"],
            audience="nova",
            options={"require": ["exp", "sub"]},
        )["sub"]
    except (jwt.InvalidTokenError, TimeoutError, KeyError):
        return await ws.close(code=4401)
    except WebSocketDisconnect:
        return
    if len(active) >= 2 or sid in active:
        return await ws.close(code=4429)
    active.add(sid)
    span = None
    try:
        async with asyncio.timeout(TTL):
            if redis and not await redis.set(
                "nova:" + sid, "live" if KEY else "demo", nx=True, ex=TTL
            ):
                return await ws.close(code=4401)
            if trace:
                span = trace.start_observation(
                    name="nova.session", metadata={"mode": "live" if KEY else "demo"}
                )
            if KEY:
                async with pool.lease() as live:
                    await ws.send_json({"type": "ready"})
                    await bridge(ws, live)
            else:
                await ws.send_json({"type": "ready"})
                while True:
                    msg = await ws.receive_json()
                    reply = await demo(str(msg["text"])[:500], msg.get("lang", "en"))
                    await ws.send_json({"type": "reply", "text": reply})
    except WebSocketDisconnect:
        pass
    except TimeoutError:
        await ws.close(code=4408)
    except Exception:
        await ws.close(code=1011)
    finally:
        active.discard(sid)
        if span:
            span.end()
        if redis:
            await redis.delete("nova:" + sid)


app.mount("/", StaticFiles(directory=ROOT / "ui", html=True))
