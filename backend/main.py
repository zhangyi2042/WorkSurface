"""WorkSurface - Python 后端 (FastAPI)"""
import asyncio
import importlib.util
import json
import os
import re
import subprocess
import sys
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from chat_history_api import ChatHistoryRouteDeps, register_chat_history_routes
from chat_route_module import ChatRouteDeps, register_chat_routes
from document_ppt_module import DocumentPptRouteDeps, register_document_ppt_routes
# 导入各功能模块
from document import (
    stream_chat,
    stream_document,
    stream_ppt_json_from_plan,
    stream_ppt_plan,
)
from export_api import ExportRouteDeps, register_export_routes
from media import stream_media
from media_module import MediaRouteDeps, register_media_routes
from photo_roster import export_photo_roster, recognize_photo_roster
from media_service import (
    batch_add_checkin_watermark,
    batch_add_custom_watermark,
    batch_persist_checkin_watermark_exports,
    batch_remove_watermarks,
    delete_generated_media_item,
    expand_media_prompt,
    generate_media_asset,
    get_batch_watermark_samples,
    get_generated_media_dir,
    list_generated_media_library,
    list_installed_fonts,
    render_batch_watermark_preview,
)
from report import stream_report
from report_organize_module import ReportOrganizeRouteDeps, register_report_organize_routes
from report_studio import ReportStudioRouteDeps, ReportStudioService, register_report_studio_routes
from questionnaire_report import DataReportService, register_data_report_routes
from web_research import fetch_webpage_excerpt
from web_attachment_api import WebAttachmentRouteDeps, register_web_attachment_routes


def _sanitize_vllm_url(value: object) -> str:
    if value is None:
        return ""
    normalized = str(value).strip()
    while len(normalized) >= 2:
        wrapped_by_pair = (
            (normalized.startswith("`") and normalized.endswith("`"))
            or (normalized.startswith('"') and normalized.endswith('"'))
            or (normalized.startswith("'") and normalized.endswith("'"))
        )
        if not wrapped_by_pair:
            break
        normalized = normalized[1:-1].strip()
    normalized = re.sub(r"\s+", "", normalized)
    return normalized.rstrip("/")
from organizer import analyze_and_organize_files
from export_generator import ExportGenerator
from ppt_code_exporter import PPTCodeExporter
from ppt_slide_ir import render_ppt_from_slide_ir
from reasoning_utils import apply_reasoning_depth_settings
from runtime_paths import ensure_data_dir, get_backend_code_dir
from shared_vllm import (
    DEFAULT_MODEL_ID,
    DEFAULT_VLLM_URL,
    build_vllm_models_url_candidates,
    resolve_model_id_async,
)
from smart_chat import SmartChatRouteDeps, register_smart_chat_routes


# ─── 配置 ──────────────────────────────────────────────
def _load_runtime_settings_from_file() -> dict[str, str]:
    settings_path = (os.environ.get("WORKSURFACE_SETTINGS_PATH") or "").strip()
    if not settings_path:
        return {}
    try:
        with open(settings_path, "r", encoding="utf-8") as file:
            payload = json.load(file)
    except Exception:
        return {}

    vllm_url = _sanitize_vllm_url(
        payload.get("vllmUrl")
        or payload.get("vllm_url")
        or payload.get("lmStudioUrl")
        or ""
    )
    selected_model = str(payload.get("selectedModel") or payload.get("selected_model") or "").strip()
    return {
        "vllm_url": vllm_url,
        "selected_model": selected_model,
    }


_RUNTIME_SETTINGS = _load_runtime_settings_from_file()
VLLM_URL = _sanitize_vllm_url(
    os.environ.get("VLLM_URL")
    or _RUNTIME_SETTINGS.get("vllm_url")
    or DEFAULT_VLLM_URL
)
VLLM_MODEL = (
    os.environ.get("VLLM_MODEL")
    or _RUNTIME_SETTINGS.get("selected_model")
    or ""
).strip()
REPORT_STUDIO = ReportStudioService()
DATA_REPORT = DataReportService()


def _normalize_vllm_models_url(vllm_url: Optional[str]) -> str:
    return build_vllm_models_url_candidates(vllm_url or VLLM_URL)[0]


