import os
import json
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
from pipecat.frames.frames import EndFrame, Frame, LLMContextFrame, TTSSpeakFrame, TextFrame
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.services.llm_service import FunctionCallParams
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema

from mcp import StdioServerParameters, ClientSession
from mcp.client.stdio import stdio_client

import asyncio
from pathlib import Path
from loguru import logger

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT_TEMPLATE_PATH = BACKEND_DIR / "SystemPrompt.txt"
SETTINGS_PATH = BACKEND_DIR / "Settings/general_settings.json"



ESSENTIAL_TOOLS = {
    "create_directory",
    "list_directory",
    "read_file",
    "write_file",
    "move_file",
    "search_files",
    "get_file_info",
}


class PersistentMCPSession:
    """Manages a long-lived MCP stdio session with the filesystem server."""

    def __init__(self):
        self._session: ClientSession | None = None
        self._client_cm = None          # stdio_client context manager
        self._session_cm = None         # ClientSession context manager
        self._streams = None
        self._tools_schema: ToolsSchema | None = None
        self._preconverted_tools = None # OpenAI-format tools (cached, not re-converted per call)
        self._allowed_dirs: list[str] = []

    # ── Properties ──────────────────────────────────────────
    @property
    def is_connected(self) -> bool:
        return self._session is not None

    @property
    def allowed_dirs(self) -> list[str]:
        return list(self._allowed_dirs)

    @property
    def tools_schema(self) -> ToolsSchema | None:
        return self._tools_schema

    # ── Lifecycle ───────────────────────────────────────────
    async def start(self, allowed_dirs: list[str]):
        """Spawn the MCP filesystem server and establish a persistent session.
        
        Args:
            allowed_dirs: List of directory paths to pass as CLI args to the
                          filesystem MCP server (it requires them as arguments).
        """
        if self.is_connected:
            await self.stop()

        self._allowed_dirs = allowed_dirs

        mcp_server_script = os.path.join(
            BASE_DIR,
            "node_modules",
            "@modelcontextprotocol",
            "server-filesystem",
            "dist",
            "index.js"
        )

        server_params = StdioServerParameters(
            command='node',
            args=[mcp_server_script] + allowed_dirs
        )

        logger.info(f"🚀 Starting persistent MCP session with dirs: {allowed_dirs}")

        # Open the stdio client (spawns node.js process)
        self._client_cm = stdio_client(server_params)
        self._streams = await self._client_cm.__aenter__()

        # Open the MCP session on top of the streams
        self._session_cm = ClientSession(self._streams[0], self._streams[1])
        self._session = await self._session_cm.__aenter__()

        # Perform the MCP handshake
        await self._session.initialize()

        # Fetch available tools (filtered to essentials only)
        available_tools = await self._session.list_tools()
        tool_schemas: list[FunctionSchema] = []

        for tool in available_tools.tools:
            if tool.name not in ESSENTIAL_TOOLS:
                logger.debug(f"Skipping non-essential tool: {tool.name}")
                continue
            properties = tool.inputSchema.get("properties", {})
            required = tool.inputSchema.get("required", [])
            schema = FunctionSchema(
                name=tool.name,
                description=tool.description,
                properties=properties,
                required=required,
            )
            tool_schemas.append(schema)

        self._tools_schema = ToolsSchema(standard_tools=tool_schemas)

        # Pre-convert to OpenAI format ONCE so the adapter doesn't
        # re-convert on every single LLM call
        from pipecat.adapters.services.open_ai_adapter import OpenAILLMAdapter
        adapter = OpenAILLMAdapter()
        self._preconverted_tools = adapter.to_provider_tools_format(self._tools_schema)

        logger.info(f"✅ MCP session ready — {len(tool_schemas)} tools registered (of {len(available_tools.tools)} available)")

    async def stop(self):
        """Tear down the MCP session and kill the Node.js process."""
        logger.info("🛑 Stopping persistent MCP session...")
        try:
            if self._session_cm:
                await self._session_cm.__aexit__(None, None, None)
        except Exception as e:
            logger.warning(f"Session cleanup error: {e}")
        try:
            if self._client_cm:
                await self._client_cm.__aexit__(None, None, None)
        except Exception as e:
            logger.warning(f"Client cleanup error: {e}")

        self._session = None
        self._session_cm = None
        self._client_cm = None
        self._streams = None
        self._tools_schema = None
        self._allowed_dirs = []

    async def restart(self, new_dirs: list[str]):
        """Stop and restart with new allowed directories."""
        await self.stop()
        await self.start(new_dirs)

    # ── Tool Execution ──────────────────────────────────────
    async def call_tool(self, function_name: str, arguments: dict) -> str:
        """Call a tool on the already-running MCP session. No cold-start."""
        if not self.is_connected:
            return "Error: MCP session is not connected. Please configure allowed directories first."

        logger.debug(f"Calling MCP tool '{function_name}' with args: {arguments}")

        try:
            result = await self._session.call_tool(function_name, arguments=arguments)
        except Exception as e:
            error_msg = f"Error calling MCP tool {function_name}: {str(e)}"
            logger.error(error_msg)
            return error_msg

        # Extract text content from the result
        response = ""
        if result and hasattr(result, "content") and result.content:
            for content in result.content:
                if hasattr(content, "text") and content.text:
                    response += content.text

        return response if response else "Tool executed successfully."


