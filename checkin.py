
# -*- coding: utf-8 -*-
"""FGO B服每日签到: 执行 toplogin 并输出账号/奖励摘要。

用法:
    python checkin.py           # 读取 auth.json (本地) 或环境变量 FGO_AUTH_JSON (CI)

token 剩余有效期不足 30 天时自动刷新;
凭据有变化时会写回 auth.json (本地) 或生成 updated_auth.json (CI, 供更新 secret)。
"""
import json
import os
import sys
import time

import fgo_cn
from item_database import (
    RESOURCE_ITEM_ID_TO_LABEL,
    RESOURCE_NAME_ALIASES,
    get_item_names,
    get_resource_inventory,
)
from notification.report import write_report

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

AUTH_FILE = "auth.json"
UPDATED_FILE = "updated_auth.json"
REFRESH_THRESHOLD = 30 * 86400  # 剩余不足 30 天则刷新

_START = time.time()
_LOG_MESSAGES = []

SEVEN_DAY_LOGIN_REWARDS = {
    1: (
        "友情点 ×2000",
        "素材兑换券 ×1",
        "英灵结晶·明星之芙芙 ALL阶★3（HP）×1",
    ),
    2: (
        "圣晶石 ×1",
        "素材兑换券 ×1",
        "英灵结晶·太阳之芙芙 ALL阶★3（ATK）×1",
    ),
    3: (
        "睿智的业火 ALL★5（SSR）×1",
        "素材兑换券 ×1",
        "英灵结晶·明星之芙芙 ALL阶★3（HP）×1",
    ),
    4: (
        "圣晶石 ×1",
        "素材兑换券 ×1",
        "英灵结晶·太阳之芙芙 ALL阶★3（ATK）×1",
    ),
    5: (
        "睿智的业火 ALL★5（SSR）×2",
        "素材兑换券 ×1",
        "兽之足迹 ×1",
    ),
    6: (
        "圣晶石 ×2",
        "素材兑换券 ×1",
        "英灵结晶·流星之芙芙 ALL阶★4（HP）×1",
    ),
    7: (
        "呼符 ×1",
        "素材兑换券 ×1",
        "英灵结晶·日轮之芙芙 ALL阶★4（ATK）×1",
    ),
}

SEVEN_DAY_LOGIN_RULES = (
    "※登录中断，或者登录达7天后，将从第1天重新开始。",
    "※连续登录奖励于每日4:00发放。",
)


def log(msg: str) -> None:
    """带时间戳的单行日志，同时保留原始消息供通知报告使用。"""
    _LOG_MESSAGES.append(str(msg))
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def log_cb(msg: str) -> None:
    """传给 fgo_cn 的日志回调。"""
    log(msg)


def _write_failure_report() -> None:
    """任务提前失败时，仍生成只包含失败原因的通知报告。"""
    try:
        write_report(
            summary="",
            log_messages=_LOG_MESSAGES,
            apple=None,
            elapsed=time.time() - _START,
        )
    except Exception as exc:
        log(f"失败通知报告生成失败: {type(exc).__name__}: {exc}")


