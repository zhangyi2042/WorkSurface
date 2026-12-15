from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field


class DataReportScanRequest(BaseModel):
    path: str = ""


class DataReportAnalyzeRequest(BaseModel):
    path: str = ""
    template: str = "fumingchi"
    data_type: str = "auto"
    respondent_type: str = "大众"


class DataReportMeta(BaseModel):
    report_title: Optional[str] = None
    project_name: Optional[str] = None
    product: Optional[str] = None
    subject: Optional[str] = None
    source: Optional[str] = None
    period_text: Optional[str] = None


class DataReportExportRequest(BaseModel):
    path: str = ""
    template: str = "fumingchi"
    data_type: str = "auto"
    respondent_type: str = "大众"
    meta: DataReportMeta = Field(default_factory=DataReportMeta)


async def _run_sync(func, *args, **kwargs):
    # 数据处理与 PDF 生成均为 CPU/IO 操作，放入线程池避免阻塞事件循环
    import anyio

    return await anyio.to_thread.run_sync(lambda: func(*args, **kwargs))


def register_data_report_routes(app: FastAPI, service: Any) -> None:
    router = APIRouter(tags=["data-report"])

    @router.get("/data-report/templates")
    async def data_report_templates():
        return {"items": service.list_templates()}

    @router.post("/data-report/scan")
    async def scan_data_report_directory(req: DataReportScanRequest):
        try:
            return await _run_sync(service.scan_directory, req.path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # pragma: no cover - 兜底保护
            raise HTTPException(status_code=500, detail=f"扫描数据目录失败：{exc}") from exc

    @router.post("/data-report/analyze")
    async def analyze_data_report(req: DataReportAnalyzeRequest):
        try:
            return await _run_sync(
                service.analyze_directory,
                req.path,
                req.template,
                req.data_type,
                req.respondent_type,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # pragma: no cover - 兜底保护
            raise HTTPException(status_code=500, detail=f"分析问卷数据失败：{exc}") from exc

    @router.post("/data-report/export")
    async def export_data_report_pdf(req: DataReportExportRequest):
        try:
            content, filename = await _run_sync(
                service.build_report,
                req.path,
                req.template,
                req.data_type,
                req.respondent_type,
                req.meta.model_dump(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # pragma: no cover - 兜底保护
            raise HTTPException(status_code=500, detail=f"生成 PDF 报告失败：{exc}") from exc

        encoded = urllib.parse.quote(filename.encode("utf-8"))
        headers = {
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "X-Report-Filename": encoded,
            "Access-Control-Expose-Headers": "X-Report-Filename, Content-Disposition",
        }
        return Response(content=content, media_type="application/pdf", headers=headers)

    app.include_router(router)
