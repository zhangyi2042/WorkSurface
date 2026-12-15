from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

import httpx
from fastapi import APIRouter, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel


class MediaRequest(BaseModel):
    prompt: str
    media_type: str = "image"
    ratio: str = "16:9"


class MediaPromptExpandRequest(BaseModel):
    prompt: str
    vllm_url: Optional[str] = None
    model: str = ""
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: Optional[int] = None


class MediaWatermarkRemoveRequest(BaseModel):
    source_dir: str
    output_dir: str = ""
    comfyui_url: Optional[str] = None


class PhotoRosterRecognizeRequest(BaseModel):
    source_dir: str
    city: str = ""
    date_start: str = ""
    date_end: str = ""
    daily_start: str = "09:00"
    daily_end: str = "18:00"
    amap_key: str = ""
    baidu_key: str = ""
    force_refresh: bool = False
    use_ai: bool = True
    executor_count: int = 1
    skip_workdays: bool = False


class PhotoRosterExportRequest(BaseModel):
    rows: list[dict[str, Any]]
    output_path: str


@dataclass
class MediaRouteDeps:
    resolve_model_id_async: Any
    expand_media_prompt: Any
    generate_media_asset: Any
    batch_remove_watermarks: Any
    batch_add_checkin_watermark: Any
    batch_persist_checkin_watermark_exports: Any
    batch_add_custom_watermark: Any
    get_batch_watermark_samples: Any
    render_batch_watermark_preview: Any
    list_generated_media_library: Any
    delete_generated_media_item: Any
    stream_media: Any
    recognize_photo_roster: Any
    export_photo_roster: Any
    list_installed_fonts: Any