# ─── Pydantic 模型 ─────────────────────────────────────
TEXT_LIKE_EXTENSIONS = {
    ".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".yaml", ".yml", ".log", ".ini", ".cfg"
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
LEGACY_OFFICE_EXTENSIONS = {".doc", ".ppt", ".xls"}
MODERN_OFFICE_EXTENSIONS = {".docx", ".pptx", ".xlsx"}
DOCUMENT_UPLOAD_EXTENSIONS = TEXT_LIKE_EXTENSIONS | IMAGE_EXTENSIONS | LEGACY_OFFICE_EXTENSIONS | MODERN_OFFICE_EXTENSIONS | {".pdf"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def _get_backend_dir() -> str:
    return str(get_backend_code_dir())


def _get_project_root() -> str:
    import os

    return os.path.abspath(os.path.join(_get_backend_dir(), ".."))


def _get_uploads_dir() -> str:
    return str(ensure_data_dir("uploads"))


def _get_chat_history_dir() -> str:
    return str(ensure_data_dir("chat_history"))


def _safe_filename(name: str) -> str:
    import os

    base = os.path.basename(name or "file")
    base = re.sub(r'[:/\\*?"<>|\s]+', "_", base).strip("_")
    return base or "file"


def _resolve_ppt_plan_context(
    *,
    data: Optional[dict] = None,
    planned_slides: Optional[int] = None,
    plan: Optional[str] = None,
    plan_manifest: Optional[dict] = None,
) -> tuple[Optional[int], str, Optional[dict]]:
    effective_planned_slides = planned_slides
    effective_plan = plan or ""
    effective_plan_manifest = plan_manifest if isinstance(plan_manifest, dict) else None

    if isinstance(data, dict):
        if effective_planned_slides is None:
            nested_planned_slides = data.get("planned_slides")
            if isinstance(nested_planned_slides, int) and nested_planned_slides > 0:
                effective_planned_slides = nested_planned_slides

        if not effective_plan:
            nested_plan = data.get("plan")
            if isinstance(nested_plan, str):
                effective_plan = nested_plan

        if effective_plan_manifest is None:
            nested_plan_manifest = data.get("plan_manifest")
            if isinstance(nested_plan_manifest, dict):
                effective_plan_manifest = nested_plan_manifest

    if effective_planned_slides is None:
        effective_planned_slides = PPTCodeExporter._extract_manifest_total_slides(effective_plan_manifest)

    return effective_planned_slides, effective_plan, effective_plan_manifest


def _guess_kind(filename: str, content_type: str) -> str:
    lowered = (content_type or "").lower()
    ext = os.path.splitext((filename or "").lower())[1]
    if lowered.startswith("image/") or ext in IMAGE_EXTENSIONS:
        return "image"
    if lowered.startswith("audio/") or ext in AUDIO_EXTENSIONS:
        return "audio"
    if lowered.startswith("video/") or ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in DOCUMENT_UPLOAD_EXTENSIONS:
        return "document"
    return "file"


def _get_extension(filename: str) -> str:
    return os.path.splitext((filename or "").lower())[1]


def _is_excluded_media_upload(filename: str, content_type: str) -> bool:
    lowered = (content_type or "").lower()
    ext = _get_extension(filename)
    return lowered.startswith("audio/") or lowered.startswith("video/") or ext in AUDIO_EXTENSIONS or ext in VIDEO_EXTENSIONS


def _is_supported_document_upload(filename: str, content_type: str) -> bool:
    lowered = (content_type or "").lower()
    ext = _get_extension(filename)
    if _is_excluded_media_upload(filename, content_type):
        return False
    if lowered.startswith("image/") or lowered.startswith("text/"):
        return True
    return ext in DOCUMENT_UPLOAD_EXTENSIONS


def _extract_office_text(path: str) -> str:
    import zipfile
    from xml.etree import ElementTree as ET

    lowered = (path or "").lower()
    if not lowered.endswith((".docx", ".pptx", ".xlsx")):
        return ""

    texts: list[str] = []

    def collect_text_from_xml(xml_bytes: bytes) -> None:
        try:
            root = ET.fromstring(xml_bytes)
        except Exception:
            return
        for node in root.iter():
            if node.text and isinstance(node.text, str):
                t = node.text.strip()
                if t:
                    texts.append(t)

    try:
        with zipfile.ZipFile(path, "r") as zf:
            if lowered.endswith(".docx"):
                targets = [n for n in zf.namelist() if n.startswith("word/") and n.endswith(".xml")]
            elif lowered.endswith(".pptx"):
                targets = [n for n in zf.namelist() if n.startswith("ppt/slides/") and n.endswith(".xml")]
            else:
                targets = [n for n in zf.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml")]

            for name in targets[:80]:
                try:
                    collect_text_from_xml(zf.read(name))
                except Exception:
                    continue
    except Exception:
        return ""

    joined = "\n".join(texts)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return joined[:12000]


def _bytes_to_data_url(data: bytes, mime_type: str) -> str:
    import base64

    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _extract_docx_text_and_images(path: str, *, max_images: int = 6, max_total_image_bytes: int = 5 * 1024 * 1024) -> tuple[str, list[dict]]:
    try:
        from docx import Document
    except Exception:
        return "", []

    try:
        doc = Document(path)
    except Exception:
        return "", []

    texts: list[str] = []
    for p in doc.paragraphs:
        t = (p.text or "").strip()
        if t:
            texts.append(t)

    try:
        for table in doc.tables:
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    cell_text = re.sub(r"\s+", " ", (cell.text or "")).strip()
                    cells.append(cell_text)
                if any(cells):
                    texts.append("\t".join(cells))
    except Exception:
        pass

    image_parts: list[dict] = []
    total = 0
    try:
        for rel in getattr(doc.part, "_rels", {}).values():
            try:
                part = rel.target_part
                content_type = getattr(part, "content_type", "") or ""
                if not content_type.startswith("image/"):
                    continue
                blob = getattr(part, "blob", b"") or b""
                if not blob:
                    continue
                if total + len(blob) > max_total_image_bytes:
                    break
                total += len(blob)
                image_parts.append({"type": "image_url", "image_url": {"url": _bytes_to_data_url(blob, content_type)}})
                if len(image_parts) >= max_images:
                    break
            except Exception:
                continue
    except Exception:
        pass

    joined = "\n".join(texts)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return joined[:12000], image_parts


def _extract_pptx_text_and_images(path: str, *, max_images: int = 8, max_total_image_bytes: int = 6 * 1024 * 1024) -> tuple[str, list[dict]]:
    try:
        from pptx import Presentation
    except Exception:
        return "", []

    try:
        prs = Presentation(path)
    except Exception:
        return "", []

    texts: list[str] = []
    image_parts: list[dict] = []
    total = 0

    for slide_index, slide in enumerate(prs.slides, start=1):
        slide_lines: list[str] = [f"第 {slide_index} 页"]
        try:
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    t = re.sub(r"\s+", " ", (shape.text or "")).strip()
                    if t:
                        slide_lines.append(t)
                if hasattr(shape, "image"):
                    try:
                        img = shape.image
                        blob = getattr(img, "blob", b"") or b""
                        content_type = getattr(img, "content_type", "") or "image/png"
                        if blob and content_type.startswith("image/"):
                            if total + len(blob) > max_total_image_bytes:
                                continue
                            total += len(blob)
                            image_parts.append({"type": "image_url", "image_url": {"url": _bytes_to_data_url(blob, content_type)}})
                    except Exception:
                        pass
                if len(image_parts) >= max_images:
                    break
        except Exception:
            pass

        if len(slide_lines) > 1:
            texts.append("\n".join(slide_lines))
        if len(image_parts) >= max_images:
            break

    joined = "\n\n".join(texts)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return joined[:12000], image_parts


def _extract_xlsx_text(path: str, *, max_sheets: int = 3, max_rows: int = 80, max_cols: int = 20) -> str:
    try:
        import openpyxl
    except Exception:
        return ""

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return ""

    texts: list[str] = []
    try:
        for sheet_name in wb.sheetnames[:max_sheets]:
            try:
                ws = wb[sheet_name]
            except Exception:
                continue
            texts.append(f"[工作表] {sheet_name}")
            row_count = 0
            for row in ws.iter_rows(min_row=1, max_row=max_rows, max_col=max_cols, values_only=True):
                row_count += 1
                values = []
                for v in row:
                    if v is None:
                        values.append("")
                    else:
                        values.append(str(v))
                if any(values):
                    texts.append("\t".join(values))
                if row_count >= max_rows:
                    break
            texts.append("")
    finally:
        try:
            wb.close()
        except Exception:
            pass

    joined = "\n".join(texts)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return joined[:12000]


def _extract_txt_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return (f.read(12000) or "").strip()
    except Exception:
        return ""


def _mime_type_from_filename(filename: str) -> str:
    ext = _get_extension(filename)
    mapping = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".webm": "video/webm",
        ".avi": "video/x-msvideo",
    }
    return mapping.get(ext, "application/octet-stream")


def _convert_with_soffice(src_path: str, *, target_ext: str, uploads_dir: str) -> str | None:
    import shutil

    try:
        soffice = _find_soffice_executable_path()
        if not soffice:
            return None

        basename = os.path.splitext(os.path.basename(src_path))[0]
        dest_path = os.path.join(uploads_dir, f"{basename}.{target_ext}")
        if os.path.exists(dest_path):
            try:
                os.remove(dest_path)
            except Exception:
                pass

        profile_dir = os.path.join(uploads_dir, f"lo_profile_{basename}_{target_ext}")
        try:
            os.makedirs(profile_dir, exist_ok=True)
        except Exception:
            profile_dir = ""

        profile_uri = ""
        if profile_dir:
            profile_uri = "file:///" + profile_dir.replace("\\", "/")

        result = subprocess.run(
            [
                soffice,
                "--headless",
                "--nologo",
                "--nolockcheck",
                "--nodefault",
                "--nofirststartwizard",
                *(["-env:UserInstallation=" + profile_uri] if profile_uri else []),
                "--convert-to",
                target_ext,
                "--outdir",
                uploads_dir,
                src_path,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=90,
            check=False,
        )
        if result.returncode == 0 and os.path.exists(dest_path):
            return dest_path
    except Exception:
        return None
    finally:
        try:
            if profile_dir and os.path.isdir(profile_dir):
                shutil.rmtree(profile_dir, ignore_errors=True)
        except Exception:
            pass

    return None


def _has_module(module_name: str) -> bool:
    try:
        importlib.invalidate_caches()
        if importlib.util.find_spec(module_name) is not None:
            return True
    except Exception:
        pass

    try:
        __import__(module_name)
        return True
    except Exception:
        return False


def _package_to_module_name(package_name: str) -> str:
    mapping = {
        "python-docx": "docx",
        "python-pptx": "pptx",
        "pymupdf": "fitz",
        "pywin32": "win32com",
    }
    normalized = (package_name or "").strip().lower()
    return mapping.get(normalized, normalized.replace("-", "_"))


def _verify_installed_packages(packages: list[str]) -> list[str]:
    missing: list[str] = []
    for package_name in packages:
        module_name = _package_to_module_name(package_name)
        if not _has_module(module_name):
            missing.append(package_name)
    return missing


def _is_install_confirmation(text: str) -> bool:
    normalized = re.sub(r"\s+", "", (text or "").lower())
    if not normalized:
        return False
    keywords = ["安装", "确认安装", "开始安装", "自动安装", "安装吧", "装吧", "可以安装", "同意安装"]
    return any(keyword in normalized for keyword in keywords)


def _is_explicit_install_request(text: str) -> bool:
    if not text or not text.strip():
        return False
    return bool(
        re.match(
            r"^\s*(?:帮我|请|麻烦你|给我|替我)?\s*(?:自动)?\s*(?:安装|装)\s+.+$",
            text.strip(),
            flags=re.IGNORECASE,
        )
    )


def _extract_install_target(text: str) -> str:
    if not text:
        return ""
    match = re.match(
        r"^\s*(?:帮我|请|麻烦你|给我|替我)?\s*(?:自动)?\s*(?:安装|装)\s+(.+?)\s*$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        return ""
    target = match.group(1).strip().strip("。！？!?,，；;：:").strip()
    target = re.sub(r"(一下|一下子|吧|呢|可以吗|行吗|谢谢)$", "", target).strip()
    target = target.strip("'\"`")
    return target


def _is_local_system_request(text: str) -> bool:
    normalized = (text or "").strip().lower()
    if not normalized:
        return False

    if _is_explicit_install_request(normalized):
        return False

    # 只把“明确的本机/文件系统意图”分流到命令执行分支，避免把“生成文档”“整理内容”等普通对话误判成本机操作。
    explicit_local_keywords = [
        "本机", "电脑", "系统环境", "环境变量", "磁盘", "盘符",
        "桌面", "下载", "路径", "worksurface", "powershell", "cmd",
    ]
    if any(keyword in normalized for keyword in explicit_local_keywords):
        return True

    if re.search(r"[a-zA-Z]:\\", normalized):
        return True

    action_pattern = r"(查找|搜索|复制|拷贝|归类|移动|列出|检查|查看|创建)"
    target_pattern = r"(文件|文件夹|目录|环境|环境变量|版本|路径|盘符)"

    if re.search(fr"{action_pattern}.{{0,12}}{target_pattern}", normalized):
        return True

    if re.search(fr"{target_pattern}.{{0,12}}{action_pattern}", normalized):
        return True

    if re.search(r"(python|node|npm|powershell)\s*版本", normalized):
        return True

    return False


def _extract_package_check_target(text: str) -> tuple[str, str] | None:
    raw = (text or "").strip()
    if not raw:
        return None

    lowered = raw.lower()
    intent_signals = ["有", "有没有", "装了", "安装了", "是否安装", "在不在", "存在", "能不能找到"]
    package_signals = ["python-", "pip", "node", "npm", "@", "包", "依赖", "模块", "库"]
    if not any(signal in lowered for signal in intent_signals):
        return None
    if not any(signal in lowered for signal in package_signals):
        return None

    match = re.search(r"([@a-zA-Z0-9][@a-zA-Z0-9._\-]{1,80})", raw)
    if not match:
        return None

    candidate = match.group(1).strip("。！？!?,，；;：:'\"`()[]{}<> ")
    if not candidate:
        return None

    lowered_candidate = candidate.lower()
    ignored = {
        "python", "node", "npm", "pip", "windows", "worksurface", "docx", "pptx", "xlsx",
        "电脑", "本机",
    }
    if lowered_candidate in ignored:
        return None

    if _looks_like_node_package(candidate, raw):
        return candidate, "node"
    return candidate, "python"


def _extract_json_object(text: str) -> dict | None:
    content = (text or "").strip()
    if not content:
        return None

    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", content, flags=re.IGNORECASE)
    if fenced:
        content = fenced.group(1).strip()

    lines = [line for line in content.splitlines() if line.strip()]
    if lines and lines[0].strip().lower() in {"json"}:
        content = "\n".join(lines[1:]).strip()

    content = (
        content.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("：", ":")
        .replace("，", ",")
    )

    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None

    fragment = content[start:end + 1]
    fragment = re.sub(r",\s*([}\]])", r"\1", fragment)

    try:
        parsed = json.loads(fragment)
    except Exception:
        try:
            parsed = json.loads(fragment.replace("'", '"'))
        except Exception:
            return None
    return parsed if isinstance(parsed, dict) else None


def _normalize_excel_export_payload(payload: dict, *, fallback_title: str) -> dict:
    title = str(payload.get("title") or fallback_title).strip() or fallback_title
    raw_sheets = payload.get("sheets")
    if not isinstance(raw_sheets, list) or not raw_sheets:
        return {"title": title, "sheets": []}

    sheets: list[dict] = []
    for sheet in raw_sheets:
        if not isinstance(sheet, dict):
            continue
        name = str(sheet.get("name") or "Sheet1").strip() or "Sheet1"
        columns = sheet.get("columns")
        if not isinstance(columns, list) or not columns:
            columns = ["内容"]
        columns = [str(col) for col in columns]

        rows = sheet.get("rows")
        if isinstance(rows, str):
            rows_str = rows.strip()
            if rows_str:
                try:
                    rows_str = (
                        rows_str.replace("\u201c", '"')
                        .replace("\u201d", '"')
                        .replace("：", ":")
                        .replace("，", ",")
                    )
                    rows_str = re.sub(r",\s*([}\]])", r"\1", rows_str)
                    parsed_rows = json.loads(rows_str)
                    if isinstance(parsed_rows, list):
                        rows = parsed_rows
                except Exception:
                    rows = [[rows_str]]
            else:
                rows = []

        normalized_rows: list[list[str]] = []
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list):
                    normalized_rows.append(["" if cell is None else str(cell) for cell in row])
                    continue
                if isinstance(row, str):
                    candidate = row.strip()
                    if candidate.startswith("[") and candidate.endswith("]"):
                        try:
                            fixed = (
                                candidate.replace("\u201c", '"')
                                .replace("\u201d", '"')
                                .replace("：", ":")
                                .replace("，", ",")
                            )
                            fixed = re.sub(r",\s*([}\]])", r"\1", fixed)
                            parsed_row = json.loads(fixed)
                            if isinstance(parsed_row, list):
                                normalized_rows.append(["" if cell is None else str(cell) for cell in parsed_row])
                                continue
                        except Exception:
                            pass
                    normalized_rows.append([candidate])
                    continue
                if isinstance(row, dict):
                    normalized_rows.append([str(row.get(col, "")) for col in columns])
                    continue
                normalized_rows.append([str(row)])

        sheets.append({"name": name, "columns": columns, "rows": normalized_rows})

    return {"title": title, "sheets": sheets}


def _build_chat_intent_fallback(
    user_text: str,
    *,
    attachments: list | None = None,
    has_pending_install_context: bool = False,
) -> dict:
    install_target = ""

    if has_pending_install_context and _is_install_confirmation(user_text):
        return {
            "intent": "install_confirmation",
            "confidence": 0.6,
            "reason": "命中安装确认兜底规则",
            "install_target": "",
        }

    if _is_explicit_install_request(user_text):
        install_target = _extract_install_target(user_text)
        if install_target:
            return {
                "intent": "install_request",
                "confidence": 0.7,
                "reason": "命中安装请求兜底规则",
                "install_target": install_target,
            }

    if _is_local_system_request(user_text):
        return {
            "intent": "local_system",
            "confidence": 0.65,
            "reason": "命中本机操作兜底规则",
            "install_target": "",
        }

    return {
        "intent": "general_chat",
        "confidence": 0.5,
        "reason": "默认回退到普通对话",
        "install_target": "",
    }


async def _classify_chat_intent(
    user_text: str,
    *,
    attachments: list | None = None,
    has_pending_install_context: bool = False,
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    top_p: Optional[float] = None,
) -> tuple[dict, list[str]]:
    fallback = _build_chat_intent_fallback(
        user_text,
        attachments=attachments,
        has_pending_install_context=has_pending_install_context,
    )
    logs: list[str] = []
    text = (user_text or "").strip()
    if not text:
        logs.append("用户消息为空，按普通对话处理。")
        return fallback, logs

    attachment_names: list[str] = []
    for item in attachments or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("filename") or item.get("stored_name") or item.get("attachment_id") or "").strip()
        if name:
            attachment_names.append(name)
    attachment_count = len(attachments or [])
    attachment_summary = "、".join(attachment_names[:6]) if attachment_names else "无"

    classifier_prompt = f"""你是聊天路由意图分类器。你的任务不是回答用户，而是判断当前这条用户消息应该进入哪一种后端执行分支。

可选 intent 只有以下 4 个：
1. general_chat
2. local_system
3. install_request
4. install_confirmation

分类规则：
- general_chat：默认选项。凡是普通问答、写作、总结、翻译、代码问题、内容整理、基于附件做 OCR/识别/提取/总结/改写/生成文档内容、让 AI 帮忙分析，都归这个。
- local_system：只有当用户明确要操作本机文件、目录、路径、环境变量、磁盘、命令版本、网络共享/局域网设备/扫描仪/打印机诊断，或明确要求在电脑上执行本机命令时才选这个。
- install_request：只有当用户明确要求在本机安装某个软件、包、依赖、模块时才选这个。
- install_confirmation：只有当当前消息是在回应“是否安装缺失组件”的上下文，并且用户明确表示同意安装时才选这个。

重要约束：
- 如果不确定，必须返回 general_chat。
- 只要请求的核心是“理解附件内容再完成任务”，无论附件是图片、音频、视频、PDF、Office 还是文本，都必须返回 general_chat。
- “整理内容并做成 Word”“根据聊天生成 Word”“帮我写一份 Word 文档”“把图片里的内容提取出来再整理”这类内容生成任务，属于 general_chat。
- 只有在确实涉及“本机执行”时才能返回 local_system；不要把普通对话误判成本机操作。
- 只有在确实涉及“安装到本机环境”时才能返回 install_request。

当前上下文：
- 用户消息：{text}
- 是否存在待确认安装上下文：{"是" if has_pending_install_context else "否"}
- 当前请求是否带附件：{"是" if attachment_count > 0 else "否"}
- 附件数量：{attachment_count}
- 附件示例：{attachment_summary}

请严格只输出 JSON，不要输出任何解释文字：
{{
  "intent": "general_chat|local_system|install_request|install_confirmation",
  "confidence": 0.0,
  "reason": "不超过20字",
  "install_target": "仅当 intent=install_request 时填写，否则为空字符串"
}}
"""

    vllm_url = vllm_url or VLLM_URL
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": (model or "").strip() or DEFAULT_MODEL_ID,
                    "messages": [{"role": "user", "content": classifier_prompt}],
                    "temperature": 0.1,
                    "top_p": top_p,
                    "max_tokens": 220,
                    "skip_special_tokens": True,
                },
                reasoning_depth,
            )
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json=request_payload,
            )
        if response.status_code == 200:
            result = response.json()
            content = (
                result.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                or ""
            ).strip()
            parsed = _extract_json_object(content)
            allowed_intents = {
                "general_chat",
                "local_system",
                "install_request",
                "install_confirmation",
            }
            if parsed and str(parsed.get("intent") or "") in allowed_intents:
                intent = str(parsed.get("intent") or "general_chat")
                if intent == "install_confirmation" and not has_pending_install_context:
                    logs.append("AI 将其判为安装确认，但当前无待确认安装上下文，已回退普通对话。")
                    return fallback, logs

                install_target = ""
                if intent == "install_request":
                    install_target = str(parsed.get("install_target") or "").strip() or _extract_install_target(text)
                    if not install_target:
                        logs.append("AI 判为安装请求，但未提取到安装目标，已回退普通对话。")
                        return fallback, logs

                try:
                    confidence = float(parsed.get("confidence", 0.0))
                except Exception:
                    confidence = 0.0
                confidence = max(0.0, min(1.0, confidence))
                normalized = {
                    "intent": intent,
                    "confidence": confidence,
                    "reason": str(parsed.get("reason") or "").strip()[:50],
                    "install_target": install_target,
                }
                logs.append(f"AI 意图分类：{intent}")
                return normalized, logs
            logs.append("AI 分类结果解析失败，改用规则兜底。")
        else:
            logs.append(f"AI 分类模型响应异常：HTTP {response.status_code}")
    except Exception as e:
        logs.append(f"AI 分类失败，改用规则兜底：{type(e).__name__}")

    return fallback, logs


