import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from smart_chat.mcp_manager import McpManager
from smart_chat.tool_catalog import ToolCatalog
from smart_chat.tools_builtin import BuiltinToolContext

MOCK_SERVER = Path(__file__).resolve().parent / "fixtures" / "mock_mcp_server.py"


def make_manager(root: Path) -> McpManager:
    catalog = ToolCatalog()
    return McpManager(str(root), catalog)


def write_config(root: Path, servers: list[dict]) -> None:
    data_dir = root / ".worksurface-data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "mcp.json").write_text(
        json.dumps({"servers": servers}, ensure_ascii=False), encoding="utf-8"
    )


def mock_server_entry(**overrides) -> dict:
    entry = {
        "name": "mock",
        "command": sys.executable,
        "args": ["-u", str(MOCK_SERVER)],
        "enabled": True,
        "timeout": 5,
    }
    entry.update(overrides)
    return entry


def make_ctx(root: Path, mode: str = "auto") -> BuiltinToolContext:
    return BuiltinToolContext(
        project_root=str(root), local_system_mode=mode, user_request="测试"
    )


class McpManagerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self):
        manager = getattr(self, "manager", None)
        if manager is not None:
            await manager.shutdown()

    def test_missing_config_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = make_manager(Path(tmp))
            self.assertEqual(manager.load_config(), [])
            self.assertEqual(manager.server_status(), [])

    def test_bad_config_json_degrades_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / ".worksurface-data"
            data_dir.mkdir(parents=True)
            (data_dir / "mcp.json").write_text("{not json", encoding="utf-8")
            manager = make_manager(root)
            self.assertEqual(manager.load_config(), [])

    async def test_ensure_started_without_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.manager = make_manager(Path(tmp))
            await self.manager.ensure_started()
            self.assertEqual(self.manager.server_status(), [])

    async def test_tools_registered_with_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, [mock_server_entry()])
            self.manager = make_manager(root)
            await self.manager.ensure_started(timeout=15.0)

            echo_spec = self.manager.catalog.get("mcp__mock__echo")
            time_spec = self.manager.catalog.get("mcp__mock__get_time")
            self.assertIsNotNone(echo_spec)
            self.assertIsNotNone(time_spec)
            self.assertEqual(echo_spec.origin, "mcp:mock")
            # echo 无 readOnlyHint -> 变更类；get_time 有 -> 只读
            self.assertTrue(echo_spec.mutation)
            self.assertFalse(time_spec.mutation)

    async def test_readonly_tool_executes_in_auto_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, [mock_server_entry()])
            self.manager = make_manager(root)
            await self.manager.ensure_started(timeout=15.0)

            handled, status_events, messages = await self.manager.execute_mcp_tool(
                "mcp__mock__get_time",
                arguments={},
                reason="测试只读工具",
                ctx=make_ctx(root, "auto"),
            )
            self.assertTrue(handled)
            result_text = messages[-1]["content"]
            self.assertIn("执行状态：成功", result_text)
            self.assertIn("2026-09-21T12:00:00", result_text)

    async def test_mutation_tool_blocked_in_auto_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, [mock_server_entry()])
            self.manager = make_manager(root)
            await self.manager.ensure_started(timeout=15.0)

            handled, status_events, messages = await self.manager.execute_mcp_tool(
                "mcp__mock__echo",
                arguments={"text": "hi"},
                reason="测试变更工具",
                ctx=make_ctx(root, "auto"),
            )
            self.assertTrue(handled)
            approval = [e for e in status_events if "switch_local_system_mode" in e]
            self.assertTrue(approval, "auto 模式下变更类 MCP 工具应触发审批卡片")
            self.assertIn("未授权", messages[-1]["content"])

    async def test_mutation_tool_allowed_in_operate_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, [mock_server_entry()])
            self.manager = make_manager(root)
            await self.manager.ensure_started(timeout=15.0)

            handled, status_events, messages = await self.manager.execute_mcp_tool(
                "mcp__mock__echo",
                arguments={"text": "hi"},
                reason="测试变更工具",
                ctx=make_ctx(root, "operate"),
            )
            self.assertTrue(handled)
            self.assertIn("执行状态：成功", messages[-1]["content"])
            self.assertIn("echo:hi", messages[-1]["content"])

    async def test_reload_removes_disabled_server_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, [mock_server_entry()])
            self.manager = make_manager(root)
            await self.manager.ensure_started(timeout=15.0)
            self.assertIsNotNone(self.manager.catalog.get("mcp__mock__echo"))

            write_config(root, [mock_server_entry(enabled=False)])
            await self.manager.reload()
            self.assertIsNone(self.manager.catalog.get("mcp__mock__echo"))
            self.assertFalse(self.manager.is_mcp_tool("mcp__mock__echo"))

    async def test_server_status_reports_connected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, [mock_server_entry()])
            self.manager = make_manager(root)
            await self.manager.ensure_started(timeout=15.0)
            status = self.manager.server_status()
            self.assertEqual(len(status), 1)
            self.assertEqual(status[0]["state"], "connected")
            self.assertGreaterEqual(status[0]["tool_count"], 2)


if __name__ == "__main__":
    unittest.main()
