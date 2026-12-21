# -*- coding: utf-8 -*-
"""FGO 每日任务通知报告生成。

通知呈现账号摘要和各模块最终状态；完整过程日志仍由 checkin.py 输出到 GitHub Actions。
"""

import re
from pathlib import Path
from typing import Any


REPORT_FILE = Path("notification_report.txt")
MAX_REPORT_CHARS = 1850

RESOURCE_DISPLAY_NAMES = {
    "呼符": "呼符",
    "圣晶片": "圣晶片",
    "金苹果": "黄金果实（金苹果）",
    "银苹果": "白银果实（银苹果）",
    "蓝苹果": "青铜果实（蓝苹果）",
    "蓝苹果树苗": "青铜树苗（蓝苹果树苗）",
    "白方块": "纯净棱镜（白方块）",
    "圣杯": "圣杯",
    "友情点": "友情点",
}


def _format_login_summary(summary: str) -> list[str]:
    """提取御主资料、基础资源、指定库存和签到奖励。"""
    selected = []
    include_detail = False
    include_inventory = False

    for raw_line in str(summary or "").splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()

        if not stripped:
            include_detail = False
            include_inventory = False
            continue

        if stripped == "资源库存：":
            selected.append("资源库存：")
            include_inventory = True
            include_detail = False
            continue

        if include_inventory and line[:1].isspace():
            resource_name, separator, value = stripped.partition("：")

            if separator and resource_name in RESOURCE_DISPLAY_NAMES:
                selected.append(
                    f"  {RESOURCE_DISPLAY_NAMES[resource_name]}：{value}"
                )
                continue

            if stripped.startswith((
                "当前只有",
                "TopLogin 未返回",
            )):
                selected.append(f"  {stripped}")
                continue

            include_inventory = False

        if stripped.startswith((
            "御主：",
            "圣晶石：",
            "QP：",
            "魔力棱镜：",
            "当前 AP：",
            "连续登录：",
            "本次签到周期：",
            "本次规则奖励：",
            "七日签到规则：",
            "本次实际领取：",
            "活动奖励：",
        )):
            selected.append(stripped)
            include_detail = stripped.startswith((
                "本次规则奖励：",
                "七日签到规则：",
                "本次实际领取：",
                "活动奖励：",
            ))
            include_inventory = False
            continue

        if include_detail and line[:1].isspace():
            if stripped.startswith(("-", "※")):
                selected.append(stripped)
                continue

        include_detail = False

    return selected


def _collect_gift_results(log_messages: list[str]) -> list[str]:
    """汇总礼物领取成功、失败和正常跳过状态。"""
    results = []

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("礼物领取成功:"):
            result = "领取成功：" + message.split(":", 1)[1].strip()

        elif message.startswith("礼物领取跳过:"):
            result = "跳过：" + message.split(":", 1)[1].strip()

        elif message == "礼物盒为空，无需领取":
            result = "跳过：礼物盒为空，无需领取"

        elif message.startswith("礼物盒发现 "):
            match = re.search(r"跳过 (\d+) 件选择型礼物", message)

            if not match:
                continue

            result = (
                f"跳过：有 {match.group(1)} 件选择型礼物需手动领取"
            )

        else:
            match = re.match(
                r"礼物\s+\d+\s+(领取失败|请求失败|领取结果未知):\s*(.+)",
                message,
            )

            if not match:
                continue

            label, reason = match.groups()
            result = f"{label}：{reason}"

        if result not in results:
            results.append(result)

    return results


def _collect_friend_gacha_results(log_messages: list[str]) -> list[str]:
    """汇总友情池免费十连的状态和执行结果。"""
    results = []
    pending_success = None

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("友情池免费状态:"):
            reason = message.split(":", 1)[1].strip()

            if (
                "今天已使用" in reason
                or "跳过" in reason
                or "安全跳过" in reason
            ):
                result = f"跳过：{reason}"

            elif "免费十连可用" in reason:
                result = f"免费次数可用：{reason}"

            else:
                result = f"状态：{reason}"

            if result not in results:
                results.append(result)

            continue

        if message.startswith("免费友情十连成功:"):
            pending_success = "常驻友情池免费十连"
            continue

        if message.startswith("免费友情十连获得："):
            obtained = message.split("：", 1)[1].strip()

            result = (
                f"{pending_success or '常驻友情池免费十连'}：{obtained}"
            )

            if result not in results:
                results.append(result)

            pending_success = None
            continue

        failure_prefixes = (
            "免费友情十连请求异常",
            "免费友情十连未获得成功响应",
            "免费友情十连响应未包含",
            "免费友情十连响应缺少新 usk",
        )

        if message.startswith(failure_prefixes):
            result = "执行失败：" + message

            if result not in results:
                results.append(result)

            pending_success = None

    if pending_success:
        results.append(
            f"{pending_success}：召唤成功，结果未能解析"
        )

    return results


