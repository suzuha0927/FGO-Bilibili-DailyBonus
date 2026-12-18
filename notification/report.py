
# -*- coding: utf-8 -*-
"""FGO 每日任务通知报告生成。"""

from pathlib import Path
from typing import Any


REPORT_FILE = Path("notification_report.txt")
MAX_REPORT_CHARS = 1450

# 只提取已有日志中能够确认任务结果的内容。
TASK_MARKERS = (
    "礼物盒发现",
    "礼物领取成功",
    "礼物领取结束",
    "礼物领取跳过",
    "礼物盒为空",
    "友情池免费状态",
    "免费友情十连",
    "活动免费召唤",
    "活动召唤",
    "剧情召唤",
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


def build_report(
    summary: str,
    log_messages: list[str],
    apple: dict[str, Any] | None,
    elapsed: float,
) -> str:
    """根据签到摘要、任务日志和苹果结果生成通知正文。"""

    lines = [
        "【FGO 每日运行报告】",
        "",
        "一、御主与签到信息",
        summary or "未取得账号摘要",
        "",
        "二、自动任务结果",
    ]

    task_lines = []
    for message in log_messages:
        if any(marker in message for marker in TASK_MARKERS):
            if message not in task_lines:
                task_lines.append(message)

    if task_lines:
        lines.extend(task_lines)
    else:
        lines.append("本次没有记录到礼物或免费召唤任务结果。")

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
