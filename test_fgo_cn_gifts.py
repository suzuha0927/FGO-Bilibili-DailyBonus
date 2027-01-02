# -*- coding: utf-8 -*-
"""国服礼物名称优先级与素材兑换券识别测试。"""
import unittest
from unittest.mock import patch

from fgo_cn import (
    _is_material_exchange_ticket,
    _resolve_gift_name,
    _resolve_received_gift_name,
    _valid_gift_name,
)


class GiftNameResolutionTests(unittest.TestCase):
    def test_valid_server_name_has_highest_priority(self):
        with patch("fgo_cn.get_gift_object_name", return_value="本地缓存名称") as lookup:
            result = _resolve_gift_name(2, 987654, server_name="服务器返回名称")
        self.assertEqual(result, "服务器返回名称")
        lookup.assert_not_called()

    def test_invalid_server_name_falls_back_to_database(self):
        with patch("fgo_cn.get_gift_object_name", return_value="本地缓存名称"):
            result = _resolve_gift_name(2, 987654, server_name="未知物品")
        self.assertEqual(result, "本地缓存名称")

    def test_unresolved_name_uses_single_unknown_label(self):
        with patch("fgo_cn.get_gift_object_name", return_value="未知物品 (ID: 987654)"):
            result = _resolve_gift_name(2, 987654)
        self.assertEqual(result, "未知物品")

    def test_unresolved_precheck_is_retried_after_batch_cache(self):
        gift = {"gift_type": 2, "object_id": 987654, "resolved_name": "未知物品"}
        with patch("fgo_cn.get_gift_object_name", return_value="Atlas恢复名称") as lookup:
            result = _resolve_received_gift_name(gift)
        self.assertEqual(result, "Atlas恢复名称")
        lookup.assert_called_once()

    def test_empty_or_internal_values_are_not_valid_names(self):
        values = (
            None, "", "  ", "null", "12345",
            "TITLE_PRESENT_INVALID_PARAM", "未知物品 (ID: 123)",
            "未知礼物类型 99",
        )
        for value in values:
            with self.subTest(value=value):
                self.assertIsNone(_valid_gift_name(value))

    def test_monthly_material_ticket_is_detected_by_name_not_id(self):
        self.assertTrue(_is_material_exchange_ticket("12月素材兑换券"))
        self.assertTrue(_is_material_exchange_ticket("1月 素材兑换券"))
        self.assertTrue(_is_material_exchange_ticket("素材交換券"))
        self.assertTrue(_is_material_exchange_ticket("1月兑换券(2027)"))
        self.assertTrue(_is_material_exchange_ticket("12月兑换券（2026）"))
        self.assertTrue(_is_material_exchange_ticket("1月素材兑换券"))
        self.assertFalse(_is_material_exchange_ticket("呼符"))
        self.assertFalse(_is_material_exchange_ticket("活动兑换券"))
        self.assertFalse(_is_material_exchange_ticket("兑换券"))


if __name__ == "__main__":
    unittest.main()
