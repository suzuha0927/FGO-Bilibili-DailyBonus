
# -*- coding: utf-8 -*-
"""FGO 每日任务通知报告生成。

每次运行固定显示所有自动化模块，并根据实际日志标注执行状态。
"""

import json
import re
from pathlib import Path
from typing import Any


REPORT_FILE = Path("notification_report.txt")

# 左侧键是库存快照内部分类；右侧值才是 Discord 对外显示名称。
# 名称采用已核实的 Atlas Academy CN 正式名称。
RESOURCE_DISPLAY_NAMES = {
    "呼符": "呼符",
    "圣晶片": "圣晶片",
    "金苹果": "黄金果实",
    "银苹果": "白银果实",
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


def _safe_item_display_name(value: Any) -> str:
    """仅展示可读物品名称；过滤内部占位值和带 ID 的诊断文本。"""
    if not isinstance(value, str):
        return "未知物品"
    name = value.strip()
    lowered = name.casefold()
    if (
        not name
        or name.isdigit()
        or lowered in {"null", "none", "undefined", "n/a", "nil"}
        or lowered.startswith((
            "未知", "unknown", "召唤对象", "礼物对象",
            "title_", "msg_",
        ))
        or re.fullmatch(r"(?:id\s*[:：#]?\s*)?\d+", name, re.IGNORECASE)
    ):
        return "未知物品"
    return name


def _format_login_summary(
    summary: str,
) -> tuple[list[str], list[str]]:
    """压缩账号摘要，并用跨运行快照计算资源变化。"""
    values = {}
    inventory_values = {}
    login_lines = []
    section = ""

    for raw in str(summary or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("服务器时间："):
            continue
        if line.startswith(("好友 ID：", "今日获得友情点：", "御主：", "当前 AP：", "本次签到周期：")):
            key, _, value = line.partition("：")
            values[key] = value.strip()
            continue
        if line == "资源库存：":
            section = "inventory"
            continue
        if line.startswith("本次规则奖励："):
            section = "rewards"
            continue
        if line.startswith("本次实际领取："):
            section = "login_bonus"
            login_lines.append(line)
            continue
        if line.startswith("活动奖励："):
            section = "campaign_bonus"
            login_lines.append(line)
            continue
        if line.startswith("七日签到规则："):
            section = "rules"
            continue
        if section == "inventory":
            name, sep, value = line.partition("：")
            if sep and name in RESOURCE_DISPLAY_NAMES:
                inventory_values[name] = value.strip()
            continue
        if section == "rewards" and line.startswith("-"):
            login_lines.append("今日规则奖励：" + line.lstrip("- ").strip())
        elif section in ("login_bonus", "campaign_bonus"):
            if line.startswith("-"):
                login_lines.append(line.lstrip("- ").strip())
            elif "：" in line:
                login_lines.append(line)

    cycle = values.get("本次签到周期")
    if cycle:
        login_lines.insert(0, f"七日签到：{cycle}")

    master_lines = [
        values.get("御主", "御主资料：未获取"),
        f"好友 ID：{values.get('好友 ID', '未获取')}",
    ]
    if "当前 AP" in values:
        master_lines.append(f"当前 AP：{values['当前 AP']}")

    snapshot_path = Path("data/cn_inventory_snapshot.json")
    summary_text = str(summary or "")
    snapshot_available = (
        "资源库存：" in summary_text
        and "TopLogin 未返回 userItem 快照" not in summary_text
    )
    partial = "当前只有 updated 增量" in summary_text

    current = {}
    for name, raw_value in inventory_values.items():
        if re.fullmatch(r"-?\d+", raw_value):
            current[name] = int(raw_value)
        elif raw_value == "完整快照已证实但未出现":
            current[name] = 0

    baseline = {}
    try:
        loaded = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            baseline = {
                name: value for name, value in loaded.items()
                if name in RESOURCE_DISPLAY_NAMES and isinstance(value, int)
            }
    except (OSError, ValueError, TypeError):
        pass

    changes = []
    dirty = False
    if not snapshot_available:
        changes.append("本次未取得库存快照")
    elif not current:
        changes.append("库存数据未包含可比较的数量")
    elif not baseline and partial:
        changes.append("库存数据不完整，等待完整快照建立基线")
    elif not baseline:
        baseline = dict(current)
        dirty = True
        changes.append("已建立完整库存基线，本次不计算变化")
    else:
        for name, value in current.items():
            if name not in baseline:
                baseline[name] = value
                dirty = True
                continue
            previous = baseline[name]
            delta = value - previous
            if delta:
                sign = "+" if delta > 0 else ""
                changes.append(
                    f"{RESOURCE_DISPLAY_NAMES[name]}：{sign}{delta}（{previous} → {value}）"
                )
                baseline[name] = value
                dirty = True

    if dirty:
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = snapshot_path.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(baseline, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(snapshot_path)

    if not changes:
        changes.append("资源库存无变化")
    master_lines.append("资源变化：")
    master_lines.extend(f"- {item}" for item in changes)
    return login_lines, master_lines


def _collect_gift_results(log_messages: list[str]) -> list[str]:
    """解析礼物领取状态，并保留领取模块输出的逐项物品明细。"""
    results = []
    collecting_details = False
    detail_heading_added = False

    for raw in log_messages:
        message = str(raw).strip()

        # fgo_cn.py 在所有领取请求结束后统一输出物品明细。
        # 旧解析器没有识别这个标题及后续 "- 名称 ×数量" 行，
        # 导致物品已经成功领取，却在 Discord 报告中被静默丢弃。
        if message == "礼物领取成功明细：":
            collecting_details = True
            continue

        if collecting_details:
            if message.startswith("- "):
                if not detail_heading_added:
                    results.append("领取物品：")
                    detail_heading_added = True
                results.append(message)
                continue
            collecting_details = False

        if message.startswith("礼物盒发现 "):
            match = re.search(r"发现 (\d+) 件可自动领取的礼物", message)
            if match:
                results.append(f"发现 {match.group(1)} 件可自动领取的礼物")

            # 跳过数量只是汇总；具体名称和数量由逐件日志提供。
            # 不向 Discord 展示“选择型礼物”这种内部分类词。

        elif message.startswith("礼物 ") and " 跳过：" in message:
            detail = message.split(" 跳过：", 1)[1].strip()
            detail = re.sub(
                r"（素材兑换券，需手动选择）$",
                "（需手动选择）",
                detail,
            )
            if detail:
                results.append(f"跳过：{detail}")

        elif message.startswith("礼物领取成功:"):
            # 兼容旧版本日志格式。
            results.append(
                "领取成功：" + message.split(":", 1)[1].strip()
            )

        elif message.startswith("礼物领取跳过:"):
            detail = message.split(":", 1)[1].strip()
            # 旧版只有汇总数量，没有具体物品名称；不输出内部分类词。
            if not re.search(r"仅发现\s*\d+\s*件选择型礼物", detail):
                results.append("跳过：" + detail)

        elif message == "礼物盒为空，无需领取":
            results.append("已检查，礼物盒为空")

        elif message.startswith("礼物领取结束:"):
            results.append(message)

        elif message.startswith("礼物 ") and any(
            label in message
            for label in ("请求失败:", "领取失败:", "领取结果未知:")
        ):
            # 不把服务器原始 JSON、错误码或内部字段推送到 Discord。
            # 只保留玩家需要知道的结果；领取失败/未知均不计入成功。
            if "领取结果未知:" in message:
                results.append("礼物领取结果未知（未计入成功）")
            elif "仓库已满" in message:
                results.append("礼物领取失败：仓库已满")
            elif "领取失败:" in message:
                results.append("礼物领取失败（服务器未接受请求，未计入成功）")
            else:
                results.append("礼物领取请求失败（未计入成功）")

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
            # 服务器明确确认已结束时作为正常状态展示，不隐藏这条结果。
            ended_count += 1
            results.append("已结束：" + message.split("：", 1)[1].strip())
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
        name = _safe_item_display_name(apple.get("name"))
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
    """保留完整报告，由 Discord 发送层负责安全分段。"""
    return "\n".join(lines).strip() + "\n"


def build_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> str:
    """固定模块顺序，逐项报告本次执行状态。"""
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

    lines.extend(["", "【限时友情池及剧情池免费召唤】"])
    if event_results:
        lines.extend(event_results)
    elif not toplogin_done:
        lines.extend(_module_not_reached(False))
    elif event_check_started:
        lines.append("已检查：无需要执行的活动免费召唤")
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