def _write_maintenance_report(message: str) -> bool:
    """服务器维护时生成独立的通知报告；返回是否写入成功。"""

    content = (
        "【FGO 每日任务结果】\n\n"
        "【服务器维护】\n"
        "本次签到跳过，未执行后续游戏操作。\n"
        f"{message}\n"
    )

    try:
        with open("notification_report.txt", "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as exc:
        log(f"维护通知报告生成失败: {type(exc).__name__}: {exc}")
        return False

    return True


def load_auth() -> tuple[dict, bool]:
    """返回 (auth, from_env)。"""
    env = os.environ.get("FGO_AUTH_JSON", "").strip().lstrip("﻿")
    if env:
        return json.loads(env), True
    with open(AUTH_FILE, encoding="utf-8") as f:
        return json.load(f), False


def save_auth(auth: dict, from_env: bool) -> None:
    if from_env:
        with open(UPDATED_FILE, "w", encoding="utf-8") as f:
            json.dump(auth, f, ensure_ascii=False, indent=2)
    else:
        with open(AUTH_FILE, "w", encoding="utf-8") as f:
            json.dump(auth, f, ensure_ascii=False, indent=2)


def _format_resource_inventory_lines(
    user_items: list[dict],
    item_names: dict[str, str],
    *,
    complete_snapshot: bool | None = None,
    snapshot_available: bool = True,
    friend_point: int | None = None,
) -> list[str]:
    """格式化资源数量；只有显式确认完整时才报告资源未出现。

    >>> lines = _format_resource_inventory_lines(
    ...     [{"itemId": "SIM-TICKET", "num": 5},
    ...      {"itemId": "SIM-EVENT", "num": 9}],
    ...     {"SIM-TICKET": "呼符", "SIM-EVENT": "呼符活动兑换券"},
    ...     complete_snapshot=False,
    ... )
    >>> next(line for line in lines if line.startswith("  呼符："))
    '  呼符：5'
    >>> next(line for line in lines if line.startswith("  圣晶片："))
    '  圣晶片：快照完整性未知'
    >>> lines[-1]
    '  当前只有 updated 增量；未出现的资源库存状态未知'
    >>> lines = _format_resource_inventory_lines([], {}, complete_snapshot=True)
    >>> next(line for line in lines if line.startswith("  金苹果："))
    '  金苹果：完整快照已证实但未出现'
    """
    inventory_items = [
        item for item in user_items
        if str(item.get("itemId")) != "4"
    ]
    inventory = get_resource_inventory(inventory_items, item_names)
    lines = ["", "资源库存："]

    inventory_by_name = dict(inventory)
    aliases_by_label = dict(RESOURCE_NAME_ALIASES)
    unrecognized_labels = set()
    for item in user_items:
        if not isinstance(item, dict) or item.get("itemId") is None:
            continue
        item_id = str(item["itemId"])
        expected_label = RESOURCE_ITEM_ID_TO_LABEL.get(item_id)
        if expected_label is None:
            continue
        name = item_names.get(item_id)
        if (
            not isinstance(name, str)
            or name.strip() not in aliases_by_label[expected_label]
        ):
            unrecognized_labels.add(expected_label)

    for resource_name, _aliases in RESOURCE_NAME_ALIASES:
        if resource_name == "友情点":
            if friend_point is not None:
                lines.append(f"  友情点：{friend_point}")
            else:
                lines.append("  友情点：未知")
            continue
        if resource_name in inventory_by_name:
            value = str(inventory_by_name[resource_name])
            if resource_name in unrecognized_labels:
                value += "（另有目标 ID 出现但名称无法识别，数量可能不完整）"
            lines.append(f"  {resource_name}：{value}")
        elif resource_name in unrecognized_labels:
            lines.append(f"  {resource_name}：目标 ID 出现但名称无法识别")
        elif complete_snapshot is True:
            lines.append(f"  {resource_name}：完整快照已证实但未出现")
        else:
            lines.append(f"  {resource_name}：快照完整性未知")

    if not snapshot_available:
        lines.append("  TopLogin 未返回 userItem 快照")
    elif complete_snapshot is False:
        lines.append(
            "  当前只有 updated 增量；未出现的资源库存状态未知"
        )

    return lines


def _uncached_item_ids(
    user_items: list[dict],
    item_names: dict[str, str],
) -> list[str]:
    return sorted(
        {
            str(item["itemId"])
            for item in user_items
            if (
                isinstance(item, dict)
                and item.get("itemId") is not None
                and str(item["itemId"]) not in item_names
            )
        },
        key=lambda item_id: (
            (0, int(item_id)) if item_id.isdigit() else (1, item_id)
        ),
    )


def _get_friend_point(replaced: dict, updated: dict) -> int | None:
    """合并 tblUserGame，并返回最新可靠的 friendPoint；不读取 weekFriendPoint。"""
    records_by_user = {}

    for section in (replaced, updated):
        records = section.get("tblUserGame") or []
        if not isinstance(records, list):
            continue

        for record in records:
            if not isinstance(record, dict):
                continue

            user_id = record.get("userId")
            key = str(user_id) if user_id not in (None, "") else "__unknown_user__"
            records_by_user[key] = {
                **records_by_user.get(key, {}),
                **record,
            }

    for record in records_by_user.values():
        if "friendPoint" in record:
            try:
                return int(record["friendPoint"])
            except (TypeError, ValueError):
                continue

    return None


def summarize(payload: dict, diagnostic_cb=None) -> str:
    """从 TopLogin 数据提取御主资料、登录信息和资源库存。"""
    lines = []
    cache = payload.get("cache") or {}
    replaced = cache.get("replaced") or {}
    updated = cache.get("updated") or {}
    if not isinstance(replaced, dict):
        replaced = {}
    if not isinstance(updated, dict):
        updated = {}

    def first_record(section, key):
        records = section.get(key) or []
        if isinstance(records, list) and records:
            return records[0] if isinstance(records[0], dict) else {}
        return {}

    def merged_record(key):
        return {
            **first_record(replaced, key),
            **first_record(updated, key),
        }

    user_game = merged_record("userGame")
    user_login = merged_record("userLogin")

    if user_game:
        name = user_game.get("name", "?")
        level = user_game.get("lv", "?")
        friend_code = user_game.get("friendCode", "?")

        lines.append(f"御主：{name} Lv.{level}")
        lines.append(f"好友 ID：{friend_code}")

        lines.append(
            f"圣晶石：{user_game.get('stone', '?')} "
            f"（免费 {user_game.get('freeStone', '?')} / "
            f"付费 {user_game.get('chargeStone', '?')}）"
        )

        lines.append(f"QP：{user_game.get('qp', '?')}")
        lines.append(
            f"魔力棱镜：{user_game.get('mana', '?')} / "
            f"稀有魔力棱镜：{user_game.get('rarePri', '?')}"
        )

        try:
            # ap_state reads cache.replaced, so pass it the merged userGame snapshot.
            ap_cache = dict(cache)
            ap_replaced = dict(replaced)
            ap_replaced["userGame"] = [user_game]
            ap_cache["replaced"] = ap_replaced
            ap_payload = {**payload, "cache": ap_cache}
            ap = fgo_cn.ap_state(ap_payload)
            lines.append(f"当前 AP：{ap['ap']}/{ap['act_max']}")
        except Exception:
            lines.append("当前 AP：暂时无法解析")


    # 连续登录统计与七日签到周期分别读取。
    if user_login:
        lines.append(
            f"连续登录：{user_login.get('seqLoginCount', '?')} 天 / "
            f"累计登录：{user_login.get('totalLoginCount', '?')} 天"
        )

    # 从 TopLogin 的 response[].success.seqLoginBonus
    # 获取服务器实际返回的七日签到天数及当日奖励。
    seq_login_bonus = None

    for resp in payload.get("response") or []:
        if not isinstance(resp, dict):
            continue

        success = resp.get("success")
        if not isinstance(success, dict):
            continue

        bonus_list = success.get("seqLoginBonus")
        if not isinstance(bonus_list, list):
            continue

        seq_login_bonus = next(
            (
                entry
                for entry in bonus_list
                if isinstance(entry, dict)
            ),
            None,
        )

        if seq_login_bonus is not None:
            break

    if seq_login_bonus is not None:
        try:
            cycle_day = int(seq_login_bonus.get("num"))
        except (TypeError, ValueError):
            cycle_day = None

        if cycle_day is not None and 1 <= cycle_day <= 7:
            lines.append(f"本次签到周期：第{cycle_day}天 / 7天")
        else:
            lines.append("本次签到周期：服务器已返回数据，但天数无法解析")

        reward_items = seq_login_bonus.get("items")

        if isinstance(reward_items, list) and reward_items:
            lines.append("本次规则奖励：")

            for item in reward_items:
                if not isinstance(item, dict):
                    continue

                if item.get("num") is None:
                    continue

                item_name = item.get("name") or "未知物品"

                lines.append(
                    f"- {item_name} ×{item['num']}"
                )
        else:
            lines.append("本次规则奖励：服务器未返回奖励明细")

    else:
        lines.append("本次签到周期：无法确认（未找到 seqLoginBonus）")
        lines.append("本次规则奖励：周期天数无法确认")

    lines.append("七日签到规则：")
    lines.extend(
        f"  {rule}"
        for rule in SEVEN_DAY_LOGIN_RULES
    )


    replaced_items = replaced.get("userItem")
    updated_items = updated.get("userItem")
    has_replaced_item_list = isinstance(replaced_items, list)
    has_updated_item_records = isinstance(updated_items, list)

    # 合并完整快照与增量更新，同一 itemId 仅保留一条，updated 字段优先。
    user_items_by_id = {}
    for section in (replaced, updated):
        records = section.get("userItem") or []
        if not isinstance(records, list):
            continue

        for item in records:
            if not isinstance(item, dict) or item.get("itemId") is None:
                continue

            item_id = str(item["itemId"])
            user_items_by_id[item_id] = {
                **user_items_by_id.get(item_id, {}),
                **item,
            }

    user_items = list(user_items_by_id.values())
    friend_point = _get_friend_point(replaced, updated)
    if has_replaced_item_list or has_updated_item_records:
        item_ids = [
            str(item["itemId"])
            for item in user_items
            if item.get("itemId") is not None
        ]
        item_names = get_item_names(item_ids)

        if diagnostic_cb is not None:
            resolved_ids = sorted(
                item_names,
                key=lambda item_id: (
                    (0, int(item_id))
                    if item_id.isdigit()
                    else (1, item_id)
                ),
            )

            if resolved_ids:
                diagnostic_cb(
                    f"Atlas CN 库存物品名称映射："
                    f"成功 {len(resolved_ids)} 项\n"
                    + "\n".join(
                        f"{item_id}：{item_names[item_id]}"
                        for item_id in resolved_ids
                    )
                )

            uncached_ids = _uncached_item_ids(
                user_items,
                item_names,
            )

            if uncached_ids:
                diagnostic_cb(
                    f"Atlas CN 仍未匹配："
                    f"{len(uncached_ids)} 项\n"
                    + ", ".join(uncached_ids)
                )
        lines.extend(
            _format_resource_inventory_lines(
                user_items,
                item_names,
                complete_snapshot=True if has_replaced_item_list else False,
                friend_point=friend_point,
            )
        )
    else:
        lines.extend(
            _format_resource_inventory_lines(
                [],
                {},
                complete_snapshot=None,
                snapshot_available=False,
                friend_point=friend_point,
            )
        )

    today_friend_point = None
    actual_login_bonus_found = False
    campaign_bonus_found = False

    for resp in payload.get("response") or []:
        if not isinstance(resp, dict):
            continue

        success = resp.get("success") or {}
        if not isinstance(success, dict):
            continue

        # 今日获得的友情点，与当前友情点总库存分开显示。
        if "addFriendPoint" in success:
            try:
                today_friend_point = int(success["addFriendPoint"])
            except (TypeError, ValueError):
                pass

        for key, title in (
            ("seqLoginBonus", "本次实际领取"),
            ("campaignbonus", "活动奖励"),
        ):
            bonus = success.get(key)
            if not isinstance(bonus, list) or not bonus:
                continue

            for entry in bonus:
                if not isinstance(entry, dict):
                    continue

                message = entry.get("message") or entry.get("name") or ""
                if message:
                    lines.append(f"{title}：{message}")
                    if key == "seqLoginBonus":
                        actual_login_bonus_found = True
                    else:
                        campaign_bonus_found = True

                items = entry.get("items")
                if isinstance(items, list):
                    for item in items:
                        if not isinstance(item, dict) or item.get("num") is None:
                            continue
                        lines.append(
                            f"  - {item.get('name', '未知物品')} "
                            f"×{item['num']}"
                        )
                        if key == "seqLoginBonus":
                            actual_login_bonus_found = True
                        else:
                            campaign_bonus_found = True

    if today_friend_point is not None:
        lines.append(f"今日获得友情点：+{today_friend_point}")
    else:
        lines.append("今日获得友情点：未从 TopLogin 响应中获取")

    if not actual_login_bonus_found:
        lines.append(
            "本次实际领取：未找到可展示的独立签到奖励明细"
        )

    if not campaign_bonus_found:
        lines.append(
            "活动奖励：未找到可展示的活动奖励明细"
        )

    server_time = cache.get("serverTime")
    if server_time:
        lines.append(
            "服务器时间：" +
            time.strftime(
                "%Y-%m-%d %H:%M:%S",
                time.localtime(int(server_time))
            )
        )

    return "\n".join(lines) if lines else "未解析到账号信息"



def _login_value_schema(value, depth=0):
    """生成不包含实际字段值的 JSON 结构快照。"""
    if depth >= 10:
        return {"type": type(value).__name__, "truncated": True}

    if isinstance(value, dict):
        return {
            "type": "object",
            "fields": {
                str(key): _login_value_schema(item, depth + 1)
                for key, item in value.items()
            },
        }

    if isinstance(value, list):
        shapes = []
        seen = set()

        for item in value[:1000]:
            shape = _login_value_schema(item, depth + 1)
            marker = json.dumps(
                shape,
                ensure_ascii=False,
                sort_keys=True,
            )

            if marker not in seen:
                seen.add(marker)
                shapes.append(shape)

            if len(shapes) >= 20:
                break

        return {
            "type": "array",
            "length": len(value),
            "sampled_items": min(len(value), 1000),
            "item_shapes": shapes,
        }

    if value is None:
        return {"type": "null"}

    if isinstance(value, bool):
        return {"type": "boolean"}

    if isinstance(value, (int, float)):
        return {"type": "number"}

    if isinstance(value, str):
        return {"type": "string"}

    return {"type": type(value).__name__}


def write_login_schema(payload):
    """写入脱敏后的登录响应结构，不保存原始字段值。"""
    schema = {
        "_description": (
            "脱敏结构快照：仅包含字段名称、数据类型和数组结构，"
            "不包含原始字段值。"
        ),
        "schema": _login_value_schema(payload),
    }

    with open("login.json", "w", encoding="utf-8") as file:
        json.dump(
            schema,
            file,
            ensure_ascii=False,
            indent=2,
        )

def main() -> int:
    try:
        auth, from_env = load_auth()
    except FileNotFoundError:
        log(f"找不到 {AUTH_FILE} 且未设置 FGO_AUTH_JSON, 请先运行  python login_qr.py  扫码登录")
        _write_failure_report()
        return 1

    try:
        apple_num = max(0, int(os.environ.get("FGO_APPLE_NUM") or 0))
    except ValueError:
        apple_num = 0
    raw_min_ap = (os.environ.get("FGO_APPLE_AP_MIN") or "40").strip().lower()
    if raw_min_ap in ("max", "full", "满"):
        apple_min_ap = -1  # -1 = AP 满了才合成
        ap_min_txt = "max(AP满了才合成)"
    else:
        try:
            apple_min_ap = max(0, int(raw_min_ap))
        except ValueError:
            apple_min_ap = 40
        ap_min_txt = str(apple_min_ap)
    log(f"开始签到: 御主={auth.get('nickname', '?')} 平台={auth.get('platform', 'android_bili')} "
        f"苹果合成={'关' if apple_num <= 0 else f'{apple_num}个/阈值{ap_min_txt}'}")

    changed = False
    remaining = int(auth.get("expires_at") or 0) - time.time()

    if remaining <= 60:
        log("B站 access_token 已过期, 请重新运行  python login_qr.py  扫码")
        _write_failure_report()
        return 1

    if remaining < REFRESH_THRESHOLD and auth.get("refresh_token"):
        log(f"token 剩余 {remaining / 86400:.0f} 天, 执行自动刷新…")
        try:
            new = fgo_cn.refresh_access_token(auth["access_token"], auth["refresh_token"])
        except fgo_cn.FgoError as exc:
            log(f"自动刷新失败(将继续用现有 token 尝试签到): {exc}")
        else:
            auth.update(new)
            changed = True
            log("刷新成功, 新有效期 180 天")
    else:
        log(f"token 剩余有效期 {remaining / 86400:.0f} 天")


    try:
        payload, apple = fgo_cn.toplogin(
            access_token=auth["access_token"],
            mid=int(auth["mid"]),
            username=auth.get("username") or "master",
            nickname=auth["nickname"],
            device_id=auth["device_id"],
            platform_id=auth.get("platform", "android_bili"),
            apple_num=apple_num,
            apple_min_ap=apple_min_ap,
            log_cb=log_cb,
        )

        try:
            write_login_schema(payload)
            log_cb("已生成脱敏登录结构文件 login.json")
        except Exception as exc:
            log_cb(f"生成 login.json 失败，不影响签到流程：{exc}")

    except fgo_cn.FgoMaintenanceError as exc:
        log(f"服务器维护中，本次签到跳过：{exc}")
        if not _write_maintenance_report(str(exc)):
            log("维护通知报告未能生成，本次任务标记为失败。")
            return 1
        return 0

    except fgo_cn.FgoError as exc:
        log(f"签到失败: {exc}")
        _write_failure_report()
        return 1
    except Exception as exc:
        log(f"网络或解析错误: {type(exc).__name__}: {exc}")
        _write_failure_report()
        return 1
    finally:
        if changed:
            save_auth(auth, from_env)


    print()
    print("===== 签到成功 =====")
    summary = summarize(payload)
    print(summary)
    if apple is not None:
        if apple.get("ap_before") is not None:
            tail = f" (AP {apple['ap_before']}" + (
                f"→{apple['ap_after']})" if apple.get("ap_after") is not None else ")")
        else:
            tail = ""
        if apple["converted"]:
            print(f"苹果合成: {apple['converted']} 个 ({apple['name']}){tail}")
        elif apple["errors"] and "未达合成阈值" in apple["errors"][0]:
            eta = apple.get("eta_seconds")
            eta_txt = ""
            if eta:
                h, m = divmod(round(eta / 60), 60)
                eta_txt = f", 约 {h}小时{m}分钟后达到阈值" if h else f", 约{m}分钟后达到阈值"
            print(f"苹果合成: 跳过, {apple['errors'][0]}{eta_txt}")
        else:
            print(f"苹果合成: 未完成 ({'; '.join(apple['errors']) or '未知原因'}){tail}")
    elapsed = time.time() - _START
    log(f"完成, 耗时 {elapsed:.1f}s")

    try:
        write_report(
            summary=summary,
            log_messages=_LOG_MESSAGES,
            apple=apple,
            elapsed=elapsed,
        )
        log("详细通知报告生成成功")
    except Exception as exc:
        log(f"详细通知报告生成失败: {type(exc).__name__}: {exc}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
