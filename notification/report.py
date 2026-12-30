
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
    actual_login_rewards = []
    campaign_rewards = []
    rules = []
    current_section = ""

    for raw_line in str(summary or "").splitlines():
        line = raw_line.strip()

        if not line:
            continue

        # 服务器时间由 build_report 统一放在整份报告末尾。
        # 不允许将其误收进活动奖励或其他摘要模块。
        if line.startswith("服务器时间："):
            continue

        if line.startswith(("好友 ID：", "今日获得友情点：")):
            key, _, value = line.partition("：")
            values[key] = value
            continue

        if line.startswith("魔力棱镜"):
            match = re.search(
                r"魔力棱镜\s*[:：]?\s*(.*?)\s*/\s*稀有魔力棱镜\s*[:：]\s*(.+)",
                line,
            )
            if match:
                values["魔力棱镜"] = match.group(1).strip()
                values["稀有魔力棱镜"] = match.group(2).strip()
                continue

        if line.startswith("连续登录"):
            values["连续登录"] = line.split("：", 1)[-1].strip()
            continue

        if line.startswith((
            "御主：",
            "圣晶石：",
            "QP：",
            "当前 AP：",
            "本次签到周期：",
        )):
            key, _, value = line.partition("：")
            values[key] = value.strip()
            continue

        if line == "资源库存：":
            current_section = "inventory"
            continue

        if line.startswith("本次规则奖励："):
            current_section = "rewards"
            continue

        if line.startswith("本次实际领取："):
            actual_login_rewards.append(line)
            current_section = "login_bonus"
            continue

        if line.startswith("活动奖励："):
            campaign_rewards.append(line)
            current_section = "campaign_bonus"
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

        if current_section in ("login_bonus", "campaign_bonus"):
            if line.startswith("-"):
                target = (
                    actual_login_rewards
                    if current_section == "login_bonus"
                    else campaign_rewards
                )
                target.append(line.lstrip("- "))
            elif "：" in line:
                target = (
                    actual_login_rewards
                    if current_section == "login_bonus"
                    else campaign_rewards
                )
                target.append(line)
            continue

        if current_section == "rules":
            if line.startswith("※"):
                rules.append(line)
            continue

    # 第一部分：只显示服务器本次实际返回的七日签到信息。
    login_lines = []

    cycle = values.get("本次签到周期", "")
    if cycle:
        login_lines.append(f"七日签到：{cycle}")

    if rewards:
        login_lines.append("今日规则奖励：" + "；".join(rewards))

    if actual_login_rewards:
        login_lines.extend(actual_login_rewards)

    if campaign_rewards:
        login_lines.extend(campaign_rewards)

    if rules:
        login_lines.extend(rules)

    # 第二部分：御主资料与资源库存。
    master_lines = []

    if "御主" in values:
        master_lines.append(values["御主"])
    else:
        master_lines.append("御主资料：未获取")

    if "好友 ID" in values:
        master_lines.append(f"好友 ID {values['好友 ID']}")
    else:
        master_lines.append("好友 ID：未获取")

    stone_qp = []
    if "圣晶石" in values:
        stone_qp.append(f"圣晶石 {values['圣晶石']}")
    if "QP" in values:
        stone_qp.append(f"QP {values['QP']}")
    if stone_qp:
        master_lines.append("｜".join(stone_qp))

    prisms = []
    if "魔力棱镜" in values:
        prisms.append(f"魔力棱镜 {values['魔力棱镜']}")
    if "稀有魔力棱镜" in values:
        prisms.append(f"稀有魔力棱镜 {values['稀有魔力棱镜']}")
    if prisms:
        master_lines.append("｜".join(prisms))

    if "当前 AP" in values:
        master_lines.append(f"当前 AP {values['当前 AP']}")

    ordered = [
        f"{RESOURCE_DISPLAY_NAMES[name]} {inventory[name]}"
        for name in RESOURCE_DISPLAY_NAMES
        if name in inventory
    ]
    if ordered:
        for index in range(0, len(ordered), 5):
            master_lines.append("｜".join(ordered[index:index + 5]))
    else:
        master_lines.append("指定资源库存：未获取")

    if "今日获得友情点" in values:
        master_lines.append(
            f"今日获得友情点：{values['今日获得友情点']}"
        )
    else:
        master_lines.append("今日获得友情点：未获取")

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
    active_count = None
    ended_count = 0

    for raw in log_messages:
        message = str(raw).strip()
        if message.startswith("当前开放活动免费召唤卡池："):
            match = re.search(r"：(\d+) 个", message)
            if match:
                active_count = int(match.group(1))
        elif message.startswith("[跳过] "):
            skipped_results.append("跳过：" + message[len("[跳过] "):])
        elif message.startswith("[待执行] "):
            results.append("待执行：" + message[len("[待执行] "):])
        elif message.startswith("本次待执行活动免费召唤："):
            match = re.search(r"：(\d+) 个", message)
            if match:
                due_count = int(match.group(1))
        elif message.startswith("活动召唤已结束："):
            # Atlas 时间数据可能滞后；服务器明确确认已结束时按正常跳过处理。
            ended_count += 1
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
            "活动免费召唤状态检查异常：",
            "活动配置中的 pools 格式错误",
            "发现无效活动配置，跳过",
        )):
            results.append("异常或停止：" + message)

    if pending_success:
        results.append("召唤请求成功，但未解析到召唤结果")

    # Atlas 已确认没有开放池，或服务器已确认本轮所有候选池均结束：
    # 这是正常的无活动状态，不在通知中生成一个空模块或不确定性提示。
    if active_count == 0 and due_count == 0 and not results and not skipped_results:
        return []
    if (
        due_count is not None
        and due_count > 0
        and ended_count >= due_count
        and not any(
            not item.startswith("待执行：")
            for item in results
        )
    ):
        return []

    results = skipped_results + results
    if due_count == 0 and not results:
        results.append("已检查，没有需要执行的活动免费召唤")
    # 不再用“未能确认检查结果”作为兜底文案；真正的检查异常由上面的
    # 明确异常日志呈现，避免把正常无活动状态包装成故障。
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


