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
    """按服务器时间和每日刷新时刻判断免费次数。"""
    if record is None:
        return True, "尚无使用记录"
    try:
        free_draw_at = int(record.get("freeDrawAt") or 0)
    except (TypeError, ValueError):
        return False, "freeDrawAt 数据异常"
    if free_draw_at <= 0:
        return True, "尚无有效使用时间"
    server_day = datetime.fromtimestamp(
        server_time - refresh_hour * 3600, timezone
    ).date()
    draw_day = datetime.fromtimestamp(
        free_draw_at - refresh_hour * 3600, timezone
    ).date()
    if draw_day > server_day:
        return False, "freeDrawAt 晚于当前周期，安全跳过"
    if draw_day == server_day:
        return False, f"本周期已使用（{draw_day}）"
    return True, f"免费次数可用（上次使用：{draw_day}）"


def _gacha_open_status(gacha, server_time):
    """
    根据 Atlas CN 卡池数据判断开放状态。
    True=开放，False=未开放或已结束，None=缺少有效时间数据。
    openedAt/closedAt 为 0 时按无时间边界处理。
    """
    if not isinstance(gacha, dict):
        return None
    if "openedAt" not in gacha or "closedAt" not in gacha:
        return None
    try:
        opened_at = int(gacha.get("openedAt") or 0)
        closed_at = int(gacha.get("closedAt") or 0)
    except (TypeError, ValueError):
        return None
    if opened_at > 0 and server_time < opened_at:
        return False
    if closed_at > 0 and server_time > closed_at:
        return False
    return True


def is_gacha_active(gacha, server_time):
    """供卡池诊断与自动召唤管理共用的开放状态判断。"""
    return _gacha_open_status(gacha, server_time) is True


def get_due_pools(payload, atlas_records=None, log_cb=print):
    """只返回 Atlas CN 确认当前开放、且免费次数可用的卡池。"""
    cache = payload.get("cache") or {}
    log_cb("===== 限时友情池及剧情池免费召唤 =====")
    try:
        server_time = int(cache["serverTime"])
    except (KeyError, TypeError, ValueError):
        log_cb("活动免费召唤状态检查异常：缺少有效服务器时间")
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
    if not isinstance(atlas_records, list) or not atlas_records:
        log_cb(
            "活动免费召唤状态检查异常：Atlas CN 卡池数据不可用，"
            "为避免尝试已结束的卡池，本次跳过活动免费召唤"
        )
        return []

    atlas_by_id = {
        str(item.get("id")): item
        for item in atlas_records
        if isinstance(item, dict) and item.get("id") is not None
    }
    user_records = _user_gacha_records(payload)
    due = []
    active_count = 0
    pools = config.get("pools")
    if not isinstance(pools, list):
        log_cb("活动配置中的 pools 格式错误")
        return []

    for pool in pools:
        if not isinstance(pool, dict) or not pool.get("enabled", False):
            continue
        try:
            free_draw_flag = int(pool.get("free_draw_flag") or 0)
        except (TypeError, ValueError):
            log_cb(f"活动免费召唤配置错误：free_draw_flag 无效，卡池 {pool.get('id')}")
            continue
        if free_draw_flag != 1:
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

        atlas_gacha = atlas_by_id.get(str(gacha_id))
        if atlas_gacha is None:
            log_cb(
                f"活动免费召唤状态检查异常：Atlas CN 未找到卡池 "
                f"ID={gacha_id}（{pool.get('name') or gacha_id}）"
            )
            continue
        open_status = _gacha_open_status(atlas_gacha, server_time)
        if open_status is None:
            log_cb(
                f"活动免费召唤状态检查异常：Atlas CN 卡池 "
                f"ID={gacha_id} 缺少有效 openedAt/closedAt"
            )
            continue
        if not open_status:
            # 尚未开放或已经结束的卡池不进入免费次数检查和通知。
            continue

        active_count += 1
        record = user_records.get(str(gacha_id))
        available, reason = _is_free_available(
            record, server_time, refresh_hour, timezone
        )
        name = pool.get("name") or str(gacha_id)
        if available:
            log_cb(f"[待执行] {name}：{reason}")
            due.append(pool)
        else:
            log_cb(f"[跳过] {name}：{reason}")

    friend_test_order = {19: 0, 14: 1, 15: 2, 16: 3, 17: 4, 18: 5}
    due.sort(
        key=lambda pool: (
            0 if pool.get("kind") == "friend" else 1,
            friend_test_order.get(int(pool["id"]), 100 + int(pool["id"])),
        )
    )
    log_cb(f"当前开放活动免费召唤卡池：{active_count} 个")
    log_cb(f"本次待执行活动免费召唤：{len(due)} 个")
    return due
