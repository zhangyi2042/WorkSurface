import io
import json
import asyncio
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from chat_history_api import ChatHistoryRequest, ChatHistoryRouteDeps, register_chat_history_routes
from chat_route_module import ChatRouteDeps, register_chat_routes
from document_ppt_module import DocumentPptRouteDeps, register_document_ppt_routes
from export_api import ExportRouteDeps, register_export_routes
from media_module import MediaRouteDeps, register_media_routes
from local_command_policy import classify_local_command_risk as shared_classify_local_command_risk
from local_command_policy import is_safe_local_command as shared_is_safe_local_command
from report_organize_module import ReportOrganizeRouteDeps, register_report_organize_routes
from report_studio.module import ReportStudioRouteDeps, register_report_studio_routes
from reasoning_utils import (
    apply_reasoning_depth_settings as shared_apply_reasoning_depth_settings,
    extract_text_from_message_content as shared_extract_text_from_message_content,
    move_system_messages_to_front as shared_move_system_messages_to_front,
    normalize_max_tokens as shared_normalize_max_tokens,
    with_no_think_instruction as shared_with_no_think_instruction,
)
from shared_vllm import build_vllm_models_url_candidates as shared_build_vllm_models_url_candidates
from shared_vllm import normalize_vllm_base_url as shared_normalize_vllm_base_url
from shared_vllm import resolve_model_id as shared_resolve_model_id
from smart_chat.module import register_smart_chat_routes
from smart_chat.agentic_utils import (
    build_agentic_web_tool_prompt as shared_build_agentic_web_tool_prompt,
    build_computer_use_tool_context_message as shared_build_computer_use_tool_context_message,
    build_local_system_tool_context_message as shared_build_local_system_tool_context_message,
    build_tool_call_message as shared_build_tool_call_message,
    build_web_fetch_tool_context_message as shared_build_web_fetch_tool_context_message,
    build_web_search_tool_context_message as shared_build_web_search_tool_context_message,
    computer_use_goal_completion_hint as shared_computer_use_goal_completion_hint,
    normalize_computer_use_call as shared_normalize_computer_use_call,
    normalize_web_search_mode as shared_normalize_web_search_mode,
    sanitize_assistant_final_output as shared_sanitize_assistant_final_output,
)
from smart_chat.service import SmartChatRouteDeps, SmartChatService
from smart_chat.local_system_policy import classify_local_command_risk, is_safe_local_command
from smart_chat.vllm import build_vllm_models_url_candidates, normalize_vllm_base_url
from stream_output import (
    build_stream_event,
    extract_content_from_chunk,
    flush_think_buffer,
    sanitize_chat_final_output,
    stream_text_incrementally,
    strip_thinking_output,
)
from web_attachment_api import WebAttachmentRouteDeps, register_web_attachment_routes


class ChatHistoryRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = FastAPI()
        register_chat_history_routes(
            self.app,
            ChatHistoryRouteDeps(get_chat_history_dir=lambda: self.temp_dir.name),
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_chat_history_crud(self):
        payload = {
            "session_id": "demo session",
            "messages": [{"role": "user", "content": "hello"}],
            "title": "Demo",
            "timestamp": 1720000000000,
            "local_system_mode": "operate",
        }
        save_response = self.client.post("/chat-history/save", json=payload)
        self.assertEqual(save_response.status_code, 200)

        list_response = self.client.get("/chat-history/list")
        self.assertEqual(list_response.status_code, 200)
        sessions = list_response.json()["sessions"]
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["local_system_mode"], "operate")

        get_response = self.client.get("/chat-history/demo%20session")
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(get_response.json()["title"], "Demo")

        delete_response = self.client.delete("/chat-history/demo%20session")
        self.assertEqual(delete_response.status_code, 200)
        self.assertEqual(delete_response.json()["deleted_count"], 1)


class SmartChatHistoryCompatibilitySmokeTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = FastAPI()
        self.deps = SmartChatRouteDeps(
            get_uploads_dir=lambda: self.temp_dir.name,
            safe_filename=lambda name: name,
            guess_kind=lambda *_: "document",
            extract_docx_text_and_images=lambda *_: ("", []),
            extract_office_text=lambda *_: "",
            extract_pptx_text_and_images=lambda *_: ("", []),
            extract_xlsx_text=lambda *_: "",
            extract_txt_text=lambda *_: "",
            extract_pdf_text=lambda *_: "",
            get_chat_history_dir=lambda: self.temp_dir.name,
            find_uploaded_file_path=lambda *_: None,
            mime_type_from_filename=lambda *_: "text/plain",
            file_to_data_url=lambda *_: "",
            extract_video_via_vision=lambda *_: "",
            extract_pdf_via_vision=lambda *_: "",
            convert_xls_to_xlsx_path=lambda *_: "",
            convert_with_soffice=lambda *_: "",
        )

        class DummySmartChatService:
            def __init__(self, deps):
                self.deps = deps

            async def process_chat(self, **_kwargs):
                yield "ok"

        with patch("smart_chat.module.SmartChatService", DummySmartChatService):
            register_smart_chat_routes(self.app, self.deps)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_smart_chat_history_routes_reuse_shared_storage(self):
        payload = {
            "session_id": "compat",
            "messages": [{"role": "user", "content": "hello"}],
            "title": "Compat",
            "local_system_mode": "auto",
        }
        save_response = self.client.post("/smart-chat/chat-history/save", json=payload)
        self.assertEqual(save_response.status_code, 200)

        list_response = self.client.get("/smart-chat/chat-history/list")
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(len(list_response.json()["sessions"]), 1)


class ChatRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()

        async def resolve_model_id_async(model, _url):
            return model or "stub-model"

        async def classify_chat_intent(text, **_kwargs):
            if "安装" in text:
                return {"intent": "install_request", "install_target": "demo"}, []
            if "本机" in text:
                return {"intent": "local_system", "install_target": ""}, []
            return {"intent": "general_chat", "install_target": ""}, []

        async def plan_local_system_command(*_args, **_kwargs):
            return {"should_execute": True, "summary": "检查目录", "command": "Get-ChildItem", "cwd": "E:/demo"}, []

        async def stream_powershell_command(_command, cwd=None):
            yield f"cwd={cwd}"

        async def plan_install_command(_target, _text):
            return {"display_command": "pip install demo", "exec_args": ["python", "-m", "pip", "install", "demo"]}, []

        async def stream_exec_command(_args):
            yield "installing"

        async def prepare_chat_messages_with_attachments(messages, *_args, **_kwargs):
            return messages

        async def generate_chat_export_artifact(*_args, **_kwargs):
            return "done", {"path": "demo.docx"}

        async def stream_chat(messages, *_args, **_kwargs):
            yield f"chat:{messages[-1]['content']}"

        register_chat_routes(
            self.app,
            ChatRouteDeps(
                resolve_model_id_async=resolve_model_id_async,
                find_pending_install_context=lambda _messages: None,
                resolve_effective_chat_attachments=lambda messages, attachments: attachments,
                classify_chat_intent=classify_chat_intent,
                install_python_packages=lambda _packages: (True, "ok"),
                verify_installed_packages=lambda _packages: [],
                plan_local_system_command=plan_local_system_command,
                is_safe_local_command=lambda _command, _mode: True,
                get_project_root=lambda: "E:/demo",
                stream_powershell_command=stream_powershell_command,
                extract_install_target=lambda _text: "demo",
                plan_install_command=plan_install_command,
                stream_exec_command=stream_exec_command,
                collect_missing_components_for_request=lambda _text, _attachments: ([], []),
                prepare_chat_messages_with_attachments=prepare_chat_messages_with_attachments,
                detect_chat_export_format=lambda _text: None,
                generate_chat_export_artifact=generate_chat_export_artifact,
                format_chat_file_marker=lambda attachment: f"file:{attachment['path']}",
                stream_chat=stream_chat,
            ),
        )
        self.client = TestClient(self.app)

    def test_chat_general_and_local_system_routes(self):
        chat_response = self.client.post(
            "/chat",
            json={"messages": [{"role": "user", "content": "你好"}]},
        )
        self.assertEqual(chat_response.status_code, 200)
        self.assertIn("chat:你好", chat_response.text)

        local_response = self.client.post(
            "/chat",
            json={"messages": [{"role": "user", "content": "帮我看一下本机目录"}]},
        )
        self.assertEqual(local_response.status_code, 200)
        self.assertIn("Get-ChildItem", local_response.text)


class MediaRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()

        async def resolve_model_id_async(model, _url):
            return model or "stub-model"

        async def expand_media_prompt(prompt, **_kwargs):
            return f"expanded:{prompt}"

        async def generate_media_asset(**_kwargs):
            return {"success": True}

        async def batch_remove_watermarks(**_kwargs):
            return {"success": True}

        async def batch_add_checkin_watermark(**_kwargs):
            return {"success": True}

        async def batch_add_custom_watermark(**_kwargs):
            return {"success": True}

        def get_batch_watermark_samples(_source_dir):
            return {"landscape": None, "portrait": None}

        def render_batch_watermark_preview(**_kwargs):
            return {"data_url": ""}

        async def batch_persist_checkin_watermark_exports(**_kwargs):
            return {"success": True}

        async def stream_media(_prompt, _media_type, _ratio):
            yield "chunk-1"

        async def recognize_photo_roster(**_kwargs):
            return {"success": True, "rows": []}

        def export_photo_roster(_rows, _output_path):
            return {"success": True}

        register_media_routes(
            self.app,
            MediaRouteDeps(
                resolve_model_id_async=resolve_model_id_async,
                expand_media_prompt=expand_media_prompt,
                generate_media_asset=generate_media_asset,
                batch_remove_watermarks=batch_remove_watermarks,
                batch_add_checkin_watermark=batch_add_checkin_watermark,
                batch_add_custom_watermark=batch_add_custom_watermark,
                get_batch_watermark_samples=get_batch_watermark_samples,
                render_batch_watermark_preview=render_batch_watermark_preview,
                batch_persist_checkin_watermark_exports=batch_persist_checkin_watermark_exports,
                list_generated_media_library=lambda limit=200: [{"filename": "demo.png", "limit": limit}],
                delete_generated_media_item=lambda _filename: True,
                stream_media=stream_media,
                recognize_photo_roster=recognize_photo_roster,
                export_photo_roster=export_photo_roster,
                list_installed_fonts=lambda: [{"name": "SimHei", "style": "", "path": "C:/Windows/Fonts/simhei.ttf"}],
            ),
        )
        self.client = TestClient(self.app)

    def test_media_library_and_stream(self):
        library_response = self.client.get("/media/library?limit=5")
        self.assertEqual(library_response.status_code, 200)
        self.assertEqual(library_response.json()["items"][0]["filename"], "demo.png")

        stream_response = self.client.post("/media", json={"prompt": "demo"})
        self.assertEqual(stream_response.status_code, 200)
        self.assertIn("chunk-1", stream_response.text)


class ReportStudioRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()

        async def upload_data_file(_workspace_id, _file):
            return {"success": True}

        async def upload_questionnaire_files(_workspace_id, _files):
            return {"success": True}

        async def upload_report_asset(_workspace_id, _asset_type, _file):
            return {"success": True}

        async def add_gallery_assets(_asset_type, _files):
            return [{"stored_name": "cover.png"}]

        report_studio = SimpleNamespace(
            get_templates=lambda: [{"id": "summary", "title": "总结"}],
            save_template_sections=lambda sections: sections,
            create_workspace=lambda report_title, output_dir: {
                "id": "ws1",
                "report_title": report_title,
                "output_dir": output_dir,
            },
            list_workspaces=lambda: [{"id": "ws1"}],
            get_workspace=lambda workspace_id: {"id": workspace_id},
            delete_workspace=lambda _workspace_id: None,
            upload_data_file=upload_data_file,
            upload_questionnaire_files=upload_questionnaire_files,
            upload_report_asset=upload_report_asset,
            remove_report_asset=lambda _workspace_id, _asset_type: {"success": True},
            list_gallery_assets=lambda _asset_type: [{"stored_name": "cover.png"}],
            add_gallery_assets=add_gallery_assets,
            delete_gallery_asset=lambda _asset_type, _stored_name: [{"stored_name": "cover.png"}],
            select_gallery_asset=lambda _workspace_id, _asset_type, stored_name: {"stored_name": stored_name},
            generate_section_stream=self._section_stream,
            save_section_content=lambda _workspace_id, _section_id, content: {"content": content},
            build_report=lambda **_kwargs: (b"docx-bytes", "demo.docx", ""),
        )

        async def resolve_model_id_async(model, _url):
            return model or "stub-model"

        register_report_studio_routes(
            self.app,
            ReportStudioRouteDeps(
                report_studio=report_studio,
                resolve_model_id_async=resolve_model_id_async,
            ),
        )
        self.client = TestClient(self.app)

    async def _section_stream(self, *_args, **_kwargs):
        yield "section-chunk"

    def test_report_studio_templates_and_workspace(self):
        templates_response = self.client.get("/report-studio/templates")
        self.assertEqual(templates_response.status_code, 200)
        self.assertEqual(templates_response.json()["sections"][0]["id"], "summary")

        create_response = self.client.post(
            "/report-studio/workspaces",
            json={"report_title": "Demo", "output_dir": "E:/out"},
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertEqual(create_response.json()["report_title"], "Demo")


class WebAttachmentRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = FastAPI()

        async def fetch_webpage_excerpt(url, **_kwargs):
            return {"url": url, "excerpt": "demo"}

        register_web_attachment_routes(
            self.app,
            WebAttachmentRouteDeps(
                fetch_webpage_excerpt=fetch_webpage_excerpt,
                get_uploads_dir=lambda: self.temp_dir.name,
                safe_filename=lambda name: name.replace(" ", "_"),
                guess_kind=lambda *_: "document",
                extract_docx_text_and_images=lambda *_: ("", []),
                extract_office_text=lambda *_: "",
                extract_pptx_text_and_images=lambda *_: ("", []),
                extract_xlsx_text=lambda *_: "",
                extract_txt_text=lambda _path: "hello text",
                extract_pdf_text=lambda *_: "",
            ),
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_web_fetch_and_attachment_upload(self):
        fetch_response = self.client.post("/web/fetch", json={"url": "https://example.com"})
        self.assertEqual(fetch_response.status_code, 200)
        self.assertEqual(fetch_response.json()["excerpt"], "demo")

        upload_response = self.client.post(
            "/chat-attachments/upload",
            files={"file": ("demo.txt", io.BytesIO(b"hello"), "text/plain")},
        )
        self.assertEqual(upload_response.status_code, 200)
        self.assertEqual(upload_response.json()["text_excerpt"], "hello text")


class DocumentPptRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()

        async def resolve_model_id_async(model, _url):
            return model or "stub-model"

        async def stream_document(prompt, *_args, **_kwargs):
            yield f"document:{prompt}"

        async def stream_ppt_plan(prompt, *_args, **_kwargs):
            yield f"ppt-plan:{prompt}"

        async def stream_ppt_json_from_plan(prompt, *_args, **_kwargs):
            yield f"ppt-json:{prompt}"

        async def compose_prompt_with_uploaded_files(prompt, *_args, **_kwargs):
            return f"combined:{prompt}"

        class DummyPPTCodeExporter:
            def __init__(self, python_code, **_kwargs):
                self.python_code = python_code

            def generate_ppt(self, planned_slides=None):
                return f"pptx:{planned_slides}:{len(self.python_code)}".encode("utf-8")

        register_document_ppt_routes(
            self.app,
            DocumentPptRouteDeps(
                resolve_model_id_async=resolve_model_id_async,
                stream_document=stream_document,
                stream_ppt_plan=stream_ppt_plan,
                stream_ppt_json_from_plan=stream_ppt_json_from_plan,
                compose_prompt_with_uploaded_files=compose_prompt_with_uploaded_files,
                resolve_ppt_plan_context=lambda **_kwargs: (3, "plan", {"total_slides": 3}),
                ppt_code_exporter_cls=DummyPPTCodeExporter,
            ),
        )
        self.client = TestClient(self.app)

    def test_document_and_ppt_generation_routes(self):
        document_response = self.client.post("/document", json={"prompt": "demo"})
        self.assertEqual(document_response.status_code, 200)
        self.assertIn("document:demo", document_response.text)

        ppt_response = self.client.post("/ppt/generate-json", json={"prompt": "topic"})
        self.assertEqual(ppt_response.status_code, 200)
        self.assertIn("ppt-json:topic", ppt_response.text)


class ExportRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()

        class DummyExportGenerator:
            def __init__(self, data, doc_type):
                self.data = data
                self.doc_type = doc_type

            def generate_word(self):
                return b"word-bytes"

            def generate_excel(self):
                return b"excel-bytes"

            def generate_pdf(self):
                return b"pdf-bytes"

        class DummyPPTCodeExporter:
            def __init__(self, python_code, **_kwargs):
                self.python_code = python_code

            def generate_ppt(self, planned_slides=None):
                return f"ppt:{planned_slides}:{len(self.python_code)}".encode("utf-8")

        register_export_routes(
            self.app,
            ExportRouteDeps(
                export_generator_cls=DummyExportGenerator,
                ppt_code_exporter_cls=DummyPPTCodeExporter,
                render_ppt_from_slide_ir=lambda payload: f"slide-ir:{payload.get('title', '')}".encode("utf-8"),
                resolve_ppt_plan_context=lambda **_kwargs: (4, "plan", {"total_slides": 4}),
            ),
        )
        self.client = TestClient(self.app)

    def test_export_word_and_ppt(self):
        word_response = self.client.post(
            "/export",
            json={"format": "word", "doc_type": "meeting", "data": {"title": "Doc"}},
        )
        self.assertEqual(word_response.status_code, 200)
        self.assertEqual(word_response.content, b"word-bytes")

        ppt_response = self.client.post(
            "/export",
            json={"format": "ppt", "data": {"title": "Deck", "slide_ir": {"slides": []}}},
        )
        self.assertEqual(ppt_response.status_code, 200)
        self.assertIn(b"slide-ir:Deck", ppt_response.content)


class ReportOrganizeRouteSmokeTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()

        async def resolve_model_id_async(model, _url):
            return model or "stub-model"

        async def stream_report(prompt, report_type, *_args, **_kwargs):
            yield f"report:{report_type}:{prompt}"

        async def analyze_and_organize_files(directory_path, *_args, **_kwargs):
            return {"success": True, "directory_path": directory_path}

        register_report_organize_routes(
            self.app,
            ReportOrganizeRouteDeps(
                resolve_model_id_async=resolve_model_id_async,
                stream_report=stream_report,
                analyze_and_organize_files=analyze_and_organize_files,
            ),
        )
        self.client = TestClient(self.app)

    def test_report_and_organize_routes(self):
        report_response = self.client.post("/report", json={"prompt": "topic", "type": "project"})
        self.assertEqual(report_response.status_code, 200)
        self.assertIn("report:project:topic", report_response.text)

        organize_response = self.client.post("/organize", json={"directory_path": "E:/demo"})
        self.assertEqual(organize_response.status_code, 200)
        self.assertTrue(organize_response.json()["success"])


class SmartChatHelperSmokeTest(unittest.TestCase):
    def test_local_system_policy(self):
        self.assertEqual(classify_local_command_risk("git status"), "safe")
        self.assertEqual(classify_local_command_risk("mkdir demo"), "mutation")
        self.assertEqual(classify_local_command_risk("Remove-Item demo"), "dangerous")
        self.assertTrue(is_safe_local_command("git status", "auto"))
        self.assertFalse(is_safe_local_command("mkdir demo", "auto"))
        self.assertTrue(is_safe_local_command("mkdir demo", "operate"))

    def test_vllm_url_helpers(self):
        self.assertEqual(normalize_vllm_base_url("http://127.0.0.1:8000/v1/models"), "http://127.0.0.1:8000/v1")
        self.assertEqual(
            build_vllm_models_url_candidates("http://127.0.0.1:8000")[:2],
            ["http://127.0.0.1:8000/v1/models", "http://127.0.0.1:8000/models"],
        )

    def test_execute_agentic_local_system_tool(self):
        deps = SmartChatRouteDeps(
            get_uploads_dir=lambda: "E:/demo",
            safe_filename=lambda name: name,
            guess_kind=lambda *_: "document",
            extract_docx_text_and_images=lambda *_: ("", []),
            extract_office_text=lambda *_: "",
            extract_pptx_text_and_images=lambda *_: ("", []),
            extract_xlsx_text=lambda *_: "",
            extract_txt_text=lambda *_: "",
            extract_pdf_text=lambda *_: "",
            get_chat_history_dir=lambda: "E:/demo",
            find_uploaded_file_path=lambda *_: None,
            mime_type_from_filename=lambda *_: "text/plain",
            file_to_data_url=lambda *_: "",
            extract_video_via_vision=lambda *_: "",
            extract_pdf_via_vision=lambda *_: "",
            convert_xls_to_xlsx_path=lambda *_: "",
            convert_with_soffice=lambda *_: "",
        )

        async def run_case():
            with patch("smart_chat.service.WindowsComputerUse", return_value=SimpleNamespace()):
                service = SmartChatService(deps)
            service.plan_local_system_command = AsyncMock(
                return_value=(
                    {
                        "should_execute": True,
                        "summary": "检查目录",
                        "command": "Get-ChildItem",
                        "cwd": "E:/demo",
                    },
                    ["已生成计划"],
                )
            )
            service.run_local_system_command = AsyncMock(return_value=(0, "file-a\nfile-b"))
            return await service.execute_agentic_local_system_tool(
                arguments={"task": "查看目录"},
                last_user_message="查看目录",
                reason="需要读取本机目录",
                vllm_url="http://127.0.0.1:8000/v1",
                model_id="stub-model",
                reasoning_depth="low",
                top_p=0.8,
                local_system_mode="auto",
            )

        handled, status_events, tool_context_messages = asyncio.run(run_case())
        self.assertTrue(handled)
        self.assertEqual(len(status_events), 3)
        self.assertIn("local-system-run", status_events[-1])
        self.assertEqual(len(tool_context_messages), 2)
        self.assertEqual(tool_context_messages[0]["role"], "assistant")
        self.assertIn("Get-ChildItem", tool_context_messages[1]["content"])

    def test_execute_agentic_computer_use_tool(self):
        deps = SmartChatRouteDeps(
            get_uploads_dir=lambda: "E:/demo",
            safe_filename=lambda name: name,
            guess_kind=lambda *_: "document",
            extract_docx_text_and_images=lambda *_: ("", []),
            extract_office_text=lambda *_: "",
            extract_pptx_text_and_images=lambda *_: ("", []),
            extract_xlsx_text=lambda *_: "",
            extract_txt_text=lambda *_: "",
            extract_pdf_text=lambda *_: "",
            get_chat_history_dir=lambda: "E:/demo",
            find_uploaded_file_path=lambda *_: None,
            mime_type_from_filename=lambda *_: "text/plain",
            file_to_data_url=lambda *_: "",
            extract_video_via_vision=lambda *_: "",
            extract_pdf_via_vision=lambda *_: "",
            convert_xls_to_xlsx_path=lambda *_: "",
            convert_with_soffice=lambda *_: "",
        )

        async def run_case():
            with patch("smart_chat.service.WindowsComputerUse", return_value=SimpleNamespace()):
                service = SmartChatService(deps)
            service.computer_use = SimpleNamespace(
                list_apps=AsyncMock(
                    return_value=[
                        {"name": "Demo", "appId": "app-1", "windows": [{"windowId": 1}]},
                    ]
                )
            )
            return await service.execute_agentic_computer_use_tool(
                arguments={"operation": "list_apps"},
                reason="需要查看已打开窗口",
                computer_tool_enabled=True,
                last_user_message="看看现在打开了什么窗口",
                computer_goal_requires_action=False,
                computer_goal_completed=False,
                last_computer_target=None,
                last_computer_snapshot={"elements": []},
            )

        handled, status_events, tool_context_messages, state_updates = asyncio.run(run_case())
        self.assertTrue(handled)
        self.assertEqual(len(status_events), 2)
        self.assertIn("computer-use-list-apps", status_events[0])
        self.assertEqual(len(tool_context_messages), 2)
        self.assertEqual(tool_context_messages[0]["role"], "assistant")
        self.assertIn("窗口列表", tool_context_messages[1]["content"])
        self.assertIsNone(state_updates["last_computer_snapshot"])

    def test_execute_computer_use_auto_act_fallback(self):
        deps = SmartChatRouteDeps(
            get_uploads_dir=lambda: "E:/demo",
            safe_filename=lambda name: name,
            guess_kind=lambda *_: "document",
            extract_docx_text_and_images=lambda *_: ("", []),
            extract_office_text=lambda *_: "",
            extract_pptx_text_and_images=lambda *_: ("", []),
            extract_xlsx_text=lambda *_: "",
            extract_txt_text=lambda *_: "",
            extract_pdf_text=lambda *_: "",
            get_chat_history_dir=lambda: "E:/demo",
            find_uploaded_file_path=lambda *_: None,
            mime_type_from_filename=lambda *_: "text/plain",
            file_to_data_url=lambda *_: "",
            extract_video_via_vision=lambda *_: "",
            extract_pdf_via_vision=lambda *_: "",
            convert_xls_to_xlsx_path=lambda *_: "",
            convert_with_soffice=lambda *_: "",
        )

        async def run_case():
            with patch("smart_chat.service.WindowsComputerUse", return_value=SimpleNamespace()):
                service = SmartChatService(deps)
            service.computer_use = SimpleNamespace(
                resolve_snapshot_element=lambda *_args, **_kwargs: {"elementId": "uia:8"},
                perform_action=AsyncMock(return_value={"ok": True}),
                get_app_state=AsyncMock(return_value={"display": {"width": 800}, "elements": []}),
            )
            return await service.execute_computer_use_auto_act_fallback(
                last_user_message="请帮我输入 你好",
                last_computer_target={"appId": "demo-app"},
                last_computer_snapshot={"display": {"width": 800}, "elements": [{"elementId": "uia:8", "role": "edit"}]},
            )

        status_events, tool_context_messages, state_updates = asyncio.run(run_case())
        self.assertEqual(len(status_events), 2)
        self.assertIn("computer-use-auto-act", status_events[0])
        self.assertEqual(len(tool_context_messages), 2)
        self.assertIn("type_text", tool_context_messages[0]["content"])
        self.assertTrue(state_updates["computer_goal_completed"])

    def test_build_agentic_planner_state(self):
        deps = SmartChatRouteDeps(
            get_uploads_dir=lambda: "E:/demo",
            safe_filename=lambda name: name,
            guess_kind=lambda *_: "document",
            extract_docx_text_and_images=lambda *_: ("", []),
            extract_office_text=lambda *_: "",
            extract_pptx_text_and_images=lambda *_: ("", []),
            extract_xlsx_text=lambda *_: "",
            extract_txt_text=lambda *_: "",
            extract_pdf_text=lambda *_: "",
            get_chat_history_dir=lambda: "E:/demo",
            find_uploaded_file_path=lambda *_: None,
            mime_type_from_filename=lambda *_: "text/plain",
            file_to_data_url=lambda *_: "",
            extract_video_via_vision=lambda *_: "",
            extract_pdf_via_vision=lambda *_: "",
            convert_xls_to_xlsx_path=lambda *_: "",
            convert_with_soffice=lambda *_: "",
        )

        async def run_case():
            with patch("smart_chat.service.WindowsComputerUse", return_value=SimpleNamespace()):
                service = SmartChatService(deps)
            service.computer_use = SimpleNamespace(get_status=AsyncMock(return_value={"available": True}))
            return await service.build_agentic_planner_state(
                last_user_message="请帮我点击桌面上的按钮",
                inbound_system_prompts=["规则A"],
            )

        planner_state = asyncio.run(run_case())
        self.assertEqual(planner_state.supplemental_system_prompts, ["规则A"])
        self.assertTrue(planner_state.computer_tool_enabled)
        self.assertTrue(planner_state.computer_goal_requires_action)
        self.assertIn("computer_use", planner_state.agentic_tools)

    def test_execute_agentic_web_search_tool(self):
        deps = SmartChatRouteDeps(
            get_uploads_dir=lambda: "E:/demo",
            safe_filename=lambda name: name,
            guess_kind=lambda *_: "document",
            extract_docx_text_and_images=lambda *_: ("", []),
            extract_office_text=lambda *_: "",
            extract_pptx_text_and_images=lambda *_: ("", []),
            extract_xlsx_text=lambda *_: "",
            extract_txt_text=lambda *_: "",
            extract_pdf_text=lambda *_: "",
            get_chat_history_dir=lambda: "E:/demo",
            find_uploaded_file_path=lambda *_: None,
            mime_type_from_filename=lambda *_: "text/plain",
            file_to_data_url=lambda *_: "",
            extract_video_via_vision=lambda *_: "",
            extract_pdf_via_vision=lambda *_: "",
            convert_xls_to_xlsx_path=lambda *_: "",
            convert_with_soffice=lambda *_: "",
        )

        async def run_case():
            with patch("smart_chat.service.WindowsComputerUse", return_value=SimpleNamespace()):
                service = SmartChatService(deps)
            service.computer_use = SimpleNamespace(get_status=AsyncMock(return_value={"available": False}))
            planner_state = await service.build_agentic_planner_state(
                last_user_message="最新政策是什么",
                inbound_system_prompts=[],
            )
            with patch(
                "smart_chat.service.maybe_augment_prompt_with_web_research",
                new=AsyncMock(
                    return_value=(
                        "augmented",
                        {
                            "enabled": True,
                            "provider": "stub-search",
                            "query": "最新政策",
                            "results": [
                                {"title": "政策更新", "link": "https://example.com/policy", "summary": "更新内容"},
                            ],
                        },
                    )
                ),
            ):
                return await service.execute_agentic_web_search_tool(
                    arguments={"query": "最新政策", "max_results": 3},
                    reason="需要最新公开资料",
                    tool_round=0,
                    last_user_message="最新政策是什么",
                    search_engine="auto",
                    planner_state=planner_state,
                ), planner_state

        result, planner_state = asyncio.run(run_case())
        handled, should_continue, status_events = result
        self.assertTrue(handled)
        self.assertTrue(should_continue)
        self.assertEqual(len(status_events), 3)
        self.assertTrue(planner_state.need_search)
        self.assertEqual(planner_state.research_info["provider"], "stub-search")
        self.assertEqual(len(planner_state.tool_context_messages), 2)


class StreamOutputHelperSmokeTest(unittest.TestCase):
    def test_strip_and_sanitize_thinking_output(self):
        raw = """
        <think>internal reasoning</think>
        Important rules:

        这是最终内容。

        这是最终内容。
        """
        stripped = strip_thinking_output(raw)
        self.assertIn("Important rules:", stripped)
        self.assertEqual(sanitize_chat_final_output(raw), "这是最终内容。")

    def test_extract_content_from_chunk_and_flush_buffer(self):
        think_state = {"phase": "unknown", "buffer": ""}

        first = {"choices": [{"delta": {"content": "<think>先分析"}}]}
        second = {"choices": [{"delta": {"content": "一下</think>最后回答"}}]}

        self.assertEqual(extract_content_from_chunk(first, think_state), "")
        self.assertEqual(extract_content_from_chunk(second, think_state), "最后回答")
        self.assertEqual(flush_think_buffer(think_state), "")

    def test_stream_helpers_emit_expected_payloads(self):
        event = build_stream_event("final", replace=True)
        # 标记前缀换行，保证在流中始终行首对齐，避免与前序内容粘连
        self.assertTrue(event.startswith("\n[[STREAM]]"))
        self.assertEqual(json.loads(event[len("\n[[STREAM]]") :].strip())["phase"], "final")

        async def collect_chunks() -> list[str]:
            return [chunk async for chunk in stream_text_incrementally("abcdef", chunk_size=2)]

        self.assertEqual(asyncio.run(collect_chunks()), ["ab", "cd", "ef"])


class SharedHelperSmokeTest(unittest.TestCase):
    def test_shared_local_command_policy(self):
        self.assertEqual(shared_classify_local_command_risk("git diff"), "safe")
        self.assertFalse(shared_is_safe_local_command("move demo target", "auto"))
        self.assertTrue(shared_is_safe_local_command("move demo target", "operate"))

    def test_shared_vllm_helpers(self):
        self.assertEqual(shared_resolve_model_id("demo-model"), "demo-model")
        self.assertEqual(shared_normalize_vllm_base_url("http://127.0.0.1:8000/models"), "http://127.0.0.1:8000")
        self.assertEqual(
            shared_build_vllm_models_url_candidates("http://127.0.0.1:8000/v1")[:1],
            ["http://127.0.0.1:8000/v1/models"],
        )

    def test_shared_reasoning_helpers(self):
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "system", "content": "rule-a"},
            {"role": "system", "content": [{"type": "text", "text": "rule-b"}]},
        ]
        normalized_messages = shared_move_system_messages_to_front(messages)
        self.assertEqual(normalized_messages[0]["role"], "system")
        self.assertEqual(normalized_messages[0]["content"], "rule-a\n\nrule-b")
        self.assertEqual(shared_extract_text_from_message_content([{"type": "text", "text": "demo"}]), "demo")
        self.assertIn("Do not output any thinking process", shared_with_no_think_instruction("prompt"))

        payload = shared_apply_reasoning_depth_settings(
            {
                "messages": messages,
                "chat_template_kwargs": {},
            },
            "high",
        )
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertEqual(payload["thinking_token_budget"], 16384)
        self.assertTrue(payload["include_reasoning"])
        self.assertEqual(
            shared_normalize_max_tokens(999999, estimated_input_tokens=195500),
            256,
        )

    def test_shared_agentic_helpers(self):
        self.assertEqual(shared_normalize_web_search_mode("agent"), "agentic")
        operation, arguments = shared_normalize_computer_use_call(
            "click",
            {"elementId": "uia:42", "windowId": 9},
        )
        self.assertEqual(operation, "act")
        self.assertEqual(arguments["action"], "click_element")
        self.assertEqual(arguments["target"], 9)
        self.assertEqual(arguments["element_id"], "uia:42")
        self.assertIn("type_text", shared_computer_use_goal_completion_hint("请帮我输入文字"))
        self.assertEqual(
            shared_sanitize_assistant_final_output('前文 {"type":"tool","tool":"web_search"} 正文'),
            "前文  正文",
        )

        prompt = shared_build_agentic_web_tool_prompt(
            datetime(2026, 8, 19, 10, 0, 0),
            prefer_web_search=True,
            allowed_tools=["web_search", "computer_use"],
        )
        self.assertIn("web_search", prompt)
        self.assertIn("computer_use", prompt)

        context_message = shared_build_computer_use_tool_context_message(
            operation="observe_app",
            target={"appId": "demo"},
            snapshot={"providerState": {"title": "Demo"}, "elements": [{"elementId": "uia:1", "role": "button", "label": "发送"}]},
        )
        self.assertEqual(context_message["role"], "user")
        self.assertIn("computer_use", context_message["content"])

        tool_call_message = shared_build_tool_call_message(
            {"type": "tool", "tool": "web_search", "arguments": {"query": "demo"}}
        )
        self.assertEqual(tool_call_message["role"], "assistant")
        self.assertIn('"tool": "web_search"', tool_call_message["content"])

        web_search_context = shared_build_web_search_tool_context_message(
            "demo",
            "mock",
            [{"title": "Title", "link": "https://example.com", "source": "mock", "summary": "sum", "excerpt": "excerpt"}],
        )
        self.assertEqual(web_search_context["role"], "user")
        self.assertIn("工具结果：web_search", web_search_context["content"])

        web_fetch_context = shared_build_web_fetch_tool_context_message(
            {"title": "Page", "url": "https://example.com", "content": "body"},
        )
        self.assertEqual(web_fetch_context["role"], "user")
        self.assertIn("工具结果：web_fetch", web_fetch_context["content"])

        local_system_context = shared_build_local_system_tool_context_message(
            user_request="检查目录",
            plan={"summary": "检查目录"},
            command="Get-ChildItem",
            cwd="E:/demo",
            output="ok",
            return_code=0,
            project_root="E:/demo",
        )
        self.assertEqual(local_system_context["role"], "user")
        self.assertIn("工具结果：local_system", local_system_context["content"])


if __name__ == "__main__":
    unittest.main()