def _resolve_effective_chat_attachments(messages: list, explicit_attachments: list | None = None) -> list:
    if explicit_attachments:
        return list(explicit_attachments)

    if not isinstance(messages, list):
        return []

    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        msg_attachments = msg.get("attachments", []) or []
        if msg_attachments:
            return list(msg_attachments)
    return []


def _extract_text_from_chat_message_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""

    chunks: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            text = str(item.get("text") or "").strip()
            if text:
                chunks.append(text)
    return "\n".join(chunks).strip()


def _detect_chat_export_format(user_text: str) -> str | None:
    text = (user_text or "").strip().lower()
    if not text:
        return None

    action_pattern = r"(整理|汇总|提取|生成|做成|输出|导出|保存|发送|发我|给我|制作|写成|形成)"
    if re.search(fr"{action_pattern}.{{0,12}}(word|docx|word文档|word 文件)", text) or re.search(
        fr"(word|docx|word文档|word 文件).{{0,8}}{action_pattern}",
        text,
    ):
        return "word"
    if re.search(fr"{action_pattern}.{{0,12}}(pdf)", text) or re.search(fr"(pdf).{{0,8}}{action_pattern}", text):
        return "pdf"
    if re.search(fr"{action_pattern}.{{0,12}}(excel|xlsx|表格)", text) or re.search(
        fr"(excel|xlsx|表格).{{0,8}}{action_pattern}",
        text,
    ):
        return "excel"
    return None


def _build_chat_export_title(user_text: str, export_format: str) -> str:
    raw = re.sub(r"\s+", " ", (user_text or "").strip()).strip("。！？!?,，；;：:")
    raw = re.sub(
        r"(整理|汇总|提取|生成|做成|输出|导出|保存|发送|发我|给我|制作|写成|形成).{0,12}(word|docx|pdf|excel|xlsx|表格|文档)",
        "",
        raw,
        flags=re.IGNORECASE,
    ).strip()
    if raw:
        return raw[:40]
    defaults = {
        "word": "智能对话整理结果",
        "pdf": "智能对话整理结果",
        "excel": "智能对话整理结果",
    }
    return defaults.get(export_format, "智能对话整理结果")


def _build_chat_export_attachment(filename: str, content: bytes, mime_type: str) -> dict:
    import os
    import time
    from uuid import uuid4

    uploads_dir = _get_uploads_dir()
    attachment_id = f"{int(time.time() * 1000)}-{uuid4().hex[:8]}"
    safe_name = _safe_filename(filename)
    stored_name = f"{attachment_id}__{safe_name}"
    out_path = os.path.join(uploads_dir, stored_name)
    with open(out_path, "wb") as f:
        f.write(content)
    return {
        "attachment_id": attachment_id,
        "filename": safe_name,
        "mime_type": mime_type,
        "kind": "document",
        "size": len(content),
        "stored_name": stored_name,
        "download_url": f"/uploads/{stored_name}",
    }


def _build_chat_export_data(title: str, sections: list[dict]) -> dict:
    normalized_sections: list[dict] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        heading = str(section.get("heading") or "").strip()
        content = str(section.get("content") or "").strip()
        if not heading and not content:
            continue
        normalized_sections.append({
            "heading": heading or "内容",
            "content": content,
        })
    if not normalized_sections:
        normalized_sections = [{"heading": "内容", "content": "未提取到可导出的正文内容。"}]
    return {
        "title": title or "智能对话整理结果",
        "sections": normalized_sections,
    }


def _build_excel_bytes_from_sheets(payload: dict, fallback_title: str) -> bytes:
    import io
    from openpyxl import Workbook

    wb = Workbook()
    sheets = payload.get("sheets") if isinstance(payload, dict) else None
    valid_sheets = sheets if isinstance(sheets, list) and sheets else None

    if not valid_sheets:
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(["内容"])
        content = ""
        if isinstance(payload, dict):
            content = str(payload.get("content") or payload.get("text") or "").strip()
        for line in [line.strip() for line in content.splitlines() if line.strip()]:
            ws.append([line])
    else:
        default_sheet = wb.active
        first_used = False
        for index, sheet in enumerate(valid_sheets, start=1):
            if not isinstance(sheet, dict):
                continue
            if not first_used:
                ws = default_sheet
                first_used = True
            else:
                ws = wb.create_sheet()
            name = str(sheet.get("name") or f"Sheet{index}").strip()[:31] or f"Sheet{index}"
            ws.title = name

            columns = sheet.get("columns") if isinstance(sheet.get("columns"), list) else []
            rows = sheet.get("rows") if isinstance(sheet.get("rows"), list) else []
            if columns:
                ws.append([str(col) for col in columns])
            for row in rows:
                if isinstance(row, list):
                    ws.append([("" if cell is None else str(cell)) for cell in row])
                elif isinstance(row, dict) and columns:
                    ws.append([str(row.get(str(col), "") or "") for col in columns])
                else:
                    ws.append([str(row)])

        if not first_used:
            ws = wb.active
            ws.title = "Sheet1"
            ws.append(["标题", fallback_title])

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


