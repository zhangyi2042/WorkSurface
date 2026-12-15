import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from document import (
    _auto_expand_document_sections,
    _close_truncated_json,
    _document_text_char_count,
    _extract_first_json_object,
    _extract_requested_word_count,
    _json_loads_lenient,
)


class JsonRepairTests(unittest.TestCase):
    def test_lenient_parse_removes_trailing_commas(self):
        broken = '{"title": "报告", "sections": [{"heading": "甲", "content": "内容",},],}'
        parsed = _json_loads_lenient(broken)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["sections"][0]["heading"], "甲")

    def test_lenient_parse_keeps_commas_inside_strings(self):
        valid = '{"title": "报告, 附注", "sections": [{"heading": "甲", "content": "列表: 1, 2, 3,"}]}'
        parsed = _json_loads_lenient(valid)
        self.assertEqual(parsed["title"], "报告, 附注")
        self.assertEqual(parsed["sections"][0]["content"], "列表: 1, 2, 3,")

    def test_lenient_parse_repairs_missing_closers(self):
        # 复现线上 dump 的真实错误：嵌套 rows 数组漏写 ]
        broken = (
            '{"title": "报告", "sections": [{"heading": "甲", "content": "内容"}], '
            '"visuals": ['
            '{"type": "stacked_bar", "title": "对比", "labels": ["A", "B"], '
            '"columns": ["c1", "c2"], "rows": [[1, 2], [3, 4], [5, 6]'
            '}, '
            '{"type": "pie", "title": "占比", "labels": ["X", "Y"], "values": [60, 40]}'
            ']}'
        )
        parsed = _json_loads_lenient(broken)
        self.assertIsNotNone(parsed)
        self.assertEqual(len(parsed["visuals"]), 2)
        self.assertEqual(parsed["visuals"][0]["rows"], [[1, 2], [3, 4], [5, 6]])

    def test_lenient_parse_escapes_literal_newlines_in_strings(self):
        # 模型把真实换行写进 JSON 字符串（非法 JSON）
        broken = '{\n  "title": "报告",\n  "sections": [\n    {"heading": "第一章", "content": "第一行\n第二行\n\n第三行"}\n  ]\n}'
        parsed = _json_loads_lenient(broken)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["title"], "报告")
        self.assertIn("第一行", parsed["sections"][0]["content"])

    def test_lenient_parse_keeps_valid_json_untouched(self):
        valid = json.dumps({"title": "报告", "sections": [{"heading": "甲", "content": "内容\n\n分段"}]}, ensure_ascii=False)
        parsed = _json_loads_lenient(valid)
        self.assertEqual(parsed["sections"][0]["content"], "内容\n\n分段")

    def test_close_truncated_json_salvages_complete_sections(self):
        truncated = '{"title": "报告", "sections": [{"heading": "第一章", "content": "完整"}, {"heading": "第二章", "content": "写到一半被截断'
        closed = _close_truncated_json(truncated)
        self.assertIsNotNone(closed)
        parsed = _json_loads_lenient(closed)
        self.assertIsNotNone(parsed)
        self.assertEqual(len(parsed["sections"]), 1)
        self.assertEqual(parsed["sections"][0]["heading"], "第一章")

    def test_extract_json_from_truncated_stream_output(self):
        raw = '思考过程：用户要一份报告。\n{"title": "报告", "summary": "摘要", "sections": [{"heading": "第一章", "content": "完整内容"}, {"heading": "第二章", "content": "截断中'
        parsed = _extract_first_json_object(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["title"], "报告")
        self.assertEqual(len(parsed["sections"]), 1)

    def test_extract_returns_none_for_unsalvageable_text(self):
        self.assertIsNone(_extract_first_json_object("这不是 JSON"))
        self.assertIsNone(_extract_first_json_object('{"sections": [{"heading": "只有半截"'))


class _FakeClient:
    async def post(self, *args, **kwargs):
        raise NotImplementedError


def _run(coro):
    return asyncio.run(coro)


def _expand(document_text, target, fake_call, max_rounds=12, section_limit=None):
    return _run(
        _auto_expand_document_sections(
            _FakeClient(),
            vllm_url="http://x",
            model_id="m",
            document_text=document_text,
            target_word_count=target,
            reasoning_depth=None,
            temperature=0.7,
            top_p=0.95,
            max_rounds=max_rounds,
            section_limit=section_limit,
        )
    )


