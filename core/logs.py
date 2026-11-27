from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field

from core.paths import get_logs_dir

LOG_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("all", "全部"),
    ("disenchant", "分解"),
    ("skip", "保护/跳过"),
    ("warn", "警告/异常"),
    ("system", "系统/操作"),
)

CATEGORY_SHORT_TAG: dict[str, str] = {
    "disenchant": "分解",
    "skip": "保护",
    "warn": "警告",
    "system": "系统",
}

MAX_IN_MEMORY_LOGS = 2000


@dataclass(frozen=True)
class LogEntry:
    time: str
    level: str  # info | success | warn | error
    category: str  # disenchant | skip | warn | system
    msg: str


def classify_log(level: str, msg: str) -> str:
    """根据日志级别与内容自动归类到固定日志分类。"""
    text = msg or ""
    if (
        level == "error"
        or "[调试]" in text
        or "识别失败" in text
        or "未命中" in text
        or "多次点击未关闭" in text
        or "缺少" in text
        or "运行异常" in text
        or "未找到" in text
    ):
        return "warn"
    if (
        "[白名单保护]" in text
        or "[跳过]" in text
        or "职业切换" in text
        or "防误拆" in text
        or "触发二次确认弹窗" in text
    ):
        return "skip"
    if (
        "分解完成" in text
        or "[演练]" in text
        or "[校准]" in text
        or "运行结束：共分解" in text
        or "最大分解上限" in text
    ):
        return "disenchant"
    if level == "warn":
        return "warn"
    return "system"


def get_run_logs_dir() -> str:
    return os.path.join(get_logs_dir(), "runs")


def save_run_logs(run_id: str, entries: list[LogEntry]) -> str | None:
    """将单次运行的完整结构化日志持久化为 JSONL 文件，返回相对文件名。"""
    if not run_id or not entries:
        return None
    runs_dir = get_run_logs_dir()
    os.makedirs(runs_dir, exist_ok=True)
    safe_id = "".join(ch for ch in run_id if ch.isalnum() or ch in ("_", "-"))
    if not safe_id:
        return None
    filename = f"run_{safe_id}.jsonl"
    out_path = os.path.join(runs_dir, filename)
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            for entry in entries:
                f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        return filename
    except Exception:
        return None


def resolve_run_log_path(log_file: str | None) -> str | None:
    if not log_file or not isinstance(log_file, str):
        return None
    if os.path.isabs(log_file):
        return log_file if os.path.isfile(log_file) else None
    candidate = os.path.join(get_run_logs_dir(), os.path.basename(log_file))
    return candidate if os.path.isfile(candidate) else None


def load_run_logs(log_file: str | None) -> list[LogEntry] | None:
    """读取历史某次运行的 JSONL 日志；文件不存在时返回 None。"""
    path = resolve_run_log_path(log_file)
    if not path:
        return None
    entries: list[LogEntry] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                data = json.loads(line)
                if not isinstance(data, dict):
                    continue
                level = str(data.get("level", "info"))
                msg = str(data.get("msg", ""))
                cat = str(data.get("category", "")) or classify_log(level, msg)
                ts = str(data.get("time", ""))
                entries.append(LogEntry(time=ts, level=level, category=cat, msg=msg))
    except Exception:
        return None
    return entries


def format_log_line(entry: LogEntry) -> str:
    tag = CATEGORY_SHORT_TAG.get(entry.category, "系统")
    return f"[{entry.time}] [{tag}] {entry.msg}"


def format_duration(seconds: float) -> str:
    """将秒数格式化为简洁的中文时长文本。"""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total} 秒"
    mins, secs = divmod(total, 60)
    if mins < 60:
        return f"{mins} 分 {secs:02d} 秒" if secs else f"{mins} 分钟"
    hours, mins = divmod(mins, 60)
    return f"{hours} 小时 {mins} 分"


DUST_RARITY_LABELS: dict[int, str] = {
    5: "普通",
    20: "稀有",
    50: "金色普通",
    100: "史诗 / 金色稀有",
    400: "传说 / 金色史诗",
    1600: "金色传说",
}

_RE_DISENCHANT_DUST = re.compile(r"\(\+(\d+)\s*尘\)")
_RE_CALIBRATE_CARD = re.compile(r"([+-]?\d+)\s*张")
_RE_CALIBRATE_DUST = re.compile(r"已修正[^）]*?([+-]?\d+)\s*尘")


@dataclass(frozen=True)
class DustBreakdownItem:
    unit_dust: int | None
    rarity_label: str
    count: int
    total_dust: int


@dataclass(frozen=True)
class RunLogSummary:
    """单次分解运行的汇总视图模型。"""

    time: str
    disenchanted: int
    dust_gained: int
    dust_unknown: int
    page_turns: int
    skipped: int
    elapsed_seconds: float
    reason: str
    est_clicks: int
    has_log_file: bool
    total_log_count: int
    dust_breakdown: list[DustBreakdownItem] = field(default_factory=list)
    skip_breakdown: list[tuple[str, int]] = field(default_factory=list)
    warnings: list[LogEntry] = field(default_factory=list)
    calibrated_cards: int = 0
    calibrated_dust: int = 0


