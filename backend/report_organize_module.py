from __future__ import annotations

from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel


class ReportRequest(BaseModel):
    prompt: str
    type: str = "project"
    max_tokens: int = 16384
    search_engine: Optional[str] = "auto"
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None


class OrganizeRequest(BaseModel):
    directory_path: str
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: int = 4096


@dataclass
class ReportOrganizeRouteDeps:
    resolve_model_id_async: Any
    stream_report: Any
    analyze_and_organize_files: Any


def register_report_organize_routes(app: FastAPI, deps: ReportOrganizeRouteDeps) -> None:
    router = APIRouter(tags=["report-organize"])

    @router.post("/report")
    async def generate_report(req: ReportRequest):
        if not req.prompt.strip():
            raise HTTPException(status_code=400, detail="请输入内容")
        req.model = await deps.resolve_model_id_async(req.model, req.vllm_url)

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_report(
                    req.prompt,
                    req.type,
                    req.max_tokens,
                    req.search_engine,
                    vllm_url=req.vllm_url,
                    model=req.model,
                    reasoning_depth=req.reasoning_depth,
                    temperature=req.temperature,
                    top_p=req.top_p,
                ):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.post("/organize")
    async def organize_files(req: OrganizeRequest):
        if not req.directory_path.strip():
            raise HTTPException(status_code=400, detail="请提供目录路径")

        req.model = await deps.resolve_model_id_async(req.model, req.vllm_url)
        return await deps.analyze_and_organize_files(
            req.directory_path,
            req.vllm_url,
            model=req.model,
            reasoning_depth=req.reasoning_depth,
            temperature=req.temperature,
            top_p=req.top_p,
            max_tokens=req.max_tokens,
        )

    app.include_router(router)
