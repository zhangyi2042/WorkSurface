from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel


class ReportStudioWorkspaceCreateRequest(BaseModel):
    report_title: str = "调研分析报告"
    output_dir: str = ""


class ReportStudioSectionGenerateRequest(BaseModel):
    report_title: str = "调研分析报告"
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: int = 8192
    search_engine: Optional[str] = "auto"
    use_data: bool = True
    insert_charts: bool = True


class ReportStudioSectionSaveRequest(BaseModel):
    content: str = ""


class ReportStudioBuildRequest(BaseModel):
    report_title: str = "调研分析报告"
    output_dir: str = ""
    sections: list[dict]
    append_questionnaires: bool = True
    questionnaire_horizontal: bool = True
    insert_charts: bool = True


class ReportStudioAssetSelectRequest(BaseModel):
    stored_name: str


@dataclass
class ReportStudioRouteDeps:
    report_studio: Any
    resolve_model_id_async: Any


def register_report_studio_routes(app: FastAPI, deps: ReportStudioRouteDeps) -> None:
    router = APIRouter(tags=["report-studio"])

    @router.get("/report-studio/templates")
    async def report_studio_templates():
        return {"sections": deps.report_studio.get_templates()}

    @router.put("/report-studio/templates")
    async def save_report_studio_templates(payload: dict):
        sections = payload.get("sections")
        if not isinstance(sections, list):
            raise HTTPException(status_code=400, detail="sections 必须是数组")
        return {"sections": deps.report_studio.save_template_sections(sections)}

    @router.post("/report-studio/workspaces")
    async def create_report_studio_workspace(req: ReportStudioWorkspaceCreateRequest):
        return deps.report_studio.create_workspace(req.report_title, req.output_dir)

    @router.get("/report-studio/workspaces")
    async def list_report_studio_workspaces():
        return {"items": deps.report_studio.list_workspaces()}

    @router.get("/report-studio/workspaces/{workspace_id}")
    async def get_report_studio_workspace(workspace_id: str):
        return deps.report_studio.get_workspace(workspace_id)

    @router.delete("/report-studio/workspaces/{workspace_id}")
    async def delete_report_studio_workspace(workspace_id: str):
        deps.report_studio.delete_workspace(workspace_id)
        return {"success": True}

    @router.post("/report-studio/workspaces/{workspace_id}/data-file")
    async def upload_report_studio_data_file(workspace_id: str, file: UploadFile = File(...)):
        if not file.filename:
            raise HTTPException(status_code=400, detail="未检测到文件名")
        return await deps.report_studio.upload_data_file(workspace_id, file)

    @router.post("/report-studio/workspaces/{workspace_id}/questionnaires")
    async def upload_report_studio_questionnaires(workspace_id: str, files: list[UploadFile] = File(...)):
        if not files:
            raise HTTPException(status_code=400, detail="请至少上传一个问卷文件")
        return await deps.report_studio.upload_questionnaire_files(workspace_id, files)

    @router.post("/report-studio/workspaces/{workspace_id}/assets/{asset_type}")
    async def upload_report_studio_asset(workspace_id: str, asset_type: str, file: UploadFile = File(...)):
        if asset_type not in {"cover", "background"}:
            raise HTTPException(status_code=400, detail="不支持的素材类型")
        if not file.filename:
            raise HTTPException(status_code=400, detail="未检测到文件名")
        return await deps.report_studio.upload_report_asset(workspace_id, asset_type, file)

    @router.delete("/report-studio/workspaces/{workspace_id}/assets/{asset_type}")
    async def delete_report_studio_asset(workspace_id: str, asset_type: str):
        if asset_type not in {"cover", "background"}:
            raise HTTPException(status_code=400, detail="不支持的素材类型")
        return deps.report_studio.remove_report_asset(workspace_id, asset_type)

    @router.get("/report-studio/galleries/{asset_type}")
    async def list_report_studio_gallery(asset_type: str):
        return {"items": deps.report_studio.list_gallery_assets(asset_type)}

    @router.post("/report-studio/galleries/{asset_type}")
    async def add_report_studio_gallery_assets(asset_type: str, files: list[UploadFile] = File(...)):
        if not files:
            raise HTTPException(status_code=400, detail="请至少上传一个图片文件")
        return {"items": await deps.report_studio.add_gallery_assets(asset_type, files)}

    @router.delete("/report-studio/galleries/{asset_type}/{stored_name}")
    async def delete_report_studio_gallery_asset(asset_type: str, stored_name: str):
        return {"items": deps.report_studio.delete_gallery_asset(asset_type, stored_name)}

    @router.post("/report-studio/workspaces/{workspace_id}/assets/{asset_type}/select")
    async def select_report_studio_gallery_asset(
        workspace_id: str,
        asset_type: str,
        payload: ReportStudioAssetSelectRequest,
    ):
        if asset_type not in {"cover", "background"}:
            raise HTTPException(status_code=400, detail="不支持的素材类型")
        return deps.report_studio.select_gallery_asset(workspace_id, asset_type, payload.stored_name)

    @router.post("/report-studio/workspaces/{workspace_id}/sections/{section_id}/generate")
    async def generate_report_studio_section(
        workspace_id: str,
        section_id: str,
        req: ReportStudioSectionGenerateRequest,
    ):
        req.model = await deps.resolve_model_id_async(req.model, req.vllm_url)

        async def event_stream() -> AsyncGenerator[str, None]:
            async for chunk in deps.report_studio.generate_section_stream(
                workspace_id,
                section_id=section_id,
                report_title=req.report_title,
                max_tokens=req.max_tokens,
                search_engine=req.search_engine,
                vllm_url=req.vllm_url,
                model=req.model,
                reasoning_depth=req.reasoning_depth,
                temperature=req.temperature,
                top_p=req.top_p,
                use_data=req.use_data,
                insert_charts=req.insert_charts,
            ):
                yield chunk

        return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")

    @router.put("/report-studio/workspaces/{workspace_id}/sections/{section_id}")
    async def save_report_studio_section(
        workspace_id: str,
        section_id: str,
        req: ReportStudioSectionSaveRequest,
    ):
        return await deps.report_studio.save_section_content(workspace_id, section_id, req.content)

    @router.post("/report-studio/workspaces/{workspace_id}/build")
    async def build_report_studio_report(workspace_id: str, req: ReportStudioBuildRequest):
        content, filename, saved_path = deps.report_studio.build_report(
            workspace_id,
            report_title=req.report_title,
            output_dir=req.output_dir,
            sections=req.sections,
            append_questionnaires=req.append_questionnaires,
            questionnaire_horizontal=req.questionnaire_horizontal,
            insert_charts=req.insert_charts,
        )
        encoded_filename = urllib.parse.quote(filename.encode("utf-8"))
        headers = {
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
        }
        if saved_path:
            headers["X-Saved-Path"] = saved_path
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers=headers,
        )

    app.include_router(router)
