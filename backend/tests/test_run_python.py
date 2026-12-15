import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from smart_chat.tools_builtin import (
    BuiltinToolContext,
    _artifact_event,
    _artifact_url,
    _exec_run_python,
)


def make_ctx(root: Path, mode: str = "auto") -> BuiltinToolContext:
    async def fake_run_command(command: str, cwd: str):
        # 模拟执行：命令里引号内的脚本路径 -> 创建脚本声明的产物由调用方负责
        return 0, "script output"

    return BuiltinToolContext(
        project_root=str(root),
        local_system_mode=mode,
        user_request="写代码帮我处理",
        run_command=fake_run_command,
    )


class RunPythonTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    async def test_missing_code(self):
        text, _ = await _exec_run_python({}, make_ctx(self.root))
        self.assertIn("失败", text)

    async def test_safe_code_runs_in_auto_mode(self):
        text, events = await _exec_run_python(
            {"code": "print('hello')"}, make_ctx(self.root, "auto")
        )
        self.assertIn("执行状态：成功", text)
        self.assertIn("script output", text)
        self.assertEqual(events, [])

    async def test_dangerous_code_blocked_in_auto_mode(self):
        text, events = await _exec_run_python(
            {"code": "import shutil\nshutil.rmtree('x')"}, make_ctx(self.root, "auto")
        )
        self.assertIn("失败", text)
        self.assertTrue(any("switch_local_system_mode" in e for e in events))

    async def test_dangerous_code_allowed_in_operate_mode(self):
        text, _ = await _exec_run_python(
            {"code": "import shutil\nshutil.rmtree('x')"}, make_ctx(self.root, "operate")
        )
        self.assertIn("执行状态：成功", text)

    async def test_artifacts_generate_events(self):
        artifact_file = self.root / "result.png"
        artifact_file.write_bytes(b"png")
        text, events = await _exec_run_python(
            {"code": "pass", "artifacts": [str(artifact_file)]}, make_ctx(self.root)
        )
        self.assertIn("产物：", text)
        artifact_events = [e for e in events if "artifact" in e]
        self.assertEqual(len(artifact_events), 1)
        self.assertIn("result.png", artifact_events[0])

    async def test_missing_artifact_reported(self):
        text, events = await _exec_run_python(
            {"code": "pass", "artifacts": [str(self.root / "nope.png")]}, make_ctx(self.root)
        )
        self.assertIn("未找到该文件", text)
        self.assertEqual(events, [])


MISSING_DOCX_OUTPUT = (
    "Traceback (most recent call last):\n"
    "  File \"run_x.py\", line 1, in <module>\n"
    "    import docx\n"
    "ModuleNotFoundError: No module named 'docx'\n"
)


def make_missing_module_ctx(root: Path, mode: str, install_code: int = 0):
    """脚本首次执行缺 docx；pip install 后重跑成功。返回 (ctx, calls)。"""
    calls: list[str] = []

    async def fake_run_command(command: str, cwd: str):
        calls.append(command)
        if "pip install" in command:
            return install_code, "install output"
        if sum(1 for c in calls if "pip install" not in c) == 1:
            return 1, MISSING_DOCX_OUTPUT
        return 0, "script output"

    ctx = BuiltinToolContext(
        project_root=str(root),
        local_system_mode=mode,
        user_request="生成一个 docx 报告",
        run_command=fake_run_command,
    )
    return ctx, calls


class RunPythonMissingModuleTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    async def test_auto_mode_requests_install_approval(self):
        ctx, calls = make_missing_module_ctx(self.root, "auto")
        text, events = await _exec_run_python({"code": "import docx"}, ctx)
        self.assertIn("python-docx", text)
        self.assertTrue(any("switch_local_system_mode" in e for e in events))
        # auto 模式不直接装库
        self.assertFalse(any("pip install" in c for c in calls))

    async def test_operate_mode_auto_installs_and_reruns(self):
        ctx, calls = make_missing_module_ctx(self.root, "operate")
        text, events = await _exec_run_python({"code": "import docx"}, ctx)
        self.assertIn("执行状态：成功", text)
        self.assertIn("已自动安装 python-docx", text)
        self.assertEqual(events, [])
        # import 名 docx 映射为 pip 包 python-docx
        self.assertTrue(any("pip install python-docx" in c for c in calls))

    async def test_operate_mode_install_failure_reported(self):
        ctx, _ = make_missing_module_ctx(self.root, "operate", install_code=1)
        text, events = await _exec_run_python({"code": "import docx"}, ctx)
        self.assertIn("自动安装依赖包 python-docx 失败", text)
        self.assertEqual(events, [])

    async def test_generic_failure_has_retry_guidance(self):
        async def fake_run_command(command: str, cwd: str):
            return 1, "ValueError: bad data"

        ctx = BuiltinToolContext(
            project_root=str(self.root),
            local_system_mode="auto",
            user_request="算个数",
            run_command=fake_run_command,
        )
        text, events = await _exec_run_python({"code": "raise ValueError('bad data')"}, ctx)
        self.assertIn("失败", text)
        self.assertIn("下一步指引", text)
        self.assertEqual(events, [])


class ArtifactHelperTest(unittest.TestCase):
    def test_artifact_event_contains_kind_and_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.png"
            path.write_bytes(b"x")
            event = _artifact_event(path)
            self.assertIsNotNone(event)
            self.assertIn('"kind": "image"', event)
            self.assertIn('"name": "a.png"', event)

    def test_artifact_event_none_for_missing_file(self):
        self.assertIsNone(_artifact_event(Path("C:/nonexistent/none.png")))

    def test_artifact_url_none_outside_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(_artifact_url(Path(tmp) / "x.png"))


if __name__ == "__main__":
    unittest.main()
