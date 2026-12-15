from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel


class ChatHistoryRequest(BaseModel):
    session_id: str
    messages: list
    title: str = ""
    timestamp: int = 0
    summary_memory: str = ""
    summary_updated_at: int = 0
    local_system_mode: str = "auto"


@dataclass
class ChatHistoryRouteDeps:
    get_chat_history_dir: Any


def _safe_session_id(session_id: str) -> str:
    return re.sub(r'[:/\\*?"<>|\s]', "-", str(session_id))


def save_chat_history_record(chat_history_dir: str, request: ChatHistoryRequest) -> dict[str, Any]:
    raw_timestamp = int(request.timestamp or (datetime.now().timestamp() * 1000))
    if raw_timestamp < 100_000_000_000:
        timestamp_ms = raw_timestamp * 1000
        timestamp_sec = raw_timestamp
    else:
        timestamp_ms = raw_timestamp
        timestamp_sec = raw_timestamp // 1000

    filepath = os.path.join(chat_history_dir, f"{_safe_session_id(request.session_id)}.json")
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
    return {
        "success": True,
        "filepath": filepath,
        "message_count": len(request.messages),
    }


def list_chat_history_records(chat_history_dir: str) -> dict[str, list[dict[str, Any]]]:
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


def get_chat_history_record(chat_history_dir: str, session_id: str) -> dict[str, Any]:
    filepath = os.path.join(chat_history_dir, f"{_safe_session_id(session_id)}.json")
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="会话不存在")
    with open(filepath, "r", encoding="utf-8") as file:
        return json.load(file)


def delete_chat_history_record(chat_history_dir: str, session_id: str) -> dict[str, Any]:
    filepath = os.path.join(chat_history_dir, f"{_safe_session_id(session_id)}.json")
    deleted_count = 0
    if os.path.exists(filepath):
        os.remove(filepath)
        deleted_count = 1
    return {
        "success": True,
        "deleted_count": deleted_count,
        "session_id": session_id,
    }


def register_chat_history_routes(app: FastAPI, deps: ChatHistoryRouteDeps) -> None:
    router = APIRouter(tags=["chat-history"])

    @router.post("/chat-history/save")
    async def save_chat_history(request: ChatHistoryRequest):
        try:
            return save_chat_history_record(deps.get_chat_history_dir(), request)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"保存对话历史失败: {exc}")

    @router.get("/chat-history/list")
    async def list_chat_history():
        try:
            return list_chat_history_records(deps.get_chat_history_dir())
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"获取对话历史列表失败: {exc}")

    @router.get("/chat-history/{session_id}")
    async def get_chat_history(session_id: str):
        try:
            return get_chat_history_record(deps.get_chat_history_dir(), session_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"获取对话历史失败: {exc}")

    @router.delete("/chat-history/{session_id}")
    async def delete_chat_history(session_id: str):
        try:
            return delete_chat_history_record(deps.get_chat_history_dir(), session_id)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"删除对话历史失败: {exc}")

    app.include_router(router)
