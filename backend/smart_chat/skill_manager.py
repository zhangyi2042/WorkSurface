"""Skill 技能系统（移植自 openhanako core/skill-manager.ts 的设计）。

技能包是一个目录，内含 SKILL.md：
---
name: 技能名称
description: 一句话描述
keywords: 关键词1, 关键词2
---
<正文：注入到 system prompt 的技能指令>

发现路径（按优先级）：
1. <backend>/skills/            —— 内置技能
2. <项目根>/.worksurface-data/skills/ —— 用户安装的技能（install_skill 工具写入这里）

能力：扫描发现、按用户意图匹配、渲染注入 prompt、从本地目录安装新技能。
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class Skill:
    name: str
    description: str
    keywords: list[str] = field(default_factory=list)
    instructions: str = ""
    source_dir: str = ""
    builtin: bool = False

    def to_summary_line(self) -> str:
        origin = "内置" if self.builtin else "已安装"
        keywords = f"（关键词：{', '.join(self.keywords)}）" if self.keywords else ""
        return f"- {self.name} [{origin}]：{self.description or '无描述'}{keywords}"


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """解析 SKILL.md 的 --- frontmatter ---，返回 (meta, body)。"""
    normalized = (text or "").replace("\r\n", "\n")
    if not normalized.startswith("---"):
        return {}, normalized.strip()
    end = normalized.find("\n---", 3)
    if end == -1:
        return {}, normalized.strip()
    header = normalized[3:end].strip()
    body = normalized[end + 4 :].strip()
    meta: dict[str, str] = {}
    for line in header.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip().lower()] = value.strip()
    return meta, body


def _load_skill_from_dir(skill_dir: Path, *, builtin: bool) -> Optional[Skill]:
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return None
    try:
        text = skill_file.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    meta, body = _parse_frontmatter(text)
    name = meta.get("name") or skill_dir.name
    keywords = [
        item.strip()
        for item in re.split(r"[,，;；]", meta.get("keywords", "") or "")
        if item.strip()
    ]
    return Skill(
        name=name,
        description=meta.get("description", ""),
        keywords=keywords,
        instructions=body,
        source_dir=str(skill_dir),
        builtin=builtin,
    )


class SkillManager:
    def __init__(self, skill_roots: list[tuple[Path, bool]]) -> None:
        # skill_roots: [(目录, 是否内置)]
        self._skill_roots = skill_roots
        self._skills: dict[str, Skill] = {}
        self.reload()

    @classmethod
    def from_default_roots(cls, backend_dir: Path, project_root: Path) -> "SkillManager":
        return cls(
            [
                (backend_dir / "skills", True),
                (project_root / ".worksurface-data" / "skills", False),
            ]
        )

    def reload(self) -> None:
        skills: dict[str, Skill] = {}
        for root, builtin in self._skill_roots:
            if not root.is_dir():
                continue
            for child in sorted(root.iterdir()):
                if not child.is_dir():
                    continue
                skill = _load_skill_from_dir(child, builtin=builtin)
                if skill:
                    skills[skill.name] = skill
        self._skills = skills

    def list_skills(self) -> list[Skill]:
        return list(self._skills.values())

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(str(name or "").strip())

    def match(self, user_text: str, *, limit: int = 2) -> list[Skill]:
        """按关键词/名称/描述与用户输入的重合度匹配技能。"""
        normalized = str(user_text or "").strip().lower()
        if not normalized:
            return []
        scored: list[tuple[int, Skill]] = []
        for skill in self._skills.values():
            score = 0
            if skill.name.lower() in normalized:
                score += 3
            for keyword in skill.keywords:
                if keyword and keyword.lower() in normalized:
                    score += 2
            for token in re.split(r"[\s,，。/\\:：;；]+", normalized):
                if token and token in (skill.description or "").lower():
                    score += 1
            if score > 0:
                scored.append((score, skill))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [skill for _, skill in scored[:limit]]

    def render_skill_prompt(self, skills: list[Skill]) -> str:
        """把匹配到的技能渲染为可注入 system prompt 的文本。"""
        blocks: list[str] = []
        for skill in skills:
            if not skill.instructions:
                continue
            blocks.append(
                f"已加载技能「{skill.name}」：{skill.description}\n{skill.instructions}"
            )
        if not blocks:
            return ""
        return "当用户需求命中以下技能时，严格遵循技能说明执行：\n\n" + "\n\n".join(blocks)

    def install(self, source: str, name: str = "") -> tuple[bool, str, Optional[Skill]]:
        """从本地目录安装技能到用户技能目录。返回 (ok, message, skill)。"""
        source_dir = Path(str(source or "").strip())
        if not source_dir.is_dir():
            return False, f"技能源目录不存在：{source_dir}", None
        if not (source_dir / "SKILL.md").is_file():
            return False, f"技能源目录缺少 SKILL.md：{source_dir}", None
        skill_name = str(name or "").strip() or source_dir.name
        if not re.fullmatch(r"[A-Za-z0-9_\-一-鿿]+", skill_name):
            return False, f"技能名称不合法：{skill_name}", None
        target_root = next(
            (root for root, builtin in self._skill_roots if not builtin), None
        )
        if target_root is None:
            return False, "未配置用户技能安装目录", None
        target_dir = target_root / skill_name
        try:
            target_root.mkdir(parents=True, exist_ok=True)
            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.copytree(source_dir, target_dir)
        except Exception as exc:
            return False, f"安装技能失败：{exc}", None
        self.reload()
        return True, f"技能「{skill_name}」安装成功", self._skills.get(skill_name) or self.get(skill_name)


__all__ = ["Skill", "SkillManager"]
