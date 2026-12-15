import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import deep_research
from deep_research import (
    CONTENT_OPEN,
    OUTPUT_END,
    VISUALS_OPEN,
    _extract_json_object,
    _filter_grounded_visuals,
    _normalize_plan,
    _parse_chapter_output,
    detect_chart_requirement,
    parse_time_anchor,
    stream_deep_research_document,
)


def _run(coro):
    return asyncio.run(coro)


class TimeAnchorTest(unittest.TestCase):
    def test_parses_two_digit_year_anchor(self):
        self.assertEqual(parse_time_anchor("该报告的时间节点为26年1月"), "2026年1月")

    def test_parses_full_year_anchor(self):
        self.assertEqual(parse_time_anchor("数据截止2025年12月"), "2025年12月")
        self.assertEqual(parse_time_anchor("截至2025年6月的数据"), "2025年6月")

    def test_returns_none_without_anchor(self):
        self.assertIsNone(parse_time_anchor("写一份市场分析报告"))
        self.assertIsNone(parse_time_anchor(""))


class ChartRequirementTest(unittest.TestCase):
    def test_detects_chart_request(self):
        self.assertTrue(detect_chart_requirement("根据内容数据生成相应的图表"))
        self.assertTrue(detect_chart_requirement("需要柱状图和饼图"))

    def test_respects_negation(self):
        self.assertFalse(detect_chart_requirement("不要图表，纯文字"))
        self.assertFalse(detect_chart_requirement("不需要图表的分析报告"))

    def test_plain_prompt_has_no_chart_requirement(self):
        self.assertFalse(detect_chart_requirement("写一份报告"))


class JsonExtractionTest(unittest.TestCase):
    def test_extracts_plain_object(self):
        self.assertEqual(_extract_json_object('{"a": 1}'), {"a": 1})

    def test_extracts_from_fence_and_preamble(self):
        self.assertEqual(_extract_json_object('思考：...\n```json\n{"a": 2}\n```'), {"a": 2})

    def test_repairs_truncated_object(self):
        parsed = _extract_json_object('{"title": "报告", "chapters": [{"heading": "甲"}, {"heading": "乙"}')
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["title"], "报告")

    def test_returns_none_for_non_json(self):
        self.assertIsNone(_extract_json_object("这不是 JSON"))


class ChapterOutputParseTest(unittest.TestCase):
    def test_parses_tagged_content_and_visuals(self):
        raw = (
            f"{CONTENT_OPEN}\n这是正文第一段。\n\n这是第二段。\n{VISUALS_OPEN}\n"
            '[{"type": "bar", "title": "销量", "labels": ["A", "B"], "values": [10, 20]}]\n'
            f"{OUTPUT_END}"
        )
        content, visuals = _parse_chapter_output(raw)
        self.assertIn("这是正文第一段", content)
        self.assertEqual(len(visuals), 1)
        self.assertEqual(visuals[0]["type"], "bar")

    def test_empty_visuals_array(self):
        raw = f"{CONTENT_OPEN}\n纯文字正文。\n{VISUALS_OPEN}\n[]\n{OUTPUT_END}"
        content, visuals = _parse_chapter_output(raw)
        self.assertEqual(content, "纯文字正文。")
        self.assertEqual(visuals, [])

    def test_fallback_plain_text_without_tags(self):
        content, visuals = _parse_chapter_output("没有标记的普通正文。")
        self.assertEqual(content, "没有标记的普通正文。")
        self.assertEqual(visuals, [])

    def test_json_only_output_yields_empty_content(self):
        content, _ = _parse_chapter_output('{"heading": "x", "content": "y"}')
        self.assertEqual(content, "")


