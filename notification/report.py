
# -*- coding: utf-8 -*-
"""FGO 每日任务通知报告生成。

每次运行固定显示所有自动化模块，并根据实际日志标注执行状态。
"""

import re
from pathlib import Path
from typing import Any


REPORT_FILE = Path("notification_report.txt")
MAX_REPORT_CHARS = 1450

RESOURCE_DISPLAY_NAMES = {
    "呼符": "呼符",
    "圣晶片": "圣晶片",
    "金苹果": "金苹果",
    "银苹果": "银苹果",
    "蓝苹果": "青铜果实",
    "蓝苹果树苗": "青铜树苗",
    "白方块": "纯净棱镜",
    "圣杯": "圣杯",
    "友情点": "友情点",
}


def _has_log(log_messages: list[str], *prefixes: str) -> bool:
    return any(
        str(message).strip().startswith(prefixes)
        for message in log_messages
    )


def _format_login_summary(
    summary: str,
) -> tuple[list[str], list[str]]:
    """分别格式化七日签到信息和御主资料/资源库存。"""
    values = {}
    inventory = {}
    rewards = []
    actual_rewards = []
    rules = []
    current_section = ""

    for raw_line in str(summary or "").splitlines():
        line = raw_line.strip()

        if not line:
            continue

        if line == "资源库存：":
            current_section = "inventory"
            continue

        if line.startswith("本次规则奖励："):
            current_section = "rewards"
            continue

        if line.startswith(("本次实际领取：", "活动奖励：")):
            current_section = "actual"
            continue

        if line.startswith("七日签到规则："):
            current_section = "rules"
            continue

        if current_section == "inventory":
            name, separator, value = line.partition("：")
            if separator and name in RESOURCE_DISPLAY_NAMES:
                inventory[name] = value
            continue

        if current_section == "rewards":
            if line.startswith("-"):
                rewards.append(line.lstrip("- "))
            continue

        if current_section == "actual":
            if line.startswith("-"):
                actual_rewards.append(line.lstrip("- "))
            elif "：" in line:
                actual_rewards.append(line)
            continue

        if current_section == "rules":
            if line.startswith("※"):
                rules.append(line)
            continue

        if line.startswith((
            "御主：",
            "圣晶石：",
            "QP：",
            "魔力棱镜：",
            "当前 AP：",
            "连续登录：",
            "本次签到周期：",
        )):
            key, _, value = line.partition("：")
            values[key] = value

    # 第一部分：登录签到、七日签到周期和今日规则奖励。
    login_lines = []

    cycle = values.get("本次签到周期", "")

    if cycle.startswith("第"):
        login_lines.append(f"七日签到：{cycle}")
    elif cycle:
        login_lines.append(f"七日签到：{cycle}")
    else:
        login_lines.append("七日签到：未获取")

    if rewards:
        login_lines.append(
            "今日规则奖励：" + "；".join(rewards)
        )
    elif cycle.startswith("第"):
        login_lines.append("今日规则奖励：未能从签到数据中解析")
    else:
        login_lines.append("今日规则奖励：无法确认")

    if actual_rewards:
        login_lines.append(
            "实际领取：" + "；".join(actual_rewards)
        )

    login_lines.extend(rules)

    # 第二部分：御主资料和指定资源库存。
    master_lines = []

    if "御主" in values:
        master_lines.append(values["御主"])
    else:
        master_lines.append("御主资料：未获取")

    if "圣晶石" in values or "QP" in values:
        parts = []

        if "圣晶石" in values:
            parts.append(f"圣晶石 {values['圣晶石']}")

        if "QP" in values:
            parts.append(f"QP {values['QP']}")

        master_lines.append("｜".join(parts))

    if "魔力棱镜" in values:
        mana, separator, rare = values["魔力棱镜"].partition(
            " / 稀有魔力棱镜："
        )

        parts = [f"魔力棱镜 {mana}"]

        if separator:
            parts.append(f"稀有魔力棱镜 {rare}")

        master_lines.append("｜".join(parts))

    if "当前 AP" in values:
        master_lines.append(f"AP {values['当前 AP']}")

    resource_names = list(RESOURCE_DISPLAY_NAMES)

    ordered = [
        f"{RESOURCE_DISPLAY_NAMES[name]} {inventory[name]}"
        for name in resource_names
        if name in inventory
    ]

    if ordered:
        # 分成两行，避免资源库存全部挤在同一行。
        master_lines.append("｜".join(ordered[:5]))

        if len(ordered) > 5:
            master_lines.append("｜".join(ordered[5:]))
    else:
        master_lines.append("指定资源库存：未获取")

    # 登录统计独立于七日签到周期，固定放在资料模块最后。
    if "连续登录" in values:
        match = re.match(
            r"\s*(.*?)\s*/\s*累计登录：\s*(.*)",
            values["连续登录"],
        )

        if match:
            master_lines.append(
                f"登录统计：连续登录 {match.group(1)}"
                f"｜累计登录 {match.group(2)}"
            )
        else:
            master_lines.append(
                f"登录统计：连续登录 {values['连续登录']}"
            )
    else:
        master_lines.append("登录统计：未获取")

    return login_lines, master_lines


