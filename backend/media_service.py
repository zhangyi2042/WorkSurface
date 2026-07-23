"""ComfyUI + vLLM backed multimedia helpers."""
from __future__ import annotations

import asyncio
import copy
import json
import os
import random
import re
import time
from pathlib import Path
from typing import Any

import httpx

from runtime_paths import ensure_data_dir, get_resource_path
from document import (
    DEFAULT_VLLM_URL,
    apply_reasoning_depth_settings,
    build_vllm_models_url_candidates,
    normalize_vllm_base_url,
)

DEFAULT_COMFYUI_URL = "http://127.0.0.1:8189"

DEFAULT_RATIO_DIMENSIONS: dict[str, tuple[int, int]] = {
    "16:9": (1344, 768),
    "9:16": (768, 1344),
    "4:3": (1152, 864),
    "1:1": (1024, 1024),
}

PROMPT_EXPAND_SYSTEM_PROMPT = """你是一个专业的 AI 图像生成提示词优化专家。请根据用户提供的描述，将其扩写和优化成更详细、专业的图像生成提示词。

要求：
1. 保持用户的原始意图和核心内容
2. 适当添加视觉细节，如颜色、光影、构图、风格、镜头语言等
3. 使用适合图像生成模型理解的表达方式
4. 直接输出优化后的提示词，不要添加解释、标题或额外说明
5. 用户输入是中文时，输出保持中文
6. 长度适中，以可直接用于图像生成的提示词为目标

请直接输出优化后的提示词。"""

SUPPORTED_MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def get_generated_media_dir() -> Path:
    return ensure_data_dir("generated_media")


def _get_workflow_dir() -> Path:
    return get_resource_path("media_workflows")


def _workflow_path(mode: str) -> Path:
    if mode == "txt2img":
        file_name = "txt2img.json"
    elif mode == "img2img_multi":
        file_name = "qwen_image_edit_2511.json"
    else:
        file_name = "img2img.json"
    path = _get_workflow_dir() / file_name
    if not path.exists():
        raise FileNotFoundError(f"未找到工作流文件: {path}")
    return path


def _normalize_base_url(url: str | None, default: str) -> str:
    return normalize_vllm_base_url(url or default)


def _slugify(value: str, fallback: str = "media") -> str:
    cleaned = re.sub(r"[^\w\-]+", "_", (value or "").strip(), flags=re.UNICODE)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return (cleaned or fallback)[:48]


def _resolve_mode(mode: str | None, source_images: list[bytes] | None) -> str:
    normalized = (mode or "").strip().lower()
    if normalized in {"img2img", "image-to-image"}:
        return "img2img_multi" if source_images and len(source_images) > 1 else "img2img"
    if source_images:
        return "img2img_multi" if len(source_images) > 1 else "img2img"
    return "txt2img"


def _resolve_dimensions(ratio: str, width: int | None, height: int | None) -> tuple[int, int]:
    if isinstance(width, int) and width > 0 and isinstance(height, int) and height > 0:
        return width, height
    return DEFAULT_RATIO_DIMENSIONS.get((ratio or "").strip(), DEFAULT_RATIO_DIMENSIONS["16:9"])


_NEGATIVE_SEGMENT_PATTERNS = [
    re.compile(r"(?:不要|避免|禁止|别|不要有|不要出现|不出现|去掉|去除|去掉画面中的|去除画面中的)([^，。；;、\n]+)"),
    re.compile(r"(?:without|avoid|exclude|remove|no)\s+([^,.;\n]+)", re.IGNORECASE),
]


def _strip_extracted_negative_segments(text: str) -> str:
    cleaned = text
    for pattern in _NEGATIVE_SEGMENT_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"[，、；;]{2,}", "，", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"^[，、；;\s]+|[，、；;\s]+$", "", cleaned)
    return cleaned.strip()


