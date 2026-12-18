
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


def _load_database() -> dict[str, Any]:
    if not DATABASE_FILE.exists():
        return {"items": {}}

    try:
        with DATABASE_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass

    return {"items": {}}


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
    """只从本地 Atlas 缓存批量读取物品名称，不触发网络请求。"""
    database = _load_database()
    items = database.get("items") or {}

    result = {}
    for item_id in item_ids:
        key = str(item_id)
        name = items.get(key)
        if isinstance(name, str) and name:
            result[key] = name

    return result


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