# ═══════════════════════════════════════════════════════════════
#  Global State
# ═══════════════════════════════════════════════════════════════

persistent_mcp = PersistentMCPSession()


# ═══════════════════════════════════════════════════════════════
#  Dynamic System Prompt
# ═══════════════════════════════════════════════════════════════

def build_system_prompt(allowed_dirs: list[str]) -> str:
    """Build the system prompt with allowed directories injected.
    
    Reads the template from SystemPrompt.txt and replaces the
    {ALLOWED_DIRS_BLOCK} placeholder with concrete path instructions.
    """
    with open(SYSTEM_PROMPT_TEMPLATE_PATH, 'r', encoding='utf-8') as f:
        template = f.read()

    if not allowed_dirs:
        dirs_block = (
            "- No allowed directories are configured yet.\n"
            "- If the user asks for any file/folder operation, tell them to configure allowed directories first via the settings."
        )
    elif len(allowed_dirs) == 1:
        d = allowed_dirs[0]
        dirs_block = (
            f"- Your allowed base directory is: {d}\n"
            f"- ALL file/folder operations MUST use this exact directory as the base path.\n"
            f"- When the user says 'create a folder named X', the path argument MUST be: {d}\\X\n"
            f"- When the user says 'create a file named Y', the path argument MUST be: {d}\\Y\n"
            f"- NEVER guess or fabricate paths. ALWAYS prefix with the exact base directory above.\n"
            f"- If the user specifies a subdirectory, append it: {d}\\subdir\\filename"
        )
    else:
        lines = ["- Your allowed base directories are:"]
        for i, d in enumerate(allowed_dirs, 1):
            lines.append(f"  {i}. {d}")
        lines.append(f"- ALL file/folder operations MUST use one of these directories as the base path.")
        lines.append(f"- When the user says 'create a folder named X' without specifying where, use the first directory: {allowed_dirs[0]}\\X")
        lines.append(f"- If the user specifies a location that matches one of the directories, use that one.")
        lines.append(f"- NEVER guess or fabricate paths. ALWAYS prefix with one of the exact base directories above.")
        dirs_block = "\n".join(lines)

    return template.replace("{ALLOWED_DIRS_BLOCK}", dirs_block)


# Build a default prompt (no dirs configured yet)
SYSTEM_PROMPT = build_system_prompt([])


def load_settings() -> dict:
    """Load settings from settings.json. Returns defaults if file doesn't exist."""
    if SETTINGS_PATH.exists():
        with open(SETTINGS_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"allowed_directories": []}


