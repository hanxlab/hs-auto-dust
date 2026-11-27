from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from typing import Callable

from PIL import Image, ImageTk

from core.config import AppConfig
from core.paths import get_qr_asset_path
from core.version import APP_VERSION_TAG, GITHUB_REPO_URL
from ui.theme import (
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GOLD,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_CARD_ALT,
    BG_HOVER,
    BG_INPUT,
    BG_MAIN,
    BORDER_SUBTLE,
    FG_MUTED,
    FG_SUBTEXT,
    FG_TEXT,
    FONT_FAMILY,
    FONT_MONO,
    ScrollableFrame,
)

QR_CARDS = (
    ("wechat_pay.png", "微信赞赏", "微信扫一扫", ACCENT_GREEN),
    ("alipay.png", "支付宝赞赏", "支付宝扫一扫", ACCENT_BLUE),
    ("wechat_contact.png", "联系我", "反馈 Bug / 交流建议", ACCENT_CYAN),
)


def _ellipsize_text(text: str, font_obj: tkfont.Font, max_px: int) -> tuple[str, bool]:
    """Truncate text to a single line with trailing ellipsis if it exceeds max_px."""
    if not text or max_px <= 16 or font_obj.measure(text) <= max_px:
        return text, False
    ellipsis = "…"
    ell_w = font_obj.measure(ellipsis)
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font_obj.measure(text[:mid]) + ell_w <= max_px:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + ellipsis if lo > 0 else ellipsis), True


class _HoverTooltip:
    """Lightweight dark floating tooltip shown on mouse hover."""

    def __init__(self, widget: tk.Misc, text: str) -> None:
        self._widget = widget
        self._text = text
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _show(self, event=None) -> None:
        if self._tip is not None or not self._text:
            return
        try:
            x = (event.x_root if event else self._widget.winfo_rootx()) + 12
            y = (event.y_root if event else self._widget.winfo_rooty()) + 18
            tip = tk.Toplevel(self._widget)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.configure(bg=BORDER_SUBTLE)
            lbl = tk.Label(
                tip,
                text=self._text,
                bg=BG_CARD,
                fg=FG_TEXT,
                font=(FONT_FAMILY, 8),
                padx=8,
                pady=4,
                justify="left",
                wraplength=320,
            )
            lbl.pack(padx=1, pady=1)
            tip.update_idletasks()
            sw = tip.winfo_screenwidth()
            sh = tip.winfo_screenheight()
            tw = tip.winfo_reqwidth()
            th = tip.winfo_reqheight()
            x = max(8, min(x, sw - tw - 8))
            y = max(8, min(y, sh - th - 8))
            tip.geometry(f"+{x}+{y}")
            self._tip = tip
        except Exception:
            self._hide()

    def _hide(self, _event=None) -> None:
        if self._tip is not None:
            try:
                if self._tip.winfo_exists():
                    self._tip.destroy()
            except Exception:
                pass
            self._tip = None


def _format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total} 秒"
    mins, secs = divmod(total, 60)
    if mins < 60:
        return f"{mins} 分 {secs:02d} 秒" if secs else f"{mins} 分钟"
    hours, mins = divmod(mins, 60)
    return f"{hours} 小时 {mins} 分"


def _load_qr_photo(filename: str, size_px: int) -> ImageTk.PhotoImage | None:
    path = get_qr_asset_path(filename)
    if not path:
        return None
    try:
        with Image.open(path) as img:
            img = img.convert("RGB").resize((size_px, size_px), Image.Resampling.LANCZOS)
            return ImageTk.PhotoImage(img)
    except Exception:
        return None


