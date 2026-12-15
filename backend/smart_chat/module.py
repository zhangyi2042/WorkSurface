import os
import time
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from chat_history_api import (
    ChatHistoryRequest,
    delete_chat_history_record,
    get_chat_history_record,
    list_chat_history_records,
    save_chat_history_record,
)
from .service import SmartChatRouteDeps, SmartChatService


class SmartChatRequest(BaseModel):
    messages: list
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: int = 4096
    attachments: list = []
    search_engine: Optional[str] = "auto"
    force_web_search: bool = False
    web_search_mode: Optional[str] = None
    local_system_mode: Optional[str] = "auto"


def register_smart_chat_routes(app: FastAPI, deps: SmartChatRouteDeps) -> None:
    router = APIRouter(prefix="/smart-chat", tags=["smart-chat"])
    service = SmartChatService(deps)

    async def _shutdown_mcp_servers():
        try:
            await service.mcp_manager.shutdown()
        except Exception:
            pass

    app.add_event_handler("shutdown", _shutdown_mcp_servers)

    @router.post("/chat")
    async def smart_chat(req: SmartChatRequest):
        return StreamingResponse(
            content=service.process_chat(
                messages=req.messages,
                vllm_url=req.vllm_url,
                model=req.model,
                reasoning_depth=req.reasoning_depth,
                temperature=req.temperature,
                top_p=req.top_p,
                max_tokens=req.max_tokens,
                attachments=req.attachments,
                search_engine=req.search_engine,
                force_web_search=req.force_web_search,
                web_search_mode=req.web_search_mode,
                local_system_mode=req.local_system_mode,
            ),
            media_type="text/plain; charset=utf-8",
        )

    @router.post("/chat-attachments/upload")
    async def upload_smart_chat_attachment(file: UploadFile = File(...)):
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
        with open(path, "wb") as saved:
            saved.write(data)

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
        elif lowered_name.endswith(".pdf"):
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

    @router.post("/chat-history/save")
    async def save_smart_chat_history(request: ChatHistoryRequest):
        try:
            return save_chat_history_record(deps.get_chat_history_dir(), request)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"保存对话历史失败: {exc}")

    @router.get("/chat-history/list")
    async def list_smart_chat_history():
        try:
            return list_chat_history_records(deps.get_chat_history_dir())
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"获取对话历史列表失败: {exc}")

    @router.get("/chat-history/{session_id}")
    async def get_smart_chat_history(session_id: str):
        try:
            return get_chat_history_record(deps.get_chat_history_dir(), session_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"获取对话历史失败: {exc}")

    @router.delete("/chat-history/{session_id}")
    async def delete_smart_chat_history(session_id: str):
        try:
            return delete_chat_history_record(deps.get_chat_history_dir(), session_id)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"删除对话历史失败: {exc}")

    app.include_router(router)
