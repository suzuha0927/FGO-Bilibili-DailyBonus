# -*- coding: utf-8 -*-
"""限时免费召唤活动管理。"""

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


CONFIG_FILE = Path(__file__).with_name("events.json")


def _user_gacha_records(payload):
    """按记录顺序合并 userGacha，updated 字段覆盖 replaced。"""
    cache = payload.get("cache") or {}
    result = {}

    for section in ("replaced", "updated"):
        data = cache.get(section) or {}
        records = data.get("userGacha") or []

        if not isinstance(records, list):
            continue

        for record in records:
            if not isinstance(record, dict):
                continue

            gacha_id = record.get("gachaId")
            if gacha_id not in (None, ""):
                merged = result.setdefault(str(gacha_id), {})
                merged.update(record)

    return result


def _is_free_available(record, server_time, refresh_hour, timezone):
    """
    判断每日免费次数。

    没有 userGacha 记录或 freeDrawAt 为 0：
    视为尚未使用，允许执行。

    已有记录：
    按配置的每日刷新时刻比较日期。
    """
    if record is None:
        return True, "尚无使用记录"

    try:
        free_draw_at = int(record.get("freeDrawAt") or 0)
    except (TypeError, ValueError):
        return False, "freeDrawAt 数据异常"

    if free_draw_at <= 0:
        return True, "尚无有效使用时间"

    server_day = datetime.fromtimestamp(
        server_time - refresh_hour * 3600,
        timezone,
    ).date()

    draw_day = datetime.fromtimestamp(
        free_draw_at - refresh_hour * 3600,
        timezone,
    ).date()

    if draw_day > server_day:
        return False, "freeDrawAt 晚于当前周期，安全跳过"

    if draw_day == server_day:
        return False, f"本周期已使用（{draw_day}）"

    return True, f"免费次数可用（上次使用：{draw_day}）"


def get_due_pools(payload, log_cb=print):
    """返回本次应该执行的活动免费召唤池。"""
    cache = payload.get("cache") or {}

    try:
        server_time = int(cache["serverTime"])
    except (KeyError, TypeError, ValueError):
        log_cb("活动免费召唤跳过：缺少有效服务器时间")
        return []

    try:
        with CONFIG_FILE.open("r", encoding="utf-8") as f:
            config = json.load(f)
    except Exception as exc:
        log_cb(f"活动免费召唤配置读取失败：{exc}")
        return []

    timezone_name = config.get("timezone") or "Asia/Shanghai"

    try:
        timezone = ZoneInfo(timezone_name)
    except Exception:
        log_cb(f"活动免费召唤配置错误：时区 {timezone_name}")
        return []

    user_records = _user_gacha_records(payload)
    due = []

    log_cb("===== 限时友情池及剧情池免费召唤 =====")

    pools = config.get("pools")
    if not isinstance(pools, list):
        log_cb("活动配置中的 pools 格式错误")
        return []

    for pool in pools:
        if not isinstance(pool, dict):
            continue

        if not pool.get("enabled", False):
            continue

        if int(pool.get("free_draw_flag") or 0) != 1:
            continue

        try:
            gacha_id = int(pool["id"])
            refresh_hour = int(pool.get("refresh_hour", 0))
            num = int(pool["num"])
        except (KeyError, TypeError, ValueError):
            log_cb("发现无效活动配置，跳过")
            continue

        if num not in (1, 10):
            log_cb(f"[{pool.get('name', gacha_id)}] 次数配置异常，跳过")
            continue

        starts_at = pool.get("starts_at")
        ends_at = pool.get("ends_at")

        if starts_at is not None and server_time < int(starts_at):
            continue

        if ends_at is not None and server_time > int(ends_at):
            continue

        record = user_records.get(str(gacha_id))

        available, reason = _is_free_available(
            record,
            server_time,
            refresh_hour,
            timezone,
        )

        name = pool.get("name") or str(gacha_id)

        if available:
            log_cb(f"[待执行] {name}：{reason}")
            due.append(pool)
        else:
            log_cb(f"[跳过] {name}：{reason}")

        # 优先测试与已成功抓包的 ID18 结构最接近的 ID19。
    friend_test_order = {
        19: 0,
        14: 1,
        15: 2,
        16: 3,
        17: 4,
        18: 5,
    }

    due.sort(
        key=lambda pool: (
            0 if pool.get("kind") == "friend" else 1,
            friend_test_order.get(
                int(pool["id"]),
                100 + int(pool["id"]),
            ),
        )
    )

    log_cb(f"本次待执行活动免费召唤：{len(due)} 个")
    return due