def _build_qr_row(
    parent: tk.Misc,
    qr_size_px: int,
    photo_refs: list[ImageTk.PhotoImage],
) -> tk.Frame:
    row = tk.Frame(parent, bg=BG_MAIN)
    for col_idx, (filename, title, subtitle, accent) in enumerate(QR_CARDS):
        row.columnconfigure(col_idx, weight=1, uniform="qr_col")
        card = tk.Frame(row, bg=BG_CARD, padx=8, pady=12)
        pad_x = (0, 5) if col_idx == 0 else ((5, 0) if col_idx == 2 else (3, 3))
        card.grid(row=0, column=col_idx, sticky="nsew", padx=pad_x)

        tk.Label(
            card,
            text=title,
            bg=BG_CARD,
            fg=accent,
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(pady=(0, 8))

        qr_holder = tk.Frame(card, bg="#ffffff", padx=6, pady=6)
        qr_holder.pack()

        photo = _load_qr_photo(filename, qr_size_px)
        if photo is not None:
            photo_refs.append(photo)
            tk.Label(qr_holder, image=photo, bg="#ffffff", bd=0).pack()
        else:
            tk.Label(
                qr_holder,
                text="二维码缺失",
                bg="#ffffff",
                fg="#666666",
                font=(FONT_FAMILY, 9),
                width=12,
                height=6,
            ).pack()

        tk.Label(
            card,
            text=subtitle,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
        ).pack(pady=(8, 0))

    return row


class SummaryTabView(tk.Frame):
    """In-app settlement tab showing most recent run, lifetime totals, history log, and support link."""

    def __init__(
        self,
        parent: tk.Misc,
        cfg: AppConfig,
        on_clear_stats: Callable[[], None],
        on_go_home: Callable[[], None],
        on_go_support: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=BG_MAIN)
        self._cfg = cfg
        self._on_clear_stats = on_clear_stats
        self._on_go_home = on_go_home
        self._on_go_support = on_go_support
        self._wrap_labels: list[tuple[tk.Label, int]] = []
        self._last_wrap_width = 0
        self._reason_labels: list[tuple[tk.Label, str]] = []
        self._tooltips: list[_HoverTooltip] = []
        self._cell_font = tkfont.Font(family=FONT_FAMILY, size=8)

        # Dynamic StringVars for recent run
        self._var_last_time = tk.StringVar(value="暂无记录")
        self._var_last_cards = tk.StringVar(value="0 张")
        self._var_last_dust = tk.StringVar(value="0 尘")
        self._var_last_elapsed = tk.StringVar(value="0 秒")
        self._var_last_clicks = tk.StringVar(value="0 次")
        self._var_last_meta = tk.StringVar(value="")

        # Dynamic StringVars for lifetime totals
        self._var_total_runs = tk.StringVar(value="累计运行 0 次")
        self._var_total_cards = tk.StringVar(value="0 张")
        self._var_total_dust = tk.StringVar(value="0 尘")
        self._var_total_pages = tk.StringVar(value="0 次")
        self._var_total_saved = tk.StringVar(value="0 秒")
        self._var_total_meta = tk.StringVar(value="")
        self._var_history_count = tk.StringVar(value="最近 0 条")

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self._scroller = ScrollableFrame(self, bg=BG_MAIN, fill_viewport=True)
        self._scroller.pack(fill="both", expand=True)
        body = self._scroller.inner

        # Header row
        top_row = tk.Frame(body, bg=BG_MAIN)
        top_row.pack(fill="x", pady=(0, 8))
        tk.Label(
            top_row,
            text="✨ 分解结算统计",
            bg=BG_MAIN,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
        ).pack(side="left")

        tk.Button(
            top_row,
            text="🗑 清空重置记录",
            command=self._on_clear_stats,
            bg=BG_CARD,
            fg=ACCENT_RED,
            activebackground=BG_HOVER,
            activeforeground=ACCENT_RED,
            relief="flat",
            font=(FONT_FAMILY, 8, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="right")

        # Card 1: Most recent run
        recent_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=9)
        recent_card.pack(fill="x", pady=(0, 8))

        recent_hdr = tk.Frame(recent_card, bg=BG_CARD)
        recent_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(
            recent_hdr,
            text="最近一次分解记录",
            bg=BG_CARD,
            fg=ACCENT_BLUE,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            recent_hdr,
            textvariable=self._var_last_time,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            anchor="e",
        ).pack(side="right")

        recent_strip = tk.Frame(recent_card, bg=BG_CARD_ALT, padx=6, pady=8)
        recent_strip.pack(fill="x", pady=(0, 6))
        self._build_4cell_strip(
            recent_strip,
            (
                ("成功分解", self._var_last_cards, ACCENT_GREEN),
                ("获得奥术之尘", self._var_last_dust, ACCENT_GOLD),
                ("本次耗时", self._var_last_elapsed, ACCENT_BLUE),
                ("约省手点", self._var_last_clicks, ACCENT_CYAN),
            ),
        )

        last_meta_lbl = tk.Label(
            recent_card,
            textvariable=self._var_last_meta,
            bg=BG_CARD,
            fg=FG_SUBTEXT,
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=460,
        )
        last_meta_lbl.pack(fill="x")
        self._wrap_labels.append((last_meta_lbl, 44))

        # Card 2: Lifetime history
        total_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=9)
        total_card.pack(fill="x", pady=(0, 8))

        total_hdr = tk.Frame(total_card, bg=BG_CARD)
        total_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(
            total_hdr,
            text="总历史记录",
            bg=BG_CARD,
            fg=ACCENT_GREEN,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            total_hdr,
            textvariable=self._var_total_runs,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            anchor="e",
        ).pack(side="right")

        total_strip = tk.Frame(total_card, bg=BG_CARD_ALT, padx=6, pady=8)
        total_strip.pack(fill="x", pady=(0, 6))
        self._build_4cell_strip(
            total_strip,
            (
                ("累计分解", self._var_total_cards, ACCENT_GREEN),
                ("获得奥术之尘", self._var_total_dust, ACCENT_GOLD),
                ("累计翻页", self._var_total_pages, ACCENT_BLUE),
                ("累计约省", self._var_total_saved, ACCENT_CYAN),
            ),
        )

        total_meta_lbl = tk.Label(
            total_card,
            textvariable=self._var_total_meta,
            bg=BG_CARD,
            fg=FG_SUBTEXT,
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=460,
        )
        total_meta_lbl.pack(fill="x")
        self._wrap_labels.append((total_meta_lbl, 44))

        # Card 3: Recent run history ledger (expands to fill remaining height)
        history_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=9)
        history_card.pack(fill="both", expand=True, pady=(0, 8))

        hist_hdr = tk.Frame(history_card, bg=BG_CARD)
        hist_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(
            hist_hdr,
            text="近期分解流水",
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            hist_hdr,
            textvariable=self._var_history_count,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            anchor="e",
        ).pack(side="right")

        table_wrap = tk.Frame(history_card, bg=BG_INPUT, padx=8, pady=6)
        table_wrap.pack(fill="both", expand=True)

        self._history_scroller = ScrollableFrame(table_wrap, bg=BG_INPUT, fill_viewport=True)
        self._history_scroller.pack(fill="both", expand=True)
        self._history_table = self._history_scroller.inner

        # Support jump banner pinned at bottom (no QR codes shown here)
        support_card = tk.Frame(body, bg=BG_CARD_ALT, padx=12, pady=9)
        support_card.pack(fill="x", pady=(0, 2))

        support_text = tk.Label(
            support_card,
            text="免费开源小工具，如果帮你省下了手动拆卡的时间，欢迎请我喝杯奶茶或提建议 ☕",
            bg=BG_CARD_ALT,
            fg=FG_SUBTEXT,
            font=(FONT_FAMILY, 8),
            anchor="w",
            justify="left",
            wraplength=460,
        )
        support_text.pack(fill="x", pady=(0, 7))
        self._wrap_labels.append((support_text, 44))

        btn_row = tk.Frame(support_card, bg=BG_CARD_ALT)
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="🏠 返回自动分解",
            command=self._on_go_home,
            bg=BG_CARD,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            btn_row,
            text="☕ 赞赏支持 / 联系我 ›",
            command=self._on_go_support,
            bg=ACCENT_GOLD,
            fg="#1a1b26",
            activebackground="#ebb975",
            activeforeground="#1a1b26",
            relief="flat",
            font=(FONT_FAMILY, 9, "bold"),
            padx=14,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        body.bind("<Configure>", self._update_wraps, add="+")

    @staticmethod
    def _build_4cell_strip(
        parent: tk.Frame,
        metrics: tuple[tuple[str, tk.StringVar, str], ...],
    ) -> None:
        for idx, (label, var, color) in enumerate(metrics):
            parent.columnconfigure(idx, weight=1, uniform="m_col")
            cell = tk.Frame(parent, bg=BG_CARD_ALT)
            cell.grid(row=0, column=idx, sticky="nsew", padx=2)
            tk.Label(
                cell,
                textvariable=var,
                bg=BG_CARD_ALT,
                fg=color,
                font=(FONT_FAMILY, 11, "bold"),
            ).pack()
            tk.Label(
                cell,
                text=label,
                bg=BG_CARD_ALT,
                fg=FG_MUTED,
                font=(FONT_FAMILY, 8),
            ).pack(pady=(2, 0))

    def refresh(self) -> None:
        cfg = self._cfg

        # Recent run
        has_recent = cfg.last_run_disenchanted > 0 or bool(cfg.last_run_time)
        if has_recent:
            self._var_last_time.set(cfg.last_run_time or "最近一次")
            self._var_last_cards.set(f"{cfg.last_run_disenchanted:,} 张")
            if cfg.last_run_dust_unknown > 0 and cfg.last_run_dust_gained > 0:
                self._var_last_dust.set(f"≥+{cfg.last_run_dust_gained:,} 尘")
            elif cfg.last_run_dust_gained > 0:
                self._var_last_dust.set(f"+{cfg.last_run_dust_gained:,} 尘")
            else:
                self._var_last_dust.set("0 尘")
            self._var_last_elapsed.set(_format_duration(cfg.last_run_elapsed_seconds))
            est_clicks = cfg.last_run_disenchanted * 3 + cfg.last_run_page_turns
            self._var_last_clicks.set(f"{est_clicks:,} 次")

            parts = [
                f"结束原因：{cfg.last_run_reason or '运行结束'}",
                f"翻页 {cfg.last_run_page_turns} 次",
                f"跳过 {cfg.last_run_skipped} 格",
            ]
            if cfg.last_run_dust_unknown > 0:
                parts.append(f"{cfg.last_run_dust_unknown} 张未识别单卡尘数")
            self._var_last_meta.set(" · ".join(parts))
        else:
            self._var_last_time.set("暂无记录")
            self._var_last_cards.set("0 张")
            self._var_last_dust.set("0 尘")
            self._var_last_elapsed.set("0 秒")
            self._var_last_clicks.set("0 次")
            self._var_last_meta.set(
                "尚未完成正式分解，在「分解」页完成一次正式分解后将自动记录战果。"
            )

        # Lifetime totals
        self._var_total_runs.set(f"累计运行 {cfg.total_runs} 次")
        self._var_total_cards.set(f"{cfg.total_disenchanted:,} 张")
        self._var_total_dust.set(
            f"+{cfg.total_dust_gained:,} 尘" if cfg.total_dust_gained > 0 else "0 尘"
        )
        self._var_total_pages.set(f"{cfg.total_page_turns:,} 次")
        est_saved_sec = cfg.total_disenchanted * 4.5
        self._var_total_saved.set(_format_duration(est_saved_sec))

        est_total_clicks = cfg.total_disenchanted * 3 + cfg.total_page_turns
        if cfg.total_disenchanted > 0:
            self._var_total_meta.set(
                f"历史累计约省下 {est_total_clicks:,} 次手动点击操作（约 {_format_duration(est_saved_sec)}）。"
            )
        else:
            self._var_total_meta.set("开始你的第一次自动分解吧！历史战果会保存在本地配置中。")

        # Recent run history grid table (uniform equal-width columns + single-line ellipsis tooltip)
        history = cfg.run_history if isinstance(cfg.run_history, list) else []
        self._var_history_count.set(f"最近 {len(history)} 条（最多保留 20 条）")

        for tip in self._tooltips:
            tip._hide()
        self._tooltips.clear()
        self._reason_labels.clear()
        for child in self._history_table.winfo_children():
            child.destroy()

        if not history:
            tk.Label(
                self._history_table,
                text="暂无分解流水记录。\n每次正式分解结束后，会自动记录时间、张数、获得尘数与耗时。",
                bg=BG_INPUT,
                fg=FG_MUTED,
                font=(FONT_FAMILY, 9),
                justify="left",
                anchor="nw",
                pady=4,
            ).pack(fill="x", anchor="nw")
        else:
            grid = tk.Frame(self._history_table, bg=BG_INPUT)
            grid.pack(fill="x", anchor="nw")
            col_specs = (
                ("时间", "w"),
                ("分解", "center"),
                ("获尘", "center"),
                ("耗时", "center"),
                ("原因", "w"),
            )
            for col_idx, (title, anchor) in enumerate(col_specs):
                grid.columnconfigure(col_idx, weight=1, uniform="hist_col")
                tk.Label(
                    grid,
                    text=title,
                    bg=BG_INPUT,
                    fg=FG_MUTED,
                    font=(FONT_FAMILY, 8, "bold"),
                    anchor=anchor,
                    padx=4,
                ).grid(row=0, column=col_idx, sticky="ew", pady=(0, 4))

            tk.Frame(grid, bg=BORDER_SUBTLE, height=1).grid(
                row=1, column=0, columnspan=len(col_specs), sticky="ew", pady=(0, 4)
            )

            table_w = self._history_scroller.winfo_width()
            col_px = max(72, (table_w if table_w > 120 else 440) // len(col_specs) - 10)

            for r_idx, item in enumerate(history, start=2):
                ts = str(item.get("time", ""))[5:16] or "--"
                cards = int(item.get("disenchanted", 0))
                dust = int(item.get("dust_gained", 0))
                unk = int(item.get("dust_unknown", 0))
                elapsed = _format_duration(float(item.get("elapsed_seconds", 0.0)))
                full_reason = str(item.get("reason", "")) or "运行结束"
                short_reason, truncated = _ellipsize_text(full_reason, self._cell_font, col_px)
                dust_str = f"≥+{dust:,}" if unk > 0 and dust > 0 else f"+{dust:,}"

                row_bg = BG_INPUT if r_idx % 2 == 0 else BG_CARD_ALT
                cells = (
                    (ts, FG_SUBTEXT, FONT_MONO, "w"),
                    (f"{cards:,}张", ACCENT_GREEN, FONT_FAMILY, "center"),
                    (dust_str, ACCENT_GOLD, FONT_MONO, "center"),
                    (elapsed, FG_TEXT, FONT_FAMILY, "center"),
                    (short_reason, FG_MUTED, FONT_FAMILY, "w"),
                )
                for col_idx, (val, fg, font_name, anchor) in enumerate(cells):
                    lbl = tk.Label(
                        grid,
                        text=val,
                        bg=row_bg,
                        fg=fg,
                        font=(font_name, 8),
                        anchor=anchor,
                        padx=4,
                        pady=3,
                    )
                    lbl.grid(row=r_idx, column=col_idx, sticky="ew")
                    if col_idx == 4:
                        self._reason_labels.append((lbl, full_reason))
                        if truncated:
                            lbl.configure(cursor="hand2")
                        self._tooltips.append(_HoverTooltip(lbl, full_reason))

        self._history_scroller._update_scrollregion()

    def _update_wraps(self, event) -> None:
        width = max(260, event.width)
        if abs(width - self._last_wrap_width) < 2:
            return
        self._last_wrap_width = width
        for lbl, pad in self._wrap_labels:
            try:
                lbl.configure(wraplength=max(200, width - pad))
            except Exception:
                pass
        if self._reason_labels:
            col_px = max(64, (width - 48) // 5 - 10)
            for lbl, full_reason in self._reason_labels:
                try:
                    short_reason, truncated = _ellipsize_text(
                        full_reason, self._cell_font, col_px
                    )
                    lbl.configure(
                        text=short_reason,
                        cursor="hand2" if truncated else "",
                    )
                except Exception:
                    pass
        self._scroller._schedule_scrollregion()

    def scroll_to_top(self) -> None:
        self._scroller.scroll_to_top()


class SupportTabView(tk.Frame):
    """In-app support tab displaying WeChat/Alipay donation QRs, contact QR, and project info."""

    def __init__(
        self,
        parent: tk.Misc,
        cfg: AppConfig,
        on_go_home: Callable[[], None],
        on_go_summary: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=BG_MAIN)
        self._cfg = cfg
        self._on_go_home = on_go_home
        self._on_go_summary = on_go_summary
        self._photo_refs: list[ImageTk.PhotoImage] = []
        self._wrap_labels: list[tuple[tk.Label, int]] = []
        self._last_wrap_width = 0
        self._var_intro = tk.StringVar(value="")

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self._scroller = ScrollableFrame(self, bg=BG_MAIN, fill_viewport=True)
        self._scroller.pack(fill="both", expand=True)
        body = self._scroller.inner

        dpi_scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        qr_px = int(round(130 * dpi_scale))

        # Hero card
        hero = tk.Frame(body, bg=BG_CARD_ALT, padx=12, pady=12)
        hero.pack(fill="x", pady=(0, 10))

        title_row = tk.Frame(hero, bg=BG_CARD_ALT)
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text="☕ 赞赏支持 & 联系我",
            bg=BG_CARD_ALT,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            title_row,
            text=APP_VERSION_TAG,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            padx=6,
            pady=2,
        ).pack(side="right")

        intro_lbl = tk.Label(
            hero,
            textvariable=self._var_intro,
            bg=BG_CARD_ALT,
            fg=FG_SUBTEXT,
            font=(FONT_FAMILY, 9),
            anchor="w",
            justify="left",
            wraplength=460,
        )
        intro_lbl.pack(fill="x", pady=(6, 0))
        self._wrap_labels.append((intro_lbl, 44))

        # QR cards row
        qr_row = _build_qr_row(body, qr_px, self._photo_refs)
        qr_row.pack(fill="x", pady=(0, 10))

        # Project info & feedback guide card (fills middle visually)
        info_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=11)
        info_card.pack(fill="x", pady=(0, 10))

        tk.Label(
            info_card,
            text="ℹ 关于本工具 & 问题反馈指引",
            bg=BG_CARD,
            fg=ACCENT_BLUE,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        notes = [
            "完全免费开源（MIT协议），无任何广告、收费墙或联网上报，所有统计仅保存在本地。",
            "纯视觉图像识别+模拟键鼠，不注入进程、不读取游戏内存、不修改炉石客户端文件。",
            "如果遇到识别不准、分辨率适配或者炉石更新改了界面，欢迎扫码找我，或者去 GitHub 提 Issue。",
            "反馈问题时建议附上「分解」页导出的运行日志与当前炉石分辨率，方便更快定位。",
        ]
        for line in notes:
            row = tk.Frame(info_card, bg=BG_CARD)
            row.pack(fill="x", pady=(0, 4))
            tk.Label(
                row,
                text="•",
                bg=BG_CARD,
                fg=ACCENT_GOLD,
                font=(FONT_FAMILY, 9, "bold"),
                width=2,
                anchor="nw",
            ).pack(side="left", anchor="n")
            lbl = tk.Label(
                row,
                text=line,
                bg=BG_CARD,
                fg=FG_TEXT,
                font=(FONT_FAMILY, 9),
                justify="left",
                anchor="nw",
                wraplength=440,
            )
            lbl.pack(side="left", fill="x", expand=True)
            self._wrap_labels.append((lbl, 50))

        # Flexible spacer to push footer cleanly to bottom of viewport
        tk.Frame(body, bg=BG_MAIN).pack(fill="both", expand=True)

        # Divider + Footer action bar pinned to bottom
        tk.Frame(body, bg=BORDER_SUBTLE, height=1).pack(fill="x", pady=(4, 10))
        footer = tk.Frame(body, bg=BG_MAIN)
        footer.pack(fill="x", pady=(0, 4))

        tk.Button(
            footer,
            text="⭐ GitHub 开源主页",
            command=lambda: webbrowser.open(GITHUB_REPO_URL),
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            activebackground=BG_HOVER,
            activeforeground=ACCENT_GOLD,
            relief="flat",
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            footer,
            text="🏠 返回自动分解",
            command=self._on_go_home,
            bg=ACCENT_GOLD,
            fg="#1a1b26",
            activebackground="#ebb975",
            activeforeground="#1a1b26",
            relief="flat",
            font=(FONT_FAMILY, 9, "bold"),
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="right")

        tk.Button(
            footer,
            text="📊 查看结算统计",
            command=self._on_go_summary,
            bg=BG_CARD,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=(0, 6))

        body.bind("<Configure>", self._update_wraps, add="+")

    def refresh(self) -> None:
        cfg = self._cfg
        if cfg.total_disenchanted > 0:
            dust_part = (
                f"，累计获得奥术之尘+{cfg.total_dust_gained:,}"
                if cfg.total_dust_gained > 0
                else ""
            )
            prefix = f"已累计为你自动分解{cfg.total_disenchanted:,}张卡{dust_part}。"
        else:
            prefix = ""
        self._var_intro.set(
            f"{prefix}自己平时玩炉石缺尘、手动拆卡太累才写了这个免费开源的小工具。如果帮你也省下了不少时间，欢迎请我喝杯奶茶；遇到 bug 或有想法也可以扫码找我。"
        )

    def _update_wraps(self, event) -> None:
        width = max(260, event.width)
        if abs(width - self._last_wrap_width) < 2:
            return
        self._last_wrap_width = width
        for lbl, pad in self._wrap_labels:
            try:
                lbl.configure(wraplength=max(200, width - pad))
            except Exception:
                pass
        self._scroller._schedule_scrollregion()

    def scroll_to_top(self) -> None:
        self._scroller.scroll_to_top()