def _render_report(lines: list[str]) -> str:
    """限制报告长度，同时保留各功能模块的状态行。"""
    content = "\n".join(lines).strip()
    if len(content) + 1 <= MAX_REPORT_CHARS:
        return content + "\n"

    suffix = "……（详细过程请查看 GitHub Actions 日志）"
    budget = MAX_REPORT_CHARS - len(suffix) - 2
    required = {0}
    required.update(
        index
        for index, line in enumerate(lines)
        if line.startswith("服务器时间：")
    )
    section_indexes = [
        index
        for index, line in enumerate(lines)
        if line.startswith("【")
    ]

    for section_number, start in enumerate(section_indexes):
        required.add(start)
        end = (
            section_indexes[section_number + 1]
            if section_number + 1 < len(section_indexes)
            else len(lines)
        )
        status_index = next(
            (index for index in range(start + 1, end) if lines[index].strip()),
            None,
        )
        if status_index is not None:
            required.add(status_index)

    login_start = next(
        (i for i, line in enumerate(lines) if line == "【登录签到】"),
        None,
    )
    master_start = next(
        (i for i, line in enumerate(lines) if line == "【御主信息与资源】"),
        None,
    )
    if login_start is not None and master_start is not None:
        for index in range(login_start + 1, master_start):
            line = lines[index]
            if line.startswith((
                "七日签到：",
                "今日规则奖励：",
                "本次实际领取：",
                "活动奖励：",
                "七日签到规则：",
            )):
                required.add(index)
            elif line.startswith("※") and not any(
                lines[prior].startswith("※")
                for prior in required
                if login_start < prior < master_start
            ):
                required.add(index)

        master_end = next(
            (
                i for i in range(master_start + 1, len(lines))
                if lines[i].startswith("【")
            ),
            len(lines),
        )
        required.update(
            index
            for index in range(master_start + 1, master_end)
            if lines[index].strip()
        )

    def clipped(index: int, limit: int) -> str:
        line = lines[index]
        if len(line) <= limit:
            return line
        return line[:limit - 1] + "…"

    selected = {
        index: clipped(index, 150)
        for index in required
    }

    def selected_length() -> int:
        return sum(len(line) + 1 for line in selected.values())

    if selected_length() > budget:
        selected = {
            index: clipped(index, 80)
            for index in required
        }

    for index, line in enumerate(lines):
        if index in selected or not line.strip():
            continue
        if selected_length() + len(line) + 1 <= budget:
            selected[index] = line

    server_time_index = next(
        (
            index
            for index, line in enumerate(lines)
            if line.startswith("服务器时间：")
        ),
        None,
    )
    compact_lines = [
        selected[index]
        for index in sorted(selected)
        if index != server_time_index
    ]
    compact = "\n".join(compact_lines).strip()
    if server_time_index is not None:
        return (
            compact
            + "\n"
            + suffix
            + "\n"
            + selected[server_time_index]
            + "\n"
        )

    return compact + "\n" + suffix + "\n"


def build_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> str:
    """固定模块顺序，逐项报告本次执行状态。"""
    del elapsed

    messages = [str(item).strip() for item in log_messages]
    server_time = next(
        (
            line.strip()
            for line in str(summary or "").splitlines()
            if line.strip().startswith("服务器时间：")
        ),
        "",
    )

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
    event_results = _collect_event_gacha_results(messages)
    event_check_started = _has_log(
        messages,
        "===== 限时友情池及剧情池免费召唤 =====",
    )

    # 只有检查完整、且 Atlas 确认开放卡池数量为 0 时才隐藏整个模块。
    active_count = None
    for message in messages:
        if message.startswith("当前开放活动免费召唤卡池："):
            match = re.search(r"：(\d+) 个", message)
            if match:
                active_count = int(match.group(1))
            break

    due_count = None
    ended_count = sum(
        1 for message in messages
        if message.startswith("活动召唤已结束：")
    )
    for message in messages:
        if message.startswith("本次待执行活动免费召唤："):
            match = re.search(r"：(\d+) 个", message)
            if match:
                due_count = int(match.group(1))
            break

    all_due_pools_ended = (
        due_count is not None
        and due_count > 0
        and ended_count >= due_count
        and not any(message.startswith((
            "活动召唤成功：",
            "活动召唤失败：",
            "活动召唤请求异常：",
            "活动召唤响应异常：",
            "活动召唤已返回结果，但缺少新 usk：",
        )) for message in messages)
    )

    hide_event_module = (
        toplogin_done
        and event_check_started
        and (
            (active_count == 0 and not event_results)
            or all_due_pools_ended
        )
    )

    if not hide_event_module:
        lines.extend(["", "【限时友情池及剧情池免费召唤】"])
        if event_results:
            lines.extend(event_results)
        elif not toplogin_done:
            lines.extend(_module_not_reached(False))
        elif event_check_started:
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

    if server_time:
        lines.extend(["", server_time])

    return _render_report(lines)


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