class VisualGroundingTest(unittest.TestCase):
    def setUp(self):
        self.facts = [
            {"point": "2025年该县常住人口约18.5万人，医药市场规模约2.3亿元", "source": "统计局", "url": "http://a", "date": "2025"},
            {"point": "维生素D2软胶囊占全国市场份额约12%", "source": "行业报告", "url": "http://b", "date": "2025"},
        ]

    def test_keeps_grounded_visual_and_sets_section(self):
        visuals = [{"type": "pie", "title": "份额", "labels": ["D2", "其他"], "values": [12, 88]}]
        kept, dropped = _filter_grounded_visuals(visuals, self.facts, "第三章")
        self.assertEqual(dropped, 0)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["section"], "第三章")

    def test_drops_fabricated_visual(self):
        visuals = [{"type": "bar", "title": "编造", "labels": ["A", "B"], "values": [9999, 8888]}]
        kept, dropped = _filter_grounded_visuals(visuals, self.facts, "第一章")
        self.assertEqual(kept, [])
        self.assertEqual(dropped, 1)

    def test_drops_numbered_visual_without_facts(self):
        visuals = [{"type": "bar", "title": "无源", "labels": ["A"], "values": [10]}]
        kept, dropped = _filter_grounded_visuals(visuals, [], "第一章")
        self.assertEqual(kept, [])
        self.assertEqual(dropped, 1)


class PlanNormalizeTest(unittest.TestCase):
    def test_filters_invalid_chapters_and_caps_section_count(self):
        parsed = {
            "title": "测试报告",
            "summary": "摘要",
            "needs_web_research": True,
            "chapters": [
                {"heading": "第一章", "goal": "g", "queries": ["a", "b"]},
                {"heading": "", "goal": "无效"},
                {"heading": "第二章", "goal": "g2", "queries": "not-a-list"},
                {"heading": "第三章", "goal": "g3", "queries": []},
            ],
        }
        plan = _normalize_plan(parsed, fallback_title="兜底", target_words=30000, section_count=2)
        self.assertIsNotNone(plan)
        self.assertEqual(len(plan["chapters"]), 2)
        self.assertEqual(plan["chapters"][1]["queries"], [])

    def test_returns_none_for_invalid_input(self):
        self.assertIsNone(_normalize_plan("not a dict", fallback_title="t", target_words=1000, section_count=None))
        self.assertIsNone(_normalize_plan({"chapters": []}, fallback_title="t", target_words=1000, section_count=None))


