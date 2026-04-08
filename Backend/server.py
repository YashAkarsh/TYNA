# """
# Voice Agent Pipeline — FastAPI + Pipecat + Groq (Whisper + Llama) + Kokoro TTS (local, in-process)
# ----------------------------------------------------------------------------------------------------
# Kokoro runs entirely inside this process via kokoro-onnx.
# No separate TTS server needed. Model files are auto-downloaded on first run.

# Install dependencies:
#     pip install "pipecat-ai[groq,kokoro]" fastapi uvicorn python-dotenv

# Environment variables (.env):
#     GROQ_API_KEY=your_groq_key

# Optional — only needed if you want to use custom/local model files:
#     KOKORO_MODEL_PATH=/path/to/kokoro-v1.0.onnx
#     KOKORO_VOICES_PATH=/path/to/voices-v1.0.bin

# Run:
#     uvicorn voice_pipeline:app --host 0.0.0.0 --port 8000 --reload
# """

# import os

# from fastapi import FastAPI, WebSocket, WebSocketDisconnect
# from fastapi.middleware.cors import CORSMiddleware
# from dotenv import load_dotenv
# # --- Pipecat core ---
# from pipecat.frames.frames import EndFrame
# from pipecat.pipeline.pipeline import Pipeline
# from pipecat.pipeline.runner import PipelineRunner
# from pipecat.pipeline.task import PipelineParams, PipelineTask

# # --- Pipecat services (Updated for 2026 structure) ---
# from pipecat.services.groq.stt import GroqSTTService
# from pipecat.services.groq.llm import GroqLLMService
# from pipecat.services.kokoro.tts import KokoroTTSService  # The correct path
# from pipecat.transcriptions.language import Language

# # --- Pipecat transport + VAD ---
# from pipecat.transports.network.fastapi_websocket import (
#     FastAPIWebsocketTransport,
#     FastAPIWebsocketParams,
# )
# from pipecat.audio.vad.silero import SileroVADAnalyzer
# from contextlib import asynccontextmanager

# # --- Conversation context ---
# from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext

# load_dotenv()


# # ---------------------------------------------------------------------------
# # App setup
# # ---------------------------------------------------------------------------

# @asynccontextmanager
# async def lifespan(app: FastAPI):
#     yield


# app = FastAPI(lifespan=lifespan)

# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["*"],    # tighten this in production
#     allow_methods=["*"],
#     allow_headers=["*"],
# )

# SYSTEM_PROMPT = """You are a helpful, friendly voice assistant.
# Your name is Tyna (pronounced as Tina)
# Keep your answers concise and conversational — you are speaking, not writing.
# Avoid bullet points, markdown, or long paragraphs. Speak naturally."""


# # ---------------------------------------------------------------------------
# # WebSocket endpoint — one isolated pipeline per connected client
# # ---------------------------------------------------------------------------

# @app.websocket("/ws")
# async def websocket_endpoint(websocket: WebSocket):
#     await websocket.accept()

#     # ------------------------------------------------------------------
#     # 1. Transport
#     #    Bridges the FastAPI WebSocket ↔ Pipecat frame system.
#     #    - audio_in_enabled     : receive PCM audio chunks from Tauri
#     #    - audio_out_enabled    : send TTS audio chunks back to Tauri
#     #    - transcription_enabled: also forward transcript text to Tauri
#     #                             (handy for showing captions in your UI)
#     #    - vad_enabled          : detect when the user stops speaking
#     # ------------------------------------------------------------------
#     transport = FastAPIWebsocketTransport(
#         websocket=websocket,
#         params=FastAPIWebsocketParams(
#             audio_in_enabled=True,
#             audio_out_enabled=True,
#             transcription_enabled=True,
#             vad_enabled=True,
#             vad_analyzer=SileroVADAnalyzer(),
#             vad_audio_passthrough=True,
#         ),
#     )

#     # ------------------------------------------------------------------
#     # 2. STT — Whisper on Groq
#     #    Converts incoming audio frames → TranscriptionFrame
#     #    Swap model to "whisper-large-v3-turbo" for faster/cheaper STT.
#     # ------------------------------------------------------------------
#     stt = GroqSTTService(
#         api_key=os.environ["GROQ_API_KEY"],
#         model="whisper-large-v3",
#         language="en",              # set to None for auto language detection
#     )

#     # ------------------------------------------------------------------
#     # 3. LLM — Llama on Groq
#     #    Converts transcript → streamed text response frames
#     #    Swap to "llama3-8b-8192" for lower latency on weaker hardware.
#     # ------------------------------------------------------------------
#     llm = GroqLLMService(
#         api_key=os.environ["GROQ_API_KEY"],
#         model="llama-3.3-70b-versatile",
#     )

#     # ------------------------------------------------------------------
#     # 4. Conversation context
#     #    Maintains chat history across turns so the agent has memory.
#     #    context_aggregator wraps the LLM and handles appending both
#     #    the user transcript and the assistant reply to the history.
#     # ------------------------------------------------------------------
#     context = OpenAILLMContext(
#         messages=[{"role": "system", "content": SYSTEM_PROMPT}]
#     )
#     context_aggregator = llm.create_context_aggregator(context)

