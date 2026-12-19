# -*- coding: utf-8 -*-
"""离线验证 Atlas CN 缓存和资源库存识别。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import checkin
import item_database
from notification.report import build_report


ROOT = Path(__file__).resolve().parent
DATABASE_FILE = ROOT / "data" / "cn_items.json"

PREEXISTING_ITEMS = {
    "9570300": "英灵结晶·明星之芙芙",
    "9770500": "睿智的业火",
    "9670300": "英灵结晶·太阳之芙芙",
    "9570400": "英灵结晶·流星之芙芙",
    "9670400": "英灵结晶·日轮之芙芙",
}

VERIFIED_ITEMS = {
    "4": "友情点",
    "11": "圣晶片",
    "16": "圣晶片",
    "46": "纯净棱镜",
    "100": "黄金果实",
    "101": "白银果实",
    "102": "赤铜果实",
    "103": "青铜树苗",
    "104": "青铜果实",
    "7999": "圣杯",
    "4001": "呼符",
}


class ItemInventoryTests(unittest.TestCase):
    def setUp(self):
        with DATABASE_FILE.open("r", encoding="utf-8") as file:
            self.database = json.load(file)
        self.items = self.database["items"]

    def summarize_offline(self, payload, diagnostic_cb=None):
        with patch.object(
            item_database.requests,
            "get",
            side_effect=AssertionError("TopLogin summary tests must stay offline"),
        ):
            return checkin.summarize(payload, diagnostic_cb=diagnostic_cb)

    def test_existing_cache_entries_are_preserved_and_ids_are_strings(self):
        self.assertTrue(all(isinstance(item_id, str) for item_id in self.items))
        for item_id, name in PREEXISTING_ITEMS.items():
            with self.subTest(item_id=item_id):
                self.assertEqual(self.items[item_id], name)
        for item_id, name in VERIFIED_ITEMS.items():
            with self.subTest(item_id=item_id):
                self.assertEqual(self.items[item_id], name)

    def test_atlas_gacha_details_require_explicit_debug_flag(self):
        with patch.dict(os.environ, {"FGO_DEBUG_ATLAS_GACHA": "0"}):
            self.assertFalse(checkin.fgo_cn._atlas_gacha_debug_enabled())
        with patch.dict(os.environ, {"FGO_DEBUG_ATLAS_GACHA": "1"}):
            self.assertTrue(checkin.fgo_cn._atlas_gacha_debug_enabled())

    def test_restored_stale_cache_is_merged_with_authoritative_mappings(self):
        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "cn_items.json"
            cache_path.write_text(
                json.dumps({
                    "source": "old cache",
                    "items": {
                        "104": "错误名称",
                        "999999": "保留的缓存条目",
                    },
                }),
                encoding="utf-8",
            )

            with (
                patch.object(item_database, "DATABASE_FILE", cache_path),
                patch.object(item_database, "DATA_DIR", Path(directory)),
            ):
                loaded = item_database._load_database()

            self.assertEqual(loaded["items"]["104"], "青铜果实")
            self.assertEqual(loaded["items"]["999999"], "保留的缓存条目")
            self.assertEqual(loaded["source"], "old cache")
            saved = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["items"]["46"], "纯净棱镜")

    def test_verified_ids_load_from_cache_without_network(self):
        requested_ids = [4, "11", 16, 46, 100, "101", 102, 103, 104, 7999, 4001]
        expected = {str(item_id): name for item_id, name in VERIFIED_ITEMS.items()}

        with patch.object(
            item_database.requests,
            "get",
            side_effect=AssertionError("cache lookup must not access the network"),
        ):
            self.assertEqual(
                item_database.get_cached_item_names(requested_ids),
                expected,
            )
            self.assertEqual(item_database.get_item_name(46), "纯净棱镜")

    def test_five_player_names_match_the_verified_atlas_names(self):
        name_by_id = {
            "100": "黄金果实",
            "101": "白银果实",
            "104": "青铜果实",
            "103": "青铜树苗",
            "46": "纯净棱镜",
        }
        inventory = [
            {"itemId": item_id, "num": index}
            for index, item_id in enumerate(name_by_id, start=1)
        ]

        self.assertEqual(
            item_database.get_resource_inventory(inventory, name_by_id),
            [
                ("金苹果", 1),
                ("银苹果", 2),
                ("蓝苹果", 3),
                ("蓝苹果树苗", 4),
                ("白方块", 5),
            ],
        )

    def test_non_target_apple_names_are_not_fuzzy_matched(self):
        names = {
            "102": self.items["102"],
            "6546": "悠久果实",
        }
        user_items = [
            {"itemId": "102", "num": 8},
            {"itemId": "6546", "num": 9},
        ]

        self.assertEqual(item_database.get_resource_inventory(user_items, names), [])

    def test_seedling_and_its_fruit_remain_separate_inventory_resources(self):
        names = item_database.get_cached_item_names([103, 104])
        user_items = [
            {"itemId": 103, "num": 7},
            {"itemId": 104, "num": 12},
        ]

        self.assertEqual(
            item_database.get_resource_inventory(user_items, names),
            [("蓝苹果", 12), ("蓝苹果树苗", 7)],
        )

    def test_prism_names_do_not_match_white_cube(self):
        names = {
            "3": "魔力棱镜",
            "18": "稀有魔力棱镜",
        }
        user_items = [
            {"itemId": "3", "num": 2},
            {"itemId": "18", "num": 3},
        ]

        self.assertEqual(item_database.get_resource_inventory(user_items, names), [])

    def test_both_stone_fragment_ids_are_retained_without_live_cooccurrence_claim(self):
        # Both Atlas records map to 圣晶片; no real TopLogin sample proves
        # whether both IDs can occur together in one inventory snapshot.
        names = item_database.get_cached_item_names([11, 16])
        self.assertEqual(names, {"11": "圣晶片", "16": "圣晶片"})

    def test_existing_resource_names_still_match(self):
        names = {
            "4001": "呼符",
            "11": "圣晶片",
            "7999": "圣杯",
            "4": "友情点",
        }
        user_items = [
            {"itemId": "4001", "num": 1},
            {"itemId": "11", "num": 2},
            {"itemId": "7999", "num": 3},
            {"itemId": "4", "num": 4},
        ]

        self.assertEqual(
            item_database.get_resource_inventory(user_items, names),
            [("呼符", 1), ("圣晶片", 2), ("圣杯", 3), ("友情点", 4)],
        )

    def test_replaced_and_updated_items_merge_by_id_and_updated_value_wins(self):
        payload = {
            "cache": {
                "replaced": {
                    "userItem": [
                        {"itemId": 104, "num": 5},
                        {"itemId": 11, "num": 5},
                        {"itemId": 16, "num": 7},
                        {"itemId": 100, "num": 0},
                    ]
                },
                "updated": {
                    "userItem": [
                        {"itemId": "104", "num": "6"},
                        {"itemId": 104, "num": "8"},
                        {"itemId": "11", "num": "9"},
                    ]
                },
            }
        }

        summary = self.summarize_offline(payload)
        self.assertIn("  蓝苹果：8", summary)
        self.assertIn("  圣晶片：16", summary)
        self.assertIn("  金苹果：0", summary)
        self.assertIn("  银苹果：完整快照已证实但未出现", summary)
        self.assertIn("  友情点：未知", summary)

    def test_different_fragment_ids_aggregate_only_as_simulated_inventory(self):
        # Unit fixture covers the current name-based sum; it is not evidence that
        # a real TopLogin snapshot contains IDs 11 and 16 together.
        payload = {
            "cache": {
                "replaced": {
                    "userItem": [
                        {"itemId": 11, "num": "3"},
                        {"itemId": 16, "num": 4},
                    ]
                }
            }
        }

        summary = self.summarize_offline(payload)
        self.assertIn("  圣晶片：7", summary)

    def test_uncached_ids_are_diagnostic_only_and_snapshot_absence_stays_unknown(self):
        payload = {
            "cache": {
                "replaced": {
                    "userItem": [{"itemId": 999999, "num": "2"}]
                }
            }
        }

        diagnostics = []
        summary = self.summarize_offline(payload, diagnostic_cb=diagnostics.append)
        self.assertEqual(
            diagnostics,
            ["1 个不同 itemId 未命中本地名称缓存: 999999"],
        )
        self.assertNotIn("999999", summary)
        self.assertNotIn("未命中本地名称缓存", summary)
        self.assertIn("金苹果：完整快照已证实但未出现", summary)

    def test_resource_id_without_a_cached_name_is_reported_as_unrecognized(self):
        lines = checkin._format_resource_inventory_lines(
            [{"itemId": 11, "num": 3}],
            {},
            complete_snapshot=None,
        )
        self.assertIn("  圣晶片：目标 ID 出现但名称无法识别", lines)

    def test_replaced_list_alone_does_not_confirm_snapshot_completeness(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [],
                },
            }
        })
        self.assertIn("呼符：完整快照已证实但未出现", summary)
        self.assertIn("友情点：未知", summary)

    def test_replaced_complete_snapshot_reports_absent_target_resource(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [{"itemId": 16, "num": 9}],
                    "tblUserGame": [{"friendPoint": 6300}],
                },
            }
        })
        self.assertIn("圣晶片：9", summary)
        self.assertIn("  呼符：完整快照已证实但未出现", summary)
        self.assertIn("  金苹果：完整快照已证实但未出现", summary)
        self.assertIn("  友情点：6300", summary)

    def test_friend_point_from_replaced_tbl_user_game(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [],
                    "tblUserGame": [{"userId": "1001", "friendPoint": 6300}],
                },
            }
        })
        self.assertIn("  友情点：6300", summary)

    def test_week_friend_point_is_not_balance(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [],
                    "tblUserGame": [{
                        "userId": "1001",
                        "weekFriendPoint": 9999,
                    }],
                },
            }
        })
        self.assertIn("  友情点：未知", summary)
        self.assertNotIn("9999", summary)

    def test_updated_tbl_user_game_overrides_replaced_balance(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "tblUserGame": [{"userId": "1001", "friendPoint": 6300}],
                },
                "updated": {
                    "tblUserGame": [{"userId": "1001", "friendPoint": 6400}],
                },
            }
        })
        self.assertIn("  友情点：6400", summary)
        self.assertNotIn("12700", summary)

    def test_friend_point_explicit_zero_is_not_treated_as_missing(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "tblUserGame": [{"userId": "1001", "friendPoint": 0}],
                },
            }
        })
        self.assertIn("  友情点：0", summary)

    def test_friend_point_missing_is_unknown(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "tblUserGame": [{"userId": "1001"}],
                },
            }
        })
        self.assertIn("  友情点：未知", summary)

    def test_friend_point_uses_tbl_user_game_not_item_id_four(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [{"itemId": 104, "num": 3}],
                    "tblUserGame": [{"userId": "1001", "friendPoint": 6300}],
                },
            }
        })
        self.assertIn("  友情点：6300", summary)

        item_only = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [{"itemId": 4, "num": 999}],
                },
            }
        })
        self.assertIn("  友情点：未知", item_only)
        self.assertNotIn("999", item_only)

    def test_incremental_only_or_missing_snapshot_does_not_claim_absence(self):
        incremental = self.summarize_offline({
            "cache": {
                "updated": {
                    "userItem": [{"itemId": 104, "num": "3"}]
                }
            }
        })
        self.assertIn("蓝苹果：3", incremental)
        self.assertIn("当前只有 updated 增量；未出现的资源库存状态未知", incremental)
        self.assertIn("蓝苹果树苗：快照完整性未知", incremental)

        missing = self.summarize_offline({"cache": {"replaced": {}, "updated": {}}})
        self.assertIn(
            "呼符：快照完整性未知",
            missing,
        )
        self.assertIn("TopLogin 未返回 userItem 快照", missing)

    def test_present_box_items_are_not_counted_as_user_inventory(self):
        payload = {
            "cache": {
                "replaced": {
                    "userItem": [{"itemId": 104, "num": 3}],
                    "userPresentBox": [
                        {"itemId": 104, "num": 99, "name": "未领取蓝苹果"}
                    ],
                }
            }
        }

        summary = self.summarize_offline(payload)
        self.assertIn("蓝苹果：3", summary)
        self.assertNotIn("99", summary)
        self.assertNotIn("未领取蓝苹果", summary)

    def test_profile_currencies_and_prisms_are_not_resource_aliases(self):
        payload = {
            "cache": {
                "replaced": {
                    "userGame": [{
                        "name": "测试御主",
                        "lv": 1,
                        "friendCode": "test",
                        "stone": 30,
                        "freeStone": 20,
                        "chargeStone": 10,
                        "mana": 2,
                        "rarePri": 3,
                    }],
                    "userItem": [
                        {"itemId": 3, "num": 2},
                        {"itemId": 18, "num": 3},
                    ],
                }
            }
        }

        summary = self.summarize_offline(payload)
        self.assertIn("圣晶石：30 （免费 20 / 付费 10）", summary)
        self.assertIn("魔力棱镜：2 / 稀有魔力棱镜：3", summary)
        self.assertNotIn("白方块：2", summary)
        self.assertNotIn("白方块：3", summary)

    def test_summary_is_absolute_inventory_not_a_change_report(self):
        summary = self.summarize_offline({
            "cache": {
                "replaced": {
                    "userItem": [{"itemId": 104, "num": 5}]
                }
            }
        })
        self.assertIn("蓝苹果：5", summary)
        self.assertNotIn("增加", summary)
        self.assertNotIn("减少", summary)
        self.assertNotIn("变化", summary)

    def test_final_report_excludes_atlas_and_gacha_debug_logs(self):
        report = build_report(
            summary="资源库存：\n  蓝苹果：5",
            log_messages=[
                "[Atlas核对] ID=104：调试数据",
                "活动召唤请求参数: {'id': 123}",
                "物品数据库新增: 青铜果实 (ID=104)",
                "活动召唤成功：限时卡池，免费十连",
            ],
            apple=None,
            elapsed=1,
        )

        self.assertIn("蓝苹果：5", report)
        self.assertIn("活动召唤成功：限时卡池，免费十连", report)
        self.assertNotIn("[Atlas核对]", report)
        self.assertNotIn("活动召唤请求参数", report)
        self.assertNotIn("物品数据库新增", report)


if __name__ == "__main__":
    unittest.main()
