from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class WebFetchRequest(BaseModel):
    url: str


@dataclass
class WebAttachmentRouteDeps:
    fetch_webpage_excerpt: Any
    get_uploads_dir: Any
    safe_filename: Any
    guess_kind: Any
    extract_docx_text_and_images: Any
    extract_office_text: Any
    extract_pptx_text_and_images: Any
    extract_xlsx_text: Any
    extract_txt_text: Any
    extract_pdf_text: Any


def register_web_attachment_routes(app: FastAPI, deps: WebAttachmentRouteDeps) -> None:
    router = APIRouter(tags=["web-attachments"])

    @router.post("/web/fetch")
    async def web_fetch(req: WebFetchRequest):
        try:
            result = await deps.fetch_webpage_excerpt(req.url, max_chars=3000)
            return JSONResponse(result)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            raise HTTPException(status_code=exc.response.status_code, detail=f"网页抓取失败：{exc}") from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"网页抓取失败：{type(exc).__name__}: {exc}") from exc

    @router.post("/chat-attachments/upload")
    async def upload_chat_attachment(file: UploadFile = File(...)):
        uploads_dir = deps.get_uploads_dir()
        original_name = deps.safe_filename(file.filename or "file")
        content_type = file.content_type or ""
        kind = deps.guess_kind(original_name, content_type)

        data = await file.read()
        size = len(data)
        if size <= 0:
            raise HTTPException(status_code=400, detail="空文件")
        if size > 30 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="文件过大（最大 30MB）")

        attachment_id = f"{int(time.time() * 1000)}-{uuid4().hex[:8]}"
        stored_name = f"{attachment_id}__{original_name}"
        path = os.path.join(uploads_dir, stored_name)

        with open(path, "wb") as file_obj:
            file_obj.write(data)

        text_excerpt = ""
        lowered_name = original_name.lower()
        if lowered_name.endswith(".docx"):
            doc_text, _ = deps.extract_docx_text_and_images(path)
            text_excerpt = doc_text or deps.extract_office_text(path)
        elif lowered_name.endswith(".pptx"):
            ppt_text, _ = deps.extract_pptx_text_and_images(path)
            text_excerpt = ppt_text or deps.extract_office_text(path)
        elif lowered_name.endswith(".xlsx"):
            text_excerpt = deps.extract_xlsx_text(path) or deps.extract_office_text(path)
        elif lowered_name.endswith(".txt"):
            text_excerpt = deps.extract_txt_text(path)
        elif original_name.lower().endswith(".pdf"):
            text_excerpt = deps.extract_pdf_text(path)

        return JSONResponse(
            {
                "attachment_id": attachment_id,
                "filename": original_name,
                "stored_name": stored_name,
                "mime_type": content_type,
                "kind": kind,
                "size": size,
                "text_excerpt": text_excerpt,
                "download_url": f"/uploads/{stored_name}",
            }
        )

    app.include_router(router)
