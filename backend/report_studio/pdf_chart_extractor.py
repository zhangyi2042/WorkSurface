import json
import logging
import os
import re
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)


class PdfChartExtractor:
    def __init__(self) -> None:
        self._extracted_charts: list[dict[str, Any]] = []
        self._output_dir: str | None = None
        self._warned_missing_numpy = False

    def extract_from_pdf(self, pdf_path: str, output_dir: str) -> list[dict[str, Any]]:
        path = Path(pdf_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF 文件不存在：{pdf_path}")

        self._output_dir = output_dir
        os.makedirs(self._output_dir, exist_ok=True)
        self._extracted_charts = []

        import fitz

        with fitz.open(pdf_path) as doc:
            total_pages = len(doc)

        logger.info("开始从 PDF 提取图表: %s", pdf_path)
        logger.info("图表输出目录: %s", self._output_dir)

        for page_num in range(total_pages):
            try:
                title = self._extract_title_from_page(pdf_path, page_num)
                if not title:
                    continue

                chart_zone, table_zone = self._detect_chart_and_table_zones(pdf_path, page_num)
                if chart_zone is None and table_zone is None:
                    continue

                rendered_image = self._render_chart_and_table(pdf_path, page_num, chart_zone, table_zone)
                if rendered_image is None:
                    continue

                clean_title = self._clean_chart_title(title)
                aliases = self._build_title_aliases(title, clean_title)
                safe_title = re.sub(r'[\\/*?:"<>|]', "_", clean_title or title).strip() or f"page_{page_num + 1}"
                filename = f"chart_{page_num + 1:03d}_{safe_title}.jpg"
                output_path = os.path.join(self._output_dir, filename)
                rendered_image.save(output_path, "JPEG", quality=95)

                self._extracted_charts.append(
                    {
                        "filename": filename,
                        "filepath": output_path,
                        "title": clean_title or title,
                        "raw_title": title,
                        "aliases": aliases,
                        "page_num": page_num + 1,
                        "image_size": f"{rendered_image.size[0]}x{rendered_image.size[1]}",
                    }
                )
            except Exception as exc:
                logger.error("处理第 %s 页图表时出错: %s", page_num + 1, exc)
                continue

        self._save_extraction_report(pdf_path)
        logger.info("PDF 图表提取完成，共 %s 个图表", len(self._extracted_charts))
        return self._extracted_charts

    def _detect_chart_and_table_zones(self, pdf_path: str, page_num: int):
        import fitz
        import pdfplumber

        chart_zone = None
        table_zone = None

        try:
            with pdfplumber.open(pdf_path) as pdf:
                if page_num < len(pdf.pages):
                    page = pdf.pages[page_num]
                    words = page.extract_words() or []
                    if words:
                        lines_dict: dict[float, list[tuple[float, str]]] = {}
                        for word in words:
                            y_key = round(word["top"], 0)
                            lines_dict.setdefault(y_key, []).append((word["x0"], word["text"]))

                        sorted_lines = sorted(lines_dict.items())
                        table_start = None
                        table_end = None
                        data_row_count = 0
                        last_data_y = None

                        for index, (y, items) in enumerate(sorted_lines):
                            texts = [item[1] for item in sorted(items)]
                            line_text = " ".join(texts)
                            is_header = any(keyword in line_text for keyword in ["序号", "选项", "数量", "占比", "比例"])

                            if is_header:
                                table_start = y
                                table_end = y
                                data_row_count = 0
                                last_data_y = y
                                continue

                            if table_start is None:
                                continue

                            if "这一调研" in line_text or "针对于" in line_text:
                                table_end = y
                                last_data_y = y
                                continue

                            if len(line_text) > 60:
                                break

                            has_number = any(re.search(r"\d", text) for text in texts)
                            is_short_row = all(len(text.strip()) < 15 and text.strip() for text in texts if text.strip())
                            y_gap = abs(y - last_data_y) if last_data_y is not None else 999
                            if last_data_y is not None and y_gap > 50:
                                break

                            if has_number or (is_short_row and y_gap < 30):
                                table_end = y
                                last_data_y = y
                                data_row_count += 1
                            elif data_row_count > 0:
                                break

                        if table_start is not None and table_end is not None:
                            all_x0 = min(word["x0"] for word in words)
                            all_x1 = max(word["x1"] for word in words)
                            table_zone = (all_x0, table_start, all_x1, table_end + 18)
        except Exception as exc:
            logger.debug("检测表格区域失败: %s", exc)

        try:
            with fitz.open(pdf_path) as doc:
                page = doc[page_num]
                image_list = page.get_images(full=True)
                max_area = 0
                for image_info in image_list:
                    try:
                        rects = page.get_image_rects(image_info)
                    except Exception:
                        continue
                    if not rects:
                        continue
                    rect = rects[0]
                    area = (rect.x1 - rect.x0) * (rect.y1 - rect.y0)
                    if area > max_area and area > 5000:
                        max_area = area
                        chart_zone = fitz.Rect(rect.x0, rect.y0, rect.x1, rect.y1)
        except Exception as exc:
            logger.debug("检测图表区域失败: %s", exc)

        return chart_zone, table_zone

    def _render_chart_and_table(self, pdf_path: str, page_num: int, chart_zone, table_zone):
        import fitz
        from PIL import Image as PILImage

        with fitz.open(pdf_path) as doc:
            page = doc[page_num]
            pdf_w = page.rect.width
            pdf_h = page.rect.height
            zones_to_render = []

            if chart_zone:
                chart_bottom = self._find_chart_bottom_boundary(chart_zone)
                chart_height = chart_zone.y1 - chart_zone.y0
                chart_y1_final = min(chart_bottom or chart_zone.y1, chart_zone.y1 + int(chart_height * 0.15))
                title_top = self._find_question_title_top(pdf_path, page_num, chart_zone.y0)
                if title_top is not None and title_top < chart_zone.y0:
                    extra_margin = int(chart_height * 0.05)
                    chart_y0_final = max(0, title_top - 15 - extra_margin)
                else:
                    chart_y0_final = chart_zone.y0
                zones_to_render.append(fitz.Rect(chart_zone.x0, chart_y0_final, chart_zone.x1, chart_y1_final))

            if table_zone:
                table_width = table_zone[2] - table_zone[0]
                zones_to_render.append(
                    fitz.Rect(
                        table_zone[0] - int(table_width * 0.02),
                        table_zone[1],
                        table_zone[2] + int(table_width * 0.02),
                        table_zone[3],
                    )
                )

            if not zones_to_render:
                return None

            if len(zones_to_render) > 1:
                sorted_zones = sorted(zones_to_render, key=lambda zone: zone.y0)
                gap = sorted_zones[1].y0 - sorted_zones[0].y1
                if gap < 80:
                    final_rect = fitz.Rect(
                        min(zone.x0 for zone in sorted_zones),
                        min(zone.y0 for zone in sorted_zones),
                        max(zone.x1 for zone in sorted_zones),
                        max(zone.y1 for zone in sorted_zones),
                    )
                    summary_bottom_y = self._find_summary_text_bottom(pdf_path, page_num)
                    if summary_bottom_y is not None and summary_bottom_y > final_rect.y1:
                        final_rect.y1 = min(summary_bottom_y + 5, pdf_h)
                else:
                    return self._render_chart_and_table_separately(pdf_path, page_num, chart_zone, table_zone)
            else:
                final_rect = zones_to_render[0]
                summary_bottom_y = self._find_summary_text_bottom(pdf_path, page_num)
                if summary_bottom_y is not None and summary_bottom_y > final_rect.y1:
                    final_rect.y1 = min(summary_bottom_y + 5, pdf_h)

            final_rect.x0 = max(0, final_rect.x0)
            final_rect.y0 = max(0, final_rect.y0)
            final_rect.x1 = min(pdf_w, final_rect.x1)
            final_rect.y1 = min(pdf_h, final_rect.y1)
            if final_rect.x1 <= final_rect.x0 or final_rect.y1 <= final_rect.y0:
                return None

            zoom = 2.0
            pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            temp_path = os.path.join(self._output_dir or ".", f"_temp_page_{page_num + 1}.png")
            pixmap.save(temp_path)

        try:
            image = PILImage.open(temp_path).convert("RGB")
            scale_x = pixmap.width / pdf_w
            scale_y = pixmap.height / pdf_h
            crop_box = (
                int(final_rect.x0 * scale_x),
                int(final_rect.y0 * scale_y),
                int(final_rect.x1 * scale_x),
                int(final_rect.y1 * scale_y),
            )
            image = image.crop(crop_box)

            table_zone_px = None
            if table_zone:
                rel_x0 = (table_zone[0] - final_rect.x0) * zoom
                rel_y0 = (table_zone[1] - final_rect.y0) * zoom
                rel_x1 = (table_zone[2] - final_rect.x0) * zoom
                rel_y1 = (table_zone[3] - final_rect.y0) * zoom
                table_zone_px = (int(rel_x0), int(rel_y0), int(rel_x1), int(rel_y1))

            return self._convert_to_white_background(image, table_zone_px).convert("RGB")
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def _render_chart_and_table_separately(self, pdf_path: str, page_num: int, chart_zone, table_zone):
        import fitz
        from PIL import Image as PILImage

        rendered_images = []
        with fitz.open(pdf_path) as doc:
            page = doc[page_num]
            pdf_w = page.rect.width
            pdf_h = page.rect.height
            zones_info = []

            if chart_zone:
                chart_bottom = self._find_chart_bottom_boundary(chart_zone)
                chart_height = chart_zone.y1 - chart_zone.y0
                chart_y1_final = min(chart_bottom or chart_zone.y1, chart_zone.y1 + int(chart_height * 0.15))
                title_top = self._find_question_title_top(pdf_path, page_num, chart_zone.y0)
                chart_y0_final = chart_zone.y0
                if title_top is not None and title_top < chart_zone.y0:
                    extra_margin = int(chart_height * 0.05)
                    chart_y0_final = max(0, title_top - 15 - extra_margin)
                zones_info.append(
                    {
                        "rect": fitz.Rect(chart_zone.x0, chart_y0_final, chart_zone.x1, chart_y1_final),
                        "is_table": False,
                    }
                )

            if table_zone:
                table_width = table_zone[2] - table_zone[0]
                table_height = table_zone[3] - table_zone[1]
                summary_bottom_y = self._find_summary_text_bottom(pdf_path, page_num)
                table_bottom = min(summary_bottom_y + 5, pdf_h) if summary_bottom_y else table_zone[3]
                zones_info.append(
                    {
                        "rect": fitz.Rect(
                            table_zone[0] - int(table_width * 0.02),
                            table_zone[1] - int(table_height * 0.05),
                            table_zone[2] + int(table_width * 0.02),
                            table_bottom,
                        ),
                        "is_table": True,
                        "table_bbox": table_zone,
                    }
                )

            zoom = 2.0
            pixmap_full = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            temp_full_path = os.path.join(self._output_dir or ".", f"_temp_zone_{page_num + 1}_full.png")
            pixmap_full.save(temp_full_path)

        try:
            full_image = PILImage.open(temp_full_path).convert("RGB")
            scale_x = pixmap_full.width / pdf_w
            scale_y = pixmap_full.height / pdf_h

            for zone_index, zone_info in enumerate(zones_info):
                clip_rect = zone_info["rect"]
                crop_box = (
                    int(clip_rect.x0 * scale_x),
                    int(clip_rect.y0 * scale_y),
                    int(clip_rect.x1 * scale_x),
                    int(clip_rect.y1 * scale_y),
                )
                cropped = full_image.crop(crop_box)
                table_zone_px = None
                if zone_info.get("is_table") and zone_info.get("table_bbox"):
                    tb = zone_info["table_bbox"]
                    rel_x0 = (tb[0] - clip_rect.x0) * zoom
                    rel_y0 = (tb[1] - clip_rect.y0) * zoom
                    rel_x1 = (tb[2] - clip_rect.x0) * zoom
                    rel_y1 = (tb[3] - clip_rect.y0) * zoom
                    table_zone_px = (int(rel_x0), int(rel_y0), int(rel_x1), int(rel_y1))
                rendered_images.append(self._convert_to_white_background(cropped, table_zone_px).convert("RGB"))

            if not rendered_images:
                return None

            max_width = max(image.width for image in rendered_images)
            total_height = sum(image.height for image in rendered_images) + len(rendered_images) * 10
            result = PILImage.new("RGB", (max_width, total_height), (255, 255, 255))
            y_offset = 0
            for image in rendered_images:
                x_offset = (max_width - image.width) // 2
                result.paste(image, (x_offset, y_offset))
                y_offset += image.height + 10
            return result
        finally:
            if os.path.exists(temp_full_path):
                os.remove(temp_full_path)

    def _find_chart_bottom_boundary(self, chart_zone):
        return chart_zone.y1 if hasattr(chart_zone, "y1") else None

    def _find_question_title_top(self, pdf_path: str, page_num: int, chart_y0: float) -> float | None:
        import pdfplumber

        try:
            with pdfplumber.open(pdf_path) as pdf:
                if page_num >= len(pdf.pages):
                    return None
                page = pdf.pages[page_num]
                words = page.extract_words() or []
                lines_dict: dict[float, list[tuple[float, str]]] = {}
                for word in words:
                    y_key = round(word["top"], 0)
                    lines_dict.setdefault(y_key, []).append((word["x0"], word["text"]))
                sorted_lines = sorted(lines_dict.items(), reverse=True)
                title_keywords = ["单选题", "多选题", "填空题"]
                number_pattern = re.compile(r"^\d+[:：.]")

                for y, items in sorted_lines:
                    if y >= chart_y0:
                        continue
                    line_text = " ".join(text for _, text in sorted(items)).strip()
                    if len(line_text) < 3:
                        continue
                    if (
                        any(keyword in line_text for keyword in title_keywords)
                        or number_pattern.match(line_text)
                        or 5 < len(line_text) < 100
                    ):
                        return y

                for y, _ in sorted_lines:
                    if y < chart_y0 - 20:
                        return y
        except Exception as exc:
            logger.debug("查找问题标题失败: %s", exc)
        return None

    def _find_summary_text_bottom(self, pdf_path: str, page_num: int) -> float | None:
        import pdfplumber

        try:
            with pdfplumber.open(pdf_path) as pdf:
                if page_num >= len(pdf.pages):
                    return None
                page = pdf.pages[page_num]
                words = page.extract_words() or []
                lines_dict: dict[float, list[tuple[float, str]]] = {}
                for word in words:
                    y_key = round(word["top"], 1)
                    lines_dict.setdefault(y_key, []).append((word["x0"], word["text"]))

                sorted_lines = sorted(lines_dict.items())
                summary_start_y = None
                summary_end_y = None
                in_summary = False

                for index, (y, items) in enumerate(sorted_lines):
                    line_text = " ".join(text for _, text in sorted(items)).strip()
                    if not line_text:
                        continue
                    if "这一调研" in line_text or "针对于" in line_text:
                        summary_start_y = y
                        in_summary = True
                        matching_words = [word for word in words if abs(word["top"] - y) < 1]
                        summary_end_y = max((word.get("bottom", y + 15) for word in matching_words), default=y + 15)
                        continue

                    if not in_summary:
                        continue

                    is_continuation = False
                    if len(line_text) > 40:
                        is_continuation = True
                    if any(char.isdigit() for char in line_text) and (
                        "%" in line_text or "占比" in line_text or "比例" in line_text
                    ):
                        is_continuation = True
                    if index > 0:
                        prev_y, _ = sorted_lines[index - 1]
                        if y - prev_y < 25:
                            is_continuation = True

                    if not is_continuation:
                        break

                    matching_words = [word for word in words if abs(word["top"] - y) < 1]
                    current_bottom = max((word.get("bottom", y + 15) for word in matching_words), default=y + 15)
                    summary_end_y = max(summary_end_y or y, current_bottom)

                if summary_start_y is not None and summary_end_y is not None:
                    return summary_end_y + 8
                if summary_start_y is not None:
                    return summary_start_y + 40
        except Exception as exc:
            logger.debug("查找总结文字失败: %s", exc)
        return None

    def _convert_to_white_background(self, image, table_zone_px=None):
        from PIL import Image as PILImage

        try:
            import numpy as np
            from collections import Counter
        except ImportError:
            if not self._warned_missing_numpy:
                logger.warning("未安装 numpy，跳过白底增强处理，直接保存原始截取图表")
                self._warned_missing_numpy = True
            return image.convert("RGB") if isinstance(image, PILImage.Image) else PILImage.open(image).convert("RGB")

        img = image.convert("RGBA") if not isinstance(image, PILImage.Image) else image.convert("RGBA")
        arr = np.array(img, dtype=np.uint8)
        height, width = arr.shape[:2]
        if width == 0 or height == 0:
            return img.convert("RGB")

        margin_x = int(width * 0.05)
        margin_y = int(height * 0.05)
        sample_w = max(1, min(margin_x, width // 20))
        sample_h = max(1, min(margin_y, height // 20))
        corner_regions = [
            arr[margin_y:margin_y + sample_h, margin_x:margin_x + sample_w],
            arr[margin_y:margin_y + sample_h, width - margin_x - sample_w:width - margin_x],
            arr[height - margin_y - sample_h:height - margin_y, margin_x:margin_x + sample_w],
            arr[height - margin_y - sample_h:height - margin_y, width - margin_x - sample_w:width - margin_x],
        ]

        corner_samples = []
        for region in corner_regions:
            flat = region.reshape(-1, 4)
            alpha_mask = flat[:, 3] > 30
            if np.any(alpha_mask):
                corner_samples.extend(flat[alpha_mask][:, :3].tolist())
        if not corner_samples:
            return img.convert("RGB")

        def quantize(color):
            return tuple(round(channel / 40) * 40 for channel in color)

        color_counts = Counter(quantize(tuple(sample)) for sample in corner_samples).most_common(3)
        bg_color = color_counts[0][0]
        start_r, start_g, start_b = (int(bg_color[0]), int(bg_color[1]), int(bg_color[2]))

        table_mask = None
        if table_zone_px:
            tx0, ty0, tx1, ty1 = table_zone_px
            table_mask = np.zeros((height, width), dtype=bool)
            ty0_clip = max(0, min(ty0, height - 1))
            ty1_clip = max(0, min(ty1, height - 1))
            tx0_clip = max(0, min(tx0, width - 1))
            tx1_clip = max(0, min(tx1, width - 1))
            if ty1_clip > ty0_clip and tx1_clip > tx0_clip:
                table_mask[ty0_clip:ty1_clip + 1, tx0_clip:tx1_clip + 1] = True

        tolerance = 50
        visited = np.zeros((height, width), dtype=bool)
        stack = []
        for sx, sy in [
            (margin_x, margin_y),
            (width - margin_x - 1, margin_y),
            (margin_x, height - margin_y - 1),
            (width - margin_x - 1, height - margin_y - 1),
        ]:
            if sx < 0 or sy < 0 or sx >= width or sy >= height or visited[sy, sx]:
                continue
            stack.append((sx, sy))
            while stack:
                x, y = stack.pop()
                if x >= width or y >= height or x < 0 or y < 0 or visited[y, x]:
                    continue
                visited[y, x] = True
                if table_mask is not None and table_mask[y, x]:
                    continue

                r, g, b_val, alpha = (
                    int(arr[y, x, 0]),
                    int(arr[y, x, 1]),
                    int(arr[y, x, 2]),
                    int(arr[y, x, 3]),
                )
                dist = abs(r - start_r) + abs(g - start_g) + abs(b_val - start_b)
                if dist <= tolerance * 3 and alpha > 30:
                    arr[y, x, 0] = 255
                    arr[y, x, 1] = 255
                    arr[y, x, 2] = 255
                    for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                        if 0 <= nx < width and 0 <= ny < height and not visited[ny, nx]:
                            stack.append((nx, ny))

        return PILImage.fromarray(arr, "RGBA").convert("RGB")

    def _extract_title_from_page(self, pdf_path: str, page_num: int) -> str:
        title = ""
        try:
            import pdfplumber

            with pdfplumber.open(pdf_path) as pdf:
                if page_num >= len(pdf.pages):
                    return title
                text = pdf.pages[page_num].extract_text() or ""
                lines = [line.strip() for line in text.split("\n") if line.strip()]
                title_keywords = ["单选题", "多选题", "填空题"]
                for index, line in enumerate(lines):
                    if any(keyword in line for keyword in title_keywords):
                        merged_title = self._merge_wrapped_title_lines(lines, index)
                        clean_title = re.sub(r"\s*/\s*\d+\s*$", "", merged_title).strip()
                        if len(clean_title) > 2:
                            title = clean_title
                            break
                if not title:
                    for line in lines:
                        if not self._is_title_noise_line(line) and len(line) > 3:
                            title = re.sub(r"\s*/\s*\d+\s*$", "", line.strip()).strip()
                            break
        except Exception:
            pass

        if title:
            return title

        try:
            import fitz

            with fitz.open(pdf_path) as doc:
                if page_num < len(doc):
                    text = doc[page_num].get_text()
                    lines = text.strip().split("\n")
                    if lines:
                        first_line = lines[0].strip()
                        match = re.match(r"^(\d+)[：.:]\s*(.+)", first_line)
                        if match:
                            return f"{match.group(1)}：{match.group(2)}"
                        return first_line
        except Exception:
            pass
        return ""

    def _merge_wrapped_title_lines(self, lines: list[str], index: int) -> str:
        parts = [lines[index].strip()]
        for prev_index in range(index - 1, max(-1, index - 4), -1):
            previous = lines[prev_index].strip()
            if self._is_title_noise_line(previous):
                break
            parts.insert(0, previous)
            if re.match(r"^\s*(?:[Qq]\s*)?\d{1,3}\s*[、,，.．:：)\]）】]", previous):
                break
        return re.sub(r"\s+", " ", "".join(parts)).strip()

    def _is_title_noise_line(self, line: str) -> bool:
        value = (line or "").strip()
        if not value:
            return True
        if re.fullmatch(r"[\d\s%./-]+", value):
            return True
        if re.match(r"^\d+\s*/\s*\d+$", value):
            return True
        if any(keyword in value for keyword in ("序号", "选项", "数量", "占比", "比例", "有效样本", "样本量")):
            return True
        if len(value) > 120:
            return True
        return False

    def _save_extraction_report(self, source_file: str) -> None:
        if not self._output_dir:
            return
        report_path = os.path.join(self._output_dir, "extraction_report.json")
        report = {
            "source_file": Path(source_file).name,
            "total_charts_extracted": len(self._extracted_charts),
            "output_directory": self._output_dir,
            "style": "white_background_black_text",
            "method": "chart_table_detection_v10.2_with_table_line_protection",
            "charts": self._extracted_charts,
        }
        with open(report_path, "w", encoding="utf-8") as file:
            json.dump(report, file, ensure_ascii=False, indent=2)

    def _clean_chart_title(self, title: str) -> str:
        value = (title or "").strip()
        if not value:
            return ""
        value = re.sub(r"\s*/\s*\d+\s*$", "", value).strip()
        value = re.sub(r"^[：:、.\-_\s]+", "", value).strip()
        value = re.sub(r"^\d+\s*[、.．:：]\s*", "", value).strip()
        value = re.sub(r"^[Qq]\d+\s*[、.．:：-]?\s*", "", value).strip()
        value = re.sub(r"[（(]\s*(单选题|多选题|填空题|排序题|矩阵题)\s*[)）]\s*$", "", value).strip()
        value = re.sub(r"\s+", " ", value).strip("：:;；,.，。 ")
        return value

    def _build_title_aliases(self, raw_title: str, clean_title: str) -> list[str]:
        candidates = {
            (raw_title or "").strip(),
            (clean_title or "").strip(),
        }
        base = clean_title or raw_title or ""
        if base:
            candidates.add(re.sub(r"^(您的|您目前的|您是否|您对|您会|您在)\s*", "", base).strip())
            candidates.add(re.sub(r"(是什么|是？|是\?|如何|情况|阶段)$", "", base).strip())
            candidates.add(re.sub(r"[？?]$", "", base).strip())
        aliases = []
        for candidate in candidates:
            value = candidate.strip()
            if value and value not in aliases:
                aliases.append(value)
        return aliases