def _make_fake_llm(plan_payload, facts_payload, chapter_content_len=1200):
    async def fake_llm(client, *, vllm_url, model_id, messages, max_tokens, reasoning_depth, temperature, top_p):
        system_text = str(messages[0].get("content", "")) if messages else ""
        user_text = str(messages[-1].get("content", "")) if messages else ""
        if "报告架构师" in system_text:
            return json.dumps(plan_payload, ensure_ascii=False)
        if "资料整理员" in system_text:
            return json.dumps(facts_payload, ensure_ascii=False)
        if "摘要" in user_text or "研究顾问" in system_text:
            return "这是报告摘要，概括了核心发现与结论。" * 5
        if "深化扩充" in user_text:
            return "深化后的完整正文。" * 400
        # 章节写作
        content = "本章基于真实检索数据展开论述，据统计局数据，市场规模约2.3亿元。" * (chapter_content_len // 30)
        visuals = [{"type": "bar", "title": "规模", "labels": ["2024", "2025"], "values": [2.1, 2.3], "source": "统计局"}]
        return f"{CONTENT_OPEN}\n{content}\n{VISUALS_OPEN}\n{json.dumps(visuals, ensure_ascii=False)}\n{OUTPUT_END}"

    return fake_llm


class PipelineIntegrationTest(unittest.TestCase):
    def setUp(self):
        self._original_llm = deep_research._llm_call
        self._original_collect = deep_research.collect_research_results

    def tearDown(self):
        deep_research._llm_call = self._original_llm
        deep_research.collect_research_results = self._original_collect

    def _patch(self, plan_payload, facts_payload, chapter_content_len=1200):
        deep_research._llm_call = _make_fake_llm(plan_payload, facts_payload, chapter_content_len)

        async def fake_collect(queries, **kwargs):
            return {
                "results": [
                    {"title": "统计公报", "link": "http://a", "source": "统计局", "summary": "s", "excerpt": "e", "published_at": ""}
                ],
                "used_providers": ["360搜索"],
                "errors": [],
                "queries_tried": len(queries),
            }

        deep_research.collect_research_results = fake_collect

    def test_full_pipeline_contract(self):
        plan_payload = {
            "title": "维生素D2软胶囊市场调研报告",
            "summary": "规划摘要",
            "needs_web_research": True,
            "chapters": [
                {"heading": "区域经济概况", "goal": "g1", "queries": ["马边县 人口 经济"]},
                {"heading": "市场规模分析", "goal": "g2", "queries": ["维生素D2软胶囊 市场规模"]},
            ],
        }
        facts_payload = {
            "facts": [
                {"point": "2025年市场规模约2.3亿元", "source": "统计局", "url": "http://a", "date": "2025"},
                {"point": "2024年市场规模约2.1亿元", "source": "统计局", "url": "http://a", "date": "2024"},
            ],
            "notes": ["市场处于成长期"],
        }
        self._patch(plan_payload, facts_payload, chapter_content_len=1500)

        async def collect():
            chunks = []
            async for chunk in stream_deep_research_document(
                "帮我写一份维生素D2软胶囊市场调研报告，要求图表",
                vllm_url="http://x",
                model_id="m",
                target_word_count=2000,
                section_count=2,
            ):
                chunks.append(chunk)
            return "".join(chunks)

        output = _run(collect())

        # 进度事件存在
        self.assertIn("[[STATUS]]", output)
        self.assertIn("plan_done", output)
        self.assertIn("writing", output)
        # 最终输出契约：final 标记 + 完整 JSON
        self.assertIn("[[STREAM]]", output)
        final_text = output[output.rfind("[[STREAM]]"):]
        final_text = final_text[final_text.find("\n") + 1:]
        document = json.loads(final_text)
        self.assertEqual(document["title"], "维生素D2软胶囊市场调研报告")
        self.assertEqual(len(document["sections"]), 2)
        self.assertTrue(document["summary"])
        self.assertEqual(len(document["visuals"]), 2)
        for visual in document["visuals"]:
            self.assertIn("section", visual)
        self.assertEqual(len(document["data_sources"]), 1)
        # 字数：两章各约 1500+ 字 + 摘要，达到 2000 目标
        total = len(document["summary"]) + sum(len(s["content"]) for s in document["sections"])
        self.assertGreaterEqual(total, 2000)

    def test_pipeline_skips_research_when_not_needed(self):
        plan_payload = {
            "title": "诗歌集",
            "summary": "s",
            "needs_web_research": False,
            "chapters": [{"heading": "春", "goal": "g", "queries": []}],
        }
        self._patch(plan_payload, {"facts": [], "notes": []})

        calls = {"collect": 0}

        async def counting_collect(queries, **kwargs):
            calls["collect"] += 1
            return {"results": [], "used_providers": [], "errors": [], "queries_tried": 0}

        deep_research.collect_research_results = counting_collect

        async def collect():
            chunks = []
            async for chunk in stream_deep_research_document(
                "写一首关于春天的诗",
                vllm_url="http://x",
                model_id="m",
                target_word_count=None,
                section_count=1,
            ):
                chunks.append(chunk)
            return "".join(chunks)

        output = _run(collect())
        self.assertEqual(calls["collect"], 0)
        self.assertIn("[[STREAM]]", output)

    def test_pipeline_fails_cleanly_when_plan_invalid(self):
        async def bad_llm(client, **kwargs):
            return "完全不是 JSON 的输出"

        deep_research._llm_call = bad_llm

        async def collect():
            chunks = []
            async for chunk in stream_deep_research_document(
                "测试", vllm_url="http://x", model_id="m"
            ):
                chunks.append(chunk)
            return "".join(chunks)

        output = _run(collect())
        self.assertIn("[ERROR]", output)


class ChatDeepReportDetectionTest(unittest.TestCase):
    def _service(self):
        from smart_chat.service import SmartChatService

        return SmartChatService.__new__(SmartChatService)

    def test_long_report_with_word_count_and_word_export(self):
        service = self._service()
        self.assertTrue(
            service._is_deep_report_request("帮我写一份维生素D2软胶囊的市场调研报告，3万字以上，导出为word", "word")
        )

    def test_market_report_with_data_requirement(self):
        service = self._service()
        self.assertTrue(
            service._is_deep_report_request("写一份市场调研报告，需要结合真实的互联网数据，导出word", "word")
        )

    def test_plain_chat_export_not_hijacked(self):
        service = self._service()
        self.assertFalse(service._is_deep_report_request("把刚才的对话整理成word发我", "word"))
        self.assertFalse(service._is_deep_report_request("总结成excel表格", "excel"))
        self.assertFalse(service._is_deep_report_request("今天天气怎么样", "word"))
        self.assertFalse(service._is_deep_report_request("写一份市场调研报告", None))


if __name__ == "__main__":
    unittest.main()