def summarize_run_logs(
    record: dict | None,
    entries: list[LogEntry] | None,
) -> RunLogSummary:
    """结合单次流水记录与当次 JSONL 日志，聚合生成单次分解总结。"""
    rec = record if isinstance(record, dict) else {}
    log_list = list(entries) if entries is not None else []
    has_log_file = entries is not None

    dust_counts: dict[int, int] = {}
    unknown_dust_count = 0
    skip_counts: dict[str, int] = {}
    warnings: list[LogEntry] = []
    calibrated_cards = 0
    calibrated_dust = 0

    for entry in log_list:
        msg = entry.msg or ""
        if "分解完成" in msg:
            m = _RE_DISENCHANT_DUST.search(msg)
            if m:
                unit = int(m.group(1))
                dust_counts[unit] = dust_counts.get(unit, 0) + 1
            else:
                unknown_dust_count += 1
        elif "[校准]" in msg:
            mc = _RE_CALIBRATE_CARD.search(msg)
            if mc:
                calibrated_cards += int(mc.group(1))
            md = _RE_CALIBRATE_DUST.search(msg)
            if md:
                calibrated_dust += int(md.group(1))
        elif "[白名单保护]" in msg:
            skip_counts["套牌白名单保护"] = skip_counts.get("套牌白名单保护", 0) + 1
        elif "[跳过]" in msg:
            if "免费赠送卡" in msg:
                key = "免费赠送卡"
            elif "无法制作" in msg:
                key = "无法制作"
            elif "不可分解或为空槽" in msg:
                key = "不可分解 / 空槽"
            elif "二次确认弹窗" in msg:
                key = "二次确认取消跳过"
            else:
                key = "其他跳过"
            skip_counts[key] = skip_counts.get(key, 0) + 1
        elif "多次点击未关闭" in msg and "跳过" in msg:
            skip_counts["确认弹窗异常跳过"] = skip_counts.get("确认弹窗异常跳过", 0) + 1

        if (entry.level in ("warn", "error") or entry.category == "warn") and "[白名单保护]" not in msg:
            warnings.append(entry)

    dust_breakdown: list[DustBreakdownItem] = []
    for unit in sorted(dust_counts.keys(), reverse=True):
        cnt = dust_counts[unit]
        label = DUST_RARITY_LABELS.get(unit, "全额 / 特殊返尘")
        dust_breakdown.append(
            DustBreakdownItem(
                unit_dust=unit,
                rarity_label=label,
                count=cnt,
                total_dust=unit * cnt,
            )
        )
    if unknown_dust_count > 0:
        dust_breakdown.append(
            DustBreakdownItem(
                unit_dust=None,
                rarity_label="未识别单卡尘数",
                count=unknown_dust_count,
                total_dust=0,
            )
        )

    skip_breakdown = sorted(
        ((k, v) for k, v in skip_counts.items() if v > 0),
        key=lambda item: (-item[1], item[0]),
    )

    disenchanted = int(rec.get("disenchanted", sum(dust_counts.values()) + unknown_dust_count))
    dust_gained = int(rec.get("dust_gained", sum(u * c for u, c in dust_counts.items())))
    dust_unknown = int(rec.get("dust_unknown", unknown_dust_count))
    page_turns = int(rec.get("page_turns", 0))
    skipped = int(rec.get("skipped", sum(skip_counts.values())))
    elapsed_seconds = float(rec.get("elapsed_seconds", 0.0))
    reason = str(rec.get("reason", "")) or "运行结束"
    time_str = str(rec.get("time", "")) or "历史记录"
    est_clicks = disenchanted * 3 + page_turns

    return RunLogSummary(
        time=time_str,
        disenchanted=disenchanted,
        dust_gained=dust_gained,
        dust_unknown=dust_unknown,
        page_turns=page_turns,
        skipped=skipped,
        elapsed_seconds=elapsed_seconds,
        reason=reason,
        est_clicks=est_clicks,
        has_log_file=has_log_file,
        total_log_count=len(log_list),
        dust_breakdown=dust_breakdown,
        skip_breakdown=skip_breakdown,
        warnings=warnings,
        calibrated_cards=calibrated_cards,
        calibrated_dust=calibrated_dust,
    )


def format_run_summary_text(summary: RunLogSummary) -> str:
    """将单次运行总结格式化为可导出的纯文本报告。"""
    dust_str = (
        f"≥+{summary.dust_gained:,} 尘"
        if summary.dust_unknown > 0 and summary.dust_gained > 0
        else (f"+{summary.dust_gained:,} 尘" if summary.dust_gained > 0 else "0 尘")
    )
    lines = [
        f"=== 分解总结 ({summary.time}) ===",
        f"成功分解：{summary.disenchanted:,} 张",
        f"获得奥术之尘：{dust_str}",
        f"本次耗时：{format_duration(summary.elapsed_seconds)}",
        f"约省手点：{summary.est_clicks:,} 次",
        f"翻页次数：{summary.page_turns:,} 次",
        f"跳过格数：{summary.skipped:,} 格",
        f"结束原因：{summary.reason}",
    ]
    if summary.dust_unknown > 0:
        lines.append(f"未识别单卡尘数：{summary.dust_unknown:,} 张")
    if summary.calibrated_cards != 0 or summary.calibrated_dust != 0:
        lines.append(
            f"到账校准修正：{summary.calibrated_cards:+d} 张 / {summary.calibrated_dust:+d} 尘"
        )

    if summary.dust_breakdown:
        lines.append("")
        lines.append("--- 分解尘数分布 ---")
        for item in summary.dust_breakdown:
            if item.unit_dust is not None:
                lines.append(
                    f"  +{item.unit_dust} 尘（{item.rarity_label}）：{item.count} 张，小计 +{item.total_dust:,} 尘"
                )
            else:
                lines.append(f"  {item.rarity_label}：{item.count} 张")

    if summary.skip_breakdown:
        lines.append("")
        lines.append("--- 跳过与保护统计 ---")
        for reason_label, cnt in summary.skip_breakdown:
            lines.append(f"  {reason_label}：{cnt} 格")

    if summary.warnings:
        lines.append("")
        lines.append("--- 提示 / 异常记录 ---")
        for entry in summary.warnings:
            lines.append(f"  [{entry.time}] {entry.msg}")

    return "\n".join(lines) + "\n"