def _extract_negative_constraints_from_prompt(text: str) -> tuple[str, list[str]]:
    source = (text or "").strip()
    if not source:
        return "", []

    extracted: list[str] = []
    for pattern in _NEGATIVE_SEGMENT_PATTERNS:
        for match in pattern.findall(source):
            value = str(match or "").strip(" ，。；;、\n\t")
            if value:
                extracted.append(value)

    cleaned_positive = _strip_extracted_negative_segments(source)
    # If the whole prompt is basically a negation request, keep the positive side neutral
    # and let the extracted constraints drive the exclusion logic.
    if not cleaned_positive:
        cleaned_positive = "保持主体自然、画面干净、构图稳定"

    deduped_constraints: list[str] = []
    seen: set[str] = set()
    for item in extracted:
        normalized = item.lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        deduped_constraints.append(item)

    return cleaned_positive, deduped_constraints


def _build_effective_prompts(
    *,
    mode: str,
    positive_prompt: str,
    negative_prompt: str,
) -> tuple[str, str]:
    extracted_positive, extracted_constraints = _extract_negative_constraints_from_prompt(positive_prompt)
    cleaned_positive = extracted_positive.strip()
    cleaned_negative = (negative_prompt or "").strip()
    if extracted_constraints:
        combined_constraints = ", ".join(extracted_constraints)
        cleaned_negative = ", ".join(filter(None, [cleaned_negative, combined_constraints]))

    if not cleaned_negative:
        return cleaned_positive, ""

    return cleaned_positive, cleaned_negative


def _load_workflow(mode: str) -> dict[str, Any]:
    with _workflow_path(mode).open("r", encoding="utf-8") as f:
        return json.load(f)