def save_settings(settings: dict):
    """Save settings to settings.json."""
    with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
        json.dump(settings, f, indent=2)


# ═══════════════════════════════════════════════════════════════
#  Function Call Text Filter (Stateful / Streaming-safe)
#  Some LLMs output tool calls as text instead of using the
#  structured tool_calls mechanism. Since text arrives in tiny
#  streaming chunks, we can't regex-match the full pattern.
#  Instead, we track state: buffer text between "<function" and
#  "</function>", parse it, and actually execute the tool.
# ═══════════════════════════════════════════════════════════════

import re

# Parses: <function(name)(args)</function>  OR  <function(name)=args</function>
_SIMULATED_CALL_RE = re.compile(
    r'<function\((\w+)\)[=(](.*?)(?:\)|)\s*</function>',
    re.DOTALL
)


class FunctionCallTextFilter(FrameProcessor):
    """Intercepts simulated function call text, executes the tool, and speaks the result.
    
    When the LLM outputs a function call as text instead of using structured
    tool_calls, this filter:
      1. Suppresses the text so TTS doesn't speak it
      2. Buffers the chunks to reconstruct the full call
      3. Parses the function name and arguments
      4. Executes the tool via the persistent MCP session
      5. Pushes the result as a TextFrame so TTS speaks it
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._suppressing = False
        self._buffer = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame) and frame.text:
            text = frame.text

            # Check for function call start marker
            if '<function' in text and not self._suppressing:
                self._suppressing = True
                self._buffer = ""

                # Keep any text BEFORE the marker
                before = text.split('<function')[0]
                if before.strip():
                    frame.text = before
                    await self.push_frame(frame, direction)

                # Start buffering from the marker
                self._buffer = '<function' + text.split('<function', 1)[1]

                # Check if the closing tag is also in this same chunk
                if '</function>' in text:
                    await self._execute_buffered_call(direction)
                return

            # While suppressing, buffer chunks
            if self._suppressing:
                self._buffer += text
                if '</function>' in text:
                    await self._execute_buffered_call(direction)
                return

        # Pass through all non-text frames and normal text
        await self.push_frame(frame, direction)

    async def _execute_buffered_call(self, direction: FrameDirection):
        """Parse the buffered function call text and execute the tool."""
        self._suppressing = False
        raw = self._buffer
        self._buffer = ""

        # Try to parse the function name and arguments
        match = _SIMULATED_CALL_RE.search(raw)
        if not match:
            logger.warning(f"Could not parse simulated function call: {raw[:200]}")
            return

        func_name = match.group(1)
        args_str = match.group(2).strip()

        try:
            arguments = json.loads(args_str)
        except json.JSONDecodeError:
            logger.warning(f"Could not parse arguments for {func_name}: {args_str[:200]}")
            return

        logger.info(f"Executing simulated tool call: {func_name}({arguments})")

        # Execute via persistent MCP session
        result = await persistent_mcp.call_tool(func_name, arguments)

        # Push the result as a TextFrame so TTS speaks it
        result_frame = TextFrame(text=result)
        await self.push_frame(result_frame, direction)


# ═══════════════════════════════════════════════════════════════
#  FastAPI App
# ═══════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    global SYSTEM_PROMPT
    logger.info("🚀 TYNA Backend starting...")

    # Auto-load allowed directories from settings.json
    settings = load_settings()
    dirs = settings.get("allowed_directories", [])

    if dirs:
        # Validate directories exist
        valid_dirs = [d for d in dirs if os.path.isdir(d)]
        if valid_dirs:
            try:
                await persistent_mcp.start(valid_dirs)
                SYSTEM_PROMPT = build_system_prompt(valid_dirs)
                logger.info(f"✅ Auto-configured from settings.json with {len(valid_dirs)} directories")
            except Exception as e:
                logger.error(f"Failed to auto-configure MCP from settings.json: {e}")
        else:
            logger.warning(f"All directories in settings.json are invalid: {dirs}")
    else:
        logger.warning("No allowed directories in settings.json — filesystem tools disabled")

    yield

    logger.info("🛑 TYNA Backend shutting down...")
    if persistent_mcp.is_connected:
        await persistent_mcp.stop()


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/config")
async def get_config():
    """Return the current configuration."""
    return {
        "allowed_directories": persistent_mcp.allowed_dirs,
        "is_connected": persistent_mcp.is_connected,
        "tools": [t.name for t in persistent_mcp.tools_schema.standard_tools] if persistent_mcp.tools_schema else []
    }

@app.get("/api/settings")
async def api_get_settings():
    return load_settings()

@app.post("/api/settings")
async def api_save_settings(settings: dict):
    save_settings(settings)
    
    dirs = settings.get("allowed_directories", [])
    valid_dirs = [d for d in dirs if os.path.isdir(d)]
    global SYSTEM_PROMPT
    
    # Simple check if directories changed (order might matter, simple comparison)
    if valid_dirs != persistent_mcp.allowed_dirs and persistent_mcp.is_connected:
        try:
            await persistent_mcp.restart(valid_dirs)
            SYSTEM_PROMPT = build_system_prompt(valid_dirs)
        except Exception as e:
            logger.error(f"Failed to restart MCP on settings change: {e}")
            
    return {"status": "success"}


# ═══════════════════════════════════════════════════════════════
#  Custom Tool Handler (bypasses cold-start)
# ═══════════════════════════════════════════════════════════════

async def persistent_tool_handler(params: FunctionCallParams):
    """Handle tool calls using the persistent MCP session.
    
    This replaces Pipecat's default _stdio_tool_wrapper which spawns
    a new Node.js process for every single tool call.
    """
    try:
        result = await persistent_mcp.call_tool(
            params.function_name, params.arguments
        )
        await params.result_callback(result)
    except Exception as e:
        error_msg = f"Error executing {params.function_name}: {str(e)}"
        logger.error(error_msg)
        await params.result_callback(error_msg)


# ═══════════════════════════════════════════════════════════════
#  Pipeline Helpers
# ═══════════════════════════════════════════════════════════════

async def speak(task: PipelineTask, text: str):
    """Queues a TTSSpeakFrame to the pipeline. 
    It will be processed immediately by TTS without LLM intervention.
    """
    await task.queue_frame(TTSSpeakFrame(text=text))


# ═══════════════════════════════════════════════════════════════
#  WebSocket Endpoint (Voice Pipeline)
# ═══════════════════════════════════════════════════════════════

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
    llm = GroqLLMService(
        api_key=os.environ["GROQ_API_KEY"],
        model="llama-3.3-70b-versatile",
        function_call_timeout_secs=30   
    )
    tts = KokoroTTSService(
        model_path=KOKORO_MODEL_PATH,
        voices_path=KOKORO_VOICES_PATH,
        settings=KokoroTTSService.Settings(voice="af_heart", language=Language.EN)
    )

    # Register tools with the custom persistent handler (no cold-start)
    tools_schema = persistent_mcp.tools_schema
    if tools_schema:
        for tool in tools_schema.standard_tools:
            llm.register_function(
                tool.name,
                persistent_tool_handler,
                timeout_secs=30
            )

    # Build context with dynamic system prompt (includes allowed dirs)
    context = LLMContext(
        messages=[{"role": "system", "content": SYSTEM_PROMPT}],
        tools=tools_schema
    )
    context_aggregator = LLMContextAggregatorPair(context)

    # Text filter strips any simulated function call text before TTS
    text_filter = FunctionCallTextFilter()

    pipeline = Pipeline([
        transport.input(),
        stt,
        context_aggregator.user(),
        llm,
        text_filter,          # ← strips "<function(...)>" text before TTS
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

    runner = PipelineRunner(handle_sigint=False)
    try:
        await runner.run(task)
    except Exception as e:
        print(f"Pipeline error: {e}")
        await task.cancel()
    finally:
        pass

@app.get("/health")
async def health():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)