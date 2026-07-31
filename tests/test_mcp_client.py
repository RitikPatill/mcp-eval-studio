import shutil

import pytest

from mcp_eval_studio.client import MCPClient, ServerConfig

pytestmark = pytest.mark.asyncio


@pytest.fixture
def tmp_dir(tmp_path):
    (tmp_path / "hello.txt").write_text("hello world")
    return tmp_path


@pytest.mark.skipif(shutil.which("npx") is None, reason="npx not installed")
async def test_filesystem_server_tools(tmp_dir):
    cfg = ServerConfig(
        name="fs-test",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-filesystem", str(tmp_dir)],
    )
    async with MCPClient(cfg) as client:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        assert "read_file" in names
        assert "list_directory" in names


@pytest.mark.skipif(shutil.which("npx") is None, reason="npx not installed")
async def test_call_tool_list_directory(tmp_dir):
    cfg = ServerConfig(
        name="fs-test",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-filesystem", str(tmp_dir)],
    )
    async with MCPClient(cfg) as client:
        result = await client.call_tool("list_directory", {"path": str(tmp_dir)})
        assert result.content  # non-empty result