async def _prepare_chat_messages_with_attachments(
    messages: list,
    attachments: list,
    vllm_url: Optional[str],
    model: Optional[str] = None,
) -> list:
    if not attachments or not isinstance(messages, list):
        return messages

    last_index = None
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], dict) and messages[i].get("role") == "user":
            last_index = i
            break

    if last_index is None:
        return messages

    last = messages[last_index]
    user_text = last.get("content", "") if isinstance(last, dict) else ""
    if not isinstance(user_text, str):
        user_text = _extract_text_from_chat_message_content(user_text)

    parts: list[dict] = [{"type": "text", "text": user_text}]

    for ref in attachments:
        attachment_id = ""
        if isinstance(ref, dict):
            attachment_id = str(ref.get("attachment_id") or "").strip()
        if not attachment_id:
            continue
        path = _find_uploaded_file_path(attachment_id)
        if not path:
            continue
        filename = path.split("__", 1)[-1]
        kind = _guess_kind(filename, "")
        mime_type = _mime_type_from_filename(filename)

        if kind == "image":
            data_url = _file_to_data_url(path, mime_type)
            parts.append({"type": "image_url", "image_url": {"url": data_url}})
        elif kind == "audio":
            import base64
            import os

            try:
                size = os.path.getsize(path)
            except Exception:
                size = 0

            if size > 18 * 1024 * 1024:
                parts.append({
                    "type": "text",
                    "text": f"用户上传了音频文件：{filename}（文件过大，未直接内嵌音频内容）。"
                })
                continue

            with open(path, "rb") as f:
                audio_b64 = base64.b64encode(f.read()).decode("ascii")

            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "wav"
            audio_format = "mp4" if ext == "m4a" else ext
            parts.append({"type": "input_audio", "input_audio": {"data": audio_b64, "format": audio_format}})
        elif kind == "video":
            extracted = await _extract_video_via_vision(path, filename, vllm_url, model=model)
            if extracted:
                parts.append({
                    "type": "text",
                    "text": f"附件《{filename}》视频关键帧理解：\n{extracted}"
                })
            else:
                parts.append({
                    "type": "text",
                    "text": f"用户上传了视频文件：{filename}（暂无法抽取关键帧内容）。"
                })
        elif kind == "document":
            extracted = ""
            if filename.lower().endswith(".pdf"):
                extracted = await _extract_pdf_via_vision(path, filename, vllm_url, model=model)
                if extracted:
                    parts.append({
                        "type": "text",
                        "text": (
                            f"附件《{filename}》视觉识别结果如下：\n{extracted}"
                            "\n请基于这份识别结果回答用户问题；如果金额字段存在歧义，请明确说明不确定。"
                        )
                    })
                    continue
                extracted = _extract_pdf_text(path)
            elif filename.lower().endswith(".docx"):
                doc_text, doc_images = _extract_docx_text_and_images(path)
                if doc_text:
                    parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{doc_text}"})
                for idx, image_part in enumerate(doc_images, start=1):
                    parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                    parts.append(image_part)
                if doc_text or doc_images:
                    continue
                extracted = _extract_office_text(path)
            elif filename.lower().endswith(".pptx"):
                ppt_text, ppt_images = _extract_pptx_text_and_images(path)
                if ppt_text:
                    parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{ppt_text}"})
                for idx, image_part in enumerate(ppt_images, start=1):
                    parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                    parts.append(image_part)
                if ppt_text or ppt_images:
                    continue
                extracted = _extract_office_text(path)
            elif filename.lower().endswith(".xlsx"):
                sheet_text = _extract_xlsx_text(path)
                if sheet_text:
                    parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{sheet_text}"})
                    continue
                extracted = _extract_office_text(path)
            elif filename.lower().endswith(tuple(TEXT_LIKE_EXTENSIONS)):
                txt_text = _extract_txt_text(path)
                if txt_text:
                    parts.append({"type": "text", "text": f"附件《{filename}》内容：\n{txt_text}"})
                    continue
            elif filename.lower().endswith(".xls"):
                import os
                import shutil

                temp_dir = os.path.join(_get_uploads_dir(), f"chat_convert_{attachment_id}")
                try:
                    os.makedirs(temp_dir, exist_ok=True)
                    converted = _convert_xls_to_xlsx_path(
                        path,
                        uploads_dir=temp_dir,
                        out_basename=os.path.splitext(os.path.basename(path))[0],
                    )
                    if converted:
                        sheet_text = _extract_xlsx_text(converted) or _extract_office_text(converted)
                        if sheet_text:
                            parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{sheet_text}"})
                            continue
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)
            elif filename.lower().endswith(".doc"):
                import os
                import shutil

                temp_dir = os.path.join(_get_uploads_dir(), f"chat_convert_{attachment_id}")
                try:
                    os.makedirs(temp_dir, exist_ok=True)
                    converted = _convert_with_soffice(path, target_ext="docx", uploads_dir=temp_dir)
                    if converted:
                        doc_text, doc_images = _extract_docx_text_and_images(converted)
                        if doc_text:
                            parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{doc_text}"})
                        for idx, image_part in enumerate(doc_images, start=1):
                            parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                            parts.append(image_part)
                        if doc_text or doc_images:
                            continue
                        extracted = _extract_office_text(converted)
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)
            elif filename.lower().endswith(".ppt"):
                import os
                import shutil

                temp_dir = os.path.join(_get_uploads_dir(), f"chat_convert_{attachment_id}")
                try:
                    os.makedirs(temp_dir, exist_ok=True)
                    converted = _convert_with_soffice(path, target_ext="pptx", uploads_dir=temp_dir)
                    if converted:
                        ppt_text, ppt_images = _extract_pptx_text_and_images(converted)
                        if ppt_text:
                            parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{ppt_text}"})
                        for idx, image_part in enumerate(ppt_images, start=1):
                            parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                            parts.append(image_part)
                        if ppt_text or ppt_images:
                            continue
                        extracted = _extract_office_text(converted)
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)
            elif filename.lower().endswith((".docx", ".pptx", ".xlsx")):
                extracted = _extract_office_text(path)
            if extracted:
                parts.append({
                    "type": "text",
                    "text": f"附件《{filename}》内容（自动提取）：\n{extracted}"
                })
            else:
                parts.append({
                    "type": "text",
                    "text": f"用户上传了文件：{filename}"
                })
        else:
            parts.append({
                "type": "text",
                "text": f"用户上传了文件：{filename}"
            })

    normalized_messages = messages.copy()
    normalized_messages[last_index] = {**last, "content": parts}
    return normalized_messages


async def _generate_chat_export_artifact(
    messages: list,
    user_text: str,
    export_format: str,
    *,
    vllm_url: Optional[str],
    model: Optional[str],
    reasoning_depth: Optional[str],
    temperature: Optional[float],
    top_p: Optional[float],
    max_tokens: int,
) -> tuple[str, dict]:
    export_title = _build_chat_export_title(user_text, export_format)
    vllm_url = vllm_url or VLLM_URL

    if export_format == "excel":
        export_prompt = (
            "你是多模态内容整理助手。请基于完整对话和附件内容，直接产出适合导出为 Excel 的结构化 JSON。"
            "你必须输出一个 JSON 对象，格式为："
            '{"title":"标题","sheets":[{"name":"工作表名","columns":["列1","列2"],"rows":[["值1","值2"]]}]}。'
            "要求：1. 直接完成用户任务；2. 尽量把结果表格化；3. 只输出 JSON；4. 使用标准英文双引号，不要使用中文引号。"
        )
    else:
        export_prompt = (
            "你是多模态内容整理助手。请基于完整对话和附件内容，直接产出适合导出文件的结构化 JSON。"
            "你必须输出一个 JSON 对象，格式为："
            '{"title":"标题","sections":[{"heading":"章节标题","content":"章节正文"}]}。'
            "要求：1. 直接完成用户最终任务；2. 不要写处理过程或客套话；3. 用中文输出清晰、完整、可直接交付的正文；"
            "4. 只输出 JSON。"
        )

    request_messages = [{"role": "system", "content": export_prompt}, *messages]
    async with httpx.AsyncClient(timeout=180.0) as client:
        request_payload = apply_reasoning_depth_settings(
            {
                "model": (model or "").strip() or DEFAULT_MODEL_ID,
                "messages": request_messages,
                "temperature": 0.2 if temperature is None else temperature,
                "top_p": top_p,
                "max_tokens": min(max_tokens, 5000),
                "skip_special_tokens": True,
            },
            reasoning_depth,
        )
        response = await client.post(
            f"{vllm_url}/chat/completions",
            json=request_payload,
        )

    if response.status_code != 200:
        raise HTTPException(status_code=502, detail=f"导出内容生成失败：HTTP {response.status_code}")

    result = response.json()
    message = result.get("choices", [{}])[0].get("message", {})
    raw_content = (message.get("content", "") or message.get("reasoning_content", "") or "").strip()
    parsed = _extract_json_object(raw_content) or {}

    if export_format == "excel":
        if not parsed:
            parsed = {
                "title": export_title,
                "sheets": [{
                    "name": "Sheet1",
                    "columns": ["内容"],
                    "rows": [[line.strip()] for line in raw_content.splitlines() if line.strip()],
                }],
            }
        normalized_payload = _normalize_excel_export_payload(parsed, fallback_title=export_title)
        title = str(normalized_payload.get("title") or export_title).strip() or export_title
        content_bytes = _build_excel_bytes_from_sheets(normalized_payload, title)
        filename = f"{title}.xlsx"
        mime_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        summary = f"已根据对话内容整理并生成 Excel 文件《{title}》。"
    else:
        sections = parsed.get("sections") if isinstance(parsed.get("sections"), list) else None
        if not sections:
            sections = [{"heading": "内容", "content": raw_content or "未生成可导出内容。"}]
        title = str(parsed.get("title") or export_title).strip() or export_title
        data = _build_chat_export_data(title, sections)
        generator = ExportGenerator(data=data, doc_type="meeting")
        if export_format == "pdf":
            content_bytes = generator.generate_pdf()
            filename = f"{title}.pdf"
            mime_type = "application/pdf"
            summary = f"已根据对话内容整理并生成 PDF 文件《{title}》。"
        else:
            content_bytes = generator.generate_word()
            filename = f"{title}.docx"
            mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            summary = f"已根据对话内容整理并生成 Word 文件《{title}》。"

    attachment = _build_chat_export_attachment(filename, content_bytes, mime_type)
    return summary, attachment


def _find_pending_install_context(messages: list) -> tuple[list[str], str, list, int, int] | None:
    if not isinstance(messages, list) or len(messages) < 2:
        return None

    install_prompt_index = -1
    packages: list[str] = []
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        content = str(msg.get("content", "") or "")
        match = re.search(r"当前环境缺少以下可安装组件：([^\n。]+)", content)
        if match:
            raw = match.group(1)
            packages = [item.strip() for item in re.split(r"[、,，]", raw) if item.strip()]
            install_prompt_index = idx
            break

    if install_prompt_index <= 0 or not packages:
        return None

    for idx in range(install_prompt_index - 1, -1, -1):
        msg = messages[idx]
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        return packages, str(msg.get("content", "") or ""), msg.get("attachments", []) or [], idx, install_prompt_index
    return None


def _collect_missing_components_for_request(text: str, attachments: list) -> tuple[list[str], list[str]]:
    required_packages: set[str] = set()
    external_components: list[str] = []

    for item in attachments or []:
        filename = ""
        if isinstance(item, dict):
            filename = str(item.get("filename") or item.get("stored_name") or "")
        lowered = filename.lower()
        if lowered.endswith(".docx") and not _has_module("docx"):
            required_packages.add("python-docx")
        elif lowered.endswith(".pptx") and not _has_module("pptx"):
            required_packages.add("python-pptx")
        elif lowered.endswith((".xlsx", ".xls")) and not _has_module("openpyxl"):
            required_packages.add("openpyxl")
        elif lowered.endswith(".pdf"):
            if not _has_module("fitz"):
                required_packages.add("pymupdf")
            if not _has_module("pypdf"):
                required_packages.add("pypdf")
        elif lowered.endswith(".txt"):
            pass

        if lowered.endswith(".xls"):
            has_pywin32 = _has_module("win32com")
            has_soffice = bool(_find_soffice_executable_path())
            if not has_pywin32:
                required_packages.add("pywin32")
            if not has_soffice:
                external_components.append("Microsoft Excel 或 LibreOffice")

    return sorted(required_packages), list(dict.fromkeys(external_components))


def _install_python_packages(packages: list[str]) -> tuple[bool, str]:
    if not packages:
        return True, "没有需要安装的组件。"

    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", *packages],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=600,
            check=False,
        )
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"

    output = (result.stdout or "") + "\n" + (result.stderr or "")
    if result.returncode == 0:
        return True, output.strip()[:4000]
    return False, output.strip()[:4000]


def _resolve_executable(*candidates: str) -> str | None:
    import os
    import shutil

    for candidate in candidates:
        if not candidate:
            continue
        if os.path.isabs(candidate) and os.path.exists(candidate):
            return candidate
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def _looks_like_python_package(target: str, text: str) -> bool:
    normalized_target = (target or "").strip().lower()
    normalized_text = (text or "").lower()
    explicit_signals = ["python", "pip", "python包", "python 包", "依赖", "模块", "库"]
    known_packages = {
        "pydantic", "reportlab", "fastapi", "uvicorn", "httpx", "python-docx",
        "python-pptx", "openpyxl", "pypdf", "pymupdf", "pywin32",
        "numpy", "pandas", "matplotlib", "requests", "flask", "django",
    }
    if any(signal in normalized_text for signal in explicit_signals):
        return True
    return normalized_target in known_packages