def _prepare_workflow(
    workflow: dict[str, Any],
    *,
    mode: str,
    positive_prompt: str,
    negative_prompt: str,
    width: int,
    height: int,
    uploaded_image_names: list[str] | None,
) -> tuple[dict[str, Any], int]:
    workflow_copy = copy.deepcopy(workflow)
    random_seed = random.randint(0, 2**63 - 1)
    has_negative_prompt = bool((negative_prompt or "").strip())

    if mode == "txt2img":
        positive_target_ids: set[str] = set()
        negative_target_ids: set[str] = set()

        for node in workflow_copy.values():
            if node.get("class_type") != "KSampler":
                continue
            inputs = node.get("inputs", {})
            positive_ref = inputs.get("positive")
            negative_ref = inputs.get("negative")
            if isinstance(positive_ref, list) and positive_ref:
                positive_target_ids.add(str(positive_ref[0]))
            if isinstance(negative_ref, list) and negative_ref:
                negative_target_ids.add(str(negative_ref[0]))

        for node_id, node in workflow_copy.items():
            class_type = node.get("class_type")
            inputs = node.get("inputs", {})

            if class_type == "CLIPTextEncode" and "text" in inputs:
                if str(node_id) in positive_target_ids:
                    inputs["text"] = positive_prompt
                elif str(node_id) in negative_target_ids:
                    inputs["text"] = negative_prompt

            if class_type == "EmptyLatentImage":
                inputs["width"] = width
                inputs["height"] = height

            if class_type == "KSampler":
                inputs["seed"] = random_seed

            if class_type == "SaveImage":
                prefix = str(inputs.get("filename_prefix", "ComfyUI"))
                inputs["filename_prefix"] = f"{prefix}_{random_seed}"

    elif mode == "img2img":
        positive_target_ids: set[str] = set()
        negative_target_ids: set[str] = set()

        for node in workflow_copy.values():
            if node.get("class_type") != "KSampler":
                continue
            inputs = node.get("inputs", {})
            positive_ref = inputs.get("positive")
            negative_ref = inputs.get("negative")
            if isinstance(positive_ref, list) and positive_ref:
                positive_target_ids.add(str(positive_ref[0]))
            if isinstance(negative_ref, list) and negative_ref:
                negative_target_ids.add(str(negative_ref[0]))

        for node_id, node in workflow_copy.items():
            class_type = node.get("class_type")
            inputs = node.get("inputs", {})

            if class_type in {"TextEncodeQwenImageEditPlus", "CLIPTextEncode"}:
                prompt_field = "prompt" if "prompt" in inputs else "text" if "text" in inputs else None
                if prompt_field:
                    if str(node_id) in positive_target_ids:
                        inputs[prompt_field] = positive_prompt
                    elif str(node_id) in negative_target_ids:
                        inputs[prompt_field] = negative_prompt
                        if class_type == "TextEncodeQwenImageEditPlus" and has_negative_prompt:
                            inputs.pop("vae", None)
                            inputs.pop("image1", None)
                            inputs.pop("image2", None)
                            inputs.pop("image3", None)

            if uploaded_image_names and class_type == "LoadImage":
                inputs["image"] = uploaded_image_names[0]

            if class_type == "KSampler":
                inputs["seed"] = random_seed
                if has_negative_prompt:
                    current_cfg = inputs.get("cfg", 1)
                    try:
                        numeric_cfg = float(current_cfg)
                    except (TypeError, ValueError):
                        numeric_cfg = 1.0
                    inputs["cfg"] = max(numeric_cfg, 1.8)

            if class_type == "SaveImage":
                prefix = str(inputs.get("filename_prefix", "ComfyUI"))
                inputs["filename_prefix"] = f"{prefix}_{random_seed}"
    else:
        positive_target_ids: set[str] = set()
        negative_target_ids: set[str] = set()
        multi_image_names = list(uploaded_image_names or [])
        if not multi_image_names:
            raise ValueError("多图编辑工作流缺少参考图片")

        while len(multi_image_names) < 3:
            multi_image_names.append(multi_image_names[-1])

        multi_image_names = multi_image_names[:3]
        load_image_node_ids = ["78", "106", "108"]

        for node in workflow_copy.values():
            if node.get("class_type") != "KSampler":
                continue
            inputs = node.get("inputs", {})
            positive_ref = inputs.get("positive")
            negative_ref = inputs.get("negative")
            if isinstance(positive_ref, list) and positive_ref:
                positive_target_ids.add(str(positive_ref[0]))
            if isinstance(negative_ref, list) and negative_ref:
                negative_target_ids.add(str(negative_ref[0]))

        for node_id, node in workflow_copy.items():
            class_type = node.get("class_type")
            inputs = node.get("inputs", {})

            if class_type == "TextEncodeQwenImageEditPlus":
                if str(node_id) in positive_target_ids and "prompt" in inputs:
                    inputs["prompt"] = positive_prompt
                elif str(node_id) in negative_target_ids and "prompt" in inputs:
                    inputs["prompt"] = negative_prompt
                    if has_negative_prompt:
                        inputs.pop("vae", None)
                        inputs.pop("image1", None)
                        inputs.pop("image2", None)
                        inputs.pop("image3", None)

            if class_type == "LoadImage" and node_id in load_image_node_ids:
                image_index = load_image_node_ids.index(node_id)
                inputs["image"] = multi_image_names[image_index]

            if class_type == "KSampler":
                inputs["seed"] = random_seed
                if has_negative_prompt:
                    current_cfg = inputs.get("cfg", 1)
                    try:
                        numeric_cfg = float(current_cfg)
                    except (TypeError, ValueError):
                        numeric_cfg = 1.0
                    inputs["cfg"] = max(numeric_cfg, 1.8)

            if class_type == "SaveImage":
                prefix = str(inputs.get("filename_prefix", "ComfyUI"))
                inputs["filename_prefix"] = f"{prefix}_{random_seed}"

    return workflow_copy, random_seed


def _extract_image_info(history_payload: dict[str, Any]) -> dict[str, str] | None:
    outputs = history_payload.get("outputs", {})
    if not isinstance(outputs, dict):
        return None

    for node_output in outputs.values():
        if not isinstance(node_output, dict):
            continue
        images = node_output.get("images")
        if not isinstance(images, list):
            continue
        for image in images:
            if not isinstance(image, dict) or not image.get("filename"):
                continue
            return {
                "filename": image["filename"],
                "subfolder": image.get("subfolder", ""),
                "type": image.get("type", "output"),
            }
    return None


