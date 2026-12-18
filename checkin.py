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
from item_database import get_cached_item_names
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


def log(msg: str) -> None:
    """带时间戳的单行日志，同时保留原始消息供通知报告使用。"""
    _LOG_MESSAGES.append(str(msg))
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def log_cb(msg: str) -> None:
    """传给 fgo_cn 的日志回调。"""
    log(msg)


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


def summarize(payload: dict) -> str:
    """从 TopLogin 完整快照提取御主资料、登录信息和资源库存。"""
    lines = []
    cache = payload.get("cache") or {}
    replaced = cache.get("replaced") or {}
    updated = cache.get("updated") or {}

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

    if user_login:
        lines.append(
            f"连续登录：{user_login.get('seqLoginCount', '?')} 天 / "
            f"累计登录：{user_login.get('totalLoginCount', '?')} 天"
        )

    # 合并完整快照与增量更新，updated 中的同 ID 记录优先。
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

    if isinstance(user_items, list) and user_items:
        item_ids = [
            str(item.get("itemId"))
            for item in user_items
            if isinstance(item, dict) and item.get("itemId") is not None
        ]

        item_names = get_cached_item_names(item_ids)

        # 只展示通知需要的资源，不输出几千条普通素材。
        resource_keywords = (
            "呼符",
            "圣晶片",
            "黄金果实",
            "白银果实",
            "青铜果实",
            "青苹果",
            "蓝苹果",
            "树苗",
            "白方块",
            "圣杯",
            "稀有魔力棱镜",
            "友情点",
        )

        resource_lines = []
        for item in user_items:
            if not isinstance(item, dict):
                continue

            item_id = str(item.get("itemId", ""))
            item_name = item_names.get(item_id)

            if not item_name:
                continue

            if not any(word in item_name for word in resource_keywords):
                continue

            try:
                num = int(item.get("num") or 0)
            except (TypeError, ValueError):
                continue

            resource_lines.append((item_name, num))

        if resource_lines:
            lines.append("")
            lines.append("资源库存：")
            for item_name, num in sorted(resource_lines):
                lines.append(f"  {item_name}：{num}")
        else:
            lines.append("")
            lines.append("资源库存：Atlas 本地缓存暂未匹配到目标物品")

    for resp in payload.get("response") or []:
        if not isinstance(resp, dict):
            continue

        success = resp.get("success") or {}

        for key, title in (
            ("seqLoginBonus", "签到奖励"),
            ("campaignbonus", "活动奖励"),
        ):
            bonus = success.get(key)
            if not bonus:
                continue

            for entry in bonus:
                if not isinstance(entry, dict):
                    continue

                message = entry.get("message") or entry.get("name") or ""
                if message:
                    lines.append(f"{title}：{message}")

                for item in entry.get("items") or []:
                    if isinstance(item, dict):
                        lines.append(
                            f"  - {item.get('name', '未知物品')} "
                            f"×{item.get('num', 0)}"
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


def main() -> int:
    try:
        auth, from_env = load_auth()
    except FileNotFoundError:
        log(f"找不到 {AUTH_FILE} 且未设置 FGO_AUTH_JSON, 请先运行  python login_qr.py  扫码登录")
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
    except fgo_cn.FgoError as exc:
        log(f"签到失败: {exc}")
        return 1
    except Exception as exc:
        log(f"网络或解析错误: {type(exc).__name__}: {exc}")
        return 1
    finally:
        if changed:
            save_auth(auth, from_env)

    print()
    print("===== 签到成功 =====")
    print(summarize(payload))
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
            summary=summarize(payload),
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
