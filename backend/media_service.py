"""ComfyUI + vLLM backed multimedia helpers."""
from __future__ import annotations

import asyncio
import base64
import copy
import csv
import io
import json
import os
import random
import re
import time
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps

from runtime_paths import ensure_data_dir, get_resource_path
from reasoning_utils import apply_reasoning_depth_settings
from shared_vllm import DEFAULT_VLLM_URL, build_vllm_models_url_candidates, normalize_vllm_base_url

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

SUPPORTED_MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif"}
SUPPORTED_BATCH_IMAGE_SUFFIXES = SUPPORTED_MEDIA_SUFFIXES | {".bmp"}

WATERMARK_REMOVAL_PROMPT = (
    "仅移除图片中可见的水印、logo、角标、时间戳或覆盖文字，"
    "保持原始主体、人物五官、服饰、背景、构图、光影、颜色、材质、清晰度和边缘细节完全不变，"
    "自然补全被遮挡区域，不新增任何元素，不改变任何非水印内容。"
)
WATERMARK_REMOVAL_NEGATIVE_PROMPT = (
    "改变人物, 改变脸部, 改变衣服, 改变姿势, 改变背景, 改变光影, 改变色彩, "
    "新增物体, 删除主体, 模糊, 失真, 过度修复, 涂抹痕迹, 风格变化"
)

CHECKIN_TEMPLATE_LABELS: dict[str, str] = {
    "template_a": "橙标卡片",
    "template_b": "绿标签到",
    "template_c": "大字时间",
    "template_d": "极简白字",
    "template_e": "夜景横条",
    "template_f": "蓝标记录",
}

WINDOWS_FONT_CANDIDATES_REGULAR = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\arial.ttf",
]

WINDOWS_FONT_CANDIDATES_BOLD = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\arial.ttf",
]

CHECKIN_TEMPLATE_DESIGN_WIDTH = 1080
CHECKIN_TEMPLATE_DESIGN_HEIGHT = 1440
CHECKIN_TEMPLATE_LAYOUTS: dict[str, dict[str, int]] = {
    "template_a": {
        "default_x": 46,
        "default_y": 58,
        "top_font": 66,
        "time_font": 122,
        "body_font": 56,
        "date_font": 36,
        "top_pad_x": 24,
        "top_pad_y": 12,
        "inner_gap": 20,
        "badge_inset": 7,
        "badge_pad_x": 24,
        "time_right_pad": 28,
        "top_radius": 24,
        "badge_radius": 16,
        "info_gap_y": 30,
        "line_width": 12,
        "line_radius": 6,
        "info_offset_x": 26,
        "text_gap": 18,
        "badge_text_offset_y": -1,
        "time_text_offset_y": -5,
        "location_offset_y": -1,
        "date_offset_y": -5,
    },
    "template_b": {
        "default_x": 50,
        "default_y": 52,
        "top_font": 64,
        "time_font": 118,
        "date_font": 82,
        "body_font": 86,
        "top_pad_x": 28,
        "top_pad_y": 16,
        "top_radius": 24,
        "chip_inset": 6,
        "chip_radius": 16,
        "chip_pad_left": 26,
        "chip_pad_right": 30,
        "check_size": 58,
        "check_stroke": 10,
        "check_gap": 18,
        "time_right_pad": 36,
        "line_gap": 30,
        "date_gap": 20,
        "location_line_gap": 8,
        "wrap_width": 980,
    },
    "template_c": {
        "default_x": 48,
        "default_y": 62,
        "time_font": 234,
        "date_font": 46,
        "location_font": 62,
        "line_width": 14,
        "line_radius": 5,
        "line_gap": 26,
        "date_gap": 12,
        "location_line_gap": 10,
        "wrap_width": 920,
        "time_offset_y": -1,
        "line_offset_x": 4,
        "line_offset_y": 6,
    },
    "template_d": {
        "default_x": 48,
        "default_y": 58,
        "time_font": 224,
        "date_font": 54,
        "location_font": 74,
        "badge_font": 56,
        "badge_side": 112,
        "badge_radius": 10,
        "info_gap_y": 22,
        "info_gap_x": 26,
        "line_gap": 10,
        "location_line_gap": 10,
        "wrap_width": 900,
        "time_offset_y": -1,
    },
    "template_e": {
        "default_y": 128,
        "time_font": 192,
        "info_font": 52,
        "info_gap_y": 44,
        "pin_radius": 16,
        "pin_stem_height": 28,
        "pin_stem_width": 6,
        "pin_gap_left": 26,
        "pin_gap_right": 36,
        "pin_offset_y": 2,
    },
    "template_f": {
        "default_x": 44,
        "default_y": 40,
        "title_font": 64,
        "time_font": 136,
        "body_font": 72,
        "title_padding_x": 30,
        "title_padding_y": 18,
        "time_padding_x": 30,
        "time_padding_y": 18,
        "title_radius": 14,
        "time_radius": 14,
        "block_gap_y": 0,
        "info_gap_y": 34,
        "location_gap_y": 22,
        "title_offset_y": -1,
        "time_offset_y": -5,
    },
}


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


def _sanitize_output_filename(value: str, fallback_stem: str, suffix: str) -> str:
    suffix = suffix or ".png"
    stem = re.sub(r'[\\/:*?"<>|]+', "_", (value or "").strip())
    stem = re.sub(r"\s+", " ", stem).strip().rstrip(".")
    if not stem:
        stem = fallback_stem
    if not stem.lower().endswith(suffix.lower()):
        stem = f"{stem}{suffix}"
    return stem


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


def _detect_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".png":
        return "image/png"
    if suffix in {".jpg", ".jpeg", ".jfif"}:
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    if suffix == ".gif":
        return "image/gif"
    if suffix == ".bmp":
        return "image/bmp"
    return "application/octet-stream"


def _read_image_size_from_bytes(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        return int(image.width), int(image.height)


FONT_FILE_SUFFIXES = {".ttf", ".ttc", ".otf"}
_FONT_LIST_CACHE: list[dict[str, str]] | None = None


def _font_dirs() -> list[Path]:
    dirs: list[Path] = []
    windir = os.environ.get("WINDIR", r"C:\Windows")
    dirs.append(Path(windir) / "Fonts")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        dirs.append(Path(local_appdata) / "Microsoft" / "Windows" / "Fonts")
    return [directory for directory in dirs if directory.is_dir()]


def _registry_font_display_names() -> dict[str, str]:
    """读取 Windows 字体注册表里的显示名（通常是中文名），按文件名小写建索引。"""
    try:
        import winreg
    except ImportError:
        return {}

    mapping: dict[str, str] = {}
    suffix_re = re.compile(r"\s*\((TrueType|OpenType|All Res|PostScript)\)\s*$", re.IGNORECASE)
    font_dirs = _font_dirs()
    for root, sub_key in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
    ):
        try:
            with winreg.OpenKey(root, sub_key) as key:
                index = 0
                while True:
                    try:
                        value_name, value, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    if not isinstance(value, str) or not value.strip():
                        continue
                    display = suffix_re.sub("", value_name).strip()
                    if not display:
                        continue
                    candidate = Path(value)
                    if not candidate.is_absolute():
                        for directory in font_dirs:
                            if (directory / candidate).exists():
                                candidate = directory / candidate
                                break
                    mapping.setdefault(str(candidate).lower(), display)
        except OSError:
            continue
    return mapping


def _font_supports_cjk(path: Path) -> bool:
    """只保留能显示中文的字体，避免水印文字变成方框。"""
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return True
    try:
        font = TTFont(str(path), fontNumber=0, lazy=True)
        try:
            for table in font["cmap"].tables:
                if table.isUnicode() and 0x4E2D in table.cmap:
                    return True
        finally:
            font.close()
    except Exception:
        return False
    return False


PREFERRED_FONT_KEYWORDS = (
    "Microsoft YaHei",
    "微软雅黑",
    "SimSun",
    "宋体",
    "SimHei",
    "黑体",
    "KaiTi",
    "楷体",
    "FangSong",
    "仿宋",
    "DengXian",
    "等线",
    "Noto Sans CJK",
    "Noto Serif CJK",
    "Source Han",
    "思源",
)


def list_installed_fonts() -> list[dict[str, str]]:
    """枚举本机已安装的中文字体（字体名 + 文件路径），供水印文字选择。"""
    global _FONT_LIST_CACHE
    if _FONT_LIST_CACHE is not None:
        return _FONT_LIST_CACHE
    registry_names = _registry_font_display_names()
    entries: dict[str, dict[str, str]] = {}
    for directory in _font_dirs():
        for path in sorted(directory.glob("*")):
            if path.suffix.lower() not in FONT_FILE_SUFFIXES:
                continue
            display = registry_names.get(str(path).lower(), "")
            style = ""
            if not display:
                try:
                    family, style = ImageFont.truetype(str(path), size=20).getname()
                except Exception:
                    continue
                display = (family or "").strip()
            display = display.split(" & ")[0].strip()
            if not display or not _font_supports_cjk(path):
                continue
            key = display.casefold()
            if key in entries:
                continue
            entries[key] = {"name": display, "style": style.strip(), "path": str(path)}

    def sort_key(item: dict[str, str]) -> tuple[int, str]:
        for index, keyword in enumerate(PREFERRED_FONT_KEYWORDS):
            if keyword.lower() in item["name"].lower():
                return (index, item["name"].lower())
        return (len(PREFERRED_FONT_KEYWORDS), item["name"].lower())

    fonts = sorted(entries.values(), key=sort_key)
    _FONT_LIST_CACHE = fonts
    return fonts


def _font_path_allowed(font_path: str) -> bool:
    """只允许使用系统字体目录里的字体文件。"""
    try:
        path = Path(font_path).resolve()
    except OSError:
        return False
    if path.suffix.lower() not in FONT_FILE_SUFFIXES or not path.is_file():
        return False
    for directory in _font_dirs():
        try:
            path.relative_to(directory.resolve())
            return True
        except ValueError:
            continue
    return False


