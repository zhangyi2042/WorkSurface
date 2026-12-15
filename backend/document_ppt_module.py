from __future__ import annotations

from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel


class DocumentRequest(BaseModel):
    prompt: str
    type: str = "meeting"
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: int = 4096
    search_engine: Optional[str] = "auto"


class PPTPlanRequest(BaseModel):
    prompt: str
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: int = 4096
    search_engine: Optional[str] = "auto"
    planned_slides: Optional[int] = None
    plan_manifest: Optional[dict] = None


class PPTPreviewCodeRequest(BaseModel):
    python_code: list[str]
    plan: str = ""
    planned_slides: Optional[int] = None
    plan_manifest: Optional[dict] = None


@dataclass
class DocumentPptRouteDeps:
    resolve_model_id_async: Any
    stream_document: Any
    stream_ppt_plan: Any
    stream_ppt_json_from_plan: Any
    compose_prompt_with_uploaded_files: Any
    resolve_ppt_plan_context: Any
    ppt_code_exporter_cls: Any


def register_document_ppt_routes(app: FastAPI, deps: DocumentPptRouteDeps) -> None:
    router = APIRouter(tags=["document-ppt"])

    @router.post("/document")
    async def generate_document(req: DocumentRequest):
        if not req.prompt.strip():
            raise HTTPException(status_code=400, detail="请输入内容")
        req.model = await deps.resolve_model_id_async(req.model, req.vllm_url)

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_document(
                    req.prompt,
                    req.type,
                    req.vllm_url,
                    req.max_tokens,
                    req.search_engine,
                    model=req.model,
                    reasoning_depth=req.reasoning_depth,
                    temperature=req.temperature,
                    top_p=req.top_p,
                ):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.post("/document/upload")
    async def generate_document_with_uploads(
        prompt: str = Form(""),
        type: str = Form("meeting"),
        vllm_url: Optional[str] = Form(None),
        model: Optional[str] = Form(None),
        reasoning_depth: Optional[str] = Form(None),
        temperature: Optional[float] = Form(None),
        top_p: Optional[float] = Form(None),
        max_tokens: int = Form(4096),
        search_engine: Optional[str] = Form("auto"),
        files: list[UploadFile] | None = File(None),
    ):
        resolved_model = await deps.resolve_model_id_async(model, vllm_url)
        combined_prompt = await deps.compose_prompt_with_uploaded_files(
            prompt,
            files,
            vllm_url,
            model=resolved_model,
        )
        if not combined_prompt.strip():
            raise HTTPException(status_code=400, detail="请输入内容")

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_document(
                    combined_prompt,
                    type,
                    vllm_url,
                    max_tokens,
                    search_engine,
                    model=resolved_model,
                    reasoning_depth=reasoning_depth,
                    temperature=temperature,
                    top_p=top_p,
                ):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.post("/ppt/plan")
    async def generate_ppt_plan(req: PPTPlanRequest):
        if not req.prompt.strip():
            raise HTTPException(status_code=400, detail="请输入内容")
        req.model = await deps.resolve_model_id_async(req.model, req.vllm_url)

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_ppt_plan(
                    req.prompt,
                    req.vllm_url,
                    req.max_tokens,
                    req.search_engine,
                    model=req.model,
                    reasoning_depth=req.reasoning_depth,
                    temperature=req.temperature,
                    top_p=req.top_p,
                ):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.post("/ppt/plan/upload")
    async def generate_ppt_plan_with_uploads(
        prompt: str = Form(""),
        vllm_url: Optional[str] = Form(None),
        model: Optional[str] = Form(None),
        reasoning_depth: Optional[str] = Form(None),
        temperature: Optional[float] = Form(None),
        top_p: Optional[float] = Form(None),
        max_tokens: int = Form(4096),
        search_engine: Optional[str] = Form("auto"),
        files: list[UploadFile] | None = File(None),
    ):
        resolved_model = await deps.resolve_model_id_async(model, vllm_url)
        combined_prompt = await deps.compose_prompt_with_uploaded_files(
            prompt,
            files,
            vllm_url,
            model=resolved_model,
        )
        if not combined_prompt.strip():
            raise HTTPException(status_code=400, detail="请输入内容")

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_ppt_plan(
                    combined_prompt,
                    vllm_url,
                    max_tokens,
                    search_engine,
                    model=resolved_model,
                    reasoning_depth=reasoning_depth,
                    temperature=temperature,
                    top_p=top_p,
                ):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.post("/ppt/generate-json")
    async def generate_ppt_json(req: PPTPlanRequest):
        if not req.prompt.strip():
            raise HTTPException(status_code=400, detail="请输入内容")
        req.model = await deps.resolve_model_id_async(req.model, req.vllm_url)

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_ppt_json_from_plan(
                    req.prompt,
                    req.vllm_url,
                    req.max_tokens,
                    req.search_engine,
                    planned_slides=req.planned_slides,
                    plan_manifest=req.plan_manifest,
                    model=req.model,
                    reasoning_depth=req.reasoning_depth,
                    temperature=req.temperature,
                    top_p=req.top_p,
                ):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.post("/ppt/preview-code")
    async def preview_ppt_code(req: PPTPreviewCodeRequest):
        try:
            from ppt_json_extractor import extract_slides_json_from_prs
            from pptx import Presentation
            import io

            effective_planned_slides, effective_plan, effective_plan_manifest = deps.resolve_ppt_plan_context(
                planned_slides=req.planned_slides,
                plan=req.plan,
                plan_manifest=req.plan_manifest,
            )
            exporter = deps.ppt_code_exporter_cls(
                req.python_code,
                plan=effective_plan,
                plan_manifest=effective_plan_manifest,
            )
            pptx_bytes = exporter.generate_ppt(planned_slides=effective_planned_slides)
            prs = Presentation(io.BytesIO(pptx_bytes))
            slides_json = extract_slides_json_from_prs(prs)
            return {"success": True, "slides": slides_json}
        except Exception as exc:
            import traceback

            return {"success": False, "error": str(exc), "traceback": traceback.format_exc()}

    app.include_router(router)
