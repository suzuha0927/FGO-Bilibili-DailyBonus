# -*- coding: utf-8 -*-
"""礼物名称解析的单元测试。"""

import unittest
from unittest.mock import Mock, patch

import item_database


class GiftObjectNameTests(unittest.TestCase):
    @patch("item_database.get_item_name", return_value="圣晶石")
    def test_item_gift_uses_item_database(self, get_item_name):
        self.assertEqual(
            item_database.get_gift_object_name(2, 6),
            "圣晶石",
        )
        get_item_name.assert_called_once_with(6, log_cb=None)

    def test_friendship_gift_has_static_name(self):
        self.assertEqual(
            item_database.get_gift_object_name(3, 0),
            "友情点",
        )

    @patch("item_database._save_database")
    @patch("item_database._load_database", return_value={"items": {}, "gift_objects": {}})
    @patch("item_database.requests.get")
    def test_equip_gift_uses_atlas_equip_endpoint(
        self, get_request, _load_database, _save_database
    ):
        response = Mock()
        response.json.return_value = {"id": 123, "name": "测试礼装"}
        response.raise_for_status.return_value = None
        get_request.return_value = response

        self.assertEqual(
            item_database.get_gift_object_name(5, 123),
            "测试礼装",
        )
        self.assertEqual(
            get_request.call_args.args[0],
            "https://api.atlasacademy.io/nice/CN/equip/123",
        )
        _save_database.assert_called_once()

    def test_unknown_gift_type_still_has_readable_label_and_id(self):
        self.assertEqual(
            item_database.get_gift_object_name(99, 12345),
            "未知礼物类型 99 (ID: 12345)",
        )


if __name__ == "__main__":
    unittest.main()
