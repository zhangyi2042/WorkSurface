import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from report_studio.doc_builder import (
    CHART_REF_PATTERN,
    _append_markdown_content,
    _extract_chart_number,
    _extract_question_number,
    _extract_chart_reference,
    _match_chart,
)
from report_studio.pdf_chart_extractor import PdfChartExtractor
from report_studio.templates import CHART_PLACEHOLDER_PATTERN


class ReportStudioChartMatchingTest(unittest.TestCase):
    def test_extract_question_number_ignores_decimal_percentage_lines(self):
        self.assertIsNone(_extract_question_number("28.46%选择听说过，但了解不多"))
        self.assertEqual(_extract_question_number("4、您是否听说过维生素 D2 软胶囊？"), 4)

    def test_extract_chart_number_falls_back_to_filename_and_page_num(self):
        self.assertEqual(
            _extract_chart_number({"filename": "chart_013_demo.jpg", "title": "求？", "raw_title": "求？（单选题）"}),
            13,
        )
        self.assertEqual(
            _extract_chart_number({"page_num": 16, "title": "（单选题）", "raw_title": "（单选题）"}),
            16,
        )

    def test_match_chart_can_recover_when_pdf_title_is_truncated(self):
        charts = [
            {"filename": "chart_013_demo.jpg", "title": "求？", "raw_title": "求？（单选题）", "filepath": "demo"},
            {"filename": "chart_015_demo.jpg", "title": "囊？", "raw_title": "囊？（单选题）", "filepath": "demo"},
            {"filename": "chart_016_demo.jpg", "title": "（单选题）", "raw_title": "（单选题）", "filepath": "demo"},
        ]
        self.assertEqual(
            _match_chart(
                "您是否认为 日常日晒 + 正常饮食 已经足够满足人体对维生素 D2 的需求？",
                charts,
                last_question_number=13,
            )["filename"],
            "chart_013_demo.jpg",
        )
        self.assertEqual(
            _match_chart(
                "如果医生或体检报告建议您补充维生素 D，您是否愿意使用维生素 D2 软胶囊？",
                charts,
                last_question_number=15,
            )["filename"],
            "chart_015_demo.jpg",
        )
        self.assertEqual(
            _match_chart(
                "您每月在营养补充类产品（包括维生素、钙片、蛋白粉等）上的消费大约是：",
                charts,
                last_question_number=16,
            )["filename"],
            "chart_016_demo.jpg",
        )

    def test_extract_title_from_page_merges_wrapped_question_lines(self):
        class DummyPage:
            def extract_text(self):
                return "\n".join(
                    [
                        "13、您是否认为 \"日常日晒 + 正常饮食\" 已经足够满足人体对维生素 D2 的需",
                        "求？（单选题）",
                        "序号 选项 数量 占比",
                    ]
                )

        class DummyPdf:
            def __init__(self):
                self.pages = [DummyPage()]

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        extractor = PdfChartExtractor()
        with patch("pdfplumber.open", return_value=DummyPdf()):
            title = extractor._extract_title_from_page("demo.pdf", 0)

        self.assertEqual(title, "13、您是否认为 \"日常日晒 + 正常饮食\" 已经足够满足人体对维生素 D2 的需求？（单选题）")

    def test_chart_placeholder_patterns_cover_numbered_variant(self):
        line = "【/1、图表位置：您的年龄段：/】"
        match = CHART_REF_PATTERN.search(line)
        self.assertIsNotNone(match)
        self.assertEqual(_extract_chart_reference(match), "您的年龄段：")
        self.assertIsNotNone(CHART_PLACEHOLDER_PATTERN.search(line))

    def test_append_markdown_content_inserts_chart_only_once_for_adjacent_duplicate_placeholders(self):
        markdown_text = "\n".join(
            [
                "1、您的年龄段：",
                "【/1、图表位置：您的年龄段：/】",
                "【/图表位置：您的年龄段：/】",
            ]
        )
        chart_path = PROJECT_ROOT / "public" / "logo.png"
        charts = [
            {
                "filename": "chart_001_demo.jpg",
                "filepath": str(chart_path),
                "title": "您的年龄段",
                "raw_title": "您的年龄段",
                "page_num": 1,
            }
        ]

        class DummyRun:
            def __init__(self):
                self.pictures = []
                self.bold = False

            def add_picture(self, path, width=None):
                self.pictures.append((path, width))

        class DummyParagraph:
            def __init__(self):
                self.runs = []
                self.paragraph_format = type("Fmt", (), {"line_spacing": None, "first_line_indent": None})()
                self.alignment = None

            def add_run(self, text=""):
                run = DummyRun()
                run.text = text
                self.runs.append(run)
                return run

        class DummyDoc:
            def __init__(self):
                self.paragraphs = []

            def add_paragraph(self, *_args, **_kwargs):
                paragraph = DummyParagraph()
                self.paragraphs.append(paragraph)
                return paragraph

            def add_heading(self, *_args, **_kwargs):
                return self.add_paragraph()

        doc = DummyDoc()
        _append_markdown_content(doc, markdown_text, charts, insert_charts=True)

        picture_count = sum(len(run.pictures) for paragraph in doc.paragraphs for run in paragraph.runs)
        self.assertEqual(picture_count, 1)


if __name__ == "__main__":
    unittest.main()