#     # ------------------------------------------------------------------
#     # 5. TTS — Kokoro (runs locally via kokoro-onnx, fully in-process)
#     #
#     #    Model files are auto-downloaded to ~/.cache/kokoro-onnx/ on
#     #    first run. To use your own local files instead, pass:
#     #        model_path="/path/to/kokoro-v1.0.onnx"
#     #        voices_path="/path/to/voices-v1.0.bin"
#     #
#     #    Available voices:
#     #      American female : af_heart, af_bella, af_nicole, af_sarah, af_sky
#     #      American male   : am_adam, am_michael
#     #      British female  : bf_emma, bf_isabella
#     #      British male    : bm_george, bm_lewis
#     #
#     #    Settings can be updated mid-conversation by pushing a
#     #    TTSUpdateSettingsFrame into the pipeline (e.g. to change voice).
#     # ------------------------------------------------------------------
#     tts = KokoroTTSService(
#         model_path=os.environ.get("KOKORO_MODEL_PATH"),   # None = auto-download
#         voices_path=os.environ.get("KOKORO_VOICES_PATH"), # None = auto-download
#         settings=KokoroTTSService.Settings(
#             voice="af_heart",
#             language=Language.EN,
#         ),
#     )

#     # ------------------------------------------------------------------
#     # 6. Pipeline — wire all stages together in order
#     # ------------------------------------------------------------------
#     pipeline = Pipeline(
#         [
#             transport.input(),               # raw audio in from Tauri
#             stt,                             # audio  → transcript
#             context_aggregator.user(),       # append transcript to history
#             llm,                             # transcript → response text
#             tts,                             # response text → PCM audio
#             transport.output(),              # PCM audio out to Tauri
#             context_aggregator.assistant(),  # append response to history
#         ]
#     )

#     # ------------------------------------------------------------------
#     # 7. Task + Runner
#     #    allow_interruptions=True lets the user cut the agent off
#     #    mid-sentence — the pipeline cancels the current TTS stream.
#     # ------------------------------------------------------------------
#     task = PipelineTask(
#         pipeline,
#         params=PipelineParams(
#             allow_interruptions=True,
#             enable_metrics=True,
#             report_only_initial_ttfb=True,
#         ),
#     )

#     @transport.event_handler("on_client_connected")
#     async def on_connected(transport, client):
#         # Prime the pipeline so context is ready on the first user turn
#         await task.queue_frames(
#             [context_aggregator.user().get_context_frame()]
#         )

#     @transport.event_handler("on_client_disconnected")
#     async def on_disconnected(transport, client):
#         await task.queue_frames([EndFrame()])

#     runner = PipelineRunner(handle_sigint=False)
#     try:
#         await runner.run(task)
#     except WebSocketDisconnect:
#         await task.cancel()


# # ---------------------------------------------------------------------------
# # Health check
# # ---------------------------------------------------------------------------

# @app.get("/health")
# async def health():
#     return {"status": "ok"}


# # ---------------------------------------------------------------------------
# # Dev entry point
# # ---------------------------------------------------------------------------

# if __name__ == "__main__":
#     import uvicorn
#     uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)


# import os
# import uvicorn
# from contextlib import asynccontextmanager
# from dotenv import load_dotenv
# from fastapi import FastAPI, WebSocket, WebSocketDisconnect
# from fastapi.middleware.cors import CORSMiddleware

# # --- Pipecat core ---
# from pipecat.frames.frames import EndFrame
# from pipecat.pipeline.pipeline import Pipeline
# from pipecat.pipeline.runner import PipelineRunner
# from pipecat.pipeline.task import PipelineParams, PipelineTask

# # --- Pipecat services (Fixed Imports) ---
# from pipecat.services.groq.stt import GroqSTTService
# from pipecat.services.groq.llm import GroqLLMService
# from pipecat.services.kokoro.tts import KokoroTTSService 
# from pipecat.transcriptions.language import Language

# # --- Pipecat transport + VAD ---
# from pipecat.transports.network.fastapi_websocket import (
#     FastAPIWebsocketTransport,
#     FastAPIWebsocketParams,
# )
# from pipecat.audio.vad.silero import SileroVADAnalyzer

# # --- Conversation context ---
# from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext

# load_dotenv()

# @asynccontextmanager
# async def lifespan(app: FastAPI):
#     yield

# app = FastAPI(lifespan=lifespan)

# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["*"],
#     allow_methods=["*"],
#     allow_headers=["*"],
# )

# SYSTEM_PROMPT = """You are a helpful, friendly voice assistant named Tyna (pronounced Tina).
# Keep answers concise and conversational. Avoid markdown or long paragraphs. Speak naturally."""

# @app.websocket("/ws")
# async def websocket_endpoint(websocket: WebSocket):
#     await websocket.accept()

