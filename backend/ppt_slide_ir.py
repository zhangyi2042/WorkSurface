"""Slide IR normalization and deterministic PPT rendering."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Optional

from pptx import Presentation
from pptx.chart.data import CategoryChartData, ChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from runtime_paths import get_resource_path


EXPORT_FONT_NAME = "Microsoft YaHei"
SLIDE_WIDTH_INCHES = 13.333
SLIDE_HEIGHT_INCHES = 7.5

DEFAULT_STYLE_KEY = "business_blue"
DEFAULT_TITLE = "PPT 演示文稿"

PPT_TEMPLATE_REGISTRY: dict[str, str] = {
    "puteli_final": "ppt_templates/puteli_final.pptx",
}


THEME_REGISTRY: dict[str, dict[str, str]] = {
    "business_blue": {
        "theme_style": "海洋蓝",
        "background": "#F8FBFF",
        "surface": "#FFFFFF",
        "surface_alt": "#EAF3FF",
        "primary": "#2563EB",
        "accent": "#0EA5E9",
        "text": "#0F172A",
        "muted": "#475569",
        "border": "#BFDBFE",
    },
    "tech_blue": {
        "theme_style": "科技蓝",
        "background": "#0F172A",
        "surface": "#162033",
        "surface_alt": "#1E293B",
        "primary": "#38BDF8",
        "accent": "#818CF8",
        "text": "#E2E8F0",
        "muted": "#CBD5E1",
        "border": "#334155",
    },
    "minimal_gray": {
        "theme_style": "极简灰",
        "background": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "primary": "#475569",
        "accent": "#0F172A",
        "text": "#111827",
        "muted": "#6B7280",
        "border": "#CBD5E1",
    },
    "forest_green": {
        "theme_style": "森林绿",
        "background": "#F6FBF8",
        "surface": "#FFFFFF",
        "surface_alt": "#E7F6EC",
        "primary": "#15803D",
        "accent": "#10B981",
        "text": "#0F172A",
        "muted": "#475569",
        "border": "#BBF7D0",
    },
    "sunset_orange": {
        "theme_style": "日落橙",
        "background": "#FFF7ED",
        "surface": "#FFFFFF",
        "surface_alt": "#FFEDD5",
        "primary": "#EA580C",
        "accent": "#FB923C",
        "text": "#111827",
        "muted": "#4B5563",
        "border": "#FED7AA",
    },
    "violet": {
        "theme_style": "紫罗兰",
        "background": "#FAF5FF",
        "surface": "#FFFFFF",
        "surface_alt": "#F3E8FF",
        "primary": "#7C3AED",
        "accent": "#A855F7",
        "text": "#1F2937",
        "muted": "#6B7280",
        "border": "#DDD6FE",
    },
    "sakura_pink": {
        "theme_style": "樱花粉",
        "background": "#FDF2F8",
        "surface": "#FFFFFF",
        "surface_alt": "#FCE7F3",
        "primary": "#DB2777",
        "accent": "#F472B6",
        "text": "#4A044E",
        "muted": "#831843",
        "border": "#FBCFE8",
    },
    "python_dark": {
        "theme_style": "Python深色",
        "background": "#0B1120",
        "surface": "#0F1A2E",
        "surface_alt": "#16243B",
        "primary": "#306998",
        "accent": "#FFD43B",
        "text": "#E6EDF7",
        "muted": "#9FB2CC",
        "border": "#27476D",
    },
}


LAYOUT_KEYS = {
    "cover_center",
    "section_divider",
    "agenda_grid",
    "bullet_list",
    "two_column",
    "comparison_split",
    "cards_three",
    "quadrant_analysis",
    "risk_action",
    "recommendation_stack",
    "timeline_flow",
    "process_flow",
    "metric_cards",
    "image_focus",
    "closing",
}

COMPONENT_TYPES = {
    "bullet_list",
    "paragraph",
    "metric_cards",
    "quote",
    "image_placeholder",
    "tag_list",
}

DOCUMENT_ALLOWED_FIELDS = {
    "title",
    "style_key",
    "theme_key",
    "theme_style",
    "design_style",
    "slide_ir",
    "slides",
    "plan_manifest",
    "total_slides",
}

SLIDE_ALLOWED_FIELDS = {
    "page",
    "page_type",
    "layout_key",
    "layout_type",
    "style_key",
    "title",
    "heading",
    "subtitle",
    "notes",
    "bullets",
    "content_points",
    "points",
    "narrative",
    "summary",
    "core_info",
    "visual_focus",
    "visual_elements",
    "emphasis",
    "components",
    "metrics",
    "highlight_metrics",
    "metric_cards",
    "quote",
    "quote_text",
    "quote_author",
    "tags",
    "tag_list",
    "image_intent",
    "image_label",
}


def normalize_slide_ir_document(payload: Any, plan_manifest: Optional[dict] = None) -> dict:
    """Normalize model output into a constrained slide IR document."""

    source = payload if isinstance(payload, dict) else {}
    manifest = plan_manifest if isinstance(plan_manifest, dict) else source.get("plan_manifest")
    manifest = manifest if isinstance(manifest, dict) else None

    raw_slides = _extract_raw_slide_ir(source)
    manifest_slides = manifest.get("slides", []) if isinstance(manifest, dict) else []
    if not raw_slides and isinstance(manifest_slides, list):
        raw_slides = [{"page": item.get("page")} for item in manifest_slides if isinstance(item, dict)]

    style_key = _infer_style_key_from_content(source, raw_slides, manifest_slides)
    theme = THEME_REGISTRY.get(style_key, THEME_REGISTRY[DEFAULT_STYLE_KEY])

    manifest_index = {
        int(item.get("page")): item
        for item in manifest_slides
        if isinstance(item, dict) and isinstance(item.get("page"), int)
    }

    expected_total = 0
    if isinstance(manifest, dict) and isinstance(manifest.get("total_slides"), int):
        expected_total = max(0, int(manifest.get("total_slides") or 0))
    if expected_total <= 0:
        expected_total = len(raw_slides)

    raw_slides_by_page: dict[int, dict] = {}
    raw_page_order: list[int] = []
    raw_has_explicit_pages = False
    for idx, raw_slide in enumerate(raw_slides, start=1):
        page_value = raw_slide.get("page") if isinstance(raw_slide, dict) else None
        if isinstance(page_value, int) and page_value > 0:
            raw_has_explicit_pages = True
        page = page_value if isinstance(page_value, int) and page_value > 0 else idx
        if page not in raw_slides_by_page and isinstance(raw_slide, dict):
            raw_slides_by_page[page] = raw_slide
            raw_page_order.append(page)

    missing_pages: set[int] = set()
    for page in range(1, expected_total + 1):
        has_direct_slide = page in raw_slides_by_page
        has_index_fallback = (
            not raw_has_explicit_pages
            and page - 1 < len(raw_slides)
            and isinstance(raw_slides[page - 1], dict)
        )
        if not has_direct_slide and not has_index_fallback:
            missing_pages.add(page)

    normalized_slides = []
    page_validations = []
    for page in range(1, expected_total + 1):
        raw_slide = raw_slides_by_page.get(page)
        if (
            raw_slide is None
            and not raw_has_explicit_pages
            and page - 1 < len(raw_slides)
            and isinstance(raw_slides[page - 1], dict)
        ):
            raw_slide = raw_slides[page - 1]
        if raw_slide is None:
            raw_slide = {}
        manifest_slide = manifest_index.get(page)
        normalized_slide = _normalize_single_slide(
            raw_slide,
            page=page,
            default_style_key=style_key,
            manifest_slide=manifest_slide,
            total_hint=expected_total,
        )
        page_validation = _build_page_validation(
            raw_slide=raw_slide,
            normalized_slide=normalized_slide,
            manifest_slide=manifest_slide,
            page=page,
            was_missing=(page in missing_pages),
        )
        normalized_slide["validation"] = page_validation
        normalized_slides.append(normalized_slide)
        page_validations.append(page_validation)

    title = _as_non_empty_str(source.get("title"))
    if not title and isinstance(manifest_slides, list) and manifest_slides:
        title = _as_non_empty_str(manifest_slides[0].get("title")) or DEFAULT_TITLE
    if not title:
        title = DEFAULT_TITLE

    preview_slides = [_build_preview_slide(slide, theme) for slide in normalized_slides]
    validation = _build_validation_report(
        source,
        raw_slides=raw_slides,
        raw_page_order=raw_page_order,
        normalized_slides=normalized_slides,
        manifest=manifest,
        page_validations=page_validations,
    )

    return {
        "title": title,
        "theme_style": theme["theme_style"],
        "style_key": style_key,
        "generation_mode": "slide_ir",
        "slide_ir_version": "1.0",
        "total_slides": len(normalized_slides),
        "slide_ir": normalized_slides,
        "slides": preview_slides,
        "plan_manifest": manifest,
        "validation": validation,
    }


def render_ppt_from_slide_ir(
    document: dict,
    *,
    template_key: str | None = None,
    template_path: str | None = None,
) -> bytes:
    """Render constrained Slide IR into a real PPTX file."""

    normalized = normalize_slide_ir_document(document, document.get("plan_manifest"))
    style_key = normalized.get("style_key") or DEFAULT_STYLE_KEY
    theme = THEME_REGISTRY.get(style_key, THEME_REGISTRY[DEFAULT_STYLE_KEY])
    slides = normalized.get("slide_ir", [])

    resolved_template = _resolve_ppt_template_path(template_key=template_key, template_path=template_path)
    if resolved_template is not None:
        prs = Presentation(str(resolved_template))
        if len(prs.slides) < len(slides):
            raise ValueError(
                f"模板页数不足: template={len(prs.slides)} slides, request={len(slides)} slides"
            )
        for index, slide_ir in enumerate(slides):
            _apply_template_placeholders(prs.slides[index], slide_ir, slide_index=index + 1)
        buffer = io.BytesIO()
        prs.save(buffer)
        return buffer.getvalue()

    prs = Presentation()
    prs.slide_width = Inches(SLIDE_WIDTH_INCHES)
    prs.slide_height = Inches(SLIDE_HEIGHT_INCHES)

    for slide_ir in slides:
        _render_ir_slide(prs, slide_ir, theme)

    _apply_ppt_global_font(prs)
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def _resolve_ppt_template_path(*, template_key: str | None, template_path: str | None) -> Path | None:
    if _as_non_empty_str(template_path):
        candidate = Path(str(template_path)).expanduser()
        if candidate.exists():
            return candidate
        raise ValueError(f"未找到模板文件: {candidate}")

    key = _as_non_empty_str(template_key)
    if not key:
        return None

    rel = PPT_TEMPLATE_REGISTRY.get(key)
    if not rel:
        raise ValueError(f"未知模板 key: {key}")
    candidate = get_resource_path(*rel.split("/"))
    if candidate.exists():
        return candidate
    raise ValueError(f"未找到模板文件: {candidate}")


def _apply_template_placeholders(slide: Any, slide_ir: dict, *, slide_index: int) -> None:
    title = _as_non_empty_str(slide_ir.get("title"))
    subtitle = _as_non_empty_str(slide_ir.get("subtitle"))
    narrative = _as_non_empty_str(slide_ir.get("narrative"))
    bullets = slide_ir.get("bullets")
    if not isinstance(bullets, list):
        bullets = []
    bullet_items = [_as_non_empty_str(item) for item in bullets if _as_non_empty_str(item)]

    tokens: dict[str, str | list[str]] = {
        "{{PAGE}}": str(slide_index),
        "{{TITLE}}": title,
        "{{SUBTITLE}}": subtitle,
        "{{NARRATIVE}}": narrative,
        "{{BULLETS}}": bullet_items,
    }

    replaced = 0
    for shape in getattr(slide, "shapes", []):
        if not getattr(shape, "has_text_frame", False):
            continue
        if _replace_tokens_in_text_frame(shape.text_frame, tokens):
            replaced += 1

    if replaced == 0:
        raise ValueError(f"模板第{slide_index}页未命中任何占位符，无法保证100%复刻。")


def _replace_tokens_in_text_frame(text_frame: Any, tokens: dict[str, str | list[str]]) -> bool:
    changed = False
    paragraphs = getattr(text_frame, "paragraphs", []) or []
    for paragraph in paragraphs:
        if _paragraph_contains_token(paragraph, "{{BULLETS}}"):
            bullet_items = tokens.get("{{BULLETS}}")
            if not isinstance(bullet_items, list):
                bullet_items = []
            _apply_bullet_items(text_frame, paragraph, bullet_items)
            changed = True
            continue
        for run in getattr(paragraph, "runs", []) or []:
            text = getattr(run, "text", "") or ""
            updated = text
            for token, value in tokens.items():
                if token == "{{BULLETS}}":
                    continue
                if not isinstance(value, str):
                    continue
                if token in updated:
                    updated = updated.replace(token, value)
            if updated != text:
                run.text = updated
                changed = True
    return changed


def _paragraph_contains_token(paragraph: Any, token: str) -> bool:
    try:
        for run in paragraph.runs:
            if token in (run.text or ""):
                return True
    except Exception:
        return False
    return False


def _apply_bullet_items(text_frame: Any, template_paragraph: Any, items: list[str]) -> None:
    template_run = None
    try:
        if template_paragraph.runs:
            template_run = template_paragraph.runs[0]
    except Exception:
        template_run = None

    existing = getattr(text_frame, "paragraphs", []) or []
    for paragraph in existing:
        if paragraph is not template_paragraph:
            try:
                paragraph.text = ""
            except Exception:
                continue

    if not items:
        try:
            template_paragraph.text = ""
        except Exception:
            pass
        return

    _set_paragraph_text_preserve_style(template_paragraph, items[0], template_run)
    _copy_paragraph_style(template_paragraph, template_paragraph)

    for item in items[1:]:
        try:
            p = text_frame.add_paragraph()
        except Exception:
            break
        _copy_paragraph_style(template_paragraph, p)
        _set_paragraph_text_preserve_style(p, item, template_run)


def _copy_paragraph_style(src: Any, dst: Any) -> None:
    for attr in ("level", "alignment", "space_after", "space_before", "line_spacing"):
        try:
            value = getattr(src, attr)
        except Exception:
            continue
        try:
            setattr(dst, attr, value)
        except Exception:
            continue
    try:
        dst.font.name = src.font.name
    except Exception:
        pass
    try:
        dst.font.size = src.font.size
    except Exception:
        pass
    try:
        dst.font.bold = src.font.bold
    except Exception:
        pass
    try:
        dst.font.italic = src.font.italic
    except Exception:
        pass
    try:
        if src.font.color and src.font.color.rgb:
            dst.font.color.rgb = src.font.color.rgb
    except Exception:
        pass


def _set_paragraph_text_preserve_style(paragraph: Any, text: str, template_run: Any | None) -> None:
    try:
        paragraph.text = text
    except Exception:
        return

    if template_run is None:
        return

    try:
        runs = paragraph.runs
    except Exception:
        return
    if not runs:
        return

    run = runs[0]
    try:
        run.font.name = template_run.font.name
    except Exception:
        pass
    try:
        run.font.size = template_run.font.size
    except Exception:
        pass
    try:
        run.font.bold = template_run.font.bold
    except Exception:
        pass
    try:
        run.font.italic = template_run.font.italic
    except Exception:
        pass
    try:
        if template_run.font.color and template_run.font.color.rgb:
            run.font.color.rgb = template_run.font.color.rgb
    except Exception:
        pass


def _apply_ppt_global_font(prs: Presentation) -> None:
    def apply_to_shape(shape: Any) -> None:
        child_shapes = getattr(shape, "shapes", None)
        if child_shapes:
            for child in child_shapes:
                apply_to_shape(child)

        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                try:
                    paragraph.font.name = EXPORT_FONT_NAME
                except Exception:
                    pass
                for run in paragraph.runs:
                    try:
                        run.font.name = EXPORT_FONT_NAME
                    except Exception:
                        continue

        if getattr(shape, "has_chart", False):
            try:
                shape.chart.category_axis.tick_labels.font.name = EXPORT_FONT_NAME
            except Exception:
                pass
            try:
                shape.chart.value_axis.tick_labels.font.name = EXPORT_FONT_NAME
            except Exception:
                pass

    for slide in prs.slides:
        for shape in slide.shapes:
            apply_to_shape(shape)


def _extract_raw_slide_ir(source: dict) -> list[dict]:
    raw = source.get("slide_ir")
    if isinstance(raw, dict):
        raw = raw.get("slides")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]

    slides = source.get("slides")
    if isinstance(slides, list):
        return [item for item in slides if isinstance(item, dict)]
    return []


def _normalize_single_slide(
    raw_slide: dict,
    *,
    page: int,
    default_style_key: str,
    manifest_slide: Optional[dict],
    total_hint: int,
) -> dict:
    manifest_slide = manifest_slide if isinstance(manifest_slide, dict) else {}
    raw_notes = _as_non_empty_str(raw_slide.get("notes")) or _as_non_empty_str(manifest_slide.get("notes"))
    raw_visual_focus = _as_non_empty_str(raw_slide.get("visual_focus")) or _as_non_empty_str(manifest_slide.get("visual_elements"))
    raw_bullets = _normalize_text_list(
        raw_slide.get("bullets")
        or raw_slide.get("content_points")
        or raw_slide.get("points")
        or manifest_slide.get("bullets")
    )
    design_directives = _extract_design_directives(
        raw_slide.get("title"),
        raw_slide.get("subtitle"),
        raw_slide.get("narrative"),
        raw_notes,
        raw_visual_focus,
        *raw_bullets,
    )
    bullets = [item for item in raw_bullets if _is_presentable_content(item)]

    title = (
        _as_non_empty_str(raw_slide.get("title"))
        or _as_non_empty_str(raw_slide.get("heading"))
        or _as_non_empty_str(manifest_slide.get("title"))
        or f"第{page}页"
    )
    subtitle = (
        _as_non_empty_str(raw_slide.get("subtitle"))
        or _as_non_empty_str(manifest_slide.get("subtitle_text"))
    )
    notes = raw_notes
    narrative = _resolve_presentable_narrative(
        title,
        subtitle,
        bullets,
        _as_non_empty_str(raw_slide.get("narrative")),
        _as_non_empty_str(raw_slide.get("summary")),
        _as_non_empty_str(raw_slide.get("core_info")),
        _as_non_empty_str(manifest_slide.get("core_info")),
        _as_non_empty_str(manifest_slide.get("notes")),
    )
    style_key = _normalize_style_key(raw_slide.get("style_key") or default_style_key)
    layout_key = _normalize_layout_key(
        raw_slide.get("layout_key")
        or raw_slide.get("layout_type")
        or raw_slide.get("page_type")
        or manifest_slide.get("layout_type"),
        page=page,
        total_slides=total_hint,
    )
    page_type = _infer_page_type(layout_key, page, total_hint)
    components = _normalize_components(raw_slide.get("components"), bullets=bullets, narrative=narrative, page=page)
    visual_focus = raw_visual_focus if not _looks_like_design_directive(raw_visual_focus) else ""
    emphasis = _normalize_emphasis(raw_slide.get("emphasis"))

    if not components:
        components = _extract_components_from_explicit_fields(
            raw_slide,
            bullets=bullets,
            narrative=narrative,
            visual_focus=visual_focus,
            page=page,
        )

    if not components:
        components = _infer_components_for_layout(
            layout_key,
            bullets=bullets,
            narrative=narrative,
            visual_focus=visual_focus,
        )

    return {
        "page": page,
        "page_type": page_type,
        "layout_key": layout_key,
        "style_key": style_key,
        "title": title,
        "subtitle": subtitle,
        "notes": notes,
        "bullets": bullets,
        "narrative": narrative,
        "visual_focus": visual_focus,
        "emphasis": emphasis,
        "components": components,
        "design_directives": design_directives,
    }


def _normalize_components(raw_components: Any, *, bullets: list[str], narrative: str, page: int) -> list[dict]:
    if not isinstance(raw_components, list):
        return []

    normalized_components: list[dict] = []
    for component in raw_components:
        if not isinstance(component, dict):
            continue
        component_type = _normalize_component_type(component.get("type"))
        if not component_type:
            continue
        normalized: dict[str, Any] = {
            "type": component_type,
            "slot": _normalize_slot(component.get("slot")),
        }
        if component_type == "bullet_list":
            items = [
                item
                for item in _normalize_text_list(component.get("items") or component.get("bullets"))
                if _is_presentable_content(item)
            ]
            if not items and bullets:
                items = bullets
            if not items:
                continue
            normalized["items"] = items[:6]
        elif component_type == "paragraph":
            text = _as_non_empty_str(component.get("text")) or narrative
            if not text or _looks_like_design_directive(text):
                continue
            normalized["text"] = text
        elif component_type == "metric_cards":
            items = _normalize_metric_items(component.get("items"))
            if not items and bullets:
                items = _build_metric_items_from_bullets(bullets)
            if not items:
                continue
            normalized["items"] = items
        elif component_type == "quote":
            text = _as_non_empty_str(component.get("text")) or narrative
            if not text or _looks_like_design_directive(text):
                continue
            normalized["text"] = text
            normalized["author"] = _as_non_empty_str(component.get("author"))
        elif component_type == "image_placeholder":
            raw_label = _as_non_empty_str(component.get("label")) or f"页面{page}配图"
            if _looks_like_design_directive(raw_label):
                preferred_kind = _placeholder_kind_from_text(raw_label)
                normalized["label"] = _default_visual_label(preferred_kind)
            else:
                normalized["label"] = _presentable_visual_label(raw_label)
        elif component_type == "tag_list":
            items = [
                item
                for item in _normalize_text_list(component.get("items"))
                if _is_presentable_content(item)
            ] or bullets[:3]
            if not items:
                continue
            normalized["items"] = items

        normalized_components.append(normalized)
    return normalized_components


def _extract_components_from_explicit_fields(
    raw_slide: dict,
    *,
    bullets: list[str],
    narrative: str,
    visual_focus: str,
    page: int,
) -> list[dict]:
    components: list[dict] = []

    metric_items = _normalize_metric_items(
        raw_slide.get("highlight_metrics") or raw_slide.get("metrics") or raw_slide.get("metric_cards")
    )
    if metric_items:
        components.append({"type": "metric_cards", "slot": "primary", "items": metric_items[:4]})

    quote_text = _as_non_empty_str(raw_slide.get("quote")) or _as_non_empty_str(raw_slide.get("quote_text"))
    if quote_text:
        components.append(
            {
                "type": "quote",
                "slot": "secondary" if components else "primary",
                "text": quote_text,
                "author": _as_non_empty_str(raw_slide.get("quote_author")),
            }
        )

    tag_items = _normalize_text_list(raw_slide.get("tags") or raw_slide.get("tag_list"))
    if tag_items:
        components.append({"type": "tag_list", "slot": "footer", "items": tag_items[:4]})

    image_label = _as_non_empty_str(raw_slide.get("image_intent")) or _as_non_empty_str(raw_slide.get("image_label")) or visual_focus
    if image_label and not any(item.get("type") == "image_placeholder" for item in components):
        components.append({"type": "image_placeholder", "slot": "secondary", "label": _presentable_visual_label(image_label)})

    if bullets and not any(item.get("type") == "bullet_list" for item in components):
        slot = "primary" if not metric_items else "secondary"
        components.insert(0, {"type": "bullet_list", "slot": slot, "items": bullets[:6]})
    elif narrative and not components:
        components.append({"type": "paragraph", "slot": "primary", "text": narrative})
    elif not components and page > 0:
        components.append({"type": "image_placeholder", "slot": "secondary", "label": f"页面{page}配图"})

    return components[:3]


def _normalize_metric_items(raw_items: Any) -> list[dict]:
    if not isinstance(raw_items, list):
        return []
    normalized_items = []
    for item in raw_items[:4]:
        if isinstance(item, dict):
            value = _as_non_empty_str(item.get("value")) or _as_non_empty_str(item.get("metric")) or "关键指标"
            label = _as_non_empty_str(item.get("label")) or _as_non_empty_str(item.get("title")) or "指标"
            caption = _as_non_empty_str(item.get("caption")) or _as_non_empty_str(item.get("desc"))
            normalized_items.append({"value": value, "label": label, "caption": caption})
        elif isinstance(item, str) and item.strip():
            normalized_items.append({"value": item.strip(), "label": "指标", "caption": ""})
    return normalized_items


def _normalize_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()][:6]
    if isinstance(value, str):
        lines = [segment.strip(" -•\t") for segment in value.splitlines()]
        return [line for line in lines if line][:6]
    return []


def _normalize_layout_key(value: Any, *, page: int, total_slides: int) -> str:
    text = str(value or "").strip().lower()
    priority_rules = [
        (("封底", "总结", "展望", "收尾"), "closing"),
        (("左右分栏", "分栏", "双栏"), "two_column"),
        (("资源矩阵", "拼图式", "项目卡片", "实战演练", "网格卡片", "卡片式"), "cards_three"),
        (("路线总览", "学习路线", "路线图", "roadmap", "时间轴", "里程碑"), "timeline_flow"),
        (("甘特", "日历", "排期", "节奏", "日程表"), "image_focus"),
        (("雷达", "技术栈", "生态拓展", "方向选择", "架构图", "类图", "uml", "洋葱圈"), "image_focus"),
        (("流程", "机制", "路径"), "process_flow"),
    ]
    for keywords, normalized in priority_rules:
        if any(keyword in text for keyword in keywords):
            return normalized
    mapping = {
        "cover": "cover_center",
        "cover_center": "cover_center",
        "title": "cover_center",
        "封面": "cover_center",
        "section": "section_divider",
        "section_divider": "section_divider",
        "章节": "section_divider",
        "过渡": "section_divider",
        "agenda": "agenda_grid",
        "agenda_list": "agenda_grid",
        "目录页": "agenda_grid",
        "bullet_list": "bullet_list",
        "list": "bullet_list",
        "目录": "agenda_grid",
        "内容页": "bullet_list",
        "two_column": "two_column",
        "two_col": "two_column",
        "双栏": "two_column",
        "comparison": "comparison_split",
        "对比": "comparison_split",
        "建议页": "two_column",
        "comparison_split": "comparison_split",
        "对比页": "comparison_split",
        "比较": "comparison_split",
        "cards_three": "cards_three",
        "三卡片": "cards_three",
        "卡片": "cards_three",
        "优势": "cards_three",
        "quadrant_analysis": "quadrant_analysis",
        "四象限": "quadrant_analysis",
        "矩阵": "quadrant_analysis",
        "分析矩阵": "quadrant_analysis",
        "risk_action": "risk_action",
        "风险页": "risk_action",
        "风险应对": "risk_action",
        "风险-应对": "risk_action",
        "recommendation_stack": "recommendation_stack",
        "建议分层": "recommendation_stack",
        "建议栈": "recommendation_stack",
        "timeline": "timeline_flow",
        "timeline_flow": "timeline_flow",
        "时间轴": "timeline_flow",
        "里程碑": "timeline_flow",
        "阶段": "timeline_flow",
        "roadmap": "timeline_flow",
        "路线图": "timeline_flow",
        "process": "process_flow",
        "process_flow": "process_flow",
        "流程": "process_flow",
        "机制": "process_flow",
        "路径": "process_flow",
        "metric_cards": "metric_cards",
        "metrics": "metric_cards",
        "指标": "metric_cards",
        "数据": "metric_cards",
        "成果": "metric_cards",
        "image_focus": "image_focus",
        "image": "image_focus",
        "配图": "image_focus",
        "资源页": "image_focus",
        "机制页": "process_flow",
        "closing": "closing",
        "ending": "closing",
        "封底": "closing",
    }
    if text in mapping:
        return mapping[text]
    for key, mapped in mapping.items():
        if key and key in text:
            return mapped
    if page == 1:
        return "cover_center"
    if total_slides > 1 and page == total_slides:
        return "closing"
    return "bullet_list"


def _normalize_component_type(value: Any) -> Optional[str]:
    text = str(value or "").strip().lower()
    alias_map = {
        "bullets": "bullet_list",
        "bullet_list": "bullet_list",
        "list": "bullet_list",
        "key_points": "bullet_list",
        "takeaways": "bullet_list",
        "paragraph": "paragraph",
        "text": "paragraph",
        "summary": "paragraph",
        "narrative": "paragraph",
        "metric_cards": "metric_cards",
        "metrics": "metric_cards",
        "stat_cards": "metric_cards",
        "stats": "metric_cards",
        "kpi_cards": "metric_cards",
        "quote": "quote",
        "image_placeholder": "image_placeholder",
        "image": "image_placeholder",
        "image_block": "image_placeholder",
        "tag_list": "tag_list",
        "tags": "tag_list",
    }
    normalized = alias_map.get(text)
    return normalized if normalized in COMPONENT_TYPES else None


def _normalize_slot(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"hero", "header", "top", "center"}:
        return "primary"
    if text in {"left", "primary", "main"}:
        return "primary"
    if text in {"right", "secondary", "aside"}:
        return "secondary"
    if text in {"footer", "bottom", "tail"}:
        return "footer"
    return "auto"


def _normalize_style_key(value: Any) -> str:
    text = str(value or "").strip().lower()
    style_alias_map = {
        "business_blue": "business_blue",
        "ocean_blue": "business_blue",
        "海洋蓝": "business_blue",
        "business": "business_blue",
        "tech_blue": "tech_blue",
        "科技蓝": "tech_blue",
        "科技": "tech_blue",
        "minimal_gray": "minimal_gray",
        "极简灰": "minimal_gray",
        "minimal": "minimal_gray",
        "forest_green": "forest_green",
        "森林绿": "forest_green",
        "sunset_orange": "sunset_orange",
        "日落橙": "sunset_orange",
        "violet": "violet",
        "紫罗兰": "violet",
        "sakura_pink": "sakura_pink",
        "pink": "sakura_pink",
        "樱花粉": "sakura_pink",
        "粉色": "sakura_pink",
        "python_dark": "python_dark",
        "python": "python_dark",
        "python深色": "python_dark",
        "代码风": "python_dark",
    }
    return style_alias_map.get(text, DEFAULT_STYLE_KEY)


def _infer_style_key_from_content(source: dict, raw_slides: list[dict], manifest_slides: list[dict]) -> str:
    explicit_style = (
        source.get("style_key")
        or source.get("theme_key")
        or source.get("theme_style")
        or source.get("design_style")
    )
    normalized_explicit = _normalize_style_key(explicit_style)
    if normalized_explicit != DEFAULT_STYLE_KEY or str(explicit_style or "").strip():
        return normalized_explicit

    hint_fragments: list[str] = []
    for item in raw_slides[:4] + manifest_slides[:6]:
        if not isinstance(item, dict):
            continue
        for key in ("title", "subtitle", "subtitle_text", "visual_elements", "notes", "core_info"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                hint_fragments.append(value.strip())
    hint_text = " ".join(hint_fragments).lower()
    if any(keyword in hint_text for keyword in ("python", "vscode", "jupyter", "github", "代码", "编程")):
        return "python_dark"
    if any(keyword in hint_text for keyword in ("深色", "深蓝", "霓虹", "科技")):
        return "tech_blue"
    if any(keyword in hint_text for keyword in ("自然", "绿色", "环保", "农业", "可持续", "森林", "生态")):
        return "forest_green"
    if any(keyword in hint_text for keyword in ("温暖", "活力", "橙色", "暖色", "消费", "零售", "餐饮", "活动")):
        return "sunset_orange"
    if any(keyword in hint_text for keyword in ("品牌", "创意", "设计", "时尚", "艺术", "美学", "紫色")):
        return "violet"
    if any(keyword in hint_text for keyword in ("简约", "极简", "留白", "灰白", "清爽")):
        return "minimal_gray"
    if any(keyword in hint_text for keyword in ("商务", "企业", "战略", "汇报", "报告", "管理")):
        return "business_blue"
    return DEFAULT_STYLE_KEY


def _collect_slide_hint_text(slide_ir: dict) -> str:
    fragments: list[str] = []
    for key in ("title", "subtitle", "narrative", "visual_focus", "notes"):
        value = slide_ir.get(key)
        if isinstance(value, str) and value.strip() and not _looks_like_design_directive(value):
            fragments.append(value.strip())
    for bullet in slide_ir.get("bullets", [])[:6]:
        if isinstance(bullet, str) and bullet.strip() and not _looks_like_design_directive(bullet):
            fragments.append(bullet.strip())
    return " ".join(fragments).lower()


def _infer_visual_motif(text: str) -> str:
    lowered = _as_non_empty_str(text).lower()
    if any(keyword in lowered for keyword in ("python", "代码", "编程", "开发", "系统界面", "控制台", "api", "平台")):
        return "code"
    if any(keyword in lowered for keyword in ("学习", "课程", "培训", "教育", "成长", "训练", "学生", "知识")):
        return "education"
    if any(keyword in lowered for keyword in ("数据", "分析", "财务", "增长", "指标", "趋势", "报表", "图表", "研究")):
        return "data"
    if any(keyword in lowered for keyword in ("品牌", "创意", "设计", "营销", "传播", "海报", "美学", "时尚")):
        return "creative"
    if any(keyword in lowered for keyword in ("流程", "供应", "制造", "运营", "交付", "实施", "项目", "里程碑", "治理")):
        return "process"
    return "business"


def _badge_for_motif(motif: str) -> str:
    badge_map = {
        "code": "DV",
        "education": "ED",
        "data": "DA",
        "creative": "BR",
        "process": "OP",
        "business": "PL",
    }
    return badge_map.get(motif, "PL")


def _default_preview_lines_for_motif(motif: str) -> list[str]:
    preview_map = {
        "code": ["模块规划", "组件编排", "结构输出"],
        "education": ["阶段目标", "学习路径", "实践任务"],
        "data": ["指标概览", "趋势对比", "洞察摘要"],
        "creative": ["品牌调性", "视觉元素", "传播触点"],
        "process": ["流程拆解", "协同节点", "执行里程碑"],
        "business": ["目标拆解", "关键举措", "结果交付"],
    }
    return preview_map.get(motif, preview_map["business"])


def _compact_preview_text(text: str, *, limit: int = 18) -> str:
    normalized = re.sub(r"\s+", " ", _as_non_empty_str(text)).strip(" -•\t，,。；;：:")
    return normalized[:limit] if normalized else ""


def _looks_like_instructional_text(text: str) -> bool:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return False
    lowered = normalized.lower()
    keywords = (
        "占位", "占位符", "排版", "布局", "此处", "这里", "可放", "放置", "添加", "插入",
        "logo", "留白", "示意", "图示", "配图", "图片区域", "模块", "用于", "建议",
        "说明", "展示", "体现", "呈现", "ai", "自动生成", "可替换", "页脚", "底部",
        "顶部", "左侧", "右侧", "中间", "标题区", "文案区", "备注"
    )
    return any(keyword in lowered for keyword in keywords) or ("[" in normalized and "]" in normalized)


def _clean_instruction_fragment(text: str) -> str:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return ""
    normalized = re.sub(r"[【\[]([^】\]]+)[】\]]", r"\1", normalized)
    normalized = re.sub(r"[（(](?:可选|示例|例如|备注|说明|AI|排版|占位)[^）)]*[）)]", "", normalized, flags=re.I)
    normalized = re.sub(r"(?i)\blogo\b", "品牌标识", normalized)
    normalized = re.sub(
        r"(此处|这里|页面底部|页脚|右侧|左侧|上方|下方|顶部|中间|标题区|文案区|图片区|图示区|模块区|区域内)",
        " ",
        normalized,
    )
    normalized = re.sub(
        r"(可放|放置|添加|插入|展示|体现|呈现|用于|建议|可用|保留|显示|写上|标注|补充|加入|排版提示|AI排版提示|占位符?|留白|配图区域|图片区域|图示区域|作为|自动生成)",
        " ",
        normalized,
    )
    normalized = re.sub(r"\s+", " ", normalized)
    normalized = normalized.strip(" -•\t，,。；;：:|/")
    return normalized


def _extract_presentable_fragments(text: str, *, limit: int = 3) -> list[str]:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return []
    raw_parts = re.split(r"[|｜/；;，,、\n]+", normalized)
    fragments: list[str] = []
    for part in raw_parts:
        cleaned = _clean_instruction_fragment(part)
        compact = _compact_preview_text(cleaned, limit=24)
        if not compact:
            continue
        if compact not in fragments:
            fragments.append(compact)
        if len(fragments) >= limit:
            break
    return fragments[:limit]


def _default_visual_label(kind: str) -> str:
    label_map = {
        "line_chart": "趋势变化示意",
        "bar_chart": "对比分析示意",
        "pie_chart": "结构占比示意",
        "donut_chart": "核心占比示意",
        "gauge": "进度达成示意",
        "sankey": "流向关系示意",
        "tree": "层级结构示意",
        "timeline": "阶段路径示意",
        "gantt": "任务排期示意",
        "radar": "能力矩阵示意",
        "resource": "资源矩阵示意",
        "project": "项目全景示意",
        "architecture": "架构关系示意",
        "interface": "界面示意",
        "composite": "综合示意",
        "generic": "视觉内容示意",
    }
    return label_map.get(kind, label_map["generic"])


def _presentable_visual_label(label: str) -> str:
    kind = _detect_visual_placeholder_kind(label)
    fragments = _extract_presentable_fragments(label, limit=3)
    if kind == "composite" and fragments:
        return " / ".join(fragment[:10] for fragment in fragments[:3])
    if fragments:
        return fragments[0]
    return _default_visual_label(kind)


def _resolve_presentable_narrative(title: str, subtitle: str, bullets: list[str], *candidates: str) -> str:
    for candidate in candidates:
        text = _as_non_empty_str(candidate)
        if not text:
            continue
        if _looks_like_design_directive(text):
            continue
        if _looks_like_instructional_text(text):
            fragments = _extract_presentable_fragments(text, limit=2)
            if fragments:
                return "；".join(fragments[:2])
            continue
        return text
    normalized_bullets = [item for item in bullets if isinstance(item, str) and item.strip()]
    if normalized_bullets:
        return "；".join(_compact_preview_text(item, limit=28) for item in normalized_bullets[:2])
    return _as_non_empty_str(subtitle) or ""


def _looks_like_design_directive(text: str) -> bool:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return False
    lowered = normalized.lower()
    strong_keywords = (
        "图表选型",
        "配色原则",
        "字体层级",
        "字体规范",
        "字号规范",
        "排版规范",
        "视觉规范",
        "图表对比示例",
        "配色方案",
    )
    if any(keyword in normalized for keyword in strong_keywords):
        return True
    if (
        any(keyword in normalized for keyword in ("标题", "正文", "注释", "页脚", "标签"))
        and "pt" in lowered
    ):
        return True
    if any(keyword in normalized for keyword in ("主色", "辅色", "高饱和", "荧光色", "低饱和", "不超过3种")):
        return True
    if any(keyword in normalized for keyword in ("折线", "柱状", "条形", "饼图", "环形图", "雷达图")) and any(
        keyword in normalized for keyword in ("趋势", "对比", "构成", "占比", "图表")
    ):
        return True
    return False


def _extract_chart_preferences(*sources: Any) -> list[str]:
    preferences: list[str] = []
    mapping = [
        (r"(趋势|走势|变化)[^。；,\n]{0,20}(折线|line)", "line_chart"),
        (r"(对比|比较)[^。；,\n]{0,20}(柱状|条形|bar)", "bar_chart"),
        (r"(构成|结构|占比|份额)[^。；,\n]{0,20}(环形|donut|doughnut)", "donut_chart"),
        (r"(构成|结构|占比|份额)[^。；,\n]{0,20}(饼|pie)", "pie_chart"),
        (r"(能力|维度|雷达)[^。；,\n]{0,20}(雷达|矩阵)", "radar"),
        (r"(流程|流向|转化)[^。；,\n]{0,20}(桑基|sankey)", "sankey"),
    ]
    fallback_keywords = [
        ("line_chart", ("折线", "走势", "趋势图")),
        ("bar_chart", ("柱状", "条形", "对比图")),
        ("donut_chart", ("环形", "doughnut", "donut")),
        ("pie_chart", ("饼图", "占比图", "份额图")),
        ("radar", ("雷达图", "矩阵图")),
        ("gauge", ("仪表盘", "进度盘")),
        ("sankey", ("桑基", "流向图")),
    ]
    for source in sources:
        text = _as_non_empty_str(source)
        if not text:
            continue
        lowered = text.lower()
        for pattern, kind in mapping:
            if re.search(pattern, text, flags=re.I) and kind not in preferences:
                preferences.append(kind)
        for kind, keywords in fallback_keywords:
            if kind in preferences:
                continue
            if any(keyword in lowered or keyword in text for keyword in keywords):
                preferences.append(kind)
        if len(preferences) >= 4:
            break
    return preferences[:4]


def _is_valid_hex_color(value: Any) -> bool:
    text = str(value or "").strip()
    return bool(re.fullmatch(r"#?[0-9A-Fa-f]{6}", text))


def _normalize_hex_color(value: Any) -> str:
    text = str(value or "").strip()
    if not _is_valid_hex_color(text):
        return ""
    return f"#{text.lstrip('#').upper()}"


def _extract_color_tokens(text: str) -> list[str]:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return []
    hex_colors = [_normalize_hex_color(match) for match in re.findall(r"#?[0-9A-Fa-f]{6}", normalized)]
    named_color_map = (
        ("樱花粉", "#DB2777"),
        ("玫红", "#E11D48"),
        ("洋红", "#DB2777"),
        ("紫罗兰", "#8B5CF6"),
        ("靛蓝", "#1D4ED8"),
        ("深蓝", "#1E3A8A"),
        ("海洋蓝", "#0284C7"),
        ("湖蓝", "#0EA5E9"),
        ("天蓝", "#38BDF8"),
        ("青绿", "#14B8A6"),
        ("森林绿", "#15803D"),
        ("翠绿", "#10B981"),
        ("墨绿", "#166534"),
        ("日落橙", "#EA580C"),
        ("琥珀", "#D97706"),
        ("暖橙", "#F97316"),
        ("金黄", "#CA8A04"),
        ("明黄", "#EAB308"),
        ("浅灰", "#CBD5E1"),
        ("中灰", "#64748B"),
        ("深灰", "#334155"),
        ("纯黑", "#111827"),
        ("黑色", "#111827"),
        ("白色", "#FFFFFF"),
        ("蓝色", "#2563EB"),
        ("绿色", "#16A34A"),
        ("红色", "#DC2626"),
        ("紫色", "#7C3AED"),
        ("粉色", "#EC4899"),
        ("橙色", "#F97316"),
        ("灰色", "#64748B"),
        ("青色", "#0891B2"),
        ("pink", "#EC4899"),
        ("purple", "#7C3AED"),
        ("blue", "#2563EB"),
        ("green", "#16A34A"),
        ("orange", "#F97316"),
        ("gray", "#64748B"),
        ("grey", "#64748B"),
        ("black", "#111827"),
        ("white", "#FFFFFF"),
    )
    named_colors = [color for keyword, color in named_color_map if keyword in normalized.lower() or keyword in normalized]
    unique_colors: list[str] = []
    for color in hex_colors + named_colors:
        normalized_color = _normalize_hex_color(color)
        if normalized_color and normalized_color not in unique_colors:
            unique_colors.append(normalized_color)
    return unique_colors[:6]


def _extract_design_directives(*sources: Any) -> dict[str, Any]:
    directives: dict[str, Any] = {
        "theme_style": "",
        "font_family": "",
        "title_font_size": None,
        "body_font_size": None,
        "caption_font_size": None,
        "primary_color": "",
        "accent_color": "",
        "background_color": "",
        "surface_color": "",
        "border_color": "",
        "title_color": "",
        "body_color": "",
        "caption_color": "",
        "soft_palette": False,
        "chart_preferences": [],
        "chart_palette": [],
    }
    font_mapping = (
        ("微软雅黑", "Microsoft YaHei"),
        ("雅黑", "Microsoft YaHei"),
        ("等线", "DengXian"),
        ("思源黑体", "Source Han Sans CN"),
        ("苹方", "PingFang SC"),
        ("黑体", "SimHei"),
        ("宋体", "SimSun"),
        ("楷体", "KaiTi"),
        ("calibri", "Calibri"),
        ("arial", "Arial"),
        ("times new roman", "Times New Roman"),
        ("consolas", "Consolas"),
        ("等宽", "Consolas"),
    )
    theme_mapping = (
        ("海洋蓝", "business_blue"),
        ("科技蓝", "tech_blue"),
        ("极简灰", "minimal_gray"),
        ("森林绿", "forest_green"),
        ("日落橙", "sunset_orange"),
        ("紫罗兰", "violet"),
        ("樱花粉", "sakura_pink"),
        ("python深色", "python_dark"),
    )
    size_patterns = {
        "title_font_size": r"(标题|主标题)\s*[:：]?\s*(\d{1,2})\s*pt",
        "body_font_size": r"(正文|内容|主体)\s*[:：]?\s*(\d{1,2})\s*pt",
        "caption_font_size": r"(注释|页脚|标签|说明|备注)\s*[:：]?\s*(\d{1,2})\s*pt",
    }
    chart_preferences = _extract_chart_preferences(*sources)
    if chart_preferences:
        directives["chart_preferences"] = chart_preferences
    for source in sources:
        text = _as_non_empty_str(source)
        if not text:
            continue
        lowered = text.lower()
        for keyword, theme_style in theme_mapping:
            if keyword in lowered or keyword in text:
                directives["theme_style"] = theme_style
                break
        for keyword, font_name in font_mapping:
            if keyword in lowered or keyword in text:
                directives["font_family"] = font_name
                break
        for key, pattern in size_patterns.items():
            match = re.search(pattern, text, flags=re.I)
            if match:
                try:
                    value = int(match.group(2))
                except Exception:
                    value = 0
                if 8 <= value <= 40:
                    directives[key] = value
        if any(keyword in text for keyword in ("高饱和", "荧光色", "低饱和", "柔和", "克制", "不超过3种")):
            directives["soft_palette"] = True
        for fragment in re.split(r"[\n；;]+", text):
            color_tokens = _extract_color_tokens(fragment)
            if not color_tokens:
                continue
            if any(keyword in fragment for keyword in ("主色", "主题色", "主视觉")) and not directives["primary_color"]:
                directives["primary_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("辅色", "辅助色", "点缀色", "强调色", "高亮色")) and not directives["accent_color"]:
                directives["accent_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("背景色", "底色", "背景")) and not directives["background_color"]:
                directives["background_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("卡片", "面板", "内容区", "底板")) and not directives["surface_color"]:
                directives["surface_color"] = color_tokens[0]
            if "边框" in fragment and not directives["border_color"]:
                directives["border_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("标题色", "标题颜色", "主标题颜色", "主标题色")) and not directives["title_color"]:
                directives["title_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("正文色", "正文颜色", "内容颜色", "主体颜色", "文字颜色", "文本颜色")) and not directives["body_color"]:
                directives["body_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("注释颜色", "页脚颜色", "标签颜色", "说明颜色", "备注颜色")) and not directives["caption_color"]:
                directives["caption_color"] = color_tokens[0]
            if any(keyword in fragment for keyword in ("图表", "数据系列", "色板", "配色方案")) and len(color_tokens) >= 2:
                directives["chart_palette"] = color_tokens[:6]
    return directives


def _is_presentable_content(text: str) -> bool:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return False
    return not _looks_like_design_directive(normalized) and not _looks_like_instructional_text(normalized)


def _preferred_chart_kind_for_slide(slide_ir: dict, label: str = "") -> str:
    label_kind = _placeholder_kind_from_text(label)
    if label_kind != "generic":
        return label_kind
    directives = slide_ir.get("design_directives") if isinstance(slide_ir, dict) else {}
    if isinstance(directives, dict):
        chart_preferences = directives.get("chart_preferences")
        if isinstance(chart_preferences, list):
            for item in chart_preferences:
                if isinstance(item, str) and item.strip():
                    return item.strip()
    return "generic"


def _resolved_visual_label_for_slide(slide_ir: dict, fallback: str) -> str:
    visual_focus = _as_non_empty_str(slide_ir.get("visual_focus"))
    if visual_focus and not _looks_like_design_directive(visual_focus):
        return visual_focus
    preferred_kind = _preferred_chart_kind_for_slide(slide_ir, visual_focus)
    if preferred_kind != "generic":
        return _default_visual_label(preferred_kind)
    return fallback


def _mix_hex(color_a: str, color_b: str, ratio: float) -> str:
    ratio = max(0.0, min(1.0, ratio))
    a = str(color_a or "").strip().lstrip("#")
    b = str(color_b or "").strip().lstrip("#")
    if len(a) != 6 or len(b) != 6:
        return color_a
    mixed = []
    for idx in (0, 2, 4):
        av = int(a[idx : idx + 2], 16)
        bv = int(b[idx : idx + 2], 16)
        value = round(av * (1 - ratio) + bv * ratio)
        mixed.append(f"{value:02X}")
    return f"#{''.join(mixed)}"


def _is_dark_color(color: str) -> bool:
    text = _normalize_hex_color(color)
    if not text:
        return False
    r = int(text[1:3], 16)
    g = int(text[3:5], 16)
    b = int(text[5:7], 16)
    return ((r * 299) + (g * 587) + (b * 114)) / 1000 < 150


def _contrast_text_color(background: str) -> str:
    return "#FFFFFF" if _is_dark_color(background) else "#111827"


def _theme_color_sequence(theme: dict[str, str]) -> list[str]:
    colors = [
        theme.get("primary", ""),
        theme.get("accent", ""),
        _mix_hex(theme.get("accent", theme.get("primary", "")), theme.get("background", theme.get("surface", "")), 0.2),
        _mix_hex(theme.get("primary", ""), theme.get("surface_alt", theme.get("surface", "")), 0.22),
        theme.get("surface_alt", ""),
        theme.get("muted", ""),
    ]
    unique_colors: list[str] = []
    for color in colors:
        normalized = _normalize_hex_color(color)
        if normalized and normalized not in unique_colors:
            unique_colors.append(normalized)
    return unique_colors or ["#2563EB", "#0EA5E9", "#94A3B8", "#CBD5E1"]


def _chart_palette_for_slide(slide_ir: Optional[dict], theme: dict[str, str]) -> list[str]:
    directives = slide_ir.get("design_directives") if isinstance(slide_ir, dict) else {}
    palette: list[str] = []
    if isinstance(directives, dict):
        raw_palette = directives.get("chart_palette")
        if isinstance(raw_palette, list):
            palette = [_normalize_hex_color(item) for item in raw_palette if _normalize_hex_color(item)]
    resolved_palette = palette or _theme_color_sequence(theme)
    return resolved_palette[:6]


def _directive_text_color(slide_ir: dict, role: str, fallback: str = "") -> str:
    directives = slide_ir.get("design_directives") if isinstance(slide_ir, dict) else {}
    if not isinstance(directives, dict):
        return fallback
    key_map = {
        "title": "title_color",
        "body": "body_color",
        "caption": "caption_color",
    }
    color = _normalize_hex_color(directives.get(key_map.get(role, ""), ""))
    return color or fallback


def _resolve_slide_theme(theme: dict[str, str], slide_ir: dict) -> dict[str, str]:
    resolved = dict(theme)
    directives = slide_ir.get("design_directives") if isinstance(slide_ir, dict) else {}
    if not isinstance(directives, dict):
        return resolved
    requested_theme = _normalize_style_key(directives.get("theme_style"))
    if _as_non_empty_str(directives.get("theme_style")) and requested_theme in THEME_REGISTRY:
        resolved = dict(THEME_REGISTRY[requested_theme])
    override_map = {
        "background": "background_color",
        "surface": "surface_color",
        "primary": "primary_color",
        "accent": "accent_color",
        "border": "border_color",
    }
    for theme_key, directive_key in override_map.items():
        override = _normalize_hex_color(directives.get(directive_key))
        if override:
            resolved[theme_key] = override
    if directives.get("soft_palette"):
        resolved["primary"] = _mix_hex(resolved["primary"], resolved["background"], 0.22)
        resolved["accent"] = _mix_hex(resolved["accent"], resolved["background"], 0.28)
        resolved["surface_alt"] = _mix_hex(resolved["surface_alt"], resolved["background"], 0.35)
        resolved["border"] = _mix_hex(resolved["border"], resolved["surface"], 0.22)
        resolved["muted"] = _mix_hex(resolved["muted"], resolved["text"], 0.12)
    if _normalize_hex_color(directives.get("background_color")) and not _directive_text_color(slide_ir, "body"):
        resolved["text"] = _contrast_text_color(resolved["background"])
        resolved["muted"] = _mix_hex(resolved["text"], resolved["background"], 0.35)
    return resolved


def _directive_font_size(slide_ir: dict, role: str, default_size: int) -> int:
    directives = slide_ir.get("design_directives") if isinstance(slide_ir, dict) else {}
    if not isinstance(directives, dict):
        return default_size
    key_map = {
        "title": "title_font_size",
        "body": "body_font_size",
        "caption": "caption_font_size",
    }
    value = directives.get(key_map.get(role, ""))
    if isinstance(value, int) and 8 <= value <= 40:
        return value
    return default_size


def _apply_slide_design_directives(slide, slide_ir: dict) -> None:
    directives = slide_ir.get("design_directives") if isinstance(slide_ir, dict) else {}
    if not isinstance(directives, dict):
        return
    font_name = _as_non_empty_str(directives.get("font_family")) or EXPORT_FONT_NAME
    title_size = _directive_font_size(slide_ir, "title", 24)
    body_size = _directive_font_size(slide_ir, "body", 15)
    caption_size = _directive_font_size(slide_ir, "caption", 10)
    title_color = _directive_text_color(slide_ir, "title")
    body_color = _directive_text_color(slide_ir, "body")
    caption_color = _directive_text_color(slide_ir, "caption")

    def resolve_size(current_size: Optional[float]) -> int:
        if current_size is None:
            return body_size
        if current_size >= 22:
            return title_size
        if current_size <= 12:
            return caption_size
        return body_size

    def resolve_color(current_size: Optional[float]) -> str:
        if current_size is None:
            return body_color
        if current_size >= 22:
            return title_color or body_color
        if current_size <= 12:
            return caption_color or body_color
        return body_color

    for shape in slide.shapes:
        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    try:
                        existing_name = str(run.font.name or "")
                        if existing_name.lower() != "consolas":
                            run.font.name = font_name
                        current_size = float(run.font.size.pt) if run.font.size is not None else None
                        run.font.size = Pt(resolve_size(current_size))
                        resolved_color = resolve_color(current_size)
                        if resolved_color:
                            run.font.color.rgb = _hex_to_rgb(resolved_color)
                    except Exception:
                        continue
        if getattr(shape, "has_chart", False):
            try:
                shape.chart.category_axis.tick_labels.font.name = font_name
                shape.chart.category_axis.tick_labels.font.size = Pt(caption_size)
                if caption_color:
                    shape.chart.category_axis.tick_labels.font.color.rgb = _hex_to_rgb(caption_color)
            except Exception:
                pass
            try:
                shape.chart.value_axis.tick_labels.font.name = font_name
                shape.chart.value_axis.tick_labels.font.size = Pt(caption_size)
                if caption_color:
                    shape.chart.value_axis.tick_labels.font.color.rgb = _hex_to_rgb(caption_color)
            except Exception:
                pass


def _build_cover_panel_content(slide_ir: dict) -> tuple[str, list[str]]:
    hint_text = _collect_slide_hint_text(slide_ir)
    motif = _infer_visual_motif(hint_text)
    badge_text = _badge_for_motif(motif)
    preview_lines: list[str] = []
    for source in _extract_footer_tags(slide_ir, limit=3) + slide_ir.get("bullets", [])[:3]:
        compact = _compact_preview_text(source)
        if compact and compact not in preview_lines:
            preview_lines.append(compact)
        if len(preview_lines) >= 3:
            break
    while len(preview_lines) < 3:
        fallback = _default_preview_lines_for_motif(motif)[len(preview_lines)]
        preview_lines.append(fallback)
    return badge_text, preview_lines[:3]


def _build_interface_panel_content(label: str) -> tuple[str, list[str]]:
    motif = _infer_visual_motif(label)
    badge_text = _badge_for_motif(motif)
    fragments = _extract_presentable_fragments(label, limit=3)
    preview_lines: list[str] = []
    for item in fragments:
        compact = _compact_preview_text(item)
        if compact and compact not in preview_lines:
            preview_lines.append(compact)
        if len(preview_lines) >= 3:
            break
    while len(preview_lines) < 3:
        fallback = _default_preview_lines_for_motif(motif)[len(preview_lines)]
        preview_lines.append(fallback)
    return badge_text, preview_lines[:3]


def _descriptor_for_card_motif(hint_text: str, idx: int) -> str:
    motif = _infer_visual_motif(hint_text)
    descriptor_map = {
        "code": "功能模块",
        "education": "学习单元",
        "data": "分析维度",
        "creative": "创意主题",
        "process": "执行阶段",
        "business": "关键举措",
    }
    return f"{descriptor_map.get(motif, '关键模块')} {idx + 1}"


def _fallback_timeline_items(slide_ir: dict, *, count: int = 4) -> list[str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    fallback_map = {
        "code": ["需求梳理", "方案设计", "开发实现", "验证发布"],
        "education": ["认知建立", "方法掌握", "练习强化", "成果复盘"],
        "data": ["数据采集", "清洗建模", "分析解读", "结论输出"],
        "creative": ["灵感探索", "概念定调", "视觉延展", "传播落地"],
        "process": ["任务启动", "过程推进", "节点协同", "交付验收"],
        "business": ["目标对齐", "策略拆解", "动作执行", "结果复盘"],
    }
    return fallback_map.get(motif, fallback_map["business"])[:count]


def _decorative_fill_for_motif(motif: str, index: int, theme: dict[str, str]) -> str:
    motif_fills = {
        "code": ("#0F172A", "#111827"),
        "education": ("#E0F2FE", "#DBEAFE"),
        "data": ("#DCFCE7", "#E0F2FE"),
        "creative": ("#FCE7F3", "#F3E8FF"),
        "process": ("#FEF3C7", "#E5E7EB"),
        "business": (theme["surface_alt"], theme["surface"]),
    }
    options = motif_fills.get(motif, motif_fills["business"])
    return options[index % len(options)]


def _summary_lines_for_slide(slide_ir: dict, *, count: int = 3) -> list[str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    lines: list[str] = []
    for source in _extract_footer_tags(slide_ir, limit=count) + slide_ir.get("bullets", [])[:count]:
        compact = _compact_preview_text(source)
        if compact and compact not in lines:
            lines.append(compact)
        if len(lines) >= count:
            break
    while len(lines) < count:
        lines.append(_default_preview_lines_for_motif(motif)[len(lines)])
    return lines[:count]


def _comparison_headers_for_motif(slide_ir: dict) -> tuple[str, str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    header_map = {
        "code": ("技术方案", "落地实现"),
        "education": ("学习内容", "实践任务"),
        "data": ("现状数据", "洞察结论"),
        "creative": ("创意方向", "传播表达"),
        "process": ("当前阶段", "后续动作"),
        "business": ("核心议题", "应对策略"),
    }
    return header_map.get(motif, header_map["business"])


def _risk_action_headers_for_motif(slide_ir: dict) -> tuple[str, str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    header_map = {
        "code": ("技术风险", "修复动作"),
        "education": ("学习难点", "强化动作"),
        "data": ("分析风险", "补救动作"),
        "creative": ("表达风险", "优化动作"),
        "process": ("执行阻碍", "推进动作"),
        "business": ("主要风险", "应对动作"),
    }
    return header_map.get(motif, header_map["business"])


def _quadrant_axis_labels_for_motif(slide_ir: dict) -> tuple[str, str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    axis_map = {
        "code": ("技术价值高", "实施复杂度 ->"),
        "education": ("学习收益高", "掌握难度 ->"),
        "data": ("洞察价值高", "分析成本 ->"),
        "creative": ("传播影响高", "创作投入 ->"),
        "process": ("业务影响高", "协同复杂度 ->"),
        "business": ("影响高", "落地难度 ->"),
    }
    return axis_map.get(motif, axis_map["business"])


def _quadrant_fill_palette_for_motif(slide_ir: dict, theme: dict[str, str]) -> tuple[str, str, str, str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    palette_map = {
        "code": ("#DBEAFE", "#E0E7FF", "#E5E7EB", "#DDD6FE"),
        "education": ("#E0F2FE", "#DBEAFE", "#FEF3C7", "#DCFCE7"),
        "data": ("#DCFCE7", "#E0F2FE", "#F0FDF4", "#DBEAFE"),
        "creative": ("#FCE7F3", "#F3E8FF", "#FDE68A", "#FBCFE8"),
        "process": ("#FEF3C7", "#E5E7EB", "#DCFCE7", "#E0F2FE"),
        "business": ("#DCFCE7", "#DBEAFE", "#FEF3C7", "#FCE7F3"),
    }
    return palette_map.get(motif, palette_map["business"])


def _fallback_process_items(slide_ir: dict, *, count: int = 4) -> list[str]:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    fallback_map = {
        "code": ["需求确认", "方案开发", "测试联调", "发布验证"],
        "education": ["课程导入", "知识讲解", "练习反馈", "成果复盘"],
        "data": ["指标采集", "数据处理", "分析判断", "结论呈现"],
        "creative": ["概念探索", "视觉设计", "内容打磨", "传播上线"],
        "process": ["任务启动", "执行推进", "节点协同", "交付验收"],
        "business": ["目标确认", "方案拆解", "动作执行", "结果复盘"],
    }
    return fallback_map.get(motif, fallback_map["business"])[:count]


def _stack_level_label_for_motif(slide_ir: dict, idx: int) -> str:
    motif = _infer_visual_motif(_collect_slide_hint_text(slide_ir))
    label_map = {
        "code": ["底层能力", "核心模块", "应用能力", "交付结果"],
        "education": ["基础认知", "方法训练", "实践应用", "成果达成"],
        "data": ["原始数据", "分析方法", "洞察输出", "决策支持"],
        "creative": ["灵感来源", "视觉表达", "内容触点", "品牌沉淀"],
        "process": ["起始环节", "执行环节", "协同环节", "交付环节"],
        "business": ["底层支撑", "核心策略", "推进动作", "结果沉淀"],
    }
    options = label_map.get(motif, label_map["business"])
    return options[min(idx, len(options) - 1)]


def _normalize_emphasis(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"high", "strong", "高"}:
        return "high"
    if text in {"low", "轻", "弱"}:
        return "low"
    return "medium"


def _infer_page_type(layout_key: str, page: int, total_slides: int) -> str:
    if layout_key == "cover_center":
        return "cover"
    if layout_key == "section_divider":
        return "section"
    if layout_key == "agenda_grid":
        return "agenda"
    if layout_key == "closing":
        return "closing"
    if total_slides > 2 and page == 2:
        return "agenda"
    return "content"


def _infer_components_for_layout(layout_key: str, *, bullets: list[str], narrative: str, visual_focus: str) -> list[dict]:
    if layout_key == "agenda_grid":
        return [{"type": "tag_list", "slot": "footer", "items": bullets[:4]}] if bullets else []
    if layout_key == "comparison_split":
        components = []
        if bullets:
            midpoint = max(1, min(3, (len(bullets) + 1) // 2))
            components.append({"type": "bullet_list", "slot": "primary", "items": bullets[:midpoint]})
            components.append({"type": "bullet_list", "slot": "secondary", "items": bullets[midpoint:midpoint + 3]})
        if not components and narrative:
            components.append({"type": "paragraph", "slot": "primary", "text": narrative})
        return components
    if layout_key == "cards_three":
        if bullets:
            return [{"type": "tag_list", "slot": "footer", "items": bullets[:3]}]
        if narrative:
            return [{"type": "paragraph", "slot": "primary", "text": narrative}]
        return []
    if layout_key == "quadrant_analysis":
        if bullets:
            return [{"type": "tag_list", "slot": "footer", "items": bullets[:4]}]
        if narrative:
            return [{"type": "paragraph", "slot": "primary", "text": narrative}]
        return []
    if layout_key == "risk_action":
        components = []
        if bullets:
            midpoint = max(1, min(3, (len(bullets) + 1) // 2))
            components.append({"type": "bullet_list", "slot": "primary", "items": bullets[:midpoint]})
            components.append({"type": "bullet_list", "slot": "secondary", "items": bullets[midpoint:midpoint + 3]})
        if not components and narrative:
            components.append({"type": "paragraph", "slot": "primary", "text": narrative})
        return components
    if layout_key == "recommendation_stack":
        if bullets:
            return [{"type": "tag_list", "slot": "footer", "items": bullets[:4]}]
        if narrative:
            return [{"type": "paragraph", "slot": "primary", "text": narrative}]
        return []
    if layout_key == "timeline_flow":
        if bullets:
            return [{"type": "bullet_list", "slot": "primary", "items": bullets[:5]}]
        if narrative:
            return [{"type": "paragraph", "slot": "primary", "text": narrative}]
        return []
    if layout_key == "process_flow":
        components = []
        if bullets:
            components.append({"type": "bullet_list", "slot": "primary", "items": bullets[:5]})
        if narrative:
            components.append({"type": "paragraph", "slot": "secondary", "text": narrative})
        elif visual_focus:
            components.append({"type": "image_placeholder", "slot": "secondary", "label": visual_focus})
        return components
    if layout_key == "metric_cards":
        return [
            {
                "type": "metric_cards",
                "slot": "primary",
                "items": _build_metric_items_from_bullets(bullets),
            }
        ]
    if layout_key == "image_focus":
        return [
            {"type": "bullet_list", "slot": "primary", "items": bullets[:5]},
            {"type": "image_placeholder", "slot": "secondary", "label": visual_focus or "核心示意图"},
        ]
    if layout_key == "two_column":
        components = [{"type": "bullet_list", "slot": "primary", "items": bullets[:5]}]
        if narrative:
            components.append({"type": "paragraph", "slot": "secondary", "text": narrative})
        elif visual_focus:
            components.append({"type": "image_placeholder", "slot": "secondary", "label": visual_focus})
        return components
    if layout_key == "closing":
        return [{"type": "tag_list", "slot": "footer", "items": bullets[:3]}] if bullets else []
    if bullets:
        return [{"type": "bullet_list", "slot": "primary", "items": bullets[:6]}]
    if narrative:
        return [{"type": "paragraph", "slot": "primary", "text": narrative}]
    return []


def _build_metric_items_from_bullets(bullets: list[str]) -> list[dict]:
    items = []
    for bullet in bullets[:4]:
        if "：" in bullet:
            label, value = bullet.split("：", 1)
        elif ":" in bullet:
            label, value = bullet.split(":", 1)
        else:
            label, value = "关键点", bullet
        items.append({"label": label.strip() or "关键点", "value": value.strip() or bullet, "caption": ""})
    if not items:
        items = [
            {"label": "指标", "value": "01", "caption": "待补充"},
            {"label": "指标", "value": "02", "caption": "待补充"},
        ]
    return items


def _build_validation_report(
    source: dict,
    *,
    raw_slides: list[dict],
    raw_page_order: list[int],
    normalized_slides: list[dict],
    manifest: Optional[dict],
    page_validations: list[dict],
) -> dict:
    warnings: list[str] = []

    source_keys = [key for key in source.keys() if key not in DOCUMENT_ALLOWED_FIELDS]
    if source_keys:
        warnings.append(f"已忽略顶层非白名单字段: {', '.join(source_keys[:8])}")

    manifest_total = 0
    if isinstance(manifest, dict) and isinstance(manifest.get("total_slides"), int):
        manifest_total = int(manifest.get("total_slides") or 0)

    if manifest_total and len(normalized_slides) != manifest_total:
        warnings.append(f"已按 plan_manifest 页数收敛: {len(normalized_slides)} / {manifest_total}")

    if raw_slides and len(raw_slides) < len(normalized_slides):
        warnings.append(f"模型输出页数不足，已自动补齐缺失页面: {len(raw_slides)} -> {len(normalized_slides)}")

    if raw_page_order:
        expected_pages = list(range(1, len(raw_page_order) + 1))
        if raw_page_order[: len(expected_pages)] != expected_pages:
            warnings.append("模型输出页码存在跳号或乱序，已按顺序重排并对齐计划页码")

    for index, raw_slide in enumerate(raw_slides[: len(normalized_slides)], start=1):
        if not isinstance(raw_slide, dict):
            continue
        extra_slide_keys = [key for key in raw_slide.keys() if key not in SLIDE_ALLOWED_FIELDS]
        if extra_slide_keys:
            warnings.append(f"第{index}页存在非白名单字段，已忽略: {', '.join(extra_slide_keys[:6])}")

    page_warnings = []
    for item in page_validations:
        if isinstance(item, dict) and item.get("repaired"):
            page_warnings.append(
                {
                    "page": item.get("page"),
                    "warnings": item.get("warnings", [])[:3],
                }
            )

    repaired = bool(warnings or page_warnings)
    return {
        "valid": True,
        "repaired": repaired,
        "warning_count": len(warnings) + sum(
            int(item.get("warning_count", 0))
            for item in page_validations
            if isinstance(item, dict)
        ),
        "warnings": warnings[:20],
        "page_warnings": page_warnings[:20],
    }


def _build_page_validation(
    *,
    raw_slide: dict,
    normalized_slide: dict,
    manifest_slide: Optional[dict],
    page: int,
    was_missing: bool,
) -> dict:
    warnings: list[str] = []
    if was_missing:
        warnings.append("该页缺失模型输出，已按计划自动补齐")

    if isinstance(raw_slide, dict):
        extra_slide_keys = [key for key in raw_slide.keys() if key not in SLIDE_ALLOWED_FIELDS]
        if extra_slide_keys:
            warnings.append(f"已忽略非白名单字段: {', '.join(extra_slide_keys[:4])}")

    manifest_slide = manifest_slide if isinstance(manifest_slide, dict) else {}
    if manifest_slide:
        manifest_title = _as_non_empty_str(manifest_slide.get("title"))
        raw_title = _as_non_empty_str(raw_slide.get("title") if isinstance(raw_slide, dict) else "")
        if manifest_title and not raw_title:
            warnings.append("标题已回退为计划中的页面标题")

        raw_layout = _as_non_empty_str(
            raw_slide.get("layout_key") or raw_slide.get("layout_type")
            if isinstance(raw_slide, dict) else ""
        )
        if manifest_slide.get("layout_type") and not raw_layout:
            warnings.append("布局已按计划页类型自动推断")

        raw_bullets = _normalize_text_list(
            raw_slide.get("bullets") or raw_slide.get("content_points") or raw_slide.get("points")
            if isinstance(raw_slide, dict) else []
        )
        manifest_bullets = manifest_slide.get("bullets")
        if isinstance(manifest_bullets, list) and manifest_bullets and not raw_bullets:
            warnings.append("要点内容已回退为计划中的结构化要点")

    return {
        "page": page,
        "repaired": bool(warnings),
        "warning_count": len(warnings),
        "warnings": warnings[:10],
    }


def _build_preview_slide(slide_ir: dict, theme: dict[str, str]) -> dict:
    theme = _resolve_slide_theme(theme, slide_ir)
    layout_key = slide_ir.get("layout_key", "bullet_list")
    if layout_key == "cover_center":
        shapes = _preview_cover_shapes(slide_ir, theme)
    elif layout_key == "section_divider":
        shapes = _preview_section_shapes(slide_ir, theme)
    elif layout_key == "agenda_grid":
        shapes = _preview_agenda_shapes(slide_ir, theme)
    elif layout_key == "comparison_split":
        shapes = _preview_comparison_shapes(slide_ir, theme)
    elif layout_key == "cards_three":
        shapes = _preview_cards_three_shapes(slide_ir, theme)
    elif layout_key == "quadrant_analysis":
        shapes = _preview_quadrant_shapes(slide_ir, theme)
    elif layout_key == "risk_action":
        shapes = _preview_risk_action_shapes(slide_ir, theme)
    elif layout_key == "recommendation_stack":
        shapes = _preview_recommendation_stack_shapes(slide_ir, theme)
    elif layout_key == "two_column":
        shapes = _preview_two_column_shapes(slide_ir, theme)
    elif layout_key == "timeline_flow":
        shapes = _preview_timeline_shapes(slide_ir, theme)
    elif layout_key == "process_flow":
        shapes = _preview_process_shapes(slide_ir, theme)
    elif layout_key == "metric_cards":
        shapes = _preview_metric_shapes(slide_ir, theme)
    elif layout_key == "image_focus":
        shapes = _preview_image_focus_shapes(slide_ir, theme)
    elif layout_key == "closing":
        shapes = _preview_closing_shapes(slide_ir, theme)
    else:
        shapes = _preview_bullet_shapes(slide_ir, theme)

    return {
        "slide_number": slide_ir.get("page"),
        "layout_type": slide_ir.get("layout_key"),
        "title": slide_ir.get("title"),
        "subtitle": slide_ir.get("subtitle"),
        "bullets": slide_ir.get("bullets", []),
        "shapes": shapes,
        "validation": slide_ir.get("validation"),
    }


def _preview_cover_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    badge_text, preview_lines = _build_cover_panel_content(slide_ir)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_rect(8.3, 0.75, 3.7, 5.4, theme["surface_alt"], line_color=theme["border"], radius=True),
        _shape_rect(8.75, 1.15, 1.55, 1.55, theme["primary"], line_color=theme["accent"], radius=True),
        _shape_rect(0.85, 0.9, 0.18, 2.4, theme["accent"], line_color=None),
        _shape_rect(1.32, 2.05, 5.8, 0.08, theme["primary"], line_color=None),
        _shape_text(1.35, 1.2, 10.8, 1.0, slide_ir.get("title", ""), 26, theme["text"], bold=True),
    ]
    if subtitle:
        shapes.append(_shape_text(1.38, 2.35, 8.8, 0.8, subtitle, 14, theme["muted"]))
    bullets = slide_ir.get("bullets", [])[:3]
    if bullets:
        shapes.append(
            {
                "shape_type": "bullet_list",
                "left": 1.38,
                "top": 3.25,
                "width": 5.2,
                "height": 2.2,
                "items": [{"text": item, "level": 0} for item in bullets],
                "color": theme["muted"],
                "bullet_char": "•",
                "font_size": 15,
            }
        )
    shapes.append(_shape_text(9.08, 1.62, 0.9, 0.42, badge_text, 24, theme["accent"], bold=True, align="center"))
    for idx, preview_line in enumerate(preview_lines):
        shapes.append(_shape_text(9.1, 3.05 + idx * 0.5, 2.4, 0.24, preview_line, 10, theme["muted"]))
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.38, top=6.35, limit=3)
    return shapes


def _preview_section_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["primary"]),
        _shape_rect(0.9, 1.1, 11.3, 5.2, theme["surface"], line_color=None, radius=True),
        _shape_text(1.5, 2.1, 8.8, 1.0, slide_ir.get("title", ""), 24, theme["text"], bold=True),
    ]
    if subtitle:
        shapes.append(_shape_text(1.5, 3.15, 8.2, 0.8, subtitle, 15, theme["muted"]))
    return shapes


def _preview_agenda_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 7.5, 0.75, slide_ir.get("title", ""), 23, theme["text"], bold=True),
    ]
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        shapes.append(_shape_text(0.9, 1.18, 8.2, 0.4, subtitle, 12, theme["muted"]))
    positions = [(0.95, 1.8), (6.95, 1.8), (0.95, 4.15), (6.95, 4.15)]
    agenda_items = _resolve_primary_list_items(slide_ir, limit=4)
    for idx, item in enumerate(agenda_items):
        left, top = positions[idx]
        shapes.append(_shape_rect(left, top, 5.1, 1.75, theme["surface"], line_color=theme["border"], radius=True))
        shapes.append(_shape_rect(left, top, 0.7, 1.75, theme["primary"], line_color=None, radius=True))
        shapes.append(_shape_text(left + 0.18, top + 0.48, 0.32, 0.4, str(idx + 1), 18, "#FFFFFF", bold=True, align="center"))
        shapes.append(_shape_text(left + 0.95, top + 0.42, 3.9, 0.9, item, 16, theme["text"], bold=True))
    return shapes


def _preview_comparison_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    left_header, right_header = _comparison_headers_for_motif(slide_ir)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 8.5, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
        _shape_rect(0.95, 1.7, 5.55, 4.85, theme["surface"], line_color=theme["border"], radius=True),
        _shape_rect(6.85, 1.7, 5.55, 4.85, theme["surface"], line_color=theme["border"], radius=True),
        _shape_rect(0.95, 1.7, 5.55, 0.45, theme["primary"], line_color=None, radius=True),
        _shape_rect(6.85, 1.7, 5.55, 0.45, theme["accent"], line_color=None, radius=True),
    ]
    primary_items, secondary_items = _resolve_split_column_items(slide_ir)
    shapes.append(_shape_text(1.25, 1.82, 4.95, 0.22, left_header, 12, "#FFFFFF", bold=True, align="center"))
    shapes.append(_shape_text(7.15, 1.82, 4.95, 0.22, right_header, 12, "#FFFFFF", bold=True, align="center"))
    shapes.append(
        {
            "shape_type": "bullet_list",
            "left": 1.25,
            "top": 2.45,
            "width": 4.9,
            "height": 3.6,
            "items": [{"text": item, "level": 0} for item in primary_items],
            "color": theme["text"],
            "bullet_char": "•",
            "font_size": 14,
        }
    )
    shapes.append(
        {
            "shape_type": "bullet_list",
            "left": 7.15,
            "top": 2.45,
            "width": 4.9,
            "height": 3.6,
            "items": [{"text": item, "level": 0} for item in secondary_items],
            "color": theme["text"],
            "bullet_char": "•",
            "font_size": 14,
        }
    )
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.2, top=6.2, limit=3)
    return shapes


def _preview_cards_three_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 8.5, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
    ]
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        shapes.append(_shape_text(0.9, 1.2, 9.0, 0.35, subtitle, 12, theme["muted"]))
    hint_text = _collect_slide_hint_text(slide_ir)
    motif = _infer_visual_motif(hint_text)
    is_four_card = len(slide_ir.get("bullets", [])) >= 4 or any(keyword in hint_text for keyword in ("项目", "资源", "工具", "社区", "课程", "书籍"))
    card_limit = 4 if is_four_card else 3
    cards = _pad_cards(_resolve_primary_list_items(slide_ir, limit=card_limit), card_limit, "要点")
    positions = [(0.95, 2.0), (4.62, 2.0), (8.29, 2.0)]
    if is_four_card:
        positions = [(0.95, 1.85), (6.72, 1.85), (0.95, 4.08), (6.72, 4.08)]
    for idx, item in enumerate(cards):
        left, top = positions[idx]
        accent = theme["primary"] if idx % 2 == 0 else theme["accent"]
        card_width = 5.05 if is_four_card else 3.1
        card_height = 1.78 if is_four_card else 3.3
        title_width = 4.2 if is_four_card else 2.7
        desc_top = top + (1.0 if is_four_card else 1.8)
        desc_text = _descriptor_for_card_motif(hint_text, idx)
        shapes.append(_shape_rect(left, top, card_width, card_height, theme["surface"], line_color=theme["border"], radius=True))
        shapes.append(_shape_rect(left, top, card_width, 0.28, accent, line_color=None, radius=True))
        shapes.append(_shape_rect(left + 0.16, top + 0.38, 0.42, 0.42, _decorative_fill_for_motif(motif, idx, theme), line_color=theme["border"], radius=True))
        shapes.append(_shape_text(left + 0.24, top + 0.47, 0.24, 0.14, str(idx + 1), 10, accent, bold=True, align="center"))
        shapes.append(_shape_text(left + 0.2, top + 0.55, title_width, 0.58, item, 14 if is_four_card else 16, theme["text"], bold=True, align="center"))
        shapes.append(_shape_text(left + 0.28, desc_top, title_width - 0.15, 0.4, desc_text, 10 if is_four_card else 11, theme["muted"], align="center"))
        if is_four_card:
            shapes.append(_shape_rect(left + 0.28, top + 1.42, card_width - 0.56, 0.1, theme["surface_alt"], line_color=None, radius=True))
            shapes.append(_shape_rect(left + 0.28, top + 1.42, (card_width - 0.56) * 0.62, 0.1, accent, line_color=None, radius=True))
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.2, top=6.1 if is_four_card else 5.95, limit=3)
    return shapes


def _preview_quadrant_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    axis_y, axis_x = _quadrant_axis_labels_for_motif(slide_ir)
    fills = _quadrant_fill_palette_for_motif(slide_ir, theme)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.45, 8.5, 0.7, slide_ir.get("title", ""), 22, theme["text"], bold=True),
        _shape_rect(6.62, 1.55, 0.06, 4.75, theme["border"], line_color=None),
        _shape_rect(2.05, 3.95, 9.15, 0.06, theme["border"], line_color=None),
        _shape_text(5.45, 1.15, 2.6, 0.25, axis_y, 11, theme["muted"], align="center"),
        _shape_text(5.1, 6.35, 3.4, 0.25, axis_x, 11, theme["muted"], align="center"),
    ]
    items = _pad_cards(_resolve_primary_list_items(slide_ir, limit=4), 4, "象限")
    quadrants = [
        (2.35, 1.75, 4.0, 1.8, fills[0]),
        (6.95, 1.75, 4.0, 1.8, fills[1]),
        (2.35, 4.15, 4.0, 1.8, fills[2]),
        (6.95, 4.15, 4.0, 1.8, fills[3]),
    ]
    for idx, item in enumerate(items):
        left, top, width, height, fill = quadrants[idx]
        shapes.append(_shape_rect(left, top, width, height, fill, line_color=theme["border"], radius=True))
        shapes.append(_shape_text(left + 0.25, top + 0.55, width - 0.5, 0.7, item, 14, theme["text"], bold=True, align="center"))
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.15, top=6.2, limit=4)
    return shapes


def _preview_risk_action_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    left_header, right_header = _risk_action_headers_for_motif(slide_ir)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 8.5, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
        _shape_rect(0.95, 1.7, 5.55, 4.85, "#FEF2F2", line_color=theme["border"], radius=True),
        _shape_rect(6.85, 1.7, 5.55, 4.85, "#ECFDF5", line_color=theme["border"], radius=True),
        _shape_rect(0.95, 1.7, 5.55, 0.45, "#DC2626", line_color=None, radius=True),
        _shape_rect(6.85, 1.7, 5.55, 0.45, "#059669", line_color=None, radius=True),
    ]
    risk_items, action_items = _resolve_split_column_items(slide_ir)
    shapes.append(_shape_text(1.25, 1.82, 4.95, 0.22, left_header, 12, "#FFFFFF", bold=True, align="center"))
    shapes.append(_shape_text(7.15, 1.82, 4.95, 0.22, right_header, 12, "#FFFFFF", bold=True, align="center"))
    shapes.append({"shape_type": "bullet_list", "left": 1.25, "top": 2.45, "width": 4.9, "height": 3.6, "items": [{"text": item, "level": 0} for item in risk_items], "color": theme["text"], "bullet_char": "•", "font_size": 14})
    shapes.append({"shape_type": "bullet_list", "left": 7.15, "top": 2.45, "width": 4.9, "height": 3.6, "items": [{"text": item, "level": 0} for item in action_items], "color": theme["text"], "bullet_char": "•", "font_size": 14})
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.2, top=6.2, limit=3)
    return shapes


def _preview_recommendation_stack_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.45, 8.5, 0.7, slide_ir.get("title", ""), 22, theme["text"], bold=True),
    ]
    items = _pad_cards(_resolve_primary_list_items(slide_ir, limit=4), 4, "建议")
    levels = [(1.75, 9.8), (2.65, 8.2), (3.55, 6.6), (4.45, 5.0)]
    for idx, item in enumerate(items):
        top, width = levels[idx]
        left = (SLIDE_WIDTH_INCHES - width) / 2
        fill = theme["primary"] if idx == 0 else (theme["accent"] if idx == 1 else theme["surface"])
        text_color = "#FFFFFF" if idx < 2 else theme["text"]
        shapes.append(_shape_rect(left, top, width, 0.62, fill, line_color=theme["border"] if idx >= 2 else None, radius=True))
        shapes.append(_shape_text(left + 0.22, top + 0.14, width - 0.44, 0.28, item, 13, text_color, bold=True, align="center"))
        shapes.append(_shape_text(left + 0.22, top - 0.22, width - 0.44, 0.16, _stack_level_label_for_motif(slide_ir, idx), 9, theme["muted"], align="center"))
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=2.2, top=5.45, limit=3)
    return shapes


def _preview_bullet_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.9, 0.55, 7.5, 0.75, slide_ir.get("title", ""), 23, theme["text"], bold=True),
    ]
    subtitle = slide_ir.get("subtitle") or ""
    if subtitle:
        shapes.append(_shape_text(0.92, 1.25, 7.2, 0.4, subtitle, 12, theme["muted"]))
    bullet_items, secondary_component = _resolve_bullet_slide_content(slide_ir)
    shapes.append(
        {
            "shape_type": "bullet_list",
            "left": 0.95,
            "top": 1.95,
            "width": 5.85,
            "height": 4.7,
            "items": [{"text": item, "level": 0} for item in bullet_items],
            "color": theme["text"],
            "bullet_char": "•",
            "font_size": 16,
        }
    )
    shapes.append(_shape_rect(7.35, 1.65, 5.1, 4.95, theme["surface"], line_color=theme["border"], radius=True))
    if secondary_component:
        _append_component_shapes(shapes, secondary_component, theme, left=7.6, top=1.95, width=4.6, height=4.3)
    else:
        _append_secondary_component_shapes(shapes, slide_ir, theme, left=7.6, top=1.95, width=4.6, height=4.3)
    return shapes


def _preview_two_column_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.8, 0.55, 8.0, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
        _shape_rect(0.85, 1.55, 5.75, 5.15, theme["surface"], line_color=theme["border"], radius=True),
        _shape_rect(6.9, 1.55, 5.55, 5.15, theme["surface"], line_color=theme["border"], radius=True),
    ]
    left_component, right_component = _resolve_two_column_components(slide_ir)
    _append_component_shapes(shapes, left_component, theme, left=1.15, top=1.95, width=5.0, height=4.4)
    _append_component_shapes(shapes, right_component, theme, left=7.2, top=1.95, width=4.95, height=4.4)
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.0, top=6.25, limit=3)
    return shapes


def _preview_timeline_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    motif_text = _collect_slide_hint_text(slide_ir)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 7.8, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
        _shape_rect(1.2, 3.45, 10.9, 0.1, theme["border"], line_color=None),
    ]
    bullets = _resolve_primary_list_items(slide_ir, limit=5)
    if not bullets:
        bullets = _fallback_timeline_items(slide_ir, count=4)
    step_width = 10.4 / max(len(bullets), 1)
    for idx, item in enumerate(bullets):
        center_left = 1.2 + idx * step_width + step_width / 2 - 0.25
        card_left = max(0.8, 0.95 + idx * step_width)
        card_top = 1.55 if idx % 2 == 0 else 4.0
        shapes.append(_shape_rect(center_left, 3.18, 0.5, 0.5, theme["primary"], line_color=None, radius=True))
        shapes.append(_shape_text(center_left + 0.07, 3.28, 0.34, 0.18, str(idx + 1), 10, "#FFFFFF", bold=True, align="center"))
        shapes.append(_shape_rect(card_left, card_top, 1.95, 1.05, theme["surface"], line_color=theme["border"], radius=True))
        shapes.append(_shape_rect(card_left, card_top, 1.95, 0.18, theme["accent"] if idx % 2 else theme["primary"], line_color=None, radius=True))
        shapes.append(_shape_text(card_left + 0.18, card_top + 0.18, 1.58, 0.62, item, 12, theme["text"], bold=True))
        shapes.append(_shape_text(card_left + 0.18, card_top + 0.72, 1.58, 0.16, _descriptor_for_card_motif(motif_text, idx), 8, theme["muted"], align="center"))
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.15, top=6.2, limit=4)
    return shapes


def _preview_process_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 7.8, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
    ]
    bullets, secondary_component = _resolve_process_slide_content(slide_ir)
    if not bullets:
        bullets = _fallback_process_items(slide_ir, count=4)
    count = len(bullets)
    box_width = 2.4 if count >= 4 else 2.8
    gap = 0.45
    total_width = count * box_width + (count - 1) * gap
    start_left = max(0.75, (SLIDE_WIDTH_INCHES - total_width) / 2)
    for idx, item in enumerate(bullets):
        left = start_left + idx * (box_width + gap)
        shapes.append(_shape_rect(left, 2.55, box_width, 1.55, theme["surface"], line_color=theme["border"], radius=True))
        shapes.append(_shape_rect(left, 2.55, box_width, 0.35, theme["primary"], line_color=None, radius=True))
        shapes.append(_shape_text(left + 0.18, 3.05, box_width - 0.36, 0.72, item, 13, theme["text"], bold=True, align="center"))
        shapes.append(_shape_text(left + 0.18, 3.7, box_width - 0.36, 0.16, _stack_level_label_for_motif(slide_ir, idx), 8, theme["muted"], align="center"))
        if idx < count - 1:
            arrow_left = left + box_width + 0.08
            shapes.append(_shape_rect(arrow_left, 3.18, 0.28, 0.08, theme["border"], line_color=None))
            shapes.append(_shape_text(arrow_left + 0.05, 2.96, 0.24, 0.2, ">", 12, theme["primary"], bold=True, align="center"))
    if secondary_component:
        _append_component_shapes(shapes, secondary_component, theme, left=1.25, top=5.0, width=10.5, height=0.7)
    else:
        narrative = slide_ir.get("narrative") or slide_ir.get("visual_focus") or ""
        if narrative:
            shapes.append(_shape_text(1.25, 5.15, 10.5, 0.5, narrative, 13, theme["muted"], align="center"))
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=1.25, top=6.15, limit=4)
    return shapes


def _preview_metric_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 8.5, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
    ]
    metrics = _resolve_metric_component(slide_ir).get("items", [])
    card_positions = [
        (0.95, 1.8),
        (6.75, 1.8),
        (0.95, 4.2),
        (6.75, 4.2),
    ]
    for idx, metric in enumerate(metrics[:4]):
        left, top = card_positions[idx]
        shapes.append(_shape_rect(left, top, 5.25, 1.8, theme["surface"], line_color=theme["border"], radius=True))
        shapes.append(_shape_text(left + 0.3, top + 0.25, 4.7, 0.65, metric.get("value", ""), 24, theme["primary"], bold=True))
        shapes.append(_shape_text(left + 0.3, top + 0.9, 4.5, 0.35, metric.get("label", ""), 12, theme["muted"], bold=True))
        if metric.get("caption"):
            shapes.append(_shape_text(left + 0.3, top + 1.2, 4.6, 0.35, metric.get("caption", ""), 10, theme["muted"]))
    return shapes


def _preview_image_focus_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    summary_lines = _summary_lines_for_slide(slide_ir, count=3)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["background"]),
        _shape_text(0.85, 0.55, 7.5, 0.75, slide_ir.get("title", ""), 22, theme["text"], bold=True),
        _shape_rect(0.85, 1.55, 5.4, 5.2, theme["surface"], line_color=theme["border"], radius=True),
        _shape_rect(6.75, 1.55, 5.7, 5.2, theme["surface_alt"], line_color=theme["border"], radius=True),
    ]
    used_component_ids: set[int] = set()
    left_component = _resolve_component_by_slot(slide_ir, "primary", used_component_ids=used_component_ids)
    right_component = _resolve_component_by_slot(slide_ir, "secondary", used_component_ids=used_component_ids) or {
        "type": "image_placeholder",
        "label": _resolved_visual_label_for_slide(slide_ir, "配图区域"),
    }
    _append_component_shapes(shapes, left_component, theme, left=1.15, top=1.95, width=4.7, height=4.4)
    _append_component_shapes(shapes, right_component, theme, left=7.05, top=1.9, width=5.1, height=4.5)
    for idx, summary in enumerate(summary_lines):
        shapes.append(_shape_rect(1.15 + idx * 1.48, 6.15, 1.3, 0.32, theme["surface_alt"], line_color=theme["border"], radius=True))
        shapes.append(_shape_text(1.22 + idx * 1.48, 6.22, 1.16, 0.16, summary, 8, theme["muted"], align="center"))
    return shapes


def _preview_closing_shapes(slide_ir: dict, theme: dict[str, str]) -> list[dict]:
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    badge_text, summary_lines = _build_cover_panel_content(slide_ir)
    shapes = [
        _shape_rect(0.0, 0.0, SLIDE_WIDTH_INCHES, SLIDE_HEIGHT_INCHES, theme["primary"]),
        _shape_rect(1.15, 4.85, 11.0, 0.08, theme["accent"], line_color=None),
        _shape_rect(8.95, 1.55, 2.0, 0.2, theme["accent"], line_color=None),
        _shape_rect(10.65, 1.15, 0.2, 2.0, theme["accent"], line_color=None),
        _shape_rect(1.45, 1.35, 1.0, 1.0, theme["surface"], line_color=None, radius=True),
        _shape_text(2.0, 2.0, 9.2, 1.1, slide_ir.get("title", ""), 28, "#FFFFFF", bold=True, align="center"),
    ]
    shapes.append(_shape_text(1.68, 1.66, 0.55, 0.28, badge_text, 18, theme["primary"], bold=True, align="center"))
    if subtitle:
        shapes.append(_shape_text(2.35, 3.25, 8.4, 0.7, subtitle, 14, "#E0F2FE", align="center"))
    for idx, summary in enumerate(summary_lines):
        shapes.append(_shape_rect(3.0 + idx * 2.1, 4.1, 1.8, 0.38, theme["surface"], line_color=None, radius=True))
        shapes.append(_shape_text(3.08 + idx * 2.1, 4.17, 1.64, 0.18, summary, 9, theme["primary"], bold=(idx == 0), align="center"))
    tag_component = _resolve_component_by_slot(slide_ir, "footer")
    _append_component_shapes(shapes, tag_component, theme, left=3.0, top=4.55, width=7.0, height=1.0)
    _append_footer_tag_shapes(shapes, slide_ir, theme, left=3.2, top=5.65, limit=3)
    return shapes


def _append_secondary_component_shapes(shapes: list[dict], slide_ir: dict, theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    component = _resolve_component_by_slot(slide_ir, "secondary")
    if component:
        _append_component_shapes(shapes, component, theme, left=left, top=top, width=width, height=height)
        return
    narrative = slide_ir.get("narrative") or slide_ir.get("visual_focus") or "补充说明"
    visual_focus = _resolved_visual_label_for_slide(slide_ir, "核心示意图")
    if _preferred_chart_kind_for_slide(slide_ir, visual_focus) != "generic":
        _append_visual_placeholder_preview(shapes, visual_focus, theme, left=left, top=top, width=width, height=min(height, 3.25))
        if narrative and narrative != visual_focus:
            shapes.append(_shape_text(left, top + min(height, 3.25) + 0.18, width, 0.85, narrative, 12, theme["muted"]))
        return
    shapes.append(_shape_text(left, top, width, min(height, 3.0), narrative, 15, theme["text"]))


def _append_component_shapes(
    shapes: list[dict],
    component: Optional[dict],
    theme: dict[str, str],
    *,
    left: float,
    top: float,
    width: float,
    height: float,
) -> None:
    if not isinstance(component, dict):
        return

    component_type = component.get("type")
    if component_type == "bullet_list":
        shapes.append(
            {
                "shape_type": "bullet_list",
                "left": left,
                "top": top,
                "width": width,
                "height": height,
                "items": [{"text": item, "level": 0} for item in component.get("items", [])[:6]],
                "color": theme["text"],
                "bullet_char": "•",
                "font_size": 15,
            }
        )
    elif component_type == "paragraph":
        paragraph_text = component.get("text", "")
        if _looks_like_code(paragraph_text):
            shapes.append(_shape_rect(left, top, width, height, "#111827", line_color=theme["border"], radius=True))
            shapes.append(_shape_rect(left, top, width, 0.2, theme["accent"], line_color=None, radius=True))
            shapes.append(_shape_text(left + 0.18, top + 0.28, width - 0.36, height - 0.4, paragraph_text, 12, "#D1FAE5"))
        else:
            shapes.append(_shape_text(left, top, width, height, paragraph_text, 15, theme["text"]))
    elif component_type == "quote":
        shapes.append(_shape_rect(left, top, width, height, theme["surface_alt"], line_color=theme["border"], radius=True))
        quote_text = component.get("text", "")
        author = component.get("author", "")
        shapes.append(_shape_text(left + 0.25, top + 0.25, width - 0.5, height - 0.75, f"“{quote_text}”", 16, theme["text"]))
        if author:
            shapes.append(_shape_text(left + 0.25, top + height - 0.45, width - 0.5, 0.25, author, 10, theme["muted"]))
    elif component_type == "metric_cards":
        items = component.get("items", [])[:2]
        for idx, item in enumerate(items):
            card_top = top + idx * ((height - 0.2) / max(len(items), 1))
            card_height = max(1.0, (height / max(len(items), 1)) - 0.15)
            shapes.append(_shape_rect(left, card_top, width, card_height, theme["surface_alt"], line_color=theme["border"], radius=True))
            shapes.append(_shape_text(left + 0.2, card_top + 0.18, width - 0.4, 0.55, item.get("value", ""), 20, theme["primary"], bold=True))
            shapes.append(_shape_text(left + 0.2, card_top + 0.75, width - 0.4, 0.25, item.get("label", ""), 10, theme["muted"], bold=True))
            if item.get("caption"):
                shapes.append(_shape_text(left + 0.2, card_top + 1.0, width - 0.4, 0.35, item.get("caption", ""), 9, theme["muted"]))
    elif component_type == "image_placeholder":
        _append_visual_placeholder_preview(shapes, component.get("label", "图片占位"), theme, left=left, top=top, width=width, height=height)
    elif component_type == "tag_list":
        tags = component.get("items", [])[:4]
        for idx, tag in enumerate(tags):
            tag_left = left + idx * 1.7
            shapes.append(_shape_rect(tag_left, top, 1.5, 0.42, "#FFFFFF", line_color=None, radius=True))
            shapes.append(_shape_text(tag_left + 0.08, top + 0.05, 1.32, 0.25, tag, 10, theme["primary"], bold=True, align="center"))


def _shape_rect(left: float, top: float, width: float, height: float, fill_color: str, *, line_color: Optional[str] = None, radius: bool = False) -> dict:
    return {
        "shape_type": "rounded_rect" if radius else "rectangle",
        "left": left,
        "top": top,
        "width": width,
        "height": height,
        "fill_color": fill_color,
        "line_color": line_color,
        "line_width": 1 if line_color else 0,
        "transparency": 0.0,
    }


def _shape_text(
    left: float,
    top: float,
    width: float,
    height: float,
    text: str,
    font_size: int,
    color: str,
    *,
    bold: bool = False,
    align: str = "left",
) -> dict:
    return {
        "shape_type": "textbox",
        "left": left,
        "top": top,
        "width": width,
        "height": height,
        "paragraphs": [
            {
                "text": text,
                "font_size": font_size,
                "bold": bold,
                "color": color,
                "alignment": align,
            }
        ],
        "font_size": font_size,
        "color": color,
    }


def _resolve_two_column_components(slide_ir: dict) -> tuple[Optional[dict], Optional[dict]]:
    used_component_ids: set[int] = set()
    left_component = _resolve_component_by_slot(slide_ir, "primary", used_component_ids=used_component_ids)
    right_component = _resolve_component_by_slot(slide_ir, "secondary", used_component_ids=used_component_ids)
    if not left_component:
        left_component = {"type": "bullet_list", "slot": "primary", "items": slide_ir.get("bullets", [])[:5]}
    if not right_component:
        code_example = _extract_code_example(slide_ir.get("notes", ""))
        narrative = slide_ir.get("narrative")
        if code_example:
            right_component = {"type": "paragraph", "slot": "secondary", "text": code_example}
        elif narrative:
            right_component = {"type": "paragraph", "slot": "secondary", "text": narrative}
        else:
            right_component = {
                "type": "image_placeholder",
                "slot": "secondary",
                "label": _resolved_visual_label_for_slide(slide_ir, "辅助图示"),
            }
    return left_component, right_component


def _component_to_text_items(component: Optional[dict]) -> list[str]:
    if not isinstance(component, dict):
        return []
    component_type = component.get("type")
    if component_type in {"bullet_list", "tag_list"}:
        items = []
        for item in component.get("items", []):
            if isinstance(item, str) and item.strip():
                items.append(item.strip())
            elif isinstance(item, dict):
                text = _as_non_empty_str(item.get("text"))
                if text:
                    items.append(text)
        return items
    if component_type == "paragraph":
        text = _as_non_empty_str(component.get("text"))
        return [text] if text else []
    if component_type == "quote":
        text = _as_non_empty_str(component.get("text"))
        author = _as_non_empty_str(component.get("author"))
        if text and author:
            return [f"{text} - {author}"]
        return [text] if text else []
    return []


def _resolve_split_column_items(slide_ir: dict) -> tuple[list[str], list[str]]:
    used_component_ids: set[int] = set()
    primary_component = _resolve_component_by_slot(slide_ir, "primary", used_component_ids=used_component_ids)
    secondary_component = _resolve_component_by_slot(slide_ir, "secondary", used_component_ids=used_component_ids)
    primary_items = _component_to_text_items(primary_component)
    secondary_items = _component_to_text_items(secondary_component)
    if primary_items or secondary_items:
        left = primary_items[:3] or ["左侧内容待补充"]
        right = secondary_items[:3] or ["右侧内容待补充"]
        return left, right
    return _split_bullets_for_comparison(slide_ir.get("bullets", [])[:6])


def _resolve_primary_list_items(slide_ir: dict, *, limit: int, fallback_items: Optional[list[str]] = None) -> list[str]:
    primary_component = _resolve_component_by_slot(slide_ir, "primary")
    primary_items = _component_to_text_items(primary_component)
    if primary_items:
        return primary_items[:limit]
    bullets = [item for item in slide_ir.get("bullets", []) if isinstance(item, str) and item.strip()]
    if bullets:
        return bullets[:limit]
    return (fallback_items or [])[:limit]


def _resolve_bullet_slide_content(slide_ir: dict) -> tuple[list[str], Optional[dict]]:
    used_component_ids: set[int] = set()
    primary_component = _resolve_component_by_slot(slide_ir, "primary", used_component_ids=used_component_ids)
    primary_items = _component_to_text_items(primary_component)
    if not primary_items:
        primary_items = [item for item in slide_ir.get("bullets", []) if isinstance(item, str) and item.strip()]
    secondary_component = _resolve_component_by_slot(slide_ir, "secondary", used_component_ids=used_component_ids)
    return primary_items[:6], secondary_component


def _resolve_process_slide_content(slide_ir: dict) -> tuple[list[str], Optional[dict]]:
    used_component_ids: set[int] = set()
    primary_component = _resolve_component_by_slot(slide_ir, "primary", used_component_ids=used_component_ids)
    primary_items = _component_to_text_items(primary_component)
    if not primary_items:
        primary_items = [item for item in slide_ir.get("bullets", []) if isinstance(item, str) and item.strip()]
    secondary_component = _resolve_component_by_slot(slide_ir, "secondary", used_component_ids=used_component_ids)
    return primary_items[:4], secondary_component


def _extract_code_example(text: str) -> str:
    note_text = _as_non_empty_str(text)
    if not note_text:
        return ""
    inline_code_matches = re.findall(r"`([^`]{8,260})`", note_text, flags=re.S)
    if inline_code_matches:
        code = inline_code_matches[0].strip()
        return code.replace("; ", ";\n").replace(";if ", ";\nif ")
    return ""


def _looks_like_code(text: str) -> bool:
    normalized = _as_non_empty_str(text)
    if not normalized:
        return False
    lowered = normalized.lower()
    code_signals = ("def ", "class ", "print(", "import ", "return ", "if ", "for ", "while ", "yield", "__init__", "=")
    return "\n" in normalized or any(signal in lowered for signal in code_signals)


def _extract_footer_tags(slide_ir: dict, *, limit: int = 4) -> list[str]:
    tags: list[str] = []
    sources: list[str] = []
    footer_component = _resolve_component_by_slot(slide_ir, "footer")
    sources.extend(_component_to_text_items(footer_component))
    sources.extend(slide_ir.get("bullets", [])[:limit + 2])
    sources.extend([
        _as_non_empty_str(slide_ir.get("subtitle")),
        _as_non_empty_str(slide_ir.get("narrative")),
        _as_non_empty_str(slide_ir.get("visual_focus")),
        _as_non_empty_str(slide_ir.get("notes")),
    ])
    for source in sources:
        if not source:
            continue
        if _looks_like_design_directive(source):
            continue
        fragments = _extract_presentable_fragments(source, limit=2)
        if not fragments and not _looks_like_instructional_text(source):
            fragments = [_compact_preview_text(source, limit=20)]
        for fragment in fragments:
            if fragment and fragment not in tags:
                tags.append(fragment[:20])
            if len(tags) >= limit:
                return tags[:limit]
    if not tags and slide_ir.get("subtitle"):
        tags.append(_as_non_empty_str(slide_ir.get("subtitle"))[:20])
    return tags[:limit]


def _append_footer_tag_shapes(shapes: list[dict], slide_ir: dict, theme: dict[str, str], *, left: float, top: float, limit: int = 3) -> None:
    tags = _extract_footer_tags(slide_ir, limit=limit)
    if not tags:
        return
    for idx, tag in enumerate(tags):
        tag_left = left + idx * 2.05
        fill = theme["surface_alt"] if idx % 2 == 0 else theme["surface"]
        text_color = theme["accent"] if idx == 0 else theme["muted"]
        shapes.append(_shape_rect(tag_left, top, 1.82, 0.42, fill, line_color=theme["border"], radius=True))
        shapes.append(_shape_text(tag_left + 0.08, top + 0.06, 1.66, 0.22, tag, 10, text_color, bold=(idx == 0), align="center"))


def _render_footer_tags(slide, slide_ir: dict, theme: dict[str, str], *, left: float, top: float, limit: int = 3) -> None:
    tags = _extract_footer_tags(slide_ir, limit=limit)
    if not tags:
        return
    for idx, tag in enumerate(tags):
        tag_left = left + idx * 2.05
        fill = theme["surface_alt"] if idx % 2 == 0 else theme["surface"]
        text_color = theme["accent"] if idx == 0 else theme["muted"]
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, tag_left, top, 1.82, 0.42, fill_color=fill, line_color=theme["border"])
        _add_textbox(slide, tag_left + 0.08, top + 0.06, 1.66, 0.22, tag, font_size=10, color=text_color, bold=(idx == 0), align="center")


def _extract_visual_segments(label: str) -> list[str]:
    text = _as_non_empty_str(label)
    if not text:
        return []
    parts = _extract_presentable_fragments(text, limit=3)
    if len(parts) <= 1:
        return parts[:1]
    return parts[:3]


def _segment_frames(left: float, top: float, width: float, height: float, count: int) -> list[tuple[float, float, float, float]]:
    if count <= 1:
        return [(left, top, width, height)]
    if count == 2:
        gap = 0.24
        segment_width = (width - gap) / 2
        return [
            (left, top, segment_width, height),
            (left + segment_width + gap, top, segment_width, height),
        ]
    top_height = max(1.4, height * 0.54)
    bottom_top = top + top_height + 0.24
    bottom_height = max(0.85, height - top_height - 0.24)
    segment_width = (width - 0.24) / 2
    return [
        (left, top, segment_width, top_height),
        (left + segment_width + 0.24, top, segment_width, top_height),
        (left, bottom_top, width, bottom_height),
    ]


def _placeholder_kind_from_text(text: str) -> str:
    lowered = _as_non_empty_str(text).lower()
    if any(keyword in lowered for keyword in ("折线", "趋势", "增长", "line", "走势")):
        return "line_chart"
    if any(keyword in lowered for keyword in ("柱状", "条形", "bar", "histogram")):
        return "bar_chart"
    if any(keyword in lowered for keyword in ("环形", "donut", "doughnut")):
        return "donut_chart"
    if any(keyword in lowered for keyword in ("饼", "占比", "份额", "pie")):
        return "pie_chart"
    if any(keyword in lowered for keyword in ("仪表盘", "仪表", "gauge", "进度盘")):
        return "gauge"
    if any(keyword in lowered for keyword in ("桑基", "流向", "sankey", "流转")):
        return "sankey"
    if any(keyword in lowered for keyword in ("树状", "okr", "层级", "结构图", "组织")):
        return "tree"
    if any(keyword in lowered for keyword in ("雷达", "象限", "矩阵")):
        return "radar"
    if any(keyword in lowered for keyword in ("甘特", "日历", "week", "周")):
        return "gantt"
    if any(keyword in lowered for keyword in ("资源", "书籍", "课程", "工具", "社区", "二维码", "拼图")):
        return "resource"
    if any(keyword in lowered for keyword in ("项目", "里程碑", "实战", "演练", "部署", "提交")):
        return "project"
    if any(keyword in lowered for keyword in ("时间轴", "路线", "里程碑", "路径", "阶段")):
        return "timeline"
    if any(keyword in lowered for keyword in ("类图", "架构", "模块", "流程")):
        return "architecture"
    if any(keyword in lowered for keyword in ("logo", "python", "github", "vscode", "jupyter", "界面", "浏览器", "ide", "系统", "平台", "应用", "后台", "客户端", "仪表盘", "大屏", "原型")):
        return "interface"
    return "generic"


def _fit_width(value: float, maximum: float) -> float:
    return max(0.18, min(value, maximum))


def _append_line_chart_preview(shapes: list[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    chart_left = left + 0.22
    chart_top = top + 0.28
    chart_width = width - 0.44
    chart_height = max(0.5, height - 0.58)
    base_y = chart_top + chart_height - 0.18
    shapes.append(_shape_rect(chart_left, base_y, chart_width, 0.04, theme["border"], line_color=None))
    values = (0.24, 0.42, 0.34, 0.66, 0.82)
    points: list[tuple[float, float]] = []
    for idx, value in enumerate(values):
        point_left = chart_left + idx * max(chart_width / 5, 0.5) + 0.12
        point_top = chart_top + chart_height * (1 - value) - 0.04
        points.append((point_left, point_top))
        shapes.append(_shape_rect(point_left - 0.04, point_top - 0.04, 0.12, 0.12, theme["accent"], line_color=None, radius=True))
        if idx > 0:
            prev_left, prev_top = points[idx - 1]
            segment_width = max(0.2, point_left - prev_left - 0.02)
            avg_top = (prev_top + point_top) / 2 + 0.02
            shapes.append(_shape_rect(prev_left + 0.05, avg_top, segment_width, 0.03, theme["primary"], line_color=None, radius=True))


def _append_bar_chart_preview(shapes: list[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    chart_left = left + 0.26
    base_y = top + height - 0.22
    chart_height = max(0.5, height - 0.58)
    shapes.append(_shape_rect(chart_left, base_y, width - 0.52, 0.04, theme["border"], line_color=None))
    bar_width = max(0.18, (width - 0.8) / 6)
    for idx, value in enumerate((0.35, 0.62, 0.48, 0.82)):
        bar_left = chart_left + 0.2 + idx * (bar_width + 0.16)
        bar_height = chart_height * value
        shapes.append(_shape_rect(bar_left, base_y - bar_height, bar_width, bar_height, theme["primary"] if idx % 2 == 0 else theme["accent"], line_color=None, radius=True))


def _append_distribution_preview(shapes: list[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float, donut: bool) -> None:
    center_left = left + width * 0.18
    center_top = top + 0.36
    shapes.append(_shape_rect(center_left, center_top, width * 0.34, height * 0.44, theme["surface_alt"], line_color=theme["border"], radius=True))
    segment_widths = (0.34, 0.24, 0.18, 0.1)
    offset = center_left + 0.12
    for idx, ratio in enumerate(segment_widths):
        seg_width = max(0.14, width * ratio * 0.52)
        shapes.append(_shape_rect(offset, center_top + 0.22 + idx * 0.18, seg_width, 0.12, theme["accent"] if idx % 2 == 0 else theme["primary"], line_color=None, radius=True))
    if donut:
        shapes.append(_shape_rect(center_left + width * 0.1, center_top + 0.14, width * 0.12, height * 0.18, theme["surface"], line_color=None, radius=True))
    for idx in range(3):
        shapes.append(_shape_rect(left + width * 0.58, top + 0.42 + idx * 0.24, width * 0.24, 0.1, theme["surface_alt"], line_color=None, radius=True))


def _append_gauge_preview(shapes: list[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    shapes.append(_shape_rect(left + 0.28, top + 0.42, width - 0.56, 0.16, theme["surface_alt"], line_color=None, radius=True))
    shapes.append(_shape_rect(left + 0.28, top + 0.42, (width - 0.56) * 0.72, 0.16, theme["accent"], line_color=None, radius=True))
    shapes.append(_shape_text(left + width * 0.34, top + 0.72, width * 0.32, 0.24, "72%", 16, theme["text"], bold=True, align="center"))
    for idx in range(3):
        shapes.append(_shape_rect(left + 0.42 + idx * 0.62, top + 1.16, 0.42, 0.08, theme["border"], line_color=None, radius=True))


def _append_tree_preview(shapes: list[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    shapes.append(_shape_rect(left + width * 0.32, top + 0.28, width * 0.36, 0.28, theme["surface_alt"], line_color=theme["border"], radius=True))
    shapes.append(_shape_rect(left + width * 0.5 - 0.02, top + 0.58, 0.04, 0.22, theme["border"], line_color=None))
    shapes.append(_shape_rect(left + width * 0.2, top + 0.82, width * 0.6, 0.04, theme["border"], line_color=None))
    for idx in range(3):
        node_left = left + width * (0.1 + idx * 0.28)
        shapes.append(_shape_rect(node_left, top + 0.92, width * 0.22, 0.26, theme["surface_alt"], line_color=theme["border"], radius=True))


def _append_sankey_preview(shapes: list[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    for idx in range(3):
        source_top = top + 0.34 + idx * 0.3
        target_top = top + 0.4 + idx * 0.28
        shapes.append(_shape_rect(left + 0.18, source_top, width * 0.16, 0.16, theme["primary"], line_color=None, radius=True))
        shapes.append(_shape_rect(left + width * 0.72, target_top, width * 0.16, 0.16, theme["accent"], line_color=None, radius=True))
        flow_left = left + width * 0.3
        flow_width = width * (0.36 - idx * 0.05)
        shapes.append(_shape_rect(flow_left, source_top + 0.03, flow_width, 0.1, theme["surface_alt"], line_color=None, radius=True))


def _append_segment_preview(shapes: list[dict], segment_label: str, theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    kind = _placeholder_kind_from_text(segment_label)
    shapes.append(_shape_rect(left, top, width, height, theme["surface"], line_color=theme["border"], radius=True))
    title = _compact_preview_text(_presentable_visual_label(segment_label), limit=18) or _default_visual_label(kind)
    shapes.append(_shape_text(left + 0.12, top + height - 0.24, width - 0.24, 0.16, title, 8, theme["muted"], align="center"))
    if kind == "line_chart":
        _append_line_chart_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "bar_chart":
        _append_bar_chart_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "pie_chart":
        _append_distribution_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18, donut=False)
    elif kind == "donut_chart":
        _append_distribution_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18, donut=True)
    elif kind == "gauge":
        _append_gauge_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "tree":
        _append_tree_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "sankey":
        _append_sankey_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    else:
        _append_visual_placeholder_preview(shapes, segment_label, theme, left=left, top=top, width=width, height=height)


def _detect_visual_placeholder_kind(label: str) -> str:
    raw_text = _as_non_empty_str(label)
    raw_segments = [
        part.strip(" -•\t，,。；;")
        for part in re.split(r"\s*(?:\+|＋|｜|\|)\s*", raw_text)
        if part.strip()
    ]
    if len(raw_segments) > 1:
        return "composite"
    return _placeholder_kind_from_text(label)


def _append_visual_placeholder_preview(
    shapes: list[dict],
    label: str,
    theme: dict[str, str],
    *,
    left: float,
    top: float,
    width: float,
    height: float,
) -> None:
    kind = _detect_visual_placeholder_kind(label)
    presentable_label = _presentable_visual_label(label)
    theme_palette = _theme_color_sequence(theme)
    shapes.append(_shape_rect(left, top, width, height, theme["surface"], line_color=theme["border"], radius=True))
    if kind == "composite":
        segments = _extract_visual_segments(label)
        for idx, (seg_left, seg_top, seg_width, seg_height) in enumerate(_segment_frames(left + 0.18, top + 0.18, width - 0.36, height - 0.54, len(segments))):
            _append_segment_preview(shapes, segments[idx], theme, left=seg_left, top=seg_top, width=seg_width, height=seg_height)
    elif kind == "interface":
        badge_text, preview_lines = _build_interface_panel_content(presentable_label)
        shapes.append(_shape_rect(left, top, width, 0.38, theme["primary"], line_color=None, radius=True))
        for idx, dot_color in enumerate(theme_palette[:3]):
            shapes.append(_shape_rect(left + 0.24 + idx * 0.28, top + 0.12, 0.16, 0.16, dot_color, line_color=None, radius=True))
        shapes.append(_shape_rect(left + 0.4, top + 0.75, 1.2, 1.2, theme["surface_alt"], line_color=theme["accent"], radius=True))
        shapes.append(_shape_text(left + 0.57, top + 1.07, 0.86, 0.28, badge_text, 22, theme["accent"], bold=True, align="center"))
        for idx, preview_line in enumerate(preview_lines):
            shapes.append(_shape_text(left + 2.0, top + 0.78 + idx * 0.45, width - 2.35, 0.24, preview_line, 11, theme["muted"]))
    elif kind == "timeline":
        shapes.append(_shape_rect(left + 0.45, top + height * 0.52, width - 0.9, 0.06, theme["border"], line_color=None))
        for idx in range(4):
            node_left = left + 0.8 + idx * max((width - 1.6) / 3, 0.8)
            shapes.append(_shape_rect(node_left, top + height * 0.45, 0.28, 0.28, theme["accent"], line_color=None, radius=True))
            shapes.append(_shape_text(node_left - 0.1, top + height * 0.24, 0.48, 0.16, str(idx + 1), 9, theme["text"], bold=True, align="center"))
    elif kind == "gantt":
        for idx in range(4):
            row_top = top + 0.65 + idx * 0.6
            shapes.append(_shape_rect(left + 0.45, row_top, width - 0.9, 0.14, theme["surface_alt"], line_color=None, radius=True))
            shapes.append(_shape_rect(left + 1.0 + idx * 0.32, row_top, max(1.4, width * 0.32), 0.14, theme["primary"] if idx % 2 == 0 else theme["accent"], line_color=None, radius=True))
        for idx in range(5):
            shapes.append(_shape_text(left + 0.85 + idx * 0.75, top + 0.25, 0.46, 0.16, f"W{idx + 1}", 8, theme["muted"], align="center"))
    elif kind == "radar":
        shapes.append(_shape_rect(left + width / 2 - 0.03, top + 0.65, 0.06, height - 1.3, theme["border"], line_color=None))
        shapes.append(_shape_rect(left + 0.65, top + height / 2 - 0.03, width - 1.3, 0.06, theme["border"], line_color=None))
        quadrant_colors = tuple(theme_palette[:4])
        quadrants = [
            (left + 0.8, top + 0.82),
            (left + width / 2 + 0.18, top + 0.82),
            (left + 0.8, top + height / 2 + 0.18),
            (left + width / 2 + 0.18, top + height / 2 + 0.18),
        ]
        for idx, (q_left, q_top) in enumerate(quadrants):
            shapes.append(_shape_rect(q_left, q_top, width * 0.3, height * 0.22, quadrant_colors[idx], line_color=None, radius=True))
    elif kind == "resource":
        shapes.append(_shape_rect(left + 0.36, top + 0.58, width * 0.54, 0.9, theme["surface_alt"], line_color=theme["border"], radius=True))
        shapes.append(_shape_rect(left + width * 0.73, top + 0.62, width * 0.16, width * 0.16, "#FFFFFF", line_color=theme["border"], radius=True))
        for idx in range(4):
            card_left = left + 0.42 + (idx % 2) * (width * 0.42)
            card_top = top + 1.8 + (idx // 2) * 0.95
            card_width = width * 0.34
            shapes.append(_shape_rect(card_left, card_top, card_width, 0.68, theme["surface_alt"], line_color=theme["border"], radius=True))
            shapes.append(_shape_rect(card_left, card_top, 0.12, 0.68, theme["accent"] if idx % 2 == 0 else theme["primary"], line_color=None, radius=True))
    elif kind == "project":
        for idx in range(4):
            node_left = left + 0.42 + idx * max((width - 1.4) / 4, 0.95)
            node_top = top + 1.0 + (idx % 2) * 0.72
            shapes.append(_shape_rect(node_left, node_top, 0.92, 0.78, theme["surface_alt"], line_color=theme["border"], radius=True))
            shapes.append(_shape_rect(node_left + 0.2, top + height - 0.95, 1.05, 0.08, theme["accent"] if idx % 2 else theme["primary"], line_color=None, radius=True))
            shapes.append(_shape_text(node_left + 0.26, node_top + 0.24, 0.4, 0.16, str(idx + 1), 10, theme["text"], bold=True, align="center"))
    elif kind == "architecture":
        box_specs = [(0.7, 0.8, 1.9), (width / 2 - 1.0, 1.7, 2.0), (width - 2.7, 0.8, 1.9)]
        for idx, (offset_left, offset_top, box_width) in enumerate(box_specs):
            shapes.append(_shape_rect(left + offset_left, top + offset_top, box_width, 0.58, theme["surface_alt"], line_color=theme["border"], radius=True))
            if idx < 2:
                shapes.append(_shape_rect(left + offset_left + box_width - 0.05, top + offset_top + 0.72, 0.1, 0.35, theme["accent"], line_color=None))
    elif kind == "line_chart":
        _append_line_chart_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "bar_chart":
        _append_bar_chart_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "pie_chart":
        _append_distribution_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18, donut=False)
    elif kind == "donut_chart":
        _append_distribution_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18, donut=True)
    elif kind == "gauge":
        _append_gauge_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "tree":
        _append_tree_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    elif kind == "sankey":
        _append_sankey_preview(shapes, theme, left=left, top=top, width=width, height=height - 0.18)
    shapes.append(_shape_text(left + 0.25, top + height - 0.42, width - 0.5, 0.22, presentable_label[:48], 10, theme["muted"], align="center"))


def _render_visual_placeholder(
    slide,
    label: str,
    theme: dict[str, str],
    slide_ir: Optional[dict] = None,
    *,
    left: float,
    top: float,
    width: float,
    height: float,
) -> None:
    kind = _detect_visual_placeholder_kind(label)
    presentable_label = _presentable_visual_label(label)
    theme_palette = _chart_palette_for_slide(slide_ir, theme)
    shape = _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height, fill_color=theme["surface"], line_color=theme["border"])
    shape.line.width = Pt(1.25)
    if kind == "composite":
        segments = _extract_visual_segments(label)
        for idx, (seg_left, seg_top, seg_width, seg_height) in enumerate(_segment_frames(left + 0.18, top + 0.18, width - 0.36, height - 0.54, len(segments))):
            _render_placeholder_segment(slide, segments[idx], theme, left=seg_left, top=seg_top, width=seg_width, height=seg_height)
    elif kind == "interface":
        badge_text, preview_lines = _build_interface_panel_content(presentable_label)
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, 0.38, fill_color=theme["primary"], line_color=None)
        for idx, dot_color in enumerate(theme_palette[:3]):
            _add_shape(slide, MSO_SHAPE.OVAL, left + 0.24 + idx * 0.28, top + 0.1, 0.16, 0.16, fill_color=dot_color, line_color=None)
        _add_shape(slide, MSO_SHAPE.OVAL, left + 0.42, top + 0.74, 1.12, 1.12, fill_color=theme["surface_alt"], line_color=theme["accent"])
        _add_textbox(slide, left + 0.55, top + 1.06, 0.86, 0.28, badge_text, font_size=22, color=theme["accent"], bold=True, align="center")
        for idx, preview_line in enumerate(preview_lines):
            _add_textbox(slide, left + 1.95, top + 0.78 + idx * 0.45, width - 2.35, 0.24, preview_line, font_size=11, color=theme["muted"])
    elif kind == "timeline":
        _add_shape(slide, MSO_SHAPE.RECTANGLE, left + 0.45, top + height * 0.52, width - 0.9, 0.06, fill_color=theme["border"], line_color=None)
        for idx in range(4):
            node_left = left + 0.8 + idx * max((width - 1.6) / 3, 0.8)
            _add_shape(slide, MSO_SHAPE.OVAL, node_left, top + height * 0.45, 0.28, 0.28, fill_color=theme["accent"], line_color=None)
            _add_textbox(slide, node_left - 0.1, top + height * 0.24, 0.48, 0.16, str(idx + 1), font_size=9, color=theme["text"], bold=True, align="center")
    elif kind == "gantt":
        for idx in range(4):
            row_top = top + 0.65 + idx * 0.6
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.45, row_top, width - 0.9, 0.14, fill_color=theme["surface_alt"], line_color=None)
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 1.0 + idx * 0.32, row_top, max(1.4, width * 0.32), 0.14, fill_color=theme["primary"] if idx % 2 == 0 else theme["accent"], line_color=None)
        for idx in range(5):
            _add_textbox(slide, left + 0.85 + idx * 0.75, top + 0.25, 0.46, 0.16, f"W{idx + 1}", font_size=8, color=theme["muted"], align="center")
    elif kind == "radar":
        _add_shape(slide, MSO_SHAPE.RECTANGLE, left + width / 2 - 0.03, top + 0.65, 0.06, height - 1.3, fill_color=theme["border"], line_color=None)
        _add_shape(slide, MSO_SHAPE.RECTANGLE, left + 0.65, top + height / 2 - 0.03, width - 1.3, 0.06, fill_color=theme["border"], line_color=None)
        quadrant_colors = tuple(theme_palette[:4])
        quadrants = [
            (left + 0.8, top + 0.82),
            (left + width / 2 + 0.18, top + 0.82),
            (left + 0.8, top + height / 2 + 0.18),
            (left + width / 2 + 0.18, top + height / 2 + 0.18),
        ]
        for idx, (q_left, q_top) in enumerate(quadrants):
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, q_left, q_top, width * 0.3, height * 0.22, fill_color=quadrant_colors[idx], line_color=None)
    elif kind == "resource":
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.36, top + 0.58, width * 0.54, 0.9, fill_color=theme["surface_alt"], line_color=theme["border"])
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + width * 0.73, top + 0.62, width * 0.16, width * 0.16, fill_color="#FFFFFF", line_color=theme["border"])
        for idx in range(4):
            card_left = left + 0.42 + (idx % 2) * (width * 0.42)
            card_top = top + 1.8 + (idx // 2) * 0.95
            card_width = width * 0.34
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, card_left, card_top, card_width, 0.68, fill_color=theme["surface_alt"], line_color=theme["border"])
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, card_left, card_top, 0.12, 0.68, fill_color=theme["accent"] if idx % 2 == 0 else theme["primary"], line_color=None)
    elif kind == "project":
        for idx in range(4):
            node_left = left + 0.42 + idx * max((width - 1.4) / 4, 0.95)
            node_top = top + 1.0 + (idx % 2) * 0.72
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, node_left, node_top, 0.92, 0.78, fill_color=theme["surface_alt"], line_color=theme["border"])
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, node_left + 0.2, top + height - 0.95, 1.05, 0.08, fill_color=theme["accent"] if idx % 2 else theme["primary"], line_color=None)
            _add_textbox(slide, node_left + 0.26, node_top + 0.24, 0.4, 0.16, str(idx + 1), font_size=10, color=theme["text"], bold=True, align="center")
    elif kind == "architecture":
        box_specs = [(0.7, 0.8, 1.9), (width / 2 - 1.0, 1.7, 2.0), (width - 2.7, 0.8, 1.9)]
        for idx, (offset_left, offset_top, box_width) in enumerate(box_specs):
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + offset_left, top + offset_top, box_width, 0.58, fill_color=theme["surface_alt"], line_color=theme["border"])
            if idx < 2:
                _add_shape(slide, MSO_SHAPE.RECTANGLE, left + offset_left + box_width - 0.05, top + offset_top + 0.72, 0.1, 0.35, fill_color=theme["accent"], line_color=None)
    elif kind == "line_chart":
        _add_line_chart(slide, theme, palette=theme_palette, left=left + 0.22, top=top + 0.24, width=width - 0.44, height=height - 0.58)
    elif kind == "bar_chart":
        _add_bar_chart(slide, theme, palette=theme_palette, left=left + 0.22, top=top + 0.24, width=width - 0.44, height=height - 0.58)
    elif kind == "pie_chart":
        _add_pie_chart(slide, theme, palette=theme_palette, left=left + 0.24, top=top + 0.28, width=width * 0.52, height=height - 0.7, donut=False)
    elif kind == "donut_chart":
        _add_pie_chart(slide, theme, palette=theme_palette, left=left + 0.24, top=top + 0.28, width=width * 0.52, height=height - 0.7, donut=True)
        _add_textbox(slide, left + width * 0.27, top + height * 0.42, width * 0.18, 0.18, "72%", font_size=12, color=theme["text"], bold=True, align="center")
    elif kind == "gauge":
        _render_gauge_diagram(slide, theme, left=left + 0.18, top=top + 0.18, width=width - 0.36, height=height - 0.56)
    elif kind == "tree":
        _render_tree_diagram(slide, theme, left=left + 0.18, top=top + 0.18, width=width - 0.36, height=height - 0.56)
    elif kind == "sankey":
        _render_sankey_diagram(slide, theme, left=left + 0.18, top=top + 0.18, width=width - 0.36, height=height - 0.56)
    _add_textbox(slide, left + 0.25, top + height - 0.42, width - 0.5, 0.22, presentable_label[:48], font_size=10, color=theme["muted"], align="center")


def _apply_chart_point_colors(chart, colors: list[str]) -> None:
    try:
        series = chart.series[0]
    except Exception:
        return
    for idx, point in enumerate(series.points):
        try:
            fill = point.format.fill
            fill.solid()
            fill.fore_color.rgb = _hex_to_rgb(colors[idx % len(colors)])
            point.format.line.fill.background()
        except Exception:
            continue


def _style_chart_axes(chart, theme: dict[str, str]) -> None:
    try:
        chart.has_legend = False
    except Exception:
        pass
    try:
        chart.category_axis.format.line.color.rgb = _hex_to_rgb(theme["border"])
        chart.category_axis.tick_labels.font.size = Pt(9)
        chart.category_axis.tick_labels.font.color.rgb = _hex_to_rgb(theme["muted"])
    except Exception:
        pass
    try:
        chart.value_axis.format.line.color.rgb = _hex_to_rgb(theme["border"])
        chart.value_axis.tick_labels.font.size = Pt(9)
        chart.value_axis.tick_labels.font.color.rgb = _hex_to_rgb(theme["muted"])
        chart.value_axis.has_major_gridlines = False
    except Exception:
        pass


def _add_line_chart(slide, theme: dict[str, str], *, palette: Optional[list[str]] = None, left: float, top: float, width: float, height: float) -> None:
    data = CategoryChartData()
    data.categories = ["Q1", "Q2", "Q3", "Q4", "Q5"]
    data.add_series("趋势", (12, 18, 16, 24, 31))
    graphic = slide.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(left), Inches(top), Inches(width), Inches(height), data)
    chart = graphic.chart
    _style_chart_axes(chart, theme)
    resolved_palette = palette or _theme_color_sequence(theme)
    try:
        chart.series[0].format.line.color.rgb = _hex_to_rgb(resolved_palette[1] if len(resolved_palette) > 1 else theme["accent"])
        chart.series[0].format.line.width = Pt(2.25)
        chart.series[0].marker.format.fill.solid()
        chart.series[0].marker.format.fill.fore_color.rgb = _hex_to_rgb(resolved_palette[0])
        chart.series[0].marker.format.line.color.rgb = _hex_to_rgb(resolved_palette[0])
    except Exception:
        pass


def _add_bar_chart(slide, theme: dict[str, str], *, palette: Optional[list[str]] = None, left: float, top: float, width: float, height: float) -> None:
    data = CategoryChartData()
    data.categories = ["A", "B", "C", "D"]
    data.add_series("分布", (18, 28, 22, 34))
    graphic = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(left), Inches(top), Inches(width), Inches(height), data)
    chart = graphic.chart
    _style_chart_axes(chart, theme)
    _apply_chart_point_colors(chart, (palette or _theme_color_sequence(theme))[:4])


def _add_pie_chart(slide, theme: dict[str, str], *, palette: Optional[list[str]] = None, left: float, top: float, width: float, height: float, donut: bool) -> None:
    data = ChartData()
    data.categories = ["A", "B", "C", "D"]
    data.add_series("占比", (36, 26, 22, 16))
    chart_type = XL_CHART_TYPE.DOUGHNUT if donut else XL_CHART_TYPE.PIE
    graphic = slide.shapes.add_chart(chart_type, Inches(left), Inches(top), Inches(width), Inches(height), data)
    chart = graphic.chart
    try:
        chart.has_legend = False
    except Exception:
        pass
    _apply_chart_point_colors(chart, (palette or _theme_color_sequence(theme))[:4])


def _render_gauge_diagram(slide, theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.12, top + 0.42, width - 0.24, 0.16, fill_color=theme["surface_alt"], line_color=None)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.12, top + 0.42, (width - 0.24) * 0.72, 0.16, fill_color=theme["accent"], line_color=None)
    _add_textbox(slide, left + width * 0.34, top + 0.7, width * 0.32, 0.2, "72%", font_size=16, color=theme["text"], bold=True, align="center")
    for idx in range(3):
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.22 + idx * 0.72, top + 1.12, 0.52, 0.08, fill_color=theme["border"], line_color=None)


def _render_tree_diagram(slide, theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + width * 0.32, top + 0.22, width * 0.36, 0.3, fill_color=theme["surface_alt"], line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.RECTANGLE, left + width * 0.5 - 0.02, top + 0.54, 0.04, 0.26, fill_color=theme["border"], line_color=None)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, left + width * 0.18, top + 0.82, width * 0.64, 0.04, fill_color=theme["border"], line_color=None)
    for idx in range(3):
        node_left = left + width * (0.08 + idx * 0.29)
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, node_left, top + 0.94, width * 0.23, 0.28, fill_color=theme["surface_alt"], line_color=theme["border"])


def _render_sankey_diagram(slide, theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    for idx in range(3):
        source_top = top + 0.28 + idx * 0.34
        target_top = top + 0.34 + idx * 0.3
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.12, source_top, width * 0.18, 0.18, fill_color=theme["primary"], line_color=None)
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + width * 0.72, target_top, width * 0.16, 0.18, fill_color=theme["accent"], line_color=None)
        flow_left = left + width * 0.28
        flow_width = width * (0.38 - idx * 0.05)
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, flow_left, source_top + 0.04, flow_width, 0.1, fill_color=theme["surface_alt"], line_color=None)


def _render_placeholder_segment(slide, segment_label: str, theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    kind = _placeholder_kind_from_text(segment_label)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height, fill_color=theme["surface"], line_color=theme["border"])
    if kind == "line_chart":
        _add_line_chart(slide, theme, left=left + 0.12, top=top + 0.12, width=width - 0.24, height=max(0.55, height - 0.42))
    elif kind == "bar_chart":
        _add_bar_chart(slide, theme, left=left + 0.12, top=top + 0.12, width=width - 0.24, height=max(0.55, height - 0.42))
    elif kind == "pie_chart":
        _add_pie_chart(slide, theme, left=left + 0.08, top=top + 0.08, width=max(0.8, width * 0.64), height=max(0.7, height - 0.32), donut=False)
    elif kind == "donut_chart":
        _add_pie_chart(slide, theme, left=left + 0.08, top=top + 0.08, width=max(0.8, width * 0.64), height=max(0.7, height - 0.32), donut=True)
    elif kind == "gauge":
        _render_gauge_diagram(slide, theme, left=left + 0.08, top=top + 0.08, width=width - 0.16, height=height - 0.26)
    elif kind == "tree":
        _render_tree_diagram(slide, theme, left=left + 0.08, top=top + 0.08, width=width - 0.16, height=height - 0.26)
    elif kind == "sankey":
        _render_sankey_diagram(slide, theme, left=left + 0.08, top=top + 0.08, width=width - 0.16, height=height - 0.26)
    else:
        _render_visual_placeholder(slide, segment_label, theme, left=left, top=top, width=width, height=height)
    _add_textbox(slide, left + 0.12, top + height - 0.18, width - 0.24, 0.12, _compact_preview_text(_presentable_visual_label(segment_label), limit=22) or _default_visual_label(kind), font_size=8, color=theme["muted"], align="center")


def _split_bullets_for_comparison(bullets: list[str]) -> tuple[list[str], list[str]]:
    items = [item for item in bullets if isinstance(item, str) and item.strip()]
    if not items:
        return (["优势待补充"], ["对照项待补充"])
    midpoint = max(1, min(3, (len(items) + 1) // 2))
    left = items[:midpoint]
    right = items[midpoint:]
    if not right:
        right = ["补充对照视角"]
    return left[:3], right[:3]


def _pad_cards(items: list[str], size: int, label_prefix: str) -> list[str]:
    normalized = [item for item in items if isinstance(item, str) and item.strip()]
    while len(normalized) < size:
        normalized.append(f"{label_prefix}{len(normalized) + 1}")
    return normalized[:size]


def _resolve_component_by_slot(slide_ir: dict, slot: str, *, used_component_ids: Optional[set[int]] = None) -> Optional[dict]:
    for component in slide_ir.get("components", []):
        if isinstance(component, dict) and component.get("slot") == slot:
            component_id = id(component)
            if used_component_ids is not None:
                if component_id in used_component_ids:
                    continue
                used_component_ids.add(component_id)
            return component
    for component in slide_ir.get("components", []):
        if isinstance(component, dict) and component.get("slot") == "auto":
            component_id = id(component)
            if used_component_ids is not None:
                if component_id in used_component_ids:
                    continue
                used_component_ids.add(component_id)
            return component
    return None


def _resolve_metric_component(slide_ir: dict) -> dict:
    for component in slide_ir.get("components", []):
        if isinstance(component, dict) and component.get("type") == "metric_cards":
            items = component.get("items", [])
            if items:
                return component
    return {"type": "metric_cards", "items": _build_metric_items_from_bullets(slide_ir.get("bullets", []))}


def _render_ir_slide(prs: Presentation, slide_ir: dict, theme: dict[str, str]) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    theme = _resolve_slide_theme(theme, slide_ir)
    layout_key = slide_ir.get("layout_key", "bullet_list")
    if layout_key == "cover_center":
        _render_cover_slide(slide, slide_ir, theme)
    elif layout_key == "section_divider":
        _render_section_slide(slide, slide_ir, theme)
    elif layout_key == "agenda_grid":
        _render_agenda_slide(slide, slide_ir, theme)
    elif layout_key == "comparison_split":
        _render_comparison_slide(slide, slide_ir, theme)
    elif layout_key == "cards_three":
        _render_cards_three_slide(slide, slide_ir, theme)
    elif layout_key == "quadrant_analysis":
        _render_quadrant_slide(slide, slide_ir, theme)
    elif layout_key == "risk_action":
        _render_risk_action_slide(slide, slide_ir, theme)
    elif layout_key == "recommendation_stack":
        _render_recommendation_stack_slide(slide, slide_ir, theme)
    elif layout_key == "two_column":
        _render_two_column_slide(slide, slide_ir, theme)
    elif layout_key == "timeline_flow":
        _render_timeline_slide(slide, slide_ir, theme)
    elif layout_key == "process_flow":
        _render_process_slide(slide, slide_ir, theme)
    elif layout_key == "metric_cards":
        _render_metric_slide(slide, slide_ir, theme)
    elif layout_key == "image_focus":
        _render_image_focus_slide(slide, slide_ir, theme)
    elif layout_key == "closing":
        _render_closing_slide(slide, slide_ir, theme)
    else:
        _render_bullet_slide(slide, slide_ir, theme)
    _apply_slide_design_directives(slide, slide_ir)


def _render_cover_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    badge_text, preview_lines = _build_cover_panel_content(slide_ir)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 8.3, 0.75, 3.7, 5.4, fill_color=theme["surface_alt"], line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.OVAL, 8.75, 1.15, 1.55, 1.55, fill_color=theme["primary"], line_color=theme["accent"])
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 0.85, 0.9, 0.18, 2.4, fill_color=theme["accent"], line_color=None)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 1.32, 2.05, 5.8, 0.08, fill_color=theme["primary"], line_color=None)
    _add_textbox(slide, 1.35, 1.1, 10.3, 1.1, slide_ir.get("title", ""), font_size=30, color=theme["text"], bold=True)
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        _add_textbox(slide, 1.38, 2.25, 8.7, 0.7, subtitle, font_size=15, color=theme["muted"])
    bullets = slide_ir.get("bullets", [])[:3]
    if bullets:
        _add_bullets(slide, 1.45, 3.2, 5.0, 2.0, bullets, font_size=16, color=theme["muted"])
    _add_textbox(slide, 9.08, 1.58, 0.9, 0.42, badge_text, font_size=24, color=theme["accent"], bold=True, align="center")
    for idx, preview_line in enumerate(preview_lines):
        _add_textbox(slide, 9.08, 3.0 + idx * 0.45, 2.5, 0.22, preview_line, font_size=11, color=theme["muted"])
    _render_footer_tags(slide, slide_ir, theme, left=1.38, top=6.35, limit=3)


def _render_section_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["primary"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.9, 1.1, 11.3, 5.2, fill_color=theme["surface"], line_color=None)
    _add_textbox(slide, 1.5, 2.0, 9.2, 1.0, slide_ir.get("title", ""), font_size=28, color=theme["text"], bold=True)
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        _add_textbox(slide, 1.5, 3.15, 8.2, 0.7, subtitle, font_size=16, color=theme["muted"])


def _render_agenda_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 8.0, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        _add_textbox(slide, 0.9, 1.18, 8.0, 0.35, subtitle, font_size=12, color=theme["muted"])
    positions = [(0.95, 1.8), (6.95, 1.8), (0.95, 4.15), (6.95, 4.15)]
    agenda_items = _resolve_primary_list_items(slide_ir, limit=4)
    for idx, item in enumerate(agenda_items):
        left, top = positions[idx]
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, 5.1, 1.75, fill_color=theme["surface"], line_color=theme["border"])
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, 0.7, 1.75, fill_color=theme["primary"], line_color=None)
        _add_textbox(slide, left + 0.15, top + 0.48, 0.38, 0.22, str(idx + 1), font_size=18, color="#FFFFFF", bold=True, align="center")
        _add_textbox(slide, left + 0.95, top + 0.42, 3.9, 0.65, item, font_size=16, color=theme["text"], bold=True)


def _render_comparison_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    left_header, right_header = _comparison_headers_for_motif(slide_ir)
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 8.5, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.95, 1.7, 5.55, 4.85, fill_color=theme["surface"], line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 6.85, 1.7, 5.55, 4.85, fill_color=theme["surface"], line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.95, 1.7, 5.55, 0.45, fill_color=theme["primary"], line_color=None)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 6.85, 1.7, 5.55, 0.45, fill_color=theme["accent"], line_color=None)
    _add_textbox(slide, 1.25, 1.82, 4.95, 0.22, left_header, font_size=12, color="#FFFFFF", bold=True, align="center")
    _add_textbox(slide, 7.15, 1.82, 4.95, 0.22, right_header, font_size=12, color="#FFFFFF", bold=True, align="center")
    primary_items, secondary_items = _resolve_split_column_items(slide_ir)
    _add_bullets(slide, 1.25, 2.45, 4.9, 3.6, primary_items, font_size=14, color=theme["text"])
    _add_bullets(slide, 7.15, 2.45, 4.9, 3.6, secondary_items, font_size=14, color=theme["text"])
    _render_footer_tags(slide, slide_ir, theme, left=1.2, top=6.2, limit=3)


def _render_bullet_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 7.6, 0.7, slide_ir.get("title", ""), font_size=24, color=theme["text"], bold=True)
    subtitle = slide_ir.get("subtitle") or ""
    if subtitle:
        _add_textbox(slide, 0.9, 1.2, 7.2, 0.35, subtitle, font_size=12, color=theme["muted"])
    bullet_items, secondary_component = _resolve_bullet_slide_content(slide_ir)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 7.35, 1.65, 5.1, 4.95, fill_color=theme["surface"], line_color=theme["border"])
    _add_bullets(slide, 0.95, 1.9, 5.9, 4.9, bullet_items, font_size=17, color=theme["text"])
    if secondary_component:
        _render_component_inside(slide, secondary_component, theme, left=7.6, top=1.95, width=4.6, height=4.3)
    else:
        narrative = slide_ir.get("narrative") or slide_ir.get("visual_focus") or "补充说明"
        visual_focus = _resolved_visual_label_for_slide(slide_ir, "核心示意图")
        if _preferred_chart_kind_for_slide(slide_ir, visual_focus) != "generic":
            _render_visual_placeholder(slide, visual_focus, theme, slide_ir, left=7.6, top=1.95, width=4.6, height=3.25)
            if narrative and narrative != visual_focus:
                _add_textbox(slide, 7.6, 5.38, 4.6, 0.85, narrative, font_size=12, color=theme["muted"])
        else:
            _add_textbox(slide, 7.6, 1.95, 4.6, 3.0, narrative, font_size=15, color=theme["text"])


def _render_two_column_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.8, 0.5, 8.0, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.85, 1.55, 5.75, 5.15, fill_color=theme["surface"], line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 6.9, 1.55, 5.55, 5.15, fill_color=theme["surface"], line_color=theme["border"])
    left_component, right_component = _resolve_two_column_components(slide_ir)
    _render_component_inside(slide, left_component, theme, left=1.15, top=1.95, width=5.0, height=4.4)
    _render_component_inside(slide, right_component, theme, left=7.2, top=1.95, width=4.95, height=4.4)
    _render_footer_tags(slide, slide_ir, theme, left=1.0, top=6.25, limit=3)


def _render_cards_three_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 8.5, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        _add_textbox(slide, 0.9, 1.2, 9.0, 0.35, subtitle, font_size=12, color=theme["muted"])
    hint_text = _collect_slide_hint_text(slide_ir)
    motif = _infer_visual_motif(hint_text)
    is_four_card = len(slide_ir.get("bullets", [])) >= 4 or any(keyword in hint_text for keyword in ("项目", "资源", "工具", "社区", "课程", "书籍"))
    card_limit = 4 if is_four_card else 3
    cards = _pad_cards(_resolve_primary_list_items(slide_ir, limit=card_limit), card_limit, "要点")
    positions = [(0.95, 2.0), (4.62, 2.0), (8.29, 2.0)]
    if is_four_card:
        positions = [(0.95, 1.85), (6.72, 1.85), (0.95, 4.08), (6.72, 4.08)]
    for idx, item in enumerate(cards):
        left, top = positions[idx]
        accent = theme["primary"] if idx % 2 == 0 else theme["accent"]
        card_width = 5.05 if is_four_card else 3.1
        card_height = 1.78 if is_four_card else 3.3
        title_width = 4.2 if is_four_card else 2.7
        desc_top = top + (1.0 if is_four_card else 1.8)
        desc_text = _descriptor_for_card_motif(hint_text, idx)
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, card_width, card_height, fill_color=theme["surface"], line_color=theme["border"])
        _add_shape(slide, MSO_SHAPE.RECTANGLE, left, top, card_width, 0.28, fill_color=accent, line_color=None)
        _add_shape(slide, MSO_SHAPE.OVAL, left + 0.16, top + 0.36, 0.42, 0.42, fill_color=_decorative_fill_for_motif(motif, idx, theme), line_color=theme["border"])
        _add_textbox(slide, left + 0.24, top + 0.47, 0.24, 0.14, str(idx + 1), font_size=10, color=accent, bold=True, align="center")
        _add_textbox(slide, left + 0.2, top + 0.55, title_width, 0.58, item, font_size=14 if is_four_card else 16, color=theme["text"], bold=True, align="center")
        _add_textbox(slide, left + 0.28, desc_top, title_width - 0.15, 0.4, desc_text, font_size=10 if is_four_card else 11, color=theme["muted"], align="center")
        if is_four_card:
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.28, top + 1.42, card_width - 0.56, 0.1, fill_color=theme["surface_alt"], line_color=None)
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left + 0.28, top + 1.42, (card_width - 0.56) * 0.62, 0.1, fill_color=accent, line_color=None)
    _render_footer_tags(slide, slide_ir, theme, left=1.2, top=6.1 if is_four_card else 5.95, limit=3)


def _render_timeline_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    motif_text = _collect_slide_hint_text(slide_ir)
    _add_textbox(slide, 0.85, 0.5, 8.0, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 1.2, 3.45, 10.9, 0.08, fill_color=theme["border"], line_color=None)
    fallback_items = _fallback_timeline_items(slide_ir, count=4)
    bullets = _resolve_primary_list_items(slide_ir, limit=5, fallback_items=fallback_items) or fallback_items
    step_width = 10.4 / max(len(bullets), 1)
    for idx, item in enumerate(bullets):
        center_left = 1.2 + idx * step_width + step_width / 2 - 0.23
        card_left = max(0.8, 0.95 + idx * step_width)
        card_top = 1.55 if idx % 2 == 0 else 4.0
        _add_shape(slide, MSO_SHAPE.OVAL, center_left, 3.15, 0.46, 0.46, fill_color=theme["primary"], line_color=None)
        _add_textbox(slide, center_left + 0.06, 3.25, 0.32, 0.16, str(idx + 1), font_size=10, color="#FFFFFF", bold=True, align="center")
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, card_left, card_top, 1.95, 1.05, fill_color=theme["surface"], line_color=theme["border"])
        _add_shape(slide, MSO_SHAPE.RECTANGLE, card_left, card_top, 1.95, 0.18, fill_color=theme["accent"] if idx % 2 else theme["primary"], line_color=None)
        _add_textbox(slide, card_left + 0.18, card_top + 0.18, 1.58, 0.62, item, font_size=12, color=theme["text"], bold=True)
        _add_textbox(slide, card_left + 0.18, card_top + 0.72, 1.58, 0.16, _descriptor_for_card_motif(motif_text, idx), font_size=8, color=theme["muted"], align="center")
    _render_footer_tags(slide, slide_ir, theme, left=1.15, top=6.2, limit=4)


def _render_quadrant_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    axis_y, axis_x = _quadrant_axis_labels_for_motif(slide_ir)
    fills = _quadrant_fill_palette_for_motif(slide_ir, theme)
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.45, 8.5, 0.7, slide_ir.get("title", ""), font_size=22, color=theme["text"], bold=True)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 6.62, 1.55, 0.06, 4.75, fill_color=theme["border"], line_color=None)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 2.05, 3.95, 9.15, 0.06, fill_color=theme["border"], line_color=None)
    _add_textbox(slide, 5.45, 1.15, 2.6, 0.25, axis_y, font_size=11, color=theme["muted"], align="center")
    _add_textbox(slide, 5.1, 6.35, 3.4, 0.25, axis_x, font_size=11, color=theme["muted"], align="center")
    items = _pad_cards(_resolve_primary_list_items(slide_ir, limit=4), 4, "象限")
    quadrants = [
        (2.35, 1.75, 4.0, 1.8, fills[0]),
        (6.95, 1.75, 4.0, 1.8, fills[1]),
        (2.35, 4.15, 4.0, 1.8, fills[2]),
        (6.95, 4.15, 4.0, 1.8, fills[3]),
    ]
    for idx, item in enumerate(items):
        left, top, width, height, fill = quadrants[idx]
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height, fill_color=fill, line_color=theme["border"])
        _add_textbox(slide, left + 0.25, top + 0.55, width - 0.5, 0.7, item, font_size=14, color=theme["text"], bold=True, align="center")
    _render_footer_tags(slide, slide_ir, theme, left=1.15, top=6.2, limit=4)


def _render_risk_action_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    left_header, right_header = _risk_action_headers_for_motif(slide_ir)
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 8.5, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.95, 1.7, 5.55, 4.85, fill_color="#FEF2F2", line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 6.85, 1.7, 5.55, 4.85, fill_color="#ECFDF5", line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.95, 1.7, 5.55, 0.45, fill_color="#DC2626", line_color=None)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 6.85, 1.7, 5.55, 0.45, fill_color="#059669", line_color=None)
    _add_textbox(slide, 1.25, 1.82, 4.95, 0.22, left_header, font_size=12, color="#FFFFFF", bold=True, align="center")
    _add_textbox(slide, 7.15, 1.82, 4.95, 0.22, right_header, font_size=12, color="#FFFFFF", bold=True, align="center")
    risk_items, action_items = _resolve_split_column_items(slide_ir)
    _add_bullets(slide, 1.25, 2.45, 4.9, 3.6, risk_items, font_size=14, color=theme["text"])
    _add_bullets(slide, 7.15, 2.45, 4.9, 3.6, action_items, font_size=14, color=theme["text"])
    _render_footer_tags(slide, slide_ir, theme, left=1.2, top=6.2, limit=3)


def _render_recommendation_stack_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.45, 8.5, 0.7, slide_ir.get("title", ""), font_size=22, color=theme["text"], bold=True)
    items = _pad_cards(_resolve_primary_list_items(slide_ir, limit=4), 4, "建议")
    levels = [(1.75, 9.8), (2.65, 8.2), (3.55, 6.6), (4.45, 5.0)]
    for idx, item in enumerate(items):
        top, width = levels[idx]
        left = (SLIDE_WIDTH_INCHES - width) / 2
        fill = theme["primary"] if idx == 0 else (theme["accent"] if idx == 1 else theme["surface"])
        text_color = "#FFFFFF" if idx < 2 else theme["text"]
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, 0.62, fill_color=fill, line_color=theme["border"] if idx >= 2 else None)
        _add_textbox(slide, left + 0.22, top + 0.14, width - 0.44, 0.28, item, font_size=13, color=text_color, bold=True, align="center")
        _add_textbox(slide, left + 0.22, top - 0.22, width - 0.44, 0.16, _stack_level_label_for_motif(slide_ir, idx), font_size=9, color=theme["muted"], align="center")
    _render_footer_tags(slide, slide_ir, theme, left=2.2, top=5.45, limit=3)


def _render_process_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 8.0, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    bullets, secondary_component = _resolve_process_slide_content(slide_ir)
    if not bullets:
        bullets = _fallback_process_items(slide_ir, count=4)
    count = len(bullets)
    box_width = 2.4 if count >= 4 else 2.8
    gap = 0.45
    total_width = count * box_width + (count - 1) * gap
    start_left = max(0.75, (SLIDE_WIDTH_INCHES - total_width) / 2)
    for idx, item in enumerate(bullets):
        left = start_left + idx * (box_width + gap)
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, 2.55, box_width, 1.55, fill_color=theme["surface"], line_color=theme["border"])
        _add_shape(slide, MSO_SHAPE.RECTANGLE, left, 2.55, box_width, 0.32, fill_color=theme["primary"], line_color=None)
        _add_textbox(slide, left + 0.18, 3.03, box_width - 0.36, 0.62, item, font_size=13, color=theme["text"], bold=True, align="center")
        _add_textbox(slide, left + 0.18, 3.68, box_width - 0.36, 0.16, _stack_level_label_for_motif(slide_ir, idx), font_size=8, color=theme["muted"], align="center")
        if idx < count - 1:
            arrow_left = left + box_width + 0.08
            _add_shape(slide, MSO_SHAPE.RIGHT_ARROW, arrow_left, 3.02, 0.28, 0.24, fill_color=theme["accent"], line_color=None)
    if secondary_component:
        _render_component_inside(slide, secondary_component, theme, left=1.25, top=5.0, width=10.5, height=0.75)
    else:
        narrative = slide_ir.get("narrative") or slide_ir.get("visual_focus") or ""
        if narrative:
            _add_textbox(slide, 1.25, 5.15, 10.5, 0.4, narrative, font_size=13, color=theme["muted"], align="center")
    _render_footer_tags(slide, slide_ir, theme, left=1.25, top=6.15, limit=4)


def _render_metric_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    _add_textbox(slide, 0.85, 0.5, 8.0, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    metrics = _resolve_metric_component(slide_ir).get("items", [])[:4]
    positions = [(0.95, 1.8), (6.75, 1.8), (0.95, 4.2), (6.75, 4.2)]
    for idx, metric in enumerate(metrics):
        left, top = positions[idx]
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, 5.25, 1.8, fill_color=theme["surface"], line_color=theme["border"])
        _add_textbox(slide, left + 0.3, top + 0.2, 4.7, 0.55, metric.get("value", ""), font_size=24, color=theme["primary"], bold=True)
        _add_textbox(slide, left + 0.3, top + 0.85, 4.7, 0.3, metric.get("label", ""), font_size=12, color=theme["muted"], bold=True)
        if metric.get("caption"):
            _add_textbox(slide, left + 0.3, top + 1.12, 4.7, 0.3, metric.get("caption", ""), font_size=10, color=theme["muted"])


def _render_image_focus_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["background"])
    summary_lines = _summary_lines_for_slide(slide_ir, count=3)
    _add_textbox(slide, 0.85, 0.5, 7.8, 0.7, slide_ir.get("title", ""), font_size=23, color=theme["text"], bold=True)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.85, 1.55, 5.4, 5.2, fill_color=theme["surface"], line_color=theme["border"])
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 6.75, 1.55, 5.7, 5.2, fill_color=theme["surface_alt"], line_color=theme["border"])
    used_component_ids: set[int] = set()
    left_component = _resolve_component_by_slot(slide_ir, "primary", used_component_ids=used_component_ids)
    right_component = _resolve_component_by_slot(slide_ir, "secondary", used_component_ids=used_component_ids) or {
        "type": "image_placeholder",
        "label": _resolved_visual_label_for_slide(slide_ir, "核心示意图"),
    }
    _render_component_inside(slide, left_component, theme, left=1.15, top=1.95, width=4.7, height=4.4)
    _render_component_inside(slide, right_component, theme, left=7.05, top=1.9, width=5.1, height=4.5)
    for idx, summary in enumerate(summary_lines):
        summary_left = 1.15 + idx * 1.48
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, summary_left, 6.15, 1.3, 0.32, fill_color=theme["surface_alt"], line_color=theme["border"])
        _add_textbox(slide, summary_left + 0.07, 6.22, 1.16, 0.16, summary, font_size=8, color=theme["muted"], align="center")


def _render_closing_slide(slide, slide_ir: dict, theme: dict[str, str]) -> None:
    _add_background(slide, theme["primary"])
    badge_text, summary_lines = _build_cover_panel_content(slide_ir)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 1.15, 4.85, 11.0, 0.08, fill_color=theme["accent"], line_color=None)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 8.95, 1.55, 2.0, 0.2, fill_color=theme["accent"], line_color=None)
    _add_shape(slide, MSO_SHAPE.RECTANGLE, 10.65, 1.15, 0.2, 2.0, fill_color=theme["accent"], line_color=None)
    _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 1.45, 1.35, 1.0, 1.0, fill_color=theme["surface"], line_color=None)
    _add_textbox(slide, 2.0, 2.0, 9.3, 0.9, slide_ir.get("title", ""), font_size=30, color="#FFFFFF", bold=True, align="center")
    _add_textbox(slide, 1.68, 1.66, 0.55, 0.28, badge_text, font_size=18, color=theme["primary"], bold=True, align="center")
    subtitle = slide_ir.get("subtitle") or slide_ir.get("narrative") or ""
    if subtitle:
        _add_textbox(slide, 2.25, 3.15, 8.8, 0.55, subtitle, font_size=15, color="#E0F2FE", align="center")
    for idx, summary in enumerate(summary_lines):
        summary_left = 3.0 + idx * 2.1
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, summary_left, 4.1, 1.8, 0.38, fill_color=theme["surface"], line_color=None)
        _add_textbox(slide, summary_left + 0.08, 4.17, 1.64, 0.18, summary, font_size=9, color=theme["primary"], bold=(idx == 0), align="center")
    _render_component_inside(slide, _resolve_component_by_slot(slide_ir, "footer"), theme, left=3.0, top=4.6, width=7.0, height=0.8)
    _render_footer_tags(slide, slide_ir, theme, left=3.2, top=5.65, limit=3)


def _render_component_inside(slide, component: Optional[dict], theme: dict[str, str], *, left: float, top: float, width: float, height: float) -> None:
    if not isinstance(component, dict):
        return
    component_type = component.get("type")
    if component_type == "bullet_list":
        _add_bullets(slide, left, top, width, height, component.get("items", [])[:6], font_size=15, color=theme["text"])
    elif component_type == "paragraph":
        paragraph_text = component.get("text", "")
        if _looks_like_code(paragraph_text):
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height, fill_color="#111827", line_color=theme["border"])
            _add_shape(slide, MSO_SHAPE.RECTANGLE, left, top, width, 0.2, fill_color=theme["accent"], line_color=None)
            _add_textbox(slide, left + 0.18, top + 0.28, width - 0.36, height - 0.4, paragraph_text, font_size=12, color="#D1FAE5", font_name="Consolas")
        else:
            _add_textbox(slide, left, top, width, height, paragraph_text, font_size=15, color=theme["text"])
    elif component_type == "quote":
        _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height, fill_color=theme["surface_alt"], line_color=theme["border"])
        _add_textbox(slide, left + 0.2, top + 0.2, width - 0.4, height - 0.5, f"“{component.get('text', '')}”", font_size=16, color=theme["text"])
        author = component.get("author")
        if author:
            _add_textbox(slide, left + 0.2, top + height - 0.35, width - 0.4, 0.2, author, font_size=10, color=theme["muted"])
    elif component_type == "metric_cards":
        items = component.get("items", [])[:2]
        count = max(len(items), 1)
        for idx, item in enumerate(items):
            card_height = max(1.1, (height / count) - 0.12)
            card_top = top + idx * (card_height + 0.1)
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, left, card_top, width, card_height, fill_color=theme["surface_alt"], line_color=theme["border"])
            _add_textbox(slide, left + 0.18, card_top + 0.15, width - 0.35, 0.45, item.get("value", ""), font_size=20, color=theme["primary"], bold=True)
            _add_textbox(slide, left + 0.18, card_top + 0.65, width - 0.35, 0.2, item.get("label", ""), font_size=10, color=theme["muted"], bold=True)
    elif component_type == "image_placeholder":
        _render_visual_placeholder(slide, component.get("label", "图片占位"), theme, None, left=left, top=top, width=width, height=height)
    elif component_type == "tag_list":
        for idx, tag in enumerate(component.get("items", [])[:4]):
            tag_left = left + idx * 1.7
            _add_shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, tag_left, top, 1.5, 0.42, fill_color="#FFFFFF", line_color=None)
            _add_textbox(slide, tag_left + 0.05, top + 0.04, 1.4, 0.22, tag, font_size=10, color=theme["primary"], bold=True, align="center")


def _add_background(slide, color: str) -> None:
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_WIDTH_INCHES), Inches(SLIDE_HEIGHT_INCHES))
    shape.fill.solid()
    shape.fill.fore_color.rgb = _hex_to_rgb(color)
    shape.line.fill.background()


def _add_shape(slide, shape_type, left: float, top: float, width: float, height: float, *, fill_color: str, line_color: Optional[str]) -> Any:
    shape = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = _hex_to_rgb(fill_color)
    if line_color:
        shape.line.color.rgb = _hex_to_rgb(line_color)
        shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    return shape


def _add_textbox(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    text: str,
    *,
    font_size: int,
    color: str,
    bold: bool = False,
    align: str = "left",
    font_name: str = "Microsoft YaHei",
) -> None:
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    frame = box.text_frame
    frame.word_wrap = True
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    frame.vertical_anchor = MSO_ANCHOR.TOP
    para = frame.paragraphs[0]
    para.text = text or ""
    para.alignment = _alignment_from_text(align)
    run = para.runs[0]
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.color.rgb = _hex_to_rgb(color)
    run.font.name = font_name


def _add_bullets(slide, left: float, top: float, width: float, height: float, bullets: list[str], *, font_size: int, color: str) -> None:
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    frame = box.text_frame
    frame.word_wrap = True
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    if not bullets:
        bullets = ["待补充内容"]
    for idx, bullet in enumerate(bullets):
        para = frame.paragraphs[0] if idx == 0 else frame.add_paragraph()
        para.text = bullet
        para.level = 0
        para.bullet = True
        para.space_after = Pt(8)
        run = para.runs[0]
        run.font.size = Pt(font_size)
        run.font.color.rgb = _hex_to_rgb(color)
        run.font.name = "Microsoft YaHei"


def _alignment_from_text(align: str) -> PP_ALIGN:
    align = str(align or "").strip().lower()
    if align == "center":
        return PP_ALIGN.CENTER
    if align == "right":
        return PP_ALIGN.RIGHT
    return PP_ALIGN.LEFT


def _hex_to_rgb(value: str) -> RGBColor:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        text = "0F172A"
    return RGBColor(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _as_non_empty_str(value: Any) -> str:
    text = str(value).strip() if value is not None else ""
    return text if text else ""
