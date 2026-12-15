import asyncio
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from openpyxl import Workbook, load_workbook


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import photo_roster


class PhotoRosterTest(unittest.TestCase):
    def test_normalize_photo_name(self):
        self.assertEqual(photo_roster.normalize_photo_name("一心堂（东江巷2店） (2)"), "一心堂（东江巷2店）")
        self.assertEqual(photo_roster.normalize_photo_name("健之佳1（官坡寺街店）"), "健之佳（官坡寺街店）")
        self.assertEqual(photo_roster.normalize_photo_name("百福康大药房（南宁北路15店"), "百福康大药房（南宁北路15店）")

    def test_trailing_photo_index_is_not_store_name(self):
        self.assertEqual(
            photo_roster.normalize_photo_name("药一点健康药房(大都会)1"),
            "药一点健康药房(大都会)",
        )
        self.assertEqual(
            photo_roster.normalize_photo_name("王声英大药房(中医院店)2"),
            "王声英大药房(中医院店)",
        )
        self.assertEqual(
            photo_roster.normalize_photo_name("一心堂(中医院店) 12"),
            "一心堂(中医院店)",
        )
        # 括号内的序号属于分店名，不能删
        self.assertEqual(
            photo_roster.normalize_photo_name("一心堂(东江巷2店)"), "一心堂(东江巷2店)"
        )

    def test_same_store_photos_share_resolved_address(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for name in ("药一点健康药房(大都会)1.jpg", "药一点健康药房(大都会)2.jpg"):
                (root / name).write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "云南省昭通市昭阳区大都会广场",
                    "source": "测试来源",
                    "source_url": "https://example.com",
                    "confidence": "中",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve) as resolve_mock, patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="昭通",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            self.assertEqual(resolve_mock.call_count, 1)
            self.assertEqual(result["store_count"], 1)
            self.assertEqual([row["name"] for row in result["rows"]], ["药一点健康药房(大都会)"] * 2)
            self.assertEqual(
                {row["file_name"] for row in result["rows"]},
                {"药一点健康药房(大都会)1", "药一点健康药房(大都会)2"},
            )
            self.assertEqual(
                {row["address"] for row in result["rows"]}, {"云南省昭通市昭阳区大都会广场"}
            )

    def test_missing_address_is_filled_from_same_store_variant(self):
        address_map = {
            "王声英大药房（中医院店）": {"address": "", "confidence": "待核实", "note": ""},
            "王声英大药房(中医院店)": {
                "address": "云南省曲靖市麒麟区建设路110号",
                "confidence": "中",
                "engine": "amap",
                "source": "高德地图 POI",
                "source_url": "",
                "provider": "高德地图",
            },
        }
        photo_roster._fill_missing_addresses(address_map)
        filled = address_map["王声英大药房（中医院店）"]
        self.assertEqual(filled["address"], "云南省曲靖市麒麟区建设路110号")
        self.assertEqual(filled["engine"], "amap")
        self.assertEqual(filled["confidence"], "中")
        self.assertIn("共用已核实地址", filled["note"])

    def test_recognize_groups_photos_and_marks_unresolved(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for name in ("甲药店.jpg", "甲药店 (2).jpg", "乙药店.jpg"):
                (root / name).write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                if name == "甲药店":
                    return {
                        "address": "云南省曲靖市麒麟区测试路1号",
                        "source": "测试来源",
                        "source_url": "https://example.com",
                        "confidence": "高",
                        "provider": "amap",
                    }
                return {"address": "", "source": "", "source_url": "", "confidence": "待核实", "provider": ""}

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="曲靖",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            self.assertEqual(result["photo_count"], 3)
            self.assertEqual(result["store_count"], 2)
            self.assertEqual(result["unresolved_count"], 1)
            self.assertEqual(result["unresolved"], ["乙药店"])

            rows = {row["file_name"]: row for row in result["rows"]}
            self.assertEqual(rows["甲药店"]["address"], "云南省曲靖市麒麟区测试路1号")
            self.assertEqual(rows["甲药店 (2)"]["address"], "云南省曲靖市麒麟区测试路1号")
            self.assertEqual(rows["乙药店"]["address"], "")

            for row in result["rows"]:
                assigned = datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S")
                self.assertGreaterEqual(assigned, datetime(2026, 11, 1, 9, 0))
                self.assertLessEqual(assigned, datetime(2026, 12, 11, 18, 0))

    def test_score_candidate_rejects_wrong_branch(self):
        score = photo_roster._score_candidate(
            "一心堂（南宁北路店）",
            "一心堂(麒麟北路店)",
            "一心堂(麒麟北路店)云南省曲靖市麒麟区麒麟北路188号",
        )
        self.assertEqual(score, 0)
        wrong_direction = photo_roster._score_candidate(
            "一心堂（南宁北路店）",
            "一心堂大健康药店(曲靖南宁西路店)",
            "一心堂大健康药店(曲靖南宁西路店)云南省曲靖市麒麟区南宁西路368号",
        )
        self.assertEqual(wrong_direction, 0)
        good = photo_roster._score_candidate(
            "一心堂（南宁北路店）",
            "一心堂(曲靖南宁北路店)",
            "一心堂(曲靖南宁北路店)云南省曲靖市麒麟区南宁北路236号",
        )
        self.assertGreaterEqual(good, 8)

    def test_score_candidate_allows_homophone_branch(self):
        score = photo_roster._score_candidate(
            "健之佳（水电家园店）",
            "健之佳健康药房(水电佳园小区店)",
            "健之佳健康药房(水电佳园小区店)曲靖市麒麟区官坡寺街水电佳园小区",
        )
        self.assertGreaterEqual(score, 4)

    def test_baidu_suggestion_keyword_hit(self):
        best = photo_roster._baidu_suggest_best(
            [
                {
                    "name": "太华堂大药房(闽南建材城店)",
                    "address": "曲靖市-麒麟区-珠街路闽南建材城二区",
                }
            ],
            "太华堂大药房（闽南店）",
            "曲靖",
        )
        self.assertIsNotNone(best)
        self.assertEqual(best["address"], "曲靖市麒麟区珠街路闽南建材城二区")

    def test_score_candidate_allows_business_registration_name(self):
        score = photo_roster._score_candidate(
            "百姓仁大药房（官坡寺店）",
            "云南百姓仁药业有限公司官坡寺大药房",
            "云南百姓仁药业有限公司官坡寺大药房曲靖市麒麟区官坡寺",
        )
        self.assertGreaterEqual(score, 6)

    def test_street_level_address_is_kept_and_marked_pending(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "百姓仁大药房（官坡寺店）.jpg").write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "曲靖市麒麟区官坡寺一带",
                    "source": "百度地图联想：云南百姓仁药业有限公司官坡寺大药房",
                    "source_url": "https://map.baidu.com/search/百姓仁",
                    "confidence": "中",
                    "provider": "百度地图",
                    "engine": "baidu_map",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="曲靖",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            row = result["rows"][0]
            self.assertEqual(row["address"], "曲靖市麒麟区官坡寺")
            self.assertEqual(row["confidence"], "待核实")
            self.assertIn("缺少门牌号", row["note"])
            self.assertEqual(result["unresolved_count"], 0)

    def test_locality_keywords_from_branch(self):
        self.assertEqual(photo_roster._locality_keywords("百姓仁大药房（官坡寺店）"), ["官坡寺"])
        self.assertIn("东江巷", photo_roster._locality_keywords("一心堂（东江巷2店）"))
        self.assertEqual(photo_roster._locality_keywords("甲药店"), [])

    def test_pick_locality_prefers_exact_place_name(self):
        items = [
            {
                "name": "官坡寺街-道路",
                "tag": "道路",
                "classified_poi_tag": "道路",
                "province": "云南省",
                "city": "曲靖市",
                "district": "麒麟区",
            },
            {
                "name": "官坡寺",
                "tag": "商圈",
                "classified_poi_tag": "行政地标;商圈",
                "province": "云南省",
                "city": "曲靖市",
                "district": "麒麟区",
            },
            {
                "name": "官坡寺(市五院)-公交车站",
                "tag": "交通设施;公交车站",
                "classified_poi_tag": "交通设施;公交车站",
                "province": "云南省",
                "city": "曲靖市",
                "district": "麒麟区",
            },
            {
                "name": "交通银行(曲靖官坡寺支行)",
                "tag": "银行营业厅",
                "classified_poi_tag": "金融;银行",
                "province": "云南省",
                "city": "曲靖市",
                "district": "麒麟区",
            },
        ]
        best = photo_roster._pick_locality(items, "官坡寺", "曲靖", suggest=True)
        self.assertIsNotNone(best)
        self.assertEqual(best["address"], "云南省曲靖市麒麟区官坡寺")
        self.assertEqual(best["engine"], "locality")

    def test_keyword_queries_use_branch_keyword(self):
        self.assertEqual(
            photo_roster._keyword_queries("百姓仁大药房（官坡寺店）"),
            ["官坡寺药店", "官坡寺大药房"],
        )
        self.assertEqual(photo_roster._keyword_queries("甲药店"), [])

    def test_company_name_uses_brand_keyword_and_scoring(self):
        self.assertEqual(
            photo_roster._keyword_queries("芒市德壹堂医药有限公司"),
            ["芒市德壹堂医药", "德壹堂医药"],
        )
        score = photo_roster._score_candidate(
            "芒市德壹堂医药有限公司",
            "芒市德壹堂医药有限公司",
            "芒市德壹堂医药有限公司云南省德宏州芒市遮安路1号",
        )
        self.assertGreaterEqual(score, 2)
        shorter = photo_roster._score_candidate(
            "芒市德壹堂医药有限公司",
            "德壹堂医药有限公司",
            "德壹堂医药有限公司云南省德宏州芒市遮安路1号",
        )
        self.assertGreaterEqual(shorter, 2)

    def test_resolve_prefers_keyword_hit_over_locality_fallback(self):
        async def fake_keyword(client, name, city, amap_key, baidu_key):
            return {
                "address": "云南省曲靖市麒麟区官坡寺街102号",
                "source": "百度地图 POI：百姓仁大药房(官坡寺街店)",
                "source_url": "",
                "confidence": "高",
                "provider": "百度地图",
                "engine": "baidu_map",
                "note": "百度地图 POI 检索命中（关键字命中）",
            }

        locality_mock = AsyncMock(return_value=None)
        with patch.object(photo_roster, "_search_amap", new=AsyncMock(return_value=None)), patch.object(
            photo_roster, "_search_baidu", new=AsyncMock(return_value=None)
        ), patch.object(photo_roster, "_search_web", new=AsyncMock(return_value=None)), patch.object(
            photo_roster, "_search_by_keywords", side_effect=fake_keyword
        ), patch.object(photo_roster, "_search_locality_by_name", new=locality_mock):
            result = asyncio.run(
                photo_roster._resolve_address(
                    object(),
                    "百姓仁大药房（官坡寺店）",
                    "曲靖",
                    "amap-key",
                    "baidu-key",
                    {},
                    False,
                )
            )

        self.assertEqual(result["address"], "云南省曲靖市麒麟区官坡寺街102号")
        self.assertIn("关键字命中", result["note"])
        # 关键字已命中，不再走名称兜底
        locality_mock.assert_not_called()

    def test_resolve_falls_back_to_locality_keyword(self):
        async def fake_locality(client, name, city, amap_key, baidu_key):
            return {
                "address": "云南省曲靖市麒麟区官坡寺",
                "source": "百度地图地名：官坡寺",
                "source_url": "",
                "confidence": "待核实",
                "provider": "百度地图",
                "engine": "locality",
                "note": "按门店名中的“官坡寺”在城市内定位，仅到道路/地名",
            }

        cache = {}
        with patch.object(photo_roster, "_search_amap", new=AsyncMock(return_value=None)), patch.object(
            photo_roster, "_search_baidu", new=AsyncMock(return_value=None)
        ), patch.object(photo_roster, "_search_web", new=AsyncMock(return_value=None)), patch.object(
            photo_roster, "_search_by_keywords", new=AsyncMock(return_value=None)
        ), patch.object(
            photo_roster, "_search_locality_by_name", side_effect=fake_locality
        ):
            result = asyncio.run(
                photo_roster._resolve_address(
                    object(),
                    "百姓仁大药房（官坡寺店）",
                    "曲靖",
                    "amap-key",
                    "baidu-key",
                    cache,
                    False,
                )
            )

        self.assertEqual(result["address"], "云南省曲靖市麒麟区官坡寺")
        self.assertEqual(result["engine"], "locality")
        # 兜底结果不写缓存，下次仍先尝试更完整的来源
        self.assertEqual(cache, {})

    def test_same_road_times_are_clustered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            names = [
                "一心堂（南宁北路店）.jpg",
                "一心堂（南宁北路店） (2).jpg",
                "东飞大药房（南宁北路店）.jpg",
                "东飞大药房（南宁北路2店）.jpg",
            ]
            for name in names:
                (root / name).write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "云南省曲靖市麒麟区南宁北路1号",
                    "source": "测试",
                    "source_url": "",
                    "confidence": "高",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="曲靖",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            times = {
                row["name"]: datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S")
                for row in result["rows"]
            }
            self.assertEqual(len(times), 3)
            spanned = max(times.values()) - min(times.values())
            self.assertLessEqual(spanned.total_seconds(), photo_roster.CLUSTER_WINDOW_MINUTES * 60)
            same_store = [
                datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S")
                for row in result["rows"]
                if row["name"] == "一心堂（南宁北路店）"
            ]
            self.assertEqual(len(same_store), 2)
            self.assertLessEqual(
                abs((same_store[0] - same_store[1]).total_seconds()),
                photo_roster.PHOTO_WINDOW_MINUTES * 60,
            )

    def test_normalize_city(self):
        self.assertEqual(photo_roster._normalize_city("云南曲靖"), "曲靖")
        self.assertEqual(photo_roster._normalize_city("云南省曲靖市"), "曲靖")
        self.assertEqual(photo_roster._normalize_city("曲靖市"), "曲靖")

    def test_infer_city_and_filter_foreign_address(self):
        self.assertEqual(
            photo_roster._city_from_path(r"C:\Users\demo\Desktop\云南曲靖\云南曲靖"), "曲靖"
        )
        self.assertEqual(
            photo_roster._infer_city(
                r"C:\Users\demo\Desktop\云南曲靖\云南曲靖",
                {
                    "a": {"address": "云南省曲靖市麒麟区文化路1号"},
                    "b": {"address": "桂林市七星区七里店路1号"},
                },
            ),
            "曲靖",
        )
        self.assertTrue(photo_roster._belongs_to_city("云南省曲靖市宣威市建设路1号", "曲靖"))
        self.assertTrue(photo_roster._belongs_to_city("麒麟区教场东路53号", "曲靖"))
        self.assertFalse(photo_roster._belongs_to_city("桂林市七星区七里店路1号", "曲靖"))
        self.assertFalse(photo_roster._belongs_to_city("重庆南川新城区渝南大道1号", "曲靖"))
        self.assertFalse(photo_roster._belongs_to_city("昆明经济技术开发区鸿翔路1号", "曲靖"))
        self.assertFalse(photo_roster._belongs_to_city("云南省广南县莲城镇北宁路18号", "曲靖"))

    def test_split_region_prefers_city_and_detects_province_only(self):
        self.assertEqual(photo_roster._split_region("云南省曲靖市"), ("云南", "曲靖"))
        self.assertEqual(photo_roster._split_region("云南曲靖"), ("云南", "曲靖"))
        self.assertEqual(photo_roster._split_region("曲靖市"), ("", "曲靖"))
        self.assertEqual(photo_roster._split_region("云南省"), ("云南", ""))
        self.assertEqual(photo_roster._split_region("云南"), ("云南", ""))
        self.assertEqual(photo_roster._split_region("内蒙古自治区"), ("内蒙古", ""))
        self.assertEqual(photo_roster._split_region(""), ("", ""))

    def test_province_only_directory_enables_province_scope(self):
        self.assertEqual(
            photo_roster._region_from_path(r"C:\Users\demo\Desktop\云南曲靖\云南曲靖"),
            ("云南", "曲靖"),
        )
        self.assertEqual(
            photo_roster._region_from_path(r"C:\Users\demo\Desktop\云南省\照片"),
            ("云南", ""),
        )
        self.assertEqual(
            photo_roster._region_from_path(r"C:\Users\demo\Desktop\云南\照片"),
            ("云南", ""),
        )
        self.assertEqual(photo_roster._region_from_path(r"C:\Users\demo\Desktop\照片"), ("", ""))

    def test_belongs_to_city_in_province_mode(self):
        self.assertTrue(photo_roster._belongs_to_city("云南省曲靖市麒麟区教场东路53号", "云南"))
        self.assertTrue(photo_roster._belongs_to_city("昆明市五华区人民中路1号", "云南"))
        self.assertTrue(photo_roster._belongs_to_city("麒麟区教场东路53号", "云南省"))
        self.assertFalse(photo_roster._belongs_to_city("广西桂林市七星区七里店路1号", "云南"))
        self.assertFalse(photo_roster._belongs_to_city("贵州省贵阳市南明区中华路1号", "云南"))

    def test_recognize_uses_province_scope_for_province_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "云南省" / "照片"
            root.mkdir(parents=True)
            (root / "甲药店.jpg").write_bytes(b"fake")
            (root / "乙药店.jpg").write_bytes(b"fake")
            captured: dict[str, str] = {}

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                captured[name] = city
                if name == "甲药店":
                    return {
                        "address": "云南省曲靖市麒麟区测试路1号",
                        "source": "测试来源",
                        "source_url": "https://example.com",
                        "confidence": "高",
                        "provider": "amap",
                    }
                return {
                    "address": "昆明市五华区人民中路1号",
                    "source": "测试来源",
                    "source_url": "https://example.com",
                    "confidence": "高",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            self.assertEqual(captured, {"甲药店": "云南", "乙药店": "云南"})
            self.assertEqual(result["scope"], "province")
            self.assertEqual(result["province"], "云南")
            self.assertEqual(result["city"], "")
            self.assertEqual(result["inferred_province"], "云南")
            self.assertEqual(result["inferred_city"], "")
            self.assertEqual(result["removed_foreign"], 0)
            addresses = {row["name"]: row["address"] for row in result["rows"]}
            self.assertEqual(addresses["甲药店"], "云南省曲靖市麒麟区测试路1号")
            self.assertEqual(addresses["乙药店"], "昆明市五华区人民中路1号")

    def test_store_name_falls_back_to_company_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            company_a = root / "云南康益堂医药有限公司"
            company_a.mkdir()
            (company_a / "c6e289e319f728605fbcc6037e09279d.jfif").write_bytes(b"fake")
            (company_a / "f3a66b431d43b20488dd136e1cdeaf85.jfif").write_bytes(b"fake")
            company_b = root / "华润昆明医药有限公司"
            company_b.mkdir()
            (company_b / "IMG_0001.jpg").write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "云南省昆明市五华区测试路1号",
                    "source": "测试来源",
                    "source_url": "https://example.com",
                    "confidence": "高",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="云南",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            self.assertEqual(result["photo_count"], 3)
            self.assertEqual(result["store_count"], 2)
            self.assertEqual(
                {row["name"] for row in result["rows"]},
                {"云南康益堂医药有限公司", "华润昆明医药有限公司"},
            )
            self.assertEqual(
                {row["file_name"] for row in result["rows"]},
                {"c6e289e319f728605fbcc6037e09279d", "f3a66b431d43b20488dd136e1cdeaf85", "IMG_0001"},
            )

    def test_meaningful_photo_name_wins_over_folder_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            folder = root / "一心堂"
            folder.mkdir()
            (folder / "一心堂（南宁北路店）.jpg").write_bytes(b"fake")
            (folder / "9e6e1658cda03c9c76e7f2f62032249c.jpg").write_bytes(b"fake")

            names = {
                path.stem: photo_roster._store_name_for_photo(path, root)
                for path in folder.iterdir()
            }
            self.assertEqual(names["一心堂（南宁北路店）"], "一心堂（南宁北路店）")
            self.assertEqual(names["9e6e1658cda03c9c76e7f2f62032249c"], "一心堂")

    def test_source_folder_name_used_for_unnamed_photos(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "云南赛宏医药有限公司"
            root.mkdir()
            (root / "c65cc2c040e69f840000009556988465.jfif").write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "云南省昆明市五华区测试路1号",
                    "source": "测试来源",
                    "source_url": "https://example.com",
                    "confidence": "高",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="云南",
                        date_start="2026-11-01",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                    )
                )

            self.assertEqual([row["name"] for row in result["rows"]], ["云南赛宏医药有限公司"])

    def test_export_photo_roster(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "照片名单.xlsx"
            result = photo_roster.export_photo_roster(
                [
                    {
                        "name": "甲药店",
                        "address": "云南省曲靖市麒麟区测试路1号",
                        "time": "2026-11-03 10:20:30",
                        "file_name": "甲药店",
                        "executor": "执行人A",
                    },
                    {
                        "name": "乙药店",
                        "address": "",
                        "suggested_address": "云南省曲靖市麒麟区测试路2号",
                        "time": "2026-11-04 11:00:00",
                        "file_name": "乙药店",
                        "executor": "执行人B",
                    },
                ],
                str(target),
            )
            self.assertTrue(result["success"])
            self.assertEqual(result["count"], 2)

            sheet = load_workbook(target).active
            self.assertEqual(
                [cell.value for cell in sheet[1]],
                ["名称", "地址", "时间", "文件名称", "执行人", "核实状态"],
            )
            self.assertEqual(sheet["C2"].value, datetime(2026, 11, 3, 10, 20, 30))
            self.assertEqual(sheet["B3"].value, "云南省曲靖市麒麟区测试路2号")
            self.assertEqual(sheet["E2"].value, "执行人A")
            self.assertEqual(sheet["F3"].value, "AI建议，待核实")

    def test_executors_follow_streets_and_stay_balanced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            names = [
                "一心堂（南宁北路店）",
                "一心堂（南宁北路店） (2)",
                "东飞大药房（南宁北路店）",
                "甲药店",
                "甲药店 (2)",
                "乙药店",
            ]
            for name in names:
                (root / f"{name}.jpg").write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                addresses = {
                    "一心堂（南宁北路店）": "云南省曲靖市麒麟区南宁北路1号",
                    "东飞大药房（南宁北路店）": "云南省曲靖市麒麟区南宁北路9号",
                    "甲药店": "云南省曲靖市麒麟区文化路2号",
                    "乙药店": "云南省曲靖市麒麟区文昌街3号",
                }
                return {
                    "address": addresses.get(name, ""),
                    "source": "测试",
                    "source_url": "",
                    "confidence": "高",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="曲靖",
                        date_start="2026-11-02",
                        date_end="2026-12-11",
                        daily_start="09:00",
                        daily_end="18:00",
                        executor_count=3,
                    )
                )

            executors = {row["name"]: row["executor"] for row in result["rows"]}
            self.assertEqual(len(executors), 4)
            # 同一条路上的门店必须同一个执行人
            self.assertEqual(
                executors["一心堂（南宁北路店）"], executors["东飞大药房（南宁北路店）"]
            )
            self.assertEqual(len(set(executors.values())), 3)
            counts: dict[str, int] = {}
            for row in result["rows"]:
                counts[row["executor"]] = counts.get(row["executor"], 0) + 1
            self.assertLessEqual(max(counts.values()) - min(counts.values()), 2)

    def test_skip_workdays_rejects_weekend_only_range(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "甲药店.jpg").write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "云南省曲靖市麒麟区文化路1号",
                    "source": "测试",
                    "source_url": "",
                    "confidence": "高",
                    "provider": "amap",
                }

            async def fake_holidays(date_start, date_end, **kwargs):
                return {"holidays": ["2026-11-09"], "makeup_workdays": [], "note": ""}

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"), patch.object(
                photo_roster, "ai_resolve_holidays", side_effect=fake_holidays
            ):
                with self.assertRaises(ValueError):
                    asyncio.run(
                        photo_roster.recognize_photo_roster(
                            source_dir=str(root),
                            city="曲靖",
                            date_start="2026-11-07",
                            date_end="2026-11-08",
                            skip_workdays=True,
                        )
                    )

                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="曲靖",
                        date_start="2026-11-06",
                        date_end="2026-11-09",
                        skip_workdays=True,
                    )
                )

            self.assertEqual(result["holiday_source"], "ai")
            self.assertEqual(result["holiday_dates"], ["2026-11-09"])
            for row in result["rows"]:
                day = datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S").date()
                # 周末与 AI 核实的节假日都应被跳过，只剩周五
                self.assertEqual(day.isoformat(), "2026-11-06")

    def test_skip_workdays_falls_back_to_weekend_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "甲药店.jpg").write_bytes(b"fake")

            async def fake_resolve(client, name, city, amap_key, baidu_key, cache, force_refresh, **kwargs):
                return {
                    "address": "云南省曲靖市麒麟区文化路1号",
                    "source": "测试",
                    "source_url": "",
                    "confidence": "高",
                    "provider": "amap",
                }

            with patch.object(photo_roster, "_resolve_address", side_effect=fake_resolve), patch.object(
                photo_roster, "_load_cache", return_value={}
            ), patch.object(photo_roster, "_save_cache"), patch.object(
                photo_roster, "ai_resolve_holidays", return_value=None
            ):
                result = asyncio.run(
                    photo_roster.recognize_photo_roster(
                        source_dir=str(root),
                        city="曲靖",
                        date_start="2026-11-06",
                        date_end="2026-11-09",
                        skip_workdays=True,
                    )
                )

            self.assertEqual(result["holiday_source"], "weekend_only")
            for row in result["rows"]:
                day = datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S").date()
                self.assertLess(day.weekday(), 5)


    def test_exported_roster_works_as_watermark_name_list(self):
        from media_service import _parse_name_list

        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "照片名单.xlsx"
            rows = [
                {
                    "name": "一心堂（测试店）",
                    "address": "云南省曲靖市麒麟区测试路1号",
                    "time": "2026-11-03 10:20:30",
                    "file_name": "照片A",
                    "executor": "执行人A",
                },
                {
                    "name": "健之佳（测试店）",
                    "address": "云南省曲靖市麒麟区测试路2号",
                    "time": "2026-11-04 11:30:00",
                    "file_name": "照片B",
                    "executor": "执行人B",
                },
            ]
            photo_roster.export_photo_roster(rows, str(target))

            entries, has_address = _parse_name_list(target.name, target.read_bytes())
            self.assertTrue(has_address)
            self.assertEqual([entry["name"] for entry in entries], ["照片A", "照片B"])
            self.assertEqual(entries[0]["address"], "云南省曲靖市麒麟区测试路1号")

            # 地址列表头被改错时，也要能按内容识别出地址列
            workbook = load_workbook(target)
            workbook.active["B1"] = "测测试试"
            workbook.save(target)

            entries, has_address = _parse_name_list(target.name, target.read_bytes())
            self.assertTrue(has_address)
            self.assertEqual(entries[1]["address"], "云南省曲靖市麒麟区测试路2号")

    def test_roster_executor_column_is_ignored_for_watermarks(self):
        from media_service import _match_name_list_photos, _parse_name_list

        def build_roster(path: Path, header: list[str], rows: list[list[str]]) -> None:
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(header)
            for row in rows:
                sheet.append(row)
            workbook.save(path)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for stem in ("甲药店", "乙药店"):
                (root / f"{stem}.jpg").write_bytes(b"fake")
            photos = sorted(root.glob("*.jpg"))

            # 名单只有名称/执行人/地址/时间，没有“文件名称”列
            roster = root / "照片名单.xlsx"
            build_roster(
                roster,
                ["名称", "执行人", "地址", "时间"],
                [
                    ["甲药店", "执行人A", "云南省曲靖市麒麟区文化路1号", "2026-11-03 10:20:30"],
                    ["乙药店", "执行人B", "云南省曲靖市麒麟区文昌街2号", "2026-11-04 11:00:00"],
                ],
            )
            entries, has_address = _parse_name_list(roster.name, roster.read_bytes())
            self.assertTrue(has_address)
            self.assertEqual([entry["name"] for entry in entries], ["甲药店", "乙药店"])
            self.assertEqual(entries[0]["time"], datetime(2026, 11, 3, 10, 20, 30))
            self.assertEqual(entries[0]["address"], "云南省曲靖市麒麟区文化路1号")
            matched, unmatched = _match_name_list_photos(entries, photos)
            self.assertEqual(unmatched, [])
            self.assertEqual([path.stem for path, _ in matched], ["甲药店", "乙药店"])

            # 执行人列排在首列时，也要按“名称”列取照片名
            build_roster(
                roster,
                ["执行人", "名称", "地址", "时间"],
                [["执行人A", "甲药店", "云南省曲靖市麒麟区文化路1号", "2026-11-03 10:20:30"]],
            )
            entries, _ = _parse_name_list(roster.name, roster.read_bytes())
            self.assertEqual(entries[0]["name"], "甲药店")
            self.assertEqual(entries[0]["address"], "云南省曲靖市麒麟区文化路1号")
            self.assertEqual(entries[0]["time"], datetime(2026, 11, 3, 10, 20, 30))


