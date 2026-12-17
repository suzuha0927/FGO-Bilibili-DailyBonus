
# -*- coding: utf-8 -*-
"""Atlas Academy CN 物品数据库及跨运行缓存验收。"""

import json
import item_database


def main():
    db_file = item_database.DATABASE_FILE
    test_id = "4001"

    print("===== Atlas CN 数据库验收开始 =====")

    original_get = item_database.requests.get

    def blocked_get(*args, **kwargs):
        raise AssertionError("本项测试不允许发起网络请求")

    # 一、验证原有缓存读取
    item_database.requests.get = blocked_get
    try:
        name = item_database.get_item_name(9570300)
        assert name == "英灵结晶·明星之芙芙", (
            f"已有缓存读取失败: {name}"
        )
        print(f"[通过] 原有缓存读取: 9570300 -> {name}")
    finally:
        item_database.requests.get = original_get

    # 二、检查本次运行启动时是否已经有 4001
    with db_file.open("r", encoding="utf-8") as f:
        database = json.load(f)

    startup_name = database.get("items", {}).get(test_id)

    if startup_name:
        print(
            f"[检测] 运行前缓存已包含 ID={test_id}: "
            f"{startup_name}"
        )
        print("[开始] 验证运行前恢复的缓存，不允许联网")

        item_database.requests.get = blocked_get
        try:
            name = item_database.get_item_name(int(test_id))
            assert name == startup_name
            print(
                f"[通过] 跨运行缓存读取: "
                f"ID={test_id}，名称={name}"
            )
        finally:
            item_database.requests.get = original_get

    else:
        print(f"[检测] 运行前缓存不包含 ID={test_id}")
        print(f"[开始] Atlas CN 在线查询: ID={test_id}")

        name = item_database.get_item_name(int(test_id), print)

        assert name and not name.startswith("未知物品"), (
            f"Atlas 查询失败: {name}"
        )
        print(f"[通过] Atlas 在线查询: ID={test_id}，名称={name}")

        # 三、验证写入
        with db_file.open("r", encoding="utf-8") as f:
            saved = json.load(f)

        assert saved.get("items", {}).get(test_id) == name, (
            "查询结果没有正确写入 cn_items.json"
        )
        print(f"[通过] JSON 缓存写入: ID={test_id}")

        # 四、屏蔽网络，验证本次运行内的缓存命中
        item_database.requests.get = blocked_get
        try:
            cached_name = item_database.get_item_name(int(test_id))
            assert cached_name == name
            print(
                f"[通过] 本次运行内缓存命中: "
                f"ID={test_id}，名称={cached_name}"
            )
        finally:
            item_database.requests.get = original_get

    print("===== Atlas CN 数据库验收完成 =====")


if __name__ == "__main__":
    main()
