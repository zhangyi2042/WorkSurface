from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel


class ExportRequest(BaseModel):
    data: dict
    format: str
    doc_type: str = "meeting"
    planned_slides: Optional[int] = None
    plan: Optional[str] = None
    plan_manifest: Optional[dict] = None


@dataclass
class ExportRouteDeps:
    export_generator_cls: Any
    ppt_code_exporter_cls: Any
    render_ppt_from_slide_ir: Any
    resolve_ppt_plan_context: Any


def register_export_routes(app: FastAPI, deps: ExportRouteDeps) -> None:
    router = APIRouter(tags=["export"])

    @router.post("/export")
    async def export_file(req: ExportRequest):
        try:
            if req.format == "word":
                generator = deps.export_generator_cls(data=req.data, doc_type=req.doc_type)
                content = generator.generate_word()
                media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                filename = f"{req.data.get('title', 'document')}.docx"
            elif req.format == "ppt":
                python_codes = req.data.get("python_code", [])
                slide_ir_payload = req.data if isinstance(req.data, dict) and req.data.get("slide_ir") else None
                effective_planned_slides, effective_plan, effective_plan_manifest = deps.resolve_ppt_plan_context(
                    data=req.data if isinstance(req.data, dict) else None,
                    planned_slides=req.planned_slides,
                    plan=req.plan,
                    plan_manifest=req.plan_manifest,
                )
                if isinstance(slide_ir_payload, dict):
                    payload = dict(slide_ir_payload)
                    if effective_plan_manifest is not None and not payload.get("plan_manifest"):
                        payload["plan_manifest"] = effective_plan_manifest
                    content = deps.render_ppt_from_slide_ir(payload)
                elif isinstance(python_codes, list) and len(python_codes) > 0:
                    exporter = deps.ppt_code_exporter_cls(
                        python_codes,
                        plan=effective_plan,
                        plan_manifest=effective_plan_manifest,
                    )
                    content = exporter.generate_ppt(planned_slides=effective_planned_slides)
                else:
                    raise HTTPException(
                        status_code=400,
                        detail="PPT 导出失败：未检测到可用的结构化 PPT 数据，请重新生成 PPT。",
                    )
                media_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
                filename = f"{req.data.get('title', 'presentation')}.pptx"
            elif req.format == "excel":
                generator = deps.export_generator_cls(data=req.data, doc_type=req.doc_type)
                content = generator.generate_excel()
                media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                filename = f"{req.data.get('title', 'spreadsheet')}.xlsx"
            elif req.format == "pdf":
                generator = deps.export_generator_cls(data=req.data, doc_type=req.doc_type)
                content = generator.generate_pdf()
                media_type = "application/pdf"
                filename = f"{req.data.get('title', 'report')}.pdf"
            else:
                raise HTTPException(status_code=400, detail=f"不支持的格式：{req.format}")

            import urllib.parse

            encoded_filename = urllib.parse.quote(filename.encode("utf-8"))
            return Response(
                content=content,
                media_type=media_type,
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
                },
            )
        except HTTPException:
            raise
        except Exception as exc:
            import traceback

            error_msg = str(exc) if str(exc) else f"{type(exc).__name__}"
            full_traceback = traceback.format_exc()

            print(f"\n[ERROR] 导出失败: {error_msg}")
            print("[ERROR TRACEBACK]:")
            print(full_traceback)

            if req.format == "ppt":
                if "语法错误" in error_msg:
                    return {
                        "success": False,
                        "error": error_msg,
                        "error_type": "syntax_error",
                        "detail": "兼容导出链路中的页面数据存在语法错误，请重新生成",
                    }
                if "代码执行失败" in error_msg or "执行 add_slide_" in error_msg:
                    return {
                        "success": False,
                        "error": error_msg,
                        "error_type": "runtime_error",
                        "detail": "兼容导出链路存在运行时错误，请重新生成",
                    }
                if "质量检查未通过" in error_msg or "占位符" in error_msg or "模板残留" in error_msg:
                    debug_details = ""
                    if "命中线索：" in error_msg:
                        debug_details = error_msg.split("命中线索：", 1)[1].strip()
                    return {
                        "success": False,
                        "error": error_msg,
                        "error_type": "quality_check_failed",
                        "detail": "AI生成的内容包含占位符或模板文本，请重新生成并确保输出真实内容",
                        "debug_details": debug_details,
                    }
                if "方案对齐校验未通过" in error_msg:
                    return {
                        "success": False,
                        "error": error_msg,
                        "error_type": "plan_alignment_failed",
                        "detail": "兼容导出链路生成结果与已确认方案不一致，请重新生成并严格按方案输出",
                    }
                return {
                    "success": False,
                    "error": error_msg,
                    "error_type": "ppt_generation_error",
                    "detail": "PPT生成过程中发生错误，请重新生成",
                }

            return {
                "success": False,
                "error": error_msg,
                "detail": "导出过程中发生错误",
            }

    app.include_router(router)