class BatchWatermarkTextAlignmentTest(unittest.TestCase):
    def test_address_shares_time_left_edge(self):
        import io

        from PIL import Image

        import media_service

        buffer = io.BytesIO()
        Image.new("RGB", (800, 1200), (255, 255, 255)).save(buffer, format="JPEG")
        time_config = {
            "enabled": True,
            "format": "YYYY年MM月DD日",
            "color": "#000000",
            "landscape": {"x": 0.08, "y": 0.8, "fontSize": 0.05},
            "portrait": {"x": 0.08, "y": 0.8, "fontSize": 0.05},
        }
        address_config = {
            "enabled": True,
            "text": "云南省曲靖市麒麟区测试路1号",
            "color": "#000000",
            "landscape": {"x": 0.16, "y": 0.87, "fontSize": 0.04},
            "portrait": {"x": 0.16, "y": 0.87, "fontSize": 0.04},
        }
        drawn_layouts: list[dict] = []
        real_draw = media_service._draw_watermark_layout

        def capture(draw, layout, *args, **kwargs):
            drawn_layouts.append(layout)
            return real_draw(draw, layout, *args, **kwargs)

        with patch.object(media_service, "_draw_watermark_layout", side_effect=capture):
            media_service._render_custom_watermark_image(
                buffer.getvalue(),
                materials=[],
                time_text="2026年12月02日",
                time_config=time_config,
                address_text=address_config["text"],
                address_config=address_config,
                source_suffix=".jpg",
            )

        self.assertEqual(len(drawn_layouts), 2)
        # 时间与地址的横向起点必须一致（都跟时间的 x 对齐），否则成片里会左右错位
        self.assertEqual({layout["origin"][0] for layout in drawn_layouts}, {round(0.08 * 800)})

    def test_address_keeps_own_x_without_time(self):
        import io

        from PIL import Image

        import media_service

        buffer = io.BytesIO()
        Image.new("RGB", (800, 1200), (255, 255, 255)).save(buffer, format="JPEG")
        address_config = {
            "enabled": True,
            "text": "云南省曲靖市麒麟区测试路1号",
            "color": "#000000",
            "landscape": {"x": 0.16, "y": 0.87, "fontSize": 0.04},
            "portrait": {"x": 0.16, "y": 0.87, "fontSize": 0.04},
        }
        drawn_layouts: list[dict] = []
        real_draw = media_service._draw_watermark_layout

        def capture(draw, layout, *args, **kwargs):
            drawn_layouts.append(layout)
            return real_draw(draw, layout, *args, **kwargs)

        with patch.object(media_service, "_draw_watermark_layout", side_effect=capture):
            media_service._render_custom_watermark_image(
                buffer.getvalue(),
                materials=[],
                time_text="",
                time_config={},
                address_text=address_config["text"],
                address_config=address_config,
                source_suffix=".jpg",
            )

        self.assertEqual(len(drawn_layouts), 1)
        self.assertEqual(drawn_layouts[0]["origin"][0], round(0.16 * 800))


if __name__ == "__main__":
    unittest.main()
