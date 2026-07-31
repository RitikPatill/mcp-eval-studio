from contextlib import AsyncExitStack

import mcp
import mcp.types
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters

from mcp_eval_studio.client.models import ServerConfig, TransportType


class MCPClient:
    def __init__(self, config: ServerConfig) -> None:
        self._config = config
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self) -> "MCPClient":
        self._stack = AsyncExitStack()
        config = self._config

        if config.transport == TransportType.STDIO:
            params = StdioServerParameters(
                command=config.command,
                args=config.args,
                env=config.env,
            )
            read, write = await self._stack.enter_async_context(stdio_client(params))
        else:
            from mcp.client.sse import sse_client

            read, write = await self._stack.enter_async_context(sse_client(url=config.url))

        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None
            self._session = None

    @property
    def _s(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError("MCPClient is not connected — use 'async with MCPClient(...)'")
        return self._session

    async def list_tools(self) -> list[mcp.types.Tool]:
        result = await self._s.list_tools()
        return result.tools

    async def list_resources(self) -> list[mcp.types.Resource]:
        try:
            result = await self._s.list_resources()
            return result.resources
        except mcp.McpError:
            return []

    async def list_prompts(self) -> list[mcp.types.Prompt]:
        try:
            result = await self._s.list_prompts()
            return result.prompts
        except mcp.McpError:
            return []

    async def call_tool(self, name: str, args: dict) -> mcp.types.CallToolResult:
        return await self._s.call_tool(name, arguments=args)
