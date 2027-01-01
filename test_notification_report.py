# -*- coding: utf-8 -*-
"""限时免费召唤通知模块显示规则测试。"""
import unittest
from notification.report import build_report, _collect_event_gacha_results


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


if __name__ == "__main__":
    unittest.main()