def _looks_like_node_package(target: str, text: str) -> bool:
    normalized_target = (target or "").strip().lower()
    normalized_text = (text or "").lower()
    explicit_signals = ["node", "npm", "javascript", "typescript", "前端包", "node包", "node 包"]
    if any(signal in normalized_text for signal in explicit_signals):
        return True
    return normalized_target.startswith("@") or normalized_target in {
        "vite", "pnpm", "yarn", "typescript", "eslint", "prettier", "create-react-app",
    }


async def _run_command_capture(args: list[str], *, timeout: int = 60) -> tuple[int, str]:
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as e:
        return 1, f"{type(e).__name__}: {e}"

    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            process.kill()
        except Exception:
            pass
        return 124, "命令执行超时"
    return process.returncode or 0, (stdout or b"").decode("utf-8", errors="ignore")


def _looks_like_search_hit(output: str) -> bool:
    text = (output or "").strip().lower()
    if not text:
        return False
    negative_signals = [
        "no package found",
        "未找到",
        "找不到",
        "0 packages found",
        "no results",
        "没有匹配",
    ]
    return not any(signal in text for signal in negative_signals)


async def _plan_install_command(target: str, user_text: str) -> tuple[dict | None, list[str]]:
    logs: list[str] = []
    pip_exec = sys.executable
    npm_exec = _resolve_executable("npm.cmd", "npm")
    winget_exec = _resolve_executable("winget")
    choco_exec = _resolve_executable("choco.exe", "choco")

    if _looks_like_python_package(target, user_text):
        logs.append(f"已识别为 Python 依赖，计划使用 pip 安装：{target}")
        return ({
            "manager": "pip",
            "display_command": f"{sys.executable} -m pip install {target}",
            "exec_args": [pip_exec, "-m", "pip", "install", target],
        }, logs)

    if _looks_like_node_package(target, user_text) and npm_exec:
        logs.append(f"已识别为 Node 包，先用 npm 检查：{target}")
        check_code, check_output = await _run_command_capture([npm_exec, "view", target, "version"], timeout=45)
        logs.append(check_output.strip()[:600] or f"npm view 返回码：{check_code}")
        if check_code == 0:
            return ({
                "manager": "npm",
                "display_command": f"{npm_exec} install -g {target}",
                "exec_args": [npm_exec, "install", "-g", target],
            }, logs)

    if winget_exec:
        logs.append(f"正在用 winget 搜索可安装项：{target}")
        search_code, search_output = await _run_command_capture([winget_exec, "search", target], timeout=60)
        snippet = (search_output or "").strip()[:1200]
        if snippet:
            logs.append(snippet)
        if search_code == 0 and _looks_like_search_hit(search_output):
            return ({
                "manager": "winget",
                "display_command": f'{winget_exec} install --name "{target}" --accept-package-agreements --accept-source-agreements',
                "exec_args": [
                    winget_exec,
                    "install",
                    "--name",
                    target,
                    "--accept-package-agreements",
                    "--accept-source-agreements",
                ],
            }, logs)

    if choco_exec:
        logs.append(f"正在用 Chocolatey 搜索可安装项：{target}")
        search_code, search_output = await _run_command_capture([choco_exec, "search", target], timeout=60)
        snippet = (search_output or "").strip()[:1200]
        if snippet:
            logs.append(snippet)
        if search_code == 0 and _looks_like_search_hit(search_output):
            return ({
                "manager": "choco",
                "display_command": f"{choco_exec} install {target} -y",
                "exec_args": [choco_exec, "install", target, "-y"],
            }, logs)

    if npm_exec:
        logs.append(f"正在尝试把 {target} 作为 npm 包检索")
        check_code, check_output = await _run_command_capture([npm_exec, "view", target, "version"], timeout=45)
        logs.append((check_output or "").strip()[:600] or f"npm view 返回码：{check_code}")
        if check_code == 0:
            return ({
                "manager": "npm",
                "display_command": f"{npm_exec} install -g {target}",
                "exec_args": [npm_exec, "install", "-g", target],
            }, logs)

    if re.fullmatch(r"[A-Za-z0-9_.\-]+", target):
        logs.append(f"未检索到系统安装器结果，回退尝试 pip 安装：{target}")
        return ({
            "manager": "pip",
            "display_command": f"{sys.executable} -m pip install {target}",
            "exec_args": [pip_exec, "-m", "pip", "install", target],
        }, logs)

    return None, logs


async def _stream_exec_command(exec_args: list[str]) -> AsyncGenerator[str, None]:
    try:
        process = await asyncio.create_subprocess_exec(
            *exec_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as e:
        yield f"启动安装进程失败：{type(e).__name__}: {e}\n"
        return

    assert process.stdout is not None
    while True:
        line = await process.stdout.readline()
        if not line:
            break
        yield line.decode("utf-8", errors="ignore")

    return_code = await process.wait()
    if return_code == 0:
        yield "\n安装完成。\n"
    else:
        yield f"\n安装失败，退出码：{return_code}\n"


def _normalize_local_system_mode(mode: Optional[str]) -> str:
    return "operate" if str(mode or "").strip().lower() == "operate" else "auto"


def _classify_local_command_risk(command: str) -> str:
    normalized = (command or "").strip().lower()
    if not normalized:
        return "unknown"

    blocked_patterns = [
        r"\bremove-item\b", r"\bdel\b", r"\berase\b", r"\brd\b",
        r"\bformat(?:\.com)?\s+(?:[a-z]:|/fs:)",
        r"\bshutdown\b", r"\brestart-computer\b", r"\bstop-process\b", r"\btaskkill\b",
        r"\bset-executionpolicy\b", r"\binvoke-webrequest\b", r"\binvoke-restmethod\b",
        r"\bcurl\b", r"\bwget\b", r"\bstart-process\b", r"\bcmd(\.exe)?\b",
        r"\bpowershell\s+-encodedcommand\b", r"\bgit\s+reset\b", r"\bgit\s+clean\b",
        r"\bscp\b", r"\bssh\b", r"\bnet\s+user\b", r"\breg\s+add\b", r"\breg\s+delete\b",
    ]
    for pattern in blocked_patterns:
        if re.search(pattern, normalized):
            return "dangerous"

    safe_starters = [
        "get-childitem", "get-item", "get-location", "test-path", "get-command",
        "where.exe", "python ", "python.exe ", "node ", "node.exe ", "npm.cmd ", "npm ",
        "$env:", "[environment]::", "dir ", "resolve-path", "get-content",
        "get-netipconfiguration", "get-netadapter", "test-netconnection", "ping ",
        "get-pnpdevice", "get-printer", "get-service", "get-ciminstance", "write-output",
        "select-string", "arp ", "get-smbshare",
        "get-smbmapping", "get-wmiobject", "gwmi ", "ipconfig", "nslookup",
        "net view", "git status", "git diff", "git log", "git show",
    ]
    if any(normalized.startswith(prefix) for prefix in safe_starters):
        return "safe"

    mutation_starters = [
        "copy-item", "move-item", "new-item", "rename-item", "set-content",
        "add-content", "ni ", "mkdir ", "md ", "copy ", "move ", "robocopy ",
        "net use ", "git checkout ", "git switch ",
    ]
    mutation_patterns = [
        r"\badd-printer\b",
        r"\badd-printerport\b",
    ]
    if any(normalized.startswith(prefix) for prefix in mutation_starters) or any(re.search(pattern, normalized) for pattern in mutation_patterns):
        return "mutation"

    return "unknown"


def _is_safe_local_command(command: str, local_system_mode: Optional[str] = "auto") -> bool:
    risk = _classify_local_command_risk(command)
    mode = _normalize_local_system_mode(local_system_mode)
    if risk in {"dangerous", "unknown"}:
        return False
    if mode == "operate":
        return risk in {"safe", "mutation"}
    return risk == "safe"


def _default_local_operation_plan(user_text: str) -> dict | None:
    text = (user_text or "").strip()
    lowered = text.lower()
    project_root = _get_project_root()
    escaped_root = project_root.replace("'", "''")

    package_check = _extract_package_check_target(text)
    if package_check:
        package_name, package_type = package_check
        if package_type == "node":
            return {
                "should_execute": True,
                "summary": f"检查本机是否已安装 Node 包 {package_name}",
                "command": f"npm.cmd list -g {package_name} --depth=0",
                "cwd": project_root,
                "action_type": "check_environment",
            }
        return {
            "should_execute": True,
            "summary": f"检查本机 Python 环境是否已安装 {package_name}",
            "command": f"python -m pip show {package_name}",
            "cwd": project_root,
            "action_type": "check_environment",
        }

    if any(keyword in lowered for keyword in ["python版本", "python 版本", "python version"]):
        return {
            "should_execute": True,
            "summary": "检查本机 Python 版本",
            "command": "python --version",
            "cwd": project_root,
            "action_type": "check_environment",
        }
    if any(keyword in lowered for keyword in ["node版本", "node 版本", "node version"]):
        return {
            "should_execute": True,
            "summary": "检查本机 Node.js 版本",
            "command": "node --version",
            "cwd": project_root,
            "action_type": "check_environment",
        }
    if any(keyword in lowered for keyword in ["npm版本", "npm 版本", "npm version"]):
        return {
            "should_execute": True,
            "summary": "检查本机 npm 版本",
            "command": "npm.cmd --version",
            "cwd": project_root,
            "action_type": "check_environment",
        }
    if "系统环境" in lowered or ("检查" in lowered and "环境" in lowered):
        return {
            "should_execute": True,
            "summary": "检查本机 Python、Node、npm 等环境",
            "command": "Get-Command python,node,npm -ErrorAction SilentlyContinue | Select-Object Name,Source | Format-Table -AutoSize | Out-String -Width 300",
            "cwd": project_root,
            "action_type": "check_environment",
        }

    scanner_or_network_keywords = [
        "扫描仪", "扫描设置", "扫描配置", "网络扫描", "共享扫描", "扫描服务",
        "scanner", "scan", "twain", "wia", "局域网", "网络共享", "共享打印",
        "打印机", "printer", "网卡", "ip", "ip地址", "连通性", "网络设置",
    ]
    ip_match = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text)
    if any(keyword in lowered for keyword in scanner_or_network_keywords):
        target_ip = ip_match.group(0) if ip_match else ""
        escaped_ip = target_ip.replace("'", "''")
        scanner_operation_keywords = [
            "加入", "添加", "接入", "连接", "安装", "配置", "调用", "使用", "启用",
            "add", "connect", "install", "configure", "setup", "use",
        ]
        device_pattern = "scan|scanner|twain|wia|canon|hp|epson|brother|xerox|ricoh|pantum|fuji|fujitsu|apeos"
        if target_ip and any(keyword in lowered for keyword in scanner_operation_keywords):
            operation_commands = [
                f"$targetIp = '{escaped_ip}'",
                f"$devicePattern = '{device_pattern}'",
                "Write-Output '=== 操作目标 ==='",
                "Write-Output ('目标网络设备: ' + $targetIp)",
                "$existingPrinters = @(Get-Printer -ErrorAction SilentlyContinue | Where-Object { $_.PortName -eq $targetIp -or $_.PortName -eq ('IP_' + $targetIp) -or $_.Name -match $devicePattern })",
                "$driver = Get-PrinterDriver -ErrorAction SilentlyContinue | Where-Object { $_.Name -match $devicePattern } | Select-Object -First 1",
                "if ($existingPrinters.Count -gt 0) { Write-Output '=== 操作结论 ==='; Write-Output ('已检测到本机已有可用设备: ' + $existingPrinters[0].Name) } elseif ($driver) { $portName = 'IP_' + $targetIp; if (-not (Get-PrinterPort -Name $portName -ErrorAction SilentlyContinue)) { Add-PrinterPort -Name $portName -PrinterHostAddress $targetIp | Out-Null }; $printerName = 'WorkSurface Network Scanner ' + $targetIp; if (-not (Get-Printer -Name $printerName -ErrorAction SilentlyContinue)) { Add-Printer -Name $printerName -PortName $portName -DriverName $driver.Name | Out-Null }; Write-Output '=== 操作结论 ==='; Write-Output ('已为本机创建网络设备入口: ' + $printerName + '，驱动: ' + $driver.Name) } else { Write-Output '=== 操作结论 ==='; Write-Output '未找到可复用的本机打印驱动，无法自动完成添加。请先安装对应厂商驱动后再试。' }",
                f"Write-Output '=== 目标地址连通性 ==='; Test-NetConnection -ComputerName {escaped_ip} -InformationLevel Detailed | Select-Object ComputerName,RemoteAddress,PingSucceeded,TcpTestSucceeded | Format-List | Out-String -Width 240",
                "Write-Output '=== WIA 服务状态 ==='; Get-Service stisvc -ErrorAction SilentlyContinue | Select-Object Status,StartType,DisplayName | Format-Table -AutoSize | Out-String -Width 240",
            ]
            return {
                "should_execute": True,
                "summary": f"确保本机可使用网络扫描仪 {target_ip}",
                "command": "; ".join(operation_commands) + ";",
                "cwd": project_root,
                "action_type": "ensure_network_scanner",
            }
        diagnostic_commands = [
            "Write-Output '=== 本机网络配置 ==='; Get-NetIPConfiguration | Select-Object -First 4 InterfaceAlias,@{Name='IPv4';Expression={($_.IPv4Address | Select-Object -First 1).IPAddress}},@{Name='Gateway';Expression={($_.IPv4DefaultGateway | Select-Object -First 1).NextHop}} | Format-Table -AutoSize | Out-String -Width 240",
            "Write-Output '=== WIA 服务状态 ==='; Get-Service stisvc -ErrorAction SilentlyContinue | Select-Object Status,StartType,DisplayName | Format-Table -AutoSize | Out-String -Width 240",
            f"Write-Output '=== 扫描相关设备 ==='; Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue | Where-Object Name -match '{device_pattern}' | Select-Object Status,PNPClass,Name | Format-Table -AutoSize | Out-String -Width 240",
            f"Write-Output '=== 打印机/共享信息 ==='; Get-Printer -ErrorAction SilentlyContinue | Where-Object Name -match '{device_pattern}' | Select-Object Name,PortName,DriverName,Shared | Format-Table -AutoSize | Out-String -Width 240",
        ]
        summary = "检查本机扫描/网络共享相关设置"
        if target_ip:
            diagnostic_commands.insert(
                1,
                f"Write-Output '=== 目标地址连通性 ==='; Test-NetConnection -ComputerName {escaped_ip} -InformationLevel Detailed | Select-Object ComputerName,RemoteAddress,PingSucceeded,TcpTestSucceeded | Format-List | Out-String -Width 240"
            )
            summary = f"检查本机扫描/网络共享设置，并测试与 {target_ip} 的连通性"
        command = "; ".join(diagnostic_commands) + ";"
        return {
            "should_execute": True,
            "summary": summary,
            "command": command,
            "cwd": project_root,
            "action_type": "check_network_scanner",
        }

    search_match = re.search(r"(?:查找|搜索)(?:本机)?(?:里|中)?(?:的)?(.+?)(?:文件|文件夹|目录)?$", text)
    if search_match:
        keyword = search_match.group(1).strip().strip("“”\"'` ")
        keyword = re.sub(r"^(叫|名为|名称是)", "", keyword).strip()
        if keyword:
            safe_keyword = keyword.replace("'", "''")
            command = (
                f"Get-ChildItem -Path '{escaped_root}' -Recurse -Force -ErrorAction SilentlyContinue | "
                f"Where-Object {{ $_.Name -like '*{safe_keyword}*' }} | "
                "Select-Object -First 50 FullName,Length,LastWriteTime | Format-Table -AutoSize | Out-String -Width 300"
            )
            return {
                "should_execute": True,
                "summary": f"在项目目录中查找包含“{keyword}”的文件或目录",
                "command": command,
                "cwd": project_root,
                "action_type": "find_file",
            }

    return None