def _collect_gift_results(log_messages: list[str]) -> list[str]:
    results = []

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("礼物盒发现 "):
            match = re.search(r"发现 (\d+) 件可自动领取的礼物", message)
            if match:
                results.append(f"发现 {match.group(1)} 件可自动领取的礼物")

            skipped = re.search(r"跳过 (\d+) 件选择型礼物", message)
            if skipped:
                results.append(
                    f"选择型礼物：跳过 {skipped.group(1)} 件，需手动领取"
                )

        elif message.startswith("礼物领取成功:"):
            results.append(
                "领取成功：" + message.split(":", 1)[1].strip()
            )

        elif message.startswith("礼物领取跳过:"):
            results.append(
                "跳过：" + message.split(":", 1)[1].strip()
            )

        elif message == "礼物盒为空，无需领取":
            results.append("已检查，礼物盒为空")

        elif message.startswith("礼物领取结束:"):
            results.append(message)

        elif message.startswith((
            "礼物 ",
        )) and any(
            label in message
            for label in ("请求失败:", "领取失败:", "领取结果未知:")
        ):
            results.append(message)

        elif message.startswith("礼物领取响应未返回新 usk"):
            results.append(message)

    return list(dict.fromkeys(results))


def _collect_friend_gacha_results(
    log_messages: list[str],
) -> list[str]:
    results = []
    pending_success = False

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("友情池免费状态:"):
            reason = message.split(":", 1)[1].strip()

            if "今天已使用" in reason:
                results.append(f"今日已使用，跳过：{reason}")
            elif "免费十连可用" in reason:
                results.append(f"免费次数可用：{reason}")
            else:
                results.append(f"检查状态：{reason}")

        elif message.startswith("签到失败:") and any(
            keyword in message
            for keyword in (
                "免费友情十连",
                "友情池免费次数可用",
            )
        ):
            results.append(
                "执行失败：" + message.split(":", 1)[1].strip()
            )

        elif message.startswith((
            "免费友情十连请求异常",
            "免费友情十连未获得成功响应",
            "免费友情十连响应未包含",
            "免费友情十连响应缺少新 usk",
        )):
            results.append("执行失败：" + message)

        elif message.startswith("免费友情十连成功:"):
            pending_success = True
            results.append("免费十连执行成功")

        elif message.startswith("免费友情十连获得："):
            obtained = message.split("：", 1)[1].strip()
            results.append(f"召唤结果：{obtained}")
            pending_success = False

    if pending_success:
        results.append("召唤请求成功，但未解析到召唤结果")

    return list(dict.fromkeys(results))

def _collect_event_gacha_results(
    log_messages: list[str],
) -> list[str]:
    results = []
    skipped_results = []
    pending_success = None
    due_count = None

    for raw in log_messages:
        message = str(raw).strip()

        if message.startswith("[跳过] "):
            skipped_results.append(
                "跳过：" + message[len("[跳过] "):]
            )

        elif message.startswith("[待执行] "):
            results.append(
                "待执行：" + message[len("[待执行] "):]
            )

        elif message.startswith("本次待执行活动免费召唤："):
            match = re.search(r"：(\d+) 个", message)
            if match:
                due_count = int(match.group(1))

        elif message.startswith("活动召唤成功："):
            pending_success = message[len("活动召唤成功："):].strip()
            results.append(f"召唤成功：{pending_success}")

        elif message.startswith("活动召唤获得："):
            obtained = message.split("：", 1)[1].strip()
            results.append(f"召唤结果：{obtained}")
            pending_success = None

        elif message.startswith((
            "活动召唤失败：",
            "活动召唤请求异常：",
            "活动召唤响应异常：",
            "活动召唤已返回结果，但缺少新 usk：",
            "活动免费召唤停止：",
            "活动免费召唤跳过：",
            "活动免费召唤配置读取失败：",
            "活动免费召唤配置错误：",
            "活动配置中的 pools 格式错误",
            "发现无效活动配置，跳过",
        )):
            results.append("异常或停止：" + message)

    if pending_success:
        results.append("召唤请求成功，但未解析到召唤结果")

    # 本周期没有待执行召唤时，统一显示检查结果。
    if due_count == 0 and not results:
        return ["已检查，没有需要执行的活动免费召唤"]

    # 有待执行任务或异常时，保留具体卡池跳过记录。
    results = skipped_results + results

    if due_count is None and not results:
        results.append("未能确认活动免费召唤检查结果")

    return list(dict.fromkeys(results))


