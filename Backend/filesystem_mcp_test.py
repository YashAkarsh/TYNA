import asyncio
import shutil
from pipecat.services.mcp_service import MCPClient
from mcp import StdioServerParameters

async def test():
    mcp = MCPClient(
        server_params=StdioServerParameters(
            command=shutil.which("npx"),
            args=[
                "-y",
                "@modelcontextprotocol/server-filesystem",
                "/tmp"
            ]
        )
    )
    
    tools = await mcp.get_tools_schema()
    print(f"✓ Connected! Found {len(tools.tools)} tools")
    for tool in tools.tools:
        print(f"  - {tool.name}")

asyncio.run(test())