def _should_force_safe_local_fallback(plan: dict | None) -> bool:
    action_type = str((plan or {}).get("action_type") or "").strip().lower()
    return action_type in {"check_network_scanner", "check_network", "ensure_network_scanner"}


async def _plan_local_system_command(
    user_text: str,
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    top_p: Optional[float] = None,
    local_system_mode: Optional[str] = "auto",
) -> tuple[dict | None, list[str]]:
    fallback = _default_local_operation_plan(user_text)
    logs: list[str] = []
    vllm_url = vllm_url or VLLM_URL
    project_root = _get_project_root()
    normalized_mode = _normalize_local_system_mode(local_system_mode)

    if _should_force_safe_local_fallback(fallback):
        logs.append("已命中内置安全网络/扫描诊断方案，跳过模型规划。")
        return fallback, logs

    mode_prompt = (
        "当前会话权限模式为 operate。你可以规划更广的本机操作，包括只读检查、创建目录、复制/移动/重命名文件、写入明确目标文件。"
        if normalized_mode == "operate"
        else "当前会话权限模式为 auto。你只能规划低风险、只读或诊断类本机命令。"
    )

    planner_prompt = f"""你是 Windows PowerShell 5 命令规划助手。请根据用户需求生成一个安全、可直接执行的 PowerShell 命令 JSON。

要求：
1. 只处理与本机文件/目录/系统环境/网络诊断有关的操作。
2. 允许的操作：查找文件、列出目录、复制文件、移动文件、创建目录、重命名文件、写入明确目标文件、检查系统环境、检查命令版本、检查网络配置、测试指定 IP 的连通性、检查扫描仪/打印机/WIA/TWAIN 相关状态。
3. 严禁生成删除、格式化磁盘、杀进程、修改注册表、下载远程脚本、启动服务、交互式命令。
4. 必须使用 Windows PowerShell 5 兼容语法。
5. 如果用户没指定路径，默认在项目根目录 `{project_root}` 下操作。
6. 只输出 JSON，不要输出解释文字。
7. {mode_prompt}

JSON 格式：
{{
  "should_execute": true,
  "summary": "一句话描述",
  "action_type": "find_file|copy_file|move_file|organize_files|check_environment|list_directory|create_directory|check_network|check_network_scanner|ensure_network_scanner",
  "cwd": "命令执行目录，必须是绝对路径",
  "command": "PowerShell 命令字符串",
  "reason": "为什么这么做"
}}

如果无法安全执行，输出：
{{
  "should_execute": false,
  "summary": "无法安全执行的原因",
  "action_type": "unsupported",
  "cwd": "{project_root}",
  "command": "",
  "reason": "原因"
}}
"""

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": (model or "").strip() or DEFAULT_MODEL_ID,
                    "messages": [
                        {"role": "system", "content": planner_prompt},
                        {"role": "user", "content": user_text},
                    ],
                    "temperature": 0.1,
                    "top_p": top_p,
                    "max_tokens": 500,
                },
                reasoning_depth,
            )
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json=request_payload,
            )
        if response.status_code == 200:
            result = response.json()
            message = result.get("choices", [{}])[0].get("message", {})
            content = (message.get("content", "") or "").strip()
            parsed = _extract_json_object(content)
            if parsed:
                if not parsed.get("should_execute", False) and fallback:
                    logs.append("模型判定不可直接执行，已回退到内置安全诊断方案。")
                    return fallback, logs
                logs.append(f"已生成本机操作计划：{parsed.get('summary', '')}".strip())
                return parsed, logs
            logs.append("本机操作计划解析失败，改用内置规则兜底。")
        else:
            logs.append(f"命令规划模型响应异常：HTTP {response.status_code}")
    except Exception as e:
        logs.append(f"命令规划失败，改用内置规则兜底：{type(e).__name__}")

    return fallback, logs


async def _stream_powershell_command(command: str, *, cwd: str) -> AsyncGenerator[str, None]:
    import locale
    import os

    workdir = cwd if cwd and os.path.isabs(cwd) else _get_project_root()
    _decode_candidates: list[str] = []
    for _encoding in [locale.getpreferredencoding(False), "utf-8", "gb18030", "gbk"]:
        if _encoding and _encoding not in _decode_candidates:
            _decode_candidates.append(_encoding)
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command,
            cwd=workdir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        # #region debug-point A:spawned
        import json as _dbg_json, urllib.request as _dbg_urlreq; _dbg_urlreq.urlopen(_dbg_urlreq.Request("http://127.0.0.1:7777/event", data=_dbg_json.dumps({"sessionId":"smart-chat-no-response","runId":"pre-fix","hypothesisId":"A","location":"backend/main.py:2067","msg":"[DEBUG] powershell process spawned","data":{"cwd":workdir,"pid":process.pid,"commandPreview":str(command or "")[:200]},"ts":int(__import__('time').time()*1000)}).encode(), headers={"Content-Type":"application/json"}), timeout=2).read()
        # #endregion
    except Exception as e:
        # #region debug-point A:spawn-failed
        import json as _dbg_json, urllib.request as _dbg_urlreq; _dbg_urlreq.urlopen(_dbg_urlreq.Request("http://127.0.0.1:7777/event", data=_dbg_json.dumps({"sessionId":"smart-chat-no-response","runId":"pre-fix","hypothesisId":"A","location":"backend/main.py:2077","msg":"[DEBUG] powershell spawn failed","data":{"errorType":type(e).__name__,"error":str(e)},"ts":int(__import__('time').time()*1000)}).encode(), headers={"Content-Type":"application/json"}), timeout=2).read()
        # #endregion
        yield f"启动本机命令失败：{type(e).__name__}: {e}\n"
        return

    assert process.stdout is not None
    _dbg_line_count = 0
    while True:
        line = await process.stdout.readline()
        if not line:
            break
        decoded_line = None
        for _encoding in _decode_candidates:
            try:
                decoded_line = line.decode(_encoding)
                break
            except UnicodeDecodeError:
                continue
        if decoded_line is None:
            decoded_line = line.decode("utf-8", errors="ignore")
        _dbg_line_count += 1
        if _dbg_line_count <= 3:
            # #region debug-point A:stdout-lines
            import json as _dbg_json, urllib.request as _dbg_urlreq; _dbg_urlreq.urlopen(_dbg_urlreq.Request("http://127.0.0.1:7777/event", data=_dbg_json.dumps({"sessionId":"smart-chat-no-response","runId":"pre-fix","hypothesisId":"A","location":"backend/main.py:2082","msg":"[DEBUG] powershell stdout line received","data":{"lineIndex":_dbg_line_count,"linePreview":decoded_line[:180]},"ts":int(__import__('time').time()*1000)}).encode(), headers={"Content-Type":"application/json"}), timeout=2).read()
            # #endregion
        yield decoded_line

    return_code = await process.wait()
    # #region debug-point A:process-exit
    import json as _dbg_json, urllib.request as _dbg_urlreq; _dbg_urlreq.urlopen(_dbg_urlreq.Request("http://127.0.0.1:7777/event", data=_dbg_json.dumps({"sessionId":"smart-chat-no-response","runId":"pre-fix","hypothesisId":"A","location":"backend/main.py:2088","msg":"[DEBUG] powershell process exited","data":{"returnCode":return_code,"lineCount":_dbg_line_count},"ts":int(__import__('time').time()*1000)}).encode(), headers={"Content-Type":"application/json"}), timeout=2).read()
    # #endregion
    if return_code == 0:
        yield "\n本机操作执行完成。\n"
    else:
        yield f"\n本机操作执行失败，退出码：{return_code}\n"


