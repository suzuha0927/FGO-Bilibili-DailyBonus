# -*- coding: utf-8 -*-
"""限时免费召唤通知模块显示规则测试。"""
import unittest
from notification.report import (
    RESOURCE_DISPLAY_NAMES,
    _collect_event_gacha_results,
    _collect_gift_results,
    _format_apple,
    build_report,
)


class EventGachaReportTests(unittest.TestCase):
    def test_no_open_pools_keeps_module_with_clear_status(self):
        messages = [
            "TopLogin 完成",
            "===== 限时友情池及剧情池免费召唤 =====",
            "当前开放活动免费召唤卡池：0 个",
            "本次待执行活动免费召唤：0 个",
            "完成, 耗时 1.0s",
        ]
        report = build_report("", messages, None, 1.0)
        self.assertIn("【限时友情池及剧情池免费召唤】", report)
        self.assertIn("已检查：无需要执行的活动免费召唤", report)

    def test_open_pool_already_used_keeps_module(self):
        messages = [
            "TopLogin 完成",
            "===== 限时友情池及剧情池免费召唤 =====",
            "[跳过] 限时测试卡池：本周期已使用（2026-12-19）",
            "当前开放活动免费召唤卡池：1 个",
            "本次待执行活动免费召唤：0 个",
            "完成, 耗时 1.0s",
        ]
        report = build_report("", messages, None, 1.0)
        self.assertIn("【限时友情池及剧情池免费召唤】", report)
        self.assertIn("跳过：限时测试卡池：本周期已使用", report)

    def test_atlas_check_error_keeps_module_visible(self):
        messages = [
            "TopLogin 完成",
            "===== 限时友情池及剧情池免费召唤 =====",
            "活动免费召唤状态检查异常：Atlas CN 卡池数据不可用",
            "完成, 耗时 1.0s",
        ]
        report = build_report("", messages, None, 1.0)
        self.assertIn("【限时友情池及剧情池免费召唤】", report)
        self.assertIn("Atlas CN 卡池数据不可用", report)

    def test_server_confirmed_expiry_is_not_reported_as_failure(self):
        messages = [
            "TopLogin 完成",
            "===== 限时友情池及剧情池免费召唤 =====",
            "当前开放活动免费召唤卡池：1 个",
            "活动召唤已结束：剧情召唤每日免费单抽；服务器确认当前不在开放时间内，已跳过",
            "本次待执行活动免费召唤：0 个",
            "完成, 耗时 1.0s",
        ]
        results = _collect_event_gacha_results(messages)
        self.assertTrue(any(x.startswith("已结束：") for x in results))
        self.assertFalse(any(x.startswith("异常或停止：") for x in results))



class GiftReportTests(unittest.TestCase):
    def test_new_gift_detail_log_preserves_item_names_and_quantities(self):
        messages = [
            "TopLogin 完成",
            "礼物盒发现 6 件可自动领取的礼物",
            "礼物领取成功明细：",
            "- 睿智的业火 ×2",
            "- 兽之足迹 ×1",
            "- 咒兽胆石 ×5",
            "- 传承结晶 ×1",
            "- 量子 ×10000000",
            "礼物领取结束: 成功 5/6 件，失败 1 件，结果未知 0 件，未处理 0 件",
        ]
        results = _collect_gift_results(messages)
        self.assertIn("发现 6 件可自动领取的礼物", results)
        self.assertIn("领取物品：", results)
        self.assertIn("- 睿智的业火 ×2", results)
        self.assertIn("- 兽之足迹 ×1", results)
        self.assertIn("- 咒兽胆石 ×5", results)
        self.assertIn("- 传承结晶 ×1", results)
        self.assertIn("- 量子 ×10000000", results)
        self.assertTrue(any(x.startswith("礼物领取结束: 成功 5/6") for x in results))

    def test_gift_details_do_not_hide_failure_or_end_summary(self):
        messages = [
            "礼物领取成功明细：",
            "- 睿智的业火 ×2",
            "礼物 336771297 领取失败: TITLE_PRESENT_INVALID_PARAM",
            "礼物领取结束: 成功 5/6 件，失败 1 件，结果未知 0 件，未处理 0 件",
        ]
        results = _collect_gift_results(messages)
        self.assertIn("- 睿智的业火 ×2", results)
        self.assertIn("礼物领取失败（服务器未接受请求，未计入成功）", results)
        self.assertFalse(any("336771297" in x or "TITLE_PRESENT_INVALID_PARAM" in x or "error_details" in x for x in results))
        self.assertTrue(any(x.startswith("礼物领取结束:") for x in results))

    def test_gift_failure_hides_internal_server_payload(self):
        results = _collect_gift_results([
            "礼物 336771297 领取失败: FGO 响应中找不到 'present_receive', error_details=['0:99 fail={...TITLE_PRESENT_INVALID_PARAM...}']",
        ])
        self.assertIn("礼物领取失败（服务器未接受请求，未计入成功）", results)
        self.assertFalse(any("error_details" in item or "TITLE_PRESENT_INVALID_PARAM" in item for item in results))

    def test_gift_unknown_result_is_not_reported_as_success(self):
        results = _collect_gift_results([
            "礼物 336771298 领取结果未知: 请求异常",
        ])
        self.assertIn("礼物领取结果未知（未计入成功）", results)

    def test_monthly_ticket_skip_shows_real_name_and_quantity(self):
        results = _collect_gift_results([
            "礼物 336771297 跳过：1月兑换券(2027) ×1（素材兑换券，需手动选择）",
            "礼物领取跳过: 仅发现 1 件选择型礼物",
        ])
        self.assertIn("跳过：1月兑换券(2027) ×1（需手动选择）", results)
        self.assertFalse(any("选择型礼物" in item for item in results))

    def test_legacy_gift_success_log_remains_supported(self):
        results = _collect_gift_results([
            "礼物领取成功: 睿智的业火 ×2"
        ])
        self.assertIn("领取成功：睿智的业火 ×2", results)


class ItemDisplayTests(unittest.TestCase):
    def test_resource_change_names_use_official_cn_names(self):
        self.assertEqual(RESOURCE_DISPLAY_NAMES["金苹果"], "黄金果实")
        self.assertEqual(RESOURCE_DISPLAY_NAMES["银苹果"], "白银果实")
        self.assertEqual(RESOURCE_DISPLAY_NAMES["蓝苹果"], "青铜果实")
        self.assertEqual(RESOURCE_DISPLAY_NAMES["蓝苹果树苗"], "青铜树苗")
        self.assertEqual(RESOURCE_DISPLAY_NAMES["白方块"], "纯净棱镜")

    def test_ap_result_does_not_invent_item_name_when_missing(self):
        result = _format_apple(
            {"converted": 2, "name": "", "ap_before": 86, "ap_after": 6},
            [],
        )
        self.assertEqual(result, ["合成成功：未知物品 ×2（AP 86 → 6）"])

    def test_ap_result_preserves_server_item_name(self):
        result = _format_apple(
            {"converted": 1, "name": "服务器返回名称", "ap_before": 46, "ap_after": 6},
            [],
        )
        self.assertEqual(result, ["合成成功：服务器返回名称 ×1（AP 46 → 6）"])


if __name__ == "__main__":
    unittest.main()
