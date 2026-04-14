import asyncio
import os
from dotenv import load_dotenv
from mcp import StdioServerParameters
from pipecat.services.mcp_service import MCPClient
from pipecat.services.groq.llm import GroqLLMService

async def check_mcp():
    load_dotenv()
    llm = GroqLLMService(api_key="dummy", model="llama-3.3-70b-versatile")
    server_script = r"C:\Users\My Pc\AppData\Roaming\npm\node_modules\@modelcontextprotocol\server-filesystem\dist\index.js"
    
    mcp = MCPClient(
        server_params=StdioServerParameters(
            command="node", 
            args=[server_script, "E:/"]
        )
    )
    
    methods = sorted([m for m in dir(mcp) if not m.startswith('_')])
    print("\n".join(methods))

if __name__ == "__main__":
    asyncio.run(check_mcp())
