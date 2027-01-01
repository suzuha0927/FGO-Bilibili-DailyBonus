
# -*- coding: utf-8 -*-
"""FGO 国服物品名称数据库。

优先读取本地缓存；缓存没有对应 ID 时查询 Atlas Academy CN API。
查询失败不影响礼物领取。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import requests


ATLAS_ITEM_URL = "https://api.atlasacademy.io/nice/CN/item/{}"
TIMEOUT = (5, 12)

DATA_DIR = Path(__file__).resolve().parent / "data"
DATABASE_FILE = DATA_DIR / "cn_items.json"

# Exact Atlas CN names and their player-facing inventory labels.
RESOURCE_NAME_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("呼符", ("呼符",)),
    ("圣晶片", ("圣晶片",)),
    ("金苹果", ("金苹果", "黄金果实")),
    ("银苹果", ("银苹果", "白银果实")),
    ("蓝苹果", ("蓝苹果", "青苹果", "青铜果实")),
    ("蓝苹果树苗", ("蓝苹果树苗", "青苹果树苗", "青铜树苗")),
    ("白方块", ("白方块", "纯净棱镜")),
    ("圣杯", ("圣杯",)),
    ("友情点", ("友情点",)),
)

_RESOURCE_NAME_TO_LABEL = {
    alias: label
    for label, aliases in RESOURCE_NAME_ALIASES
    for alias in aliases
}

# Verified CN mappings are authoritative over restored Actions cache contents.
VERIFIED_ITEM_NAMES: dict[str, str] = {
    "4": "友情点",
    "11": "圣晶片",
    "16": "圣晶片",
    "46": "纯净棱镜",
    "100": "黄金果实",
    "101": "白银果实",
    "103": "青铜树苗",
    "104": "青铜果实",
    "7999": "圣杯",
    "4001": "呼符",
}

RESOURCE_ITEM_ID_TO_LABEL = {
    item_id: _RESOURCE_NAME_TO_LABEL[name]
    for item_id, name in VERIFIED_ITEM_NAMES.items()
    if name in _RESOURCE_NAME_TO_LABEL
}


def _load_database() -> dict[str, Any]:
    if not DATABASE_FILE.exists():
        return {"items": dict(VERIFIED_ITEM_NAMES)}

    try:
        with DATABASE_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"items": dict(VERIFIED_ITEM_NAMES)}

    if isinstance(data, dict) and isinstance(data.get("items"), dict):
        items = data["items"]
        merged_items = {**items, **VERIFIED_ITEM_NAMES}
        if merged_items != items:
            data["items"] = merged_items
            _save_database(data)
        return data

    return {"items": dict(VERIFIED_ITEM_NAMES)}


def _save_database(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    temp_file = DATABASE_FILE.with_suffix(".tmp")
    with temp_file.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")

    os.replace(temp_file, DATABASE_FILE)


def _extract_name(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None

    # Atlas Nice Item 正常响应直接包含 name。
    if payload.get("name"):
        return str(payload["name"])

    # 兼容可能出现的包装结构。
    for key in ("item", "data", "result"):
        value = payload.get(key)
        if isinstance(value, dict) and value.get("name"):
            return str(value["name"])

    return None


def get_cached_item_names(item_ids: list[int | str]) -> dict[str, str]:
    """只从本地 Atlas 缓存批量读取物品名称，不触发网络请求。

    >>> from unittest.mock import patch
    >>> simulated_cache = {
    ...     "items": {
    ...         "SIM-TICKET": "呼符",
    ...         "SIM-EMPTY": "",
    ...         "SIM-INVALID": 123,
    ...     }
    ... }
    >>> with patch("item_database._load_database", return_value=simulated_cache):
    ...     get_cached_item_names(["SIM-TICKET", "SIM-EMPTY", "SIM-INVALID", "MISSING"])
    {'SIM-TICKET': '呼符'}
    """
    database = _load_database()
    items = database.get("items") or {}

    result = {}
    for item_id in item_ids:
        key = str(item_id)
        name = items.get(key)
        if isinstance(name, str) and name:
            result[key] = name

    return result


def get_resource_inventory(
    user_items: list[dict[str, Any]],
    item_names: dict[str, str],
) -> list[tuple[str, int]]:
    """从本地名称缓存中按精确名称提取目标资源库存。

    名称通过精确白名单匹配，避免把名字相似的活动道具归为目标资源。
    doctest 使用的 SIM-* ID 和名称仅为内存中的模拟数据，不会写入正式缓存。

    >>> simulated_names = {
    ...     "SIM-TICKET": "呼符",
    ...     "SIM-FRAGMENT": "圣晶片",
    ...     "SIM-GOLD-APPLE": "黄金果实",
    ...     "SIM-SILVER-APPLE": "银苹果",
    ...     "SIM-BLUE-APPLE": "青铜果实",
    ...     "SIM-APPLE-SAPLING": "青铜树苗",
    ...     "SIM-WHITE-CUBE": "纯净棱镜",
    ...     "SIM-GRAIL": "圣杯",
    ...     "SIM-FRIEND-POINT": "友情点",
    ...     "SIM-EVENT": "呼符活动兑换券",
    ...     "SIM-RARE-PRISM": "稀有魔力棱镜",
    ...     "SIM-RED-COPPER-APPLE": "赤铜果实",
    ...     "SIM-OLD-FRUIT": "悠久果实",
    ... }
    >>> simulated_items = [
    ...     {"itemId": item_id, "num": index}
    ...     for index, item_id in enumerate(simulated_names, start=1)
    ... ]
    >>> get_resource_inventory(simulated_items, simulated_names)
    [('呼符', 1), ('圣晶片', 2), ('金苹果', 3), ('银苹果', 4), ('蓝苹果', 5), ('蓝苹果树苗', 6), ('白方块', 7), ('圣杯', 8), ('友情点', 9)]
    """
    inventory: dict[str, int] = {}

    for item in user_items:
        if not isinstance(item, dict) or item.get("itemId") is None:
            continue

        name = item_names.get(str(item["itemId"]))
        if not isinstance(name, str):
            continue

        label = _RESOURCE_NAME_TO_LABEL.get(name.strip())
        if label is None:
            continue

        try:
            quantity = int(item.get("num") or 0)
        except (TypeError, ValueError):
            continue

        inventory[label] = inventory.get(label, 0) + quantity

    return [
        (label, inventory[label])
        for label, _aliases in RESOURCE_NAME_ALIASES
        if label in inventory
    ]


def get_item_name(item_id: int, log_cb=None) -> str:
    """根据 Atlas CN 物品 ID 获取中文名称，并缓存结果。"""

    item_id = int(item_id)
    key = str(item_id)

    database = _load_database()
    items = database["items"]

    cached_name = items.get(key)
    if isinstance(cached_name, str) and cached_name:
        return cached_name

    try:
        response = requests.get(
            ATLAS_ITEM_URL.format(item_id),
            timeout=TIMEOUT,
        )
        response.raise_for_status()

        name = _extract_name(response.json())
        if not name:
            raise ValueError("Atlas 响应中没有物品名称")

        items[key] = name
        _save_database(database)

        if log_cb:
            log_cb(f"物品数据库新增: {name} (ID={item_id})")

        return name

    except Exception as exc:
        if log_cb:
            log_cb(f"物品名称查询失败: ID={item_id}, {exc}")

        return f"未知物品 (ID: {item_id})"

ATLAS_SVT_URL = "https://api.atlasacademy.io/nice/CN/svt/{}"


def get_gacha_object_name(
    object_type: int,
    object_id: int,
    log_cb=None,
) -> str:
    """根据 FGO 召唤结果类型和对象 ID 查询 Atlas CN 名称。"""

    try:
        object_type = int(object_type)
        object_id = int(object_id)
    except (TypeError, ValueError):
        return f"未知召唤对象 (type={object_type}, ID={object_id})"

    # 当前已通过真实召唤响应样本核实：
    # type=1 对应 Atlas SVT 对象，包括礼装、经验卡等。
    # 其他类型尚未核实，不擅自猜测接口。
    if object_type != 1:
        if log_cb:
            log_cb(
                f"暂不支持的召唤对象类型: "
                f"type={object_type}, ID={object_id}"
            )
        return f"未知召唤对象 (type={object_type}, ID={object_id})"

    database = _load_database()
    gacha_objects = database.setdefault("gacha_objects", {})
    key = f"{object_type}:{object_id}"

    cached_name = gacha_objects.get(key)
    if isinstance(cached_name, str) and cached_name:
        return cached_name

    try:
        response = requests.get(
            ATLAS_SVT_URL.format(object_id),
            timeout=TIMEOUT,
        )
        response.raise_for_status()

        name = _extract_name(response.json())
        if not name:
            raise ValueError("Atlas 响应中没有召唤对象名称")

        gacha_objects[key] = name
        _save_database(database)

        if log_cb:
            log_cb(
                f"召唤对象数据库新增: {name} (ID={object_id})"
            )

        return name

    except Exception as exc:
        if log_cb:
            log_cb(
                f"召唤对象名称查询失败: "
                f"type={object_type}, ID={object_id}, {exc}"
            )

        return f"未知召唤对象 (ID: {object_id})"

ATLAS_ITEM_EXPORT_URL = (
    "https://api.atlasacademy.io/export/CN/nice_item.json"
)


def get_item_names(
    item_ids: list[int | str],
    log_cb=None,
) -> dict[str, str]:
    """批量从 Atlas CN 完整物品数据中获取名称并缓存。"""

    database = _load_database()
    items = database.setdefault("items", {})

    requested_ids = {str(item_id) for item_id in item_ids}

    # 只查询本地缓存中没有名称的 ID。
    missing_ids = {
        item_id
        for item_id in requested_ids
        if not isinstance(items.get(item_id), str)
        or not items[item_id]
    }

    if not missing_ids:
        return {
            item_id: items[item_id]
            for item_id in requested_ids
        }

    try:
        if log_cb:
            log_cb(
                f"Atlas CN 批量查询："
                f"{len(missing_ids)} 个 ID 未命中本地缓存"
            )

        response = requests.get(
            ATLAS_ITEM_EXPORT_URL,
            timeout=(10, 60),
        )
        response.raise_for_status()

        payload = response.json()

        if not isinstance(payload, list):
            raise ValueError("Atlas 物品导出数据格式错误")

        added = {}

        for entry in payload:
            if not isinstance(entry, dict):
                continue

            item_id = entry.get("id")
            name = entry.get("name")

            if item_id is None:
                continue

            key = str(item_id)

            if key not in missing_ids:
                continue

            if not isinstance(name, str) or not name:
                continue

            items[key] = name
            added[key] = name

        if added:
            _save_database(database)

        if log_cb:
            log_cb(
                f"Atlas CN 批量查询完成："
                f"新增 {len(added)} 个名称，"
                f"仍有 {len(missing_ids) - len(added)} 个未匹配"
            )

    except Exception as exc:
        if log_cb:
            log_cb(
                f"Atlas CN 批量查询失败："
                f"{type(exc).__name__}: {exc}"
            )

    return {
        item_id: items[item_id]
        for item_id in requested_ids
        if isinstance(items.get(item_id), str)
        and items[item_id]
    }

# Atlas Academy GiftType values, verified against atlasacademy/fgo-game-data-api.
# https://github.com/atlasacademy/fgo-game-data-api/blob/master/app/schemas/gameenums.py
ATLAS_GIFT_TYPE_NAMES: dict[int, str] = {
    1: "从者",
    2: "道具",
    3: "友情点",
    4: "御主经验值",
    5: "概念礼装",
    6: "活动从者加入",
    7: "活动从者获取",
    8: "任务奖励图标",
    9: "灵衣开放资格",
    10: "灵衣",
    11: "指令纹章",
    12: "活动点数加成",
    13: "活动棋盘代币",
    14: "活动指令辅助",
    15: "活动肖像",
    16: "战斗道具",
    17: "特权",
    18: "职阶技能",
}

ATLAS_GIFT_OBJECT_ENDPOINTS: dict[int, str] = {
    1: "servant",
    5: "equip",
    6: "servant",
    7: "servant",
    11: "CC",
}


def get_gift_object_name(
    gift_type: int | str,
    object_id: int | str,
    log_cb=None,
) -> str:
    """按 FGO GiftType 将礼物对象映射到正确的 Atlas CN 数据接口。

    item 类礼物使用 item 数据；从者、礼装和指令纹章使用各自接口。
    暂无独立名称接口的特殊礼物仍显示明确类型和对象 ID，不隐藏领取结果。
    """
    try:
        gift_type = int(gift_type)
        object_id = int(object_id)
    except (TypeError, ValueError):
        return f"未知礼物对象 (type={gift_type}, ID={object_id})"

    if gift_type == 2:
        return get_item_name(object_id, log_cb=log_cb)

    if gift_type == 16:
        # 战斗道具在 Atlas NiceItem 中有对应条目时，直接使用其名称。
        return get_item_name(object_id, log_cb=log_cb)

    if gift_type == 3:
        return "友情点"

    if gift_type == 4:
        return "御主经验值"

    endpoint = ATLAS_GIFT_OBJECT_ENDPOINTS.get(gift_type)
    if endpoint:
        database = _load_database()
        gift_objects = database.setdefault("gift_objects", {})
        cache_key = f"{gift_type}:{object_id}"
        cached_name = gift_objects.get(cache_key)

        if isinstance(cached_name, str) and cached_name:
            return cached_name

        try:
            response = requests.get(
                f"https://api.atlasacademy.io/nice/CN/{endpoint}/{object_id}",
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            name = _extract_name(response.json())

            if not name:
                raise ValueError("Atlas 响应中没有 name")

            gift_objects[cache_key] = name
            _save_database(database)

            if log_cb:
                log_cb(
                    f"Atlas CN 礼物名称新增: {name} "
                    f"(type={gift_type}, ID={object_id})"
                )
            return name

        except Exception as exc:
            if log_cb:
                log_cb(
                    f"Atlas CN 礼物名称查询失败: "
                    f"type={gift_type}, ID={object_id}, {exc}"
                )

    type_name = ATLAS_GIFT_TYPE_NAMES.get(
        gift_type,
        f"未知礼物类型 {gift_type}",
    )
    if object_id:
        return f"{type_name} (ID: {object_id})"
    return type_name