class RequestedSectionCountTest(unittest.TestCase):
    def test_parse_various_section_count_formats(self):
        from document import _extract_requested_section_count

        cases = {
            "只生成10个章节": 10,
            "全文共十章": 10,
            "分成8章来写": 8,
            "总共十二个章节": 12,
            "大概6章即可": 6,
        }
        for text, expected in cases.items():
            self.assertEqual(_extract_requested_section_count(text), expected, text)

    def test_ignores_chapter_references_and_no_requirement(self):
        from document import _extract_requested_section_count

        self.assertIsNone(_extract_requested_section_count("在第3章补充案例分析"))
        self.assertIsNone(_extract_requested_section_count("写一份市场分析报告"))
        self.assertIsNone(_extract_requested_section_count(""))
        self.assertIsNone(_extract_requested_section_count("总共99章"))  # 超出上限


class RequestedWordCountTest(unittest.TestCase):
    def test_parse_various_word_count_formats(self):
        cases = {
            "帮我写一份两万字的市场分析报告": 20000,
            "生成一份2万字的调研报告": 20000,
            "写一份20000字的文档": 20000,
            "约1.5万字左右": 15000,
            "五千字总结": 5000,
            "三千字读后感": 3000,
            "十万字长篇小说": 100000,
            "800字简介": 800,
        }
        for text, expected in cases.items():
            self.assertEqual(_extract_requested_word_count(text), expected, text)

    def test_returns_none_without_word_count(self):
        self.assertIsNone(_extract_requested_word_count("写一份会议纪要"))
        self.assertIsNone(_extract_requested_word_count(""))