def _candidate_output_names(mode: str, random_seed: int, prompt_id: str) -> list[str]:
    short_id = prompt_id[:8]
    names: list[str] = []

    if mode == "txt2img":
        names.extend(
            [
                f"ComfyUI_{random_seed}_00001_.png",
                f"ComfyUI_{random_seed}_00002_.png",
                f"ComfyUI_{random_seed}_00003_.png",
            ]
        )
    else:
        names.extend(
            [
                f"ComfyUI_{random_seed}_00001_.png",
                f"ComfyUI_{random_seed}_00002_.png",
                f"ComfyUI_{random_seed}_00003_.png",
            ]
        )

    names.extend(
        [
            f"wyAI-ComfyUI_{short_id}_.png",
            "wyAI-ComfyUI_00001_.png",
            "wyAI-ComfyUI_00002_.png",
            "wyAI-ComfyUI_00003_.png",
            f"ComfyUI_{short_id}_.png",
            "ComfyUI_00001_.png",
            "ComfyUI_00002_.png",
            "ComfyUI_00003_.png",
            f"WY-image_{short_id}_.png",
            "WY-image_00001_.png",
            "WY-image_00002_.png",
            "WY-image_00003_.png",
        ]
    )
    return names


async def _poll_for_generated_image(
    client: httpx.AsyncClient,
    comfyui_url: str,
    *,
    prompt_id: str,
    mode: str,
    random_seed: int,
    max_wait_seconds: int = 300,
    interval_seconds: int = 2,
) -> dict[str, str]:
    waited = 0
    while waited < max_wait_seconds:
        await asyncio.sleep(interval_seconds)
        waited += interval_seconds

        response = await client.get(f"{comfyui_url}/history/{prompt_id}", timeout=20.0)
        if response.status_code != 200:
            continue

        payload = response.json()
        if prompt_id not in payload:
            continue

        image_info = _extract_image_info(payload[prompt_id])
        if image_info:
            return image_info

        for filename in _candidate_output_names(mode, random_seed, prompt_id):
            head = await client.head(
                f"{comfyui_url}/view",
                params={"filename": filename, "subfolder": "", "type": "output"},
                timeout=10.0,
            )
            if head.status_code == 200:
                return {"filename": filename, "subfolder": "", "type": "output"}

        raise RuntimeError("ComfyUI 任务已完成，但未找到生成图片")

    raise TimeoutError(f"生成超时，已等待 {max_wait_seconds} 秒")


async def _download_generated_image(
    client: httpx.AsyncClient,
    comfyui_url: str,
    image_info: dict[str, str],
) -> bytes:
    response = await client.get(
        f"{comfyui_url}/view",
        params={
            "filename": image_info["filename"],
            "subfolder": image_info.get("subfolder", ""),
            "type": image_info.get("type", "output"),
        },
        timeout=60.0,
    )
    response.raise_for_status()
    return response.content


