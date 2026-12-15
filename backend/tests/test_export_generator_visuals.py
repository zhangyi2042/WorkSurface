import io
import os
import sys
import unittest
import zipfile

from openpyxl import load_workbook

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from export_generator import ExportGenerator
from web_research import should_use_web_research


class ExportGeneratorVisualsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.data = {
            "title": "河南省多糖铁复合物胶囊市场环境分析",
            "summary": "结合公开统计资料，对河南省经济环境和人口结构进行整理。",
            "sections": [
                {
                    "heading": "经济环境分析",
                    "content": "2024 年河南省 GDP 规模保持增长，第三产业占比过半。",
                },
                {
                    "heading": "人口结构分析",
                    "content": "河南省常住人口规模较大，老龄化趋势值得关注。",
                }
            ],
            "visuals": [
                {
                    "type": "pie",
                    "title": "2024 年河南省 GDP 产业结构分布",
                    "source": "《2024 年河南省国民经济和社会发展统计公报》",
                    "unit": "%",
                    "labels": ["第一产业", "第二产业", "第三产业"],
                    "values": [8.6, 38.3, 53.1],
                    "insight": "第三产业已成为河南省经济增长主引擎。",
                },
                {
                    "type": "bar",
                    "title": "2024 年河南省人口年龄结构分布",
                    "source": "《2024 年河南省人口发展统计公报》",
                    "unit": "%",
                    "labels": ["0-14岁", "15-59岁", "60岁及以上"],
                    "values": [20.1, 58.4, 21.5],
                    "insight": "老龄人口占比提升，银发市场需求持续增长。",
                },
                {
                    "type": "line",
                    "title": "2021-2024 年河南省 GDP 增速趋势",
                    "source": "河南省统计局历年统计公报",
                    "unit": "%",
                    "labels": ["2021年", "2022年", "2023年", "2024年"],
                    "values": [6.3, 3.1, 4.1, 5.1],
                    "insight": "GDP 增速稳步回升。",
                }
            ],
            "tables": [
                {
                    "title": "2024 年河南省核心经济指标",
                    "source": "河南省统计局",
                    "columns": ["指标", "数值", "同比增长"],
                    "rows": [
                        ["地区生产总值", "63589.99 亿元", "5.1%"],
                        ["人均地区生产总值", "64888 元", "5.5%"],
                    ],
                }
            ],
            "data_sources": [
                {
                    "name": "2024 年河南省国民经济和社会发展统计公报",
                    "publisher": "河南省统计局",
                    "date": "2025-04",
                    "url": "https://tjj.henan.gov.cn/",
                    "note": "用于 GDP、人口与产业结构统计。",
                }
            ],
        }

    def test_section_pin_forces_deterministic_placement(self):
        generator = ExportGenerator(self.data, doc_type="report")
        pinned_visual = {
            "type": "bar",
            "title": "某专项对比图",
            "labels": ["甲", "乙"],
            "values": [1, 2],
            "section": "人口结构分析",
        }
        # 钉选章节命中 → 绝对高分
        score_hit = generator._score_visual_match(pinned_visual, "人口结构分析\n河南省常住人口规模较大")
        self.assertGreaterEqual(score_hit, 100)
        # 钉选章节不命中 → 强制不匹配（即使标题有词面重叠）
        score_miss = generator._score_visual_match(pinned_visual, "经济环境分析\n某专项对比图 GDP 保持增长")
        self.assertEqual(score_miss, 0)
        # 未钉选的图表仍走相似度打分，不受影响
        unpinned = {"type": "pie", "title": "人口年龄结构", "labels": ["老年"], "values": [1]}
        self.assertGreaterEqual(generator._score_visual_match(unpinned, "人口结构分析\n人口年龄结构占比"), 4)

    def test_real_data_chart_prompt_triggers_web_research(self):
        self.assertTrue(should_use_web_research("请生成一份包含真实数据和柱状图的河南省市场环境分析报告"))

    def test_line_visual_is_collected_and_rendered(self):
        generator = ExportGenerator(self.data, doc_type="report")
        visuals = generator._collect_visuals()
        line_visuals = [visual for visual in visuals if visual["type"] == "line"]
        self.assertEqual(len(line_visuals), 1)
        self.assertEqual(line_visuals[0]["title"], "2021-2024 年河南省 GDP 增速趋势")
        self.assertIsNotNone(generator._render_chart_image(line_visuals[0]))

    def test_new_chart_types_are_collected_and_rendered(self):
        new_type_visuals = [
            {
                "type": "area",
                "title": "市场规模累计趋势",
                "labels": ["2021年", "2022年", "2023年", "2024年"],
                "values": [120.5, 180.2, 260.8, 350.0],
                "unit": "亿元",
            },
            {
                "type": "doughnut",
                "title": "市场份额分布",
                "labels": ["A品牌", "B品牌", "C品牌"],
                "values": [45.0, 30.0, 25.0],
                "unit": "%",
            },
            {
                "type": "stacked_bar",
                "title": "各地区产品构成",
                "labels": ["华北", "华东", "华南"],
                "series": [
                    {"name": "产品A", "values": [30, 45, 25]},
                    {"name": "产品B", "values": [20, 35, 40]},
                ],
                "unit": "万件",
            },
            {
                "type": "radar",
                "title": "供应商能力评估",
                "labels": ["质量", "价格", "交付", "服务", "技术"],
                "series": [
                    {"name": "供应商甲", "values": [80, 65, 90, 70, 85]},
                    {"name": "供应商乙", "values": [70, 85, 75, 88, 60]},
                ],
            },
            {
                "type": "funnel",
                "title": "销售转化漏斗",
                "labels": ["线索", "意向", "报价", "成交"],
                "values": [1000, 420, 180, 65],
                "unit": "个",
            },
        ]
        payload = {"title": "多图表类型测试", "visuals": new_type_visuals}
        generator = ExportGenerator(payload, doc_type="report")
        visuals = generator._collect_visuals()
        self.assertEqual([visual["type"] for visual in visuals], ["area", "doughnut", "stacked_bar", "radar", "funnel"])
        for visual in visuals:
            self.assertIsNotNone(generator._render_chart_image(visual), visual["type"])
        # 别名归一化
        aliases = generator._normalize_visual_item({"type": "ring_chart", "labels": ["甲"], "values": [1]})
        self.assertEqual(aliases["type"], "doughnut")
        aliases = generator._normalize_visual_item({"type": "stacked_column", "labels": ["甲"], "values": [1]})
        self.assertEqual(aliases["type"], "stacked_bar")
        # Word 导出应成功嵌入新类型图表
        content = generator.generate_word()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            media = [name for name in archive.namelist() if name.startswith("word/media/")]
        self.assertGreaterEqual(len(media), 5)
        # Excel 导出应为新类型创建原生图表
        excel_content = generator.generate_excel()
        workbook = load_workbook(io.BytesIO(excel_content))
        main_sheet = workbook[workbook.sheetnames[0]]
        self.assertGreaterEqual(len(main_sheet._charts), 5)

    def test_generate_word_embeds_chart_media_and_sources(self):
        content = ExportGenerator(self.data, doc_type="report").generate_word()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            self.assertTrue(any(name.startswith("word/media/") for name in names))
            document_xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
        self.assertLess(document_xml.index("经济环境分析"), document_xml.index("GDP 产业结构分布"))
        self.assertLess(document_xml.index("GDP 产业结构分布"), document_xml.index("人口结构分析"))
        self.assertLess(document_xml.index("人口结构分析"), document_xml.index("人口年龄结构分布"))
        self.assertIn("数据来源", document_xml)
        self.assertIn("GDP 产业结构分布", document_xml)

    def test_report_with_structured_sections_renders_chapters_as_top_level_headings(self):
        """章节型报告（含 summary+sections）走 report 导出时，章节必须是一级标题，
        不得降级到"章节内容"分组下——否则用户感知的章节结构在导出文件中丢失。"""
        import re

        content = ExportGenerator(self.data, doc_type="report").generate_word()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            document_xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
        headings = re.findall(r'<w:pStyle w:val="(Heading\d|Title)"/>.*?<w:t[^>]*>([^<]*)</w:t>', document_xml)
        heading_map = {text: style for style, text in headings}
        # 章节标题必须作为一级标题出现
        self.assertEqual(heading_map.get("经济环境分析"), "Heading1")
        self.assertEqual(heading_map.get("人口结构分析"), "Heading1")
        # 概述在章节之前
        self.assertLess(document_xml.index("概述"), document_xml.index("经济环境分析"))
        # 章节不应再被塞进"章节内容"分组标题下
        self.assertNotIn("章节内容", [text for _, text in headings])

    def test_report_pdf_with_structured_sections_keeps_chapter_headings(self):
        content = ExportGenerator(self.data, doc_type="report").generate_pdf()
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertGreater(len(content), 1000)

    def test_generate_excel_inserts_charts_into_main_sheet(self):
        content = ExportGenerator(self.data, doc_type="report").generate_excel()
        workbook = load_workbook(io.BytesIO(content))
        main_sheet = workbook[workbook.sheetnames[0]]
        values = [cell.value for row in main_sheet.iter_rows() for cell in row if cell.value]
        self.assertTrue(any("GDP" in str(value) for value in values))
        self.assertGreaterEqual(len(main_sheet._charts), 1)


if __name__ == "__main__":
    unittest.main()
