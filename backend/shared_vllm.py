from __future__ import annotations

import os
from typing import Any, Callable, Optional

import httpx


DEFAULT_VLLM_URL = "http://192.168.78.125:8000/v1"
DEFAULT_MODEL_ID = "qwen3.6-27b"


def get_configured_model_id() -> str:
    return (os.environ.get("VLLM_MODEL") or "").strip()


def resolve_model_id(model: Optional[str]) -> str:
    return (model or "").strip() or get_configured_model_id() or DEFAULT_MODEL_ID


def normalize_vllm_base_url(vllm_url: Optional[str] = None) -> str:
    raw = (vllm_url or DEFAULT_VLLM_URL).strip().rstrip("/")
    if not raw:
        raw = DEFAULT_VLLM_URL.rstrip("/")
    if raw.endswith("/models"):
        return raw[: -len("/models")]
    if raw.endswith("/chat/completions"):
        return raw[: -len("/chat/completions")]
    if raw.endswith("/completions"):
        return raw[: -len("/completions")]
    return raw


def build_vllm_models_url_candidates(vllm_url: Optional[str] = None) -> list[str]:
    base_url = normalize_vllm_base_url(vllm_url)
    candidates: list[str] = []
    if base_url.endswith("/v1"):
        candidates.append(f"{base_url}/models")
    else:
        candidates.append(f"{base_url}/v1/models")
        candidates.append(f"{base_url}/models")

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = candidate.rstrip("/")
        if normalized and normalized not in seen:
            seen.add(normalized)
            deduped.append(normalized)
    return deduped


async def resolve_model_id_async(
    model: Optional[str],
    vllm_url: Optional[str] = None,
    *,
    debug_emit: Callable[..., Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> str:
    specified = (model or "").strip()
    if specified:
        return specified

    configured_model = get_configured_model_id()
    if configured_model:
        return configured_model

    models_urls = build_vllm_models_url_candidates(vllm_url)
    if callable(debug_emit):
        debug_emit(
            "B",
            "shared_vllm.py:resolve_model_id_async",
            "开始解析模型列表地址",
            {"requested_vllm_url": vllm_url, "models_urls": models_urls},
        )
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            for models_url in models_urls:
                resp = await client.get(models_url)
                if callable(debug_emit):
                    debug_emit(
                        "B",
                        "shared_vllm.py:resolve_model_id_async",
                        "模型列表接口返回",
                        {"models_url": models_url, "status_code": resp.status_code},
                    )
                if resp.status_code != 200:
                    if callable(log):
                        log(f"[Model] 模型列表地址不可用: {models_url} -> HTTP {resp.status_code}")
                    continue
                payload = resp.json()
                models = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(models, list) and models:
                    first_id = str(models[0].get("id") or "").strip()
                    if first_id:
                        if callable(log):
                            log(f"[Model] 动态解析模型: {first_id} from {models_url}")
                        return first_id
    except Exception as exc:
        if callable(debug_emit):
            debug_emit(
                "B",
                "shared_vllm.py:resolve_model_id_async",
                "模型列表解析异常",
                {"requested_vllm_url": vllm_url, "error": str(exc)},
            )
        if callable(log):
            log(f"[Model] 动态获取模型失败，回退到默认模型: {exc}")
    return DEFAULT_MODEL_ID