def _write_binary_file(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(content)


def _write_json_file(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _metadata_path_for_media(path: Path) -> Path:
    return path.with_suffix(".json")


def _build_library_item_from_path(path: Path) -> dict[str, Any]:
    stat = path.stat()
    metadata_path = _metadata_path_for_media(path)
    metadata: dict[str, Any] = {}
    if metadata_path.exists():
      try:
          with metadata_path.open("r", encoding="utf-8") as f:
              raw = json.load(f)
          if isinstance(raw, dict):
              metadata = raw
      except Exception:
          metadata = {}

    created_at = metadata.get("created_at")
    if not isinstance(created_at, str) or not created_at.strip():
        created_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(stat.st_mtime))

    return {
        "filename": path.name,
        "preview_url": f"/generated-media/{path.name}",
        "download_url": f"/generated-media/{path.name}",
        "created_at": created_at,
        "file_size": stat.st_size,
        "mode": metadata.get("mode") or "txt2img",
        "prompt": metadata.get("prompt") or "",
        "negative_prompt": metadata.get("negative_prompt") or "",
        "ratio": metadata.get("ratio") or "",
        "width": metadata.get("width") or 0,
        "height": metadata.get("height") or 0,
        "saved_output_path": metadata.get("saved_output_path") or "",
        "_sort_time": stat.st_mtime,
    }


def list_generated_media_library(limit: int = 200) -> list[dict[str, Any]]:
    output_dir = get_generated_media_dir()
    items: list[dict[str, Any]] = []
    for path in output_dir.iterdir():
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_MEDIA_SUFFIXES:
            continue
        items.append(_build_library_item_from_path(path))

    items.sort(key=lambda item: item.get("_sort_time", 0), reverse=True)
    trimmed = items[: max(limit, 1)]
    for item in trimmed:
        item.pop("_sort_time", None)
    return trimmed


def delete_generated_media_item(filename: str) -> bool:
    normalized_name = Path(filename or "").name
    if not normalized_name or normalized_name != (filename or ""):
        raise ValueError("无效的文件名")

    media_path = get_generated_media_dir() / normalized_name
    if not media_path.exists() or not media_path.is_file():
        return False

    metadata_path = _metadata_path_for_media(media_path)
    media_path.unlink()
    if metadata_path.exists() and metadata_path.is_file():
        metadata_path.unlink()
    return True


async def expand_media_prompt(
    prompt: str,
    vllm_url: str | None = None,
    model: str | None = None,
    reasoning_depth: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    max_tokens: int | None = None,
) -> str:
    original_prompt = (prompt or "").strip()
    if not original_prompt:
        raise ValueError("请输入需要扩写的提示词")

    base_url = _normalize_base_url(vllm_url, DEFAULT_VLLM_URL)

    async with httpx.AsyncClient(timeout=60.0) as client:
        actual_model = (model or "").strip()
        if not actual_model:
            model_payload = None
            for models_url in build_vllm_models_url_candidates(base_url):
                model_response = await client.get(models_url, timeout=20.0)
                if model_response.status_code != 200:
                    continue
                model_payload = model_response.json()
                break
            models = model_payload.get("data") if isinstance(model_payload, dict) else None
            if not isinstance(models, list) or not models:
                raise RuntimeError("vLLM 未返回可用模型")
            actual_model = str(models[0].get("id") or "").strip()
            if not actual_model:
                raise RuntimeError("vLLM 模型列表缺少模型 ID")

        request_payload = apply_reasoning_depth_settings(
            {
                "model": actual_model,
                "messages": [
                    {"role": "system", "content": PROMPT_EXPAND_SYSTEM_PROMPT},
                    {"role": "user", "content": f"请优化以下提示词：\n\n{original_prompt}"},
                ],
                "temperature": 0.7 if temperature is None else temperature,
                "top_p": top_p,
                "max_tokens": max_tokens,
            },
            reasoning_depth,
        )
        response = await client.post(
            f"{base_url}/chat/completions",
            json=request_payload,
            timeout=60.0,
        )
        response.raise_for_status()
        payload = response.json()

    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("vLLM 返回结果格式异常")

    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    expanded_prompt = str(content or "").strip()
    if not expanded_prompt:
        raise RuntimeError("vLLM 未返回可用提示词")
    return expanded_prompt


async def generate_media_asset(
    *,
    prompt: str,
    negative_prompt: str = "",
    media_type: str = "image",
    mode: str = "txt2img",
    ratio: str = "16:9",
    width: int | None = None,
    height: int | None = None,
    comfyui_url: str | None = None,
    output_dir: str | None = None,
    source_image_bytes_list: list[bytes] | None = None,
    source_image_names: list[str] | None = None,
    source_content_types: list[str | None] | None = None,
) -> dict[str, Any]:
    positive_prompt = (prompt or "").strip()
    if not positive_prompt:
        raise ValueError("请输入提示词")

    if (media_type or "image").strip().lower() != "image":
        raise ValueError("当前迁移版本仅支持图片生成")

    source_images = list(source_image_bytes_list or [])
    source_names = list(source_image_names or [])
    source_types = list(source_content_types or [])

    resolved_mode = _resolve_mode(mode, source_images)
    if resolved_mode in {"img2img", "img2img_multi"} and not source_images:
        raise ValueError("图生图模式需要上传参考图片")
    if resolved_mode == "img2img_multi" and len(source_images) < 2:
        raise ValueError("多图编辑工作流至少需要两张参考图片")

    resolved_width, resolved_height = _resolve_dimensions(ratio, width, height)
    normalized_comfyui_url = _normalize_base_url(comfyui_url, DEFAULT_COMFYUI_URL)
    workflow = _load_workflow(resolved_mode)
    effective_positive_prompt, effective_negative_prompt = _build_effective_prompts(
        mode=resolved_mode,
        positive_prompt=positive_prompt,
        negative_prompt=(negative_prompt or "").strip(),
    )

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(connect=15.0, read=300.0, write=300.0, pool=300.0),
    ) as client:
        uploaded_image_names: list[str] = []
        if resolved_mode in {"img2img", "img2img_multi"}:
            for index, source_image_bytes in enumerate(source_images):
                upload_response = await client.post(
                    f"{normalized_comfyui_url}/upload/image",
                    files={
                        "image": (
                            source_names[index] if index < len(source_names) and source_names[index] else f"source_{index + 1}.png",
                            source_image_bytes,
                            source_types[index] if index < len(source_types) and source_types[index] else "application/octet-stream",
                        )
                    },
                )
                upload_response.raise_for_status()
                upload_payload = upload_response.json()
                uploaded_image_names.append(
                    str(
                        upload_payload.get("name")
                        or (source_names[index] if index < len(source_names) else "")
                        or f"source_{index + 1}_{int(time.time())}.png"
                    )
                )

        prepared_workflow, random_seed = _prepare_workflow(
            workflow,
            mode=resolved_mode,
            positive_prompt=effective_positive_prompt,
            negative_prompt=effective_negative_prompt,
            width=resolved_width,
            height=resolved_height,
            uploaded_image_names=uploaded_image_names,
        )

        prompt_response = await client.post(
            f"{normalized_comfyui_url}/prompt",
            json={"prompt": prepared_workflow},
        )
        prompt_response.raise_for_status()
        prompt_payload = prompt_response.json()
        prompt_id = str(prompt_payload.get("prompt_id") or "").strip()
        if not prompt_id:
            raise RuntimeError("ComfyUI 未返回 prompt_id")

        image_info = await _poll_for_generated_image(
            client,
            normalized_comfyui_url,
            prompt_id=prompt_id,
            mode=resolved_mode,
            random_seed=random_seed,
        )
        image_bytes = await _download_generated_image(client, normalized_comfyui_url, image_info)

    suffix = Path(image_info["filename"]).suffix or ".png"
    prompt_slug = _slugify(positive_prompt, fallback=resolved_mode)
    timestamp = int(time.time() * 1000)
    local_file_name = f"{timestamp}_{prompt_slug}_{random_seed}{suffix}"
    created_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(timestamp / 1000))

    preview_path = get_generated_media_dir() / local_file_name
    _write_binary_file(preview_path, image_bytes)
    file_size = preview_path.stat().st_size

    saved_output_path = ""
    if output_dir and output_dir.strip():
        target_dir = Path(output_dir.strip())
        target_path = target_dir / local_file_name
        _write_binary_file(target_path, image_bytes)
        saved_output_path = str(target_path)

    metadata_payload = {
        "created_at": created_at,
        "mode": resolved_mode,
        "media_type": "image",
        "prompt": positive_prompt,
        "negative_prompt": (negative_prompt or "").strip(),
        "effective_prompt": effective_positive_prompt,
        "effective_negative_prompt": effective_negative_prompt,
        "ratio": ratio,
        "width": resolved_width,
        "height": resolved_height,
        "prompt_id": prompt_id,
        "file_size": file_size,
        "saved_output_path": saved_output_path,
        "comfyui_image": image_info,
    }
    _write_json_file(_metadata_path_for_media(preview_path), metadata_payload)

    return {
        "success": True,
        "mode": resolved_mode,
        "media_type": "image",
        "prompt": positive_prompt,
        "negative_prompt": (negative_prompt or "").strip(),
        "effective_prompt": effective_positive_prompt,
        "effective_negative_prompt": effective_negative_prompt,
        "ratio": ratio,
        "width": resolved_width,
        "height": resolved_height,
        "prompt_id": prompt_id,
        "preview_url": f"/generated-media/{local_file_name}",
        "download_url": f"/generated-media/{local_file_name}",
        "file_size": file_size,
        "saved_output_path": saved_output_path,
        "filename": local_file_name,
        "created_at": created_at,
        "comfyui_image": image_info,
    }