class AutoExpandDocumentTest(unittest.TestCase):
    def setUp(self):
        import document

        self._module = document
        self._original = document._request_chat_completion_once
        self.first_pass = json.dumps(
            {"title": "测试报告", "sections": [{"heading": "第一章", "content": "字" * 1000}]},
            ensure_ascii=False,
        )

    def tearDown(self):
        self._module._request_chat_completion_once = self._original

    def test_appends_sections_until_target_reached(self):
        rounds = {"n": 0}

        async def fake_call(client, **kwargs):
            rounds["n"] += 1
            return json.dumps(
                {"sections": [{"heading": f"新章节{rounds['n']}", "content": "内容" * 2000}]},
                ensure_ascii=False,
            )

        self._module._request_chat_completion_once = fake_call
        result = _expand(self.first_pass, 5000, fake_call)
        data = json.loads(result)
        self.assertGreaterEqual(_document_text_char_count(data), 5000)
        self.assertEqual(rounds["n"], 1)
        self.assertEqual(len(data["sections"]), 2)

    def test_switches_to_deepen_mode_when_append_stalls(self):
        deepen_seen = []

        async def fake_call(client, **kwargs):
            prompt = kwargs["messages"][-1]["content"]
            deepen_seen.append("深度扩写" in prompt)
            if "深度扩写" in prompt:
                return json.dumps(
                    {"sections": [{"heading": "第一章", "content": "深化后的完整正文" * 800}]},
                    ensure_ascii=False,
                )
            return json.dumps({"sections": [{"heading": "第一章", "content": "重复内容"}]}, ensure_ascii=False)

        self._module._request_chat_completion_once = fake_call
        result = _expand(self.first_pass, 5000, fake_call)
        data = json.loads(result)
        self.assertGreaterEqual(_document_text_char_count(data), 5000)
        self.assertTrue(any(deepen_seen))
        self.assertEqual(len(data["sections"]), 1)

    def test_retries_failed_rounds_and_returns_safely(self):
        rounds = {"n": 0}

        async def fake_call(client, **kwargs):
            rounds["n"] += 1
            raise RuntimeError("boom")

        self._module._request_chat_completion_once = fake_call
        result = _expand(self.first_pass, 50000, fake_call)
        self.assertEqual(rounds["n"], 3)
        self.assertEqual(json.loads(result)["sections"][0]["heading"], "第一章")

    def test_skips_when_target_already_met(self):
        rounds = {"n": 0}

        async def fake_call(client, **kwargs):
            rounds["n"] += 1
            return "{}"

        self._module._request_chat_completion_once = fake_call
        long_doc = json.dumps(
            {"title": "t", "sections": [{"heading": "h", "content": "字" * 12000}]},
            ensure_ascii=False,
        )
        result = _expand(long_doc, 10000, fake_call)
        self.assertEqual(rounds["n"], 0)
        self.assertEqual(result, long_doc)

    def test_returns_original_for_non_json_input(self):
        self.assertEqual(_expand("not json", 30000, None), "not json")

    def test_unparseable_continuation_never_crashes(self):
        # 回归：续写响应无法解析时必须安全返回已有内容，不得抛 AttributeError
        async def fake_call(client, **kwargs):
            return "这不是 JSON，无法解析"

        first_pass = json.dumps(
            {"title": "测试报告", "sections": [{"heading": "第一章", "content": "字" * 1000}]},
            ensure_ascii=False,
        )
        result = _expand(first_pass, 30000, fake_call)
        data = json.loads(result)
        self.assertEqual(data["title"], "测试报告")
        self.assertEqual(len(data["sections"]), 1)

    def test_section_limit_blocks_new_sections_and_deepens(self):
        # 首轮已有 2 章、用户限定 2 章：续写只能深化，不得新增
        first_pass = json.dumps(
            {
                "title": "限定章节",
                "sections": [
                    {"heading": "第一章", "content": "字" * 500},
                    {"heading": "第二章", "content": "字" * 500},
                ],
            },
            ensure_ascii=False,
        )

        async def fake_call(client, **kwargs):
            prompt = kwargs["messages"][-1]["content"]
            # 已达章节上限时必须走深化模式
            if "深度扩写" in prompt:
                return json.dumps(
                    {"sections": [{"heading": "第二章", "content": "深化正文" * 2000}]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"sections": [{"heading": "第三章", "content": "新章节" * 2000}]},
                ensure_ascii=False,
            )

        self._module._request_chat_completion_once = fake_call
        result = _expand(first_pass, 9000, fake_call, section_limit=2)
        data = json.loads(result)
        headings = [s["heading"] for s in data["sections"]]
        self.assertEqual(headings, ["第一章", "第二章"])
        self.assertIn("深化正文", data["sections"][1]["content"])

    def test_section_limit_caps_partial_appends(self):
        # 限定 3 章、首轮 2 章：模型一批返回 3 个新章节，只能收 1 个
        first_pass = json.dumps(
            {
                "title": "部分追加",
                "sections": [
                    {"heading": "第一章", "content": "字" * 500},
                    {"heading": "第二章", "content": "字" * 500},
                ],
            },
            ensure_ascii=False,
        )
        rounds = {"n": 0}

        async def fake_call(client, **kwargs):
            rounds["n"] += 1
            prompt = kwargs["messages"][-1]["content"]
            if "深度扩写" in prompt:
                return json.dumps(
                    {"sections": [{"heading": "第三章", "content": "深化正文" * 3000}]},
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "sections": [
                        {"heading": "第三章", "content": "内容" * 500},
                        {"heading": "第四章", "content": "内容" * 500},
                        {"heading": "第五章", "content": "内容" * 500},
                    ]
                },
                ensure_ascii=False,
            )

        self._module._request_chat_completion_once = fake_call
        result = _expand(first_pass, 9000, fake_call, section_limit=3)
        data = json.loads(result)
        headings = [s["heading"] for s in data["sections"]]
        self.assertEqual(len(headings), 3)
        self.assertNotIn("第四章", headings)

    def test_merges_visuals_from_continuation_batches(self):
        async def fake_call(client, **kwargs):
            return json.dumps(
                {
                    "sections": [{"heading": "新章节", "content": "内容" * 2000}],
                    "visuals": [
                        {"type": "bar", "title": "销量对比", "labels": ["A", "B"], "values": [1, 2]},
                        {"type": "pie", "title": "已有图表", "labels": ["X"], "values": [1]},
                    ],
                },
                ensure_ascii=False,
            )

        self._module._request_chat_completion_once = fake_call
        first_pass = json.dumps(
            {
                "title": "测试报告",
                "sections": [{"heading": "第一章", "content": "字" * 1000}],
                "visuals": [{"type": "pie", "title": "已有图表", "labels": ["X"], "values": [1]}],
            },
            ensure_ascii=False,
        )
        result = _expand(first_pass, 5000, fake_call)
        data = json.loads(result)
        titles = [item["title"] for item in data["visuals"]]
        self.assertEqual(titles, ["已有图表", "销量对比"])


if __name__ == "__main__":
    unittest.main()