def _format_apple(
    apple: dict[str, Any] | None,
    log_messages: list[str],
) -> list[str]:
    """根据真实合成返回值和日志生成合成状态。"""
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

        before = apple.get("ap_before")
        after = apple.get("ap_after")

        if before is not None and after is not None:
            line += f"（AP {before} → {after}）"

        if errors:
            line += f"；后续停止：{'；'.join(errors)}"

        return [line]

    if errors:
        if any("未达合成阈值" in error for error in errors):
            return [f"条件未满足：{'；'.join(errors)}"]

        return [f"合成未完成：{'；'.join(errors)}"]

    if _has_log(log_messages, "苹果合成完成:"):
        return ["合成流程结束"]

    return ["本次未返回合成结果，需检查运行日志"]


def _module_not_reached(
    toplogin_done: bool,
    reason: str = "前序流程未完成",
) -> list[str]:
    if not toplogin_done:
        return [f"未执行：{reason}"]
    return ["已进入任务流程，但未找到本模块的执行记录"]


def build_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> str:
    """固定模块顺序，逐项报告本次执行状态。"""
    del elapsed

    messages = [str(item).strip() for item in log_messages]

    toplogin_done = "TopLogin 完成" in messages

    task_done = any(
        item.startswith("完成, 耗时")
        for item in messages
    )

    lines = ["【FGO 每日任务结果】"]

    # 1. 登录签到
    lines.extend(["", "【登录签到】"])

    if toplogin_done:
        lines.append("登录签到成功")
    elif _has_log(messages, "服务器维护中，本次签到跳过："):
        lines.append("服务器维护，本次签到跳过")
    elif _has_log(
        messages,
        "签到失败:",
        "网络或解析错误:",
        "B站 access_token 已过期",
        "找不到 auth.json",
    ):
        lines.append("登录或签到失败")
    else:
        lines.append("未能确认登录签到结果")

    # 七日签到天数和规则奖励紧跟签到结果。
    # 不与连续登录、累计登录统计混为一谈。
    login_lines, master_lines = _format_login_summary(summary)

    lines.extend(login_lines)

    # 2. 御主信息与资源库存
    lines.extend(["", "【御主信息与资源】"])
    lines.extend(master_lines)

    # 3. 礼物领取
    lines.extend(["", "【礼物领取】"])

    gift_results = _collect_gift_results(messages)

    if gift_results:
        lines.extend(gift_results)
    elif not toplogin_done:
        lines.extend(_module_not_reached(False))
    else:
        lines.append("已进入模块，但未找到可识别的领取记录")

    # 4. 常驻友情池免费十连
    lines.extend(["", "【常驻友情池免费十连】"])

    friend_results = _collect_friend_gacha_results(messages)

    if friend_results:
        lines.extend(friend_results)
    elif not toplogin_done:
        lines.extend(_module_not_reached(False))
    else:
        lines.append("未执行：前序流程中断或状态记录缺失")

    # 5. 限时友情池及剧情池免费召唤
    lines.extend(["", "【限时友情池及剧情池免费召唤】"])

    event_results = _collect_event_gacha_results(messages)

    if event_results:
        lines.extend(event_results)
    elif not toplogin_done:
        lines.extend(_module_not_reached(False))
    elif _has_log(
        messages,
        "===== 限时友情池及剧情池免费召唤 =====",
    ):
        lines.append("已检查，本次没有需要执行的活动免费召唤")
    else:
        lines.append("未执行：前序流程中断，或活动状态检查未完成")

    # 6. AP 合成青铜果实
    lines.extend(["", "【AP 合成青铜果实】"])

    if apple is not None:
        lines.extend(_format_apple(apple, messages))

    elif _has_log(messages, "苹果合成=关"):
        lines.append("未启用：苹果合成配置为关闭")

    elif not toplogin_done:
        lines.append("未执行：前序签到流程未完成")

    elif task_done:
        lines.append("已启用，但未返回合成结果数据")

    else:
        lines.append("未执行：任务流程提前中断，未取得合成结果")

    # 全局异常补充
    if not task_done and _has_log(
        messages,
        "签到失败:",
        "网络或解析错误:",
        "服务器维护中，本次签到跳过：",
    ):
        lines.extend(["", "【任务异常】"])

        for message in messages:
            if message.startswith((
                "签到失败:",
                "网络或解析错误:",
                "服务器维护中，本次签到跳过：",
            )):
                lines.append(message)

    content = "\n".join(lines).strip()

    if len(content) > MAX_REPORT_CHARS:
        suffix = "\n……（详细过程请查看 GitHub Actions 日志）"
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
