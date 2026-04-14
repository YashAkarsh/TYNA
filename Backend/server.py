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

from pipecat.processors.aggregators.llm_context import LLMContext, NOT_GIVEN
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.transports.websocket.fastapi import FastAPIWebsocketTransport, FastAPIWebsocketParams
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.serializers.protobuf import ProtobufFrameSerializer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import EndFrame, LLMContextFrame 
from mcp import StdioServerParameters
from pipecat.services.mcp_service import MCPClient
from pipecat.frames.frames import TTSSpeakFrame
import shutil,asyncio
from pathlib import Path

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
print(BASE_DIR)
cached_tools = None

async def speak(task: PipelineTask, text: str):
    """Queues a TTSSpeakFrame to the pipeline. 
    It will be processed immediately by TTS without LLM intervention.
    """
    await task.queue_frame(TTSSpeakFrame(text=text))

mcp=MCPClient(
        server_params=StdioServerParameters(
            command='node',
            args=[
                os.path.join(
                BASE_DIR,
                "node_modules",
                "@modelcontextprotocol",
                "server-filesystem",
                "dist",
                "index.js"
            ),
                r'E:\Projects\TYNA\filesystem_mcp_testing'
                
            ]
        )
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    global cached_tools
    print("🚀 Starting MCP...")

    print("📦 Fetching tools once...")
    cached_tools = await asyncio.wait_for(mcp.get_tools_schema(), timeout=5)
    print("✅ MCP Ready")
    yield  
    print("🛑 Shutting down MCP...")


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

with open('SystemPrompt.txt','r',encoding="utf-8") as sysprompt:
    SYSTEM_PROMPT=sysprompt.read()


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
    llm = GroqLLMService(api_key=os.environ["GROQ_API_KEY"], model="llama-3.1-8b-instant")
    tts = KokoroTTSService(
        model_path=KOKORO_MODEL_PATH,
        voices_path=KOKORO_VOICES_PATH,
        settings=KokoroTTSService.Settings(voice="af_heart", language=Language.EN)
    )
    if cached_tools:
        await mcp.register_tools_schema(cached_tools, llm)
    context = LLMContext(messages=[{"role": "system", "content": SYSTEM_PROMPT}],tools=cached_tools)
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
        await asyncio.sleep(1.0)
        # 1. Update context so the LLM remembers it already said this
        context.add_message({"role": "assistant", "content": "Welcome back sir!"})
        # 2. Directly speak the message (this bypasses LLM thinking and goes straight to TTS)
        await speak(task, "Welcome back sir!")


    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        await task.queue_frames([EndFrame()])

    # active_tasks.add(task)
    runner = PipelineRunner(handle_sigint=False)
    try:
        await runner.run(task)
    except Exception as e:
        print(f"Pipeline error: {e}")
        await task.cancel()
    finally:
        # active_tasks.remove(task)
        pass

@app.post("/speak")
async def speak_anytime(text: str):
    """Trigger the agent to speak custom text in all active sessions."""
    if not active_tasks:
        return {"error": "No active sessions found"}, 404
        
    for task in active_tasks:
        await speak(task, text)
    return {"status": "Message queued for speech", "recipients": len(active_tasks)}

@app.get("/health")
async def health():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)