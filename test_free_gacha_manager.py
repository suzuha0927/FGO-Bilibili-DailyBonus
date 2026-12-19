# -*- coding: utf-8 -*-
"""离线测试限时免费召唤记录合并及日期判断。"""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from free_gacha import manager


class UserGachaRecordTests(unittest.TestCase):
    def test_updated_partial_record_preserves_replaced_fields(self):
        records = manager._user_gacha_records({
            "cache": {
                "replaced": {
                    "userGacha": [{
                        "gachaId": 16,
                        "freeDrawAt": 100,
                        "status": 1,
                        "num": 10,
                    }],
                },
                "updated": {
                    "userGacha": [{
                        "gachaId": "16",
                        "freeDrawAt": 200,
                    }],
                },
            }
        })

        self.assertEqual(
            records["16"],
            {
                "gachaId": "16",
                "freeDrawAt": 200,
                "status": 1,
                "num": 10,
            },
        )

    def test_different_gacha_ids_are_merged_independently(self):
        records = manager._user_gacha_records({
            "cache": {
                "replaced": {
                    "userGacha": [
                        {"gachaId": 16, "freeDrawAt": 100, "status": "male"},
                        {"gachaId": 17, "freeDrawAt": 110, "status": "female"},
                    ],
                },
                "updated": {
                    "userGacha": [
                        {"gachaId": 16, "freeDrawAt": 200},
                    ],
                },
            }
        })

        self.assertEqual(records["16"]["freeDrawAt"], 200)
        self.assertEqual(records["16"]["status"], "male")
        self.assertEqual(records["17"]["freeDrawAt"], 110)
        self.assertEqual(records["17"]["status"], "female")

    def test_missing_fields_are_not_defaulted(self):
        records = manager._user_gacha_records({
            "cache": {
                "replaced": {
                    "userGacha": [{"gachaId": 18, "status": 1}],
                },
                "updated": {
                    "userGacha": [{"gachaId": 18, "num": 10}],
                },
            }
        })

        self.assertEqual(records["18"], {
            "gachaId": 18,
            "status": 1,
            "num": 10,
        })
        self.assertNotIn("freeDrawAt", records["18"])

    def test_explicit_none_in_updated_is_a_provided_value(self):
        records = manager._user_gacha_records({
            "cache": {
                "replaced": {
                    "userGacha": [{"gachaId": 18, "status": 1}],
                },
                "updated": {
                    "userGacha": [{"gachaId": 18, "status": None}],
                },
            }
        })

        self.assertIsNone(records["18"]["status"])

    def test_duplicate_records_merge_in_list_order(self):
        records = manager._user_gacha_records({
            "cache": {
                "replaced": {
                    "userGacha": [
                        {"gachaId": 18, "freeDrawAt": 100, "status": 1},
                        {"gachaId": 18, "status": 2, "num": 5},
                    ],
                },
                "updated": {
                    "userGacha": [
                        {"gachaId": 18, "num": 10},
                        {"gachaId": 18, "freeDrawAt": 200},
                    ],
                },
            }
        })

        self.assertEqual(
            records["18"],
            {
                "gachaId": 18,
                "freeDrawAt": 200,
                "status": 2,
                "num": 10,
            },
        )

    def test_updated_only_new_pool_is_available(self):
        server_time = int(datetime(
            2026, 12, 19, 12, 0, tzinfo=timezone.utc
        ).timestamp())
        payload = {
            "cache": {
                "serverTime": server_time,
                "updated": {
                    "userGacha": [{"gachaId": 16, "num": 10}],
                },
            }
        }
        config = {
            "timezone": "Asia/Shanghai",
            "pools": [{
                "id": 16,
                "name": "test pool",
                "enabled": True,
                "free_draw_flag": 1,
                "refresh_hour": 0,
                "num": 10,
            }],
        }

        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "events.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            with patch.object(manager, "CONFIG_FILE", config_path):
                due = manager.get_due_pools(payload, log_cb=lambda _message: None)

        self.assertEqual([pool["id"] for pool in due], [16])


class FreeAvailabilityDateTests(unittest.TestCase):
    def test_existing_same_day_and_previous_day_rules_are_unchanged(self):
        timezone = ZoneInfo("Asia/Shanghai")
        server_time = int(datetime(
            2026, 12, 19, 12, 0, tzinfo=timezone
        ).timestamp())
        previous_day = int(datetime(
            2026, 12, 18, 12, 0, tzinfo=timezone
        ).timestamp())
        same_day = int(datetime(
            2026, 12, 19, 8, 0, tzinfo=timezone
        ).timestamp())

        available, reason = manager._is_free_available(
            {"freeDrawAt": previous_day},
            server_time,
            0,
            timezone,
        )
        self.assertTrue(available)
        self.assertIn("免费次数可用", reason)

        available, reason = manager._is_free_available(
            {"freeDrawAt": same_day},
            server_time,
            0,
            timezone,
        )
        self.assertFalse(available)
        self.assertIn("本周期已使用", reason)


if __name__ == "__main__":
    unittest.main()
