"""文件导出生成器 - 支持 Word/PPT/Excel/PDF 格式"""
import io
import re
from copy import copy
from typing import Any, Dict, List, Optional
from datetime import datetime

# Word 文档
from docx import Document as DocxDocument
from docx.shared import Inches as DocxInches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

# PPT 演示文稿
from pptx import Presentation
from pptx.util import Inches, Pt as PptPt
from pptx.dml.color import RGBColor as PptRGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN

# Excel 表格
from openpyxl import Workbook
from openpyxl.chart import AreaChart, BarChart, DoughnutChart, LineChart, PieChart, RadarChart, Reference
from openpyxl.styles import Font, Alignment, PatternFill

# PDF 报告
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as RLImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from PIL import Image as PilImage, ImageDraw, ImageFont

EXPORT_FONT_NAME = "Microsoft YaHei"


class ExportGenerator:
    """多格式文件导出生成器"""

    FIELD_LABELS = {
        "title": "标题",
        "document_title": "标题",
        "report_title": "标题",
        "paper_title": "标题",
        "time": "时间",
        "attendees": "参会人",
        "sections": "章节内容",
        "heading": "小节标题",
        "content": "内容",
        "summary": "概述",
        "achievements": "关键成果",
        "issues": "存在问题",
        "nextSteps": "下一步计划",
        "decisions": "决议事项",
        "actionItems": "行动项",
        "conclusion": "总结",
        "analysis": "分析",
        "recommendations": "建议",
        "goals": "目标",
        "schedule": "时间安排",
        "resources": "资源",
        "items": "项目列表",
        "metadata": "文档信息",
        "version": "版本",
        "target_audience": "目标读者",
        "document_type": "文档类型",
        "last_updated": "更新时间",
        "id": "编号",
        "type": "类型",
        "category": "分类",
        "question": "题目",
        "question_text": "题目",
        "questions": "题目",
        "options": "选项",
        "option": "选项",
        "answer": "答案",
        "answers": "答案",
        "correct_answer": "正确答案",
        "correctanswer": "正确答案",
        "explanation": "解析",
        "analysis_text": "分析",
        "score": "分值",
        "notes": "备注",
        "note": "备注",
    }

    NON_CONTENT_KEYS = {"visuals", "charts", "tables", "data_sources", "sources"}
    VISUAL_TYPE_ALIASES = {
        "pie": "pie",
        "pie_chart": "pie",
        "bar": "bar",
        "bar_chart": "bar",
        "column": "bar",
        "column_chart": "bar",
        "vertical_bar": "bar",
        "horizontal_bar": "horizontal_bar",
        "barh": "horizontal_bar",
        "horizontal_bar_chart": "horizontal_bar",
        "line": "line",
        "line_chart": "line",
        "trend": "line",
        "trend_chart": "line",
        "area": "area",
        "area_chart": "area",
        "doughnut": "doughnut",
        "donut": "doughnut",
        "doughnut_chart": "doughnut",
        "donut_chart": "doughnut",
        "ring": "doughnut",
        "ring_chart": "doughnut",
        "stacked_bar": "stacked_bar",
        "stacked_bar_chart": "stacked_bar",
        "stacked_column": "stacked_bar",
        "stacked": "stacked_bar",
        "radar": "radar",
        "radar_chart": "radar",
        "spider": "radar",
        "spider_chart": "radar",
        "funnel": "funnel",
        "funnel_chart": "funnel",
        "table": "table",
        "grid": "table",
    }
    CHART_PALETTE = [
        "#2563EB",
        "#14B8A6",
        "#F59E0B",
        "#EF4444",
        "#8B5CF6",
        "#06B6D4",
        "#84CC16",
        "#F97316",
    ]
    MATCH_STOPWORDS = {
        "数据", "图表", "表格", "分析", "报告", "情况", "内容", "章节", "部分", "本节",
        "相关", "统计", "公开", "最新", "真实", "市场", "环境", "行业", "结构", "变化",
        "说明", "概述", "总结", "河南省", "河南", "图", "表", "the", "and", "for",
        "with", "data", "chart", "charts", "table", "tables", "report", "analysis",
    }

    def __init__(self, data: Dict[str, Any], doc_type: str = "meeting"):
        self.data = data
        self.doc_type = doc_type
        self.title = data.get("title", "智能文档")

    def _escape_pdf_text(self, value: Any) -> str:
        return str(value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def _coerce_float(self, value: Any) -> Optional[float]:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip()
        if not text:
            return None
        normalized = text.replace(",", "").replace("，", "").replace("%", "").strip()
        match = re.search(r"-?\d+(?:\.\d+)?", normalized)
        if not match:
            return None
        try:
            return float(match.group(0))
        except ValueError:
            return None

    def _load_chart_font(self, size: int, *, bold: bool = False) -> Any:
        font_candidates = [
            "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf" if bold else "C:/Windows/Fonts/simsun.ttc",
            "C:/Windows/Fonts/arial.ttf",
        ]
        for candidate in font_candidates:
            if not candidate:
                continue
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
        return ImageFont.load_default()

    def _hex_to_rgb_tuple(self, value: str, default: tuple[int, int, int] = (37, 99, 235)) -> tuple[int, int, int]:
        normalized = str(value or "").strip().lstrip("#")
        if len(normalized) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", normalized):
            return default
        return tuple(int(normalized[index:index + 2], 16) for index in (0, 2, 4))

    def _wrap_chart_text(self, text: Any, limit: int = 16) -> str:
        raw = str(text or "").strip()
        if len(raw) <= limit:
            return raw
        chunks = [raw[index:index + limit] for index in range(0, len(raw), limit)]
        return "\n".join(chunks[:3])

    def _normalize_table_rows(self, rows: Any, columns: list[str]) -> list[list[str]]:
        normalized_rows: list[list[str]] = []
        if not isinstance(rows, list):
            return normalized_rows
        for row in rows:
            if isinstance(row, dict):
                ordered = [self._scalar_to_text(row.get(column, "")) for column in columns] if columns else [
                    self._scalar_to_text(value) for value in row.values()
                ]
                normalized_rows.append(ordered)
            elif isinstance(row, list):
                normalized_rows.append([self._scalar_to_text(value) for value in row])
            else:
                normalized_rows.append([self._scalar_to_text(row)])
        return normalized_rows

    def _normalize_visual_item(self, item: Any, *, fallback_type: str | None = None) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None

        raw_type = str(item.get("type") or item.get("chart_type") or item.get("kind") or fallback_type or "").strip().lower()
        visual_type = self.VISUAL_TYPE_ALIASES.get(raw_type, fallback_type or "")
        if not visual_type and item.get("columns") and item.get("rows"):
            visual_type = "table"
        if visual_type not in {"pie", "bar", "horizontal_bar", "line", "area", "doughnut", "stacked_bar", "radar", "funnel", "table"}:
            return None

        normalized = {
            "type": visual_type,
            "title": str(item.get("title") or item.get("heading") or item.get("name") or "数据图表").strip(),
            "source": str(item.get("source") or item.get("data_source") or item.get("publisher") or "").strip(),
            "description": str(item.get("description") or item.get("insight") or item.get("summary") or "").strip(),
            "unit": str(item.get("unit") or item.get("value_unit") or "").strip(),
        }

        if visual_type == "table":
            columns = item.get("columns") or item.get("headers") or []
            if not isinstance(columns, list):
                columns = []
            columns = [str(column or "").strip() for column in columns if str(column or "").strip()]
            rows = self._normalize_table_rows(item.get("rows") or [], columns)
            if not columns and rows:
                columns = [f"列{index + 1}" for index in range(max(len(row) for row in rows))]
                rows = [row + [""] * (len(columns) - len(row)) for row in rows]
            normalized["columns"] = columns
            normalized["rows"] = rows
            return normalized if columns and rows else None

        labels = item.get("labels") or item.get("categories") or item.get("x_labels") or []
        if not isinstance(labels, list):
            labels = []
        label_texts = [str(label or "").strip() for label in labels if str(label or "").strip()]

        raw_values = item.get("values")
        series_input = item.get("series")
        series: list[dict[str, Any]] = []

        if isinstance(series_input, list) and series_input:
            for index, series_item in enumerate(series_input):
                if not isinstance(series_item, dict):
                    continue
                series_name = str(series_item.get("name") or series_item.get("label") or f"系列{index + 1}").strip()
                raw_data = series_item.get("data") or series_item.get("values") or []
                if not isinstance(raw_data, list):
                    continue
                numeric_values = [self._coerce_float(value) for value in raw_data]
                if any(value is None for value in numeric_values):
                    continue
                series.append({"name": series_name, "values": [float(value) for value in numeric_values]})
        elif isinstance(raw_values, list):
            numeric_values = [self._coerce_float(value) for value in raw_values]
            if all(value is not None for value in numeric_values) and numeric_values:
                series.append({"name": str(item.get("series_name") or item.get("metric") or "数值").strip() or "数值", "values": [float(value) for value in numeric_values]})

        if not series:
            return None

        target_len = len(series[0]["values"])
        if not label_texts:
            label_texts = [f"项目{index + 1}" for index in range(target_len)]
        if len(label_texts) != target_len:
            min_len = min(len(label_texts), target_len)
            label_texts = label_texts[:min_len]
            series = [
                {"name": series_item["name"], "values": series_item["values"][:min_len]}
                for series_item in series
            ]
        if len(label_texts) < 1:
            return None

        normalized["labels"] = label_texts
        normalized["series"] = series
        normalized["values"] = series[0]["values"]
        return normalized

    def _collect_visuals(self, payload: Dict[str, Any] | None = None) -> list[dict[str, Any]]:
        source = payload or self.data
        if not isinstance(source, dict):
            return []
        visuals: list[dict[str, Any]] = []
        visual_groups = (
            ("visuals", None),
            ("charts", None),
            ("tables", "table"),
        )
        for key, fallback_type in visual_groups:
            raw_items = source.get(key)
            if not isinstance(raw_items, list):
                continue
            for item in raw_items:
                normalized = self._normalize_visual_item(item, fallback_type=fallback_type)
                if normalized:
                    visuals.append(normalized)
        return visuals

    def _collect_data_sources(self, payload: Dict[str, Any] | None = None) -> list[dict[str, str]]:
        source = payload or self.data
        if not isinstance(source, dict):
            return []
        raw_items = source.get("data_sources") or source.get("sources") or []
        if not isinstance(raw_items, list):
            return []
        results: list[dict[str, str]] = []
        for item in raw_items:
            if isinstance(item, str):
                text = item.strip()
                if text:
                    results.append({"name": text, "publisher": "", "date": "", "url": "", "note": ""})
                continue
            if not isinstance(item, dict):
                continue
            normalized = {
                "name": str(item.get("name") or item.get("title") or item.get("source") or "").strip(),
                "publisher": str(item.get("publisher") or item.get("organization") or "").strip(),
                "date": str(item.get("date") or item.get("published_at") or "").strip(),
                "url": str(item.get("url") or item.get("link") or "").strip(),
                "note": str(item.get("note") or item.get("summary") or "").strip(),
            }
            if normalized["name"] or normalized["url"]:
                results.append(normalized)
        return results

    def _normalize_match_text(self, value: Any) -> str:
        return re.sub(r"\s+", " ", str(value or "").strip().lower())

    def _tokenize_match_text(self, value: Any) -> set[str]:
        text = self._normalize_match_text(value)
        if not text:
            return set()

        tokens: set[str] = set()
        for word in re.findall(r"[a-z0-9]{2,}", text):
            if word not in self.MATCH_STOPWORDS:
                tokens.add(word)

        for chunk in re.findall(r"[\u4e00-\u9fff]{2,}", text):
            chunk = chunk.strip()
            if len(chunk) <= 4:
                candidates = {chunk}
            else:
                candidates = set()
                for size in range(2, min(6, len(chunk)) + 1):
                    for index in range(0, len(chunk) - size + 1):
                        candidates.add(chunk[index:index + size])
            for candidate in candidates:
                if candidate and candidate not in self.MATCH_STOPWORDS:
                    tokens.add(candidate)
        return tokens

    def _context_to_match_text(self, *parts: Any) -> str:
        collected: list[str] = []
        for part in parts:
            if part in (None, "", [], {}):
                continue
            if isinstance(part, str):
                collected.append(part)
            else:
                collected.extend(line.lstrip() for line in self._flatten_value_lines(part))
        return "\n".join(text for text in collected if text).strip()

    def _visual_to_match_text(self, visual: dict[str, Any]) -> str:
        parts: list[str] = [
            str(visual.get("title") or ""),
            str(visual.get("source") or ""),
            str(visual.get("description") or ""),
            str(visual.get("unit") or ""),
        ]
        parts.extend(str(label or "") for label in (visual.get("labels") or [])[:12])
        parts.extend(str(column or "") for column in (visual.get("columns") or [])[:12])
        for row in (visual.get("rows") or [])[:4]:
            if isinstance(row, list):
                parts.extend(str(value or "") for value in row[:6])
        return "\n".join(part for part in parts if part).strip()

    def _score_visual_match(self, visual: dict[str, Any], context_text: str) -> int:
        normalized_context = self._normalize_match_text(context_text)
        if not normalized_context:
            return 0

        # 显式位置钉选：visual 带 section 字段时，只落位到标题/上下文包含该值的章节
        section_pin = str(
            visual.get("section") or visual.get("target_section") or visual.get("placement") or ""
        ).strip()
        normalized_pin = self._normalize_match_text(section_pin)
        if normalized_pin:
            if len(normalized_pin) >= 2 and normalized_pin in normalized_context:
                return 100
            return 0

        title = str(visual.get("title") or "").strip()
        normalized_title = self._normalize_match_text(title)
        visual_text = self._visual_to_match_text(visual)
        title_tokens = self._tokenize_match_text(title)
        visual_tokens = self._tokenize_match_text(visual_text)
        context_tokens = self._tokenize_match_text(context_text)
        if not context_tokens or not visual_tokens:
            return 0

        score = 0
        if normalized_title and len(normalized_title) >= 4 and normalized_title in normalized_context:
            score += 12
        if normalized_title and len(normalized_context) >= 4 and normalized_context in normalized_title:
            score += 8

        title_overlap = title_tokens & context_tokens
        body_overlap = (visual_tokens - title_tokens) & context_tokens
        score += sum(4 if len(token) >= 4 else 3 for token in title_overlap)
        score += sum(2 if len(token) >= 4 else 1 for token in body_overlap)
        return score

    def _consume_matching_visuals(self, visual_pool: list[dict[str, Any]] | None, *context_parts: Any) -> list[dict[str, Any]]:
        if not visual_pool:
            return []

        context_text = self._context_to_match_text(*context_parts)
        if not context_text:
            return []

        scored = [
            (index, self._score_visual_match(visual, context_text), visual)
            for index, visual in enumerate(visual_pool)
        ]
        matched = [
            (index, score, visual)
            for index, score, visual in scored
            if score >= 4
        ]
        if not matched:
            return []

        matched.sort(key=lambda item: (-item[1], item[0]))
        best_score = matched[0][1]
        cutoff_score = max(4, best_score - 2)
        selected_indexes = {
            index
            for index, score, _ in matched[:4]
            if score >= cutoff_score
        }
        selected_visuals = [visual for index, visual in enumerate(visual_pool) if index in selected_indexes]
        visual_pool[:] = [visual for index, visual in enumerate(visual_pool) if index not in selected_indexes]
        return selected_visuals

    def _measure_text(self, draw: Any, text: str, font: Any) -> tuple[int, int]:
        bbox = draw.multiline_textbbox((0, 0), text or "", font=font, spacing=4)
        return bbox[2] - bbox[0], bbox[3] - bbox[1]

    def _render_chart_image(self, visual: dict[str, Any]) -> bytes | None:
        if visual.get("type") not in {"pie", "bar", "horizontal_bar", "line", "area", "doughnut", "stacked_bar", "radar", "funnel"}:
            return None

        width, height = 1200, 720
        image = PilImage.new("RGB", (width, height), (255, 255, 255))
        draw = ImageDraw.Draw(image)
        title_font = self._load_chart_font(34, bold=True)
        label_font = self._load_chart_font(22)
        small_font = self._load_chart_font(18)
        muted = (71, 85, 105)
        axis = (148, 163, 184)

        title = str(visual.get("title") or "数据图表").strip()
        source = str(visual.get("source") or "").strip()
        description = str(visual.get("description") or "").strip()
        unit = str(visual.get("unit") or "").strip()
        labels = visual.get("labels") or []
        series = visual.get("series") or []
        if not labels or not series:
            return None

        draw.text((60, 36), title, fill=(15, 23, 42), font=title_font)
        if description:
            draw.text((60, 84), self._wrap_chart_text(description, 42), fill=muted, font=small_font)

        palette = [self._hex_to_rgb_tuple(color) for color in self.CHART_PALETTE]

        if visual["type"] in {"pie", "doughnut"}:
            values = series[0]["values"]
            total = sum(value for value in values if value is not None)
            if total <= 0:
                return None
            chart_box = (80, 150, 580, 650)
            start_angle = -90.0
            for index, value in enumerate(values):
                extent = 360.0 * (float(value) / total)
                draw.pieslice(chart_box, start=start_angle, end=start_angle + extent, fill=palette[index % len(palette)], outline=(255, 255, 255), width=3)
                start_angle += extent
            if visual["type"] == "doughnut":
                # 环形图：中心挖空并显示总计
                cx = (chart_box[0] + chart_box[2]) / 2
                cy = (chart_box[1] + chart_box[3]) / 2
                inner_r = (chart_box[2] - chart_box[0]) * 0.28
                draw.ellipse((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), fill=(255, 255, 255))
                total_text = f"{total:.2f}{unit}" if unit else f"{total:.2f}"
                tw, th = self._measure_text(draw, "总计", small_font)
                draw.text((cx - tw / 2, cy - th - 6), "总计", fill=muted, font=small_font)
                tw, th = self._measure_text(draw, total_text, label_font)
                draw.text((cx - tw / 2, cy - 2), total_text, fill=(15, 23, 42), font=label_font)
            legend_x, legend_y = 660, 180
            for index, label in enumerate(labels):
                value = float(values[index])
                pct = 0 if total == 0 else value / total * 100
                y = legend_y + index * 56
                draw.rounded_rectangle((legend_x, y, legend_x + 26, y + 26), radius=6, fill=palette[index % len(palette)])
                legend_text = f"{label}  {value:.2f}{unit} ({pct:.1f}%)" if unit else f"{label}  {value:.2f} ({pct:.1f}%)"
                draw.multiline_text((legend_x + 42, y - 2), self._wrap_chart_text(legend_text, 28), fill=(30, 41, 59), font=label_font, spacing=4)
        elif visual["type"] == "funnel":
            values = [float(value) for value in series[0]["values"]]
            max_value = max(values)
            if max_value <= 0:
                return None
            top, bottom = 150, 650
            center_x, max_width = 620, 620
            group_count = len(labels)
            row_height = (bottom - top) / max(group_count, 1)
            bar_height = min(64, row_height * 0.62)
            for index, label in enumerate(labels):
                value = values[index]
                bar_width = max(40, (value / max_value) * max_width)
                y0 = top + index * row_height + (row_height - bar_height) / 2
                x0 = center_x - bar_width / 2
                color = palette[index % len(palette)]
                draw.rounded_rectangle((x0, y0, x0 + bar_width, y0 + bar_height), radius=10, fill=color)
                # 左侧层级标签
                label_text = self._wrap_chart_text(label, 10)
                tw, th = self._measure_text(draw, label_text, small_font)
                draw.multiline_text((60, y0 + bar_height / 2 - th / 2), label_text, fill=(30, 41, 59), font=small_font, spacing=3)
                # 条形内显示数值（空间足够时），否则放右侧
                pct = value / values[0] * 100 if values[0] else 0
                value_text = f"{value:.2f}{unit} ({pct:.1f}%)" if unit else f"{value:.2f} ({pct:.1f}%)"
                tw, th = self._measure_text(draw, value_text, small_font)
                if bar_width >= tw + 40:
                    draw.text((center_x - tw / 2, y0 + bar_height / 2 - th / 2), value_text, fill=(255, 255, 255), font=small_font)
                else:
                    draw.text((x0 + bar_width + 16, y0 + bar_height / 2 - th / 2), value_text, fill=muted, font=small_font)
                # 相邻层级转化率
                if index > 0 and values[index - 1] > 0:
                    rate = value / values[index - 1] * 100
                    draw.text((center_x + max_width / 2 + 24, y0 + bar_height / 2 - 10), f"转化率 {rate:.1f}%", fill=muted, font=small_font)
        elif visual["type"] == "radar":
            import math

            group_count = len(labels)
            if group_count < 3:
                return None
            max_value = max(max(float(value) for value in series_item["values"]) for series_item in series)
            if max_value <= 0:
                return None
            cx, cy, radius = 400, 410, 210

            def _radar_point(axis_index: int, ratio: float) -> tuple[float, float]:
                angle = math.radians(-90 + axis_index * 360 / group_count)
                return (cx + radius * ratio * math.cos(angle), cy + radius * ratio * math.sin(angle))

            # 同心网格 + 辐条
            for ring in range(1, 5):
                ring_points = [_radar_point(axis_index, ring / 4) for axis_index in range(group_count)]
                draw.polygon(ring_points, outline=(226, 232, 240))
            for axis_index in range(group_count):
                draw.line((cx, cy, *_radar_point(axis_index, 1.0)), fill=(203, 213, 225), width=1)
                lx, ly = _radar_point(axis_index, 1.22)
                label_text = self._wrap_chart_text(labels[axis_index], 6)
                tw, th = self._measure_text(draw, label_text, small_font)
                draw.multiline_text((lx - tw / 2, ly - th / 2), label_text, fill=(30, 41, 59), font=small_font, spacing=3, align="center")
            # 各系列多边形（浅色填充 + 实线描边 + 顶点标记）
            for series_index, series_item in enumerate(series):
                color = palette[series_index % len(palette)]
                light_color = tuple(int(channel + (255 - channel) * 0.78) for channel in color)
                points = [
                    _radar_point(axis_index, float(series_item["values"][axis_index]) / max_value)
                    for axis_index in range(group_count)
                ]
                draw.polygon(points, fill=light_color)
                draw.line(points + [points[0]], fill=color, width=4, joint="curve")
                for px, py in points:
                    draw.ellipse((px - 6, py - 6, px + 6, py + 6), fill=color, outline=(255, 255, 255), width=2)
            # 右侧图例
            legend_x, legend_y = 760, 200
            for series_index, series_item in enumerate(series):
                y = legend_y + series_index * 52
                draw.rounded_rectangle((legend_x, y, legend_x + 26, y + 26), radius=6, fill=palette[series_index % len(palette)])
                legend_name = str(series_item.get("name") or f"系列{series_index + 1}")
                draw.multiline_text((legend_x + 40, y - 2), self._wrap_chart_text(legend_name, 16), fill=(30, 41, 59), font=label_font, spacing=4)
        else:
            top, bottom = 180, 590
            left, right = (140, 980) if visual["type"] in {"bar", "line", "area", "stacked_bar"} else (280, 1030)
            if visual["type"] == "stacked_bar":
                # 堆叠图的纵轴上限取各组系列值之和的最大值
                max_value = max(
                    sum(float(series_item["values"][group_index]) for series_item in series)
                    for group_index in range(len(labels))
                )
            else:
                max_value = max(max(float(value) for value in series_item["values"]) for series_item in series)
            if max_value <= 0:
                return None
            draw.line((left, top, left, bottom), fill=axis, width=3)
            draw.line((left, bottom, right, bottom), fill=axis, width=3)

            for step in range(1, 6):
                if visual["type"] in {"bar", "line", "area", "stacked_bar"}:
                    y = bottom - (bottom - top) * step / 5
                    draw.line((left, y, right, y), fill=(226, 232, 240), width=1)
                    grid_value = max_value * step / 5
                    draw.text((70, y - 12), f"{grid_value:.0f}{unit}", fill=muted, font=small_font)
                else:
                    x = left + (right - left) * step / 5
                    draw.line((x, top, x, bottom), fill=(226, 232, 240), width=1)
                    grid_value = max_value * step / 5
                    draw.text((x - 20, bottom + 18), f"{grid_value:.0f}{unit}", fill=muted, font=small_font)

            group_count = len(labels)
            series_count = len(series)
            if visual["type"] in {"line", "area"}:
                step_x = (right - left) / max(group_count - 1, 1) if group_count > 1 else 0
                point_xs = [
                    (left + step_x * index) if group_count > 1 else (left + right) / 2
                    for index in range(group_count)
                ]
                for group_index, label in enumerate(labels):
                    label_text = self._wrap_chart_text(label, 8)
                    tw, th = self._measure_text(draw, label_text, small_font)
                    draw.multiline_text((point_xs[group_index] - tw / 2, bottom + 26), label_text, fill=(30, 41, 59), font=small_font, spacing=3, align="center")
                for series_index, series_item in enumerate(series):
                    color = palette[series_index % len(palette)]
                    points = [
                        (point_xs[group_index], bottom - (float(series_item["values"][group_index]) / max_value) * (bottom - top - 24))
                        for group_index in range(group_count)
                    ]
                    if visual["type"] == "area" and len(points) > 1:
                        # 面积图：折线下方填充浅色区域
                        light_color = tuple(int(channel + (255 - channel) * 0.78) for channel in color)
                        fill_polygon = [(points[0][0], bottom)] + points + [(points[-1][0], bottom)]
                        draw.polygon(fill_polygon, fill=light_color)
                    if len(points) > 1:
                        draw.line(points, fill=color, width=4, joint="curve")
                    for group_index, (px, py) in enumerate(points):
                        draw.ellipse((px - 7, py - 7, px + 7, py + 7), fill=color, outline=(255, 255, 255), width=2)
                        if series_count == 1:
                            value = float(series_item["values"][group_index])
                            value_text = f"{value:.2f}{unit}" if unit else f"{value:.2f}"
                            tw, th = self._measure_text(draw, value_text, small_font)
                            draw.text((px - tw / 2, py - 30), value_text, fill=muted, font=small_font)
            elif visual["type"] == "stacked_bar":
                group_width = (right - left) / max(group_count, 1)
                bar_width = max(28, min(88, group_width * 0.5))
                for group_index, label in enumerate(labels):
                    base_x = left + group_width * group_index + (group_width - bar_width) / 2
                    current_bottom = float(bottom)
                    for series_index, series_item in enumerate(series):
                        value = float(series_item["values"][group_index])
                        segment_height = (value / max_value) * (bottom - top - 24)
                        y0 = current_bottom - segment_height
                        draw.rectangle((base_x, y0, base_x + bar_width, current_bottom), fill=palette[series_index % len(palette)])
                        current_bottom = y0
                    group_total = sum(float(series_item["values"][group_index]) for series_item in series)
                    total_text = f"{group_total:.2f}{unit}" if unit else f"{group_total:.2f}"
                    tw, th = self._measure_text(draw, total_text, small_font)
                    draw.text((base_x + bar_width / 2 - tw / 2, current_bottom - 28), total_text, fill=muted, font=small_font)
                    label_text = self._wrap_chart_text(label, 6)
                    tw, th = self._measure_text(draw, label_text, small_font)
                    draw.multiline_text((base_x + bar_width / 2 - tw / 2, bottom + 26), label_text, fill=(30, 41, 59), font=small_font, spacing=3, align="center")
            elif visual["type"] == "bar":
                group_width = (right - left) / max(group_count, 1)
                bar_width = max(24, min(72, group_width / max(series_count + 1, 2)))
                for group_index, label in enumerate(labels):
                    base_x = left + group_width * group_index + group_width * 0.18
                    for series_index, series_item in enumerate(series):
                        value = float(series_item["values"][group_index])
                        bar_height = (value / max_value) * (bottom - top - 24)
                        x0 = base_x + series_index * (bar_width + 10)
                        y0 = bottom - bar_height
                        x1 = x0 + bar_width
                        draw.rounded_rectangle((x0, y0, x1, bottom), radius=10, fill=palette[series_index % len(palette)])
                    label_text = self._wrap_chart_text(label, 6)
                    tw, th = self._measure_text(draw, label_text, small_font)
                    draw.multiline_text((base_x, bottom + 26), label_text, fill=(30, 41, 59), font=small_font, spacing=3, align="center")
            else:
                row_height = (bottom - top) / max(group_count, 1)
                bar_height = min(40, row_height * 0.52 / max(series_count, 1))
                for group_index, label in enumerate(labels):
                    base_y = top + group_index * row_height + row_height * 0.22
                    label_text = self._wrap_chart_text(label, 10)
                    tw, th = self._measure_text(draw, label_text, small_font)
                    draw.multiline_text((40, base_y + 4), label_text, fill=(30, 41, 59), font=small_font, spacing=3)
                    for series_index, series_item in enumerate(series):
                        value = float(series_item["values"][group_index])
                        bar_length = (value / max_value) * (right - left - 20)
                        y0 = base_y + series_index * (bar_height + 8)
                        y1 = y0 + bar_height
                        draw.rounded_rectangle((left, y0, left + bar_length, y1), radius=10, fill=palette[series_index % len(palette)])
                        value_text = f"{value:.2f}{unit}" if unit else f"{value:.2f}"
                        draw.text((left + bar_length + 10, y0 + 4), value_text, fill=muted, font=small_font)

            if len(series) > 1:
                legend_y = 110
                for index, series_item in enumerate(series):
                    x = 760 + index * 150
                    draw.rounded_rectangle((x, legend_y, x + 24, legend_y + 24), radius=6, fill=palette[index % len(palette)])
                    draw.text((x + 34, legend_y - 1), str(series_item["name"]), fill=(30, 41, 59), font=small_font)

        if source:
            draw.text((60, height - 50), f"数据来源：{source}", fill=muted, font=small_font)

        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def _append_visuals_to_word(self, doc: DocxDocument, visuals: list[dict[str, Any]], *, heading: str | None = "数据图表", level: int = 1) -> None:
        if not visuals:
            return
        # heading 为 None 时不加分组小标题：逐章节插入的图表自带标题，避免"第X章…图表"这类冗余标题
        if heading:
            doc.add_heading(heading, level=level)
        for visual in visuals:
            doc.add_paragraph(str(visual.get("title") or "数据图表"), style="Intense Quote")
            if visual.get("type") == "table":
                columns = visual.get("columns") or []
                rows = visual.get("rows") or []
                if columns and rows:
                    table = doc.add_table(rows=1, cols=len(columns))
                    table.style = "Table Grid"
                    header_cells = table.rows[0].cells
                    for index, column in enumerate(columns):
                        header_cells[index].text = str(column)
                    for row in rows:
                        cells = table.add_row().cells
                        for index, value in enumerate(row[: len(columns)]):
                            cells[index].text = str(value)
            else:
                image_bytes = self._render_chart_image(visual)
                if image_bytes:
                    paragraph = doc.add_paragraph()
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    run = paragraph.add_run()
                    run.add_picture(io.BytesIO(image_bytes), width=DocxInches(6.2))
            if visual.get("description"):
                doc.add_paragraph(str(visual["description"]))
            if visual.get("source"):
                source_paragraph = doc.add_paragraph()
                source_paragraph.add_run("数据来源：").bold = True
                source_paragraph.add_run(str(visual["source"]))
            doc.add_paragraph("")

    def _append_data_sources_to_word(self, doc: DocxDocument, sources: list[dict[str, str]], *, level: int = 1) -> None:
        if not sources:
            return
        doc.add_heading("数据来源", level=level)
        for source in sources:
            parts = [source.get("name", "")]
            if source.get("publisher"):
                parts.append(source["publisher"])
            if source.get("date"):
                parts.append(source["date"])
            if source.get("url"):
                parts.append(source["url"])
            if source.get("note"):
                parts.append(source["note"])
            doc.add_paragraph(" | ".join(part for part in parts if part), style="List Bullet")

    def _append_visuals_to_pdf(self, elements: list[Any], pdf_styles: dict[str, Any], visuals: list[dict[str, Any]], *, heading: str | None = "数据图表") -> None:
        if not visuals:
            return
        if heading:
            elements.append(Paragraph(self._escape_pdf_text(heading), pdf_styles["heading"]))
            elements.append(Spacer(1, 8))
        for visual in visuals:
            elements.append(Paragraph(self._escape_pdf_text(str(visual.get("title") or "数据图表")), pdf_styles["heading"]))
            elements.append(Spacer(1, 4))
            if visual.get("type") == "table":
                columns = visual.get("columns") or []
                rows = visual.get("rows") or []
                if columns and rows:
                    table_data = [columns, *rows]
                    table = Table(table_data, repeatRows=1)
                    table.setStyle(
                        TableStyle(
                            [
                                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E0F2FE")),
                                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                                ("FONTNAME", (0, 0), (-1, -1), pdf_styles["normal"].fontName),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                            ]
                        )
                    )
                    elements.append(table)
            else:
                image_bytes = self._render_chart_image(visual)
                if image_bytes:
                    preview = PilImage.open(io.BytesIO(image_bytes))
                    pdf_image = RLImage(io.BytesIO(image_bytes), width=6.1 * inch, height=6.1 * inch * (preview.height / preview.width))
                    elements.append(pdf_image)
            elements.append(Spacer(1, 6))
            if visual.get("description"):
                elements.append(Paragraph(self._escape_pdf_text(str(visual["description"])), pdf_styles["normal"]))
                elements.append(Spacer(1, 4))
            if visual.get("source"):
                elements.append(Paragraph(self._escape_pdf_text(f"数据来源：{visual['source']}"), pdf_styles["normal"]))
                elements.append(Spacer(1, 6))

    def _append_data_sources_to_pdf(self, elements: list[Any], pdf_styles: dict[str, Any], sources: list[dict[str, str]]) -> None:
        if not sources:
            return
        elements.append(Paragraph("数据来源", pdf_styles["heading"]))
        elements.append(Spacer(1, 6))
        for source in sources:
            parts = [source.get("name", "")]
            if source.get("publisher"):
                parts.append(source["publisher"])
            if source.get("date"):
                parts.append(source["date"])
            if source.get("url"):
                parts.append(source["url"])
            if source.get("note"):
                parts.append(source["note"])
            elements.append(Paragraph(self._escape_pdf_text(" | ".join(part for part in parts if part)), pdf_styles["normal"]))
            elements.append(Spacer(1, 4))

    def _append_visuals_to_excel(self, ws, row_num: int, visuals: list[dict[str, Any]], *, heading: str = "数据图表") -> int:
        if not visuals:
            return row_num
        ws.cell(row=row_num, column=1, value=heading)
        ws.cell(row=row_num, column=1).font = Font(bold=True, size=13)
        row_num += 1

        for visual_index, visual in enumerate(visuals, start=1):
            ws.cell(row=row_num, column=1, value=str(visual.get("title") or f"图表{visual_index}"))
            ws.cell(row=row_num, column=1).font = Font(bold=True, size=12)
            row_num += 1

            if visual.get("type") == "table":
                columns = visual.get("columns") or []
                rows = visual.get("rows") or []
                for column_index, column in enumerate(columns, start=1):
                    cell = ws.cell(row=row_num, column=column_index, value=str(column))
                    cell.font = Font(bold=True)
                    cell.fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
                row_num += 1
                for row in rows:
                    for column_index, value in enumerate(row, start=1):
                        ws.cell(row=row_num, column=column_index, value=str(value))
                    row_num += 1
            else:
                labels = visual.get("labels") or []
                series = visual.get("series") or []
                data_start_col = 4
                ws.cell(row=row_num, column=data_start_col, value="分类")
                for series_index, series_item in enumerate(series, start=2):
                    ws.cell(
                        row=row_num,
                        column=data_start_col + series_index - 1,
                        value=str(series_item.get("name") or f"系列{series_index - 1}"),
                    )
                row_num += 1
                for label_index, label in enumerate(labels):
                    ws.cell(row=row_num + label_index, column=data_start_col, value=str(label))
                    for series_index, series_item in enumerate(series, start=2):
                        value = series_item["values"][label_index]
                        ws.cell(
                            row=row_num + label_index,
                            column=data_start_col + series_index - 1,
                            value=float(value),
                        )

                data_top = row_num
                data_bottom = row_num + len(labels) - 1
                chart_anchor = f"H{max(data_top - 1, 1)}"
                if visual["type"] in {"pie", "doughnut"}:
                    chart = PieChart() if visual["type"] == "pie" else DoughnutChart()
                    data_ref = Reference(ws, min_col=data_start_col + 1, min_row=data_top - 1, max_row=data_bottom)
                    cats_ref = Reference(ws, min_col=data_start_col, min_row=data_top, max_row=data_bottom)
                    chart.add_data(data_ref, titles_from_data=True)
                    chart.set_categories(cats_ref)
                    chart.height = 9
                    chart.width = 12
                else:
                    if visual["type"] == "line":
                        chart = LineChart()
                        chart.style = 12
                    elif visual["type"] == "area":
                        chart = AreaChart()
                        chart.style = 12
                    elif visual["type"] == "radar":
                        chart = RadarChart()
                        chart.type = "marker"
                    else:
                        chart = BarChart()
                        # 漏斗图无原生 Excel 类型，降级为横向条形图呈现
                        chart.type = "bar" if visual["type"] in {"horizontal_bar", "funnel"} else "col"
                        chart.style = 10
                        if visual["type"] == "stacked_bar":
                            chart.grouping = "stacked"
                            chart.overlap = 100
                    chart.y_axis.title = str(visual.get("unit") or "数值")
                    chart.x_axis.title = "分类"
                    chart.height = 9
                    chart.width = 14
                    data_ref = Reference(
                        ws,
                        min_col=data_start_col + 1,
                        max_col=data_start_col + len(series),
                        min_row=data_top - 1,
                        max_row=data_bottom,
                    )
                    cats_ref = Reference(ws, min_col=data_start_col, min_row=data_top, max_row=data_bottom)
                    chart.add_data(data_ref, titles_from_data=True)
                    chart.set_categories(cats_ref)
                chart.title = str(visual.get("title") or f"图表{visual_index}")
                ws.add_chart(chart, chart_anchor)
                row_num = data_bottom + 18

            if visual.get("description"):
                ws.cell(row=row_num, column=1, value=f"解读：{visual['description']}")
                row_num += 1
            if visual.get("source"):
                ws.cell(row=row_num, column=1, value=f"数据来源：{visual['source']}")
                row_num += 1
            row_num += 2
        return row_num

    def _append_data_sources_to_excel(self, ws, row_num: int) -> int:
        sources = self._collect_data_sources()
        if not sources:
            return row_num
        ws.cell(row=row_num, column=1, value="数据来源")
        ws.cell(row=row_num, column=1).font = Font(bold=True, size=13)
        row_num += 1
        headers = ["名称", "机构", "日期", "链接", "备注"]
        for column_index, header in enumerate(headers, start=1):
            cell = ws.cell(row=row_num, column=column_index, value=header)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
        row_num += 1
        for source in sources:
            values = [source.get("name", ""), source.get("publisher", ""), source.get("date", ""), source.get("url", ""), source.get("note", "")]
            for column_index, value in enumerate(values, start=1):
                ws.cell(row=row_num, column=column_index, value=str(value))
            row_num += 1
        return row_num + 1

    def _label(self, key: Any) -> str:
        if key is None:
            return "内容"
        key_str = str(key)
        normalized_key = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key_str).replace("-", "_").replace(" ", "_").lower()
        if normalized_key in self.FIELD_LABELS:
            return self.FIELD_LABELS[normalized_key]
        return self.FIELD_LABELS.get(key_str, key_str.replace("_", " ").strip().title() or "内容")

    def _is_scalar(self, value: Any) -> bool:
        return isinstance(value, (str, int, float, bool)) or value is None

    def _scalar_to_text(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "是" if value else "否"
        return str(value)

    def _extract_structured_block(self, value: Any) -> tuple[str, Any, Dict[str, Any]] | None:
        if not isinstance(value, dict):
            return None

        heading = (
            value.get("heading")
            or value.get("title")
            or value.get("name")
            or value.get("question")
            or value.get("question_text")
            or ""
        )
        body = None
        for body_key in ("content", "summary", "description", "analysis", "recommendations", "explanation", "notes"):
            if value.get(body_key):
                body = value.get(body_key)
                break

        if not heading and body is None:
            return None

        remaining = {
            k: v for k, v in value.items()
            if k not in {
                "heading", "title", "name", "question", "question_text",
                "content", "summary", "description", "analysis", "recommendations", "explanation", "notes"
            }
            and v not in (None, "", [], {})
        }
        return str(heading).strip(), body, remaining

    def _flatten_value_lines(self, value: Any, indent: int = 0) -> List[str]:
        prefix = "  " * indent
        if self._is_scalar(value):
            text = self._scalar_to_text(value)
            return [f"{prefix}{text}"] if text else []

        lines: List[str] = []
        if isinstance(value, list):
            for item in value:
                if self._is_scalar(item):
                    text = self._scalar_to_text(item)
                    if text:
                        lines.append(f"{prefix}• {text}")
                elif isinstance(item, dict):
                    structured = self._extract_structured_block(item)
                    if structured:
                        heading, body, remaining = structured
                        if heading:
                            lines.append(f"{prefix}• {heading}")
                        if body not in (None, "", [], {}):
                            lines.extend(self._flatten_value_lines(body, indent + 1))
                        if remaining:
                            lines.extend(self._flatten_value_lines(remaining, indent + 1))
                    else:
                        nested_lines = self._flatten_value_lines(item, indent + 1)
                        if nested_lines:
                            first_line = nested_lines[0].lstrip()
                            lines.append(f"{prefix}• {first_line}")
                            lines.extend(nested_lines[1:])
                else:
                    lines.extend(self._flatten_value_lines(item, indent + 1))
            return lines

        if isinstance(value, dict):
            structured = self._extract_structured_block(value)
            if structured:
                heading, body, remaining = structured
                if heading:
                    lines.append(f"{prefix}{heading}")
                if body not in (None, "", [], {}):
                    lines.extend(self._flatten_value_lines(body, indent + 1 if heading else indent))
                if remaining:
                    lines.extend(self._flatten_value_lines(remaining, indent + 1 if heading else indent))
                return lines

            for sub_key, sub_value in value.items():
                label = self._label(sub_key)
                if self._is_scalar(sub_value):
                    text = self._scalar_to_text(sub_value)
                    if text:
                        lines.append(f"{prefix}{label}：{text}")
                else:
                    lines.append(f"{prefix}{label}：")
                    lines.extend(self._flatten_value_lines(sub_value, indent + 1))
            return lines

        text = self._scalar_to_text(value)
        return [f"{prefix}{text}"] if text else []

    def _flatten_dict_rows(self, data: Dict[str, Any], parent_label: str = "") -> List[tuple[str, str]]:
        rows: List[tuple[str, str]] = []
        for key, value in data.items():
            if key == "title" or value in (None, "", [], {}):
                continue

            label = self._label(key)
            full_label = f"{parent_label} / {label}" if parent_label else label

            if self._is_scalar(value):
                text = self._scalar_to_text(value)
                if text:
                    rows.append((full_label, text))
            elif isinstance(value, list):
                scalar_items = [self._scalar_to_text(item) for item in value if self._is_scalar(item) and self._scalar_to_text(item)]
                if scalar_items:
                    rows.append((full_label, "；".join(scalar_items)))
                for index, item in enumerate(value, 1):
                    if isinstance(item, dict):
                        structured = self._extract_structured_block(item)
                        if structured:
                            heading, body, remaining = structured
                            item_label = heading or f"第{index}项"
                            if body not in (None, "", [], {}):
                                rows.append((f"{full_label} / {item_label}", "\n".join(line.lstrip() for line in self._flatten_value_lines(body))))
                            if remaining:
                                rows.extend(self._flatten_dict_rows(remaining, f"{full_label} / {item_label}"))
                        else:
                            rows.extend(self._flatten_dict_rows(item, f"{full_label} / 第{index}项"))
            elif isinstance(value, dict):
                structured = self._extract_structured_block(value)
                if structured:
                    heading, body, remaining = structured
                    item_label = heading or full_label
                    if body not in (None, "", [], {}):
                        rows.append((item_label if not parent_label else f"{parent_label} / {item_label}", "\n".join(line.lstrip() for line in self._flatten_value_lines(body))))
                    if remaining:
                        rows.extend(self._flatten_dict_rows(remaining, item_label if not parent_label else f"{parent_label} / {item_label}"))
                else:
                    rows.extend(self._flatten_dict_rows(value, full_label))

        return rows

    def _remaining_data(self, consumed_keys: set[str]) -> Dict[str, Any]:
        return {
            key: value
            for key, value in self.data.items()
            if key not in consumed_keys and key not in self.NON_CONTENT_KEYS and value not in (None, "", [], {})
        }

    def _apply_docx_global_font(self, doc: DocxDocument) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        def ensure_rfonts(target: Any) -> None:
            try:
                rpr = target.get_or_add_rPr()
                rfonts = rpr.rFonts
                if rfonts is None:
                    rfonts = OxmlElement("w:rFonts")
                    rpr.append(rfonts)
                for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
                    rfonts.set(qn(attr), EXPORT_FONT_NAME)
            except Exception:
                pass

        for style in doc.styles:
            try:
                style.font.name = EXPORT_FONT_NAME
                ensure_rfonts(style._element)
            except Exception:
                continue

        def apply_runs(paragraphs: list[Any]) -> None:
            for paragraph in paragraphs:
                for run in paragraph.runs:
                    try:
                        run.font.name = EXPORT_FONT_NAME
                        ensure_rfonts(run._element)
                    except Exception:
                        continue

        apply_runs(list(doc.paragraphs))
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    apply_runs(list(cell.paragraphs))

    def _apply_ppt_global_font(self, prs: Presentation) -> None:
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

    def _apply_excel_global_font(self, wb: Workbook) -> None:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    if getattr(cell, "value", None) in (None, ""):
                        continue
                    try:
                        new_font = copy(cell.font)
                        new_font.name = EXPORT_FONT_NAME
                        cell.font = new_font
                    except Exception:
                        continue

    def _clean_markdown_heading_text(self, text: str) -> str:
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        cleaned = re.sub(r"^[^0-9A-Za-z\u4e00-\u9fff]+", "", cleaned).strip()
        return cleaned

    def _iter_inline_markdown_tokens(self, text: str) -> List[tuple[str, str]]:
        pattern = re.compile(r"(\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\*[^*\n]+\*|_[^_\n]+_)")
        tokens: List[tuple[str, str]] = []
        last_index = 0
        for match in pattern.finditer(text):
            if match.start() > last_index:
                tokens.append(("text", text[last_index:match.start()]))
            token = match.group(0)
            if token.startswith("**") and token.endswith("**"):
                tokens.append(("bold", token[2:-2]))
            elif token.startswith("__") and token.endswith("__"):
                tokens.append(("bold", token[2:-2]))
            elif token.startswith("`") and token.endswith("`"):
                tokens.append(("code", token[1:-1]))
            elif token.startswith("*") and token.endswith("*"):
                tokens.append(("italic", token[1:-1]))
            elif token.startswith("_") and token.endswith("_"):
                tokens.append(("italic", token[1:-1]))
            last_index = match.end()
        if last_index < len(text):
            tokens.append(("text", text[last_index:]))
        return [(kind, value) for kind, value in tokens if value]

    def _append_inline_markdown_runs(self, paragraph: Any, text: str) -> None:
        normalized = re.sub(r"\s+", " ", str(text or "")).strip()
        if not normalized:
            return

        tokens = self._iter_inline_markdown_tokens(normalized)
        if not tokens:
            paragraph.add_run(normalized)
            return

        for kind, value in tokens:
            run = paragraph.add_run(value)
            if kind == "bold":
                run.bold = True
            elif kind == "italic":
                run.italic = True
            elif kind == "code":
                run.font.name = "Consolas"

    def _add_markdown_paragraph(self, doc: DocxDocument, text: str, *, style: Optional[str] = None) -> None:
        paragraph = doc.add_paragraph(style=style)
        self._append_inline_markdown_runs(paragraph, text)

    def _add_markdown_content(self, doc: DocxDocument, markdown_text: str, *, base_heading_level: int = 1) -> None:
        text = str(markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            return

        in_code_block = False
        code_lines: List[str] = []
        paragraph_lines: List[str] = []

        def flush_paragraph() -> None:
            if not paragraph_lines:
                return
            self._add_markdown_paragraph(doc, " ".join(paragraph_lines))
            paragraph_lines.clear()

        def flush_code_block() -> None:
            if not code_lines:
                return
            for code_line in code_lines:
                paragraph = doc.add_paragraph()
                run = paragraph.add_run(code_line)
                run.font.name = "Consolas"
            code_lines.clear()

        for raw_line in text.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()

            if stripped.startswith("```"):
                flush_paragraph()
                if in_code_block:
                    flush_code_block()
                    in_code_block = False
                else:
                    in_code_block = True
                continue

            if in_code_block:
                code_lines.append(line)
                continue

            if not stripped:
                flush_paragraph()
                continue

            heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
            if heading_match:
                flush_paragraph()
                heading_text = self._clean_markdown_heading_text(heading_match.group(2))
                if heading_text:
                    doc.add_heading(heading_text, level=min(base_heading_level + len(heading_match.group(1)) - 1, 4))
                continue

            if re.fullmatch(r"[-*_]{3,}", stripped):
                flush_paragraph()
                continue

            bullet_match = re.match(r"^[-*+]\s+(.+)$", stripped)
            if bullet_match:
                flush_paragraph()
                self._add_markdown_paragraph(doc, bullet_match.group(1), style="List Bullet")
                continue

            number_match = re.match(r"^\d+[.)]\s+(.+)$", stripped)
            if number_match:
                flush_paragraph()
                self._add_markdown_paragraph(doc, number_match.group(1), style="List Number")
                continue

            quote_match = re.match(r"^>\s+(.+)$", stripped)
            if quote_match:
                flush_paragraph()
                paragraph = doc.add_paragraph()
                run = paragraph.add_run(quote_match.group(1))
                run.italic = True
                continue

            table_match = stripped.startswith("|") and stripped.endswith("|")
            if table_match:
                flush_paragraph()
                cells = [cell.strip() for cell in stripped.strip("|").split("|")]
                if all(re.fullmatch(r":?-{3,}:?", cell or "") for cell in cells):
                    continue
                self._add_markdown_paragraph(doc, "    ".join(cell for cell in cells if cell))
                continue

            paragraph_lines.append(stripped)

        flush_paragraph()
        if in_code_block:
            flush_code_block()

    # ─── Word 文档生成 ──────────────────────────────────
    def generate_word(self) -> bytes:
        """生成 Word 文档 (.docx)"""
        doc = DocxDocument()
        pending_visuals = self._collect_visuals()

        # 标题
        title_para = doc.add_heading(self.title, level=0)
        title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # 根据文档类型添加内容
        if self.doc_type == "meeting" and "sections" in self.data:
            self._add_meeting_content(doc, pending_visuals=pending_visuals)
        elif self.doc_type == "report" and "summary" in self.data:
            self._add_report_content(doc, pending_visuals=pending_visuals)
        else:
            self._add_generic_content(doc, pending_visuals=pending_visuals)

        self._append_visuals_to_word(doc, pending_visuals, level=1)
        self._append_data_sources_to_word(doc, self._collect_data_sources(), level=1)

        # 保存到字节流
        self._apply_docx_global_font(doc)
        buffer = io.BytesIO()
        doc.save(buffer)
        buffer.seek(0)
        return buffer.getvalue()

    def _add_meeting_content(self, doc: DocxDocument, *, pending_visuals: list[dict[str, Any]] | None = None):
        """添加会议纪要内容"""
        # 时间
        if "time" in self.data:
            p = doc.add_paragraph()
            p.add_run("时间：").bold = True
            p.add_run(str(self.data["time"]))

        # 参会人
        if "attendees" in self.data:
            p = doc.add_paragraph()
            p.add_run("参会人：").bold = True
            attendees = self.data["attendees"]
            if isinstance(attendees, list):
                p.add_run(", ".join(attendees))
            else:
                p.add_run(str(attendees))

        # 章节内容
        if "sections" in self.data and isinstance(self.data["sections"], list):
            for section in self.data["sections"]:
                if isinstance(section, dict):
                    heading = section.get("heading", "")
                    content = section.get("content", "")
                    if heading:
                        doc.add_heading(heading, level=1)
                    if isinstance(content, str):
                        self._add_markdown_content(doc, content, base_heading_level=2)
                    else:
                        for line in self._flatten_value_lines(content):
                            doc.add_paragraph(line.lstrip())
                elif isinstance(section, str):
                    self._add_markdown_content(doc, section, base_heading_level=2)
                if isinstance(section, dict):
                    section_visuals = self._collect_visuals(section)
                    section_visuals.extend(self._consume_matching_visuals(pending_visuals, heading, content))
                    self._append_visuals_to_word(doc, section_visuals, heading=None, level=2)

        # 决议事项
        if "decisions" in self.data and isinstance(self.data["decisions"], list):
            doc.add_heading("决议事项", level=1)
            for decision in self.data["decisions"]:
                doc.add_paragraph(decision, style="List Bullet")

        # 行动项
        if "actionItems" in self.data and isinstance(self.data["actionItems"], list):
            doc.add_heading("行动项", level=1)
            for item in self.data["actionItems"]:
                doc.add_paragraph(item, style="List Number")

        remaining = self._remaining_data({"title", "time", "attendees", "sections", "decisions", "actionItems"})
        if remaining:
            self._add_generic_content(doc, remaining, pending_visuals=pending_visuals)

    def _add_report_content(self, doc: DocxDocument, *, pending_visuals: list[dict[str, Any]] | None = None):
        """添加工作报告内容"""
        has_structured_sections = isinstance(self.data.get("sections"), list) and any(
            isinstance(section, dict) for section in self.data["sections"]
        )

        # 概述
        if "summary" in self.data:
            doc.add_heading("概述", level=1)
            if isinstance(self.data["summary"], str):
                self._add_markdown_content(doc, self.data["summary"], base_heading_level=2)
            else:
                for line in self._flatten_value_lines(self.data["summary"]):
                    doc.add_paragraph(line.lstrip())
            if not has_structured_sections:
                self._append_visuals_to_word(
                    doc,
                    self._consume_matching_visuals(pending_visuals, "概述", self.data["summary"]),
                    heading="概述图表",
                    level=2,
                )

        # 章节型报告：结构化 sections 作为正式章节渲染为一级标题，
        # 不再降级到"章节内容"分组下的二级标题（否则导出的文档里章节结构丢失）
        if has_structured_sections:
            for section in self.data["sections"]:
                if isinstance(section, dict):
                    heading = section.get("heading") or section.get("title") or ""
                    content = section.get("content") or section.get("summary") or ""
                    if heading:
                        doc.add_heading(str(heading), level=1)
                    if isinstance(content, str):
                        self._add_markdown_content(doc, content, base_heading_level=2)
                    else:
                        for line in self._flatten_value_lines(content):
                            doc.add_paragraph(line.lstrip())
                    section_visuals = self._collect_visuals(section)
                    section_visuals.extend(
                        self._consume_matching_visuals(pending_visuals, heading or "本节", content)
                    )
                    self._append_visuals_to_word(doc, section_visuals, heading=None, level=2)
                elif isinstance(section, str):
                    self._add_markdown_content(doc, section, base_heading_level=2)

        # 关键成果
        if "achievements" in self.data and isinstance(self.data["achievements"], list):
            doc.add_heading("关键成果", level=1)
            for item in self.data["achievements"]:
                for line in self._flatten_value_lines(item):
                    stripped = line.lstrip()
                    doc.add_paragraph(stripped[2:] if stripped.startswith("• ") else stripped, style="List Bullet")
            if not has_structured_sections:
                self._append_visuals_to_word(
                    doc,
                    self._consume_matching_visuals(pending_visuals, "关键成果", self.data["achievements"]),
                    heading="关键成果图表",
                    level=2,
                )

        # 存在问题
        if "issues" in self.data and isinstance(self.data["issues"], list):
            doc.add_heading("存在问题", level=1)
            for item in self.data["issues"]:
                for line in self._flatten_value_lines(item):
                    stripped = line.lstrip()
                    doc.add_paragraph(stripped[2:] if stripped.startswith("• ") else stripped, style="List Bullet")
            if not has_structured_sections:
                self._append_visuals_to_word(
                    doc,
                    self._consume_matching_visuals(pending_visuals, "存在问题", self.data["issues"]),
                    heading="存在问题图表",
                    level=2,
                )

        # 下一步计划
        if "nextSteps" in self.data and isinstance(self.data["nextSteps"], list):
            doc.add_heading("下一步计划", level=1)
            for item in self.data["nextSteps"]:
                for line in self._flatten_value_lines(item):
                    stripped = line.lstrip()
                    doc.add_paragraph(stripped[2:] if stripped.startswith("• ") else stripped, style="List Number")
            if not has_structured_sections:
                self._append_visuals_to_word(
                    doc,
                    self._consume_matching_visuals(pending_visuals, "下一步计划", self.data["nextSteps"]),
                    heading="下一步计划图表",
                    level=2,
                )

        consumed_keys = {"title", "summary", "achievements", "issues", "nextSteps"}
        if has_structured_sections:
            consumed_keys = consumed_keys | {"sections"}
        remaining = self._remaining_data(consumed_keys)
        if remaining:
            self._add_generic_content(doc, remaining, pending_visuals=pending_visuals)

    def _add_generic_content(
        self,
        doc: DocxDocument,
        data: Dict[str, Any] | None = None,
        *,
        pending_visuals: list[dict[str, Any]] | None = None,
    ):
        """通用内容处理：将结构化数据渲染为可读文档，而不是原始 JSON"""
        data = data or self.data
        for key, value in data.items():
            if key == "title" or key in self.NON_CONTENT_KEYS or not value:
                continue

            if key == "sections" and isinstance(value, list):
                doc.add_heading(self._label(key), level=1)
                for section in value:
                    if isinstance(section, dict):
                        heading = section.get("heading") or section.get("title") or ""
                        content = section.get("content") or section.get("summary") or ""
                        if heading:
                            doc.add_heading(str(heading), level=2)
                        if isinstance(content, str):
                            self._add_markdown_content(doc, content, base_heading_level=3)
                        else:
                            for line in self._flatten_value_lines(content):
                                stripped = line.lstrip()
                                if stripped.startswith("• "):
                                    doc.add_paragraph(stripped[2:], style="List Bullet")
                                else:
                                    doc.add_paragraph(stripped)
                    elif isinstance(section, str):
                        self._add_markdown_content(doc, section, base_heading_level=3)
                    if isinstance(section, dict):
                        section_heading = section.get("heading") or section.get("title") or "本节"
                        section_visuals = self._collect_visuals(section)
                        section_visuals.extend(self._consume_matching_visuals(pending_visuals, section_heading, content))
                        self._append_visuals_to_word(doc, section_visuals, heading=None, level=2)
                continue

            doc.add_heading(self._label(key), level=1)
            if isinstance(value, str):
                self._add_markdown_content(doc, value, base_heading_level=2)
            else:
                for line in self._flatten_value_lines(value):
                    stripped = line.lstrip()
                    if stripped.startswith("• "):
                        doc.add_paragraph(stripped[2:], style="List Bullet")
                    else:
                        doc.add_paragraph(stripped)
            self._append_visuals_to_word(
                doc,
                self._consume_matching_visuals(pending_visuals, self._label(key), value),
                heading=f"{self._label(key)}图表",
                level=2,
            )

    # ── 元素结构归一化（兼容扁平格式和嵌套格式） ─────────────
    def _normalize_element(self, element: dict) -> dict:
        """
        将AI输出的扁平结构转换为导出器期望的嵌套结构
        
        格式A（嵌套）：{position: {x,y}, size: {width,height}, style: {...}}
        格式B（扁平）：{x, y, width, height, fill_color, ...}
        """
        if not element or not isinstance(element, dict):
            return {}
        
        # 如果已有 position/size/style，说明是格式A，直接返回
        if element.get("position") and element.get("size") and element.get("style"):
            return element
        
        # 如果是扁平结构（有x/y/width/height在顶层），转换为嵌套格式
        has_flat_props = 'x' in element or 'y' in element or 'width' in element or 'height' in element
        if has_flat_props and not element.get("position"):
            return {
                **element,
                "position": {"x": element.get("x", 0), "y": element.get("y", 0)},
                "size": {"width": element.get("width", 1920), "height": element.get("height", 1080)},
                "style": {
                    "fill_color": element.get("fill_color"),
                    "line_color": element.get("line_color"),
                    "line_width": element.get("line_width"),
                    "transparency": element.get("transparency"),
                    "font_size": element.get("font_size"),
                    "font_weight": element.get("font_weight"),
                    "color": element.get("color"),
                    "alignment": element.get("alignment"),
                    "border_color": element.get("border_color"),
                    "border_width": element.get("border_width"),
                    "bullet_char": element.get("bullet_char"),
                    "layer": element.get("layer"),
                },
            }
        
        # 其他情况：补全缺失的字段
        return {
            **element,
            "position": element.get("position") or {"x": 0, "y": 0},
            "size": element.get("size") or {"width": 1920, "height": 1080},
            "style": element.get("style") or {},
        }
    
    # ─── 颜色解析工具方法 ───────────────────────────────
    def _parse_color_scheme(self, color_description: str) -> tuple:
        """
        通用颜色方案解析器 - 从描述文本中提取配色
        
        Args:
            color_description: 颜色描述字符串（如“暖木褐与燕麦白主色调 | 现代极简工艺风”）
        
        Returns:
            (bg_color, text_color, accent_color) 元组
        """
        import re
        
        # 1. 尝试提取十六进制颜色值（#RRGGBB格式）
        hex_colors = re.findall(r'#[0-9A-Fa-f]{6}', color_description)
        if hex_colors:
            # 使用第一个找到的十六进制颜色作为强调色
            hex_color = hex_colors[0]
            r = int(hex_color[1:3], 16)
            g = int(hex_color[3:5], 16)
            b = int(hex_color[5:7], 16)
            accent_color = PptRGBColor(r, g, b)
            print(f"  [COLOR] 检测到十六进制颜色: {hex_color}")
            return None, None, accent_color
        
        # 2. 关键词映射表（支持更多主题）
        # 格式: (bg_color, text_color, accent_color)
        color_keywords = {
            # 蓝色系
            '科技蓝': (PptRGBColor(30, 50, 100), PptRGBColor(255, 255, 255), PptRGBColor(6, 182, 212)),
            '深空蓝': (PptRGBColor(26, 35, 50), PptRGBColor(255, 255, 255), PptRGBColor(0, 255, 200)),
            '深蓝': (PptRGBColor(26, 35, 50), PptRGBColor(255, 255, 255), PptRGBColor(0, 255, 200)),
            '海洋蓝': (PptRGBColor(240, 249, 255), PptRGBColor(2, 132, 199), PptRGBColor(14, 165, 233)),
            
            # 紫色系
            '紫罗兰': (PptRGBColor(245, 240, 250), PptRGBColor(60, 40, 80), PptRGBColor(128, 0, 255)),
            
            # 绿色系
            '森林绿': (PptRGBColor(236, 253, 245), PptRGBColor(27, 94, 32), PptRGBColor(16, 185, 129)),
            
            # 红色/橙色系
            '珊瑚红': (PptRGBColor(254, 242, 242), PptRGBColor(239, 68, 68), PptRGBColor(249, 115, 22)),
            '琥珀': (PptRGBColor(255, 251, 235), PptRGBColor(255, 111, 0), PptRGBColor(220, 38, 38)),
            
            # 中性色
            '极简灰': (PptRGBColor(249, 250, 251), PptRGBColor(55, 65, 81), PptRGBColor(107, 114, 128)),
            
            # 深色主题
            '暗黑': (PptRGBColor(17, 24, 39), PptRGBColor(243, 244, 246), PptRGBColor(59, 130, 246)),
        }
        
        # 3. 匹配关键词
        for keyword, colors in color_keywords.items():
            if keyword in color_description:
                print(f"  [COLOR] 匹配到主题关键词: '{keyword}'")
                return colors
        
        # 4. 根据明暗关键词判断
        if any(word in color_description.lower() for word in ['dark', '黑', '暗', '深']):
            print(f"  [COLOR] 检测到深色主题")
            return PptRGBColor(30, 30, 30), PptRGBColor(240, 240, 240), PptRGBColor(100, 200, 255)
        elif any(word in color_description.lower() for word in ['light', '白', '亮', '浅']):
            print(f"  [COLOR] 检测到浅色主题")
            return PptRGBColor(250, 250, 250), PptRGBColor(40, 40, 40), PptRGBColor(0, 120, 215)
        
        # 5. 默认配色
        print(f"  [COLOR] 未匹配到特定主题，使用默认配色")
        return PptRGBColor(255, 255, 255), PptRGBColor(44, 62, 80), PptRGBColor(52, 152, 219)

    # ── PPT 演示文稿生成 ───────────────────────────────
    def generate_ppt(self) -> bytes:
        """生成 PowerPoint 演示文稿 (.pptx)"""
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

        # 解析主题风格，提取颜色信息
        theme_style = self.data.get("theme_style", "")
        design_guidelines = self.data.get("design_guidelines", {})
        
        # 使用通用颜色解析器
        color_scheme_str = ""
        if isinstance(design_guidelines, dict) and "color_scheme" in design_guidelines:
            color_scheme_str = design_guidelines["color_scheme"]
        elif theme_style:
            color_scheme_str = theme_style
        
        if color_scheme_str:
            bg_color, text_color, accent_color = self._parse_color_scheme(color_scheme_str)
            print(f"  [COLOR] 解析配色方案: {color_scheme_str[:50]}")
        else:
            # 默认配色：现代商务风
            bg_color = PptRGBColor(255, 255, 255)
            text_color = PptRGBColor(44, 62, 80)
            accent_color = PptRGBColor(52, 152, 219)

        # 根据数据类型添加幻灯片
        if "slides" in self.data and isinstance(self.data["slides"], list):
            print(f"[OK] 使用 slides 格式，共 {len(self.data['slides'])} 页")
            # AI已经生成了完整的slides数组(包括封面页),直接遍历生成即可
            self._add_slides_from_data(prs, self.data["slides"], text_color, accent_color)
        elif "summary" in self.data or "achievements" in self.data:
            print("[ERROR] 错误! 应该使用 slides 格式,但走了工作报告格式")
            print(f"   summary 存在: {'summary' in self.data}")
            print(f"   achievements 存在: {'achievements' in self.data}")
            self._add_report_slides(prs, text_color, accent_color)
        else:
            print("[ERROR] 错误! 应该使用 slides 格式,但走了通用格式")
            # 如果没有slides数组,才手动创建封面页
            slide_layout = prs.slide_layouts[0]  # Title Slide
            slide = prs.slides.add_slide(slide_layout)
            
            # 设置幻灯片背景色（正确方式）
            if bg_color:
                slide.background.fill.solid()
                slide.background.fill.fore_color.rgb = bg_color
            
            title_shape = slide.shapes.title
            subtitle_shape = slide.placeholders[1]

            # 支持多种标题字段名
            title = (self.data.get("title") or 
                    self.data.get("presentation_title") or 
                    self.data.get("ppt_title") or 
                    "智能文档")
            title_shape.text = str(title)
            title_shape.text_frame.paragraphs[0].font.color.rgb = text_color
            title_shape.text_frame.paragraphs[0].font.size = PptPt(44)
            title_shape.text_frame.paragraphs[0].font.bold = True
            
            subtitle_text = f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            if "overall_design_guidelines" in self.data:
                subtitle_text += f"\n\n{self.data['overall_design_guidelines']}"
            subtitle_shape.text = subtitle_text
            subtitle_shape.text_frame.paragraphs[0].font.color.rgb = text_color
            subtitle_shape.text_frame.paragraphs[0].font.size = PptPt(18)
            
            self._add_generic_slides(prs, text_color, accent_color)

        # 保存到字节流
        self._apply_ppt_global_font(prs)
        buffer = io.BytesIO()
        prs.save(buffer)
        buffer.seek(0)
        return buffer.getvalue()

    def _add_slides_from_data(self, prs: Presentation, slides: List[Any], text_color=None, accent_color=None):
        """从slides数组添加幻灯片（带样式和布局）"""
        print(f" 开始处理 {len(slides)} 个幻灯片")
        
        for idx, slide_data in enumerate(slides):
            if isinstance(slide_data, dict):
                print(f"\n{'='*60}")
                print(f"  Slide {idx + 1} - 所有字段: {list(slide_data.keys())}")
                print(f"  Slide {idx + 1} - 完整数据: {slide_data}")
                print(f"{'='*60}")
                
                # 获取布局提示 - 支持多种字段名
                layout_hint = (slide_data.get("layout_type") or  # AI生成的主要字段名
                              slide_data.get("layout_hint") or 
                              "").lower()
                
                # 获取 shapes（python-pptx 原生格式）- 优先级最高
                shapes = slide_data.get("shapes")
                
                # 获取视觉元素 - 支持结构化数组和自然语言描述（向后兼容）
                visual_elements = slide_data.get("visual_elements") or \
                                  slide_data.get("visual_hint") or \
                                  ""
                
                # 根据布局提示选择幻灯片版式（完整映射表）
                layout_map = {
                    "封面页": 0,           # Title Slide
                    "目录页": 6,           # Blank (自定义排版)
                    "内容页": 1,           # Title and Content
                    "资源页": 3,           # Two Content
                    "机制页": 4,           # Comparison (适合流程图/循环图)
                    "建议页": 5,           # Only Title + 自定义装饰
                    "封底": 0,            # Title Slide (居中CTA)
                    "标题幻灯片": 0,
                    "两栏": 3,
                    "比较": 4,
                }
                
                slide_layout = prs.slide_layouts[1]  # 默认: Title and Content
                for key, layout_idx in layout_map.items():
                    if key.lower() in layout_hint or key in layout_hint:
                        slide_layout = prs.slide_layouts[layout_idx]
                        print(f"    [LAYOUT] 匹配到 '{key}' → layout[{layout_idx}]")
                        break
                
                # fallback: 如果包含居中关键词，使用 Title Slide
                if "居中" in layout_hint or "center" in layout_hint:
                    slide_layout = prs.slide_layouts[0]
                
                slide = prs.slides.add_slide(slide_layout)
                
                # 添加顶部彩色标题栏(模拟主题效果)
                if accent_color:
                    header_bar = slide.shapes.add_shape(
                        MSO_SHAPE.RECTANGLE,
                        left=Inches(0), top=Inches(0),
                        width=prs.slide_width, height=Inches(0.5)
                    )
                    header_bar.fill.solid()
                    header_bar.fill.fore_color.rgb = accent_color
                    header_bar.line.fill.background()

                # 标题 - 支持多种字段名
                title = (slide_data.get("title") or 
                        slide_data.get("heading") or  # AI常用的字段名
                        slide_data.get("slide_title") or 
                        slide_data.get("topic") or 
                        slide_data.get("slide_heading") or
                        slide_data.get("main_title") or
                        "")
                subtitle = (slide_data.get("subtitle") or 
                           slide_data.get("sub_title") or 
                           slide_data.get("description") or
                           "")
                
                print(f"  [标题] '{title[:50] if title else '(空)'}'")
                print(f"  [副标题] '{subtitle[:50] if subtitle else '(空)'}'")
                
                # 设置标题
                title_shape = slide.shapes.title if hasattr(slide.shapes, 'title') else None
                if title:
                    if title_shape is not None:
                        title_shape.text = str(title)
                        # 主标题样式
                        title_para = title_shape.text_frame.paragraphs[0]
                        # 如果有深色背景,使用白色文字;否则使用深色文字
                        if text_color:
                            title_para.font.color.rgb = text_color
                        else:
                            # 默认根据accent_color判断是否需要浅色文字
                            if accent_color and accent_color.rgb == PptRGBColor(255, 255, 255).rgb:
                                title_para.font.color.rgb = PptRGBColor(44, 62, 80)
                            else:
                                title_para.font.color.rgb = PptRGBColor(255, 255, 255) if bg_color and bg_color.rgb in [PptRGBColor(26, 35, 50).rgb, PptRGBColor(30, 50, 100).rgb, PptRGBColor(30, 30, 30).rgb] else PptRGBColor(44, 62, 80)
                        
                        title_para.font.size = PptPt(36)
                        title_para.font.bold = True
                        
                        # 居中对齐
                        if "居中" in layout_hint or "center" in layout_hint:
                            title_para.alignment = PP_ALIGN.CENTER
                    else:
                        # 版式没有标题占位符，用文本框代替
                        text_box = slide.shapes.add_textbox(
                            Inches(0.5), Inches(0.3),
                            Inches(prs.slide_width / 914400 - 1), Inches(1)
                        )
                        tf = text_box.text_frame
                        p = tf.paragraphs[0]
                        p.text = str(title)
                        p.font.size = PptPt(36)
                        p.font.bold = True
                        if text_color:
                            p.font.color.rgb = text_color
                        else:
                            p.font.color.rgb = PptRGBColor(44, 62, 80)
                # 副标题处理
                subtitle_para = None
                if subtitle:
                    if title_shape is not None and len(title_shape.text_frame.paragraphs) > 1:
                        subtitle_para = title_shape.text_frame.paragraphs[1]
                        subtitle_para.text = str(subtitle)
                        # 副标题使用强调色
                        subtitle_para.font.color.rgb = accent_color or PptRGBColor(52, 152, 219)
                        subtitle_para.font.size = PptPt(20)
                        if "居中" in layout_hint or "center" in layout_hint:
                            subtitle_para.alignment = PP_ALIGN.CENTER
                    else:
                        # 如果没有副标题占位符，添加新段落或用文本框
                        if title_shape is not None and len(title_shape.text_frame.paragraphs) > 0:
                            subtitle_para = title_shape.text_frame.add_paragraph()
                            subtitle_para.text = str(subtitle)
                            subtitle_para.font.color.rgb = accent_color or PptRGBColor(52, 152, 219)
                            subtitle_para.font.size = PptPt(20)
                        else:
                            text_box = slide.shapes.add_textbox(
                                Inches(0.5), Inches(1.2),
                                Inches(prs.slide_width / 914400 - 1), Inches(0.6)
                            )
                            tf = text_box.text_frame
                            p = tf.paragraphs[0]
                            p.text = str(subtitle)
                            p.font.color.rgb = accent_color or PptRGBColor(52, 152, 219)
                            p.font.size = PptPt(20)
                
                print(f"    标题: {title[:50] if title else '(空)'}")
                if subtitle:
                    print(f"    副标题: {subtitle[:50]}")
                if layout_hint:
                    print(f"    布局: {layout_hint}")

                # 内容（项目符号列表）- 支持多种字段名
                bullets = (slide_data.get("bullets") or 
                          slide_data.get("points") or 
                          slide_data.get("items") or 
                          slide_data.get("content_list") or 
                          slide_data.get("content_points") or
                          slide_data.get("bullet_points") or
                          slide_data.get("content") or  # 如果content是数组
                          None)
                
                if bullets and isinstance(bullets, list):
                    print(f"  [要点] 找到 {len(bullets)} 个项目")
                    for i, b in enumerate(bullets[:3]):  # 只显示前3个
                        print(f"    [{i+1}] {b[:60] if isinstance(b, str) else str(b)[:60]}...")
                    if len(bullets) > 3:
                        print(f"    ... 还有 {len(bullets) - 3} 个")
                    
                    # 尝试获取内容占位符
                    try:
                        body_shape = slide.placeholders[1] if len(slide.placeholders) > 1 else None
                    except:
                        body_shape = None
                    
                    if body_shape:
                        tf = body_shape.text_frame
                        tf.clear()

                        for i, bullet in enumerate(bullets):
                            if i == 0:
                                p = tf.paragraphs[0]
                            else:
                                p = tf.add_paragraph()

                            # 处理不同类型的bullet内容
                            if isinstance(bullet, str):
                                p.text = bullet
                            elif isinstance(bullet, dict):
                                # 如果bullet是对象，提取文本
                                bullet_text = (bullet.get("text") or 
                                             bullet.get("content") or 
                                             bullet.get("description") or 
                                             bullet.get("point") or
                                             str(bullet))
                                p.text = bullet_text
                            else:
                                p.text = str(bullet)
                            
                            # 设置项目符号样式
                            p.font.color.rgb = text_color or PptRGBColor(44, 62, 80)
                            p.font.size = PptPt(18)
                            p.level = 0
                            
                            # 居中对齐（如果需要）
                            if "居中" in layout_hint or "center" in layout_hint:
                                p.alignment = PP_ALIGN.CENTER
                            
                            # 为每个bullet添加左侧彩色小方块装饰
                            if accent_color and i % 2 == 0:  # 每隔一个添加装饰
                                try:
                                    bullet_deco = slide.shapes.add_shape(
                                        MSO_SHAPE.RECTANGLE,
                                        left=Inches(0.3), 
                                        top=p._element.xpath('.//a:spPr')[0].get('y', 0) / 914400 * Inches(1) if p._element.xpath('.//a:spPr') else Inches(2 + i * 0.4),
                                        width=Inches(0.15), 
                                        height=Inches(0.15)
                                    )
                                    bullet_deco.fill.solid()
                                    bullet_deco.fill.fore_color.rgb = accent_color
                                    bullet_deco.line.fill.background()
                                except:
                                    pass  # 忽略装饰添加失败

                # 如果没有bullets但有content/content_text字段
                elif "content" in slide_data or "content_text" in slide_data or "description" in slide_data:
                    content = (slide_data.get("content") or 
                              slide_data.get("content_text") or 
                              slide_data.get("description") or 
                              "")
                    print(f"    [OK] 使用 content 字段")
                    
                    # 尝试获取内容占位符
                    try:
                        body_shape = slide.placeholders[1] if len(slide.placeholders) > 1 else None
                    except:
                        body_shape = None
                    
                    if body_shape:
                        body_shape.text = str(content)
                        # 设置内容样式
                        for para in body_shape.text_frame.paragraphs:
                            para.font.color.rgb = text_color or PptRGBColor(44, 62, 80)
                            para.font.size = PptPt(16)
                            if "居中" in layout_hint or "center" in layout_hint:
                                para.alignment = PP_ALIGN.CENTER
                else:
                    print(f"    [WARN] 没有找到内容字段")
                
                # 添加视觉元素装饰
                if shapes and isinstance(shapes, list):
                    # python-pptx 原生格式（新架构）：shapes 数组
                    print(f"    [SHAPES] 使用 python-pptx 原生格式，共 {len(shapes)} 个形状")
                    self._render_shapes(slide, shapes, accent_color)
                elif visual_elements:
                    # 判断是结构化数组还是自然语言描述
                    if isinstance(visual_elements, list):
                        # 旧架构：结构化视觉元素数组（向后兼容）
                        print(f"    [VISUAL] 使用旧版 visual_elements 格式，共 {len(visual_elements)} 个元素")
                        self._render_visual_elements(slide, visual_elements, accent_color)
                    else:
                        # 旧架构：自然语言描述（向后兼容）
                        print(f"    [DECORATE] 使用自然语言装饰解析")
                        self._add_visual_decorations(slide, str(visual_elements), accent_color)
                
                # ── 自动视觉增强（每页必做）──
                self._auto_enhance_slide(slide, slide_data, accent_color)

    def _add_visual_decorations(self, slide, visual_elements: str, accent_color=None):
        """根据视觉元素描述添加装饰形状 - 通用解析引擎"""
        try:
            # 检测常见图标关键词，添加对应形状
            accent = accent_color or PptRGBColor(52, 152, 219)
            
            # ========== 通用装饰解析引擎 ==========
            # 1. 顶部横条/标题栏
            if any(keyword in visual_elements.lower() for keyword in ["横条", "header bar", "顶部条", "title bar", "横幅"]):
                header_bar = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(0), top=Inches(0),
                    width=slide.part.slide_width, height=Inches(0.3)
                )
                header_bar.fill.solid()
                header_bar.fill.fore_color.rgb = accent
                header_bar.line.fill.background()
                print(f"    [DECOR] 添加顶部横条")
            
            # 2. 圆形装饰点
            if any(keyword in visual_elements.lower() for keyword in ["圆点", "circle dot", "装饰点", "bullet point", "圆形装饰"]):
                for i in range(2):  # 添加2个装饰点
                    circle = slide.shapes.add_shape(
                        MSO_SHAPE.OVAL,
                        left=Inches(8.5 + i * 0.5), top=Inches(2 + i * 1.5),
                        width=Inches(0.3), height=Inches(0.3)
                    )
                    circle.fill.solid()
                    circle.fill.fore_color.rgb = accent
                    circle.line.fill.background()
                print(f"    [DECOR] 添加圆形装饰点")
            
            # 3. 右侧装饰区域/侧边栏
            if any(keyword in visual_elements.lower() for keyword in ["右侧装饰", "sidebar", "装饰区域", "side panel", "侧边栏"]):
                deco_area = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(8.5), top=Inches(1.5),
                    width=Inches(1.2), height=Inches(4.5)
                )
                deco_area.fill.solid()
                deco_area.fill.fore_color.rgb = PptRGBColor(240, 235, 230)  # 浅米色背景
                deco_area.line.color.rgb = accent
                deco_area.line.width = PptPt(2)
                print(f"    [DECOR] 添加右侧装饰区域")
            
            # 4. 底部横条/页脚
            if any(keyword in visual_elements.lower() for keyword in ["底部条", "footer bar", "页脚", "bottom bar"]):
                footer_bar = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(0), top=Inches(7.2),
                    width=slide.part.slide_width, height=Inches(0.3)
                )
                footer_bar.fill.solid()
                footer_bar.fill.fore_color.rgb = accent
                footer_bar.line.fill.background()
                print(f"    [DECOR] 添加底部横条")
            
            # 5. 边框/框架
            if any(keyword in visual_elements.lower() for keyword in ["边框", "border", "框架", "frame", "外框"]):
                border = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(0.2), top=Inches(0.5),
                    width=Inches(9.6), height=Inches(6.5)
                )
                border.fill.background()
                border.line.color.rgb = accent
                border.line.width = PptPt(3)
                print(f"    [DECOR] 添加边框")
            
            # 6. 渐变效果（用半透明矩形模拟）
            if any(keyword in visual_elements.lower() for keyword in ["渐变", "gradient", "渐变色"]):
                gradient_overlay = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(0), top=Inches(0),
                    width=slide.part.slide_width, height=Inches(1.5)
                )
                gradient_overlay.fill.solid()
                gradient_overlay.fill.fore_color.rgb = accent
                gradient_overlay.fill.transparency = 0.7  # 70%透明度
                gradient_overlay.line.fill.background()
                print(f"    [DECOR] 添加渐变效果")
            
            # 7. 卡片/容器
            if any(keyword in visual_elements.lower() for keyword in ["卡片", "card", "容器", "container", "内容块"]):
                card = slide.shapes.add_shape(
                    MSO_SHAPE.ROUNDED_RECTANGLE,
                    left=Inches(0.5), top=Inches(1.5),
                    width=Inches(9), height=Inches(5)
                )
                card.fill.solid()
                card.fill.fore_color.rgb = PptRGBColor(255, 255, 255)
                card.line.color.rgb = accent
                card.line.width = PptPt(2)
                print(f"    [DECOR] 添加卡片容器")
            
            # ========== 特定图标识别 ==========
            
            # 目标/靶心图标
            if "靶心" in visual_elements or "目标" in visual_elements:
                shape = slide.shapes.add_shape(
                    MSO_SHAPE.OVAL,
                    left=Inches(8.5), top=Inches(2),
                    width=Inches(0.8), height=Inches(0.8)
                )
                shape.fill.solid()
                shape.fill.fore_color.rgb = accent
                shape.line.color.rgb = accent
            
            # 灯泡/创意图标
            if "灯泡" in visual_elements or "创意" in visual_elements:
                shape = slide.shapes.add_shape(
                    MSO_SHAPE.LIGHTNING_BOLT,
                    left=Inches(8.5), top=Inches(3),
                    width=Inches(0.6), height=Inches(0.8)
                )
                shape.fill.solid()
                shape.fill.fore_color.rgb = accent
            
            # 扳手/工具图标
            if "扳手" in visual_elements or "工具" in visual_elements:
                shape = slide.shapes.add_shape(
                    MSO_SHAPE.GEAR_6,
                    left=Inches(8.5), top=Inches(4),
                    width=Inches(0.7), height=Inches(0.7)
                )
                shape.fill.solid()
                shape.fill.fore_color.rgb = accent
            
            # 火箭/启动图标
            if "火箭" in visual_elements or "启动" in visual_elements:
                shape = slide.shapes.add_shape(
                    MSO_SHAPE.RIGHT_ARROW,
                    left=Inches(8.5), top=Inches(5),
                    width=Inches(0.8), height=Inches(0.6)
                )
                shape.fill.solid()
                shape.fill.fore_color.rgb = accent
            
            # Logo占位符
            if "logo" in visual_elements.lower() or "图标" in visual_elements:
                shape = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(4.5), top=Inches(1),
                    width=Inches(1), height=Inches(1)
                )
                shape.fill.solid()
                shape.fill.fore_color.rgb = accent
                shape.text_frame.text = "LOGO"
                shape.text_frame.paragraphs[0].font.size = PptPt(10)
                shape.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
            
            # 二维码占位符
            if "二维码" in visual_elements:
                shape = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(6), top=Inches(5.5),
                    width=Inches(1.5), height=Inches(1.5)
                )
                shape.fill.solid()
                shape.fill.fore_color.rgb = PptRGBColor(240, 240, 240)
                shape.text_frame.text = "QR Code"
                shape.text_frame.paragraphs[0].font.size = PptPt(10)
                shape.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
            
            print(f"    [DECOR] 已添加视觉装饰")
        except Exception as e:
            print(f"    [WARN] 添加视觉装饰失败: {e}")

    # ── python-pptx 原生格式渲染（新架构） ─────────────
    def _render_shapes(self, slide, shapes: list, accent_color=None):
        """
        渲染 python-pptx 原生格式的 shapes 数组
        
        Args:
            slide: python-pptx Slide 对象
            shapes: shapes 数组（left/top/width/height 扁平格式）
            accent_color: 强调色
        """
        try:
            accent = accent_color or PptRGBColor(52, 152, 219)
            print(f"    [SHAPES] 开始渲染 {len(shapes)} 个形状")
            
            for idx, shape_data in enumerate(shapes):
                if not isinstance(shape_data, dict):
                    print(f"    [WARN] 形状 {idx} 不是字典，跳过")
                    continue
                
                shape_type = shape_data.get("shape_type", "")
                print(f"    [SHAPES] 处理形状 {idx + 1}/{len(shapes)}: {shape_type}")
                
                # 根据类型渲染不同的形状
                if shape_type == "rectangle":
                    self._render_rect_shape(slide, shape_data, accent)
                elif shape_type in ("rounded_rect", "rounded_rectangle"):
                    self._render_rounded_rect_shape(slide, shape_data, accent)
                elif shape_type == "oval":
                    self._render_oval_shape(slide, shape_data, accent)
                elif shape_type == "textbox":
                    self._render_textbox_from_shapes(slide, shape_data, accent)
                elif shape_type == "bullet_list":
                    self._render_bullet_list_from_shapes(slide, shape_data, accent)
                elif shape_type == "image_placeholder":
                    self._render_image_placeholder_from_shapes(slide, shape_data, accent)
                else:
                    # 尝试映射其他 MSO_SHAPE 类型
                    self._render_generic_shape(slide, shape_data, accent)
            
            print(f"    [SHAPES] 完成渲染 {len(shapes)} 个形状")
        except Exception as e:
            print(f"    [WARN] 渲染 shapes 失败: {e}")
            import traceback
            traceback.print_exc()
    
    def _get_shape_position(self, shape_data):
        """获取形状的 left/top/width/height，兼容新旧格式"""
        # 新格式：扁平结构（left/top/width/height 在顶层）
        if 'left' in shape_data:
            return (
                Inches(shape_data['left']),
                Inches(shape_data['top']),
                Inches(shape_data.get('width', 10)),
                Inches(shape_data.get('height', 7.5))
            )
        # 旧格式：嵌套结构（position/size）
        pos = shape_data.get('position', {})
        size = shape_data.get('size', {})
        return (
            Inches(pos.get('x', 0)),
            Inches(pos.get('y', 0)),
            Inches(size.get('width', 10)),
            Inches(size.get('height', 7.5))
        )
    
    def _get_shape_color(self, shape_data):
        """获取填充颜色，返回 RGBColor 或 None"""
        fill_color = shape_data.get('fill_color') or shape_data.get('style', {}).get('fill_color')
        if not fill_color:
            return None
        r, g, b = self._parse_hex_color(fill_color)
        return PptRGBColor(r, g, b)
    
    def _render_rect_shape(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染矩形形状（背景色块/装饰条）- 增强版：支持阴影和圆角"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            fill_color = self._get_shape_color(shape_data)
            line_color_str = shape_data.get('line_color') or shape_data.get('style', {}).get('line_color')
            line_width = shape_data.get('line_width', 0) or shape_data.get('style', {}).get('line_width', 0)
            transparency = shape_data.get('transparency', 0.0) or shape_data.get('style', {}).get('transparency', 0.0)
            
            rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
            
            if fill_color:
                rect.fill.solid()
                rect.fill.fore_color.rgb = fill_color
                rect.fill.transparency = transparency
            else:
                rect.fill.background()
            
            # 边框
            if line_color_str and line_color_str != "null":
                r, g, b = self._parse_hex_color(line_color_str)
                rect.line.color.rgb = PptRGBColor(r, g, b)
                rect.line.width = PptPt(float(line_width))
            else:
                rect.line.fill.background()
            
            # 添加阴影效果（仅对非背景色块）
            if not shape_data.get('is_background') and fill_color:
                try:
                    from pptx.oxml.ns import qn
                    spPr = rect._element.find(qn('a:spPr'))
                    if spPr is not None:
                        # 添加外阴影效果
                        effect_elem = etree.SubElement(spPr, qn('a:effectLst'))
                        outer_shadow = etree.SubElement(effect_elem, qn('a:outerShdw'))
                        outer_shadow.set('blurRad', '40000')  # 模糊半径
                        outer_shadow.set('dist', '20000')     # 距离
                        outer_shadow.set('dir', '5400000')    # 方向（右下）
                        outer_shadow.set('rotWithShape', '0')
                        
                        # 阴影颜色（灰色半透明）
                        srgbClr = etree.SubElement(outer_shadow, qn('a:srgbClr'))
                        srgbClr.set('val', '000000')
                        alpha = etree.SubElement(srgbClr, qn('a:alpha'))
                        alpha.set('val', '38000')  # 38% 透明度
                except:
                    pass  # 忽略阴影添加失败
            
            # 形状内文字
            if shape_data.get('text'):
                rect.text = shape_data['text']
                for p in rect.text_frame.paragraphs:
                    p.font.size = PptPt(shape_data.get('font_size', 12))
            
            print(f"      [RECT] pos=({shape_data.get('left', '?')}, {shape_data.get('top', '?')}), size=({shape_data.get('width', '?')}x{shape_data.get('height', '?')})")
        except Exception as e:
            print(f"      [WARN] 渲染矩形失败: {e}")
    
    def _render_rounded_rect_shape(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染圆角矩形形状"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            fill_color = self._get_shape_color(shape_data)
            
            rect = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
            if fill_color:
                rect.fill.solid()
                rect.fill.fore_color.rgb = fill_color
            else:
                rect.fill.background()
            
            line_color_str = shape_data.get('line_color') or shape_data.get('style', {}).get('line_color')
            if line_color_str and line_color_str != "null":
                r, g, b = self._parse_hex_color(line_color_str)
                rect.line.color.rgb = PptRGBColor(r, g, b)
            else:
                rect.line.fill.background()
        except Exception as e:
            print(f"      [WARN] 渲染圆角矩形失败: {e}")
    
    def _render_oval_shape(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染椭圆/圆形装饰"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            fill_color = self._get_shape_color(shape_data)
            
            oval = slide.shapes.add_shape(MSO_SHAPE.OVAL, left, top, width, height)
            if fill_color:
                oval.fill.solid()
                oval.fill.fore_color.rgb = fill_color
            else:
                oval.fill.background()
        except Exception as e:
            print(f"      [WARN] 渲染椭圆失败: {e}")
    
    def _render_textbox_from_shapes(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染文本框（textbox 类型）- add_textbox(left, top, width, height) - 增强版：优化行距和段落间距"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            paragraphs = shape_data.get('paragraphs', [])
            
            text_box = slide.shapes.add_textbox(left, top, width, height)
            tf = text_box.text_frame
            tf.clear()
            
            if not paragraphs:
                # 如果没有 paragraphs，使用 content 字段作为兼容
                content = shape_data.get('content', '')
                if content:
                    p = tf.paragraphs[0]
                    p.text = content
                    font_size = shape_data.get('font_size', 18)
                    p.font.size = PptPt(font_size)
            else:
                for i, para_data in enumerate(paragraphs):
                    if i == 0:
                        p = tf.paragraphs[0]
                    else:
                        p = tf.add_paragraph()
                    
                    p.text = para_data.get('text', '')
                    font_size = para_data.get('font_size', 18)
                    p.font.size = PptPt(font_size)
                    p.font.bold = para_data.get('bold', False)
                    p.font.italic = para_data.get('italic', False)
                    
                    # 优化行距和段落间距
                    space_after = para_data.get('space_after', font_size // 2)  # 段后间距默认为字号的一半
                    p.space_after = PptPt(space_after)
                    
                    line_spacing = para_data.get('line_spacing', 1.2)  # 行距默认 1.2 倍
                    if hasattr(p, '_element'):
                        from pptx.oxml.ns import qn
                        pPr = p._element.find(qn('a:pPr'))
                        if pPr is None:
                            pPr = etree.SubElement(p._element, qn('a:pPr'))
                        line_spacing_elem = etree.SubElement(pPr, qn('a:lineSpacingRule'))
                        line_spacing_elem.set('type', 'atLeast')
                        line_spacing_elem.set('val', str(int(line_spacing * 1000)))  # 千分比
                    
                    # 颜色
                    color_str = para_data.get('color') or shape_data.get('color')
                    if color_str:
                        r, g, b = self._parse_hex_color(color_str)
                        p.font.color.rgb = PptRGBColor(r, g, b)
                    
                    # 对齐方式
                    align_str = para_data.get('alignment', '') or ''
                    align_map = {
                        'left': PP_ALIGN.LEFT,
                        'center': PP_ALIGN.CENTER,
                        'right': PP_ALIGN.RIGHT
                    }
                    p.alignment = align_map.get(align_str, PP_ALIGN.LEFT)
                    
                    # 缩进层级
                    level = para_data.get('level', 0)
                    if level:
                        p.level = level
            
            print(f"      [TEXTBOX] paragraphs={len(paragraphs)}")
        except Exception as e:
            print(f"      [WARN] 渲染文本框失败: {e}")
    
    def _render_bullet_list_from_shapes(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染项目符号列表（bullet_list 类型）- 内部用 textbox + paragraphs 实现"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            items = shape_data.get('items', [])
            bullet_char = shape_data.get('bullet_char', '\u2022') or '•'
            color_str = shape_data.get('color') or '#374151'
            font_size = shape_data.get('font_size', 18)
            
            r, g, b = self._parse_hex_color(color_str)
            text_color = PptRGBColor(r, g, b)
            
            text_box = slide.shapes.add_textbox(left, top, width, height)
            tf = text_box.text_frame
            tf.clear()
            
            for i, item_data in enumerate(items):
                if isinstance(item_data, dict):
                    text = item_data.get('text', '')
                    level = item_data.get('level', 0)
                    item_font_size = item_data.get('font_size', font_size)
                else:
                    text = str(item_data)
                    level = 0
                    item_font_size = font_size
                
                if i == 0:
                    p = tf.paragraphs[0]
                else:
                    p = tf.add_paragraph()
                
                p.text = f"{bullet_char} {text}"
                p.font.size = PptPt(item_font_size)
                p.font.color.rgb = text_color
                p.level = level
            
            print(f"      [BULLET_LIST] items={len(items)}")
        except Exception as e:
            print(f"      [WARN] 渲染项目符号列表失败: {e}")
    
    def _render_image_placeholder_from_shapes(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染图片占位符 - add_shape(MSO_SHAPE.RECTANGLE) + text"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            label = shape_data.get('label', 'Image')
            
            placeholder = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
            placeholder.fill.solid()
            placeholder.fill.fore_color.rgb = PptRGBColor(240, 240, 240)
            
            border_color_str = shape_data.get('border_color') or shape_data.get('style', {}).get('border_color')
            if border_color_str and border_color_str != "null":
                r, g, b = self._parse_hex_color(border_color_str)
                placeholder.line.color.rgb = PptRGBColor(r, g, b)
            else:
                placeholder.line.fill.background()
            
            # 添加标签文字
            tf = placeholder.text_frame
            tf.text = f"🖼️ {label}"
            for p in tf.paragraphs:
                p.font.size = PptPt(12)
                p.alignment = PP_ALIGN.CENTER
        except Exception as e:
            print(f"      [WARN] 渲染图片占位符失败: {e}")
    
    def _render_generic_shape(self, slide, shape_data: dict, accent: PptRGBColor):
        """渲染通用形状（其他 MSO_SHAPE 类型）"""
        try:
            left, top, width, height = self._get_shape_position(shape_data)
            fill_color = self._get_shape_color(shape_data)
            
            # 形状类型映射
            shape_type_map = {
                'triangle': MSO_SHAPE.ISOSCELES_TRIANGLE,
                'star': MSO_SHAPE.STAR_5_POINT,
                'arrow': MSO_SHAPE.RIGHT_ARROW,
                'right_arrow': MSO_SHAPE.RIGHT_ARROW,
                'left_arrow': MSO_SHAPE.LEFT_ARROW,
                'up_arrow': MSO_SHAPE.UP_ARROW,
                'down_arrow': MSO_SHAPE.DOWN_ARROW,
                'chevron': MSO_SHAPE.CHEVRON,
                'hexagon': MSO_SHAPE.HEXAGON,
                'pentagon': MSO_SHAPE.PENTAGON,
            }
            
            shape_type_str = shape_data.get('shape_type', 'rectangle')
            ms_shape = shape_type_map.get(shape_type_str, MSO_SHAPE.RECTANGLE)
            
            shape = slide.shapes.add_shape(ms_shape, left, top, width, height)
            
            if fill_color:
                shape.fill.solid()
                shape.fill.fore_color.rgb = fill_color
            else:
                shape.fill.background()
            
            line_color_str = shape_data.get('line_color') or shape_data.get('style', {}).get('line_color')
            if line_color_str and line_color_str != "null":
                r, g, b = self._parse_hex_color(line_color_str)
                shape.line.color.rgb = PptRGBColor(r, g, b)
            else:
                shape.line.fill.background()
        except Exception as e:
            print(f"      [WARN] 渲染通用形状失败: {e}")
    
    def _render_visual_elements(self, slide, visual_elements: list, accent_color=None):
        """
        渲染结构化的视觉元素数组（新架构）
        
        Args:
            slide: python-pptx Slide 对象
            visual_elements: 结构化视觉元素数组
            accent_color: 强调色
        """
        try:
            accent = accent_color or PptRGBColor(52, 152, 219)
            print(f"    [VISUAL] 开始渲染 {len(visual_elements)} 个结构化视觉元素")
            
            for idx, element in enumerate(visual_elements):
                if not isinstance(element, dict):
                    print(f"    [WARN] 元素 {idx} 不是字典，跳过")
                    continue
                
                elem_type = element.get("type", "")
                print(f"    [VISUAL] 处理元素 {idx + 1}/{len(visual_elements)}: {elem_type}")
                
                # 根据类型渲染不同的元素
                if elem_type == "background_block":
                    self._render_background_block(slide, element)
                elif elem_type == "shape":
                    self._render_shape(slide, element, accent)
                elif elem_type == "text_box":
                    self._render_text_box(slide, element, accent)
                elif elem_type == "decorative_line":
                    self._render_decorative_line(slide, element, accent)
                elif elem_type == "image_placeholder":
                    self._render_image_placeholder(slide, element, accent)
                elif elem_type == "bullet_list":
                    self._render_bullet_list(slide, element, accent)
                else:
                    print(f"    [WARN] 未知元素类型: {elem_type}")
            
            print(f"    [VISUAL] 完成渲染 {len(visual_elements)} 个视觉元素")
        except Exception as e:
            print(f"    [WARN] 渲染视觉元素失败: {e}")
            import traceback
            traceback.print_exc()
    
    def _render_background_block(self, slide, element: dict):
        """渲染背景色块"""
        try:
            element = self._normalize_element(element)
            position = element.get("position", {"x": 0, "y": 0})
            size = element.get("size", {"width": 10, "height": 7.5})
            style = element.get("style", {})
            
            fill_color_str = style.get("fill_color", "#FFFFFF")
            transparency = style.get("transparency", 0.0)
            
            # 解析颜色
            r, g, b = self._parse_hex_color(fill_color_str)
            
            block = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE,
                left=Inches(position["x"]), top=Inches(position["y"]),
                width=Inches(size["width"]), height=Inches(size["height"])
            )
            block.fill.solid()
            block.fill.fore_color.rgb = PptRGBColor(r, g, b)
            block.fill.transparency = transparency
            block.line.fill.background()
            
            print(f"      [BG] 背景色块: {fill_color_str}, 透明度={transparency}")
        except Exception as e:
            print(f"      [WARN] 渲染背景色块失败: {e}")
    
    def _render_shape(self, slide, element: dict, accent: PptRGBColor):
        """渲染几何形状"""
        try:
            element = self._normalize_element(element)
            shape_type_map = {
                "rectangle": MSO_SHAPE.RECTANGLE,
                "oval": MSO_SHAPE.OVAL,
                "triangle": MSO_SHAPE.ISOSCELES_TRIANGLE,
                "star": MSO_SHAPE.STAR_5_POINT,
                "arrow": MSO_SHAPE.RIGHT_ARROW,
                "hexagon": MSO_SHAPE.HEXAGON
            }
            
            shape_type_str = element.get("shape_type", "rectangle")
            shape_type = shape_type_map.get(shape_type_str, MSO_SHAPE.RECTANGLE)
            
            position = element.get("position", {"x": 0, "y": 0})
            size = element.get("size", {"width": 1, "height": 1})
            style = element.get("style", {})
            
            fill_color_str = style.get("fill_color")
            line_color_str = style.get("line_color")
            line_width = style.get("line_width", 0)
            transparency = style.get("transparency", 0.0)
            
            shape = slide.shapes.add_shape(
                shape_type,
                left=Inches(position["x"]), top=Inches(position["y"]),
                width=Inches(size["width"]), height=Inches(size["height"])
            )
            
            # 填充颜色
            if fill_color_str:
                r, g, b = self._parse_hex_color(fill_color_str)
                shape.fill.solid()
                shape.fill.fore_color.rgb = PptRGBColor(r, g, b)
                shape.fill.transparency = transparency
            else:
                shape.fill.background()
            
            # 边框颜色
            if line_color_str and line_color_str != "null":
                r, g, b = self._parse_hex_color(line_color_str)
                shape.line.color.rgb = PptRGBColor(r, g, b)
                shape.line.width = PptPt(line_width)
            else:
                shape.line.fill.background()
            
            print(f"      [SHAPE] {shape_type_str}: pos=({position['x']}, {position['y']}), size=({size['width']}x{size['height']})")
        except Exception as e:
            print(f"      [WARN] 渲染形状失败: {e}")
    
    def _render_text_box(self, slide, element: dict, accent: PptRGBColor):
        """渲染文本框"""
        try:
            element = self._normalize_element(element)
            content = element.get("content", "")
            position = element.get("position", {"x": 0, "y": 0})
            size = element.get("size", {"width": 5, "height": 1})
            style = element.get("style", {})
            
            font_size = style.get("font_size", 18)
            font_weight = style.get("font_weight", "normal")
            color_str = style.get("color", "#000000")
            alignment = style.get("alignment", "left")
            
            text_box = slide.shapes.add_textbox(
                left=Inches(position["x"]), top=Inches(position["y"]),
                width=Inches(size["width"]), height=Inches(size["height"])
            )
            
            tf = text_box.text_frame
            tf.clear()  # 清除默认段落
            p = tf.add_paragraph()
            p.text = content
            p.font.size = PptPt(font_size)
            p.font.bold = (font_weight == "bold")
            
            # 设置颜色
            r, g, b = self._parse_hex_color(color_str)
            p.font.color.rgb = PptRGBColor(r, g, b)
            
            # 设置对齐方式
            align_map = {
                "left": PP_ALIGN.LEFT,
                "center": PP_ALIGN.CENTER,
                "right": PP_ALIGN.RIGHT
            }
            p.alignment = align_map.get(alignment, PP_ALIGN.LEFT)
            
            print(f"      [TEXT] 文本框: '{content[:30]}...', size={font_size}pt")
        except Exception as e:
            print(f"      [WARN] 渲染文本框失败: {e}")
    
    def _render_decorative_line(self, slide, element: dict, accent: PptRGBColor):
        """渲染装饰线"""
        try:
            element = self._normalize_element(element)
            start = element.get("start", {"x": 0, "y": 0})
            end = element.get("end", {"x": 10, "y": 0})
            style = element.get("style", {})
            
            color_str = style.get("color", "#000000")
            width = style.get("width", 1.0)
            
            r, g, b = self._parse_hex_color(color_str)
            
            line = slide.shapes.add_shape(
                MSO_SHAPE.LINE_INVERSE,
                left=Inches(min(start["x"], end["x"])),
                top=Inches(min(start["y"], end["y"])),
                width=Inches(abs(end["x"] - start["x"])),
                height=Inches(abs(end["y"] - start["y"]))
            )
            line.fill.background()
            line.line.color.rgb = PptRGBColor(r, g, b)
            line.line.width = PptPt(width)
            
            print(f"      [LINE] 装饰线: ({start['x']}, {start['y']}) -> ({end['x']}, {end['y']})")
        except Exception as e:
            print(f"      [WARN] 渲染装饰线失败: {e}")
    
    def _render_image_placeholder(self, slide, element: dict, accent: PptRGBColor):
        """渲染图片占位符"""
        try:
            element = self._normalize_element(element)
            label = element.get("label", "Image")
            position = element.get("position", {"x": 0, "y": 0})
            size = element.get("size", {"width": 4, "height": 3})
            style = element.get("style", {})
            
            border_color_str = style.get("border_color")
            border_width = style.get("border_width", 0)
            
            placeholder = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE,
                left=Inches(position["x"]), top=Inches(position["y"]),
                width=Inches(size["width"]), height=Inches(size["height"])
            )
            placeholder.fill.solid()
            placeholder.fill.fore_color.rgb = PptRGBColor(240, 240, 240)
            
            if border_color_str and border_color_str != "null":
                r, g, b = self._parse_hex_color(border_color_str)
                placeholder.line.color.rgb = PptRGBColor(r, g, b)
                placeholder.line.width = PptPt(border_width)
            else:
                placeholder.line.fill.background()
            
            # 添加标签文字
            tf = placeholder.text_frame
            tf.text = f"🖼️ {label}"
            tf.paragraphs[0].font.size = PptPt(12)
            tf.paragraphs[0].alignment = PP_ALIGN.CENTER
            
            print(f"      [IMAGE] 图片占位符: '{label}'")
        except Exception as e:
            print(f"      [WARN] 渲染图片占位符失败: {e}")
    
    def _render_bullet_list(self, slide, element: dict, accent: PptRGBColor):
        """渲染项目符号列表"""
        try:
            element = self._normalize_element(element)
            items = element.get("items", [])
            position = element.get("position", {"x": 0, "y": 0})
            size = element.get("size", {"width": 9, "height": 4})
            style = element.get("style", {})
            
            font_size = style.get("font_size", 18)
            color_str = style.get("color", "#000000")
            bullet_char = style.get("bullet_char", "•")
            
            r, g, b = self._parse_hex_color(color_str)
            
            text_box = slide.shapes.add_textbox(
                left=Inches(position["x"]), top=Inches(position["y"]),
                width=Inches(size["width"]), height=Inches(size["height"])
            )
            
            tf = text_box.text_frame
            tf.clear()
            
            for item_data in items:
                if isinstance(item_data, dict):
                    text = item_data.get("text", "")
                    level = item_data.get("level", 0)
                else:
                    text = str(item_data)
                    level = 0
                
                p = tf.add_paragraph()
                p.text = text
                p.font.size = PptPt(font_size)
                p.font.color.rgb = PptRGBColor(r, g, b)
                p.level = level
            
            print(f"      [BULLET] 列表: {len(items)} 个项目")
        except Exception as e:
            print(f"      [WARN] 渲染列表失败: {e}")
    
    def _parse_hex_color(self, hex_color: str) -> tuple:
        """
        解析十六进制颜色字符串为 RGB 元组
        
        Args:
            hex_color: 如 "#1E3A8A" 或 "#RRGGBB"
        
        Returns:
            (r, g, b) 元组，每个值 0-255
        """
        try:
            hex_color = hex_color.strip().lstrip('#')
            if len(hex_color) != 6:
                return (0, 0, 0)  # 默认黑色
            
            r = int(hex_color[0:2], 16)
            g = int(hex_color[2:4], 16)
            b = int(hex_color[4:6], 16)
            return (r, g, b)
        except:
            return (0, 0, 0)

    def _add_report_slides(self, prs: Presentation, text_color=None, accent_color=None):
        """添加工作报告幻灯片（带样式）"""
        # 概述页
        if "summary" in self.data:
            slide_layout = prs.slide_layouts[1]
            slide = prs.slides.add_slide(slide_layout)
            slide.shapes.title.text = "概述"
            body_shape = slide.placeholders[1]
            body_shape.text = str(self.data["summary"])

        # 关键成果页
        if "achievements" in self.data and isinstance(self.data["achievements"], list):
            slide_layout = prs.slide_layouts[1]
            slide = prs.slides.add_slide(slide_layout)
            slide.shapes.title.text = "关键成果"

            body_shape = slide.placeholders[1]
            tf = body_shape.text_frame
            tf.clear()

            for i, item in enumerate(self.data["achievements"]):
                if i == 0:
                    p = tf.paragraphs[0]
                else:
                    p = tf.add_paragraph()
                p.text = str(item)
                p.level = 0

        # 存在问题页
        if "issues" in self.data and isinstance(self.data["issues"], list):
            slide_layout = prs.slide_layouts[1]
            slide = prs.slides.add_slide(slide_layout)
            slide.shapes.title.text = "存在问题"

            body_shape = slide.placeholders[1]
            tf = body_shape.text_frame
            tf.clear()

            for i, item in enumerate(self.data["issues"]):
                if i == 0:
                    p = tf.paragraphs[0]
                else:
                    p = tf.add_paragraph()
                p.text = str(item)
                p.level = 0

        # 下一步计划页
        if "nextSteps" in self.data and isinstance(self.data["nextSteps"], list):
            slide_layout = prs.slide_layouts[1]
            slide = prs.slides.add_slide(slide_layout)
            slide.shapes.title.text = "下一步计划"

            body_shape = slide.placeholders[1]
            tf = body_shape.text_frame
            tf.clear()

            for i, item in enumerate(self.data["nextSteps"]):
                if i == 0:
                    p = tf.paragraphs[0]
                else:
                    p = tf.add_paragraph()
                p.text = str(item)
                p.level = 0

    def _add_generic_slides(self, prs: Presentation, text_color=None, accent_color=None):
        """通用幻灯片处理（带样式）"""
        field_labels = {
            "time": "时间",
            "attendees": "参会人",
            "sections": "章节内容",
            "decisions": "决议事项",
            "actionItems": "行动项",
            "summary": "概述",
            "achievements": "关键成果",
            "issues": "存在问题",
            "nextSteps": "下一步计划",
            "goals": "目标",
            "schedule": "时间安排",
            "resources": "资源需求",
            "analysis": "分析",
            "recommendations": "建议",
            "conclusion": "结论",
            "items": "项目列表",
            "verses": "诗句",
            "content": "内容",
        }

        for key, value in self.data.items():
            if key == "title" or not value:
                continue

            slide_layout = prs.slide_layouts[1]
            slide = prs.slides.add_slide(slide_layout)

            # 标题
            slide.shapes.title.text = field_labels.get(key, key)

            # 内容
            body_shape = slide.placeholders[1]
            tf = body_shape.text_frame
            tf.clear()

            if isinstance(value, list):
                for i, item in enumerate(value):
                    if i == 0:
                        p = tf.paragraphs[0]
                    else:
                        p = tf.add_paragraph()

                    if isinstance(item, dict):
                        p.text = ", ".join([f"{k}: {v}" for k, v in item.items()])
                    else:
                        p.text = str(item)
                    p.level = 0
            elif isinstance(value, str):
                tf.paragraphs[0].text = value
            elif isinstance(value, dict):
                for i, (k, v) in enumerate(value.items()):
                    if i == 0:
                        p = tf.paragraphs[0]
                    else:
                        p = tf.add_paragraph()
                    p.text = f"{k}: {v}"
                    p.level = 0

    # ─── Excel 表格生成 ─────────────────────────────────
    def generate_excel(self) -> bytes:
        """生成 Excel 表格 (.xlsx)"""
        wb = Workbook()
        ws = wb.active
        ws.title = self.title[:31]  # Excel工作表名称最长31字符
        pending_visuals = self._collect_visuals()

        # 标题行
        ws.merge_cells("A1:B1")
        ws["A1"] = self.title
        ws["A1"].font = Font(bold=True, size=16, color="2C3E50")
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

        row_num = 3

        # 根据文档类型添加内容
        if self.doc_type == "excel" or (isinstance(self.data.get("columns"), list) and isinstance(self.data.get("rows"), list)):
            row_num = self._add_table_to_excel(ws, row_num, pending_visuals=pending_visuals)
        elif self.doc_type == "meeting" and "sections" in self.data:
            row_num = self._add_meeting_to_excel(ws, row_num, pending_visuals=pending_visuals)
        elif self.doc_type == "report" and "summary" in self.data:
            row_num = self._add_report_to_excel(ws, row_num, pending_visuals=pending_visuals)
        else:
            row_num = self._add_generic_to_excel(ws, row_num, pending_visuals=pending_visuals)

        row_num = self._append_visuals_to_excel(ws, row_num, pending_visuals)
        row_num = self._append_data_sources_to_excel(ws, row_num)

        # 自动调整列宽
        for column_cells in ws.columns:
            max_length = 0
            column_letter = None
            for cell in column_cells:
                if not hasattr(cell, 'column_letter'):
                    continue
                if column_letter is None:
                    column_letter = cell.column_letter
                try:
                    if cell.value and len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            if column_letter:
                adjusted_width = min(max_length + 2, 50)
                ws.column_dimensions[column_letter].width = adjusted_width

        # 保存到字节流
        self._apply_excel_global_font(wb)
        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer.getvalue()

    def _add_table_to_excel(self, ws, row_num: int, *, pending_visuals: list[dict[str, Any]] | None = None) -> int:
        """添加标准表格结构到Excel（columns + rows）"""
        columns = self.data.get("columns") or []
        rows = self.data.get("rows") or []
        summary = self.data.get("summary")
        notes = self.data.get("notes")

        if summary:
            ws[f"A{row_num}"] = "概述"
            ws[f"A{row_num}"].font = Font(bold=True, size=12)
            ws[f"B{row_num}"] = "\n".join(line.lstrip() for line in self._flatten_value_lines(summary))
            ws[f"B{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
            row_num += 2

        if columns:
            for col_idx, column_name in enumerate(columns, start=1):
                cell = ws.cell(row=row_num, column=col_idx)
                cell.value = str(column_name)
                cell.font = Font(bold=True, size=11)
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
            row_num += 1

        for row in rows:
            if isinstance(row, dict):
                values = [row.get(col, "") for col in columns] if columns else list(row.values())
            elif isinstance(row, list):
                values = row
            else:
                values = [row]

            for col_idx, value in enumerate(values, start=1):
                cell = ws.cell(row=row_num, column=col_idx)
                if isinstance(value, (list, dict)):
                    cell.value = "\n".join(line.lstrip() for line in self._flatten_value_lines(value))
                else:
                    cell.value = "" if value is None else str(value)
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            row_num += 1

        if notes:
            row_num += 1
            ws[f"A{row_num}"] = "备注"
            ws[f"A{row_num}"].font = Font(bold=True, size=12)
            for line in self._flatten_value_lines(notes):
                ws[f"B{row_num}"] = line.lstrip()
                ws[f"B{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                row_num += 1

        row_num = self._append_visuals_to_excel(
            ws,
            row_num + 1,
            self._consume_matching_visuals(pending_visuals, self.title, summary, columns, rows, notes),
            heading="相关图表",
        )
        return row_num

    def _add_meeting_to_excel(self, ws, row_num: int, *, pending_visuals: list[dict[str, Any]] | None = None) -> int:
        """添加会议纪要到Excel"""
        # 时间
        if "time" in self.data:
            ws[f"A{row_num}"] = "时间"
            ws[f"B{row_num}"] = str(self.data["time"])
            ws[f"A{row_num}"].font = Font(bold=True)
            row_num += 1

        # 参会人
        if "attendees" in self.data:
            ws[f"A{row_num}"] = "参会人"
            attendees = self.data["attendees"]
            ws[f"B{row_num}"] = ", ".join(attendees) if isinstance(attendees, list) else str(attendees)
            ws[f"A{row_num}"].font = Font(bold=True)
            row_num += 1

        row_num += 1  # 空行

        # 章节内容
        if "sections" in self.data and isinstance(self.data["sections"], list):
            ws[f"A{row_num}"] = "章节内容"
            ws[f"A{row_num}"].font = Font(bold=True, size=12)
            row_num += 1

            for section in self.data["sections"]:
                if isinstance(section, dict):
                    heading = section.get("heading", "")
                    content = section.get("content", "")
                    ws[f"A{row_num}"] = heading
                    ws[f"B{row_num}"] = "\n".join(line.lstrip() for line in self._flatten_value_lines(content))
                    ws[f"A{row_num}"].font = Font(bold=True)
                    ws[f"A{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                    ws[f"B{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                    row_num += 1
                    section_visuals = self._collect_visuals(section)
                    section_visuals.extend(self._consume_matching_visuals(pending_visuals, heading, content))
                    row_num = self._append_visuals_to_excel(ws, row_num, section_visuals, heading=f"{heading or '本节'}图表")
                elif isinstance(section, str):
                    ws[f"A{row_num}"] = section
                    ws[f"A{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                    row_num += 1

            row_num += 1

        # 决议事项
        if "decisions" in self.data and isinstance(self.data["decisions"], list):
            ws[f"A{row_num}"] = "决议事项"
            ws[f"A{row_num}"].font = Font(bold=True, size=12)
            row_num += 1

            for decision in self.data["decisions"]:
                ws[f"A{row_num}"] = decision
                row_num += 1

            row_num += 1

        # 行动项
        if "actionItems" in self.data and isinstance(self.data["actionItems"], list):
            ws[f"A{row_num}"] = "行动项"
            ws[f"A{row_num}"].font = Font(bold=True, size=12)
            row_num += 1

            for item in self.data["actionItems"]:
                ws[f"A{row_num}"] = item
                row_num += 1

        return row_num

    def _add_report_to_excel(self, ws, row_num: int, *, pending_visuals: list[dict[str, Any]] | None = None) -> int:
        """添加工作报告到Excel"""
        has_structured_sections = isinstance(self.data.get("sections"), list) and any(
            isinstance(section, dict) for section in self.data["sections"]
        )
        sections = [
            ("summary", "概述"),
            ("achievements", "关键成果"),
            ("issues", "存在问题"),
            ("nextSteps", "下一步计划"),
        ]

        for key, label in sections:
            if key in self.data:
                ws[f"A{row_num}"] = label
                ws[f"A{row_num}"].font = Font(bold=True, size=12)
                row_num += 1

                value = self.data[key]
                for line in self._flatten_value_lines(value):
                    ws[f"A{row_num}"] = line.lstrip()
                    ws[f"A{row_num}"].alignment = Alignment(wrap_text=True, vertical="top")
                    row_num += 1

                if not has_structured_sections:
                    row_num = self._append_visuals_to_excel(
                        ws,
                        row_num,
                        self._consume_matching_visuals(pending_visuals, label, value),
                        heading=f"{label}图表",
                    )
                row_num += 1

        remaining = self._remaining_data({"title", "summary", "achievements", "issues", "nextSteps"})
        if remaining:
            row_num = self._add_generic_to_excel(ws, row_num, remaining, pending_visuals=pending_visuals)

        return row_num

    def _add_generic_to_excel(
        self,
        ws,
        row_num: int,
        data: Dict[str, Any] | None = None,
        *,
        pending_visuals: list[dict[str, Any]] | None = None,
    ) -> int:
        """通用内容添加到Excel：拆成字段/内容两列，避免原始 JSON 直接入表"""
        data = data or self.data
        ws[f"A{row_num}"] = "字段"
        ws[f"B{row_num}"] = "内容"
        ws[f"A{row_num}"].font = Font(bold=True, size=12)
        ws[f"B{row_num}"].font = Font(bold=True, size=12)
        row_num += 1

        if "sections" in data and isinstance(data["sections"], list):
            ws[f"A{row_num}"] = "章节内容"
            ws[f"A{row_num}"].font = Font(bold=True, size=12)
            row_num += 1
            for section in data["sections"]:
                if isinstance(section, dict):
                    heading = section.get("heading") or section.get("title") or ""
                    content = section.get("content") or section.get("summary") or ""
                    ws[f"A{row_num}"] = heading
                    ws[f"B{row_num}"] = "\n".join(line.lstrip() for line in self._flatten_value_lines(content))
                    ws[f"A{row_num}"].font = Font(bold=True)
                    ws[f"A{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                    ws[f"B{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                    row_num += 1
                    section_visuals = self._collect_visuals(section)
                    section_visuals.extend(self._consume_matching_visuals(pending_visuals, heading, content))
                    row_num = self._append_visuals_to_excel(ws, row_num, section_visuals, heading=f"{heading or '本节'}图表")
                elif isinstance(section, str):
                    ws[f"B{row_num}"] = section
                    ws[f"B{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
                    row_num += 1
            row_num += 1

        filtered_data = {k: v for k, v in data.items() if k != "sections" and k not in self.NON_CONTENT_KEYS}
        for label, content in self._flatten_dict_rows(filtered_data):
            ws[f"A{row_num}"] = label
            ws[f"B{row_num}"] = content
            ws[f"A{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
            ws[f"B{row_num}"].alignment = Alignment(vertical="top", wrap_text=True)
            row_num += 1
            row_num = self._append_visuals_to_excel(
                ws,
                row_num,
                self._consume_matching_visuals(pending_visuals, label, content),
                heading=f"{label}图表",
            )

        return row_num + 1

    # ─── PDF 报告生成 ───────────────────────────────────
    def generate_pdf(self) -> bytes:
        """生成 PDF 报告 (.pdf) - 支持中文"""
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        
        # ── 注册中文字体（解决黑色方块问题）──
        _font_registered = False
        registered_font_name = None
        for font_name, font_path in [
            (EXPORT_FONT_NAME, 'C:/Windows/Fonts/msyh.ttc'),
            ('SimSun', 'C:/Windows/Fonts/simsun.ttc'),
            ('SimHei', 'C:/Windows/Fonts/simhei.ttf'),
        ]:
            try:
                pdfmetrics.registerFont(TTFont(font_name, font_path))
                pdfmetrics.registerFontFamily(
                    font_name,
                    normal=font_name,
                    bold=font_name,
                    italic=font_name,
                    boldItalic=font_name,
                )
                _font_registered = True
                registered_font_name = font_name
                print(f'[PDF] 字体注册成功: {font_name}')
                break
            except Exception as e:
                print(f'[PDF] 字体注册失败 {font_name}: {e}')
                continue
        
        if not _font_registered:
            # 最后手段：尝试所有 .ttf/.ttc 文件
            import os
            for f in sorted(os.listdir('C:/Windows/Fonts')):
                if f.endswith(('.ttf', '.ttc')) and 'simsun' in f.lower():
                    try:
                        pdfmetrics.registerFont(TTFont('SimSun', f'C:/Windows/Fonts/{f}'))
                        pdfmetrics.registerFontFamily(
                            'SimSun',
                            normal='SimSun',
                            bold='SimSun',
                            italic='SimSun',
                            boldItalic='SimSun',
                        )
                        _font_registered = True
                        registered_font_name = 'SimSun'
                        print(f'[PDF] 字体注册成功: {f}')
                        break
                    except Exception as e:
                        print(f'[PDF] 尝试 {f} 失败: {e}')
                        continue
        
        buffer = io.BytesIO()
        pending_visuals = self._collect_visuals()

        # 创建PDF文档
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            rightMargin=72,
            leftMargin=72,
            topMargin=72,
            bottomMargin=72,
        )

        styles = getSampleStyleSheet()

        # 显式创建中文样式，避免 ReportLab 自动推断字体 family/bold/italic 时失败
        base_font = registered_font_name if _font_registered and registered_font_name else styles['Normal'].fontName
        heading_font = registered_font_name if _font_registered and registered_font_name else styles['Heading2'].fontName

        normal_style = ParagraphStyle(
            'NormalZH',
            parent=styles['Normal'],
            fontName=base_font,
            fontSize=10.5,
            leading=16,
            spaceAfter=0,
        )
        heading_style = ParagraphStyle(
            'HeadingZH',
            parent=normal_style,
            fontName=heading_font,
            fontSize=14,
            leading=20,
            spaceBefore=8,
            spaceAfter=6,
        )
        title_style = ParagraphStyle(
            "CustomTitle",
            parent=normal_style,
            fontName=heading_font,
            fontSize=24,
            leading=32,
            alignment=1,  # 居中
            spaceAfter=20,
        )
        pdf_styles = {
            "normal": normal_style,
            "heading": heading_style,
            "title": title_style,
        }

        # 构建内容元素列表
        elements = []

        # 标题
        elements.append(Paragraph(self.title, pdf_styles["title"]))
        elements.append(Spacer(1, 12))

        # 根据文档类型添加内容
        if self.doc_type == "meeting" and "sections" in self.data:
            self._add_meeting_to_pdf(elements, pdf_styles, pending_visuals=pending_visuals)
        elif self.doc_type == "report" and "summary" in self.data:
            self._add_report_to_pdf(elements, pdf_styles, pending_visuals=pending_visuals)
        else:
            self._add_generic_to_pdf(elements, pdf_styles, pending_visuals=pending_visuals)

        self._append_visuals_to_pdf(elements, pdf_styles, pending_visuals)
        self._append_data_sources_to_pdf(elements, pdf_styles, self._collect_data_sources())

        # 生成PDF
        doc.build(elements)

        buffer.seek(0)
        return buffer.getvalue()

    def _add_meeting_to_pdf(self, elements, pdf_styles, *, pending_visuals: list[dict[str, Any]] | None = None):
        """添加会议纪要到PDF"""
        # 时间
        if "time" in self.data:
            elements.append(Paragraph(f"<b>时间：</b>{self.data['time']}", pdf_styles["normal"]))
            elements.append(Spacer(1, 6))

        # 参会人
        if "attendees" in self.data:
            attendees = self.data["attendees"]
            attendees_str = ", ".join(attendees) if isinstance(attendees, list) else str(attendees)
            elements.append(Paragraph(f"<b>参会人：</b>{attendees_str}", pdf_styles["normal"]))
            elements.append(Spacer(1, 12))

        # 章节内容
        if "sections" in self.data and isinstance(self.data["sections"], list):
            for section in self.data["sections"]:
                if isinstance(section, dict):
                    heading = section.get("heading", "")
                    content = section.get("content", "")
                    if heading:
                        elements.append(Paragraph(self._escape_pdf_text(heading), pdf_styles["heading"]))
                    for line in self._flatten_value_lines(content):
                        elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                        elements.append(Spacer(1, 6))
                    section_visuals = self._collect_visuals(section)
                    section_visuals.extend(self._consume_matching_visuals(pending_visuals, heading, content))
                    self._append_visuals_to_pdf(elements, pdf_styles, section_visuals, heading=None)
                elif isinstance(section, str):
                    elements.append(Paragraph(self._escape_pdf_text(section), pdf_styles["normal"]))
                    elements.append(Spacer(1, 6))

        # 决议事项
        if "decisions" in self.data and isinstance(self.data["decisions"], list):
            elements.append(Paragraph("决议事项", pdf_styles["heading"]))
            for decision in self.data["decisions"]:
                elements.append(Paragraph(f"• {decision}", pdf_styles["normal"]))
                elements.append(Spacer(1, 4))

        # 行动项
        if "actionItems" in self.data and isinstance(self.data["actionItems"], list):
            elements.append(Paragraph("行动项", pdf_styles["heading"]))
            for i, item in enumerate(self.data["actionItems"], 1):
                elements.append(Paragraph(f"{i}. {item}", pdf_styles["normal"]))
                elements.append(Spacer(1, 4))

        remaining = self._remaining_data({"title", "time", "attendees", "sections", "decisions", "actionItems"})
        if remaining:
            self._add_generic_to_pdf(elements, pdf_styles, remaining, pending_visuals=pending_visuals)

    def _add_report_to_pdf(self, elements, pdf_styles, *, pending_visuals: list[dict[str, Any]] | None = None):
        """添加工作报告到PDF"""
        has_structured_sections = isinstance(self.data.get("sections"), list) and any(
            isinstance(section, dict) for section in self.data["sections"]
        )

        # 概述
        if "summary" in self.data:
            elements.append(Paragraph("概述", pdf_styles["heading"]))
            elements.append(Spacer(1, 6))
            for line in self._flatten_value_lines(self.data["summary"]):
                elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                elements.append(Spacer(1, 4))
            elements.append(Spacer(1, 8))
            if not has_structured_sections:
                self._append_visuals_to_pdf(
                    elements,
                    pdf_styles,
                    self._consume_matching_visuals(pending_visuals, "概述", self.data["summary"]),
                    heading="概述图表",
                )

        # 章节型报告：结构化 sections 作为正式章节渲染，不再落入通用分组
        if has_structured_sections:
            for section in self.data["sections"]:
                if isinstance(section, dict):
                    heading = section.get("heading") or section.get("title") or ""
                    content = section.get("content") or section.get("summary") or ""
                    if heading:
                        elements.append(Paragraph(self._escape_pdf_text(str(heading)), pdf_styles["heading"]))
                        elements.append(Spacer(1, 6))
                    for line in self._flatten_value_lines(content):
                        elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                        elements.append(Spacer(1, 4))
                    section_visuals = self._collect_visuals(section)
                    section_visuals.extend(
                        self._consume_matching_visuals(pending_visuals, heading or "本节", content)
                    )
                    self._append_visuals_to_pdf(elements, pdf_styles, section_visuals, heading=None)
                    elements.append(Spacer(1, 8))
                elif isinstance(section, str):
                    elements.append(Paragraph(self._escape_pdf_text(section), pdf_styles["normal"]))
                    elements.append(Spacer(1, 4))

        for key, label, is_list in [
            ("achievements", "关键成果", True),
            ("issues", "存在问题", True),
            ("nextSteps", "下一步计划", True),
        ]:
            if key in self.data:
                elements.append(Paragraph(label, pdf_styles["heading"]))
                elements.append(Spacer(1, 6))

                value = self.data[key]
                if is_list and isinstance(value, list):
                    for item in value:
                        for line in self._flatten_value_lines(item):
                            elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                            elements.append(Spacer(1, 4))
                else:
                    for line in self._flatten_value_lines(value):
                        elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                        elements.append(Spacer(1, 4))
                    elements.append(Spacer(1, 8))
                if not has_structured_sections:
                    self._append_visuals_to_pdf(
                        elements,
                        pdf_styles,
                        self._consume_matching_visuals(pending_visuals, label, value),
                        heading=f"{label}图表",
                    )

        consumed_keys = {"title", "summary", "achievements", "issues", "nextSteps"}
        if has_structured_sections:
            consumed_keys = consumed_keys | {"sections"}
        remaining = self._remaining_data(consumed_keys)
        if remaining:
            self._add_generic_to_pdf(elements, pdf_styles, remaining, pending_visuals=pending_visuals)

    def _add_generic_to_pdf(
        self,
        elements,
        pdf_styles,
        data: Dict[str, Any] | None = None,
        *,
        pending_visuals: list[dict[str, Any]] | None = None,
    ):
        """通用内容添加到PDF：渲染为可读段落和列表，而不是原始 JSON"""
        data = data or self.data
        for key, value in data.items():
            if key == "title" or key in self.NON_CONTENT_KEYS or not value:
                continue

            if key == "sections" and isinstance(value, list):
                elements.append(Paragraph(self._escape_pdf_text(self._label(key)), pdf_styles["heading"]))
                elements.append(Spacer(1, 6))
                for section in value:
                    if isinstance(section, dict):
                        heading = section.get("heading") or section.get("title") or ""
                        content = section.get("content") or section.get("summary") or ""
                        if heading:
                            elements.append(Paragraph(self._escape_pdf_text(heading), pdf_styles["heading"]))
                        for line in self._flatten_value_lines(content):
                            elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                            elements.append(Spacer(1, 4))
                        section_heading = section.get("heading") or section.get("title") or "本节"
                        section_visuals = self._collect_visuals(section)
                        section_visuals.extend(self._consume_matching_visuals(pending_visuals, section_heading, content))
                        self._append_visuals_to_pdf(elements, pdf_styles, section_visuals, heading=None)
                    elif isinstance(section, str):
                        elements.append(Paragraph(self._escape_pdf_text(section), pdf_styles["normal"]))
                        elements.append(Spacer(1, 4))
                elements.append(Spacer(1, 8))
                continue

            elements.append(Paragraph(self._escape_pdf_text(self._label(key)), pdf_styles["heading"]))
            elements.append(Spacer(1, 6))

            for line in self._flatten_value_lines(value):
                elements.append(Paragraph(self._escape_pdf_text(line), pdf_styles["normal"]))
                elements.append(Spacer(1, 4))

            self._append_visuals_to_pdf(
                elements,
                pdf_styles,
                self._consume_matching_visuals(pending_visuals, self._label(key), value),
                heading=f"{self._label(key)}图表",
            )
            elements.append(Spacer(1, 8))
    
    def _auto_enhance_slide(self, slide, slide_data: dict, accent_color=None):
        """自动增强幻灯片视觉效果（背景、装饰线、点缀图形）"""
        try:
            accent = accent_color or PptRGBColor(52, 152, 219)
            title_text = ""
            try:
                if hasattr(slide.shapes, 'title') and slide.shapes.title:
                    title_text = slide.shapes.title.text or ""
            except:
                pass
            
            # 判断页面类型
            layout_hint = (slide_data.get("layout_type") or "").lower()
            is_cover = (slide_data.get("slide_number", 1) == 1) or ('封面' in title_text or '标题' in title_text)
            is_end = ('封底' in title_text or '谢谢' in title_text or '结束' in title_text)
            
            # ── 为每页添加顶部装饰条（除封面和封底外）──
            if not is_cover and not is_end:
                header_bar = slide.shapes.add_shape(
                    MSO_SHAPE.RECTANGLE,
                    left=Inches(0), top=Inches(0),
                    width=slide.part.slide_width, height=Inches(0.06)
                )
                header_bar.fill.solid()
                header_bar.fill.fore_color.rgb = accent
                header_bar.line.fill.background()
            
            # ── 封面页：添加装饰圆──
            if is_cover:
                try:
                    deco_circle = slide.shapes.add_shape(
                        MSO_SHAPE.OVAL,
                        left=Inches(9.5), top=Inches(-1),
                        width=Inches(4), height=Inches(4)
                    )
                    deco_circle.fill.solid()
                    deco_circle.fill.fore_color.rgb = PptRGBColor(6, 182, 212)
                    deco_circle.fill.transparency = 0.7
                    deco_circle.line.fill.background()
                except:
                    pass
            
            # ── 封底页：添加底部装饰线──
            if is_end:
                try:
                    footer_line = slide.shapes.add_shape(
                        MSO_SHAPE.RECTANGLE,
                        left=Inches(4), top=Inches(5.5),
                        width=Inches(5.333), height=Inches(0.05)
                    )
                    footer_line.fill.solid()
                    footer_line.fill.fore_color.rgb = PptRGBColor(6, 182, 212)
                    footer_line.line.fill.background()
                except:
                    pass
            
            print(f"    [ENHANCE] 第 {slide_data.get('slide_number', '?')} 页视觉增强完成")
        except Exception as e:
            print(f"    [WARN] 自动视觉增强失败: {e}")
