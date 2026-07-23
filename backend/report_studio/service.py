import asyncio
import json
import logging
import os
import re
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator

import httpx
from fastapi import HTTPException, UploadFile

# 导入父目录的 thought 过滤函数
_sys_path_updated = False
if not _sys_path_updated:
    _parent = str(Path(__file__).resolve().parent.parent)
    if _parent not in sys.path:
        sys.path.insert(0, _parent)
    _sys_path_updated = True
from document import (
    DEFAULT_VLLM_URL,
    _resolve_model_id,
    apply_reasoning_depth_settings,
    extract_content_from_chunk,
    flush_think_buffer,
    normalize_max_tokens,
    strip_thinking_output,
    with_no_think_instruction,
)

from .doc_builder import build_report_docx_bytes, finalize_docx_for_wps
from .pdf_chart_extractor import PdfChartExtractor
from .pdf_parser import PdfParser
from .templates import (
    append_missing_results_question_blocks,
    build_analysis_plan_prompt,
    build_prompt,
    build_results_question_context_map,
    dedupe_results_question_blocks,
    enforce_results_data_consistency,
    ensure_results_placeholders,
    extract_results_question_analyses,
    extract_questions_from_text,
    find_results_questions_missing_analysis,
    get_section,
    get_system_prompt,
    load_templates,
    merge_results_question_analyses,
    save_templates,
)
from runtime_paths import ensure_data_dir, get_resource_path
from web_research import build_research_status_event, maybe_augment_prompt_with_web_research


SUPPORTED_DATA_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".xlsx", ".xls"}
SUPPORTED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
logger = logging.getLogger(__name__)

RESULTS_REASONING_PREFIX_PATTERN = re.compile(
    r"^\s*(?:1\.\s+\*\*Analyze User Input(?: & Constraints)?:\*\*|[*-]\s+\*\*Role:\*\*)",
    re.IGNORECASE,
)
RESULTS_REASONING_TAIL_PATTERN = re.compile(
    r"^\s*(?:4\.\s+\*\*Final Review against Constraints:\*\*|\*Self-Correction/Verification during thought\*:|\[Done\]|Output generation\.?|Generate final response\.?)",
    re.IGNORECASE | re.MULTILINE,
)
RESULTS_REASONING_LINE_PATTERNS = [
    re.compile(r"^\s*\d+\.\s+\*\*(?:Analyze User Input|Deconstruct Requirements|Deconstruct the Data|Draft Generation|Draft the Final Response|Final Review against Constraints)", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s+\*\*Check Constraints? ?(?:&|and)? ?Refine:\*\*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*\*(?:Role|Task|Rules|Key Rules|Structure Requirement|Structure for Part III|Data Provided|Output|Overall Summary|Questions?\s*\d+(?:-\d+)?):\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+(?:NO chapter titles|Use Markdown|Formal, professional|Avoid vague summaries|Product/Patient/Question names|Total word count|Must cover all|Data must match exactly|Do not output thinking process|Start with an overall summary|Analyze \*?every single question|Format for each question)", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*(?:No chapter titles|Markdown format|Based strictly on data|Overall summary|Every question analyzed|Format per question|Data accuracy|Tone|Word count):\*.*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*.*Checked\..*$", re.IGNORECASE),
    re.compile(r"^\s*\*\*Overview(?:\s*\(.*\))?:\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*\*Overall Summary \(Draft\):\*\*\s*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*\*(?:Overall Summary|Questions?\s*1-20):\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*Let'?s draft each section carefully\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*Let'?s draft carefully.*$", re.IGNORECASE),
    re.compile(r"^\s*Let'?s draft step-by-step\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*Checked\..*$", re.IGNORECASE),
    re.compile(r"^\s*-\s+Format requirement:.*$", re.IGNORECASE),
    re.compile(r"^\s*-\s+I will .*$", re.IGNORECASE),
    re.compile(r"^\s*I need to write an overview first.*$", re.IGNORECASE),
    re.compile(r"^\s*Then, for each of the \d+ questions.*$", re.IGNORECASE),
    re.compile(r"^\s*I will carefully extract.*$", re.IGNORECASE),
    re.compile(r"^\s*I will expand the analysis.*$", re.IGNORECASE),
    re.compile(r"^\s*1\.\s*`\[.*\]`\s*$", re.IGNORECASE),
    re.compile(r"^\s*`\[\d+.*\]`\s*$", re.IGNORECASE),
    re.compile(r"^\s*`\[.*\]`\s*(?:\(.*\))?\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*\[\s*(?:<=|>=)?\s*\d+.*\]\s*$", re.IGNORECASE),
    re.compile(r"^\s*-\s+Check Q\d+ data:.*$", re.IGNORECASE),
    re.compile(r"^\s*\*\*Question\s+\d+:\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*Data:\*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*Analysis:\*.*$", re.IGNORECASE),
    re.compile(r"^\s*Data:\s*.*$", re.IGNORECASE),
    re.compile(r"^\s*Analysis:\s*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*Format check:\*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*Self-Correction/Verification.*", re.IGNORECASE),
    re.compile(r"^\s*Output generation\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*Generate final response\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*The draft looks solid.*", re.IGNORECASE),
    re.compile(r"^\s*All constraints met\..*", re.IGNORECASE),
    re.compile(r"^\s*One minor check:.*", re.IGNORECASE),
    re.compile(r"^\s*Proceeding\..*", re.IGNORECASE),
    re.compile(r"^\s*Output matches the refined draft\..*", re.IGNORECASE),
    re.compile(r"^\s*\[Done\]\s*$", re.IGNORECASE),
    re.compile(r"^\s*\*\(?(?:Overall Summary|Q\d+)\)?\*\s*$", re.IGNORECASE),
]
RESULTS_DRAFT_GENERATION_PATTERN = re.compile(
    r"^\s*3\.\s+\*\*(?:Draft Generation \(Mental Refinement & Writing\)|Draft the Final Response):\*\*",
    re.IGNORECASE | re.MULTILINE,
)


