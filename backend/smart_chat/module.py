import json
import os
import re
import time
from datetime import datetime
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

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


class SmartChatHistoryRequest(BaseModel):
    session_id: str
    messages: list
    title: str = ""
    timestamp: int = 0
    summary_memory: str = ""
    summary_updated_at: int = 0
    local_system_mode: str = "auto"


def register_smart_chat_routes(app: FastAPI, deps: SmartChatRouteDeps) -> None:
    router = APIRouter(prefix="/smart-chat", tags=["smart-chat"])
    service = SmartChatService(deps)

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
    async def save_smart_chat_history(request: SmartChatHistoryRequest):
        try:
            chat_history_dir = deps.get_chat_history_dir()
            raw_timestamp = int(request.timestamp or (datetime.now().timestamp() * 1000))
            if raw_timestamp < 100_000_000_000:
                timestamp_ms = raw_timestamp * 1000
                timestamp_sec = raw_timestamp
            else:
                timestamp_ms = raw_timestamp
                timestamp_sec = raw_timestamp // 1000

            safe_session_id = re.sub(r'[:/\\*?"<>|\s]', "-", str(request.session_id))
            filepath = os.path.join(chat_history_dir, f"{safe_session_id}.json")
            history_data = {
                "session_id": request.session_id,
                "title": request.title,
                "timestamp": timestamp_ms,
                "created_at": datetime.fromtimestamp(timestamp_sec).isoformat(),
                "message_count": len(request.messages),
                "summary_memory": str(request.summary_memory or "").strip(),
                "summary_updated_at": int(request.summary_updated_at or 0),
                "local_system_mode": str(request.local_system_mode or "auto").strip() or "auto",
                "messages": request.messages,
            }
            with open(filepath, "w", encoding="utf-8") as file:
                json.dump(history_data, file, ensure_ascii=False, indent=2)
            return {"success": True, "filepath": filepath, "message_count": len(request.messages)}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"保存对话历史失败: {exc}")

    @router.get("/chat-history/list")
    async def list_smart_chat_history():
        try:
            chat_history_dir = deps.get_chat_history_dir()
            if not os.path.exists(chat_history_dir):
                return {"sessions": []}

            sessions = []
            for filename in os.listdir(chat_history_dir):
                if not filename.endswith(".json"):
                    continue
                filepath = os.path.join(chat_history_dir, filename)
                try:
                    with open(filepath, "r", encoding="utf-8") as file:
                        data = json.load(file)
                    sessions.append(
                        {
                            "session_id": data.get("session_id"),
                            "title": data.get("title", "未命名对话"),
                            "timestamp": data.get("timestamp", 0),
                            "message_count": data.get("message_count", 0),
                            "local_system_mode": data.get("local_system_mode", "auto"),
                            "created_at": data.get("created_at", ""),
                        }
                    )
                except Exception:
                    continue

            sessions.sort(key=lambda item: item["timestamp"], reverse=True)
            return {"sessions": sessions}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"获取对话历史列表失败: {exc}")

    @router.get("/chat-history/{session_id}")
    async def get_smart_chat_history(session_id: str):
        try:
            chat_history_dir = deps.get_chat_history_dir()
            safe_session_id = re.sub(r'[:/\\*?"<>|\s]', "-", str(session_id))
            filepath = os.path.join(chat_history_dir, f"{safe_session_id}.json")
            if not os.path.exists(filepath):
                raise HTTPException(status_code=404, detail="会话不存在")
            with open(filepath, "r", encoding="utf-8") as file:
                return json.load(file)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"获取对话历史失败: {exc}")

    @router.delete("/chat-history/{session_id}")
    async def delete_smart_chat_history(session_id: str):
        try:
            chat_history_dir = deps.get_chat_history_dir()
            safe_session_id = re.sub(r'[:/\\*?"<>|\s]', "-", str(session_id))
            filepath = os.path.join(chat_history_dir, f"{safe_session_id}.json")
            deleted_count = 0
            if os.path.exists(filepath):
                os.remove(filepath)
                deleted_count = 1
            return {"success": True, "deleted_count": deleted_count, "session_id": session_id}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"删除对话历史失败: {exc}")

    app.include_router(router)
