# -*- coding: utf-8 -*-
"""FGO 每日任务通知报告生成。"""

import re
from pathlib import Path
from typing import Any


REPORT_FILE = Path("notification_report.txt")
MAX_REPORT_CHARS = 1450


# 只允许明确的任务结果进入报告。
# 不允许通过宽泛关键词匹配调试日志。
TASK_PREFIXES = (
    "礼物盒发现 ",
    "礼物领取成功:",
    "礼物领取结束:",
    "礼物领取跳过:",
    "礼物盒为空",
    "友情池免费状态:",
    "免费友情十连成功",
    "免费友情十连跳过",
    "开始活动免费召唤：",
    "活动召唤成功：",
    "活动召唤失败：",
    "活动免费召唤停止：",
    "剧情召唤成功：",
    "剧情召唤失败：",
    "商店购买成功：",
    "商店购买失败：",
    "[跳过] 限时",
)

LIMITED_GACHA_SKIP_PATTERN = re.compile(
    r"\[跳过\] 限时.+：本周期已使用(?:（\d{4}-\d{2}-\d{2}）)?"
)


def _format_apple(apple: dict[str, Any] | None) -> list[str]:
    if apple is None:
        return ["苹果合成：未启用"]

    converted = int(apple.get("converted") or 0)
    ap_before = apple.get("ap_before")
    ap_after = apple.get("ap_after")
    errors = apple.get("errors") or []

    if converted > 0:
        line = f"苹果合成：成功 {converted} 个"

        if ap_before is not None and ap_after is not None:
            line += f"（AP {ap_before} → {ap_after}）"

        if errors:
            line += f"\n  后续停止原因：{'; '.join(map(str, errors))}"

        return [line]

    if errors:
        reason = "; ".join(map(str, errors))

        if "未达合成阈值" in reason:
            return [f"苹果合成：跳过（{reason}）"]

        return [f"苹果合成：未完成（{reason}）"]

    return ["苹果合成：未执行或无合成需求"]


def _collect_task_results(log_messages: list[str]) -> list[str]:
    """只收集明确的任务结果，排除请求参数、Atlas诊断等调试日志。"""
    result = []

    for message in log_messages:
        message = str(message).strip()

        if not message:
            continue

        if message.startswith("[Atlas核对]"):
            continue

        if message.startswith("活动召唤请求参数"):
            continue

        if message.startswith("友情池免费状态:"):
            result.append(message)
            continue

        if message.startswith("[跳过] 限时"):
            if LIMITED_GACHA_SKIP_PATTERN.fullmatch(message):
                result.append(message)
            continue

        if message.startswith(TASK_PREFIXES):
            if message not in result:
                result.append(message)

    return result


def build_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> str:
    """生成结构化每日运行报告。

    >>> report = build_report(
    ...     summary="",
    ...     log_messages=[
    ...         "[Atlas核对] ID=123：调试日志",
    ...         "活动召唤请求参数: {'gachaId': 456}",
    ...         "[跳过] 限时召唤卡池：本周期已使用（2026-12-18）",
    ...         "[跳过] 限时召唤卡池：其他调试信息",
    ...         "活动召唤成功：限时卡池，免费十连",
    ...         "礼物领取成功: 英灵结晶·明星之芙芙 ×1",
    ...     ],
    ...     apple=None,
    ...     elapsed=1,
    ... )
    >>> task_lines = [
    ...     line for line in report.splitlines()
    ...     if line.startswith(("[跳过] 限时", "活动召唤成功", "礼物领取成功"))
    ... ]
    >>> task_lines
    ['[跳过] 限时召唤卡池：本周期已使用（2026-12-18）', '活动召唤成功：限时卡池，免费十连', '礼物领取成功: 英灵结晶·明星之芙芙 ×1']
    >>> "[Atlas核对]" in report, "活动召唤请求参数" in report
    (False, False)
    """

    lines = [
        "【FGO 每日运行报告】",
        "",
        "一、御主资料与资源",
        summary or "未取得账号摘要",
        "",
        "二、自动任务结果",
    ]

    task_results = _collect_task_results(log_messages)

    if task_results:
        lines.extend(task_results)
    else:
        lines.append("本次没有记录到明确的礼物或召唤结果。")

    lines.extend([
        "",
        "三、AP 与苹果合成",
        *_format_apple(apple),
        "",
        f"本次运行耗时：{elapsed:.1f} 秒",
    ])

    content = "\n".join(lines).strip()

    if len(content) > MAX_REPORT_CHARS:
        suffix = "\n……（报告过长，后续内容省略）"
        content = content[:MAX_REPORT_CHARS - len(suffix)] + suffix

    return content + "\n"


def write_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> None:
    """原子写入报告，避免产生半截文件。"""

    content = build_report(
        summary=summary,
        log_messages=log_messages,
        apple=apple,
        elapsed=elapsed,
    )

    temp_file = REPORT_FILE.with_suffix(".tmp")
    temp_file.write_text(content, encoding="utf-8")
    temp_file.replace(REPORT_FILE)
