"""AI 地址抽取：把搜索引擎返回的杂乱网页文本交给项目 vLLM，抽取可核对的门店地址。"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime
from typing import Any, Dict, List

import httpx

from address_search import brand_tokens, foreign_province, normalize_province
from reasoning_utils import apply_reasoning_depth_settings
from shared_vllm import (
    DEFAULT_VLLM_URL,
    normalize_vllm_base_url,
    resolve_model_id_async,
)

AI_PROVIDER_LABEL = "AI 抽取"
AI_COOLDOWN_SECONDS = 180

# AI 服务不可用时进入冷却期，避免每张照片都重复等待超时
_AI_COOLDOWN_UNTIL = 0.0

SYSTEM_PROMPT = """你是连锁药店地址核对助手。你只能依据用户提供的网页证据抽取地址，禁止使用你自己的记忆，禁止猜测、拼接或补全门牌号。

判定规则：
1. 门店地址必须能在证据原文中找到，允许在开头省略“云南省/曲靖市”等行政区前缀。
2. 连锁品牌同名分店很多，必须与门店名中的分店名称一致；分店编号不同（如“官坡寺店”与“官坡寺二店”）视为不同门店，不能混用。分店工商状态为注销、吊销或停业不影响地址抽取。
3. 如果证据只写到街道、老地名、片区或小区而没有门牌号（如“曲靖市麒麟区官坡寺”），仍然返回证据中的写法，不要编造门牌号，也不要保留“一带”“附近”等含糊词，confidence 设为 low。
4. 如果证据里没有该门店的地址，address 返回空字符串。
5. 只输出一个 JSON 对象，不要输出解释、Markdown 代码块或多余文字。

