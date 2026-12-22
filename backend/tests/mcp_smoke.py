"""Manual real-transport MCP smoke test; requires a server on localhost:8000."""
import asyncio
import os

import httpx
import httpx2
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def verify_client(base_url="http://127.0.0.1:8000"):
    base_url = base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=20) as rest_client:
        response = await rest_client.post(
            f"{base_url}/api/eval/token",
            json={
                "diet": "veg", "allergens": ["peanuts"],
                "city": "Bengaluru", "budget": 500,
            },
        )
    response.raise_for_status()
    token = response.json()["token"]
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as client:
        async with streamable_http_client(
            f"{base_url}/mcp", http_client=client
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {tool.name for tool in tools.tools}
                mandatory = {
                    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
                    "preview_order", "place_order", "track_order", "cancel_order",
                }
                assert mandatory <= names, mandatory - names
                result = await session.call_tool("view_cart", {})
                assert not result.is_error
                print(f"MCP verified: {len(names)} tools; view_cart returned structured content")


async def main():
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=8000, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(0.05)
        if not server.started:
            raise RuntimeError("MCP test server did not start")
        await verify_client()
    finally:
        server.should_exit = True
        await task


if __name__ == "__main__":
    base_url = os.getenv("MCP_SMOKE_BACKEND_URL")
    asyncio.run(verify_client(base_url) if base_url else main())