def _find_soffice_executable_path() -> str | None:
    import os
    import shutil

    env_path = os.environ.get("LIBREOFFICE_SOFFICE_PATH", "").strip()
    if env_path and os.path.exists(env_path):
        return env_path

    which_path = shutil.which("soffice") or shutil.which("soffice.exe")
    if which_path:
        return which_path

    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None


def _convert_xls_to_xlsx_path(src_path: str, *, uploads_dir: str, out_basename: str) -> str | None:
    import os
    import subprocess

    dest_path = os.path.join(uploads_dir, f"{out_basename}.xlsx")

    try:
        import win32com.client  # type: ignore

        excel = None
        wb = None
        try:
            excel = win32com.client.DispatchEx("Excel.Application")
            excel.Visible = False
            excel.DisplayAlerts = False
            wb = excel.Workbooks.Open(src_path, ReadOnly=True)
            wb.SaveAs(dest_path, FileFormat=51)
            return dest_path if os.path.exists(dest_path) else None
        finally:
            try:
                if wb is not None:
                    wb.Close(False)
            except Exception:
                pass
            try:
                if excel is not None:
                    excel.Quit()
            except Exception:
                pass
    except Exception:
        pass

    try:
        soffice = _find_soffice_executable_path()
        if not soffice:
            return None

        profile_dir = os.path.join(uploads_dir, f"lo_profile_{out_basename}")
        try:
            os.makedirs(profile_dir, exist_ok=True)
        except Exception:
            profile_dir = ""

        profile_uri = ""
        if profile_dir:
            profile_uri = "file:///" + profile_dir.replace("\\", "/")

        result = subprocess.run(
            [
                soffice,
                "--headless",
                "--nologo",
                "--nolockcheck",
                "--nodefault",
                "--nofirststartwizard",
                *(["-env:UserInstallation=" + profile_uri] if profile_uri else []),
                "--convert-to",
                "xlsx",
                "--outdir",
                uploads_dir,
                src_path,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=90,
            check=False,
        )
        if result.returncode == 0 and os.path.exists(dest_path):
            return dest_path
    except Exception:
        pass

    return None


def _extract_pdf_text(path: str) -> str:
    try:
        from pypdf import PdfReader
    except Exception:
        return ""

    try:
        reader = PdfReader(path)
    except Exception:
        return ""

    texts: list[str] = []
    try:
        pages = reader.pages or []
        for page in pages[:20]:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            text = re.sub(r"\s+\n", "\n", text).strip()
            if text:
                texts.append(text)
    except Exception:
        return ""

    joined = "\n\n".join(texts)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return joined[:12000]


def _render_pdf_pages_to_image_parts(path: str, *, max_pages: int = 3, max_total_bytes: int = 8 * 1024 * 1024) -> list[dict]:
    try:
        import fitz  # PyMuPDF
    except Exception:
        return []

    import base64

    try:
        doc = fitz.open(path)
    except Exception:
        return []

    parts: list[dict] = []
    total = 0
    try:
        page_count = int(getattr(doc, "page_count", 0) or 0)
        for page_index in range(min(max_pages, page_count)):
            try:
                page = doc.load_page(page_index)
                pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                png_bytes = pix.tobytes("png")
            except Exception:
                continue

            if not png_bytes:
                continue
            if total + len(png_bytes) > max_total_bytes:
                break
            total += len(png_bytes)

            b64 = base64.b64encode(png_bytes).decode("ascii")
            parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    finally:
        try:
            doc.close()
        except Exception:
            pass

    return parts


async def _extract_pdf_via_vision(
    path: str,
    filename: str,
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
) -> str:
    pdf_image_parts = _render_pdf_pages_to_image_parts(path, max_pages=5)
    if not pdf_image_parts:
        return ""

    vllm_url = vllm_url or VLLM_URL
    user_content: list[dict] = [
        {
            "type": "text",
            "text": (
                f"请逐页识别附件《{filename}》中的可见内容。"
                "\n要求："
                "\n1. 只识别页面中真实可见的文字、数字、金额和字段名，不要猜测。"
                "\n2. 如果是票据、发票、订单、收据，重点提取：实付金额、应付金额、价税合计、合计、总计、支付金额、日期、单位名称。"
                "\n3. 不要把单价、数量、原价、优惠前金额、小计自动当成最终金额。"
                "\n4. 按页输出，每页先写页码，再列出识别到的关键字段。"
                "\n5. 如果看不清，请明确写“不清晰”，不要编造。"
            )
        }
    ]
    for page_no, image_part in enumerate(pdf_image_parts, start=1):
        user_content.append({"type": "text", "text": f"第 {page_no} 页："})
        user_content.append(image_part)

    resolved_model = await resolve_model_id_async(model, vllm_url)

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json={
                    "model": resolved_model,
                    "messages": [{"role": "user", "content": user_content}],
                    "temperature": 0.1,
                    "max_tokens": 2000,
                },
            )
        if response.status_code != 200:
            return ""
        result = response.json()
        message = result.get("choices", [{}])[0].get("message", {})
        text = (message.get("content", "") or message.get("reasoning_content", "") or "").strip()
        return text
    except Exception:
        return ""


async def _extract_image_via_vision(
    path: str,
    filename: str,
    content_type: str,
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
) -> str:
    mime_type = content_type or _mime_type_from_filename(filename)
    data_url = _file_to_data_url(path, mime_type)
    vllm_url = vllm_url or VLLM_URL
    user_content: list[dict] = [
        {
            "type": "text",
            "text": (
                f"请识别图片《{filename}》中的真实可见内容。"
                "\n要求："
                "\n1. 只提取图片里能直接看到的文字、数字、表格字段、版式要点和关键信息，不要猜测。"
                "\n2. 如果是截图、海报、扫描件、证件、表格或流程图，请尽量按结构化方式输出。"
                "\n3. 如果内容模糊或不可辨认，请明确写“不清晰”。"
            )
        },
        {"type": "image_url", "image_url": {"url": data_url}},
    ]

    resolved_model = await resolve_model_id_async(model, vllm_url)

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json={
                    "model": resolved_model,
                    "messages": [{"role": "user", "content": user_content}],
                    "temperature": 0.1,
                    "max_tokens": 1800,
                },
            )
        if response.status_code != 200:
            return ""
        result = response.json()
        message = result.get("choices", [{}])[0].get("message", {})
        return (message.get("content", "") or message.get("reasoning_content", "") or "").strip()
    except Exception:
        return ""


def _render_video_frames_to_image_parts(path: str, *, max_frames: int = 6, max_total_bytes: int = 8 * 1024 * 1024) -> list[dict]:
    import shutil
    from uuid import uuid4

    ffmpeg = shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")
    if not ffmpeg:
        return []

    temp_dir = os.path.join(_get_uploads_dir(), f"video_frames_{uuid4().hex[:10]}")
    try:
        os.makedirs(temp_dir, exist_ok=True)
    except Exception:
        return []

    output_pattern = os.path.join(temp_dir, "frame_%02d.png")

    try:
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                path,
                "-vf",
                "fps=0.5",
                "-frames:v",
                str(max_frames),
                output_pattern,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )
    except Exception:
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass
        return []

    parts: list[dict] = []
    total = 0
    try:
        frame_files = sorted([p for p in os.listdir(temp_dir) if p.lower().endswith(".png")])
        for name in frame_files[:max_frames]:
            frame_path = os.path.join(temp_dir, name)
            try:
                with open(frame_path, "rb") as f:
                    data = f.read()
            except Exception:
                continue
            if not data:
                continue
            if total + len(data) > max_total_bytes:
                break
            total += len(data)
            parts.append({"type": "image_url", "image_url": {"url": _bytes_to_data_url(data, "image/png")}})
    finally:
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass

    return parts


async def _extract_video_via_vision(
    path: str,
    filename: str,
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
) -> str:
    frames = _render_video_frames_to_image_parts(path, max_frames=6)
    if not frames:
        return ""

    vllm_url = vllm_url or VLLM_URL
    user_content: list[dict] = [
        {
            "type": "text",
            "text": (
                f"以下是视频《{filename}》的若干关键帧。"
                "\n请基于这些关键帧："
                "\n1. 总结视频主要内容与场景变化；"
                "\n2. 若关键帧包含字幕/文案/表格，请提取可见文字；"
                "\n3. 不要臆测关键帧外的内容，不确定就说明不确定。"
            )
        }
    ]
    for idx, frame_part in enumerate(frames, start=1):
        user_content.append({"type": "text", "text": f"关键帧 {idx}："})
        user_content.append(frame_part)

    resolved_model = await resolve_model_id_async(model, vllm_url)

    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json={
                    "model": resolved_model,
                    "messages": [{"role": "user", "content": user_content}],
                    "temperature": 0.1,
                    "max_tokens": 2200,
                },
            )
        if response.status_code != 200:
            return ""
        result = response.json()
        message = result.get("choices", [{}])[0].get("message", {})
        return (message.get("content", "") or message.get("reasoning_content", "") or "").strip()
    except Exception:
        return ""


def _file_to_data_url(path: str, mime_type: str) -> str:
    import base64

    with open(path, "rb") as f:
        data = f.read()
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _find_uploaded_file_path(attachment_id: str) -> str | None:
    import os

    uploads_dir = _get_uploads_dir()
    prefix = f"{attachment_id}__"
    for name in os.listdir(uploads_dir):
        if name.startswith(prefix):
            return os.path.join(uploads_dir, name)
    return None


def _format_chat_file_marker(attachment: dict) -> str:
    return "[[FILE]]" + json.dumps(attachment, ensure_ascii=False)


async def _extract_document_upload_text(
    path: str,
    filename: str,
    content_type: str,
    vllm_url: Optional[str],
    model: Optional[str] = None,
) -> str:
    ext = _get_extension(filename)
    lowered_content_type = (content_type or "").lower()
    uploads_dir = os.path.dirname(path) or _get_uploads_dir()

    if lowered_content_type.startswith("image/") or ext in IMAGE_EXTENSIONS:
        return await _extract_image_via_vision(path, filename, content_type, vllm_url, model=model)

    if ext == ".pdf":
        return await _extract_pdf_via_vision(path, filename, vllm_url, model=model) or _extract_pdf_text(path)

    if ext == ".docx":
        doc_text, _ = _extract_docx_text_and_images(path)
        return doc_text or _extract_office_text(path)

    if ext == ".pptx":
        ppt_text, _ = _extract_pptx_text_and_images(path)
        return ppt_text or _extract_office_text(path)

    if ext == ".xlsx":
        return _extract_xlsx_text(path) or _extract_office_text(path)

    if ext == ".xls":
        converted = _convert_xls_to_xlsx_path(
            path,
            uploads_dir=uploads_dir,
            out_basename=os.path.splitext(os.path.basename(path))[0],
        )
        if converted:
            return _extract_xlsx_text(converted) or _extract_office_text(converted)
        return ""

    if ext == ".doc":
        converted = _convert_with_soffice(path, target_ext="docx", uploads_dir=uploads_dir)
        if converted:
            doc_text, _ = _extract_docx_text_and_images(converted)
            return doc_text or _extract_office_text(converted)
        return ""

    if ext == ".ppt":
        converted = _convert_with_soffice(path, target_ext="pptx", uploads_dir=uploads_dir)
        if converted:
            ppt_text, _ = _extract_pptx_text_and_images(converted)
            return ppt_text or _extract_office_text(converted)
        return ""

    if lowered_content_type.startswith("text/") or ext in TEXT_LIKE_EXTENSIONS:
        return _extract_txt_text(path)

    return ""