输出格式：
{"address":"", "evidence":"证据原文中的地址片段", "source_index":1, "confidence":"high|medium|low", "reason":"简短说明"}"""


def _evidence_block_text(blocks: List[Dict[str, Any]]) -> str:
    lines: List[str] = []
    for index, block in enumerate(blocks, start=1):
        title = str(block.get("title") or "").strip()[:100]
        link = str(block.get("link") or "").strip()[:160]
        text = re.sub(r"\s+", " ", str(block.get("text") or "")).strip()[:1400]
        lines.append(f"[{index}] 来源：{block.get('engine_label') or ''}｜标题：{title}｜链接：{link}\n{text}")
    return "\n\n".join(lines)


def _parse_json_object(text: str) -> Dict[str, Any] | None:
    cleaned = re.sub(r"```(?:json)?", "", text or "").strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if not match:
        return None
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _address_core(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"[省市区县\s（）()、,，。;；\-—]", "", normalized)


_VAGUE_SUFFIX_RE = re.compile(r"(一带|附近|周边|片区|辖区)$")
_LOCALITY_TOKENS = (
    "街道", "社区", "村", "组", "镇", "乡", "寺", "庙", "屯", "寨", "坡", "湾", "坝",
)


def _ends_with_locality(address: str) -> bool:
    value = _VAGUE_SUFFIX_RE.sub("", (address or "").strip())
    return any(value.endswith(token) for token in _LOCALITY_TOKENS)


def _looks_like_address(address: str) -> bool:
    address = (address or "").strip()
    if len(address) < 6 or len(address) > 60:
        return False
    if "..." in address or "…" in address:
        return False
    if any(
        token in address
        for token in (
            "是一家", "成立于", "注册资本", "经营范围", "展开", "周末", "带孩子",
            "注销", "吊销", "停业", "隶属于", "该分店", "关注我们", "公众号",
        )
    ):
        return False
    if not any(token in address for token in ("省", "市", "区", "县", "州")):
        return False
    if _ends_with_locality(address):
        return True
    return any(
        token in address
        for token in ("路", "街", "巷", "大道", "村", "小区", "广场", "号", "楼", "幢", "栋", "铺", "市场", "大厦")
    )


SUGGEST_PROMPT = """你是连锁药店地址助手。请根据你的知识，给出指定药店分店最可能的真实地址，仅作为人工核实前的参考。
要求：
1. 只输出一个 JSON 对象，不要输出解释或 Markdown。
2. 即使该分店工商状态为注销、吊销或停业，也照常给出地址；只有确实无法确定时才返回空字符串。
3. 地址必须写到区县和道路，能确定门牌号时再写门牌号，不得编造门牌号；只知道老地名或片区时可以写到“区+地名”（如“曲靖市麒麟区官坡寺”），但不要使用“一带”“附近”这类含糊说法。
输出格式：{"address":"", "reason":"","confidence":"high|medium|low"}"""


HOLIDAY_PROMPT = """你是中国法定节假日查询助手。请查询并给出指定日期范围内国务院办公厅公布的放假与调休安排。
要求：
1. 只输出一个 JSON 对象，不要输出解释或 Markdown。
2. holidays 为范围内全部放假日（含调休连休），makeup_workdays 为因调休需要上班的周末。
3. 日期必须是 YYYY-MM-DD，且落在给定范围内；不确定的日期不要输出。
4. 完全无法确定时两个数组都返回空，并在 note 中说明原因。
输出格式：{"holidays":["YYYY-MM-DD"],"makeup_workdays":["YYYY-MM-DD"],"note":""}"""


async def ai_resolve_holidays(
    date_start: str,
    date_end: str,
    *,
    vllm_url: str | None = None,
    model: str | None = None,
) -> Dict[str, Any] | None:
    """联网核实日期范围内的法定节假日与调休上班日；返回 None 表示 AI 不可用。"""
    base_url = normalize_vllm_base_url(vllm_url or DEFAULT_VLLM_URL)
    try:
        model_id = await resolve_model_id_async(model, base_url)
        payload = apply_reasoning_depth_settings(
            {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": HOLIDAY_PROMPT},
                    {
                        "role": "user",
                        "content": f"日期范围：{date_start} 至 {date_end}\n请给出中国法定节假日和调休上班日。",
                    },
                ],
                "temperature": 0.0,
                "top_p": 0.9,
                "max_tokens": 400,
                "skip_special_tokens": True,
            },
            "off",
            include_reasoning=False,
        )
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=5.0)) as client:
            response = await client.post(f"{base_url}/chat/completions", json=payload)
            response.raise_for_status()
            message = response.json().get("choices", [{}])[0].get("message", {})
            output = str(message.get("content") or "").strip()
    except Exception:
        return None

    result = _parse_json_object(output)
    if not result:
        return None
    return {
        "holidays": _clean_date_list(result.get("holidays"), date_start, date_end),
        "makeup_workdays": _clean_date_list(result.get("makeup_workdays"), date_start, date_end),
        "note": str(result.get("note") or "").strip(),
    }


def _clean_date_list(values: Any, date_start: str, date_end: str) -> List[str]:
    """只保留落在日期范围内的合法 YYYY-MM-DD。"""
    try:
        start = datetime.strptime((date_start or "").strip(), "%Y-%m-%d").date()
        end = datetime.strptime((date_end or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return []
    cleaned: List[str] = []
    for value in values if isinstance(values, list) else []:
        text = str(value or "").strip()
        try:
            day = datetime.strptime(text, "%Y-%m-%d").date()
        except ValueError:
            continue
        if start <= day <= end and text not in cleaned:
            cleaned.append(text)
    return cleaned


async def ai_suggest_address(
    name: str,
    city: str,
    *,
    vllm_url: str | None = None,
    model: str | None = None,
) -> str:
    """检索完全失败时，让 AI 基于自身知识给出建议地址（不写入正式结果）。"""
    global _AI_COOLDOWN_UNTIL
    if time.time() < _AI_COOLDOWN_UNTIL:
        return ""

    base_url = normalize_vllm_base_url(vllm_url or DEFAULT_VLLM_URL)
    try:
        model_id = await resolve_model_id_async(model, base_url)
        payload = apply_reasoning_depth_settings(
            {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": SUGGEST_PROMPT},
                    {"role": "user", "content": f"门店：{name}\n城市：{city or '未指定'}"},
                ],
                "temperature": 0.0,
                "top_p": 0.9,
                "max_tokens": 300,
                "skip_special_tokens": True,
            },
            "off",
            include_reasoning=False,
        )
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=5.0)) as client:
            response = await client.post(f"{base_url}/chat/completions", json=payload)
            response.raise_for_status()
            message = response.json().get("choices", [{}])[0].get("message", {})
            output = str(message.get("content") or "").strip()
    except Exception:
        _AI_COOLDOWN_UNTIL = time.time() + AI_COOLDOWN_SECONDS
        return ""

    result = _parse_json_object(output)
    if not result:
        return ""
    address = _VAGUE_SUFFIX_RE.sub("", str(result.get("address") or "").strip())
    if not address or not _looks_like_address(address):
        return ""
    if normalize_province(city):
        # 省级检索范围：只排除明确写到其他省份的地址
        if foreign_province(address, city):
            return ""
    elif city:
        for match in re.finditer(r"([\u4e00-\u9fa5]{2,8}?)(?:市|州)", address):
            found = match.group(1)
            if city not in found and found not in {"云南", "自治", "中国"}:
                return ""
    return address


async def ai_extract_address(
    name: str,
    city: str,
    evidence_blocks: List[Dict[str, Any]],
    *,
    vllm_url: str | None = None,
    model: str | None = None,
) -> Dict[str, Any] | None:
    """让项目 vLLM 从证据中抽取地址；返回 None 表示证据不足或抽取结果不可信。"""
    global _AI_COOLDOWN_UNTIL
    blocks = [block for block in evidence_blocks if str(block.get("text") or "").strip()]
    if not blocks:
        return None
    if time.time() < _AI_COOLDOWN_UNTIL:
        return None

    base_url = normalize_vllm_base_url(vllm_url or DEFAULT_VLLM_URL)
    user_prompt = (
        f"门店名称：{name}\n"
        f"所在城市：{city or '未指定'}\n\n"
        f"网页证据：\n{_evidence_block_text(blocks[:8])}\n\n"
        "请按系统要求输出 JSON。"
    )

    try:
        model_id = await resolve_model_id_async(model, base_url)
        payload = apply_reasoning_depth_settings(
            {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.0,
                "top_p": 0.9,
                "max_tokens": 1200,
                "skip_special_tokens": True,
            },
            "off",
            include_reasoning=False,
        )
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=5.0)) as client:
            response = await client.post(f"{base_url}/chat/completions", json=payload)
            response.raise_for_status()
            message = response.json().get("choices", [{}])[0].get("message", {})
            output = str(
                message.get("content") or message.get("reasoning_content") or ""
            ).strip()
    except Exception:
        _AI_COOLDOWN_UNTIL = time.time() + AI_COOLDOWN_SECONDS
        return None

    result = _parse_json_object(output)
    if not result:
        return None

    address = _VAGUE_SUFFIX_RE.sub("", str(result.get("address") or "").strip())
    if not address or not _looks_like_address(address):
        return None

    combined = " ".join(str(block.get("text") or "") for block in blocks)
    if _address_core(address) not in _address_core(combined):
        # 地址核心片段必须能在证据中逐字找到，防止模型改写或编造
        return None

    brand = re.split(r"[（(]", name)[0].strip()
    if brand and not any(token in combined for token in brand_tokens(name)):
        return None
    if normalize_province(city):
        # 省级检索范围：只排除明确写到其他省份的地址
        if foreign_province(address, city):
            return None
    elif city:
        for match in re.finditer(r"([\u4e00-\u9fa5]{2,8}?)(?:市|州)", address):
            found = match.group(1)
            if city not in found and found not in {"云南", "自治", "中国"}:
                return None

    try:
        source_index = int(result.get("source_index") or 1) - 1
    except (TypeError, ValueError):
        source_index = 0
    source_index = max(0, min(source_index, len(blocks) - 1))
    source_block = blocks[source_index]

    confidence = str(result.get("confidence") or "medium").lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "medium"
    confidence_label = {"high": "高", "medium": "中", "low": "低"}[confidence]

    return {
        "address": address,
        "evidence": str(result.get("evidence") or address)[:200],
        "reason": str(result.get("reason") or "")[:200],
        "confidence": confidence_label,
        "source": str(source_block.get("title") or "")[:80] or AI_PROVIDER_LABEL,
        "source_url": str(source_block.get("link") or ""),
        "engine": str(source_block.get("engine") or ""),
        "engine_label": str(source_block.get("engine_label") or ""),
        "provider": AI_PROVIDER_LABEL,
        "ai": True,
    }
