"""跨会话记忆存储（移植自 openhanako 的 memory 工具设计）。

记忆持久化在 <项目根>/.worksurface-data/agent_memory.json，
结构：[{"content": "...", "tags": ["..."], "created_at": "iso"}]

提供 memory_save / memory_search 两个工具给 agent 使用，
并在每轮对话开始时按用户输入自动检索相关记忆注入 prompt。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

MAX_MEMORIES = 500
MAX_MEMORY_CONTENT_CHARS = 1000


class MemoryStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._memories: list[dict[str, Any]] = []
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            if self._path.is_file():
                data = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self._memories = [
                        item for item in data
                        if isinstance(item, dict) and str(item.get("content") or "").strip()
                    ]
        except Exception:
            self._memories = []

    def _persist(self) -> bool:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(self._memories[-MAX_MEMORIES:], ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            return True
        except Exception:
            return False

    def save(self, content: str, tags: Optional[list[str]] = None) -> tuple[bool, str]:
        self._load()
        normalized = str(content or "").strip()[:MAX_MEMORY_CONTENT_CHARS]
        if not normalized:
            return False, "记忆内容为空"
        for existing in self._memories:
            if existing.get("content") == normalized:
                return True, "该记忆已存在，无需重复保存"
        self._memories.append(
            {
                "content": normalized,
                "tags": [str(tag).strip() for tag in (tags or []) if str(tag).strip()][:8],
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        if not self._persist():
            return False, "记忆写入磁盘失败"
        return True, f"已记住（当前共 {len(self._memories)} 条记忆）"

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        self._load()
        normalized = str(query or "").strip().lower()
        if not normalized:
            return []
        bigrams = {normalized[i : i + 2] for i in range(len(normalized) - 1)}
        scored: list[tuple[int, int, dict[str, Any]]] = []
        for index, item in enumerate(self._memories):
            haystack = (
                str(item.get("content") or "") + " " + " ".join(item.get("tags") or [])
            ).lower()
            score = sum(1 for gram in bigrams if gram in haystack)
            if score > 0:
                # 同分时越新的记忆越靠前
                scored.append((score, index, item))
        scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        return [item for _, _, item in scored[:limit]]

    def count(self) -> int:
        self._load()
        return len(self._memories)


def render_memories_prompt(memories: list[dict[str, Any]]) -> str:
    """把检索到的记忆渲染为可注入 system prompt 的文本。"""
    if not memories:
        return ""
    lines = ["以下是与当前用户需求相关的历史记忆（用户偏好/既往任务），请在回答时参考："]
    for index, item in enumerate(memories, 1):
        tags = item.get("tags") or []
        tag_part = f"（标签：{', '.join(tags)}）" if tags else ""
        lines.append(f"{index}. {item.get('content')}{tag_part}")
    return "\n".join(lines)


__all__ = ["MemoryStore", "render_memories_prompt"]