def _select_font(
    size: int,
    *,
    bold: bool = False,
    font_path: str = "",
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path and _font_path_allowed(font_path):
        try:
            return ImageFont.truetype(font_path, size=size)
        except Exception:
            pass
    candidates = list(WINDOWS_FONT_CANDIDATES_BOLD if bold else WINDOWS_FONT_CANDIDATES_REGULAR)
    for font_path in candidates:
        if Path(font_path).exists():
            try:
                return ImageFont.truetype(font_path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _checkin_template_unit(width: int, height: int) -> float:
    return min(width / CHECKIN_TEMPLATE_DESIGN_WIDTH, height / CHECKIN_TEMPLATE_DESIGN_HEIGHT)


def _scale_design_value(value: int, unit: float, minimum: int = 1) -> int:
    return max(minimum, int(round(value * unit)))


def _font_line_height(font: ImageFont.ImageFont) -> int:
    getmetrics = getattr(font, "getmetrics", None)
    if callable(getmetrics):
        try:
            ascent, descent = getmetrics()
            return max(1, int(ascent + descent))
        except Exception:
            pass
    try:
        bbox = font.getbbox("Ag")
        return max(1, int(bbox[3] - bbox[1]))
    except Exception:
        return max(1, getattr(font, "size", 16))


def _font_size_px(font: ImageFont.ImageFont) -> int:
    size = getattr(font, "size", None)
    if isinstance(size, (int, float)) and size > 0:
        return max(1, int(round(size)))
    try:
        bbox = font.getbbox("Ag")
        return max(1, int(bbox[2] - bbox[1]))
    except Exception:
        return _font_line_height(font)


def _draw_text_with_optional_stroke(
    draw: ImageDraw.ImageDraw,
    position: tuple[float, float],
    text: str,
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    *,
    stroke_fill: tuple[int, int, int, int] | None = None,
    stroke_width: int = 0,
    spacing: int = 0,
) -> None:
    # Use a top-left anchor so exported PIL text follows the same coordinate
    # semantics as the Canvas preview. Without this, PIL treats y as an
    # ascender-based anchor and large fonts appear to "jump" vertically.
    kwargs: dict[str, Any] = {"font": font, "fill": fill, "anchor": "lt"}
    if stroke_fill is not None and stroke_width > 0:
        kwargs["stroke_fill"] = stroke_fill
        kwargs["stroke_width"] = stroke_width
    if "\n" in text:
        draw.multiline_text(position, text, spacing=spacing, **kwargs)
        return
    draw.text(position, text, **kwargs)


def _draw_check_mark(
    draw: ImageDraw.ImageDraw,
    *,
    x: float,
    y: float,
    size: float,
    fill: tuple[int, int, int, int],
    stroke_width: int,
) -> None:
    points = [
        (x, y + size * 0.55),
        (x + size * 0.28, y + size * 0.82),
        (x + size, y),
    ]
    draw.line(points, fill=fill, width=max(1, int(stroke_width)), joint="curve")


def _draw_pin_icon(
    draw: ImageDraw.ImageDraw,
    *,
    center_x: float,
    center_y: float,
    radius: int,
    stem_height: int,
    stem_width: int,
) -> None:
    draw.ellipse(
        [
            center_x - radius,
            center_y - radius,
            center_x + radius,
            center_y + radius,
        ],
        fill=(255, 0, 20, 255),
    )
    draw.line(
        [
            (center_x, center_y + radius - 2),
            (center_x, center_y + radius + stem_height),
        ],
        fill=(245, 245, 245, 250),
        width=max(1, stem_width),
    )
    highlight_radius = max(2, int(round(radius * 0.18)))
    draw.ellipse(
        [
            center_x - radius * 0.28 - highlight_radius,
            center_y - radius * 0.32 - highlight_radius,
            center_x - radius * 0.28 + highlight_radius,
            center_y - radius * 0.32 + highlight_radius,
        ],
        fill=(255, 255, 255, 245),
    )


def _persist_generated_media(
    *,
    image_bytes: bytes,
    suffix: str,
    filename_hint: str,
    output_dir: str | None,
    output_filename: str | None,
    metadata_payload: dict[str, Any],
) -> dict[str, Any]:
    timestamp = int(time.time() * 1000)
    unique_fragment = random.randint(1000, 9999)
    suffix = suffix or ".png"
    local_file_name = f"{timestamp}_{_slugify(filename_hint)}_{unique_fragment}{suffix}"
    created_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(timestamp / 1000))

    preview_path = get_generated_media_dir() / local_file_name
    _write_binary_file(preview_path, image_bytes)
    file_size = preview_path.stat().st_size

    saved_output_path = ""
    if output_dir and output_dir.strip():
        target_dir = Path(output_dir.strip())
        target_dir.mkdir(parents=True, exist_ok=True)
        target_name = _sanitize_output_filename(output_filename or local_file_name, _slugify(filename_hint), suffix)
        target_path = target_dir / target_name
        _write_binary_file(target_path, image_bytes)
        saved_output_path = str(target_path)

    payload = {
        **metadata_payload,
        "created_at": created_at,
        "file_size": file_size,
        "saved_output_path": saved_output_path,
    }
    _write_json_file(_metadata_path_for_media(preview_path), payload)

    return {
        "file_size": file_size,
        "saved_output_path": saved_output_path,
        "filename": local_file_name,
        "created_at": created_at,
        "preview_url": f"/generated-media/{local_file_name}",
        "download_url": f"/generated-media/{local_file_name}",
    }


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
        "template_id": metadata.get("template_id") or "",
        "template_label": metadata.get("template_label") or "",
        "source_filename": metadata.get("source_filename") or "",
        "source_path": metadata.get("source_path") or "",
        "location_text": metadata.get("location_text") or "",
        "date_text": metadata.get("date_text") or "",
        "time_text": metadata.get("time_text") or "",
        "position_x": metadata.get("position_x"),
        "position_y": metadata.get("position_y"),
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
    result_mode: str | None = None,
    filename_hint: str | None = None,
    output_filename: str | None = None,
    metadata_overrides: dict[str, Any] | None = None,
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
    display_mode = str(result_mode or resolved_mode)
    save_payload = _persist_generated_media(
        image_bytes=image_bytes,
        suffix=suffix,
        filename_hint=filename_hint or positive_prompt or resolved_mode,
        output_dir=output_dir,
        output_filename=output_filename,
        metadata_payload={
            "mode": display_mode,
            "media_type": "image",
            "prompt": positive_prompt,
            "negative_prompt": (negative_prompt or "").strip(),
            "effective_prompt": effective_positive_prompt,
            "effective_negative_prompt": effective_negative_prompt,
            "ratio": ratio,
            "width": resolved_width,
            "height": resolved_height,
            "prompt_id": prompt_id,
            "comfyui_image": image_info,
            **(metadata_overrides or {}),
        },
    )

    return {
        "success": True,
        "mode": display_mode,
        "media_type": "image",
        "prompt": positive_prompt,
        "negative_prompt": (negative_prompt or "").strip(),
        "effective_prompt": effective_positive_prompt,
        "effective_negative_prompt": effective_negative_prompt,
        "ratio": ratio,
        "width": resolved_width,
        "height": resolved_height,
        "prompt_id": prompt_id,
        "comfyui_image": image_info,
        **save_payload,
        **(metadata_overrides or {}),
    }


def _list_image_files_from_directory(source_dir: str) -> list[Path]:
    directory = Path((source_dir or "").strip())
    if not directory.exists() or not directory.is_dir():
        raise ValueError("原始图片路径不存在，或不是文件夹")
    files = [
        path
        for path in sorted(directory.iterdir())
        if path.is_file() and path.suffix.lower() in SUPPORTED_BATCH_IMAGE_SUFFIXES
    ]
    if not files:
        raise ValueError("该目录下未找到可处理的图片文件")
    return files


async def batch_remove_watermarks(
    *,
    source_dir: str,
    output_dir: str | None = None,
    comfyui_url: str | None = None,
) -> dict[str, Any]:
    image_paths = _list_image_files_from_directory(source_dir)
    target_dir = (output_dir or "").strip() or str(Path(source_dir) / "去水印结果")
    items: list[dict[str, Any]] = []

    for image_path in image_paths:
        image_bytes = image_path.read_bytes()
        width, height = _read_image_size_from_bytes(image_bytes)
        result = await generate_media_asset(
            prompt=WATERMARK_REMOVAL_PROMPT,
            negative_prompt=WATERMARK_REMOVAL_NEGATIVE_PROMPT,
            media_type="image",
            mode="img2img",
            ratio="1:1",
            width=width,
            height=height,
            comfyui_url=comfyui_url,
            output_dir=target_dir,
            source_image_bytes_list=[image_bytes],
            source_image_names=[image_path.name],
            source_content_types=[_detect_content_type(image_path)],
            result_mode="watermark_remove",
            filename_hint=f"{image_path.stem}_dewatermarked",
            output_filename=f"{image_path.stem}_dewatermarked.png",
            metadata_overrides={
                "ratio": "",
                "source_filename": image_path.name,
                "source_path": str(image_path),
            },
        )
        items.append(result)

    return {
        "success": True,
        "items": items,
        "count": len(items),
        "output_dir": target_dir,
        "source_dir": str(Path(source_dir)),
    }


def _measure_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    if "\n" in text:
        # Pillow 的 multiline_textbbox 不支持 anchor，多行时用默认锚点测量
        bbox = draw.multiline_textbbox((0, 0), text, font=font, spacing=0)
    else:
        bbox = draw.textbbox((0, 0), text, font=font, anchor="lt")
    return max(0, bbox[2] - bbox[0]), max(0, bbox[3] - bbox[1])


def _text_tokens(text: str) -> list[str]:
    """把连续的数字/英文保留成整体，避免门牌号被拆到两行。"""
    tokens: list[str] = []
    buffer = ""
    for char in text:
        if char.isascii() and (char.isalnum() or char in "-./#"):
            buffer += char
            continue
        if buffer:
            tokens.append(buffer)
            buffer = ""
        tokens.append(char)
    if buffer:
        tokens.append(buffer)
    return tokens


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    normalized = (text or "").strip()
    if not normalized:
        return [""]
    if max_width <= 0:
        return [normalized]
    lines: list[str] = []
    current = ""
    for token in _text_tokens(normalized):
        pieces = [token]
        if _measure_text(draw, token, font)[0] > max_width:
            # 超长的英文/数字串本身放不下一行时，退回逐字拆分
            pieces = list(token)
        for piece in pieces:
            if piece in "，。、；：！？）】》" and not current and lines:
                lines[-1] += piece
                continue
            candidate = f"{current}{piece}"
            if current and _measure_text(draw, candidate, font)[0] > max_width:
                lines.append(current)
                current = piece
            else:
                current = candidate
    if current:
        lines.append(current)
    return lines or [normalized]


def _weekday_label(date_text: str) -> str:
    normalized = (date_text or "").strip()
    if not normalized:
        return ""
    weekday_names = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    candidates = [
        normalized.replace(".", "-").replace("/", "-"),
        normalized.replace(".", "").replace("/", "").replace("-", ""),
    ]
    for candidate in candidates:
        try:
            if "-" in candidate:
                parsed = time.strptime(candidate, "%Y-%m-%d")
            else:
                parsed = time.strptime(candidate, "%Y%m%d")
            return weekday_names[parsed.tm_wday]
        except Exception:
            continue
    return ""


def _resolve_watermark_origin(
    *,
    width: int,
    height: int,
    group_width: int,
    group_height: int,
    default_x: int,
    default_y: int,
    position_x: float | None,
    position_y: float | None,
) -> tuple[int, int]:
    x = default_x
    y = default_y
    if position_x is not None:
        x = int(round(position_x * width))
    if position_y is not None:
        y = int(round(position_y * height))
    x = max(0, min(x, max(0, width - group_width)))
    y = max(0, min(y, max(0, height - group_height)))
    return x, y


def _render_checkin_watermark(
    *,
    image_bytes: bytes,
    template_id: str,
    date_text: str,
    time_text: str,
    location_text: str,
    position_x: float | None = None,
    position_y: float | None = None,
) -> tuple[bytes, int, int, str]:
    with Image.open(io.BytesIO(image_bytes)) as source:
        image = source.convert("RGBA")

    width, height = image.size
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    unit = _checkin_template_unit(width, height)
    location_value = (location_text or "").strip() or "定位地点未填写"
    date_value = (date_text or "").strip() or "2026-08-03"
    time_value = (time_text or "").strip() or "09:00"
    weekday_value = _weekday_label(date_value)
    date_display_dot = date_value.replace("-", ".").replace("/", ".")

    if template_id == "template_a":
        spec = CHECKIN_TEMPLATE_LAYOUTS["template_a"]
        default_x = _scale_design_value(spec["default_x"], unit, 18)
        default_y = _scale_design_value(spec["default_y"], unit, 18)
        top_font = _select_font(_scale_design_value(spec["top_font"], unit, 18), bold=True)
        time_font = _select_font(_scale_design_value(spec["time_font"], unit, 32), bold=True)
        body_font = _select_font(_scale_design_value(spec["body_font"], unit, 15))
        date_font = _select_font(_scale_design_value(spec["date_font"], unit, 13))
        top_pad_x = _scale_design_value(spec["top_pad_x"], unit, 8)
        top_pad_y = _scale_design_value(spec["top_pad_y"], unit, 4)
        inner_gap = _scale_design_value(spec["inner_gap"], unit, 6)
        badge_inset = _scale_design_value(spec["badge_inset"], unit, 2)
        badge_pad_x = _scale_design_value(spec["badge_pad_x"], unit, 6)
        time_right_pad = _scale_design_value(spec["time_right_pad"], unit, 8)
        badge_w, badge_h = _measure_text(draw, "打卡", top_font)
        time_w, time_h = _measure_text(draw, time_value, time_font)
        location_w, location_h = _measure_text(draw, location_value, body_font)
        date_w, date_h = _measure_text(draw, f"{date_display_dot} {weekday_value}".strip(), date_font)
        top_h = max(badge_h, time_h) + top_pad_y * 2
        badge_w_total = badge_w + badge_pad_x * 2 + badge_inset * 2
        top_w = badge_w_total + inner_gap + time_w + time_right_pad
        line_w = _scale_design_value(spec["line_width"], unit, 3)
        text_gap = _scale_design_value(spec["text_gap"], unit, 4)
        line_h = location_h + date_h + text_gap + 2
        info_offset_x = _scale_design_value(spec["info_offset_x"], unit, 8)
        info_w = line_w + info_offset_x + max(location_w, date_w)
        group_w = max(top_w, info_w)
        info_gap_y = _scale_design_value(spec["info_gap_y"], unit, 6)
        group_h = top_h + info_gap_y + line_h
        x, y = _resolve_watermark_origin(width=width, height=height, group_width=group_w, group_height=group_h, default_x=default_x, default_y=default_y, position_x=position_x, position_y=position_y)
        badge_y = y + max(0, (top_h - badge_h) // 2) + _scale_design_value(spec["badge_text_offset_y"], unit, -8)
        time_y = y + max(0, (top_h - time_h) // 2) + _scale_design_value(spec["time_text_offset_y"], unit, -8)
        draw.rounded_rectangle([x, y, x + top_w, y + top_h], radius=_scale_design_value(spec["top_radius"], unit, 4), fill=(255, 255, 255, 245))
        draw.rounded_rectangle([x + badge_inset, y + badge_inset, x + badge_w_total - badge_inset, y + top_h - badge_inset], radius=_scale_design_value(spec["badge_radius"], unit, 4), fill=(247, 182, 18, 255))
        _draw_text_with_optional_stroke(draw, (x + badge_inset + badge_pad_x, badge_y), "打卡", top_font, (18, 12, 0, 255))
        _draw_text_with_optional_stroke(draw, (x + badge_w_total + inner_gap, time_y), time_value, time_font, (28, 28, 28, 255))
        info_y = y + top_h + info_gap_y
        draw.rounded_rectangle([x + 2, info_y + 2, x + 2 + line_w, info_y + 2 + line_h], radius=_scale_design_value(spec["line_radius"], unit, 2), fill=(255, 187, 17, 255))
        _draw_text_with_optional_stroke(draw, (x + line_w + info_offset_x, info_y + _scale_design_value(spec["location_offset_y"], unit, -8)), location_value, body_font, (255, 255, 255, 248))
        _draw_text_with_optional_stroke(draw, (x + line_w + info_offset_x, info_y + location_h + text_gap + _scale_design_value(spec["date_offset_y"], unit, -8)), f"{date_display_dot} {weekday_value}".strip(), date_font, (236, 236, 236, 236))
    elif template_id == "template_b":
        spec = CHECKIN_TEMPLATE_LAYOUTS["template_b"]
        green_date_line = f"{date_display_dot} {weekday_value}".strip()
        default_x = _scale_design_value(spec["default_x"], unit, 18)
        default_y = _scale_design_value(spec["default_y"], unit, 18)
        top_font = _select_font(_scale_design_value(spec["top_font"], unit, 16), bold=True)
        time_font = _select_font(_scale_design_value(spec["time_font"], unit, 24))
        date_font = _select_font(_scale_design_value(spec["date_font"], unit, 16))
        body_font = _select_font(_scale_design_value(spec["body_font"], unit, 16))
        top_pad_y = _scale_design_value(spec["top_pad_y"], unit, 4)
        check_size = _scale_design_value(spec["check_size"], unit, 14)
        check_stroke = _scale_design_value(spec["check_stroke"], unit, 3)
        check_gap = _scale_design_value(spec["check_gap"], unit, 6)
        chip_pad_left = _scale_design_value(spec["chip_pad_left"], unit, 10)
        chip_pad_right = _scale_design_value(spec["chip_pad_right"], unit, 10)
        time_right_pad = _scale_design_value(spec["time_right_pad"], unit, 10)
        top_font_px = _font_size_px(top_font)
        time_font_px = _font_size_px(time_font)
        date_font_px = _font_size_px(date_font)
        body_font_px = _font_size_px(body_font)
        label_text = "打卡"
        label_w, _ = _measure_text(draw, label_text, top_font)
        time_w, _ = _measure_text(draw, time_value, time_font)
        top_h = max(top_font_px, time_font_px) + top_pad_y * 2
        chip_w = chip_pad_left + check_size + check_gap + label_w + chip_pad_right
        top_w = chip_w + time_w + time_right_pad * 2
        date_w, _ = _measure_text(draw, green_date_line, date_font)
        location_lines = _wrap_text(draw, location_value, body_font, _scale_design_value(spec["wrap_width"], unit, 160))
        date_h = date_font_px
        location_h = body_font_px
        location_w = max((_measure_text(draw, line, body_font)[0] for line in location_lines), default=0)
        group_w = max(top_w, date_w, location_w)
        line_gap = _scale_design_value(spec["line_gap"], unit, 6)
        date_gap = _scale_design_value(spec["date_gap"], unit, 2)
        location_line_gap = _scale_design_value(spec["location_line_gap"], unit, 1)
        group_h = top_h + line_gap + date_h + date_gap + len(location_lines) * (location_h + location_line_gap)
        x, y = _resolve_watermark_origin(width=width, height=height, group_width=group_w, group_height=group_h, default_x=default_x, default_y=default_y, position_x=position_x, position_y=position_y)
        draw.rounded_rectangle([x, y, x + top_w, y + top_h], radius=_scale_design_value(spec["top_radius"], unit, 4), fill=(255, 255, 255, 244))
        chip_inset = _scale_design_value(spec["chip_inset"], unit, 2)
        draw.rounded_rectangle(
            [x + chip_inset, y + chip_inset, x + chip_w - chip_inset, y + top_h - chip_inset],
            radius=_scale_design_value(spec["chip_radius"], unit, 4),
            fill=(25, 193, 171, 255),
        )
        _draw_check_mark(
            draw,
            x=x + chip_pad_left,
            y=y + (top_h - check_size) / 2 + _scale_design_value(2, unit, 1),
            size=check_size,
            fill=(255, 255, 255, 255),
            stroke_width=check_stroke,
        )
        _draw_text_with_optional_stroke(draw, (x + chip_pad_left + check_size + check_gap, y + (top_h - top_font_px) / 2 - 4), label_text, top_font, (255, 255, 255, 255))
        _draw_text_with_optional_stroke(draw, (x + top_w - time_right_pad - time_w, y + (top_h - time_font_px) / 2 - 6), time_value, time_font, (19, 194, 173, 255))
        text_y = y + top_h + line_gap
        _draw_text_with_optional_stroke(draw, (x, text_y), green_date_line, date_font, (248, 248, 248, 248))
        text_y += date_h + date_gap
        for line in location_lines:
            _draw_text_with_optional_stroke(draw, (x, text_y), line, body_font, (248, 248, 248, 248))
            text_y += location_h + location_line_gap
    elif template_id == "template_c":
        spec = CHECKIN_TEMPLATE_LAYOUTS["template_c"]
        display_line = f"{date_display_dot} {weekday_value}".strip()
        default_x = _scale_design_value(spec["default_x"], unit, 18)
        default_y = _scale_design_value(spec["default_y"], unit, 60)
        time_font = _select_font(_scale_design_value(spec["time_font"], unit, 36), bold=True)
        date_font = _select_font(_scale_design_value(spec["date_font"], unit, 18))
        location_font = _select_font(_scale_design_value(spec["location_font"], unit, 18))
        time_font_px = _font_size_px(time_font)
        date_font_px = _font_size_px(date_font)
        location_font_px = _font_size_px(location_font)
        time_w, _ = _measure_text(draw, time_value, time_font)
        date_w, _ = _measure_text(draw, display_line, date_font)
        location_lines = _wrap_text(draw, location_value, location_font, _scale_design_value(spec["wrap_width"], unit, 180))
        location_h = location_font_px
        location_w = max((_measure_text(draw, line, location_font)[0] for line in location_lines), default=0)
        line_w = _scale_design_value(spec["line_width"], unit, 3)
        line_gap = _scale_design_value(spec["line_gap"], unit, 6)
        date_gap = _scale_design_value(spec["date_gap"], unit, 2)
        location_line_gap = _scale_design_value(spec["location_line_gap"], unit, 2)
        group_w = max(time_w, date_w + line_w + line_gap, location_w + line_w + line_gap)
        group_h = time_font_px + line_gap + date_font_px + date_gap + len(location_lines) * (location_h + location_line_gap)
        x, y = _resolve_watermark_origin(width=width, height=height, group_width=group_w, group_height=group_h, default_x=default_x, default_y=default_y, position_x=position_x, position_y=position_y)
        _draw_text_with_optional_stroke(draw, (x, y + _scale_design_value(spec["time_offset_y"], unit, -8)), time_value, time_font, (255, 255, 255, 250), stroke_fill=(0, 0, 0, 64), stroke_width=1)
        line_top = y + time_font_px + line_gap
        line_offset_x = _scale_design_value(spec["line_offset_x"], unit, 1)
        line_offset_y = _scale_design_value(spec["line_offset_y"], unit, 2)
        draw.rounded_rectangle([x + line_offset_x, line_top + line_offset_y, x + line_offset_x + line_w, line_top + date_font_px + date_gap + len(location_lines) * (location_h + location_line_gap)], radius=_scale_design_value(spec["line_radius"], unit, 2), fill=(0, 170, 255, 255))
        _draw_text_with_optional_stroke(draw, (x + line_w + line_gap, line_top), display_line, date_font, (245, 245, 245, 244), stroke_fill=(0, 0, 0, 70), stroke_width=1)
        body_y = line_top + date_font_px + date_gap
        for index, line in enumerate(location_lines):
            _draw_text_with_optional_stroke(draw, (x + line_w + line_gap, body_y + index * (location_h + location_line_gap)), line, location_font, (245, 245, 245, 244), stroke_fill=(0, 0, 0, 70), stroke_width=1)
    elif template_id == "template_d":
        spec = CHECKIN_TEMPLATE_LAYOUTS["template_d"]
        default_x = _scale_design_value(spec["default_x"], unit, 18)
        default_y = _scale_design_value(spec["default_y"], unit, 18)
        time_font = _select_font(_scale_design_value(spec["time_font"], unit, 32), bold=True)
        date_font = _select_font(_scale_design_value(spec["date_font"], unit, 16))
        location_font = _select_font(_scale_design_value(spec["location_font"], unit, 16))
        badge_font = _select_font(_scale_design_value(spec["badge_font"], unit, 16), bold=True)
        display_line = f"{date_display_dot} {weekday_value}".strip()
        location_lines = _wrap_text(draw, location_value, location_font, _scale_design_value(spec["wrap_width"], unit, 180))
        time_font_px = _font_size_px(time_font)
        date_font_px = _font_size_px(date_font)
        location_font_px = _font_size_px(location_font)
        time_w, _ = _measure_text(draw, time_value, time_font)
        date_w, _ = _measure_text(draw, display_line, date_font)
        date_h = date_font_px
        line_h = location_font_px
        badge_side = _scale_design_value(spec["badge_side"], unit, 20)
        info_gap_x = _scale_design_value(spec["info_gap_x"], unit, 6)
        info_gap_y = _scale_design_value(spec["info_gap_y"], unit, 4)
        line_gap = _scale_design_value(spec["line_gap"], unit, 2)
        location_line_gap = _scale_design_value(spec["location_line_gap"], unit, 1)
        info_w = max(date_w, max((_measure_text(draw, line, location_font)[0] for line in location_lines), default=0))
        group_w = max(time_w, badge_side + info_gap_x + info_w)
        group_h = time_font_px + info_gap_y + max(badge_side, date_h + line_gap + len(location_lines) * (line_h + location_line_gap))
        x, y = _resolve_watermark_origin(width=width, height=height, group_width=group_w, group_height=group_h, default_x=default_x, default_y=default_y, position_x=position_x, position_y=position_y)
        shadow = (0, 0, 0, 74)
        _draw_text_with_optional_stroke(draw, (x, y + _scale_design_value(spec["time_offset_y"], unit, -8)), time_value, time_font, (255, 255, 255, 248), stroke_fill=shadow, stroke_width=1)
        info_y = y + time_font_px + info_gap_y
        draw.rounded_rectangle([x, info_y, x + badge_side, info_y + badge_side], radius=_scale_design_value(spec["badge_radius"], unit, 4), fill=(255, 36, 36, 255))
        _draw_text_with_optional_stroke(draw, (x + badge_side * 0.2, info_y + badge_side * 0.08), "打", badge_font, (255, 255, 255, 255))
        _draw_text_with_optional_stroke(draw, (x + badge_side * 0.2, info_y + badge_side * 0.48), "卡", badge_font, (255, 255, 255, 255))
        current_y = info_y
        info_x = x + badge_side + info_gap_x
        _draw_text_with_optional_stroke(draw, (info_x, current_y), display_line, date_font, (245, 245, 245, 244), stroke_fill=shadow, stroke_width=1)
        current_y += date_h + line_gap
        for line in location_lines:
            _draw_text_with_optional_stroke(draw, (info_x, current_y), line, location_font, (245, 245, 245, 244), stroke_fill=shadow, stroke_width=1)
            current_y += line_h + location_line_gap
    elif template_id == "template_e":
        spec = CHECKIN_TEMPLATE_LAYOUTS["template_e"]
        date_line = f"{date_display_dot} {weekday_value}".strip()
        time_font = _select_font(_scale_design_value(spec["time_font"], unit, 32), bold=True)
        info_font = _select_font(_scale_design_value(spec["info_font"], unit, 16))
        time_font_px = _font_size_px(time_font)
        info_font_px = _font_size_px(info_font)
        time_w, _ = _measure_text(draw, time_value, time_font)
        date_w, _ = _measure_text(draw, date_line, info_font)
        location_w, _ = _measure_text(draw, location_value, info_font)
        pin_radius = _scale_design_value(spec["pin_radius"], unit, 5)
        pin_stem_height = _scale_design_value(spec["pin_stem_height"], unit, 8)
        pin_stem_width = _scale_design_value(spec["pin_stem_width"], unit, 2)
        pin_visual_width = pin_radius * 2
        pin_gap_left = _scale_design_value(spec["pin_gap_left"], unit, 8)
        pin_gap_right = _scale_design_value(spec["pin_gap_right"], unit, 12)
        info_gap_y = _scale_design_value(spec["info_gap_y"], unit, 4)
        info_w = date_w + pin_gap_left + pin_visual_width + pin_gap_right + location_w
        group_w = max(time_w, info_w)
        group_h = time_font_px + info_font_px + pin_stem_height + info_gap_y
        default_x = max(_scale_design_value(24, unit, 12), (width - group_w) // 2)
        default_y = _scale_design_value(spec["default_y"], unit, 40)
        x, y = _resolve_watermark_origin(width=width, height=height, group_width=group_w, group_height=group_h, default_x=default_x, default_y=default_y, position_x=position_x, position_y=position_y)
        shadow = (0, 0, 0, 70)
        _draw_text_with_optional_stroke(draw, (x + (group_w - time_w) / 2, y), time_value, time_font, (255, 255, 255, 248), stroke_fill=shadow, stroke_width=1)
        line_x = x + (group_w - info_w) / 2
        line_y = y + time_font_px + info_gap_y
        _draw_text_with_optional_stroke(draw, (line_x, line_y), date_line, info_font, (245, 245, 245, 236), stroke_fill=shadow, stroke_width=1)
        pin_center_x = line_x + date_w + pin_gap_left + pin_radius
        pin_center_y = line_y + pin_radius + _scale_design_value(spec["pin_offset_y"], unit, 0)
        _draw_pin_icon(
            draw,
            center_x=pin_center_x,
            center_y=pin_center_y,
            radius=pin_radius,
            stem_height=pin_stem_height,
            stem_width=pin_stem_width,
        )
        _draw_text_with_optional_stroke(draw, (line_x + date_w + pin_gap_left + pin_visual_width + pin_gap_right, line_y), location_value, info_font, (245, 245, 245, 236), stroke_fill=shadow, stroke_width=1)
    else:
        spec = CHECKIN_TEMPLATE_LAYOUTS["template_f"]
        default_x = _scale_design_value(spec["default_x"], unit, 18)
        default_y = _scale_design_value(spec["default_y"], unit, 18)
        title_font = _select_font(_scale_design_value(spec["title_font"], unit, 16), bold=True)
        time_font = _select_font(_scale_design_value(spec["time_font"], unit, 24), bold=True)
        body_font = _select_font(_scale_design_value(spec["body_font"], unit, 16))
        title_padding_x = _scale_design_value(spec["title_padding_x"], unit, 6)
        title_padding_y = _scale_design_value(spec["title_padding_y"], unit, 4)
        time_padding_x = _scale_design_value(spec["time_padding_x"], unit, 8)
        time_padding_y = _scale_design_value(spec["time_padding_y"], unit, 4)
        title_font_px = _font_size_px(title_font)
        time_font_px = _font_size_px(time_font)
        body_font_px = _font_size_px(body_font)
        title_w, _ = _measure_text(draw, "打卡记录", title_font)
        time_w, _ = _measure_text(draw, time_value, time_font)
        display_line = f"{date_display_dot} {weekday_value}".strip()
        date_w, _ = _measure_text(draw, display_line, body_font)
        location_w, _ = _measure_text(draw, location_value, body_font)
        line_h = body_font_px
        title_box_w = title_w + title_padding_x * 2
        title_box_h = title_font_px + title_padding_y * 2
        time_box_w = time_w + time_padding_x * 2
        time_box_h = time_font_px + time_padding_y * 2
        block_w = max(title_box_w, time_box_w)
        group_w = max(block_w, date_w, location_w)
        block_gap_y = _scale_design_value(spec["block_gap_y"], unit, 3)
        info_gap_y = _scale_design_value(spec["info_gap_y"], unit, 4)
        location_gap_y = _scale_design_value(spec["location_gap_y"], unit, 4)
        group_h = title_box_h + block_gap_y + time_box_h + info_gap_y + line_h + location_gap_y + line_h
        x, y = _resolve_watermark_origin(width=width, height=height, group_width=group_w, group_height=group_h, default_x=default_x, default_y=default_y, position_x=position_x, position_y=position_y)
        draw.rounded_rectangle([x, y, x + block_w, y + title_box_h], radius=_scale_design_value(spec["title_radius"], unit, 4), fill=(44, 172, 255, 240))
        _draw_text_with_optional_stroke(draw, (x + title_padding_x, y + title_padding_y + _scale_design_value(spec["title_offset_y"], unit, -8)), "打卡记录", title_font, (255, 255, 255, 255))
        draw.rounded_rectangle([x, y + title_box_h + block_gap_y, x + block_w, y + title_box_h + block_gap_y + time_box_h], radius=_scale_design_value(spec["time_radius"], unit, 4), fill=(255, 255, 255, 244))
        _draw_text_with_optional_stroke(draw, (x + time_padding_x, y + title_box_h + block_gap_y + time_padding_y + _scale_design_value(spec["time_offset_y"], unit, -8)), time_value, time_font, (34, 34, 34, 255))
        _draw_text_with_optional_stroke(draw, (x, y + title_box_h + block_gap_y + time_box_h + info_gap_y), display_line, body_font, (245, 245, 245, 246))
        _draw_text_with_optional_stroke(draw, (x, y + title_box_h + block_gap_y + time_box_h + info_gap_y + line_h + location_gap_y), location_value, body_font, (245, 245, 245, 246))

    merged = Image.alpha_composite(image, overlay).convert("RGB")
    buffer = io.BytesIO()
    merged.save(buffer, format="PNG")
    return buffer.getvalue(), width, height, ".png"


async def batch_add_checkin_watermark(
    *,
    files: list[tuple[str, bytes]],
    template_id: str,
    date_text: str,
    time_text: str,
    location_text: str,
    position_x: float | None = None,
    position_y: float | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    if not files:
        raise ValueError("请先添加需要处理的图片")
    normalized_template = template_id if template_id in CHECKIN_TEMPLATE_LABELS else "template_a"
    target_dir = (output_dir or "").strip() or str(get_generated_media_dir() / "打卡水印导出")
    items: list[dict[str, Any]] = []

    for original_name, image_bytes in files:
        rendered_bytes, width, height, suffix = _render_checkin_watermark(
            image_bytes=image_bytes,
            template_id=normalized_template,
            date_text=date_text,
            time_text=time_text,
            location_text=location_text,
            position_x=position_x,
            position_y=position_y,
        )
        original_path = Path(original_name or "image.png")
        save_payload = _persist_generated_media(
            image_bytes=rendered_bytes,
            suffix=suffix,
            filename_hint=f"{original_path.stem}_checkin",
            output_dir=target_dir,
            output_filename=f"{original_path.stem}_checkin{suffix}",
            metadata_payload={
                "mode": "checkin_watermark",
                "media_type": "image",
                "prompt": "",
                "negative_prompt": "",
                "ratio": "",
                "width": width,
                "height": height,
                "template_id": normalized_template,
                "template_label": CHECKIN_TEMPLATE_LABELS[normalized_template],
                "source_filename": original_path.name,
                "date_text": date_text,
                "time_text": time_text,
                "location_text": location_text,
                "position_x": position_x,
                "position_y": position_y,
            },
        )
        items.append(
            {
                "success": True,
                "mode": "checkin_watermark",
                "media_type": "image",
                "prompt": "",
                "negative_prompt": "",
                "ratio": "",
                "width": width,
                "height": height,
                "prompt_id": "",
                "template_id": normalized_template,
                "template_label": CHECKIN_TEMPLATE_LABELS[normalized_template],
                "source_filename": original_path.name,
                "date_text": date_text,
                "time_text": time_text,
                "location_text": location_text,
                "position_x": position_x,
                "position_y": position_y,
                "comfyui_image": {"filename": "", "subfolder": "", "type": ""},
                **save_payload,
            }
        )

    return {
        "success": True,
        "items": items,
        "count": len(items),
        "output_dir": target_dir,
    }


async def batch_persist_checkin_watermark_exports(
    *,
    files: list[tuple[str, bytes]],
    template_id: str,
    date_text: str,
    time_text: str,
    location_text: str,
    source_filenames: list[str] | None = None,
    position_x: float | None = None,
    position_y: float | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    if not files:
        raise ValueError("请先添加需要处理的图片")

    normalized_template = template_id if template_id in CHECKIN_TEMPLATE_LABELS else "template_a"
    target_dir = (output_dir or "").strip() or str(get_generated_media_dir() / "打卡水印导出")
    normalized_source_names = source_filenames or []
    items: list[dict[str, Any]] = []

    for index, (rendered_name, image_bytes) in enumerate(files):
        try:
            with Image.open(io.BytesIO(image_bytes)) as exported_image:
                width, height = exported_image.size
        except Exception as exc:
            raise ValueError("导出的打卡水印图片无效，无法保存") from exc

        fallback_name = rendered_name or f"image_{index + 1}.png"
        provided_source_name = normalized_source_names[index].strip() if index < len(normalized_source_names) else ""
        source_name = provided_source_name or fallback_name
        source_path = Path(source_name)
        rendered_path = Path(fallback_name)
        suffix = rendered_path.suffix.lower() or ".png"
        filename_hint = f"{source_path.stem}_checkin"

        save_payload = _persist_generated_media(
            image_bytes=image_bytes,
            suffix=suffix,
            filename_hint=filename_hint,
            output_dir=target_dir,
            output_filename=f"{source_path.stem}_checkin{suffix}",
            metadata_payload={
                "mode": "checkin_watermark",
                "media_type": "image",
                "prompt": "",
                "negative_prompt": "",
                "ratio": "",
                "width": width,
                "height": height,
                "template_id": normalized_template,
                "template_label": CHECKIN_TEMPLATE_LABELS[normalized_template],
                "source_filename": source_path.name,
                "date_text": date_text,
                "time_text": time_text,
                "location_text": location_text,
                "position_x": position_x,
                "position_y": position_y,
            },
        )
        items.append(
            {
                "success": True,
                "mode": "checkin_watermark",
                "media_type": "image",
                "prompt": "",
                "negative_prompt": "",
                "ratio": "",
                "width": width,
                "height": height,
                "prompt_id": "",
                "template_id": normalized_template,
                "template_label": CHECKIN_TEMPLATE_LABELS[normalized_template],
                "source_filename": source_path.name,
                "date_text": date_text,
                "time_text": time_text,
                "location_text": location_text,
                "position_x": position_x,
                "position_y": position_y,
                "comfyui_image": {"filename": "", "subfolder": "", "type": ""},
                **save_payload,
            }
        )

    return {
        "success": True,
        "items": items,
        "count": len(items),
        "output_dir": target_dir,
    }


# ---------------------------------------------------------------------------
# 批量自定义水印：名单驱动 + 素材定位 + 时间范围
# ---------------------------------------------------------------------------

BATCH_WATERMARK_MODE = "batch_watermark"
DEFAULT_WATERMARK_TIME_FORMAT = "YYYY年MM月DD日 HH:mm"
_NAME_LIST_HEADER_TOKENS = (
    "文件名",
    "文件名称",
    "照片名",
    "照片名称",
    "图片名",
    "图片名称",
    "名单",
    "filename",
    "file name",
    "photo",
    "name",
)
_NAME_LIST_SUFFIXES = {".txt", ".csv", ".xlsx", ".xlsm"}


def _decode_name_list_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_time_cell(value: Any) -> tuple[datetime | None, bool, bool]:
    """返回 (时间, 是否缺少日期, 是否包含具体时分)。"""
    if isinstance(value, datetime):
        has_clock = value.time() != dt_time(0, 0)
        return value, False, has_clock
    if isinstance(value, date):
        return datetime.combine(value, dt_time(0, 0)), False, False

    text = _cell_text(value)
    if not text:
        return None, False, False

    normalized = text.replace("年", "-").replace("月", "-").replace("日", " ")
    normalized = normalized.replace("/", "-").replace(".", "-").replace("T", " ")
    normalized = re.sub(r"\s+", " ", normalized).strip()

    full_patterns = (
        ("%Y-%m-%d %H:%M:%S", True),
        ("%Y-%m-%d %H:%M", True),
        ("%Y-%m-%d", False),
        ("%m-%d %H:%M:%S", True),
        ("%m-%d %H:%M", True),
        ("%m-%d", False),
    )
    for pattern, has_clock in full_patterns:
        try:
            parsed = datetime.strptime(normalized, pattern)
        except ValueError:
            continue
        if pattern.startswith("%m"):
            parsed = parsed.replace(year=date.today().year)
        return parsed, False, has_clock

    for pattern in ("%H:%M:%S", "%H:%M"):
        try:
            parsed_time = datetime.strptime(normalized, pattern).time()
        except ValueError:
            continue
        return datetime.combine(date.today(), parsed_time), True, True

    return None, False, False


def _header_kind(value: Any) -> str:
    text = _cell_text(value).strip().lower().replace(" ", "")
    if not text:
        return ""
    if any(
        token in text
        for token in (
            "文件名称", "文件名", "filename", "图片名称", "图片文件名", "照片文件名",
            "照片名", "图片名",
        )
    ):
        return "filename"
    if any(token in text for token in ("地址", "地点")) or text in {"address", "location", "addr"}:
        return "address"
    if any(token in text for token in ("时间", "日期")) or text in {"date", "time", "datetime"}:
        return "time"
    # 执行人/序号/备注等列只是给用户看的，加水印时忽略，避免被当成文件名或时间
    if any(
        token in text
        for token in (
            "执行人", "执行人员", "负责人", "经办人", "拍摄人", "序号", "编号", "备注",
            "executor", "operator", "remark", "index", "no.",
        )
    ):
        return "ignore"
    return ""


def _find_name_list_header(rows: list[list[Any]]) -> tuple[int, list[str]]:
    for index, row in enumerate(rows[:10]):
        kinds = [_header_kind(cell) for cell in (row or [])]
        if "filename" in kinds:
            return index, kinds
        if "address" in kinds and "time" in kinds:
            return index, kinds
    return -1, []


def _looks_like_name_header(value: str) -> bool:
    normalized = (value or "").strip().lower()
    if not normalized:
        return False
    if re.search(r"\.(jpg|jpeg|jfif|png|webp|bmp|gif)$", normalized):
        return False
    return any(token in normalized for token in _NAME_LIST_HEADER_TOKENS)


def _split_name_list_line(line: str) -> tuple[str, str]:
    raw = (line or "").strip().lstrip("\ufeff")
    if not raw:
        return "", ""
    for separator in ("\t", ",", "，", ";", "；", "|"):
        if separator in raw:
            parts = [part.strip().strip('"').strip("'") for part in raw.split(separator)]
            parts = [part for part in parts if part]
            if parts:
                return parts[0], parts[1] if len(parts) > 1 else ""
    match = re.search(
        r"(\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2}日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?|\d{1,2}[-/月.]\d{1,2}日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?|\d{1,2}:\d{2}(?::\d{2})?)\s*$",
        raw,
    )
    if match and match.start() > 0:
        return raw[: match.start()].strip(), match.group(1).strip()
    return raw, ""


def _load_name_list_sheet_rows(filename: str, data: bytes) -> list[list[Any]]:
    suffix = Path(filename or "").suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的兜底提示
            raise ValueError("读取 Excel 名单需要安装 openpyxl") from exc
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            sheet = workbook.worksheets[0]
            return [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            workbook.close()

    text = _decode_name_list_text(data)
    if suffix == ".csv":
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t，；")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(io.StringIO(text), dialect)
        return [list(row) for row in reader]

    return [[line] for line in text.splitlines()]


_ADDRESS_CELL_HINTS = (
    "省", "市", "区", "县", "镇", "乡", "村", "路", "街", "巷", "号", "大道",
    "小区", "广场", "大厦", "商铺", "铺面", "市场", "园区",
)


def _looks_like_address_cell(value: Any) -> bool:
    text = _cell_text(value).strip()
    if len(text) < 6 or len(text) > 120 or text.isdigit():
        return False
    hits = sum(1 for token in _ADDRESS_CELL_HINTS if token in text)
    if hits >= 2:
        return True
    return "区" in text and any(token in text for token in ("路", "街", "巷", "号"))


def _infer_name_list_column(
    rows: list[list[Any]],
    start_index: int,
    header_kinds: list[str],
    detector: Any,
    *,
    minimum_ratio: float = 0.6,
    sample_limit: int = 30,
) -> int | None:
    """表头缺失或写错时，按列内容推断地址/时间列。"""
    samples = [row for row in rows[start_index : start_index + sample_limit] if row]
    width = max((len(row) for row in samples), default=0)
    best_index: int | None = None
    best_ratio = 0.0
    for column in range(width):
        if column < len(header_kinds) and header_kinds[column]:
            continue
        values = [row[column] for row in samples if column < len(row)]
        if not values:
            continue
        ratio = sum(1 for value in values if detector(value)) / len(values)
        if ratio >= minimum_ratio and ratio > best_ratio:
            best_index = column
            best_ratio = ratio
    return best_index


def _parse_name_list(filename: str, data: bytes) -> tuple[list[dict[str, Any]], bool]:
    """解析名单，返回 (记录列表, 是否包含地址列)。"""
    suffix = Path(filename or "").suffix.lower()
    if suffix and suffix not in _NAME_LIST_SUFFIXES:
        raise ValueError("照片名单仅支持 txt、csv、xlsx 格式")

    rows = _load_name_list_sheet_rows(filename, data)
    header_index, header_kinds = _find_name_list_header(rows)
    filename_index = header_kinds.index("filename") if "filename" in header_kinds else None
    address_index = header_kinds.index("address") if "address" in header_kinds else None
    time_index = header_kinds.index("time") if "time" in header_kinds else None
    start_index = header_index + 1 if header_index >= 0 else 0

    # 表头被改错或缺失时（如地址列标题被写成别的文字），按内容推断，避免整列地址被忽略
    def time_detector(value: Any) -> bool:
        return _parse_time_cell(value)[0] is not None

    if header_index >= 0:
        if address_index is None:
            address_index = _infer_name_list_column(
                rows, start_index, header_kinds, _looks_like_address_cell
            )
        if time_index is None:
            time_index = _infer_name_list_column(
                rows, start_index, header_kinds, time_detector
            )
    else:
        # 无表头时也按内容推断时间/地址列，不能按固定列序猜，否则名单多出“执行人”列就整列错位
        address_index = _infer_name_list_column(rows, 0, header_kinds, _looks_like_address_cell)
        time_index = _infer_name_list_column(rows, 0, header_kinds, time_detector)

    has_address_column = address_index is not None

    # 没有文件名称列时，名称取第一个既不是地址、时间，也不是执行人/序号等忽略列的那一列
    name_index = 0
    if filename_index is None:
        used_indexes = {index for index in (address_index, time_index) if index is not None}
        sample_width = max(
            (len(row) for row in rows[start_index : start_index + 30] if row), default=0
        )
        for column in range(sample_width):
            if column in used_indexes:
                continue
            if column < len(header_kinds) and header_kinds[column] in {
                "address",
                "time",
                "filename",
                "ignore",
            }:
                continue
            name_index = column
            break

    entries: list[dict[str, Any]] = []
    for row in rows[start_index:]:
        cells = list(row) if row else []

        if filename_index is not None:
            name_value: Any = cells[filename_index] if filename_index < len(cells) else ""
            time_value: Any = cells[time_index] if time_index is not None and time_index < len(cells) else ""
            address_value: Any = cells[address_index] if address_index is not None and address_index < len(cells) else ""
        elif suffix == ".txt" and len(cells) == 1:
            line_name, line_time = _split_name_list_line(_cell_text(cells[0]))
            name_value, time_value, address_value = line_name, line_time, ""
        else:
            name_value = cells[name_index] if name_index < len(cells) else ""
            time_value = cells[time_index] if time_index is not None and time_index < len(cells) else ""
            address_value = cells[address_index] if address_index is not None and address_index < len(cells) else ""

        name_text = _cell_text(name_value).strip().strip('"').strip("'")
        if not name_text or _looks_like_name_header(name_text):
            continue

        # 无表头时兼容“时间在前、文件名在后”的名单
        if header_index < 0:
            swapped_time, _, _ = _parse_time_cell(name_value)
            if swapped_time is not None and _parse_time_cell(time_value)[0] is None:
                name_value, time_value = time_value, name_value
                name_text = _cell_text(name_value).strip().strip('"').strip("'")
                if not name_text:
                    continue

        parsed_time, date_missing, has_clock = _parse_time_cell(time_value)
        entries.append(
            {
                "name": name_text,
                "time": parsed_time,
                "date_missing": date_missing,
                "has_clock": has_clock,
                "address": _cell_text(address_value).strip() if has_address_column else None,
            }
        )

    if not entries:
        raise ValueError("照片名单为空，或未识别到有效的照片文件名")
    return entries, has_address_column


def _scan_batch_photos(source_dir: str, excluded_dir: Path | None = None) -> list[Path]:
    directory = Path((source_dir or "").strip())
    if not directory.exists() or not directory.is_dir():
        raise ValueError("原始照片存放位置不存在，或不是文件夹")

    photos: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_BATCH_IMAGE_SUFFIXES:
            continue
        if path.name.startswith(".") or path.name.startswith("~$"):
            continue
        if excluded_dir is not None:
            try:
                path.resolve().relative_to(excluded_dir.resolve())
                continue
            except ValueError:
                pass
        photos.append(path)

    if not photos:
        raise ValueError("该目录下未找到可处理的照片文件")
    return photos


def _resolve_orientation(width: int, height: int) -> str:
    return "landscape" if width >= height else "portrait"


def get_batch_watermark_samples(source_dir: str) -> dict[str, Any]:
    """返回横版/竖版各一张真实照片的缩略预览，用于前端按实际画布定位。"""
    photos = _scan_batch_photos(source_dir)

    def build_sample(want_landscape: bool) -> dict[str, Any] | None:
        for photo_path in photos:
            try:
                with Image.open(photo_path) as raw:
                    image = ImageOps.exif_transpose(raw).convert("RGB")
                    width, height = image.size
                    if (width >= height) != want_landscape:
                        continue
                    image.thumbnail((960, 960), Image.LANCZOS)
                    buffer = io.BytesIO()
                    image.save(buffer, format="JPEG", quality=85, optimize=True)
                    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
                    return {
                        "filename": photo_path.name,
                        "width": width,
                        "height": height,
                        "data_url": f"data:image/jpeg;base64,{encoded}",
                    }
            except Exception:
                continue
        return None

    return {
        "landscape": build_sample(True),
        "portrait": build_sample(False),
    }


def render_batch_watermark_preview(
    *,
    source_dir: str,
    orientation: str,
    layout: dict[str, Any],
    materials: list[tuple[str, bytes]],
    name_list_filename: str = "",
    name_list_bytes: bytes | None = None,
) -> dict[str, Any]:
    """用真实照片和当前参数渲染一张预览图，确保预览与最终输出一致。"""
    if not isinstance(layout, dict):
        layout = {}
    want_landscape = orientation != "portrait"
    photos = _scan_batch_photos(source_dir)

    chosen: Path | None = None
    for photo_path in photos:
        try:
            with Image.open(photo_path) as probe:
                width, height = ImageOps.exif_transpose(probe).size
            if (width >= height) == want_landscape:
                chosen = photo_path
                break
        except Exception:
            continue
    if chosen is None:
        chosen = photos[0]

    material_configs = layout.get("materials") if isinstance(layout.get("materials"), list) else []
    loaded_materials: list[tuple[Image.Image, dict[str, Any]]] = []
    for index, (material_name, material_bytes) in enumerate(materials):
        if index >= len(material_configs):
            break
        try:
            with Image.open(io.BytesIO(material_bytes)) as raw_material:
                upright_material = ImageOps.exif_transpose(raw_material)
                loaded_materials.append((upright_material.convert("RGBA").copy(), material_configs[index] or {}))
        except Exception as exc:
            raise ValueError(f"水印素材无法读取：{material_name or index + 1}") from exc

    time_config = layout.get("time") if isinstance(layout.get("time"), dict) else {}
    time_enabled = bool(time_config.get("enabled"))
    show_clock = time_config.get("showClock", True) is not False
    time_format = str(time_config.get("format") or "")
    if not show_clock:
        time_format = _strip_clock_tokens(time_format)
    range_config = layout.get("range") if isinstance(layout.get("range"), dict) else {}
    start_date = _parse_range_date(range_config.get("start")) or date.today()
    sample_time = datetime.combine(start_date, dt_time(10, 30))
    time_text = _format_watermark_time(sample_time, time_format) if time_enabled else ""

    address_config = layout.get("address") if isinstance(layout.get("address"), dict) else {}
    address_text = (
        _cell_text(address_config.get("text")).strip() if bool(address_config.get("enabled")) else ""
    )

    if name_list_bytes:
        entries, has_address_column = _parse_name_list(name_list_filename, name_list_bytes)
        chosen_name = chosen.name.lower()
        chosen_stem = chosen.stem.lower()
        entry = next(
            (
                item
                for item in entries
                if Path(str(item.get("name") or "")).name.lower() in {chosen_name, chosen_stem}
            ),
            entries[0],
        )
        if bool(address_config.get("enabled")) and has_address_column:
            address_text = str(entry.get("address") or "").strip()
        entry_time = entry.get("time")
        if time_enabled and isinstance(entry_time, datetime):
            entry_format = time_format if entry.get("has_clock", True) else _strip_clock_tokens(time_format)
            time_text = _format_watermark_time(entry_time, entry_format)

    rendered_bytes, width, height, _, resolved_orientation = _render_custom_watermark_image(
        chosen.read_bytes(),
        materials=loaded_materials,
        time_text=time_text,
        time_config=time_config,
        address_text=address_text,
        address_config=address_config,
        source_suffix=chosen.suffix,
    )

    with Image.open(io.BytesIO(rendered_bytes)) as rendered:
        preview_image = rendered.convert("RGB")
        preview_image.thumbnail((1280, 1280), Image.LANCZOS)
        buffer = io.BytesIO()
        preview_image.save(buffer, format="JPEG", quality=88, optimize=True)

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return {
        "filename": chosen.name,
        "width": width,
        "height": height,
        "orientation": resolved_orientation,
        "data_url": f"data:image/jpeg;base64,{encoded}",
    }


def _unit_number(container: dict[str, Any], key: str, default: float) -> float:
    value = container.get(key, default)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if number == number else default


def _clamp_unit(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return min(max(value, minimum), maximum)


def _resolve_slot_origin(
    slot: dict[str, Any],
    canvas_width: int,
    canvas_height: int,
) -> tuple[int, int]:
    # 严格按照用户设置的归一化坐标定位，不因元素尺寸自动偏移
    x = _clamp_unit(_unit_number(slot, "x", 0.0)) * canvas_width
    y = _clamp_unit(_unit_number(slot, "y", 0.0)) * canvas_height
    return (
        int(round(min(max(x, 0.0), canvas_width - 1))),
        int(round(min(max(y, 0.0), canvas_height - 1))),
    )


def _layout_watermark_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    slot: dict[str, Any],
    canvas_size: tuple[int, int],
    default_font_ratio: float,
    *,
    min_y: int = 0,
    font_path: str = "",
) -> dict[str, Any]:
    """按照片短边比例计算字号；放不下先换行、再逐级缩小，保证不越界也不压住上一个元素。"""
    width, height = canvas_size
    base = min(width, height)
    origin_x, origin_y = _resolve_slot_origin(slot, width, height)
    base_font = max(6, int(round(_unit_number(slot, "fontSize", default_font_ratio) * base)))
    margin = max(6, int(round(width * 0.03)), int(round(base_font * 0.4)))
    min_font = max(6, int(round(base_font * 0.55)))
    font_size = base_font
    layout: dict[str, Any] = {}
    bottom_pad = max(2, int(round(base_font * 0.1)))
    while True:
        font = _select_font(font_size, bold=True, font_path=font_path)
        max_width = max(font_size, width - origin_x - margin)
        lines: list[str] = []
        for raw_line in str(text).splitlines() or [str(text)]:
            lines.extend(_wrap_text(draw, raw_line, font, max_width))
        lines = [line for line in lines if line] or [str(text)]
        spacing = max(2, int(round(font_size * 0.2)))
        line_height = _font_line_height(font)
        block_height = len(lines) * line_height + (len(lines) - 1) * spacing
        bottom_pad = max(2, int(round(font_size * 0.1)))
        layout = {
            "origin": (origin_x, max(origin_y, min_y)),
            "font": font,
            "lines": lines,
            "line_height": line_height,
            "spacing": spacing,
            "block_height": block_height,
            "font_size": font_size,
        }
        if layout["origin"][1] + block_height <= height - bottom_pad or font_size <= min_font:
            break
        font_size = max(min_font, int(round(font_size * 0.94)))

    if layout["origin"][1] + layout["block_height"] > height - bottom_pad:
        layout["origin"] = (
            layout["origin"][0],
            max(min_y, height - bottom_pad - layout["block_height"]),
        )
    return layout


def _draw_watermark_layout(
    draw: ImageDraw.ImageDraw,
    layout: dict[str, Any],
    color_value: Any,
    *,
    stroke_enabled: bool = True,
    stroke_color: Any = None,
) -> None:
    if not layout:
        return
    fill = _parse_hex_color(color_value, (255, 255, 255, 255))
    font = layout["font"]
    stroke_width = 0 if not stroke_enabled else max(1, int(round(layout["font_size"] / 22)))
    stroke_fill = _parse_hex_color(stroke_color, (0, 0, 0, 190))
    origin_x, origin_y = layout["origin"]
    for index, line in enumerate(layout["lines"]):
        _draw_text_with_optional_stroke(
            draw,
            (origin_x, origin_y + index * (layout["line_height"] + layout["spacing"])),
            line,
            font,
            fill,
            stroke_fill=stroke_fill,
            stroke_width=stroke_width,
        )


def _parse_range_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _cell_text(value)
    if not text:
        return None
    normalized = text.replace("年", "-").replace("月", "-").replace("日", " ").replace("/", "-").replace(".", "-").strip()
    for pattern in ("%Y-%m-%d", "%m-%d"):
        try:
            parsed = datetime.strptime(normalized, pattern)
        except ValueError:
            continue
        if pattern.startswith("%m"):
            parsed = parsed.replace(year=date.today().year)
        return parsed.date()
    return None


def _parse_range_clock(value: Any, fallback: dt_time) -> dt_time:
    text = _cell_text(value)
    if not text:
        return fallback
    for pattern in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(text, pattern).time()
        except ValueError:
            continue
    return fallback


def _random_datetime_in_range(range_config: dict[str, Any], rng: random.Random) -> datetime:
    start_date = _parse_range_date(range_config.get("start"))
    end_date = _parse_range_date(range_config.get("end"))
    if start_date is None or end_date is None:
        raise ValueError("请设置时间范围的开始日期和结束日期")
    if end_date < start_date:
        raise ValueError("时间范围的结束日期不能早于开始日期")

    daily_start = _parse_range_clock(range_config.get("dailyStart"), dt_time(9, 0))
    daily_end = _parse_range_clock(range_config.get("dailyEnd"), dt_time(18, 0))
    if daily_end <= daily_start:
        raise ValueError("每天的结束时间必须晚于开始时间")

    day = start_date + timedelta(days=rng.randint(0, (end_date - start_date).days))
    span_seconds = int(
        (
            datetime.combine(day, daily_end) - datetime.combine(day, daily_start)
        ).total_seconds()
    )
    offset = rng.randint(0, max(0, span_seconds))
    return datetime.combine(day, daily_start) + timedelta(seconds=offset)


def _strip_clock_tokens(pattern: str) -> str:
    stripped = re.sub(r"\s*H{1,2}[:：]m{1,2}(?:[:：]s{1,2})?", "", pattern or "")
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped or "YYYY年MM月DD日"


def _format_watermark_time(value: datetime, pattern: str) -> str:
    template = (pattern or "").strip() or DEFAULT_WATERMARK_TIME_FORMAT
    replacements = (
        ("YYYY", f"{value.year:04d}"),
        ("YY", f"{value.year % 100:02d}"),
        ("MM", f"{value.month:02d}"),
        ("DD", f"{value.day:02d}"),
        ("HH", f"{value.hour:02d}"),
        ("mm", f"{value.minute:02d}"),
        ("ss", f"{value.second:02d}"),
        ("M", str(value.month)),
        ("D", str(value.day)),
        ("H", str(value.hour)),
    )
    result = template
    for token, replacement in replacements:
        result = result.replace(token, replacement)
    return result


def _parse_hex_color(value: Any, fallback: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    text = _cell_text(value)
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", text)
    if not match:
        return fallback
    raw = match.group(1)
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), 255


def _apply_material_opacity(material: Image.Image, opacity: float) -> Image.Image:
    normalized = _clamp_unit(opacity)
    if normalized >= 0.999:
        return material
    alpha = material.getchannel("A").point(lambda value: int(value * normalized))
    adjusted = material.copy()
    adjusted.putalpha(alpha)
    return adjusted


def _encode_batch_watermark_output(image: Image.Image, source_suffix: str) -> tuple[bytes, str]:
    suffix = source_suffix.lower()
    buffer = io.BytesIO()
    if suffix in {".jpg", ".jpeg", ".jfif"}:
        image.convert("RGB").save(buffer, format="JPEG", quality=92, optimize=True)
        return buffer.getvalue(), ".jpg"
    if suffix == ".webp":
        image.save(buffer, format="WEBP", quality=92)
        return buffer.getvalue(), ".webp"
    image.save(buffer, format="PNG")
    return buffer.getvalue(), ".png"


def _render_custom_watermark_image(
    image_bytes: bytes,
    *,
    materials: list[tuple[Image.Image, dict[str, Any]]],
    time_text: str,
    time_config: dict[str, Any],
    address_text: str,
    address_config: dict[str, Any],
    source_suffix: str,
) -> tuple[bytes, int, int, str, str]:
    try:
        source = Image.open(io.BytesIO(image_bytes))
        source = ImageOps.exif_transpose(source)
        canvas = source.convert("RGBA")
    except Exception as exc:
        raise ValueError("照片文件无法读取或格式不受支持") from exc

    width, height = canvas.size
    orientation = _resolve_orientation(width, height)
    # 水印尺寸统一以短边为基准：不同分辨率/横竖版照片上，素材与文字的视觉比例保持一致
    base = min(width, height)

    for material, config in materials:
        slot = config.get(orientation) if isinstance(config.get(orientation), dict) else {}
        if not slot:
            continue
        scale_factor = _clamp_unit(1 + _unit_number(slot, "scale", 0.0) / 100, 0.0, 3.0)
        if scale_factor <= 0:
            continue
        width_ratio = _clamp_unit(_unit_number(slot, "width", 0.2), 0.01, 2.0)
        target_width = max(1, int(round(width_ratio * base * scale_factor)))
        if bool(config.get("lockAspect", True)):
            target_height = max(1, int(round(target_width * material.height / max(1, material.width))))
        else:
            height_ratio = _clamp_unit(_unit_number(slot, "height", width_ratio), 0.01, 2.0)
            target_height = max(1, int(round(height_ratio * base * scale_factor)))
        resized = material.resize((target_width, target_height), Image.LANCZOS)
        resized = _apply_material_opacity(resized, _unit_number(config, "opacity", 1.0))
        origin_x, origin_y = _resolve_slot_origin(slot, width, height)
        canvas.alpha_composite(resized, (origin_x, origin_y))

    text_blocks: list[tuple[int, str, dict[str, Any], str, float, dict[str, Any]]] = []
    time_slot = time_config.get(orientation) if isinstance(time_config.get(orientation), dict) else {}
    if address_text:
        address_slot = address_config.get(orientation) if isinstance(address_config.get(orientation), dict) else {}
        if address_slot:
            # 时间与地址共用同一个左边界：否则两张文字各自使用归一化 x，方向/照片不同就会出现左右错位
            if time_text and time_slot:
                address_slot = {
                    **address_slot,
                    "x": _unit_number(time_slot, "x", _unit_number(address_slot, "x", 0.0)),
                }
            text_blocks.append(
                (
                    _resolve_slot_origin(address_slot, width, height)[1],
                    "address",
                    address_slot,
                    address_text,
                    0.032,
                    address_config,
                )
            )
    if time_text:
        if time_slot:
            text_blocks.append(
                (
                    _resolve_slot_origin(time_slot, width, height)[1],
                    "time",
                    time_slot,
                    time_text,
                    0.035,
                    time_config,
                )
            )
    text_blocks.sort(key=lambda item: item[0])

    if text_blocks:
        draw = ImageDraw.Draw(canvas)
        gap = max(2, int(round(base * 0.006)))
        cursor = 0
        for _, _, slot, text, default_ratio, text_config in text_blocks:
            font_path = str(text_config.get("fontPath") or "").strip()
            layout = _layout_watermark_text(
                draw,
                text,
                slot,
                (width, height),
                default_ratio,
                min_y=cursor,
                font_path=font_path,
            )
            _draw_watermark_layout(
                draw,
                layout,
                text_config.get("color"),
                stroke_enabled=bool(text_config.get("strokeEnabled", True)),
                stroke_color=text_config.get("strokeColor") or "#000000",
            )
            cursor = layout["origin"][1] + layout["block_height"] + gap

    rendered_bytes, output_suffix = _encode_batch_watermark_output(canvas, source_suffix)
    return rendered_bytes, width, height, output_suffix, orientation


def _match_name_list_photos(
    entries: list[dict[str, Any]],
    photos: list[Path],
) -> tuple[list[tuple[Path, dict[str, Any]]], list[str]]:
    exact_index: dict[str, list[Path]] = {}
    stem_index: dict[str, list[Path]] = {}
    for path in photos:
        exact_index.setdefault(path.name.lower(), []).append(path)
        stem_index.setdefault(path.stem.lower(), []).append(path)

    matched: list[tuple[Path, dict[str, Any]]] = []
    unmatched: list[str] = []
    seen: set[Path] = set()

    for entry in entries:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        key = Path(name).name.lower()
        candidates = exact_index.get(key) or stem_index.get(Path(key).stem) or []
        if not candidates:
            unmatched.append(name)
            continue
        for path in candidates:
            if path in seen:
                continue
            seen.add(path)
            matched.append((path, entry))

    return matched, unmatched


async def batch_add_custom_watermark(
    *,
    source_dir: str,
    materials: list[tuple[str, bytes]],
    layout: dict[str, Any],
    name_list_filename: str = "",
    name_list_bytes: bytes | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    if not isinstance(layout, dict):
        layout = {}

    source_dir = (source_dir or "").strip()
    if not source_dir:
        raise ValueError("请先选择原始照片存放位置")

    material_configs = layout.get("materials") if isinstance(layout.get("materials"), list) else []
    time_config = layout.get("time") if isinstance(layout.get("time"), dict) else {}
    time_enabled = bool(time_config.get("enabled"))
    show_clock = time_config.get("showClock", True) is not False
    time_format = str(time_config.get("format") or "")
    if not show_clock:
        time_format = _strip_clock_tokens(time_format)
    range_config = layout.get("range") if isinstance(layout.get("range"), dict) else {}
    if not show_clock:
        range_config = {**range_config, "dailyStart": "00:00", "dailyEnd": "23:59"}

    address_config = layout.get("address") if isinstance(layout.get("address"), dict) else {}
    address_enabled = bool(address_config.get("enabled"))
    address_fallback_text = _cell_text(address_config.get("text")).strip() if address_enabled else ""

    if materials and len(materials) != len(material_configs):
        raise ValueError("水印素材配置与上传的素材图片数量不一致，请重新上传素材")
    if not materials and not time_enabled and not address_enabled:
        raise ValueError("请至少上传一个水印素材，或开启时间/地址水印")

    loaded_materials: list[tuple[Image.Image, dict[str, Any]]] = []
    for index, (material_name, material_bytes) in enumerate(materials):
        try:
            with Image.open(io.BytesIO(material_bytes)) as raw_material:
                upright_material = ImageOps.exif_transpose(raw_material)
                loaded_materials.append((upright_material.convert("RGBA").copy(), material_configs[index] or {}))
        except Exception as exc:
            raise ValueError(f"水印素材无法读取：{material_name or index + 1}") from exc

    target_dir = (output_dir or "").strip() or str(Path(source_dir) / "批量加水印结果")
    excluded_dir = Path(target_dir)
    if excluded_dir.resolve() == Path(source_dir).resolve():
        excluded_dir = None
    photos = _scan_batch_photos(source_dir, excluded_dir=excluded_dir)

    unmatched: list[str] = []
    if name_list_bytes:
        entries, has_address_column = _parse_name_list(name_list_filename, name_list_bytes)
        matched, unmatched = _match_name_list_photos(entries, photos)
        if not matched:
            raise ValueError("名单中的照片在所选目录中均未找到，请检查文件名或目录是否正确")
        photo_entries = matched
    else:
        has_address_column = False
        photo_entries = [
            (path, {"name": path.name, "time": None, "date_missing": False, "has_clock": True, "address": None})
            for path in photos
        ]

    rng = random.Random()
    items: list[dict[str, Any]] = []
    used_output_names: set[str] = set()
    portrait_count = 0
    landscape_count = 0

    for photo_path, entry in photo_entries:
        image_bytes = photo_path.read_bytes()
        entry_time = entry.get("time")
        if isinstance(entry_time, datetime):
            if entry.get("date_missing"):
                anchor = _random_datetime_in_range(range_config, rng)
                assigned_time = datetime.combine(anchor.date(), entry_time.time())
            else:
                assigned_time = entry_time
        elif time_enabled:
            assigned_time = _random_datetime_in_range(range_config, rng)
        else:
            assigned_time = None

        entry_time_format = time_format
        if isinstance(entry_time, datetime) and not entry.get("has_clock", True):
            entry_time_format = _strip_clock_tokens(time_format)
        time_text = (
            _format_watermark_time(assigned_time, entry_time_format)
            if time_enabled and assigned_time is not None
            else ""
        )

        if not address_enabled:
            photo_address_text = ""
        elif has_address_column:
            photo_address_text = str(entry.get("address") or "").strip()
        else:
            photo_address_text = address_fallback_text

        rendered_bytes, width, height, output_suffix, orientation = _render_custom_watermark_image(
            image_bytes,
            materials=loaded_materials,
            time_text=time_text,
            time_config=time_config,
            address_text=photo_address_text,
            address_config=address_config,
            source_suffix=photo_path.suffix,
        )

        if orientation == "portrait":
            portrait_count += 1
        else:
            landscape_count += 1

        output_name = f"{photo_path.stem}_watermark{output_suffix}"
        if output_name in used_output_names:
            counter = 2
            while f"{photo_path.stem}_watermark_{counter}{output_suffix}" in used_output_names:
                counter += 1
            output_name = f"{photo_path.stem}_watermark_{counter}{output_suffix}"
        used_output_names.add(output_name)

        save_payload = _persist_generated_media(
            image_bytes=rendered_bytes,
            suffix=output_suffix,
            filename_hint=f"{photo_path.stem}_watermark",
            output_dir=target_dir,
            output_filename=output_name,
            metadata_payload={
                "mode": BATCH_WATERMARK_MODE,
                "media_type": "image",
                "prompt": "",
                "negative_prompt": "",
                "ratio": "",
                "width": width,
                "height": height,
                "orientation": orientation,
                "source_filename": photo_path.name,
                "source_path": str(photo_path),
                "time_text": time_text,
                "address_text": photo_address_text,
                "material_count": len(loaded_materials),
                "watermark_layout": layout,
            },
        )
        items.append(
            {
                "success": True,
                "mode": BATCH_WATERMARK_MODE,
                "media_type": "image",
                "prompt": "",
                "negative_prompt": "",
                "ratio": "",
                "width": width,
                "height": height,
                "prompt_id": "",
                "orientation": orientation,
                "source_filename": photo_path.name,
                "source_path": str(photo_path),
                "time_text": time_text,
                "address_text": photo_address_text,
                "comfyui_image": {"filename": "", "subfolder": "", "type": ""},
                **save_payload,
            }
        )

    return {
        "success": True,
        "items": items,
        "count": len(items),
        "output_dir": target_dir,
        "source_dir": str(Path(source_dir)),
        "portrait_count": portrait_count,
        "landscape_count": landscape_count,
        "unmatched": unmatched[:50],
        "unmatched_count": len(unmatched),
    }
