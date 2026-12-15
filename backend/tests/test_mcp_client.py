import asyncio
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from smart_chat.mcp_client import McpError, McpStdioClient, McpTimeoutError

MOCK_SERVER = Path(__file__).resolve().parent / "fixtures" / "mock_mcp_server.py"


def make_client(**kwargs) -> McpStdioClient:
    kwargs.setdefault("timeout", 5.0)
    return McpStdioClient("mock", sys.executable, ["-u", str(MOCK_SERVER)], **kwargs)


class McpStdioClientTest(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self):
        client = getattr(self, "client", None)
        if client is not None:
            await client.stop()

    async def test_handshake_and_list_tools(self):
        self.client = make_client()
        await self.client.start()
        self.assertTrue(self.client.is_alive)
        tools = await self.client.list_tools()
        names = {tool["name"] for tool in tools}
        self.assertIn("echo", names)
        self.assertIn("get_time", names)
        # initialize 后 mock 主动发 roots/list request；客户端回 -32601 后才会出现 probe_ok
        self.assertIn("probe_ok", names)

    async def test_call_tool_echo(self):
        self.client = make_client()
        await self.client.start()
        result = await self.client.call_tool("echo", {"text": "hello"})
        content = result.get("content") or []
        self.assertEqual(content[0]["text"], "echo:hello")

    async def test_timeout_then_client_still_usable(self):
        self.client = make_client(timeout=1.0)
        await self.client.start()
        with self.assertRaises(McpTimeoutError):
            await self.client.call_tool("slow", {})
        # 超时后进程仍在，后续请求正常
        result = await self.client.call_tool("echo", {"text": "after-timeout"})
        self.assertEqual(result["content"][0]["text"], "echo:after-timeout")

    async def test_crash_marks_client_dead(self):
        self.client = make_client()
        await self.client.start()
        # crash 后 server 直接退出，call 会因连接断开被 reject
        with self.assertRaises(McpError):
            await self.client.call_tool("crash", {})
        # 等 reader loop 感知 EOF
        for _ in range(50):
            if not self.client.is_alive:
                break
            await asyncio.sleep(0.1)
        self.assertFalse(self.client.is_alive)
        with self.assertRaises(McpError):
            await self.client.call_tool("echo", {"text": "x"})

    async def test_unknown_tool_returns_error(self):
        self.client = make_client()
        await self.client.start()
        with self.assertRaises(McpError):
            await self.client.call_tool("nonexistent", {})


class WindowsSpawnResolutionTest(unittest.TestCase):
    def test_cmd_shim_wrapped_with_cmd_exe(self):
        if sys.platform != "win32":
            self.skipTest("仅 Windows")
        from smart_chat.mcp_client import _resolve_windows_spawn

        command, args = _resolve_windows_spawn("npx", ["-y", "some-server"])
        self.assertIn("cmd", command.lower())
        self.assertEqual(args[:3], ["/d", "/s", "/c"])

    def test_exe_not_wrapped(self):
        if sys.platform != "win32":
            self.skipTest("仅 Windows")
        from smart_chat.mcp_client import _resolve_windows_spawn

        command, args = _resolve_windows_spawn(sys.executable, ["-u", "x.py"])
        self.assertNotIn("/c", args)
        self.assertEqual(args, ["-u", "x.py"])


if __name__ == "__main__":
    unittest.main()
