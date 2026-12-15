import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import address_search


def make_spec(key, label, summary, title="测试药店-企查查"):
    async def fetcher(_client, _query, limit=6):
        return [{"title": title, "link": f"https://example.com/{key}", "summary": summary}]

    return {"key": key, "label": label, "fetcher": fetcher}


class AddressSearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_skips_foreign_city_and_uses_next_engine(self):
        specs = [
            make_spec("baidu", "百度搜索", "地址：昆明市五华区人民路1号"),
            make_spec("360", "360搜索", "地址：云南省曲靖市麒麟区文化路1号"),
        ]
        with patch.object(address_search, "ENGINE_SPECS", specs):
            result = await address_search.search_address_with_engines(
                "测试药店（文化路店）", "曲靖", client=object(), use_ai=False
            )

        self.assertEqual(result["engine"], "360")
        self.assertEqual(result["address"], "云南省曲靖市麒麟区文化路1号")
        self.assertEqual([item["status"] for item in result["engines_tried"]], ["无地址", "命中"])

    async def test_brand_mismatch_is_rejected(self):
        specs = [make_spec("360", "360搜索", "地址：云南省曲靖市麒麟区文化路1号", title="其他药房")]
        with patch.object(address_search, "ENGINE_SPECS", specs):
            result = await address_search.search_address_with_engines(
                "测试药店（文化路店）", "曲靖", client=object(), use_ai=False
            )

        self.assertEqual(result["address"], "")
        self.assertEqual(result["confidence"], "待核实")

    async def test_cross_check_upgrades_confidence(self):
        specs = [
            make_spec("baidu", "百度搜索", "地址：曲靖市文化路283号临街商铺"),
            make_spec("360", "360搜索", "地址：曲靖市文化路283号临街商铺"),
        ]
        with patch.object(address_search, "ENGINE_SPECS", specs):
            result = await address_search.search_address_with_engines(
                "测试药店（分店）", "曲靖", client=object(), use_ai=False
            )

        self.assertEqual(result["confidence"], "高")
        self.assertIn("交叉核验", result["note"])
        self.assertEqual(len(result["engines_tried"]), 2)


    async def test_reject_company_profile_text_as_address(self):
        self.assertFalse(
            address_search.looks_like_address(
                "曲靖市麒麟区人民大药房河北商业街店是一家成立于2018年的公司"
            )
        )
        self.assertFalse(
            address_search.looks_like_address(
                "曲靖市富源县胜境大道与Y004交叉路口向北约200米(祥云花园)"
            )
        )

    async def test_street_level_locality_address_is_accepted(self):
        self.assertTrue(address_search.looks_like_address("曲靖市麒麟区官坡寺"))
        self.assertTrue(address_search.looks_like_address("曲靖市麒麟区官坡寺一带"))
        self.assertEqual(
            address_search.extract_address_from_text(
                "百姓仁大药房（官坡寺店）位于曲靖市麒麟区官坡寺，成立于2011年，经营范围：药品零售。"
            ),
            "曲靖市麒麟区官坡寺",
        )
        verification = address_search.verify_address_candidate(
            "曲靖市麒麟区官坡寺",
            "云南百姓仁药业有限公司官坡寺大药房：位于曲靖市麒麟区官坡寺，成立于2011年",
            "百姓仁大药房（官坡寺店）",
            "曲靖",
        )
        self.assertIsNotNone(verification)
        self.assertEqual(verification["confidence"], "中")
        self.assertTrue(verification["street_level"])

    async def test_ai_fallback_extracts_address_from_evidence(self):
        specs = [
            make_spec(
                "360",
                "360搜索",
                "本店为连锁门店，服务周边居民，欢迎进店咨询。",
                title="测试药店（官坡寺街店）-企业介绍",
            )
        ]

        async def fake_ai(_name, _city, _blocks, **_kwargs):
            return {
                "address": "云南省曲靖市麒麟区官坡寺街102号商铺",
                "source": "测试药店（官坡寺街店）-企业介绍",
                "source_url": "https://example.com/360",
                "confidence": "中",
                "engine": "360",
                "engine_label": "360搜索",
                "provider": "AI 抽取",
                "reason": "正文含完整地址",
            }

        with patch.object(address_search, "ENGINE_SPECS", specs), patch(
            "ai_address.ai_extract_address", side_effect=fake_ai
        ):
            result = await address_search.search_address_with_engines(
                "测试药店（官坡寺街店）", "曲靖", client=object()
            )

        self.assertEqual(result["address"], "云南省曲靖市麒麟区官坡寺街102号商铺")
        self.assertTrue(result["ai_used"])
        self.assertEqual(result["provider"], "AI 抽取")

    def test_province_region_helper_detects_province_names(self):
        self.assertEqual(address_search.normalize_province("云南省"), "云南")
        self.assertEqual(address_search.normalize_province("云南"), "云南")
        self.assertEqual(address_search.normalize_province("内蒙古自治区"), "内蒙古")
        self.assertEqual(address_search.normalize_province("曲靖"), "")

    async def test_province_region_accepts_same_province_city(self):
        specs = [make_spec("baidu", "百度搜索", "地址：昆明市五华区人民路1号")]
        with patch.object(address_search, "ENGINE_SPECS", specs):
            result = await address_search.search_address_with_engines(
                "测试药店（文化路店）", "云南", client=object(), use_ai=False
            )

        self.assertEqual(result["address"], "昆明市五华区人民路1号")

    async def test_province_region_rejects_other_province(self):
        specs = [make_spec("baidu", "百度搜索", "地址：贵州省贵阳市南明区中华路1号")]
        with patch.object(address_search, "ENGINE_SPECS", specs):
            result = await address_search.search_address_with_engines(
                "测试药店（文化路店）", "云南", client=object(), use_ai=False
            )

        self.assertEqual(result["address"], "")
        self.assertEqual(result["confidence"], "待核实")

    def test_brand_tokens_cover_company_name(self):
        tokens = address_search.brand_tokens("芒市德壹堂医药有限公司")
        self.assertEqual(tokens[0], "芒市德壹堂医药有限公司")
        self.assertIn("德壹堂", tokens)

    def test_company_name_snippet_is_verified(self):
        text = "芒市德壹堂医药有限公司地址位于云南省德宏州芒市遮安路1号"
        address = address_search.extract_address_from_text(text)
        self.assertEqual(address, "云南省德宏州芒市遮安路1号")
        verification = address_search.verify_address_candidate(
            address, text, "芒市德壹堂医药有限公司", "芒市"
        )
        self.assertIsNotNone(verification)

    def test_county_level_city_in_address_is_not_foreign(self):
        self.assertEqual(
            address_search._foreign_city("云南省德宏州芒市遮安路1号", "芒市"), ""
        )
        self.assertEqual(address_search._foreign_city("云南省德宏州芒市遮安路1号", "德宏"), "")

    def test_parse_baidu_mobile_results(self):
        html = (
            '<div class="c-result result-op">'
            '<a href="https://aiqicha.baidu.com/company/1">芒市德壹堂医药有限公司-企业信息</a>'
            '<div class="c-abstract">芒市德壹堂医药有限公司地址位于云南省德宏州芒市遮安路1号</div>'
            "</div>"
        )
        results = address_search._parse_baidu_mobile_results(html, 5)
        self.assertEqual(len(results), 1)
        self.assertIn("遮安路", results[0]["summary"])
        self.assertEqual(results[0]["source"], "百度搜索（手机版）")

    def test_baidu_security_page_is_detected(self):
        self.assertEqual(
            address_search._parse_baidu_mobile_results('<title>百度安全验证</title>', 5),
            [],
        )


if __name__ == "__main__":
    unittest.main()