class ReportStudioService:
    def __init__(self) -> None:
        self._base_dir = ensure_data_dir("report_studio", "workspaces")
        self._gallery_base_dir = ensure_data_dir("report_studio", "galleries")
        (self._gallery_base_dir / "cover").mkdir(parents=True, exist_ok=True)
        (self._gallery_base_dir / "background").mkdir(parents=True, exist_ok=True)
        self._seed_gallery_assets()

    def _seed_gallery_assets(self) -> None:
        resource_gallery_dir = get_resource_path("report_studio", "galleries")
        if not resource_gallery_dir.exists():
            return

        for asset_type in ("cover", "background"):
            destination_dir = self._gallery_base_dir / asset_type
            try:
                existing_files = [
                    item
                    for item in destination_dir.iterdir()
                    if item.is_file() and item.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
                ]
            except Exception:
                existing_files = []
            if existing_files:
                continue

            source_dir = resource_gallery_dir / asset_type
            if not source_dir.exists():
                continue

            try:
                destination_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                continue

            for item in sorted(source_dir.iterdir(), key=lambda p: p.name):
                if not item.is_file() or item.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
                    continue
                target = destination_dir / item.name
                if target.exists():
                    continue
                try:
                    shutil.copy2(item, target)
                except Exception:
                    continue

    def create_workspace(self, report_title: str = "", output_dir: str = "") -> dict[str, Any]:
        workspace_id = uuid.uuid4().hex[:12]
        workspace_dir = self._workspace_dir(workspace_id)
        workspace_dir.mkdir(parents=True, exist_ok=True)
        meta = self._build_workspace_meta(workspace_id, report_title=report_title, output_dir=output_dir)
        self._save_meta(workspace_id, meta)
        return self._decorate_workspace_meta(meta)

    def get_workspace(self, workspace_id: str) -> dict[str, Any]:
        meta = self._load_meta(workspace_id)
        meta = self._rehydrate_workspace_meta(workspace_id, meta)
        return self._decorate_workspace_meta(meta)

    def list_workspaces(self) -> list[dict[str, Any]]:
        workspaces: list[dict[str, Any]] = []
        for child in self._base_dir.iterdir():
            if not child.is_dir():
                continue
            meta_path = child / "meta.json"
            if not meta_path.exists():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            workspaces.append(
                {
                    "id": meta.get("id") or child.name,
                    "report_title": meta.get("report_title") or "调研分析报告",
                    "output_dir": meta.get("output_dir") or "",
                    "updated_at": meta.get("updated_at"),
                    "created_at": meta.get("created_at"),
                    "has_data_file": bool(meta.get("data_file")),
                    "question_count": len(meta.get("question_list") or []),
                    "charts_count": len(meta.get("charts") or []),
                    "section_count": len(meta.get("sections") or {}),
                }
            )
        workspaces.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
        return workspaces

    def delete_workspace(self, workspace_id: str) -> None:
        workspace_dir = self._workspace_dir(workspace_id)
        if not workspace_dir.exists():
            raise HTTPException(status_code=404, detail="报告工作区不存在")
        shutil.rmtree(workspace_dir, ignore_errors=True)

    def get_templates(self) -> list[dict[str, Any]]:
        return load_templates()

    def save_template_sections(self, sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return save_templates(sections)

    async def upload_data_file(self, workspace_id: str, upload_file: UploadFile) -> dict[str, Any]:
        meta = self._load_meta(workspace_id)
        original_output_dir = str(meta.get("output_dir") or "")
        suggested_title = self._suggest_report_title(upload_file.filename or "file")
        target_workspace_id = self._slugify_workspace_id(Path(upload_file.filename or workspace_id).stem or workspace_id)
        target_meta_path = self._meta_path(target_workspace_id)
        if target_workspace_id != workspace_id and target_meta_path.exists():
            existing_meta = self._load_meta(target_workspace_id)
            existing_meta = self._rehydrate_workspace_meta(target_workspace_id, existing_meta)
            decorated = self._decorate_workspace_meta(existing_meta)
            return {
                **decorated,
                "workspace_id": target_workspace_id,
                "reused_existing": True,
                "question_count": len(existing_meta.get("question_list") or []),
                "charts_count": len(existing_meta.get("charts") or []),
                "section_count": len(existing_meta.get("sections") or {}),
            }
        workspace_dir = self._workspace_dir(workspace_id)
        if target_workspace_id != workspace_id:
            candidate_dir = self._workspace_dir(target_workspace_id)
            if not candidate_dir.exists():
                workspace_dir, meta = self._rename_workspace(workspace_id, target_workspace_id, meta)
                workspace_id = target_workspace_id

        data_dir = workspace_dir / "data"
        charts_dir = workspace_dir / "charts"
        questionnaire_dir = workspace_dir / "questionnaires"
        sections_dir = workspace_dir / "sections"
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(charts_dir, ignore_errors=True)
        shutil.rmtree(questionnaire_dir, ignore_errors=True)
        shutil.rmtree(sections_dir, ignore_errors=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        charts_dir.mkdir(parents=True, exist_ok=True)

        stored_path = await self._store_upload_file(upload_file, data_dir)
        suffix = stored_path.suffix.lower()
        if suffix not in SUPPORTED_DATA_EXTENSIONS:
            logger.warning("报告素材格式不支持: filename=%s suffix=%s", upload_file.filename, suffix)
            raise HTTPException(
                status_code=400,
                detail=f"暂不支持该报告素材格式：{suffix or '无扩展名'}，建议使用 PDF、DOCX、TXT、MD、XLSX、XLS",
            )

        extracted_text = self._extract_text_from_file(stored_path)
        if not extracted_text:
            logger.warning("报告素材解析为空: filename=%s suffix=%s path=%s", upload_file.filename, suffix, stored_path)
            raise HTTPException(
                status_code=400,
                detail="文件已上传，但未能解析出文本内容。请确认文档不是扫描件或纯图片，或改用可复制文本的 PDF、DOCX、TXT、MD、XLSX、XLS",
            )

        charts = self._extract_charts_from_file(stored_path, charts_dir)
        questions = self._select_best_question_list(
            extract_questions_from_text(extracted_text),
            charts,
        )
        stored_path = workspace_dir / "data" / stored_path.name
        charts = self._refresh_chart_filepaths(workspace_dir, charts)
        meta["cover_image"] = self._refresh_asset_filepath(workspace_dir, meta.get("cover_image"), "cover")
        meta["background_image"] = self._refresh_asset_filepath(workspace_dir, meta.get("background_image"), "background")

        current_title = str(meta.get("report_title") or "").strip()
        previous_data_file = meta.get("data_file") or {}
        if self._should_refresh_report_title(current_title, previous_data_file):
            meta["report_title"] = suggested_title
        meta["data_file"] = {
            "original_name": upload_file.filename or stored_path.name,
            "stored_name": stored_path.name,
            "path": str(stored_path),
            "text_length": len(extracted_text),
            "question_count": len(questions),
            "preview_text": extracted_text[:4000],
        }
        meta["charts"] = charts
        meta["question_list"] = questions
        meta["questionnaire_files"] = []
        meta["analysis_plan"] = ""
        meta["quality_checks"] = {}
        meta["sections"] = {}
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)

        decorated = self._decorate_workspace_meta(meta)
        return {
            **decorated,
            "workspace_id": workspace_id,
            "reused_existing": False,
            "question_count": len(questions),
            "charts_count": len(charts),
            "section_count": len(meta.get("sections") or {}),
        }

    async def upload_questionnaire_files(self, workspace_id: str, files: list[UploadFile]) -> dict[str, Any]:
        meta = self._load_meta(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        questionnaire_dir = workspace_dir / "questionnaires"
        questionnaire_dir.mkdir(parents=True, exist_ok=True)
        existing_items = self._refresh_questionnaire_filepaths(
            workspace_dir,
            meta.get("questionnaire_files") or [],
        )

        uploaded_items: list[dict[str, Any]] = []
        for upload_file in files:
            stored_path = await self._store_upload_file(upload_file, questionnaire_dir)
            text = self._extract_text_from_file(stored_path)
            item = {
                "original_name": upload_file.filename or stored_path.name,
                "stored_name": stored_path.name,
                "path": str(stored_path),
                "text_preview": text[:1500],
            }
            uploaded_items.append(item)

        meta["questionnaire_files"] = existing_items + uploaded_items
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)
        return {"workspace_id": workspace_id, "questionnaire_files": meta["questionnaire_files"]}

    def list_gallery_assets(self, asset_type: str) -> list[dict[str, Any]]:
        gallery_dir = self._gallery_dir(asset_type)
        items: list[dict[str, Any]] = []
        for path in sorted(gallery_dir.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
                continue
            try:
                modified_at = datetime.fromtimestamp(path.stat().st_mtime).isoformat()
            except Exception:
                modified_at = ""
            items.append(
                {
                    "stored_name": path.name,
                    "original_name": path.name,
                    "path": str(path),
                    "modified_at": modified_at,
                    "preview_url": self._build_static_asset_url(path),
                }
            )
        return items

    async def add_gallery_assets(self, asset_type: str, files: list[UploadFile]) -> list[dict[str, Any]]:
        gallery_dir = self._gallery_dir(asset_type)
        for upload_file in files:
            stored_path = await self._store_upload_file(upload_file, gallery_dir)
            suffix = stored_path.suffix.lower()
            if suffix not in SUPPORTED_IMAGE_EXTENSIONS:
                try:
                    stored_path.unlink()
                except Exception:
                    pass
                raise HTTPException(
                    status_code=400,
                    detail=f"暂不支持该图片格式：{suffix or '无扩展名'}，请使用 PNG、JPG、JPEG、WEBP、BMP、GIF",
                )
        return self.list_gallery_assets(asset_type)

    def delete_gallery_asset(self, asset_type: str, stored_name: str) -> list[dict[str, Any]]:
        gallery_path = self._gallery_path(asset_type, stored_name)
        if gallery_path.exists():
            gallery_path.unlink()
        return self.list_gallery_assets(asset_type)

    def select_gallery_asset(self, workspace_id: str, asset_type: str, stored_name: str) -> dict[str, Any]:
        meta = self._load_meta(workspace_id)
        gallery_path = self._gallery_path(asset_type, stored_name)
        if not gallery_path.exists():
            raise HTTPException(status_code=404, detail="图库图片不存在")

        meta_key = "cover_image" if asset_type == "cover" else "background_image"
        meta[meta_key] = {
            "original_name": gallery_path.name,
            "stored_name": gallery_path.name,
            "path": str(gallery_path),
            "source": "gallery",
        }
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)
        return self._decorate_workspace_meta(meta)

    async def upload_report_asset(
        self,
        workspace_id: str,
        asset_type: str,
        upload_file: UploadFile,
    ) -> dict[str, Any]:
        if asset_type not in {"cover", "background"}:
            raise HTTPException(status_code=400, detail="不支持的素材类型")

        meta = self._load_meta(workspace_id)
        workspace_dir = self._workspace_dir(workspace_id)
        asset_dir = workspace_dir / asset_type
        shutil.rmtree(asset_dir, ignore_errors=True)
        asset_dir.mkdir(parents=True, exist_ok=True)

        stored_path = await self._store_upload_file(upload_file, asset_dir)
        suffix = stored_path.suffix.lower()
        if suffix not in SUPPORTED_IMAGE_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"暂不支持该图片格式：{suffix or '无扩展名'}，请使用 PNG、JPG、JPEG、WEBP、BMP、GIF",
            )

        meta_key = "cover_image" if asset_type == "cover" else "background_image"
        meta[meta_key] = {
            "original_name": upload_file.filename or stored_path.name,
            "stored_name": stored_path.name,
            "path": str(stored_path),
            "source": "workspace_upload",
        }
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)
        return self._decorate_workspace_meta(meta)

    def remove_report_asset(self, workspace_id: str, asset_type: str) -> dict[str, Any]:
        if asset_type not in {"cover", "background"}:
            raise HTTPException(status_code=400, detail="不支持的素材类型")

        meta = self._load_meta(workspace_id)
        meta_key = "cover_image" if asset_type == "cover" else "background_image"
        existing = meta.get(meta_key) or {}
        existing_path = Path(str(existing.get("path") or ""))
        if existing.get("source") == "workspace_upload" and existing_path.exists():
            try:
                existing_path.unlink()
            except Exception:
                logger.warning("删除报告素材失败: %s", existing_path)

        if existing.get("source") == "workspace_upload":
            asset_dir = self._workspace_dir(workspace_id) / asset_type
            shutil.rmtree(asset_dir, ignore_errors=True)
        meta[meta_key] = None
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)
        return self._decorate_workspace_meta(meta)

    async def save_section_content(
        self,
        workspace_id: str,
        section_id: str,
        content: str,
        *,
        already_sanitized: bool = False,
    ) -> dict[str, Any]:
        meta = self._load_meta(workspace_id)
        templates = {section["id"]: section for section in load_templates()}
        template = templates.get(section_id)
        if not template:
            raise HTTPException(status_code=404, detail="章节模板不存在")
        content_text = content or ""

        if already_sanitized:
            cleaned_content = content_text.strip()
        elif section_id == "results":
            cleaned_content = self._sanitize_section_content(
                section_id=section_id,
                section_title=str(template.get("title") or ""),
                content=content_text,
                data_text=self._extract_workspace_data_text(meta),
                questions=meta.get("question_list") or [],
            )
        else:
            cleaned_content = content_text.strip()

        sections_dir = self._workspace_dir(workspace_id) / "sections"
        sections_dir.mkdir(parents=True, exist_ok=True)
        section_file = sections_dir / f"{section_id}.md"
        section_file.write_text(cleaned_content, encoding="utf-8")

        meta.setdefault("sections", {})[section_id] = {
            "id": section_id,
            "title": template.get("title", ""),
            "content": cleaned_content,
            "updated_at": datetime.now().isoformat(),
        }
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)
        return meta["sections"][section_id]

    async def generate_section_stream(
        self,
        workspace_id: str,
        *,
        section_id: str,
        report_title: str,
        max_tokens: int = 4096,
        search_engine: str | None = "auto",
        vllm_url: str | None = None,
        model: str | None = None,
        reasoning_depth: str | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        use_data: bool = True,
        insert_charts: bool = True,
    ) -> AsyncGenerator[str, None]:
        meta = self._load_meta(workspace_id)
        section = get_section(section_id)
        if not section:
            raise HTTPException(status_code=404, detail="章节模板不存在")
        if not section.get("enabled", True):
            raise HTTPException(status_code=400, detail="当前章节已停用")

        data_text = ""
        charts: list[dict[str, Any]] = []
        questions: list[str] = []
        data_file: dict[str, Any] = {}

        if use_data:
            data_file = meta.get("data_file") or {}
            data_path = data_file.get("path")
            if not data_path or not Path(data_path).exists():
                raise HTTPException(status_code=400, detail="请先上传报告素材文件")

            data_text = self._extract_text_from_file(Path(data_path))
            if not data_text:
                raise HTTPException(status_code=400, detail="报告素材解析失败")

            if insert_charts:
                charts = meta.get("charts") or []
            questions = self._select_best_question_list(
                meta.get("question_list") or extract_questions_from_text(data_text),
                charts,
            )
            if questions != (meta.get("question_list") or []):
                meta["question_list"] = questions
                meta["updated_at"] = datetime.now().isoformat()
                self._save_meta(workspace_id, meta)

        data_theme = self._resolve_data_theme(data_file)
        effective_title = data_theme or report_title or meta.get("report_title") or "调研分析报告"
        analysis_plan = strip_thinking_output(str(meta.get("analysis_plan") or ""))
        if analysis_plan != str(meta.get("analysis_plan") or ""):
            meta["analysis_plan"] = analysis_plan
            meta["updated_at"] = datetime.now().isoformat()
            self._save_meta(workspace_id, meta)
        if use_data and data_text and not analysis_plan:
            yield self._build_status_event("planning", "正在分析调研问题并生成写作规划...")
            analysis_plan_prompt = build_analysis_plan_prompt(
                report_title=effective_title,
                data_text=data_text,
                sections=load_templates(),
            )
            analysis_plan = await self._generate_completion(
                vllm_url=vllm_url,
                model=model,
                system_prompt="你是一名专业的市场调研分析师，擅长理解章节模板要求、提取调研问题并制定详细的分析报告写作规划。",
                user_prompt=analysis_plan_prompt,
                max_tokens=max_tokens,
                reasoning_depth=reasoning_depth,
                temperature=0.5 if temperature is None else temperature,
                top_p=top_p,
            )
            meta["analysis_plan"] = strip_thinking_output(analysis_plan)
            meta["question_list"] = questions
            meta["updated_at"] = datetime.now().isoformat()
            self._save_meta(workspace_id, meta)
            analysis_plan = meta["analysis_plan"]

        # 所有章节都使用统一的生成流程，包括第三章。
        current_prompt_base = build_prompt(
            section,
            effective_title,
            data_text,
            charts,
            questions,
            analysis_plan=analysis_plan,
        )
        current_prompt = current_prompt_base
        research_meta = None
        # 所有章节都进行联网检索。
        yield self._build_status_event("research", f"正在为 {section.get('title', '')} 联网检索公开资料...")
        current_prompt, research_meta = await maybe_augment_prompt_with_web_research(
            current_prompt_base,
            scenario="report",
            force_search=True,
            query_override=self._build_section_research_query(
                report_title=effective_title,
                section=section,
                questions=questions,
            ),
            search_engine=search_engine,
        )
        if research_meta:
            if research_meta.get("enabled"):
                yield build_research_status_event(
                    "success",
                    f"联网检索成功，已接入 {research_meta.get('provider', '搜索引擎')} 的 {research_meta.get('results_count', 0)} 条资料，并将结合联网信息生成内容。",
                    provider=research_meta.get("provider"),
                    results_count=research_meta.get("results_count", 0),
                    query=research_meta.get("query", ""),
                )
            else:
                yield build_research_status_event(
                    "fallback",
                    research_meta.get("reason", "联网检索失败，已自动回退为本地知识生成。"),
                    provider=research_meta.get("provider", "搜索引擎"),
                    results_count=research_meta.get("results_count", 0),
                    query=research_meta.get("query", ""),
                )

        yield self._build_status_event("generating", f"正在生成 {section.get('title', '')}...")
        generated_parts: list[str] = []
        raw_generated_parts: list[str] = []
        streamed_content = ""
        async for chunk in self._generate_completion_stream(
            vllm_url=vllm_url,
            model=model,
            system_prompt=get_system_prompt(),
            user_prompt=current_prompt,
            max_tokens=max_tokens,
            reasoning_depth=reasoning_depth,
            temperature=0.6 if temperature is None else temperature,
            top_p=top_p,
            raw_chunk_callback=raw_generated_parts.append,
            stream_raw_preview=True,
            include_no_think_instruction=False,
        ):
            generated_parts.append(chunk)
            yield chunk
        generated = "".join(generated_parts)
        raw_generated = "".join(raw_generated_parts).strip()
        final_content = self._sanitize_section_content(
            section_id=section_id,
            section_title=str(section.get("title") or ""),
            content=raw_generated or generated,
            data_text=data_text,
            questions=questions,
        )
        if section_id == "results":
            yield self._build_status_event("finalizing", "第三章正文已生成完成，正在检查缺失问题并收尾...")
            backfilled_content = await self._backfill_missing_results_analyses(
                content=final_content,
                effective_title=effective_title,
                data_text=data_text,
                questions=questions,
                section=section,
                vllm_url=vllm_url,
                model=model,
                max_tokens=max_tokens,
                reasoning_depth=reasoning_depth,
                temperature=temperature,
                top_p=top_p,
                status_callback=lambda message: None,
            )
            if backfilled_content != final_content:
                final_content = self._sanitize_section_content(
                    section_id=section_id,
                    section_title=str(section.get("title") or ""),
                    content=backfilled_content,
                    data_text=data_text,
                    questions=questions,
                    apply_data_consistency=False,
                )
        yield self._build_stream_event("final", replace=True)
        async for final_chunk in self._stream_text_incrementally(final_content):
            streamed_content += final_chunk
            yield final_chunk
        yield self._build_status_event("persisting", f"正在保存 {section.get('title', '')}...")
        await self.save_section_content(
            workspace_id,
            section_id,
            final_content,
            already_sanitized=True,
        )
        meta = self._load_meta(workspace_id)
        meta.setdefault("quality_checks", {}).pop(section_id, None)
        meta["updated_at"] = datetime.now().isoformat()
        self._save_meta(workspace_id, meta)

    def build_report(
        self,
        workspace_id: str,
        *,
        report_title: str,
        output_dir: str,
        sections: list[dict[str, Any]],
        append_questionnaires: bool = True,
        questionnaire_horizontal: bool = True,
        insert_charts: bool = True,
    ) -> tuple[bytes, str, str | None]:
        meta = self._load_meta(workspace_id)
        if not sections:
            raise HTTPException(status_code=400, detail="至少需要一个章节内容才能导出报告")

        charts = meta.get("charts") or []
        questionnaire_documents: list[dict[str, str]] = []
        if append_questionnaires:
            for item in meta.get("questionnaire_files") or []:
                path = Path(str(item.get("path") or ""))
                if not path.exists():
                    continue
                questionnaire_documents.append(
                    {
                        "name": str(item.get("original_name") or path.name),
                        "path": str(path),
                        "text": self._extract_text_from_file(path),
                    }
                )

        filename = f"{self._safe_filename(report_title or meta.get('report_title') or '调研分析报告')}.docx"
        content = build_report_docx_bytes(
            report_title=report_title or meta.get("report_title") or "调研分析报告",
            sections=sections,
            charts=charts,
            questionnaire_documents=questionnaire_documents,
            cover_image=self._existing_asset_path(meta.get("cover_image")),
            background_image=self._existing_asset_path(meta.get("background_image")),
            insert_charts=insert_charts,
            questionnaire_horizontal=questionnaire_horizontal,
        )
        content = finalize_docx_for_wps(content)

        saved_path: str | None = None
        if output_dir:
            target_dir = Path(output_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            target_path = target_dir / filename
            target_path.write_bytes(content)
            saved_path = str(target_path)

        return content, filename, saved_path

    def _workspace_dir(self, workspace_id: str) -> Path:
        return self._base_dir / workspace_id

    def _meta_path(self, workspace_id: str) -> Path:
        return self._workspace_dir(workspace_id) / "meta.json"

    def _load_meta(self, workspace_id: str) -> dict[str, Any]:
        meta_path = self._meta_path(workspace_id)
        if not meta_path.exists():
            raise HTTPException(status_code=404, detail="报告工作区不存在")
        try:
            return json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"工作区元数据损坏: {exc}") from exc

    def _rehydrate_workspace_meta(self, workspace_id: str, meta: dict[str, Any]) -> dict[str, Any]:
        workspace_dir = self._workspace_dir(workspace_id)
        hydrated = dict(meta)

        data_file = hydrated.get("data_file")
        if isinstance(data_file, dict):
            stored_name = str(data_file.get("stored_name") or "").strip()
            current_path = str(data_file.get("path") or "").strip()
            if stored_name:
                expected_path = workspace_dir / "data" / stored_name
                if expected_path.exists():
                    hydrated["data_file"] = {
                        **data_file,
                        "path": str(expected_path),
                    }
                elif current_path:
                    path_obj = Path(current_path).expanduser()
                    if not path_obj.exists() and expected_path.exists():
                        hydrated["data_file"] = {
                            **data_file,
                            "path": str(expected_path),
                        }

        sections = hydrated.get("sections")
        if not isinstance(sections, dict) or not sections:
            sections_dir = workspace_dir / "sections"
            recovered: dict[str, Any] = {}
            if sections_dir.exists():
                for path in sorted(sections_dir.glob("*.md"), key=lambda p: p.name):
                    section_id = path.stem
                    try:
                        content = path.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        content = ""
                    try:
                        updated_at = datetime.fromtimestamp(path.stat().st_mtime).isoformat()
                    except Exception:
                        updated_at = datetime.now().isoformat()
                    recovered[section_id] = {
                        "id": section_id,
                        "title": section_id,
                        "content": content,
                        "updated_at": updated_at,
                    }
            hydrated["sections"] = recovered

        charts = hydrated.get("charts")
        if not isinstance(charts, list) or not charts:
            charts_dir = workspace_dir / "charts"
            report_path = charts_dir / "extraction_report.json"
            recovered_charts: list[dict[str, Any]] = []
            if report_path.exists():
                try:
                    payload = json.loads(report_path.read_text(encoding="utf-8"))
                    items = payload.get("charts") if isinstance(payload, dict) else None
                    if isinstance(items, list):
                        recovered_charts = [dict(item) for item in items if isinstance(item, dict)]
                except Exception:
                    recovered_charts = []
            hydrated["charts"] = self._refresh_chart_filepaths(workspace_dir, recovered_charts)

        hydrated["cover_image"] = self._refresh_asset_filepath(workspace_dir, hydrated.get("cover_image"), "cover")
        hydrated["background_image"] = self._refresh_asset_filepath(
            workspace_dir, hydrated.get("background_image"), "background"
        )
        hydrated["questionnaire_files"] = self._refresh_questionnaire_filepaths(
            workspace_dir,
            hydrated.get("questionnaire_files") or [],
        )
        hydrated["id"] = workspace_id
        return hydrated

    def _save_meta(self, workspace_id: str, meta: dict[str, Any]) -> None:
        workspace_dir = self._workspace_dir(workspace_id)
        workspace_dir.mkdir(parents=True, exist_ok=True)
        meta_path = self._meta_path(workspace_id)
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    async def _store_upload_file(self, upload_file: UploadFile, target_dir: Path) -> Path:
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_name = self._safe_filename(upload_file.filename or "file")
        unique_name = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
        target_path = target_dir / unique_name
        data = await upload_file.read()
        target_path.write_bytes(data)
        return target_path

    def _extract_text_from_file(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return self._extract_pdf_text(path)
        if suffix == ".docx":
            return self._extract_docx_text(path)
        if suffix in {".txt", ".md"}:
            return path.read_text(encoding="utf-8", errors="ignore")[:50000]
        if suffix in {".xlsx", ".xls"}:
            return self._extract_xlsx_text(path)
        return ""

    def _extract_docx_text(self, path: Path) -> str:
        try:
            from docx import Document
        except Exception:
            return ""
        try:
            doc = Document(str(path))
        except Exception:
            return ""

        parts: list[str] = []
        for paragraph in doc.paragraphs:
            text = (paragraph.text or "").strip()
            if text:
                parts.append(text)
        for table in doc.tables:
            for row in table.rows:
                values = [re.sub(r"\s+", " ", cell.text or "").strip() for cell in row.cells]
                if any(values):
                    parts.append("\t".join(values))
        return "\n".join(parts)[:50000]

    def _extract_pdf_text(self, path: Path) -> str:
        try:
            parsed = PdfParser().parse(path)
        except Exception as exc:
            logger.warning("PDF 解析失败: path=%s error=%s", path, exc)
            return ""

        text = parsed.raw_text or ""
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text[:50000]

    def _extract_xlsx_text(self, path: Path) -> str:
        try:
            import openpyxl
        except Exception:
            return ""
        try:
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:
            return ""
        texts: list[str] = []
        try:
            for sheet_name in workbook.sheetnames[:5]:
                worksheet = workbook[sheet_name]
                texts.append(f"[工作表] {sheet_name}")
                for row in worksheet.iter_rows(min_row=1, max_row=100, max_col=20, values_only=True):
                    values = ["" if value is None else str(value) for value in row]
                    if any(value.strip() for value in values):
                        texts.append("\t".join(values))
        finally:
            try:
                workbook.close()
            except Exception:
                pass
        return "\n".join(texts)[:50000]

    def _extract_charts_from_file(self, path: Path, charts_dir: Path) -> list[dict[str, Any]]:
        charts: list[dict[str, Any]] = []
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            charts = self._extract_pdf_charts(path, charts_dir)
        elif suffix == ".docx":
            charts = self._extract_docx_charts(path, charts_dir)

        report_path = charts_dir / "extraction_report.json"
        if not report_path.exists():
            report_path.write_text(
                json.dumps({"charts": charts, "count": len(charts)}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return charts

    def _extract_pdf_charts(self, path: Path, charts_dir: Path) -> list[dict[str, Any]]:
        try:
            extractor = PdfChartExtractor()
            return extractor.extract_from_pdf(str(path), str(charts_dir))
        except Exception as exc:
            logger.warning("PDF 图表提取失败: path=%s error=%s", path, exc)
            return []

    def _extract_docx_charts(self, path: Path, charts_dir: Path) -> list[dict[str, Any]]:
        try:
            from docx import Document
        except Exception:
            return []
        try:
            doc = Document(str(path))
        except Exception:
            return []

        charts: list[dict[str, Any]] = []
        rel_index = 0
        for rel in getattr(doc.part, "_rels", {}).values():
            try:
                part = rel.target_part
                content_type = getattr(part, "content_type", "") or ""
                if not content_type.startswith("image/"):
                    continue
                blob = getattr(part, "blob", b"") or b""
                if not blob:
                    continue
                ext = content_type.split("/")[-1].replace("jpeg", "jpg")
                filename = f"chart_{rel_index + 1:03d}.{ext}"
                file_path = charts_dir / filename
                file_path.write_bytes(blob)
                charts.append(
                    {
                        "filename": filename,
                        "filepath": str(file_path),
                        "title": f"{path.stem} 图表{rel_index + 1}",
                        "page_num": None,
                    }
                )
                rel_index += 1
            except Exception:
                continue
        return charts

    def _extract_page_title(self, page_text: str, page_num: int) -> str:
        for line in page_text.splitlines():
            cleaned = re.sub(r"\s+", " ", line).strip()
            if cleaned:
                return cleaned[:80]
        return f"第{page_num}页图表"

    def _suggest_report_title(self, file_name: str) -> str:
        stem = Path(file_name).stem
        cleaned = re.sub(r"[_-]+", " ", stem).strip()
        if "报告" in cleaned:
            return cleaned
        return f"{cleaned} 调研分析报告".strip()

    def _resolve_data_theme(self, data_file: dict[str, Any] | None) -> str:
        if not data_file:
            return ""
        candidate_names = [
            str(data_file.get("original_name") or "").strip(),
            str(data_file.get("stored_name") or "").strip(),
        ]
        candidate_path = str(data_file.get("path") or "").strip()
        if candidate_path:
            candidate_names.append(Path(candidate_path).name)

        for candidate in candidate_names:
            if not candidate:
                continue
            stem = Path(candidate).stem
            cleaned = re.sub(r"[_-]+", " ", stem).strip()
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            if cleaned:
                return cleaned
        return ""

    def _should_refresh_report_title(self, current_title: str, previous_data_file: dict[str, Any]) -> bool:
        title = (current_title or "").strip()
        if not title or title == "调研分析报告":
            return True

        candidate_names = [
            str(previous_data_file.get("original_name") or "").strip(),
            str(previous_data_file.get("stored_name") or "").strip(),
        ]
        previous_path = str(previous_data_file.get("path") or "").strip()
        if previous_path:
            candidate_names.append(Path(previous_path).name)

        for candidate_name in candidate_names:
            if not candidate_name:
                continue
            if title == self._suggest_report_title(candidate_name):
                return True
        return False

    def _normalize_vllm_url(self, vllm_url: str | None) -> str:
        url = (vllm_url or DEFAULT_VLLM_URL).strip()
        return url[:-1] if url.endswith("/") else url

    def _build_status_event(self, stage: str, message: str, **extra: Any) -> str:
        payload = {"type": "report_progress", "stage": stage, "message": message, **extra}
        return f"[[STATUS]]{json.dumps(payload, ensure_ascii=False)}\n"

    def _build_stream_event(self, phase: str, *, replace: bool = False) -> str:
        payload = {"type": "report_stream", "phase": phase, "replace": replace}
        return f"[[STREAM]]{json.dumps(payload, ensure_ascii=False)}\n"

    async def _stream_text_incrementally(self, text: str, *, chunk_size: int = 24) -> AsyncGenerator[str, None]:
        normalized = text or ""
        if not normalized:
            return
        safe_chunk_size = max(1, chunk_size)
        for start in range(0, len(normalized), safe_chunk_size):
            yield normalized[start : start + safe_chunk_size]
            await asyncio.sleep(0)

    def _build_section_research_query(
        self,
        *,
        report_title: str,
        section: dict[str, Any],
        questions: list[str] | None = None,
    ) -> str:
        section_title = str(section.get("title") or "").strip()
        section_id = str(section.get("id") or "").strip()
        parts = [report_title.strip(), section_title]
        if section_id == "results" and questions:
            parts.extend(questions[:3])
            parts.append("用户调研 市场洞察")
        elif section_id == "background":
            parts.append("行业背景 市场现状 最新动态")
        elif section_id == "purpose":
            parts.append("市场趋势 用户需求 行业研究")
        elif section_id == "conclusion_suggestion":
            parts.append("行业趋势 对策建议 最佳实践")
        elif section_id == "summary":
            parts.append("市场总结 趋势判断")
        return re.sub(r"\s+", " ", " ".join(part for part in parts if part)).strip()

    def _resolve_workspace_id_from_filename(
        self,
        file_name: str,
        current_workspace_id: str,
        *,
        allow_current: bool = True,
    ) -> str:
        base_name = Path(file_name or current_workspace_id).stem or current_workspace_id
        normalized = self._slugify_workspace_id(base_name)
        if not normalized:
            return current_workspace_id
        if allow_current and normalized == current_workspace_id:
            return current_workspace_id

        candidate = normalized
        counter = 2
        while True:
            candidate_dir = self._workspace_dir(candidate)
            if (allow_current and candidate == current_workspace_id) or not candidate_dir.exists():
                return candidate
            candidate = f"{normalized}_{counter}"
            counter += 1

    def _build_workspace_meta(self, workspace_id: str, report_title: str = "", output_dir: str = "") -> dict[str, Any]:
        now = datetime.now().isoformat()
        return {
            "id": workspace_id,
            "report_title": report_title or "调研分析报告",
            "output_dir": output_dir or "",
            "data_file": None,
            "questionnaire_files": [],
            "cover_image": None,
            "background_image": None,
            "charts": [],
            "question_list": [],
            "analysis_plan": "",
            "quality_checks": {},
            "sections": {},
            "created_at": now,
            "updated_at": now,
        }

    def _slugify_workspace_id(self, value: str) -> str:
        text = re.sub(r"\s+", "_", (value or "").strip())
        text = re.sub(r'[<>:"/\\|?*]+', "_", text)
        text = re.sub(r"_+", "_", text).strip("._ ")
        return text[:80] or "workspace"

    def _rename_workspace(
        self,
        current_workspace_id: str,
        next_workspace_id: str,
        meta: dict[str, Any],
    ) -> tuple[Path, dict[str, Any]]:
        current_dir = self._workspace_dir(current_workspace_id)
        next_dir = self._workspace_dir(next_workspace_id)
        if current_dir.exists() and current_dir != next_dir:
            current_dir.rename(next_dir)
        meta["id"] = next_workspace_id
        return next_dir, meta

    def _refresh_chart_filepaths(self, workspace_dir: Path, charts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        refreshed: list[dict[str, Any]] = []
        for chart in charts:
            item = dict(chart)
            filename = str(item.get("filename") or "").strip()
            if filename:
                item["filepath"] = str(workspace_dir / "charts" / filename)
            refreshed.append(item)
        return refreshed

    def _derive_questions_from_charts(self, charts: list[dict[str, Any]]) -> list[str]:
        if not charts:
            return []
        seen: set[str] = set()
        derived: list[str] = []
        sortable = sorted(
            charts,
            key=lambda item: (
                item.get("page_num") if isinstance(item.get("page_num"), int) else 10**9,
                str(item.get("filename") or ""),
            ),
        )
        for chart in sortable:
            title = str(chart.get("title") or chart.get("raw_title") or "").strip()
            if not title:
                continue
            title = re.sub(r"^\s*(?:[Qq]\s*)?\d{1,3}\s*[、,，.．:：)\]）】]\s*", "", title)
            title = re.sub(r"^[：:、,，.．\-\s]+", "", title).strip()
            title = re.sub(r"[（(]\s*(单选题|多选题|填空题|排序题|矩阵题)\s*[)）]\s*$", "", title).strip()
            normalized = re.sub(r"\s+", "", title)
            if not title or normalized in seen:
                continue
            seen.add(normalized)
            derived.append(title)
        return derived

    def _select_best_question_list(self, questions: list[str], charts: list[dict[str, Any]]) -> list[str]:
        extracted = [str(question or "").strip() for question in questions or [] if str(question or "").strip()]
        chart_questions = self._derive_questions_from_charts(charts)
        if not chart_questions:
            return extracted
        if not extracted:
            return chart_questions
        if len(extracted) < max(3, len(chart_questions) // 2):
            return chart_questions
        suspicious_single = len(extracted) == 1 and bool(
            re.search(r"(?:%|选择|mg|ml|人（|\d\.\d)", extracted[0], re.IGNORECASE)
        )
        if suspicious_single:
            return chart_questions
        return extracted

    def _refresh_questionnaire_filepaths(
        self,
        workspace_dir: Path,
        questionnaire_files: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        refreshed: list[dict[str, Any]] = []
        questionnaire_dir = workspace_dir / "questionnaires"
        for file_item in questionnaire_files:
            item = dict(file_item)
            stored_name = str(item.get("stored_name") or "").strip()
            path = Path(str(item.get("path") or "")).expanduser() if item.get("path") else None
            expected_path = questionnaire_dir / stored_name if stored_name else None
            if expected_path and expected_path.exists():
                item["path"] = str(expected_path)
            elif path and path.exists():
                item["path"] = str(path)
            else:
                continue
            refreshed.append(item)
        return refreshed

    def _refresh_asset_filepath(
        self,
        workspace_dir: Path,
        asset: dict[str, Any] | None,
        asset_type: str,
    ) -> dict[str, Any] | None:
        if not asset:
            return None
        refreshed = dict(asset)
        if refreshed.get("source") != "workspace_upload":
            return refreshed
        stored_name = str(refreshed.get("stored_name") or "").strip()
        if stored_name:
            refreshed["path"] = str(workspace_dir / asset_type / stored_name)
        return refreshed

    def _existing_asset_path(self, asset: dict[str, Any] | None) -> str | None:
        if not asset:
            return None
        path = Path(str(asset.get("path") or "")).expanduser()
        if path.exists():
            return str(path)
        return None

    def get_workspaces_root_dir(self) -> Path:
        return self._base_dir

    def get_galleries_root_dir(self) -> Path:
        return self._gallery_base_dir

    def _decorate_workspace_meta(self, meta: dict[str, Any]) -> dict[str, Any]:
        decorated = dict(meta)
        if decorated.get("cover_image"):
            decorated["cover_image"] = self._decorate_asset(dict(decorated["cover_image"]))
        if decorated.get("background_image"):
            decorated["background_image"] = self._decorate_asset(dict(decorated["background_image"]))
        return decorated

    def _decorate_asset(self, asset: dict[str, Any]) -> dict[str, Any]:
        path = Path(str(asset.get("path") or "")).expanduser()
        asset["preview_url"] = self._build_static_asset_url(path)
        return asset

    def _build_static_asset_url(self, path: Path) -> str:
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path

        try:
            relative = resolved.relative_to(self._base_dir.resolve())
            return f"/report-studio-workspaces/{relative.as_posix()}"
        except Exception:
            pass

        try:
            relative = resolved.relative_to(self._gallery_base_dir.resolve())
            return f"/report-studio-galleries/{relative.as_posix()}"
        except Exception:
            pass

        return ""

    def _gallery_dir(self, asset_type: str) -> Path:
        if asset_type not in {"cover", "background"}:
            raise HTTPException(status_code=400, detail="不支持的素材类型")
        gallery_dir = self._gallery_base_dir / asset_type
        gallery_dir.mkdir(parents=True, exist_ok=True)
        return gallery_dir

    def _gallery_path(self, asset_type: str, stored_name: str) -> Path:
        safe_name = Path(stored_name or "").name.strip()
        if not safe_name:
            raise HTTPException(status_code=400, detail="无效的图库文件名")
        return self._gallery_dir(asset_type) / safe_name

    async def _generate_completion(
        self,
        *,
        vllm_url: str | None,
        model: str | None,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        reasoning_depth: str | None,
        temperature: float,
        top_p: float | None,
    ) -> str:
        vllm_url = self._normalize_vllm_url(vllm_url)
        async with httpx.AsyncClient(timeout=300.0) as client:
            current_max_tokens = normalize_max_tokens(
                max_tokens,
                estimated_input_tokens=len(system_prompt or "") + len(user_prompt or ""),
            )
            for attempt in range(2):
                request_payload = apply_reasoning_depth_settings(
                    {
                        "model": _resolve_model_id(model),
                        "messages": [
                            {"role": "system", "content": with_no_think_instruction(system_prompt)},
                            {"role": "user", "content": user_prompt},
                        ],
                        "stream": False,
                        "temperature": temperature,
                        "top_p": top_p,
                        "max_tokens": current_max_tokens,
                        "skip_special_tokens": True,
                    },
                    reasoning_depth,
                )
                response = await client.post(
                    f"{vllm_url}/chat/completions",
                    json=request_payload,
                )
                if response.status_code == 200:
                    break
                retry_max_tokens = self._derive_retry_max_tokens_from_vllm_error(
                    response.text,
                    current_max_tokens,
                )
                if retry_max_tokens is None or retry_max_tokens >= current_max_tokens or attempt >= 1:
                    break
                logger.warning(
                    "报告生成命中上下文限制，自动缩减 max_tokens 重试: from=%s to=%s",
                    current_max_tokens,
                    retry_max_tokens,
                )
                current_max_tokens = retry_max_tokens
        if response.status_code != 200:
            detail = response.text if hasattr(response, "text") else ""
            raise HTTPException(status_code=502, detail=f"vLLM 请求失败: {response.status_code} {detail}".strip())
        try:
            payload = response.json()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"vLLM 返回内容无法解析: {exc}") from exc
        message = payload.get("choices", [{}])[0].get("message", {}) or {}
        return strip_thinking_output(
            str(message.get("content", "") or message.get("reasoning_content", "") or "")
        )

    async def _generate_completion_stream(
        self,
        *,
        vllm_url: str | None,
        model: str | None,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        reasoning_depth: str | None,
        temperature: float,
        top_p: float | None,
        raw_chunk_callback: Any | None = None,
        stream_raw_preview: bool = False,
        include_no_think_instruction: bool = True,
    ) -> AsyncGenerator[str, None]:
        vllm_url = self._normalize_vllm_url(vllm_url)
        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                current_max_tokens = normalize_max_tokens(
                    max_tokens,
                    estimated_input_tokens=len(system_prompt or "") + len(user_prompt or ""),
                )
                for attempt in range(2):
                    request_payload = apply_reasoning_depth_settings(
                        {
                            "model": _resolve_model_id(model),
                            "messages": [
                                {
                                    "role": "system",
                                    "content": with_no_think_instruction(system_prompt)
                                    if include_no_think_instruction
                                    else system_prompt,
                                },
                                {"role": "user", "content": user_prompt},
                            ],
                            "stream": True,
                            "temperature": temperature,
                            "top_p": top_p,
                            "max_tokens": current_max_tokens,
                            "skip_special_tokens": True,
                        },
                        reasoning_depth,
                    )
                    async with client.stream(
                        "POST",
                        f"{vllm_url}/chat/completions",
                        json=request_payload,
                    ) as response:
                        if response.status_code != 200:
                            error_text = await response.aread()
                            detail = error_text.decode("utf-8", errors="ignore")
                            retry_max_tokens = self._derive_retry_max_tokens_from_vllm_error(
                                detail,
                                current_max_tokens,
                            )
                            if retry_max_tokens is not None and retry_max_tokens < current_max_tokens and attempt < 1:
                                logger.warning(
                                    "报告流式生成命中上下文限制，自动缩减 max_tokens 重试: from=%s to=%s",
                                    current_max_tokens,
                                    retry_max_tokens,
                                )
                                current_max_tokens = retry_max_tokens
                                continue
                            raise HTTPException(
                                status_code=502,
                                detail=f"vLLM 请求失败: {response.status_code} {detail}".strip(),
                            )

                        think_state = {"phase": "unknown", "buffer": ""}
                        yielded_any = False
                        async for line in response.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            data = line[6:]
                            if data == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                                delta = chunk.get("choices", [{}])[0].get("delta", {}) if chunk.get("choices") else {}
                                reasoning_text = delta.get("reasoning_content", "") or ""
                                raw_text = delta.get("content", "") or ""
                                preview_text = f"{reasoning_text}{raw_text}"
                                if preview_text and callable(raw_chunk_callback):
                                    raw_chunk_callback(preview_text)
                                if stream_raw_preview and preview_text:
                                    yielded_any = True
                                    yield preview_text
                                    continue
                                text = extract_content_from_chunk(chunk, think_state)
                                if text:
                                    yielded_any = True
                                    yield text
                            except (json.JSONDecodeError, KeyError):
                                continue
                        fallback_text = flush_think_buffer(think_state)
                        if fallback_text and not stream_raw_preview:
                            yield fallback_text
                        return
        except httpx.ConnectError as exc:
            raise HTTPException(status_code=502, detail=f"无法连接到 vLLM: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=504, detail=f"vLLM 请求超时: {exc}") from exc

    def _derive_retry_max_tokens_from_vllm_error(self, detail: str, current_max_tokens: int) -> int | None:
        text = str(detail or "")
        context_match = re.search(r"maximum context length is\s+(\d+)\s+tokens", text, re.IGNORECASE)
        input_match = re.search(r"parameter=input_tokens,\s*value=(\d+)", text, re.IGNORECASE)
        if not context_match or not input_match:
            return None
        try:
            context_limit = int(context_match.group(1))
            input_tokens = int(input_match.group(1))
        except Exception:
            return None
        remaining = context_limit - input_tokens - 512
        if remaining <= 0:
            return None
        return max(256, min(current_max_tokens - 1, remaining))

    async def _backfill_missing_results_analyses(
        self,
        *,
        content: str,
        effective_title: str,
        data_text: str,
        questions: list[str],
        section: dict[str, Any],
        vllm_url: str | None,
        model: str | None,
        max_tokens: int,
        reasoning_depth: str | None,
        temperature: float | None,
        top_p: float | None,
        status_callback: Any | None = None,
    ) -> str:
        content = append_missing_results_question_blocks(content, questions)

        missing_blocks = find_results_questions_missing_analysis(content, questions)
        if not missing_blocks:
            return content

        contexts = build_results_question_context_map(data_text, questions)
        existing_analyses = extract_results_question_analyses(content, questions)
        filled_analyses: dict[int, str] = {}
        discussion_min = int(section.get("discussion_min", 500) or 500)
        unresolved_blocks = list(missing_blocks)

        batched_prompt = self._build_results_backfill_batch_prompt(
            effective_title=effective_title,
            data_text=data_text,
            missing_blocks=missing_blocks,
            contexts=contexts,
            existing_analyses=existing_analyses,
            discussion_min=discussion_min,
        )
        if batched_prompt:
            if status_callback:
                status_callback(
                    self._build_status_event(
                        "repairing",
                        f"正在批量补齐第三章缺失的分析与讨论（{len(missing_blocks)} 题）...",
                    )
                )
            batched_completion = await self._generate_completion(
                vllm_url=vllm_url,
                model=model,
                system_prompt=get_system_prompt(),
                user_prompt=batched_prompt,
                max_tokens=max(max_tokens, min(12000, max(2200, len(missing_blocks) * max(discussion_min + 220, 700)))),
                reasoning_depth=reasoning_depth,
                temperature=0.5 if temperature is None else temperature,
                top_p=top_p,
            )
            batched_cleaned = self._clean_section_content(
                strip_thinking_output((batched_completion or "").strip()),
                "",
            ).strip()
            if batched_cleaned:
                parsed_batch = extract_results_question_analyses(batched_cleaned, questions)
                for item in missing_blocks:
                    question_number = int(item["number"])
                    parsed_text = str(parsed_batch.get(question_number) or "").strip()
                    if parsed_text:
                        filled_analyses[question_number] = parsed_text
                        existing_analyses[question_number] = parsed_text
                unresolved_blocks = [
                    item for item in missing_blocks if int(item["number"]) not in filled_analyses
                ]

        for item in unresolved_blocks:
            question_number = int(item["number"])
            question_title = str(item["question"] or "").strip()
            if not question_title:
                continue

            if status_callback:
                status_callback(
                    self._build_status_event(
                        "repairing",
                        f"正在补齐第三章缺失的分析与讨论：{question_title}",
                    )
                )

            context = contexts.get(question_number) or {}
            summary_text = str(context.get("summary") or "").strip()
            excerpt_text = str(context.get("excerpt") or "").strip()
            sibling_text = "\n\n".join(
                f"{number}. {text}"
                for number, text in sorted(existing_analyses.items())
                if text and number != question_number
            )
            prompt_parts = [
                f"你正在补写《{effective_title or '调研分析报告'}》第三章中单个问题的【分析与讨论】。",
                "只输出该问题的分析正文，不要输出问题标题，不要输出【调研结果数据】、【分析与讨论】或图表占位。",
                "必须严格围绕给定原始数据展开，禁止编造新的百分比、样本量、选项或结论。",
                f"正文不少于 {discussion_min} 字，重点解释趋势、原因、风险和可执行建议。",
                "",
                f"【问题】\n{question_number}. {question_title}",
                "",
                f"【原始数据摘要】\n{summary_text or '（暂无摘要，请根据原始摘录分析）'}",
                "",
                f"【原始数据摘录】\n{excerpt_text or (data_text[:2500] if data_text else '（暂无）')}",
            ]
            if sibling_text:
                prompt_parts.extend(["", f"【同章节其他问题已生成的分析风格参考】\n{sibling_text[:3000]}"])

            analysis_text = await self._generate_completion(
                vllm_url=vllm_url,
                model=model,
                system_prompt=get_system_prompt(),
                user_prompt="\n".join(prompt_parts),
                max_tokens=max(max_tokens, 1400),
                reasoning_depth=reasoning_depth,
                temperature=0.5 if temperature is None else temperature,
                top_p=top_p,
            )
            cleaned = self._clean_section_content(strip_thinking_output((analysis_text or "").strip()), "").strip()
            if cleaned:
                filled_analyses[question_number] = cleaned
                existing_analyses[question_number] = cleaned

        if not filled_analyses:
            return content

        return merge_results_question_analyses(content, filled_analyses, questions)

    def _build_results_backfill_batch_prompt(
        self,
        *,
        effective_title: str,
        data_text: str,
        missing_blocks: list[dict[str, Any]],
        contexts: dict[int, dict[str, Any]],
        existing_analyses: dict[int, str],
        discussion_min: int,
    ) -> str:
        if not missing_blocks:
            return ""

        prompt_parts = [
            f"你正在补写《{effective_title or '调研分析报告'}》第三章中缺失【分析与讨论】的多个问题。",
            "只输出缺失问题的补写结果，不要重复输出已经完整的问题。",
            "每个问题都必须严格使用以下格式：",
            "1、完整问题标题",
            "【分析与讨论】",
            "正文",
            "不要输出【调研结果数据】、图表占位、总结说明、额外注释或 Markdown 标题。",
            "必须严格围绕给定原始数据展开，禁止编造新的百分比、样本量、选项或结论。",
            f"每个问题的分析正文不少于 {discussion_min} 字，重点解释趋势、原因、风险和可执行建议。",
        ]

        sibling_text = "\n\n".join(
            f"{number}. {text}"
            for number, text in sorted(existing_analyses.items())
            if text
        )
        if sibling_text:
            prompt_parts.extend(["", f"【同章节已生成分析风格参考】\n{sibling_text[:2500]}"])

        prompt_parts.append("")
        for item in missing_blocks:
            question_number = int(item["number"])
            question_title = str(item["question"] or "").strip()
            if not question_title:
                continue
            context = contexts.get(question_number) or {}
            summary_text = str(context.get("summary") or "").strip()
            excerpt_text = str(context.get("excerpt") or "").strip()
            prompt_parts.extend(
                [
                    f"【待补问题 {question_number}】",
                    f"问题标题：{question_number}、{question_title}",
                    f"原始数据摘要：{summary_text or '（暂无摘要，请根据原始摘录分析）'}",
                    f"原始数据摘录：{excerpt_text or (data_text[:1800] if data_text else '（暂无）')}",
                    "",
                ]
            )

        return "\n".join(prompt_parts).strip()

    def _build_results_question_scaffold(self, content: str, questions: list[str]) -> str:
        normalized_questions = [str(question or "").strip() for question in questions if str(question or "").strip()]
        if not normalized_questions:
            return (content or "").strip()

        scaffold_lines: list[str] = []
        for index, question in enumerate(normalized_questions, start=1):
            matched = re.match(
                r"^\s*(?:(?:问题(?:标题)?)\s*[:：]?\s*)?(?:[Qq]\s*)?(\d{1,3})\s*[、,，.．:：)\]）】]\s*(.*)$",
                question,
            )
            number = int(matched.group(1)) if matched else index
            title = question.strip()
            if matched:
                title = matched.group(2).strip()
            scaffold_lines.extend(
                [
                    f"{number}、{title}",
                    "【调研结果数据】",
                    "【分析与讨论】",
                    f"【/图表位置：{title}/】",
                    "",
                ]
            )

        scaffold = "\n".join(scaffold_lines).strip()
        prefix = (content or "").strip()
        if not prefix:
            return scaffold
        return f"{prefix}\n\n{scaffold}".strip()

    def _clean_section_content(self, content: str, section_title: str) -> str:
        patterns = [
            rf"^#\s+{re.escape(section_title)}\s*$",
            rf"^##\s+{re.escape(section_title)}\s*$",
            rf"^###\s+{re.escape(section_title)}\s*$",
            rf"^#{re.escape(section_title)}\s*$",
            rf"^##{re.escape(section_title)}\s*$",
            rf"^{re.escape(section_title)}\s*$",
        ]
        lines = content.splitlines()
        cleaned_lines: list[str] = []
        first_non_empty_found = False
        for line in lines:
            stripped = line.strip()
            if not first_non_empty_found:
                if not stripped:
                    continue
                first_non_empty_found = True
                if any(re.match(pattern, stripped) for pattern in patterns):
                    continue
            cleaned_lines.append(line)
        return "\n".join(cleaned_lines).strip()

    def _extract_workspace_data_text(self, meta: dict[str, Any]) -> str:
        data_file = meta.get("data_file") or {}
        data_path = str(data_file.get("path") or "").strip()
        if not data_path:
            return ""
        path_obj = Path(data_path)
        if not path_obj.exists():
            return ""
        return self._extract_text_from_file(path_obj)

    def _sanitize_section_content(
        self,
        *,
        section_id: str,
        section_title: str,
        content: str,
        data_text: str = "",
        questions: list[str] | None = None,
        apply_data_consistency: bool = True,
    ) -> str:
        cleaned = self._sanitize_streaming_section_content(
            section_id=section_id,
            section_title=section_title,
            content=content,
            streaming=False,
        )

        if section_id == "results":
            if data_text and apply_data_consistency:
                cleaned = enforce_results_data_consistency(cleaned, data_text, questions or [])
            cleaned = ensure_results_placeholders(cleaned, questions or [])
            cleaned = dedupe_results_question_blocks(cleaned, questions or [])

        return cleaned.strip()

    def _sanitize_streaming_section_content(
        self,
        *,
        section_id: str,
        section_title: str,
        content: str,
        streaming: bool,
    ) -> str:
        if section_id == "results":
            cleaned = self._strip_results_reasoning_artifacts((content or "").strip(), streaming=streaming)
            cleaned = strip_thinking_output(cleaned)
        else:
            cleaned = strip_thinking_output((content or "").strip())
        cleaned = self._clean_section_content(cleaned, section_title)
        return cleaned.strip()

    def _strip_results_reasoning_artifacts(self, content: str, *, streaming: bool = False) -> str:
        text = (content or "").strip()
        if not text:
            return ""

        has_reasoning_prefix = bool(RESULTS_REASONING_PREFIX_PATTERN.search(text))
        if has_reasoning_prefix:
            candidate = self._extract_best_results_body_candidate(text, streaming=streaming)
            if candidate:
                text = candidate
            elif streaming:
                return ""

        cleaned_lines: list[str] = []
        for raw_line in text.splitlines():
            stripped = raw_line.strip()
            if any(pattern.match(stripped) for pattern in RESULTS_REASONING_LINE_PATTERNS):
                continue
            cleaned_lines.append(raw_line)

        return "\n".join(cleaned_lines).strip()

    def _looks_like_complete_results_body(self, text: str) -> bool:
        normalized = (text or "").strip()
        if not normalized:
            return False

        has_question_header = bool(re.search(r"(^|\n)\s*1[、.．]\s*", normalized))
        has_question_body = any(
            marker in normalized
            for marker in ("【调研结果数据】", "【分析与讨论】", "【/图表位置")
        )
        has_multiple_questions = bool(re.search(r"(^|\n)\s*(?:2|3|4|5)[、.．]\s*", normalized))
        return (has_question_header and has_question_body) or has_multiple_questions or len(normalized) >= 2000

    def _extract_best_results_body_candidate(self, text: str, *, streaming: bool) -> str:
        candidates: list[str] = []

        draft_candidate = self._extract_results_draft_body(text)
        if draft_candidate:
            candidates.append(draft_candidate)

        final_candidate = self._extract_results_final_body(text)
        if final_candidate:
            candidates.append(final_candidate)

        if not candidates:
            if streaming:
                return ""

            body_start = self._find_results_body_start(text)
            if body_start is None:
                return ""
            fallback = text[body_start:].lstrip()
            tail_match = RESULTS_REASONING_TAIL_PATTERN.search(fallback)
            if tail_match:
                fallback = fallback[: tail_match.start()].rstrip()
            return fallback

        return max(candidates, key=self._score_results_body_candidate)

    def _extract_results_draft_body(self, text: str) -> str:
        draft_match = RESULTS_DRAFT_GENERATION_PATTERN.search(text)
        if not draft_match:
            return ""

        draft_tail_match = RESULTS_REASONING_TAIL_PATTERN.search(text, draft_match.end())
        draft_end = draft_tail_match.start() if draft_tail_match else len(text)
        draft_block = text[draft_match.end() : draft_end]
        body_start = self._find_results_body_start(draft_block)
        if body_start is None:
            return ""
        return draft_block[body_start:].lstrip()

    def _extract_results_final_body(self, text: str) -> str:
        final_body_start = self._find_results_final_body_start(text)
        if final_body_start is None:
            return ""
        return text[final_body_start:].lstrip()

    def _score_results_body_candidate(self, text: str) -> tuple[int, int, int]:
        normalized = (text or "").strip()
        question_count = len(re.findall(r"(^|\n)\s*\d+[、.．]\s*", normalized))
        structure_hits = sum(
            normalized.count(marker)
            for marker in ("【调研结果数据】", "【分析与讨论】", "【/图表位置")
        )
        return (question_count, structure_hits, len(normalized))

    def _find_results_final_body_start(self, text: str) -> int | None:
        last_tail_match = None
        for match in RESULTS_REASONING_TAIL_PATTERN.finditer(text):
            last_tail_match = match

        if not last_tail_match:
            return None

        body_start = self._find_results_body_start(text[last_tail_match.end() :])
        if body_start is None:
            return None
        return last_tail_match.end() + body_start

    def _find_results_body_start(self, text: str) -> int | None:
        offset = 0
        for line in text.splitlines(keepends=True):
            stripped = line.strip()
            if not stripped:
                offset += len(line)
                continue

            is_question_header = bool(re.match(r"^\s*\d+[、.．]\s*", stripped))
            has_cjk = bool(re.search(r"[\u4e00-\u9fff]", stripped))
            looks_like_summary = has_cjk and len(stripped) >= 20 and not stripped.startswith(("【", "-", "*", "[")) 
            if is_question_header or looks_like_summary:
                return offset

            offset += len(line)

        return None

    def _parse_quality_check_result(self, quality_result: str) -> tuple[bool, list[str]]:
        conclusion_section = quality_result
        if "## 四、最终结论" in quality_result:
            conclusion_section = quality_result.split("## 四、最终结论", 1)[1].split("##", 1)[0]
        normalized = conclusion_section.replace("*", "").replace(" ", "")
        is_passed = "不通过" not in normalized and "通过" in normalized
        issues = self._extract_quality_issues(quality_result)
        return is_passed, issues

    def _extract_quality_issues(self, quality_result: str) -> list[str]:
        issues: list[str] = []
        for marker, end_marker in [
            ("## 二、结构检查", "## 三、内容质量检查"),
            ("## 三、内容质量检查", "## 四、最终结论"),
            ("## 五、修改建议", None),
        ]:
            if marker not in quality_result:
                continue
            section = quality_result.split(marker, 1)[1]
            if end_marker and end_marker in section:
                section = section.split(end_marker, 1)[0]
            for raw_line in section.splitlines():
                line = raw_line.strip().lstrip("-").strip()
                if not line:
                    continue
                if line.startswith("[") and line.endswith("]"):
                    continue
                if line not in issues:
                    issues.append(line)
        return issues

    def _chunk_text(self, text: str, chunk_size: int = 1200) -> list[str]:
        if not text:
            return []
        chunks: list[str] = []
        buffer = ""
        for line in text.splitlines(keepends=True):
            if len(buffer) + len(line) > chunk_size and buffer:
                chunks.append(buffer)
                buffer = line
            else:
                buffer += line
        if buffer:
            chunks.append(buffer)
        return chunks

    def _safe_filename(self, name: str) -> str:
        base = os.path.basename(name or "document")
        return re.sub(r'[:/\\*?"<>|\s]+', "_", base).strip("_") or "document"