#     transport = FastAPIWebsocketTransport(
#         websocket=websocket,
#         params=FastAPIWebsocketParams(
#             audio_in_enabled=True,
#             audio_out_enabled=True,
#             transcription_enabled=True,
#             vad_enabled=True,
#             vad_analyzer=SileroVADAnalyzer(),
#             vad_audio_passthrough=True,
#         ),
#     )

#     stt = GroqSTTService(
#         api_key=os.environ["GROQ_API_KEY"],
#         model="whisper-large-v3",
#         language="en",
#     )

#     llm = GroqLLMService(
#         api_key=os.environ["GROQ_API_KEY"],
#         model="llama-3.3-70b-versatile",
#     )

#     tts = KokoroTTSService(
#         model_path=os.environ.get("KOKORO_MODEL_PATH"),
#         voices_path=os.environ.get("KOKORO_VOICES_PATH"),
#         settings=KokoroTTSService.Settings(
#             voice="af_heart",
#             language=Language.EN,
#         ),
#     )

#     context = OpenAILLMContext(
#         messages=[{"role": "system", "content": SYSTEM_PROMPT}]
#     )
#     context_aggregator = llm.create_context_aggregator(context)

#     pipeline = Pipeline([
#         transport.input(),
#         stt,
#         context_aggregator.user(),
#         llm,
#         tts,
#         transport.output(),
#         context_aggregator.assistant(),
#     ])

#     task = PipelineTask(
#         pipeline,
#         params=PipelineParams(
#             allow_interruptions=True,
#             enable_metrics=True,
#             report_only_initial_ttfb=True,
#         ),
#     )

#     @transport.event_handler("on_client_connected")
#     async def on_connected(transport, client):
#         await task.queue_frames([context_aggregator.user().get_context_frame()])

#     @transport.event_handler("on_client_disconnected")
#     async def on_disconnected(transport, client):
#         await task.queue_frames([EndFrame()])

#     runner = PipelineRunner(handle_sigint=False)
#     try:
#         await runner.run(task)
#     except (WebSocketDisconnect, Exception):
#         await task.cancel()

# if __name__ == "__main__":
#     uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)

import os
import uvicorn
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from pipecat.frames.frames import EndFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask

from pipecat.services.groq.stt import GroqSTTService
from pipecat.services.groq.llm import GroqLLMService
from pipecat.services.kokoro.tts import KokoroTTSService 
from pipecat.transcriptions.language import Language

# Updated aggregator for 2026 standards
# --- Fixed Aggregator Imports ---
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.transports.websocket.fastapi import FastAPIWebsocketTransport, FastAPIWebsocketParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.serializers.protobuf import ProtobufFrameSerializer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import EndFrame, LLMContextFrame  # <--- Added LLMContextFrame

load_dotenv()

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield

app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# SYSTEM_PROMPT = "You are Tyna, a friendly voice assistant. Keep answers very short and natural."
with open('SystemPrompt.txt','r',encoding="utf-8") as sysprompt:
    SYSTEM_PROMPT=sysprompt.read()
    print(SYSTEM_PROMPT)

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    KOKORO_MODEL_PATH=r"C:\Users\My Pc\.cache\kokoro-onnx\kokoro-v1.0.onnx"
    KOKORO_VOICES_PATH=r"C:\Users\My Pc\.cache\kokoro-onnx\voices-v1.0.bin"
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            serializer=ProtobufFrameSerializer(),
            audio_in_enabled=True,
            audio_out_enabled=True,
            transcription_enabled=True,
            vad_enabled=True,
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(threshold=0.2)
            ),
            vad_audio_passthrough=True,
        ),
    )

    stt = GroqSTTService(api_key=os.environ["GROQ_API_KEY"], model="whisper-large-v3-turbo")
    llm = GroqLLMService(api_key=os.environ["GROQ_API_KEY"], model="llama-3.3-70b-versatile")
    tts = KokoroTTSService(
        model_path=KOKORO_MODEL_PATH,
        voices_path=KOKORO_VOICES_PATH,
        settings=KokoroTTSService.Settings(voice="af_heart", language=Language.EN)
    )

    # Modernized context
    context = LLMContext(messages=[{"role": "system", "content": SYSTEM_PROMPT}])
    context_aggregator = LLMContextAggregatorPair(context)

    pipeline = Pipeline([
        transport.input(),
        stt,
        context_aggregator.user(),
        llm,
        tts,
        transport.output(),
        context_aggregator.assistant(),
    ])

    task = PipelineTask(pipeline, params=PipelineParams(allow_interruptions=True))

    @transport.event_handler("on_client_connected")
    async def on_connected(transport, client):
        # This is the "Prime" command. We wrap the 'context' object 
        # in an LLMContextFrame to trigger the initial greeting.
        await task.queue_frames([LLMContextFrame(context)])

    # @transport.event_handler("on_client_connected")
    # async def on_connected(transport, client):
    #     # Trigger the initial greeting
    #     await task.queue_frames([context_aggregator.user().get_context_frame()])

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        await task.queue_frames([EndFrame()])

    runner = PipelineRunner(handle_sigint=False)
    try:
        await runner.run(task)
    except Exception:
        await task.cancel()

@app.get("/health")
async def health():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)