def register_media_routes(app: FastAPI, deps: MediaRouteDeps) -> None:
    router = APIRouter(tags=["media"])

    @router.post("/media/expand-prompt")
    async def expand_multimedia_prompt(req: MediaPromptExpandRequest):
        try:
            resolved_model = await deps.resolve_model_id_async(req.model, req.vllm_url)
            expanded = await deps.expand_media_prompt(
                req.prompt,
                vllm_url=req.vllm_url,
                model=resolved_model,
                reasoning_depth=req.reasoning_depth,
                temperature=req.temperature,
                top_p=req.top_p,
                max_tokens=req.max_tokens,
            )
            return JSONResponse({"prompt": expanded})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"提示词扩写失败：{exc}") from exc

    @router.post("/media/generate")
    async def generate_multimedia_image(
        prompt: str = Form(...),
        negative_prompt: str = Form(""),
        media_type: str = Form("image"),
        mode: str = Form("txt2img"),
        ratio: str = Form("16:9"),
        width: Optional[int] = Form(None),
        height: Optional[int] = Form(None),
        comfyui_url: Optional[str] = Form(None),
        output_dir: Optional[str] = Form(None),
        source_image: UploadFile | None = File(None),
        source_images: list[UploadFile] | None = File(None),
    ):
        try:
            upload_files: list[UploadFile] = []
            if source_image is not None:
                upload_files.append(source_image)
            if source_images:
                upload_files.extend(source_images)

            source_image_bytes_list: list[bytes] = []
            source_image_names: list[str] = []
            source_content_types: list[str | None] = []
            for upload_file in upload_files:
                source_image_bytes_list.append(await upload_file.read())
                source_image_names.append(upload_file.filename or "")
                source_content_types.append(upload_file.content_type)

            result = await deps.generate_media_asset(
                prompt=prompt,
                negative_prompt=negative_prompt,
                media_type=media_type,
                mode=mode,
                ratio=ratio,
                width=width,
                height=height,
                comfyui_url=comfyui_url,
                output_dir=output_dir,
                source_image_bytes_list=source_image_bytes_list,
                source_image_names=source_image_names,
                source_content_types=source_content_types,
            )
            return JSONResponse(result)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text if exc.response is not None else str(exc)
            raise HTTPException(status_code=502, detail=f"ComfyUI 调用失败：{detail}") from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"图片生成失败：{exc}") from exc

    @router.post("/media/watermark/remove-batch")
    async def remove_multimedia_watermarks(req: MediaWatermarkRemoveRequest):
        try:
            result = await deps.batch_remove_watermarks(
                source_dir=req.source_dir,
                output_dir=req.output_dir,
                comfyui_url=req.comfyui_url,
            )
            return JSONResponse(result)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text if exc.response is not None else str(exc)
            raise HTTPException(status_code=502, detail=f"ComfyUI 调用失败：{detail}") from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"批量去水印失败：{exc}") from exc

    @router.post("/media/watermark/checkin-batch")
    async def add_multimedia_checkin_watermark(
        template_id: str = Form("template_a"),
        date_text: str = Form(""),
        time_text: str = Form(""),
        location_text: str = Form(""),
        position_x: float | None = Form(None),
        position_y: float | None = Form(None),
        output_dir: str = Form(""),
        files: list[UploadFile] | None = File(None),
    ):
        try:
            upload_files = list(files or [])
            if not upload_files:
                raise ValueError("请先添加需要处理的图片")

            payload_files: list[tuple[str, bytes]] = []
            for upload_file in upload_files:
                payload_files.append((upload_file.filename or "image.png", await upload_file.read()))

            result = await deps.batch_add_checkin_watermark(
                files=payload_files,
                template_id=template_id,
                date_text=date_text,
                time_text=time_text,
                location_text=location_text,
                position_x=position_x,
                position_y=position_y,
                output_dir=output_dir,
            )
            return JSONResponse(result)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"批量添加打卡水印失败：{exc}") from exc

    @router.post("/media/watermark/checkin-store-batch")
    async def store_multimedia_checkin_watermark(
        template_id: str = Form("template_a"),
        date_text: str = Form(""),
        time_text: str = Form(""),
        location_text: str = Form(""),
        position_x: float | None = Form(None),
        position_y: float | None = Form(None),
        output_dir: str = Form(""),
        source_filenames: list[str] | None = Form(None),
        files: list[UploadFile] | None = File(None),
    ):
        try:
            upload_files = list(files or [])
            if not upload_files:
                raise ValueError("请先添加需要处理的图片")

            payload_files: list[tuple[str, bytes]] = []
            for upload_file in upload_files:
                payload_files.append((upload_file.filename or "image.png", await upload_file.read()))

            result = await deps.batch_persist_checkin_watermark_exports(
                files=payload_files,
                template_id=template_id,
                date_text=date_text,
                time_text=time_text,
                location_text=location_text,
                source_filenames=list(source_filenames or []),
                position_x=position_x,
                position_y=position_y,
                output_dir=output_dir,
            )
            return JSONResponse(result)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"保存打卡水印导出结果失败：{exc}") from exc

    @router.get("/media/watermark/fonts")
    async def get_watermark_fonts():
        try:
            return JSONResponse({"fonts": deps.list_installed_fonts()})
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"读取系统字体失败：{exc}") from exc

    @router.post("/media/watermark/samples")
    async def get_watermark_preview_samples(source_dir: str = Form("")):
        try:
            if not source_dir.strip():
                raise ValueError("请先选择原始照片存放位置")
            return JSONResponse(deps.get_batch_watermark_samples(source_dir))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"读取预览照片失败：{exc}") from exc

    @router.post("/media/watermark/roster/recognize")
    async def recognize_watermark_photo_roster(req: PhotoRosterRecognizeRequest):
        try:
            if not req.source_dir.strip():
                raise ValueError("请先选择原始照片存放位置")
            if not req.date_start.strip() or not req.date_end.strip():
                raise ValueError("请设置日期范围的开始日期和结束日期")
            return JSONResponse(await deps.recognize_photo_roster(**req.model_dump()))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"识别照片名单失败：{exc}") from exc

    @router.post("/media/watermark/roster/export")
    async def export_watermark_photo_roster(req: PhotoRosterExportRequest):
        try:
            if not req.output_path.strip():
                raise ValueError("请指定名单导出路径")
            return JSONResponse(deps.export_photo_roster(req.rows, req.output_path))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"导出照片名单失败：{exc}") from exc

    @router.post("/media/watermark/preview")
    async def render_watermark_preview(
        source_dir: str = Form(""),
        orientation: str = Form("landscape"),
        layout: str = Form("{}"),
        name_list: UploadFile | None = File(None),
        materials: list[UploadFile] | None = File(None),
    ):
        try:
            if not source_dir.strip():
                raise ValueError("请先选择原始照片存放位置")
            try:
                layout_payload = json.loads(layout or "{}")
            except json.JSONDecodeError as exc:
                raise ValueError("水印样式配置格式无效，请重新配置") from exc
            material_files: list[tuple[str, bytes]] = []
            for upload_file in list(materials or []):
                material_files.append((upload_file.filename or "material.png", await upload_file.read()))
            name_list_bytes: bytes | None = None
            name_list_filename = ""
            if name_list is not None:
                name_list_bytes = await name_list.read()
                name_list_filename = name_list.filename or ""
            return JSONResponse(
                deps.render_batch_watermark_preview(
                    source_dir=source_dir,
                    orientation=orientation if orientation in {"landscape", "portrait"} else "landscape",
                    layout=layout_payload,
                    materials=material_files,
                    name_list_filename=name_list_filename,
                    name_list_bytes=name_list_bytes,
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"生成预览失败：{exc}") from exc

    @router.post("/media/watermark/batch-add")
    async def add_multimedia_custom_watermark(
        source_dir: str = Form(""),
        output_dir: str = Form(""),
        layout: str = Form("{}"),
        name_list: UploadFile | None = File(None),
        materials: list[UploadFile] | None = File(None),
    ):
        try:
            if not source_dir.strip():
                raise ValueError("请先选择原始照片存放位置")
            try:
                layout_payload = json.loads(layout or "{}")
            except json.JSONDecodeError as exc:
                raise ValueError("水印样式配置格式无效，请重新配置") from exc
            if not isinstance(layout_payload, dict):
                raise ValueError("水印样式配置格式无效，请重新配置")

            material_files: list[tuple[str, bytes]] = []
            for upload_file in list(materials or []):
                material_files.append((upload_file.filename or "material.png", await upload_file.read()))

            name_list_bytes: bytes | None = None
            name_list_filename = ""
            if name_list is not None:
                name_list_bytes = await name_list.read()
                name_list_filename = name_list.filename or ""

            result = await deps.batch_add_custom_watermark(
                source_dir=source_dir,
                output_dir=output_dir,
                layout=layout_payload,
                materials=material_files,
                name_list_filename=name_list_filename,
                name_list_bytes=name_list_bytes,
            )
            return JSONResponse(result)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"批量添加水印失败：{exc}") from exc

    @router.get("/media/library")
    async def get_multimedia_library(limit: int = 200):
        try:
            return JSONResponse({"items": deps.list_generated_media_library(limit=limit)})
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"读取图库失败：{exc}") from exc

    @router.delete("/media/library/{filename}")
    async def delete_multimedia_library_item(filename: str):
        try:
            deleted = deps.delete_generated_media_item(filename)
            if not deleted:
                raise HTTPException(status_code=404, detail="图片不存在或已被删除")
            return JSONResponse({"success": True, "filename": filename})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"删除图片失败：{exc}") from exc

    @router.post("/media")
    async def generate_media(req: MediaRequest):
        if not req.prompt.strip():
            raise HTTPException(status_code=400, detail="请输入描述")

        async def event_stream() -> AsyncGenerator[str, None]:
            try:
                async for chunk in deps.stream_media(req.prompt, req.media_type, req.ratio):
                    yield chunk
            except Exception as exc:
                yield f"\n[ERROR] 生成失败：{exc}"

        return StreamingResponse(
            content=event_stream(),
            media_type="text/plain; charset=utf-8",
        )

    app.include_router(router)
