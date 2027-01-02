# -*- coding: utf-8 -*-
"""FGO 国服(B服) 登录/签到协议实现。

链路: gamedata(member) -> logintomembercenter -> login -> toplogin
协议参考(公开研究):
  - Chaldea  https://github.com/chaldea-center/chaldea (AGPL-3.0)
  - fgo-cn-toplogin-extractor  https://github.com/AkatuRegumi/fgo-cn-toplogin-extractor (AGPL-3.0)
仅供个人账号使用。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import OrderedDict
from typing import Any
from urllib.parse import unquote

import requests

from item_database import (
    get_gift_object_name,
    get_gacha_object_name,
    get_item_names,
)
from free_gacha.manager import get_due_pools, is_gacha_active

# ---- B站 TV 端 OAuth(扫码登录用) ----
TV_APPKEY = "4409e2ce8ffd12b8"
TV_APPSEC = "59b43e04ad6965f34319062b478f83dd"
TV_AUTH_URL = "https://passport.bilibili.com/x/passport-tv-login/qrcode/auth_code"
TV_POLL_URL = "https://passport.bilibili.com/x/passport-tv-login/qrcode/poll"
BILI_NAV_URL = "https://api.bilibili.com/x/web-interface/nav"

# ---- FGO 国服元数据 ----
CHALDEA_GAMETOP_URLS = (
    "https://data.chaldea.center/gametop.json",
    "https://data-cn.chaldea.center/gametop.json",
)
FGO_CONFIG_URL = "https://static.biligame.com/config/fgo.config.js"

DEVELOPMENT_AUTH_CODE = "aK8mTxBJCwZyxBjNJSKA5xCWL7zKtgZEQNiZmffXUbyQd5aLun"
FUNNY_KEY = "B5UI78B3486A7B48IB9AUF8E8P97CPI9"
DEFAULT_UNITY = "2022.3.62f2"
TIMEOUT = (12, 35)
APPLE_SHOP_ID = 13000000  # 主界面 AP 加号: 树苗+40AP -> 青铜果实 (shoppurchase)
APPLE_COST = 40           # 一次合成消耗 AP (另需树苗)
AP_RECOVER_SECONDS = 300  # AP 每 300 秒回复 1 点 (已实测确认)

PLATFORMS: dict[str, dict[str, Any]] = {
    "android_bili": {
        "label": "安卓 B服",
        "host": "https://le1-bili-fate.bilibiligame.net",
        "rkchannel": 24,
        "cPlat": 3,
        "uPlat": 3,
        "is_android": True,
        "os": "Android OS 7.1.2 / API-25 (N2G48C/4565141)",
        "ptype": "vivo V1938CT",
    },
    "ios_bili": {
        "label": "iOS B服",
        "host": "https://le1-ios-fate.bilibiligame.net",
        "rkchannel": 996,
        "cPlat": 2,
        "uPlat": 2,
        "is_android": False,
        "os": "iPadOS 15.2",
        "ptype": "iPad7,3",
    },
}


class FgoError(RuntimeError):
    pass

class FgoMaintenanceError(RuntimeError):
    """FGO 服务器维护状态，不属于脚本运行故障。"""
    pass

def _valid_gift_name(value: Any) -> str | None:
    """验证服务器或数据库返回的礼物名称，拒绝空值和内部占位文本。"""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or name.isdigit():
        return None
    lowered = name.casefold()
    invalid_prefixes = (
        "未知", "unknown item", "unknown gift", "unknown object",
        "title_", "msg_",
    )
    if lowered in {"null", "none", "undefined", "n/a", "nil"}:
        return None
    if any(lowered.startswith(prefix) for prefix in invalid_prefixes):
        return None
    if re.fullmatch(r"(?:id\s*[:：#]?\s*)?\d+", name, re.IGNORECASE):
        return None
    return name


def _is_material_exchange_ticket(name: str | None) -> bool:
    """按名称识别 FGO 每月素材兑换券，不依赖月份、年份或 objectId。"""
    if not name:
        return False

    normalized = re.sub(r"\s+", "", name)

    # Atlas Academy CN 当前会返回“1月兑换券(2027)”这种名称，
    # 名称本身不含“素材”二字，但它仍是需要玩家手动选择的月度素材券。
    monthly_ticket_patterns = (
        r"^(?:0?[1-9]|1[0-2])月(?:素材)?兑换券(?:[（(]\d{4}[）)])?$",
        r"^(?:0?[1-9]|1[0-2])月(?:素材)?交換券(?:[（(]\d{4}[）)])?$",
        r"^(?:0?[1-9]|1[0-2])月交換チケット(?:[（(]\d{4}[）)])?$",
    )
    if any(
        re.fullmatch(pattern, normalized, re.IGNORECASE)
        for pattern in monthly_ticket_patterns
    ):
        return True

    return any(
        marker in normalized
        for marker in ("素材兑换券", "素材交換券", "素材交換チケット")
    )


def _resolve_gift_name(
    gift_type: int,
    object_id: int,
    server_name: Any = None,
    log_cb=None,
) -> str:
    """服务器名称优先，其次本地缓存/Atlas；仍无法识别时统一返回未知物品。"""
    valid_server_name = _valid_gift_name(server_name)
    if valid_server_name:
        return valid_server_name
    try:
        fallback_name = get_gift_object_name(
            gift_type, object_id, log_cb=log_cb,
        )
    except Exception as exc:
        if log_cb:
            log_cb(
                f"礼物名称解析异常: type={gift_type}, "
                f"ID={object_id}, {type(exc).__name__}"
            )
        return "未知物品"
    return _valid_gift_name(fallback_name) or "未知物品"


def _resolve_received_gift_name(gift: dict[str, Any], log_cb=None) -> str:
    """成功领取后优先用服务器名称，其次用预解析名称；未知时再查一次缓存/Atlas。"""
    server_name = _valid_gift_name(gift.get("server_name"))
    if server_name:
        return server_name
    resolved_name = _valid_gift_name(gift.get("resolved_name"))
    if resolved_name:
        return resolved_name
    return _resolve_gift_name(
        gift["gift_type"],
        gift["object_id"],
        log_cb=log_cb,
    )


def _format_gacha_results(
    gacha_infos: list[dict[str, Any]],
    log_cb=None,
) -> str:
    """将本次召唤响应中的结果按名称合并数量。"""

    results: dict[str, int] = {}

    for info in gacha_infos:
        if not isinstance(info, dict):
            continue

        object_type = info.get("type")
        object_id = info.get("objectId")

        if object_id is None:
            continue

        try:
            quantity = int(info.get("num") or 1)
        except (TypeError, ValueError):
            quantity = 1

        if quantity <= 0:
            continue

        # 召唤响应若自带可读名称，必须优先原样保留。
        name = _valid_gift_name(info.get("name"))
        if not name:
            name = _valid_gift_name(
                get_gacha_object_name(
                    object_type,
                    object_id,
                    log_cb=log_cb,
                )
            ) or "未知物品"

        results[name] = results.get(name, 0) + quantity

    if not results:
        return "未能解析召唤结果"

    return "、".join(
        f"{name} ×{quantity}"
        for name, quantity in results.items()
    )

# ================= B站扫码授权 =================

def _sign_tv(params: dict[str, Any]) -> dict[str, str]:
    p = {k: str(v) for k, v in params.items()}
    query = "&".join(f"{k}={p[k]}" for k in sorted(p))
    p["sign"] = hashlib.md5((query + TV_APPSEC).encode("utf-8")).hexdigest()
    return p


def _passport_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
    })
    return s


def create_qr() -> tuple[str, str]:
    """申请扫码登录二维码, 返回 (auth_code, qr_url)。"""
    params = _sign_tv({"appkey": TV_APPKEY, "local_id": 0, "ts": int(time.time())})
    r = _passport_session().post(TV_AUTH_URL, data=params, timeout=TIMEOUT)
    r.raise_for_status()
    payload = r.json()
    if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
        raise FgoError(f"二维码申请失败: code={payload.get('code')} message={payload.get('message')}")
    data = payload["data"]
    auth_code, qr_url = str(data.get("auth_code") or ""), str(data.get("url") or "")
    if not auth_code or not qr_url:
        raise FgoError("二维码响应缺少 auth_code/url")
    return auth_code, qr_url


def poll_qr(auth_code: str, status_cb=None, timeout_seconds: int = 180) -> dict[str, Any]:
    """轮询扫码结果, 成功返回 {mid, username, access_token, refresh_token, expires_at}。"""
    sess = _passport_session()
    deadline = time.time() + timeout_seconds
    last_code = None
    while time.time() < deadline:
        time.sleep(2)
        params = _sign_tv({
            "appkey": TV_APPKEY, "auth_code": auth_code,
            "local_id": 0, "ts": int(time.time()),
        })
        r = sess.post(TV_POLL_URL, data=params, timeout=TIMEOUT)
        r.raise_for_status()
        result = r.json()
        code = result.get("code")
        if code != last_code:
            if status_cb:
                if code in (86039, 86101):
                    status_cb("等待扫码…")
                elif code == 86090:
                    status_cb("已扫码, 等待手机端确认…")
                elif code == 86038:
                    raise FgoError("二维码已过期, 请重试")
                elif code != 0:
                    status_cb(f"等待授权: code={code}")
            last_code = code
        if code != 0:
            continue

        payload = result.get("data")
        if not isinstance(payload, dict):
            raise FgoError("扫码成功响应缺少 data")
        token_info = payload.get("token_info") if isinstance(payload.get("token_info"), dict) else payload
        token = str(token_info.get("access_token") or "")
        refresh = str(token_info.get("refresh_token") or "")
        mid = int(token_info.get("mid") or 0)
        expires_in = int(token_info.get("expires_in") or 0)
        if not token or mid <= 0:
            raise FgoError("扫码成功但缺少 access_token/mid")

        username = ""
        cookies = {}
        ci = payload.get("cookie_info")
        if isinstance(ci, dict) and isinstance(ci.get("cookies"), list):
            cookies = {str(c["name"]): str(c["value"]) for c in ci["cookies"]
                       if isinstance(c, dict) and c.get("name")}
        if cookies:
            try:
                nav = requests.get(BILI_NAV_URL, cookies=cookies,
                                   headers={"User-Agent": "Mozilla/5.0"}, timeout=TIMEOUT)
                nd = nav.json()
                if nd.get("code") == 0:
                    username = str(nd["data"].get("uname") or "")
            except Exception:
                pass
        return {
            "mid": mid,
            "username": username,
            "access_token": token,
            "refresh_token": refresh,
            "expires_at": int(time.time()) + expires_in if expires_in > 0 else 0,
        }
    raise FgoError("等待扫码超时")


# ================= FGO 协议 =================

def refresh_access_token(access_token: str, refresh_token: str) -> dict[str, Any]:
    """刷新 B站 access_token。成功返回 {access_token, refresh_token, expires_at}。

    注意: 刷新成功后旧 token 立即失效, 调用方必须立刻保存新 token。
    """
    params = _sign_tv({
        "appkey": TV_APPKEY,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "ts": int(time.time()),
    })
    r = _passport_session().post(
        "https://passport.bilibili.com/api/oauth2/refreshToken",
        data=params, timeout=TIMEOUT,
    )
    r.raise_for_status()
    payload = r.json()
    if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
        raise FgoError(f"token 刷新失败: code={payload.get('code')} message={payload.get('message')}")
    data = payload["data"]
    return {
        "access_token": str(data["access_token"]),
        "refresh_token": str(data.get("refresh_token") or refresh_token),
        "expires_at": int(time.time()) + int(data.get("expires_in") or 0),
    }


def parse_fgo_payload(data: Any) -> dict[str, Any]:
    if isinstance(data, dict):
        return data
    if isinstance(data, bytes):
        data = data.decode("utf-8", errors="replace")
    s = str(data).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    try:
        obj = json.loads(base64.b64decode(unquote(s).strip()).decode("utf-8"))
        if isinstance(obj, dict):
            return obj
    except Exception as exc:
        raise FgoError(f"无法解码 FGO 响应: {exc}") from exc
    raise FgoError("FGO 响应不是 JSON 对象")

def _parse_maintenance_info(value: Any) -> dict[str, Any] | None:
    """解析 FGO 服务器维护信息。"""

    if isinstance(value, dict):
        return value if value.get("action") == "maintain" else None

    if not isinstance(value, str):
        return None

    raw = value.strip().strip("*").strip()

    candidates = [raw]

    if raw and not raw.startswith("{"):
        candidates.append("{" + raw + "}")

    for candidate in candidates:
        try:
            obj = json.loads(candidate)
        except (TypeError, ValueError):
            continue

        if isinstance(obj, dict) and obj.get("action") == "maintain":
            return obj

    return None


def _raise_if_maintenance(payload: dict[str, Any]) -> None:
    """识别服务器维护响应并抛出专用异常。"""

    info = _parse_maintenance_info(payload)

    if info is None:
        for item in payload.get("response") or []:
            if not isinstance(item, dict):
                continue

            info = _parse_maintenance_info(item)

            if info is None:
                info = _parse_maintenance_info(item.get("fail"))

            if info is not None:
                break

    if info is None:
        return

    title = str(info.get("title") or "服务器维护中").strip()
    detail = str(info.get("detail") or "").strip()

    message = title

    if detail:
        message += "\n" + detail

    raise FgoMaintenanceError(message)

def response_detail(payload: dict[str, Any], nid: str) -> dict[str, Any]:
    _raise_if_maintenance(payload)
  
    for item in payload.get("response") or []:
        if not isinstance(item, dict):
            continue

        if item.get("nid", "") == nid:
            code = str(item.get("resCode", ""))
            if code not in ("", "00"):
                fail = item.get("fail")
                detail = json.dumps(
                    fail,
                    ensure_ascii=False,
                    default=str,
                )[:600]
                raise FgoError(
                    f"FGO {nid or 'login'} 失败: "
                    f"resCode={code} detail={detail}"
                )

            success = item.get("success")
            return success if isinstance(success, dict) else item

    errors = []

    for item in payload.get("response") or []:
        if not isinstance(item, dict):
            continue

        code = str(item.get("resCode", ""))
        if code in ("", "00"):
            continue

        fail = item.get("fail")
        detail = json.dumps(
            fail,
            ensure_ascii=False,
            default=str,
        )[:600]

        errors.append(
            f"{item.get('nid')}:{code} fail={detail}"
        )

    raise FgoError(
        f"FGO 响应中找不到 {nid!r}, "
        f"error_details={errors}"
    )


def _is_gacha_not_open_response(payload: dict[str, Any]) -> bool:
    """只识别服务器明确返回的「指定了不在开放时间内的召唤」。"""
    for item in payload.get("response") or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("resCode", ""))
        if code in ("", "00"):
            continue
        fail = item.get("fail")
        if isinstance(fail, str):
            try:
                fail = json.loads(fail)
            except (TypeError, ValueError):
                continue
        if not isinstance(fail, dict):
            continue
        detail = str(fail.get("detail") or "")
        action = str(fail.get("action") or "")
        if action == "goto_title" and "指定了不在开放时间内的召唤" in detail:
            return True
    return False


def _response_usk(payload: dict[str, Any]) -> str | None:
    """从 ac.php 响应提取下一轮会话种子 (response[].usk 或 userGame.usk)。"""
    for item in payload.get("response") or []:
        if isinstance(item, dict) and item.get("usk"):
            return str(item["usk"])
    updated = (payload.get("cache") or {}).get("updated") or {}
    for game in updated.get("userGame") or []:
        if isinstance(game, dict) and game.get("usk"):
            return str(game["usk"])
    return None


def _next_usk(seed: str) -> str:
    """会话种子 -> 下一次请求的 usk (与 sgusk->usk 同一公式)。"""
    return hashlib.md5((FUNNY_KEY + seed).encode("utf-8")).hexdigest()
  


ATLAS_GACHA_EXPORT_URL = (
    "https://api.atlasacademy.io/export/CN/nice_gacha.json"
)
GACHA_DATABASE_FILE = (
    Path(__file__).resolve().parent / "data" / "cn_gacha.json"
)
GACHA_DATABASE_TTL = 12 * 60 * 60


def _atlas_gacha_debug_enabled() -> bool:
    return os.environ.get("FGO_DEBUG_ATLAS_GACHA", "").strip() == "1"


def _load_atlas_gacha_records(log_cb=print) -> list[dict[str, Any]] | None:
    """读取 Atlas CN 卡池数据库，12 小时更新一次。"""
    cached_records = None
    cached_at = 0

    if GACHA_DATABASE_FILE.exists():
        try:
            with GACHA_DATABASE_FILE.open("r", encoding="utf-8") as f:
                cached = json.load(f)

            if isinstance(cached, dict):
                cached_at = int(cached.get("fetched_at") or 0)
                cached_records = cached.get("records")

            if not isinstance(cached_records, list):
                cached_records = None
        except (OSError, ValueError, TypeError):
            cached_records = None

    if cached_records and time.time() - cached_at < GACHA_DATABASE_TTL:
        log_cb(f"Atlas 卡池数据库使用缓存: {len(cached_records)} 条")
        return cached_records

    try:
        response = requests.get(
            ATLAS_GACHA_EXPORT_URL,
            timeout=(10, 30),
        )
        response.raise_for_status()
        raw = response.json()

        if isinstance(raw, list):
            records = raw
        elif isinstance(raw, dict):
            records = None
            for key in ("gachas", "data", "result"):
                if isinstance(raw.get(key), list):
                    records = raw[key]
                    break

            if records is None:
                records = [
                    value for value in raw.values()
                    if isinstance(value, dict) and value.get("id") is not None
                ]
        else:
            raise ValueError("Atlas 卡池数据格式不是列表或对象")

        records = [
            item for item in records
            if isinstance(item, dict) and item.get("id") is not None
        ]

        if not records:
            raise ValueError("Atlas 卡池数据为空或结构不符合预期")

        GACHA_DATABASE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp_file = GACHA_DATABASE_FILE.with_suffix(".tmp")

        with temp_file.open("w", encoding="utf-8") as f:
            json.dump(
                {
                    "fetched_at": int(time.time()),
                    "records": records,
                },
                f,
                ensure_ascii=False,
            )
            f.write("\n")

        temp_file.replace(GACHA_DATABASE_FILE)

        log_cb(f"Atlas CN 卡池数据库更新成功: {len(records)} 条")
        return records

    except Exception as exc:
        if cached_records:
            log_cb(
                f"Atlas 卡池数据库更新失败，使用旧缓存: {exc}"
            )
            return cached_records

        log_cb(f"Atlas 卡池数据库获取失败，跳过卡池诊断: {exc}")
        return None


def _user_gacha_records(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """合并 TopLogin 的 userGacha，updated 优先于 replaced。"""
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
                result[str(gacha_id)] = record

    return result


def _diagnose_gacha_unlock_records(
    payload: dict[str, Any],
    log_cb=print,
) -> None:
    """只搜索限时友情池解锁条件涉及的任务记录，不执行任何游戏操作。"""

    target_ids = {
        "4000426",
        "93040451",
        "93040450",
        "3001009",
        "80495",
    }

    cache = payload.get("cache") or {}

    # 只检查与剧情任务、活动剧情有关的缓存。
    cache_names = (
        "userQuestInfo",
        "userQuestRecord",
        "userEventMissionFix",
        "userEventMission",
        "userEventMissionRecord",
    )

    log_cb("===== 限时友情池解锁条件诊断 =====")
    log_cb("目标条件 ID: " + ", ".join(sorted(target_ids)))

    for section in ("replaced", "updated"):
        section_data = cache.get(section) or {}

        if not isinstance(section_data, dict):
            continue

        for cache_name in cache_names:
            records = section_data.get(cache_name)

            if records is None:
                continue

            if isinstance(records, (list, dict)):
                count = len(records)
            else:
                count = 1

            log_cb(
                f"[{section}.{cache_name}] "
                f"存在，记录数量: {count}"
            )

            matches = []

            def walk(node, path):
                if isinstance(node, dict):
                    direct_hit = (
                        any(str(key) in target_ids for key in node)
                        or any(
                            isinstance(value, (str, int))
                            and str(value) in target_ids
                            for value in node.values()
                        )
                    )

                    if direct_hit:
                        matches.append((path, node))

                    for key, value in node.items():
                        walk(value, f"{path}.{key}")

                elif isinstance(node, list):
                    for index, value in enumerate(node):
                        walk(value, f"{path}[{index}]")

            walk(records, cache_name)

            if not matches:
                log_cb("  未找到目标 ID 对应的直接记录")
                continue

            # 限制输出量，避免再次产生几百行日志。
            log_cb(f"  命中记录: {len(matches)} 条")

            for path, record in matches[:15]:
                detail = json.dumps(
                    record,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    default=str,
                )

                if len(detail) > 700:
                    detail = detail[:700] + "...(截断)"

                log_cb(f"  路径: {path}")
                log_cb(f"  内容: {detail}")

            if len(matches) > 15:
                log_cb(
                    f"  另有 {len(matches) - 15} 条记录未展开"
                )

    log_cb("===== 解锁条件诊断结束 =====")


def _gacha_is_story_pool(gacha: dict[str, Any]) -> bool:
    """识别剧情召唤池，不把普通圣晶石卡池纳入诊断。"""
    if str(gacha.get("type") or "").lower() != "stone":
        return False

    name = str(gacha.get("name") or "").strip().lower()

    keywords = (
        "剧情召唤",
        "剧情卡池",
        "ストーリー召喚",
        "story summon",
        "story gacha",
    )
    return any(keyword in name for keyword in keywords)


def _gacha_is_active(gacha: dict[str, Any], server_time: int) -> bool:
    """兼容原诊断入口，统一使用免费召唤管理器的 Atlas 时间判断。"""
    return is_gacha_active(gacha, server_time)


def _format_free_draw_status(
    record: dict[str, Any] | None,
    server_time: int,
    refresh_hour: int,
    pool_type: str,
) -> str:
    if record is None:
        return "TopLogin 未返回该卡池的账号状态记录"

    try:
        free_draw_at = int(record.get("freeDrawAt"))
    except (TypeError, ValueError):
        return "缺少有效 freeDrawAt，无法判断"

    if free_draw_at <= 0:
        return "freeDrawAt 为 0，尚无足够数据判断"

    # 将刷新时刻作为每日周期边界。
    server_day = (
        datetime.fromtimestamp(
            server_time - refresh_hour * 3600,
            ZoneInfo("Asia/Shanghai"),
        ).date()
    )
    draw_day = (
        datetime.fromtimestamp(
            free_draw_at - refresh_hour * 3600,
            ZoneInfo("Asia/Shanghai"),
        ).date()
    )

    if draw_day > server_day:
        return f"时间异常：记录日期 {draw_day} 晚于当前周期 {server_day}"

    if draw_day == server_day:
        return f"本周期已使用（{draw_day}）"

    if pool_type == "story":
        return (
            f"按每日 04:00 刷新规则推算：可能可用"
            f"（上次使用 {draw_day}，需实测确认）"
        )

    return f"本日免费次数可用（上次使用 {draw_day}）"


def diagnose_gacha_pools(
    payload: dict[str, Any],
    log_cb=print,
) -> None:
    """只诊断当前开放的友情点召唤池和剧情召唤池，不执行抽卡。"""
    cache = payload.get("cache") or {}

    try:
        server_time = int(cache["serverTime"])
    except (KeyError, TypeError, ValueError):
        log_cb("卡池诊断跳过：TopLogin 缺少有效 serverTime")
        return

    tz = ZoneInfo("Asia/Shanghai")
    server_dt = datetime.fromtimestamp(server_time, tz)

    log_cb("===== 友情池及剧情池免费次数诊断 =====")
    log_cb(f"服务器时间：{server_dt:%Y-%m-%d %H:%M:%S}")

    atlas_records = _load_atlas_gacha_records(log_cb)
    if atlas_records is None:
        log_cb("===== 卡池诊断结束（缺少卡池主数据）=====")
        return

    user_records = _user_gacha_records(payload)

    _diagnose_gacha_unlock_records(payload, log_cb)

    targets = []
    for gacha in atlas_records:
        gacha_type = str(gacha.get("type") or "")
        is_friend = gacha_type == "friendPoint"
        is_story = _gacha_is_story_pool(gacha)

        if not (is_friend or is_story):
            continue

        if not _gacha_is_active(gacha, server_time):
            continue

        targets.append((gacha, "friend" if is_friend else "story"))

    targets.sort(
        key=lambda item: (
            0 if item[1] == "friend" else 1,
            int(item[0].get("id") or 0),
        )
    )

    friend_count = 0
    story_count = 0

    for gacha, pool_type in targets:
        gacha_id = str(gacha.get("id"))
        name = str(gacha.get("name") or "未命名卡池")
        record = user_records.get(gacha_id)

        if pool_type == "friend":
            friend_count += 1
            label = "友情点召唤"
            refresh_hour = 0
        else:
            story_count += 1
            label = "剧情召唤"
            refresh_hour = 4

        status = _format_free_draw_status(
            record,
            server_time,
            refresh_hour,
            pool_type,
        )

        log_cb(f"[{label}] {name}")
        log_cb(f"  gachaId: {gacha_id}")
        log_cb(f"  Atlas type: {gacha.get('type')}")
        log_cb(f"  freeDrawFlag: {gacha.get('freeDrawFlag')}")


        if record is None:
            log_cb(f"  免费状态: {status}")
        else:
            log_cb(f"  num: {record.get('num')}")
            log_cb(f"  tenNum: {record.get('tenNum')}")
            log_cb(f"  freeDrawAt: {record.get('freeDrawAt')}")
            log_cb(f"  status: {record.get('status')}")
            log_cb(f"  免费状态: {status}")

    log_cb(
        f"识别结果：友情点召唤 {friend_count} 个，"
        f"剧情召唤 {story_count} 个"
    )

    if friend_count == 0:
        log_cb("提示：没有识别到当前开放的友情点召唤池")

    if story_count == 0:
        log_cb(
            "提示：没有通过卡池名称识别到当前开放的剧情召唤池；"
            "暂不把普通圣晶石卡池误判为剧情池"
        )

    log_cb("===== 卡池诊断结束 =====")

def _friend_gacha_record(payload: dict[str, Any]) -> dict[str, Any] | None:
    """从 TopLogin 缓存中读取常驻友情池 gachaId=1 的记录。"""
    cache = payload.get("cache") or {}

    for section in ("replaced", "updated"):
        data = cache.get(section) or {}
        records = data.get("userGacha") or []

        if not isinstance(records, list):
            continue

        for record in records:
            if (
                isinstance(record, dict)
                and str(record.get("gachaId")) == "1"
            ):
                return record

    return None


def _friend_gacha_free_status(
    payload: dict[str, Any],
) -> tuple[bool, str]:
    """按游戏服务器日期判断常驻友情池当天是否尚有免费十连。"""
    cache = payload.get("cache") or {}

    try:
        server_time = int(cache["serverTime"])
    except (KeyError, TypeError, ValueError):
        return False, "缺少有效服务器时间，安全跳过"

    record = _friend_gacha_record(payload)
    if record is None:
        return False, "缺少常驻友情池状态记录，安全跳过"

    try:
        free_draw_at = int(record["freeDrawAt"])
        if free_draw_at <= 0:
            raise ValueError("freeDrawAt 无效")
    except (KeyError, TypeError, ValueError):
        return False, "freeDrawAt 无效，安全跳过"

    tz = ZoneInfo("Asia/Shanghai")
    server_date = datetime.fromtimestamp(server_time, tz).date()
    draw_date = datetime.fromtimestamp(free_draw_at, tz).date()

    if draw_date > server_date:
        return False, (
            f"freeDrawAt 日期 {draw_date} 晚于服务器日期 "
            f"{server_date}，数据异常，安全跳过"
        )

    if draw_date == server_date:
        return False, f"今天已使用免费十连（{draw_date}），跳过"

    return True, (
        f"免费十连可用：上次使用日期 {draw_date}，"
        f"服务器日期 {server_date}"
    )

def _purchase_result(payload: dict[str, Any]) -> dict[str, Any]:
    """解析 shoppurchase 响应 (错误响应 nid 可能不是 purchase, 实测为 "0")。"""
    items = [x for x in payload.get("response") or [] if isinstance(x, dict)]
    for item in items:
        if item.get("nid") == "purchase":
            code = str(item.get("resCode", ""))
            success = item.get("success") or {}
            return {
                "ok": code in ("", "00"),
                "code": code,
                "name": str(success.get("purchaseName") or ""),
                "num": int(success.get("PurchaseNum") or 0),
                "fail": item.get("fail") or {},
            }
    for item in items:
        code = str(item.get("resCode", ""))
        if code not in ("", "00"):
            fail = item.get("fail") or {}
            detail = " ".join(str(fail.get("detail") or fail.get("message") or "").split())
            return {"ok": False, "code": code, "name": "", "num": 0,
                    "fail": detail or fail or "未知错误"}
    return {"ok": False, "code": "missing", "name": "", "num": 0,
            "fail": "响应中找不到结果"}


def ap_state(payload: dict[str, Any]) -> dict[str, int]:
    """从 toplogin/shoppurchase 响应计算 AP 状态。

    公式(已用游戏内显示标定, 2026-09-26, actMax=141 时显示 14, 公式给出 14):
        AP = actMax - ceil((actRecoverAt - serverTime) / 300)
    actRecoverAt 为 AP 回满时刻; 已回满(actRecoverAt<=now)时 AP=actMax。
    返回 {ap, act_max, act_recover_at, server_time}。
    """
    cache = payload.get("cache") or {}
    server_time = int(cache.get("serverTime") or time.time())
    replaced = cache.get("replaced") or {}
    game = (replaced.get("userGame") or [{}])[0] if replaced.get("userGame") else {}
    act_max = int(game.get("actMax") or 0)
    recover_at = int(game.get("actRecoverAt") or 0)
    if act_max <= 0:
        raise FgoError("响应中缺少 actMax, 无法计算 AP")
    if recover_at <= server_time:
        ap = act_max
    else:
        delta = recover_at - server_time
        ap = act_max - -(-delta // AP_RECOVER_SECONDS)  # ceil
        ap = max(0, ap)
    return {"ap": ap, "act_max": act_max, "act_recover_at": recover_at,
            "server_time": server_time}


def fetch_game_top(log_cb=print) -> dict[str, Any]:
    last_exc: Exception | None = None

    for index, url in enumerate(CHALDEA_GAMETOP_URLS, start=1):
        started = time.perf_counter()

        try:
            r = requests.get(url, timeout=TIMEOUT)
            r.raise_for_status()
            cn = r.json().get("CN")

            elapsed = time.perf_counter() - started

            if isinstance(cn, dict):
                log_cb(
                    f"[版本元数据] Chaldea 地址 {index}/"
                    f"{len(CHALDEA_GAMETOP_URLS)} 获取成功，"
                    f"耗时 {elapsed:.2f}s"
                )

                config_started = time.perf_counter()

                try:
                    rr = requests.get(FGO_CONFIG_URL, timeout=TIMEOUT)

                    m = re.search(
                        r"FateGO_(\d+\.\d+\.\d+)_",
                        rr.text,
                    ) or re.search(
                        r'"latest_version"\s*:\s*"(\d+\.\d+\.\d+)"',
                        rr.text,
                    )

                    config_elapsed = time.perf_counter() - config_started

                    if m:
                        cn["appVer"] = m.group(1)
                        log_cb(
                            f"[版本元数据] Bilibili 配置获取完成，"
                            f"耗时 {config_elapsed:.2f}s，"
                            f"appVer={m.group(1)}"
                        )
                    else:
                        log_cb(
                            f"[版本元数据] Bilibili 配置未提取到版本号，"
                            f"耗时 {config_elapsed:.2f}s，"
                            f"HTTP {rr.status_code}"
                        )

                except Exception as exc:
                    config_elapsed = time.perf_counter() - config_started
                    log_cb(
                        f"[版本元数据] Bilibili 配置请求失败，"
                        f"耗时 {config_elapsed:.2f}s，"
                        f"{type(exc).__name__}: {exc}"
                    )

                return cn

            log_cb(
                f"[版本元数据] Chaldea 地址 {index}/"
                f"{len(CHALDEA_GAMETOP_URLS)} "
                f"未找到 CN 数据，耗时 {elapsed:.2f}s"
            )

        except Exception as exc:
            elapsed = time.perf_counter() - started
            last_exc = exc

            log_cb(
                f"[版本元数据] Chaldea 地址 {index}/"
                f"{len(CHALDEA_GAMETOP_URLS)} 请求失败，"
                f"耗时 {elapsed:.2f}s，"
                f"{type(exc).__name__}: {exc}"
            )

    raise FgoError(f"无法获取国服版本元数据: {last_exc}")


def _game_headers(unity_ver: str, platform: dict[str, Any]) -> dict[str, str]:
    if platform["is_android"]:
        ua = f"UnityPlayer/{unity_ver} (UnityWebRequest/1.0, libcurl/8.10.1-DEV)"
    else:
        ua = "fatego/20 CFNetwork/1327.0.4 Darwin/21.2.0"
    return {
        "Content-Type": "application/x-www-form-urlencoded",
        "Connection": "keep-alive",
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "X-Unity-Version": unity_ver,
        "User-Agent": ua,
    }


def toplogin(access_token: str, mid: int, username: str, nickname: str,
             device_id: str, platform_id: str = "android_bili",
             apple_num: int = 0, apple_min_ap: int = 0, log_cb=print) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """执行完整登录链, 返回 (toplogin 响应 payload, 苹果合成结果 apple_num=0 时为 None)。"""
    platform = PLATFORMS[platform_id]
    cn = fetch_game_top(log_cb=log_cb)
    app_ver = str(cn.get("appVer") or "").strip()
    data_ver = int(cn.get("dataVer") or 0)
    unity_ver = str(cn.get("unityVer") or DEFAULT_UNITY)
    if not app_ver or data_ver <= 0:
        raise FgoError(f"版本元数据异常: {cn}")

    host = platform["host"]
    rkchannel, cplat, uplat = platform["rkchannel"], platform["cPlat"], platform["uPlat"]
    os_name, ptype = platform["os"], platform["ptype"]
    log_cb(f"连接 {platform['label']}, 当前版本 FGO {app_ver}")

    sess = requests.Session()
    headers = _game_headers(unity_ver, platform)
    app_start = time.monotonic() - 30.0

    def post(url, form):
        r = sess.post(url, data=form, headers=headers, timeout=TIMEOUT)
        r.raise_for_status()
        return r

    # 1/4 gamedata
    log_cb("1/4 获取 gamedata…")
    member = OrderedDict([
        ("deviceid", ""), ("t", "22360"), ("v", "1.0.1"), ("s", "1"),
        ("mac", "00000000000000E0"), ("os", ""), ("ptype", ""), ("imei", "aaaaa"),
        ("username", "lv9999"), ("type", "login"), ("password", "111111"),
        ("rksdkid", "1"), ("rkchannel", rkchannel), ("cPlat", cplat), ("uPlat", uplat),
        ("appVer", app_ver), ("dateVer", data_ver), ("lastAccessTime", int(time.time())),
        ("developmentAuthCode", DEVELOPMENT_AUTH_CODE), ("idempotencyKey", str(uuid.uuid4())),
        ("version", data_ver), ("dataVer", data_ver),
    ])
    s = response_detail(parse_fgo_payload(post(f"{host}//rongame_beta/rgfate/60_member/member.php", member).text), "gamedata")
    data_ver = int(s.get("version", data_ver))
    date_ver = data_ver

    # 2/4 B站授权校验
    log_cb("2/4 验证 Bilibili 授权…")
    lm = OrderedDict([
        ("deviceid", ""), ("t", "22360"), ("v", "1.0.1"), ("s", "1"),
        ("mac", "00000000000000E0"), ("os", ""), ("ptype", ""), ("imei", "aaaaa"),
        ("rksdkid", "1"), ("username", username),
    ])
    if platform["is_android"]:
        lm["bundleid"] = "com.bilibili.fatego"
    lm.update(OrderedDict([
        ("type", "token"), ("rkuid", mid), ("access_token", access_token),
        ("rkchannel", rkchannel), ("cPlat", cplat), ("uPlat", uplat),
        ("appVer", app_ver), ("dateVer", data_ver), ("lastAccessTime", int(time.time())),
        ("developmentAuthCode", DEVELOPMENT_AUTH_CODE), ("idempotencyKey", str(uuid.uuid4())),
        ("version", data_ver), ("dataVer", data_ver),
    ]))
    s = response_detail(parse_fgo_payload(post(f"{host}/rongame_beta/rgfate/60_member/logintomembercenter.php", lm).text), "login_to_membercenter")
    rguid, rgusk = str(s["rguid"]), str(s["rgusk"])
    data_ver = int(s.get("dataVer", data_ver))
    date_ver = int(s.get("dateVer", data_ver))
    time.sleep(2)

    # 3/4 建立游戏会话
    log_cb("3/4 建立 FGO 会话…")
    gl = OrderedDict([
        ("deviceid", device_id), ("os", os_name), ("ptype", ptype),
        ("rgsid", 1001), ("rguid", rguid), ("rgusk", rgusk), ("idfa", ""),
        ("v", "1.0.1"), ("mac", "0"), ("imei", ""), ("type", "login"),
        ("nickname", nickname), ("rkchannel", rkchannel), ("cPlat", cplat), ("uPlat", uplat),
        ("assetbundleFolder", ""), ("appVer", app_ver), ("dateVer", date_ver),
        ("lastAccessTime", int(time.time())), ("developmentAuthCode", DEVELOPMENT_AUTH_CODE),
        ("idempotencyKey", str(uuid.uuid4())), ("userAgent", 1), ("t", 20399),
        ("s", 1), ("rksdkid", 1), ("dataVer", data_ver),
    ])
    s = response_detail(parse_fgo_payload(post(f"{host}/rongame_beta/rgfate/60_1001/login.php", gl).text), "")
    sguid = str(s["sguid"])
    sgtype = s.get("sgtype", 2)
    sgtag = str(s.get("sgtag", ""))
    resolved_nickname = str(s.get("nickname") or nickname)
    usk = hashlib.md5((FUNNY_KEY + str(s["sgusk"])).encode("utf-8")).hexdigest()
    time.sleep(5)

    # 4/4 toplogin (即每日签到)
    log_cb("4/4 TopLogin 签到…")
    client_local = time.monotonic() - app_start
    url = (f"{host}/rongame_beta/rgfate/60_1001/ac.php"
           f"?_userId={sguid}&_key=toplogin&_clientLocalTime={client_local:.5f}")
    form = OrderedDict([
        ("nickname", resolved_nickname), ("sgtype", sgtype), ("sgtag", sgtag),
        ("ac", "action"), ("key", "toplogin"), ("deviceid", device_id),
        ("os", os_name), ("ptype", ptype), ("usk", usk), ("umk", ""),
        ("rgsid", 1001), ("rkchannel", rkchannel), ("cPlat", cplat), ("uPlat", uplat),
        ("userId", sguid), ("appVer", app_ver), ("dateVer", date_ver),
        ("lastAccessTime", int(time.time())), ("developmentAuthCode", DEVELOPMENT_AUTH_CODE),
        ("idempotencyKey", str(uuid.uuid4())), ("userAgent", 1), ("dataVer", data_ver),
    ])
    payload = parse_fgo_payload(post(url, form).text)
    response_detail(payload, "login")
    log_cb("TopLogin 完成")

    # 初始化本轮会话 usk。礼物领取和苹果合成共用同一条会话链。
    seed = _response_usk(payload)
    if seed:
        usk = _next_usk(seed)
    else:
        log_cb("提示: toplogin 响应未含 usk 种子, 暂时沿用登录阶段 usk")
      
                  
    # 5/7 可选: 自动领取普通礼物
    present_box = (
        (payload.get("cache") or {})
        .get("replaced", {})
        .get("userPresentBox", [])
    )

    if not isinstance(present_box, list):
        log_cb("礼物领取跳过: TopLogin 未返回有效礼物列表")
        present_box = []

    present_gifts = []
    seen_present_ids = set()
    skipped_present = 0

    for gift in present_box:
        if not isinstance(gift, dict):
            continue

        present_id = gift.get("presentId")
        if present_id in (None, ""):
            continue

        try:
            present_id = int(present_id)
            gift_type = int(gift.get("giftType") or 0)
            object_id = int(gift.get("objectId") or 0)
            num = int(gift.get("num") or 0)
        except (TypeError, ValueError):
            continue

        # 服务器返回的有效名称优先；仅对道具类礼物在领取前解析名称，
        # 以便动态识别每月更新 ID 的素材兑换券。
        server_name = _valid_gift_name(gift.get("name"))
        resolved_name = server_name

        if gift_type == 2 and not resolved_name:
            resolved_name = _resolve_gift_name(
                gift_type,
                object_id,
                server_name=server_name,
                log_cb=log_cb,
            )

        if gift_type == 2 and _is_material_exchange_ticket(resolved_name):
            skipped_present += 1
            log_cb(
                f"礼物 {present_id} 跳过：{resolved_name} ×{num}"
                "（素材兑换券，需手动选择）"
            )
            continue

        if present_id in seen_present_ids:
            continue

        seen_present_ids.add(present_id)

        log_cb(
            f"礼物检查: presentId={present_id}, giftType={gift_type}, "
            f"objectId={object_id}, 数量={num}, "
            f"名称={resolved_name or '待解析'}"
        )

        present_gifts.append({
            "present_id": present_id,
            "gift_type": gift_type,
            "object_id": object_id,
            "num": num,
            "server_name": server_name,
            "resolved_name": resolved_name,
        })

    present_received = 0
    present_failed = 0
    present_unknown = 0
    present_attempted = 0
    received_gifts = []

    if present_gifts:
        log_cb(
            f"礼物盒发现 {len(present_gifts)} 件可自动领取的礼物"
            + (f"，跳过 {skipped_present} 件选择型礼物" if skipped_present else "")
        )

        for gift_info in present_gifts:
            present_id = gift_info["present_id"]
            client_local = time.monotonic() - app_start

            receive_url = (
                f"{host}/rongame_beta/rgfate/60_1001/ac.php"
                f"?_userId={sguid}&_key=presentreceive"
                f"&_clientLocalTime={client_local:.5f}"
            )

            receive_form = OrderedDict([
                ("ac", "action"),
                ("key", "presentreceive"),
                ("deviceid", device_id),
                ("os", os_name),
                ("ptype", ptype),
                ("usk", usk),
                ("umk", ""),
                ("rgsid", 1001),
                ("rkchannel", rkchannel),
                ("cPlat", cplat),
                ("uPlat", uplat),
                ("userId", sguid),
                ("appVer", app_ver),
                ("dateVer", date_ver),
                ("lastAccessTime", int(time.time())),
                ("developmentAuthCode", DEVELOPMENT_AUTH_CODE),
                ("idempotencyKey", str(uuid.uuid4())),
                ("userAgent", 1),
                ("dataVer", data_ver),
                ("presentIds", json.dumps([present_id], separators=(",", ":"))),
                ("itemSelectIdx", 0),
                ("itemSelectNum", 0),
            ])

            present_attempted += 1

            try:
                receive_payload = parse_fgo_payload(
                    post(receive_url, receive_form).text
                )
            except Exception as exc:
                # 网络异常时无法确认服务器是否已经处理请求，不能盲目重试。
                present_unknown += 1
                log_cb(
                    f"礼物 {present_id} 领取结果未知: 请求异常 {exc}；"
                    "为避免重复领取请求，停止后续处理"
                )
                break

            # 无论领取成功与否，都优先提取服务器返回的新会话种子。
            next_seed = _response_usk(receive_payload)

            try:
                response_detail(receive_payload, "present_receive")
            except FgoError as exc:
                if next_seed:
                    usk = _next_usk(next_seed)
                else:
                    usk = ""

                present_failed += 1
                error_text = str(exc)
                log_cb(f"礼物 {present_id} 领取失败: {exc}")

                # 服务器明确指出单件礼物参数无效时，不重试该礼物。
                # 若响应仍提供下一轮 usk，则隔离该礼物并继续处理其他礼物。
                if "TITLE_PRESENT_INVALID_PARAM" in error_text and next_seed:
                    log_cb(
                        f"礼物 {present_id} 已单独跳过"
                        "（服务器要求 reload_cache），继续尝试其余礼物"
                    )
                    continue

                log_cb("礼物领取流程停止：服务器错误或会话状态不足以安全继续")
                break

            # 必须检查 present_receive 自身的 success，
            # 不能仅凭 resCode=00 就认定领取成功。
            receive_response = next(
                (
                    item for item in receive_payload.get("response") or []
                    if isinstance(item, dict)
                    and item.get("nid") == "present_receive"
                ),
                None,
            )

            receive_success = (
                receive_response.get("success")
                if isinstance(receive_response, dict)
                else None
            )

            if not isinstance(receive_success, dict):
                if next_seed:
                    usk = _next_usk(next_seed)
                else:
                    usk = ""
                present_unknown += 1
                log_cb(
                    f"礼物 {present_id} 领取结果未知: "
                    "响应缺少有效的 success 对象，不计入成功"
                )
                break

            # 已通过真实抓包确认：overflowType=1 对应仓库已满。
            overflow_type = receive_success.get("overflowType")

            if str(overflow_type) == "1":
                if next_seed:
                    usk = _next_usk(next_seed)
                else:
                    usk = ""

                present_failed += 1
                log_cb(
                    f"礼物 {present_id} 领取失败: 仓库已满"
                    "，请先整理对应仓库，停止本轮后续礼物领取"
                )
                break

            # 其他非零溢出类型尚未确认含义，不能擅自记为成功。
            if overflow_type not in (None, 0, "0", ""):
                if next_seed:
                    usk = _next_usk(next_seed)
                else:
                    usk = ""

                present_unknown += 1
                log_cb(
                    f"礼物 {present_id} 领取结果未知: "
                    f"未识别的 overflowType={overflow_type!r}，"
                    "不计入成功"
                )
                break

            present_received += 1
            received_gifts.append(gift_info)

            if next_seed:
                usk = _next_usk(next_seed)
            else:
                # 当前请求已返回正常领取响应，但没有新会话种子。
                # 本次领取计入成功，停止后续请求。
                usk = ""
                log_cb("礼物领取响应未返回新 usk，停止后续请求")
                break


        # 所有领取请求处理完毕后再查询名称，避免 Atlas 网络请求拖延限时礼物领取。
        item_ids = [
            gift["object_id"]
            for gift in received_gifts
            if gift["gift_type"] in (2, 16)
        ]
        if item_ids:
            get_item_names(item_ids, log_cb=log_cb)

        # 同类型、同 ID、同名称的成功记录合并数量。
        # 服务器名称最高优先；预解析失败时，批量缓存完成后再尝试一次。
        received_totals = {}
        for gift in received_gifts:
            item_name = _resolve_received_gift_name(gift, log_cb=log_cb)
            key = (gift["gift_type"], gift["object_id"], item_name)
            received_totals[key] = received_totals.get(key, 0) + gift["num"]

        if received_totals:
            log_cb("礼物领取成功明细：")
            for (_gift_type, _object_id, item_name), quantity in received_totals.items():
                log_cb(f"- {item_name} ×{quantity}")

        unprocessed = max(
            0,
            len(present_gifts) - present_received - present_failed - present_unknown,
        )
        log_cb(
            f"礼物领取结束: 成功 {present_received}/{len(present_gifts)} 件，"
            f"失败 {present_failed} 件，结果未知 {present_unknown} 件，"
            f"未处理 {unprocessed} 件"
        )

    else:
        if skipped_present:
            log_cb(f"礼物领取跳过: 仅发现 {skipped_present} 件选择型礼物")
        else:
            log_cb("礼物盒为空，无需领取")


    # 6/7 常驻友情池每日免费十连
    free_available, free_reason = _friend_gacha_free_status(payload)
    log_cb(f"友情池免费状态: {free_reason}")

    if free_available:
        if not usk:
            raise FgoError(
                "友情池免费次数可用，但当前会话缺少有效 usk，取消召唤"
            )

        log_cb("开始常驻友情池免费十连…")

        client_local = time.monotonic() - app_start
        gacha_url = (
            f"{host}/rongame_beta/rgfate/60_1001/ac.php"
            f"?_userId={sguid}&_key=gachadraw"
            f"&_clientLocalTime={client_local:.5f}"
        )

        gacha_form = OrderedDict([
            ("ac", "action"),
            ("key", "gachadraw"),
            ("deviceid", device_id),
            ("os", os_name),
            ("ptype", ptype),
            ("usk", usk),
            ("umk", ""),
            ("rgsid", 1001),
            ("rkchannel", rkchannel),
            ("cPlat", cplat),
            ("uPlat", uplat),
            ("userId", sguid),
            ("appVer", app_ver),
            ("dateVer", date_ver),
            ("lastAccessTime", int(time.time())),
            ("developmentAuthCode", DEVELOPMENT_AUTH_CODE),
            ("idempotencyKey", str(uuid.uuid4())),
            ("userAgent", 1),
            ("gachaId", 1),
            ("num", 10),
            ("ticketItemId", 0),
            ("shopIdIndex", 1),
            ("gachaSubId", 410),
            ("dataVer", data_ver),
        ])

        # 召唤请求只发送一次。网络异常时不重试，避免重复消费。
        try:
            gacha_payload = parse_fgo_payload(
                post(gacha_url, gacha_form).text
            )
        except Exception as exc:
            usk = ""
            raise FgoError(
                f"免费友情十连请求异常，未自动重试: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

        try:
            gacha_success = response_detail(
                gacha_payload, "gacha_draw"
            )
        except FgoError as exc:
            next_seed = _response_usk(gacha_payload)
            usk = _next_usk(next_seed) if next_seed else ""
            raise FgoError(
                f"免费友情十连未获得成功响应: {exc}"
            ) from exc

        gacha_infos = gacha_success.get("gachaInfos")
        if not isinstance(gacha_infos, list) or len(gacha_infos) != 10:
            next_seed = _response_usk(gacha_payload)
            usk = _next_usk(next_seed) if next_seed else ""
            raise FgoError(
                "免费友情十连响应未包含预期的 10 条 gachaInfos；"
                "为避免重复召唤，不自动重试"
            )

        next_seed = _response_usk(gacha_payload)
        if not next_seed:
            usk = ""
            raise FgoError(
                "免费友情十连响应缺少新 usk；"
                "召唤结果已返回，但停止后续会话请求"
            )

        usk = _next_usk(next_seed)
        log_cb("免费友情十连成功: 常驻友情池 10 次")

        gacha_result_text = _format_gacha_results(
            gacha_infos,
            log_cb=log_cb,
        )
        log_cb(f"免费友情十连获得：{gacha_result_text}")
      
    # 7/8 限时友情池及剧情池每日免费召唤
    # 先读取 Atlas CN 开放时间，再由管理器筛选当前有效的免费召唤池。
    atlas_records = _load_atlas_gacha_records(log_cb)
    event_pools = get_due_pools(
        payload,
        atlas_records=atlas_records,
        log_cb=log_cb,
    )

    if atlas_records:
        atlas_by_id = {
            str(item.get("id")): item
            for item in atlas_records
            if isinstance(item, dict)
        }

        for target_id in ("14", "15", "19"):
            gacha = atlas_by_id.get(target_id)

            if not gacha:
                log_cb(f"[Atlas核对] gachaId={target_id} 未找到")
                continue

            subs = []
            for sub in gacha.get("gachaSubs") or []:
                if isinstance(sub, dict):
                    subs.append({
                        key: sub.get(key)
                        for key in (
                            "id",
                            "name",
                            "adjustId",
                            "pickupId",
                            "drawNum1",
                            "drawNum2",
                        )
                        if key in sub
                    })

            if _atlas_gacha_debug_enabled():
                log_cb(
                    "[Atlas核对] " + json.dumps(
                        {
                            "gachaId": gacha.get("id"),
                            "name": gacha.get("name"),
                            "adjustId": gacha.get("adjustId"),
                            "pickupId": gacha.get("pickupId"),
                            "drawNum1": gacha.get("drawNum1"),
                            "drawNum2": gacha.get("drawNum2"),
                            "freeDrawFlag": gacha.get("freeDrawFlag"),
                            "gachaSubs": subs,
                        },
                        ensure_ascii=False,
                    )
                )

    for pool in event_pools:
        if not usk:
            log_cb("活动免费召唤停止：当前会话缺少有效 usk")
            break

        gacha_id = int(pool["id"])
        draw_num = int(pool["num"])
        gacha_name = str(pool.get("name") or gacha_id)

        client_local = time.monotonic() - app_start

        event_gacha_url = (
            f"{host}/rongame_beta/rgfate/60_1001/ac.php"
            f"?_userId={sguid}&_key=gachadraw"
            f"&_clientLocalTime={client_local:.5f}"
        )

        event_gacha_form = OrderedDict([
            ("ac", "action"),
            ("key", "gachadraw"),
            ("deviceid", device_id),
            ("os", os_name),
            ("ptype", ptype),
            ("usk", usk),
            ("umk", ""),
            ("rgsid", 1001),
            ("rkchannel", rkchannel),
            ("cPlat", cplat),
            ("uPlat", uplat),
            ("storyAdjustIds", json.dumps(
                pool.get("story_adjust_ids") or [],
                separators=(",", ":"),
            )),
            ("selectBonusList", pool.get("select_bonus_list") or ""),
            ("userId", sguid),
            ("appVer", app_ver),
            ("dateVer", date_ver),
            ("lastAccessTime", int(time.time())),
            ("developmentAuthCode", DEVELOPMENT_AUTH_CODE),
            ("idempotencyKey", str(uuid.uuid4())),
            ("userAgent", 1),
            ("gachaId", gacha_id),
            ("num", draw_num),
            ("ticketItemId", int(pool.get("ticket_item_id", 0))),
            ("shopIdIndex", int(pool.get("shop_id_index", 1))),
            ("gachaSubId", int(pool.get("gacha_sub_id", 1))),
            ("dataVer", data_ver),
        ])

        log_cb(f"开始活动免费召唤：{gacha_name}")

        # 每个池子只发送一次，网络异常绝不自动重试。
        try:
            log_cb(
                "活动召唤请求参数: " + json.dumps(
                    {
                        key: event_gacha_form.get(key)
                        for key in (
                            "gachaId",
                            "num",
                            "ticketItemId",
                            "shopIdIndex",
                            "gachaSubId",
                            "storyAdjustIds",
                            "selectBonusList",
                            "appVer",
                            "dateVer",
                            "dataVer",
                            "rkchannel",
                            "cPlat",
                            "uPlat",
                        )
                    },
                    ensure_ascii=False,
                )
            )
            
            event_payload = parse_fgo_payload(
                post(event_gacha_url, event_gacha_form).text
            )
        except Exception as exc:
            usk = ""
            log_cb(
                f"活动召唤请求异常：{gacha_name}；"
                f"{type(exc).__name__}: {exc}"
            )
            log_cb("为避免重复召唤，停止后续活动召唤")
            break

        next_seed = _response_usk(event_payload)

        try:
            event_success = response_detail(
                event_payload,
                "gacha_draw",
            )
        except FgoError as exc:
            if _is_gacha_not_open_response(event_payload):
                ended_message = (
                    f"活动召唤已结束：{gacha_name}；"
                    "服务器确认当前不在开放时间内"
                )
                if next_seed:
                    log_cb(ended_message + "，已跳过")
                    usk = _next_usk(next_seed)
                    continue
                usk = ""
                log_cb(
                    ended_message
                    + "，响应未提供新 usk，已停止后续活动召唤"
                )
                break

            log_cb(f"活动召唤失败：{gacha_name}；{exc}")
            if next_seed:
                usk = _next_usk(next_seed)
                log_cb("服务器已返回新 usk，继续测试下一个活动池")
                continue
            usk = ""
            log_cb("失败响应没有新 usk，无法安全继续")
            log_cb("停止后续活动召唤")
            break

        event_infos = event_success.get("gachaInfos")

        if not isinstance(event_infos, list) or len(event_infos) != draw_num:
            usk = _next_usk(next_seed) if next_seed else ""
            log_cb(
                f"活动召唤响应异常：{gacha_name}；"
                f"预期 {draw_num} 条结果，"
                f"实际 {len(event_infos) if isinstance(event_infos, list) else 0} 条"
            )
            log_cb("停止后续活动召唤，不自动重试")
            break

        if not next_seed:
            usk = ""
            log_cb(
                f"活动召唤已返回结果，但缺少新 usk：{gacha_name}"
            )
            log_cb("停止后续活动召唤")
            break

        usk = _next_usk(next_seed)

        draw_type = "免费十连" if draw_num == 10 else "免费单抽"
        log_cb(f"活动召唤成功：{gacha_name}，{draw_type}")

        gacha_result_text = _format_gacha_results(
            event_infos,
            log_cb=log_cb,
        )
        log_cb(f"活动召唤获得：{gacha_result_text}")

    # 8/8 可选: AP -> 青铜果实 合成
    apple: dict[str, Any] | None = None
    if apple_num > 0:
        apple = {"requested": apple_num, "converted": 0, "name": "", "errors": [],
                 "ap_before": None, "ap_after": None}
        try:
            st = ap_state(payload)
            apple["ap_before"] = st["ap"]
            log_cb(f"当前 AP: {st['ap']}/{st['act_max']}")
        except FgoError as exc:
            log_cb(f"AP 检测失败: {exc}")
            st = None
        
        # apple_min_ap < 0 表示"AP 满了才开始合成"
        if st is None:
            apple["errors"].append("AP 检测失败，取消苹果合成")
            log_cb("苹果合成取消: 无法确认当前 AP")
            return payload, apple

        threshold = st["act_max"] if apple_min_ap < 0 else apple_min_ap

        # 启动门槛：达到指定 AP 才开始兑换
        if threshold > 0 and st["ap"] < threshold:
            reason = f"AP={st['ap']}/{st['act_max']} < {threshold}, 未达合成阈值"
            apple["errors"].append(reason)
            if st["ap"] < st["act_max"]:
                apple["eta_seconds"] = (
                    threshold - st["ap"]
                ) * AP_RECOVER_SECONDS
            log_cb(f"苹果合成跳过: {reason}")
            return payload, apple
        if not usk:
            apple["errors"].append("当前会话缺少有效 usk，取消苹果合成")
            log_cb("苹果合成取消: 无法确认当前会话 usk")
            return payload, apple
        log_cb(
            f"开始合成苹果 (每 40AP 换 1 个, "
            f"启动阈值 {threshold}, 上限 {apple_num} 个)…"
        )

        est_ap = st["ap"]

        for i in range(apple_num):
            # 每次兑换前检查剩余 AP，低于 40 就停止
            if est_ap < APPLE_COST:
                apple["errors"].append(
                    f"AP={est_ap} < {APPLE_COST}, AP 不足，停止继续合成"
                )
                break
            client_local = time.monotonic() - app_start
            buy_url = (f"{host}/rongame_beta/rgfate/60_1001/ac.php"
                       f"?_userId={sguid}&_key=shoppurchase&_clientLocalTime={client_local:.5f}")
            buy = OrderedDict([
                ("ac", "action"), ("key", "shoppurchase"), ("deviceid", device_id),
                ("os", os_name), ("ptype", ptype), ("usk", usk), ("umk", ""),
                ("rgsid", 1001), ("rkchannel", rkchannel), ("cPlat", cplat), ("uPlat", uplat),
                ("userId", sguid), ("appVer", app_ver), ("dateVer", date_ver),
                ("lastAccessTime", int(time.time())), ("developmentAuthCode", DEVELOPMENT_AUTH_CODE),
                ("idempotencyKey", str(uuid.uuid4())), ("userAgent", 1), ("dataVer", data_ver),
                ("id", APPLE_SHOP_ID), ("num", 1),
            ])
            buy_payload = parse_fgo_payload(post(buy_url, buy).text)
            result = _purchase_result(buy_payload)
            if not result["ok"]:
                log_cb("合成响应诊断: " + json.dumps(
                    buy_payload.get("response"), ensure_ascii=False)[:500])
                apple["errors"].append(f"resCode={result['code']} {result['fail']}")
                break
            apple["converted"] += 1
            apple["name"] = result["name"] or apple["name"]
            if est_ap is not None:
                est_ap = max(0, est_ap - APPLE_COST)
                apple["ap_after"] = est_ap
            next_seed = _response_usk(buy_payload)
            if next_seed:
                usk = _next_usk(next_seed)
            time.sleep(1.5)
        if apple["converted"]:
            log_cb(f"苹果合成完成: 共 {apple['converted']} 个")
        else:
            log_cb(f"苹果合成未完成: {'; '.join(apple['errors']) or '未知'}")
    return payload, apple