async def _collect_uploaded_file_sections(
    files: list[UploadFile] | None,
    vllm_url: Optional[str],
    model: Optional[str] = None,
) -> list[str]:
    import shutil
    from uuid import uuid4

    if not files:
        return []

    sections: list[str] = []
    for index, upload in enumerate(files, start=1):
        original_name = _safe_filename(upload.filename or f"file-{index}")
        content_type = upload.content_type or ""

        if _is_excluded_media_upload(original_name, content_type):
            raise HTTPException(status_code=400, detail=f"暂不支持音频或视频文件：{original_name}")

        if not _is_supported_document_upload(original_name, content_type):
            raise HTTPException(status_code=400, detail=f"暂不支持该文件格式：{original_name}")

        data = await upload.read()
        if not data:
            continue
        if len(data) > 30 * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"文件过大（最大 30MB）：{original_name}")

        temp_dir = os.path.join(_get_uploads_dir(), f"doc_extract_{uuid4().hex[:12]}")
        os.makedirs(temp_dir, exist_ok=True)
        temp_path = os.path.join(temp_dir, original_name)

        try:
            with open(temp_path, "wb") as f:
                f.write(data)
            extracted = await _extract_document_upload_text(
                temp_path,
                original_name,
                content_type,
                vllm_url,
                model=model,
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        if extracted and extracted.strip():
            sections.append(f"[文件{index}]《{original_name}》\n{extracted.strip()}")
        else:
            sections.append(f"[文件{index}]《{original_name}》\n[未提取到可识别文本内容，请结合文件标题与任务要求谨慎处理]")

    return sections


async def _compose_prompt_with_uploaded_files(
    base_prompt: str,
    files: list[UploadFile] | None,
    vllm_url: Optional[str],
    model: Optional[str] = None,
) -> str:
    prompt = (base_prompt or "").strip()
    sections = await _collect_uploaded_file_sections(files, vllm_url, model=model)
    if sections:
        attachment_text = "\n\n--- 文件分隔符 ---\n\n".join(sections)
        if prompt:
            prompt += f"\n\n=== 参考文件内容 ===\n{attachment_text}"
        else:
            prompt = f"=== 参考文件内容 ===\n{attachment_text}"
    return prompt.strip()


# ─── FastAPI 应用 ──────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时检查 vLLM 是否可用"""
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(f"{VLLM_URL}/models")
            if resp.status_code != 200:
                print("[WARN] vLLM 响应异常，请检查服务状态")
        except Exception as e:
            print(f"[ERROR] 无法连接 vLLM ({VLLM_URL}): {e}")
    yield

app = FastAPI(title="WorkSurface API", version="1.0.0", lifespan=lifespan)

uploads_dir = _get_uploads_dir()
app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")
generated_media_dir = get_generated_media_dir()
app.mount("/generated-media", StaticFiles(directory=generated_media_dir), name="generated-media")
app.mount("/report-studio-workspaces", StaticFiles(directory=REPORT_STUDIO.get_workspaces_root_dir()), name="report-studio-workspaces")
app.mount("/report-studio-galleries", StaticFiles(directory=REPORT_STUDIO.get_galleries_root_dir()), name="report-studio-galleries")

# CORS — 允许 Next.js 前端访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 允许所有来源(开发环境)
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 手动添加 CORS 头的中间件（确保响应包含 CORS 头）
@app.middleware("http")
async def add_cors_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "*"
    return response


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "WorkSurfaceBackend",
        "vllm_url": VLLM_URL,
        "selected_model": VLLM_MODEL or DEFAULT_MODEL_ID,
    }


@app.post("/settings/update")
async def update_backend_settings(payload: dict):
    """前端保存设置后，同步更新后端模块级变量（热更新）"""
    global VLLM_URL, VLLM_MODEL
    updated = []
    vllm_url = _sanitize_vllm_url(
        payload.get("vllmUrl")
        or payload.get("vllm_url")
        or payload.get("lmStudioUrl")
        or ""
    )
    if vllm_url:
        VLLM_URL = vllm_url
        os.environ["VLLM_URL"] = VLLM_URL
        updated.append("vllm_url")
    selected_model = str(payload.get("selectedModel") or payload.get("selected_model") or "").strip()
    if selected_model:
        VLLM_MODEL = selected_model
        os.environ["VLLM_MODEL"] = VLLM_MODEL
        updated.append("selected_model")
    return {
        "success": True,
        "updated": updated,
        "vllm_url": VLLM_URL,
        "selected_model": VLLM_MODEL or DEFAULT_MODEL_ID,
    }


@app.get("/vllm/models")
async def get_vllm_models(vllm_url: Optional[str] = Query(None)):
    async with httpx.AsyncClient(timeout=20.0) as client:
        tried_urls = build_vllm_models_url_candidates(vllm_url)
        response = None
        last_error: Exception | None = None
        for models_url in tried_urls:
            try:
                candidate_response = await client.get(models_url)
            except Exception as exc:
                last_error = exc
                continue
            if candidate_response.status_code == 200:
                response = candidate_response
                break
            last_error = RuntimeError(f"{models_url} -> HTTP {candidate_response.status_code}")

    if response is None:
        if last_error is not None and not isinstance(last_error, RuntimeError):
            raise HTTPException(status_code=502, detail=f"无法连接模型服务: {last_error}") from last_error
        raise HTTPException(
            status_code=502,
            detail=f"模型列表读取失败，已尝试: {' | '.join(tried_urls)}",
        )

    if response.status_code != 200:
        detail = response.text.strip() or f"HTTP {response.status_code}"
        raise HTTPException(status_code=502, detail=f"模型列表读取失败：{detail}")

    try:
        payload = response.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"模型列表响应解析失败：{exc}") from exc

    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return payload

    raise HTTPException(status_code=502, detail="模型服务返回格式异常，缺少 data 数组")


# 添加 OPTIONS 路由支持（用于 CORS 预检请求）
@app.options("/{path:path}")
async def options_handler(path: str):
    """处理 CORS 预检请求"""
    return {"message": "OK"}


register_chat_routes(
    app,
    ChatRouteDeps(
        resolve_model_id_async=resolve_model_id_async,
        find_pending_install_context=_find_pending_install_context,
        resolve_effective_chat_attachments=_resolve_effective_chat_attachments,
        classify_chat_intent=_classify_chat_intent,
        install_python_packages=_install_python_packages,
        verify_installed_packages=_verify_installed_packages,
        plan_local_system_command=_plan_local_system_command,
        is_safe_local_command=_is_safe_local_command,
        get_project_root=_get_project_root,
        stream_powershell_command=_stream_powershell_command,
        extract_install_target=_extract_install_target,
        plan_install_command=_plan_install_command,
        stream_exec_command=_stream_exec_command,
        collect_missing_components_for_request=_collect_missing_components_for_request,
        prepare_chat_messages_with_attachments=_prepare_chat_messages_with_attachments,
        detect_chat_export_format=_detect_chat_export_format,
        generate_chat_export_artifact=_generate_chat_export_artifact,
        format_chat_file_marker=_format_chat_file_marker,
        stream_chat=stream_chat,
    ),
)


register_report_organize_routes(
    app,
    ReportOrganizeRouteDeps(
        resolve_model_id_async=resolve_model_id_async,
        stream_report=stream_report,
        analyze_and_organize_files=analyze_and_organize_files,
    ),
)


register_document_ppt_routes(
    app,
    DocumentPptRouteDeps(
        resolve_model_id_async=resolve_model_id_async,
        stream_document=stream_document,
        stream_ppt_plan=stream_ppt_plan,
        stream_ppt_json_from_plan=stream_ppt_json_from_plan,
        compose_prompt_with_uploaded_files=_compose_prompt_with_uploaded_files,
        resolve_ppt_plan_context=_resolve_ppt_plan_context,
        ppt_code_exporter_cls=PPTCodeExporter,
    ),
)


register_export_routes(
    app,
    ExportRouteDeps(
        export_generator_cls=ExportGenerator,
        ppt_code_exporter_cls=PPTCodeExporter,
        render_ppt_from_slide_ir=render_ppt_from_slide_ir,
        resolve_ppt_plan_context=_resolve_ppt_plan_context,
    ),
)


register_media_routes(
    app,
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
        list_generated_media_library=list_generated_media_library,
        delete_generated_media_item=delete_generated_media_item,
        stream_media=stream_media,
        recognize_photo_roster=lambda **kwargs: recognize_photo_roster(vllm_url=VLLM_URL, **kwargs),
        export_photo_roster=export_photo_roster,
        list_installed_fonts=list_installed_fonts,
    ),
)


register_report_studio_routes(
    app,
    ReportStudioRouteDeps(
        report_studio=REPORT_STUDIO,
        resolve_model_id_async=resolve_model_id_async,
    ),
)

register_data_report_routes(app, DATA_REPORT)


register_web_attachment_routes(
    app,
    WebAttachmentRouteDeps(
        fetch_webpage_excerpt=fetch_webpage_excerpt,
        get_uploads_dir=_get_uploads_dir,
        safe_filename=_safe_filename,
        guess_kind=_guess_kind,
        extract_docx_text_and_images=_extract_docx_text_and_images,
        extract_office_text=_extract_office_text,
        extract_pptx_text_and_images=_extract_pptx_text_and_images,
        extract_xlsx_text=_extract_xlsx_text,
        extract_txt_text=_extract_txt_text,
        extract_pdf_text=_extract_pdf_text,
    ),
)


register_chat_history_routes(
    app,
    ChatHistoryRouteDeps(
        get_chat_history_dir=_get_chat_history_dir,
    ),
)


register_smart_chat_routes(
    app,
    SmartChatRouteDeps(
        get_uploads_dir=_get_uploads_dir,
        safe_filename=_safe_filename,
        guess_kind=_guess_kind,
        extract_docx_text_and_images=_extract_docx_text_and_images,
        extract_office_text=_extract_office_text,
        extract_pptx_text_and_images=_extract_pptx_text_and_images,
        extract_xlsx_text=_extract_xlsx_text,
        extract_txt_text=_extract_txt_text,
        extract_pdf_text=_extract_pdf_text,
        get_chat_history_dir=_get_chat_history_dir,
        find_uploaded_file_path=_find_uploaded_file_path,
        mime_type_from_filename=_mime_type_from_filename,
        file_to_data_url=_file_to_data_url,
        extract_video_via_vision=_extract_video_via_vision,
        extract_pdf_via_vision=_extract_pdf_via_vision,
        convert_xls_to_xlsx_path=_convert_xls_to_xlsx_path,
        convert_with_soffice=_convert_with_soffice,
    ),
)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=728, reload=True)