def _collect_event_gacha_results(log_messages: list[str]) -> list[str]:
    """汇总限时及剧情免费召唤的成功、失败和跳过状态。"""
    results = []
    pending_success = None

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("[跳过] "):
            result = "跳过：" + message[len("[跳过] "):]

            if result not in results:
                results.append(result)

            continue

        if message.startswith("活动召唤成功："):
            if pending_success:
                results.append(pending_success)

            pending_success = message[len("活动召唤成功："):].strip()
            continue

        if message.startswith("活动召唤获得："):
            obtained = message.split("：", 1)[1].strip()

            if pending_success:
                result = f"{pending_success}，获得{obtained}"
            else:
                result = f"活动召唤获得：{obtained}"

            if result not in results:
                results.append(result)

            pending_success = None
            continue

        failure_prefixes = (
            "活动召唤失败：",
            "活动召唤请求异常：",
            "活动召唤响应异常：",
            "活动召唤已返回结果，但缺少新 usk：",
            "活动免费召唤停止：",
            "活动免费召唤跳过：",
            "活动免费召唤配置读取失败：",
            "活动免费召唤配置错误：",
        )

        if message.startswith(failure_prefixes):
            if pending_success:
                results.append(pending_success)
                pending_success = None

            result = "执行失败：" + message

            if result not in results:
                results.append(result)

    if pending_success:
        results.append(pending_success)

    return results


def _collect_signin_failures(log_messages: list[str]) -> list[str]:
    results = []

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("签到失败:"):
            result = "签到失败：" + message.split(":", 1)[1].strip()

        elif message.startswith("网络或解析错误:"):
            result = "登录请求失败：" + message.split(":", 1)[1].strip()

        elif message.startswith("B站 access_token 已过期"):
            result = "登录失败：B站 access_token 已过期，请重新扫码登录"

        elif message.startswith("找不到 auth.json"):
            result = "登录失败：未找到登录凭据，请先扫码登录"

        else:
            continue

        if result not in results:
            results.append(result)

    return results


def _collect_shop_results(log_messages: list[str]) -> list[str]:
    results = []
    prefixes = ("商店购买成功：", "商店购买失败：")

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith(prefixes) and message not in results:
            results.append(message)

    return results


def _format_apple(apple: dict[str, Any] | None) -> list[str]:
    """显示苹果合成成功、失败或跳过原因。"""
    if not isinstance(apple, dict):
        return []

    converted = int(apple.get("converted") or 0)
    errors = [
        str(item)
        for item in (apple.get("errors") or [])
    ]

    if converted > 0:
        name = apple.get("name") or "青铜果实"
        line = f"合成成功：{name} ×{converted}"

        ap_before = apple.get("ap_before")
        ap_after = apple.get("ap_after")

        if ap_before is not None and ap_after is not None:
            line += f"（AP {ap_before} → {ap_after}）"

        if errors:
            line += f"；后续停止：{'；'.join(errors)}"

        return [line]

    if errors:
        if any("未达合成阈值" in error for error in errors):
            return [f"跳过：{'; '.join(errors)}"]

        return [f"未完成：{'；'.join(errors)}"]

    if apple.get("requested"):
        return ["未执行：本次没有返回合成结果"]

    return []


def build_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> str:
    """生成包含账号摘要和各模块执行状态的通知。"""
    del elapsed

    sections = []

    login_lines = _format_login_summary(summary)
    login_lines.extend(_collect_signin_failures(log_messages))

    if login_lines:
        sections.append(("御主信息与资源", login_lines))

    gift_results = _collect_gift_results(log_messages)

    if gift_results:
        sections.append(("礼物领取", gift_results))

    friend_results = _collect_friend_gacha_results(log_messages)

    if friend_results:
        sections.append(("友情池免费召唤", friend_results))

    event_results = _collect_event_gacha_results(log_messages)

    if event_results:
        sections.append(("限时/剧情免费召唤", event_results))

    shop_results = _collect_shop_results(log_messages)

    if shop_results:
        sections.append(("商店兑换", shop_results))

    apple_results = _format_apple(apple)

    if apple_results:
        sections.append(("AP 苹果合成", apple_results))

    lines = ["【FGO 每日任务结果】"]

    if not sections:
        lines.append("本次没有可通知的任务结果。")

    else:
        for title, results in sections:
            lines.extend(["", f"【{title}】"])
            lines.extend(results)

    content = "\n".join(lines).strip()

    if len(content) > MAX_REPORT_CHARS:
        suffix = "\n……（通知内容过长，后续结果省略）"
        content = content[:MAX_REPORT_CHARS - len(suffix)] + suffix

    return content + "\n"


def write_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> None:
    """原子写入通知报告，避免产生半截文件。"""
    content = build_report(
        summary=summary,
        log_messages=log_messages,
        apple=apple,
        elapsed=elapsed,
    )

    temp_file = REPORT_FILE.with_suffix(".tmp")
    temp_file.write_text(content, encoding="utf-8")
    temp_file.replace(REPORT_FILE)
