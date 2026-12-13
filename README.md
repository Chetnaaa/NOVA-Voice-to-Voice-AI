# Voice to Voice AI Specialist – NOVA

A personal voice assistant for English, Hindi and Hinglish. Ask Nova to look up a routine, rehearse an interview plan or check the time in India. Interrupt the answer and change direction mid-conversation.

![NOVA browser demo with synthetic notes](docs/demo.png)

## Run the free demo

On macOS with Python 3.12, open Terminal in the project folder and run

```bash
bash start.command
```

Open [localhost:8000](http://localhost:8000), click **Start session**, then type **How should I prepare for my interview?** The reply comes from a sample note and names the file. Select **Use mic** for one spoken turn in a compatible browser. Press Control+C in Terminal to stop.

For other platforms, install requirements.txt in a Python 3.12 virtual environment and run `python -m uvicorn server:app`. Alternatively run `docker compose up --build` for the app and Redis.

| Mode | Speech path | What to expect |
|---|---|---|
| Browser demo | Browser recognition → keyword lookup → device speech synthesis | No Gemini key. Voice availability depends on device. Some browsers send audio to a speech service. Sample notes remain in English. |
| Gemini Live | Mic → 16 kHz mono PCM → FastAPI → Gemini → 24 kHz playback | Native audio conversation, automatic language choice, tool calls, streaming captions and interruption events. Requires model access and may incur charges. |

## Enable live audio

Copy `.env.example` to `.env` locally. Set GEMINI_API_KEY and restart with the launcher. Keep secrets on the server. Use localhost or HTTPS and grant microphone access. The default voice is Charon. The requested [Gemini 3.1 Flash Live Preview](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-live-preview) is a legacy preview. Set GEMINI_MODEL to a compatible available model if needed. The application never silently switches providers.

Try “मेरी सुबह की दिनचर्या क्या है?” or “Nova, interview prep ka plan batao.” While Nova is speaking, say “Actually, sirf Python wala part.” Live interruption events clear queued audio. The Interrupt button stops current local playback only.

## Architecture

[Original design diagram](docs/architecture.png)

1. FastAPI checks the browser origin and optional access code, then signs a 60-second JWT. The WebSocket authenticates with its first frame.
2. A single worker admits two active sessions for up to ten minutes. Optional Redis records session mode under a random ID with an expiry. Conversation history stays on the live connection.
3. The pool opens an unused standby connection for up to 25 seconds after the first connection starts. This can consume provider quota. Each used socket is closed. The process caches the system prompt text, with no provider billing discount assumed.
4. Gemini can call three tools. Search ranks paragraphs from notes/*.txt by keyword overlap and supplies the top two to the model for retrieval-augmented generation. The clock returns India time. Weather requests a fixed Bengaluru temperature from [Open-Meteo](https://open-meteo.com/) and returns an unavailable response on failure.
5. Optional Langfuse observations record session duration and mode. Configure both keys and the correct regional endpoint. Audio and transcript text are excluded from the observation payload.

## Testing and limits

```bash
python -m pip install -r requirements.txt fakeredis==2.41.0
python -m unittest -v
```

The tests cover two simultaneous clients and rejection of a third, invalid credentials, demo language responses, standby isolation, and mocked audio routing with interruption and tool response. A simulated Chromium microphone smoke test also exercised capture and mute against a mock provider.

**Original project context.** The author reports response latency falling from 30 to 16 seconds and testing with two users. The original timing definition and distribution are unavailable. These figures do not establish performance of this independent portfolio build. For a new benchmark, record speech end to first audible response across repeated cold and warm runs, then report median and p95 separately.

**Boundaries.** This single-worker demo has no user accounts or per-user document permissions. A JWT issued to a guest only identifies a session. Keep the service on localhost with synthetic notes. All sessions can search the same files. Live operation sends audio and retrieved content to Google. External weather, hosted Langfuse, Docker and real Gemini audio need separate deployment checks.

[Chetna Srivastava](https://github.com/Chetnaaa)
