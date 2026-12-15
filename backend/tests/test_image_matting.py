import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from smart_chat.tools_builtin import BuiltinToolContext, _exec_image_matting


def make_ctx(root: Path, mode: str = "auto", rembg_installed: bool = True, install_ok: bool = True) -> BuiltinToolContext:
    async def fake_run_command(command: str, cwd: str):
        if command.startswith("python -c"):
            return (0 if rembg_installed else 1), ""
        if "pip install" in command:
            return (0 if install_ok else 1), "install log"
        if "rembg i" in command:
            # 模拟 rembg 写出结果文件
            parts = command.split('"')
            Path(parts[-2]).write_bytes(b"fake-png")
            return 0, "done"
        return 0, ""

    return BuiltinToolContext(
        project_root=str(root),
        local_system_mode=mode,
        user_request="帮我把这张图抠图",
        run_command=fake_run_command,
    )


class ImageMattingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.image = self.root / "photo.png"
        self.image.write_bytes(b"fake-image")

    def tearDown(self):
        self.tmp.cleanup()

    async def test_missing_input_path(self):
        text, events = await _exec_image_matting({}, make_ctx(self.root))
        self.assertIn("失败", text)
        self.assertEqual(events, [])

    async def test_nonexistent_file(self):
        text, _ = await _exec_image_matting(
            {"input_path": str(self.root / "nope.png")}, make_ctx(self.root)
        )
        self.assertIn("图片不存在", text)

    async def test_unsupported_suffix(self):
        bad = self.root / "a.txt"
        bad.write_text("x", encoding="utf-8")
        text, _ = await _exec_image_matting({"input_path": str(bad)}, make_ctx(self.root))
        self.assertIn("不支持的图片格式", text)

    async def test_success_default_output(self):
        text, events = await _exec_image_matting(
            {"input_path": str(self.image)}, make_ctx(self.root)
        )
        self.assertIn("执行状态：成功", text)
        self.assertTrue((self.root / "photo_nobg.png").is_file())
        # 成功时携带产物事件（供前端内联展示）
        artifact_events = [e for e in events if "artifact" in e]
        self.assertEqual(len(artifact_events), 1)
        self.assertIn("photo_nobg.png", artifact_events[0])

    async def test_install_blocked_in_auto_mode_shows_approval(self):
        text, events = await _exec_image_matting(
            {"input_path": str(self.image)},
            make_ctx(self.root, mode="auto", rembg_installed=False),
        )
        self.assertIn("失败", text)
        self.assertEqual(len(events), 1)
        self.assertIn("switch_local_system_mode", events[0])

    async def test_install_and_run_in_operate_mode(self):
        text, _ = await _exec_image_matting(
            {"input_path": str(self.image)},
            make_ctx(self.root, mode="operate", rembg_installed=False),
        )
        self.assertIn("执行状态：成功", text)

    async def test_install_failure_reports_guidance(self):
        text, _ = await _exec_image_matting(
            {"input_path": str(self.image)},
            make_ctx(self.root, mode="operate", rembg_installed=False, install_ok=False),
        )
        self.assertIn("rembg 安装失败", text)
        self.assertIn("Python 3.11/3.12", text)


if __name__ == "__main__":
    unittest.main()
