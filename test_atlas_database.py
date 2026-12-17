
# -*- coding: utf-8 -*-
"""Atlas Academy CN 物品数据库独立验收。"""

import json
import item_database


def main():
    db_file = item_database.DATABASE_FILE

    print("===== Atlas CN 数据库验收开始 =====")

    # 测试一：确认现有缓存可以读取，且不需要网络。
    original_get = item_database.requests.get

    def blocked_get(*args, **kwargs):
        raise AssertionError("缓存命中测试不应该发起网络请求")

    item_database.requests.get = blocked_get
    try:
        name = item_database.get_item_name(9570300)
        assert name == "英灵结晶·明星之芙芙", (
            f"已有缓存名称不正确: {name}"
        )
        print(f"[通过] 缓存读取: ID=9570300，名称={name}")
    finally:
        item_database.requests.get = original_get

    # 测试二：确保测试 ID 尚未存在于缓存。
    with db_file.open("r", encoding="utf-8") as f:
        database = json.load(f)

    test_id = "4001"
    if test_id in database.get("items", {}):
        raise RuntimeError(
            "测试 ID 4001 已在缓存中，无法验证 API 未命中查询。"
        )

    print(f"[开始] Atlas CN 在线查询: ID={test_id}")

    # 测试三：在线查询并写入缓存。
    name = item_database.get_item_name(int(test_id), print)

    assert name and not name.startswith("未知物品"), (
        f"Atlas 查询未得到有效名称: {name}"
    )
    print(f"[通过] Atlas 在线查询: ID={test_id}，名称={name}")

    # 测试四：确认结果确实写入 JSON 文件。
    with db_file.open("r", encoding="utf-8") as f:
        saved = json.load(f)

    assert saved.get("items", {}).get(test_id) == name, (
        "查询结果没有正确写入 cn_items.json"
    )
    print(f"[通过] 缓存写入: ID={test_id}")

    # 测试五：屏蔽网络，再次查询，确认直接命中缓存。
    item_database.requests.get = blocked_get
    try:
        cached_name = item_database.get_item_name(int(test_id))
        assert cached_name == name
        print(f"[通过] 二次缓存命中: ID={test_id}，名称={cached_name}")
    finally:
        item_database.requests.get = original_get

    print("===== Atlas CN 数据库验收全部通过 =====")


if __name__ == "__main__":
    main()
