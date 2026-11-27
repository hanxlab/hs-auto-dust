from __future__ import annotations

import datetime
import os
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Callable

from core.logs import (
    LOG_CATEGORIES,
    MAX_IN_MEMORY_LOGS,
    LogEntry,
    format_log_line,
)
from core.paths import get_logs_dir
from ui.theme import (
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GOLD,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_HOVER,
    BG_INPUT,
    BG_MAIN,
    BORDER_SUBTLE,
    DarkScrollbar,
    FG_MUTED,
    FG_SUBTEXT,
    FG_TEXT,
    FONT_FAMILY,
    FONT_MONO,
)

CATEGORY_COLORS: dict[str, str] = {
    "all": ACCENT_GOLD,
    "disenchant": ACCENT_GREEN,
    "skip": ACCENT_CYAN,
    "warn": ACCENT_RED,
    "system": ACCENT_BLUE,
}


class LogTabView(tk.Frame):
    """Dedicated log viewer supporting categorized filtering, search, and export."""

    def __init__(
        self,
        parent: tk.Misc,
        root_win: tk.Tk,
        on_clear_live: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=BG_MAIN)
        self._root_win = root_win
        self._on_clear_live = on_clear_live

        self._live_entries: list[LogEntry] = []
        self._active_category: str = "all"
        self._var_search = tk.StringVar(value="")
        self._var_count_summary = tk.StringVar(value="共 0 条")
        self._cat_buttons: dict[str, tk.Button] = {}
        self._search_after_id: str | None = None

        self._build_ui()
        self._var_search.trace_add("write", self._on_search_changed)

    def _build_ui(self) -> None:
        # Category filter bar
        self._cat_bar = tk.Frame(self, bg=BG_MAIN)
        self._cat_bar.pack(fill="x", pady=(0, 6))
        for cat_key, label in LOG_CATEGORIES:
            btn = tk.Button(
                self._cat_bar,
                text=f"{label} 0",
                command=lambda k=cat_key: self._select_category(k),
                bg=BG_CARD,
                fg=FG_SUBTEXT,
                activebackground=BG_HOVER,
                activeforeground="#ffffff",
                relief="flat",
                font=(FONT_FAMILY, 8, "bold"),
                padx=8,
                pady=4,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 5))
            self._cat_buttons[cat_key] = btn

        # Search + action toolbar
        tool_bar = tk.Frame(self, bg=BG_CARD, padx=8, pady=6)
        tool_bar.pack(fill="x", pady=(0, 6))

        tk.Label(
            tool_bar,
            text="🔍",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", padx=(0, 4))

        search_entry = tk.Entry(
            tool_bar,
            textvariable=self._var_search,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief="flat",
            font=(FONT_FAMILY, 9),
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=3)

        tk.Button(
            tool_bar,
            text="✕",
            command=lambda: self._var_search.set(""),
            bg=BG_CARD,
            fg=FG_MUTED,
            activebackground=BG_HOVER,
            activeforeground=FG_TEXT,
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=4,
            cursor="hand2",
        ).pack(side="left", padx=(2, 6))

        tk.Button(
            tool_bar,
            text="导出日志",
            command=self._export_visible_logs,
            bg=BG_INPUT,
            fg=ACCENT_CYAN,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side="left", padx=(0, 5))

        self._btn_clear = tk.Button(
            tool_bar,
            text="清空日志",
            command=self._clear_live_logs,
            bg=BG_INPUT,
            fg=FG_SUBTEXT,
            activebackground=BG_HOVER,
            activeforeground=ACCENT_RED,
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=8,
            pady=3,
            cursor="hand2",
        )
        self._btn_clear.pack(side="left")

        # Main log text area with custom dark vertical scrollbar
        text_wrap = tk.Frame(
            self,
            bg=BG_INPUT,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
        )
        text_wrap.pack(fill="both", expand=True, pady=(0, 4))

        self._text = tk.Text(
            text_wrap,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            font=(FONT_MONO, 9),
            relief="flat",
            highlightthickness=0,
            state="disabled",
            wrap="char",
            padx=8,
            pady=6,
        )
        self._scrollbar = DarkScrollbar(
            text_wrap,
            command=self._text.yview,
            bg=BG_INPUT,
            width=8,
        )
        self._text.configure(yscrollcommand=self._scrollbar.set)
        self._scrollbar.pack(side="right", fill="y", padx=(2, 2))
        self._text.pack(side="left", fill="both", expand=True)

        self._text.tag_config("info", foreground=FG_TEXT)
        self._text.tag_config("success", foreground=ACCENT_GREEN)
        self._text.tag_config("warn", foreground=ACCENT_GOLD)
        self._text.tag_config("error", foreground=ACCENT_RED)
        self._text.tag_config("muted", foreground=FG_MUTED)

        # Bottom summary line
        tk.Label(
            self,
            textvariable=self._var_count_summary,
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            anchor="w",
        ).pack(fill="x")

        self._refresh_category_buttons()

    def _matches_filter(self, entry: LogEntry) -> bool:
        if self._active_category != "all" and entry.category != self._active_category:
            return False
        kw = self._var_search.get().strip().lower()
        if kw and kw not in entry.msg.lower() and kw not in entry.time.lower():
            return False
        return True

    def add_entry(self, entry: LogEntry) -> None:
        self._live_entries.append(entry)
        trimmed = False
        if len(self._live_entries) > MAX_IN_MEMORY_LOGS:
            del self._live_entries[: len(self._live_entries) - MAX_IN_MEMORY_LOGS]
            trimmed = True

        self._refresh_category_buttons()
        if trimmed:
            self.render()
            return
        if self._matches_filter(entry):
            self._append_line_to_widget(entry)
            self._update_summary_label()

    def show_live_logs(self) -> None:
        """Render current session logs."""
        self.render()

    def clear_live_entries(self) -> None:
        self._live_entries.clear()
        self.render()

    def _clear_live_logs(self) -> None:
        if not self._live_entries:
            return
        if not messagebox.askyesno(
            "清空日志",
            "确定要清空当前会话的全部实时日志吗？\n（不会影响已保存的历史分解流水记录）",
            parent=self._root_win,
        ):
            return
        self._live_entries.clear()
        if self._on_clear_live:
            self._on_clear_live()
        self.render()

    def _select_category(self, cat_key: str) -> None:
        if self._active_category == cat_key:
            return
        self._active_category = cat_key
        self.render()

    def _on_search_changed(self, *_args) -> None:
        if self._search_after_id is not None:
            try:
                self.after_cancel(self._search_after_id)
            except Exception:
                pass
        self._search_after_id = self.after(120, self.render)

    def _refresh_category_buttons(self) -> None:
        entries = self._live_entries
        counts = {k: 0 for k, _ in LOG_CATEGORIES}
        counts["all"] = len(entries)
        for e in entries:
            if e.category in counts:
                counts[e.category] += 1

        for cat_key, label in LOG_CATEGORIES:
            btn = self._cat_buttons.get(cat_key)
            if not btn:
                continue
            is_active = cat_key == self._active_category
            accent = CATEGORY_COLORS.get(cat_key, ACCENT_GOLD)
            btn.configure(
                text=f"{label} {counts[cat_key]}",
                bg=accent if is_active else BG_CARD,
                fg="#1a1b26" if is_active else FG_SUBTEXT,
            )

    def _append_line_to_widget(self, entry: LogEntry) -> None:
        self._text.configure(state="normal")
        self._text.insert("end", format_log_line(entry) + "\n", entry.level)
        self._text.see("end")
        self._text.configure(state="disabled")

    def _update_summary_label(self) -> None:
        entries = self._live_entries
        filtered = [e for e in entries if self._matches_filter(e)]
        self._var_count_summary.set(
            f"本次会话：当前显示 {len(filtered)} 条 / 共 {len(entries)} 条"
        )

    def render(self) -> None:
        self._search_after_id = None
        self._refresh_category_buttons()
        entries = self._live_entries
        filtered = [e for e in entries if self._matches_filter(e)]

        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        if not filtered:
            empty_msg = (
                "当前筛选条件下没有匹配的日志记录。"
                if entries
                else "暂无日志记录。"
            )
            self._text.insert("end", empty_msg + "\n", "muted")
        else:
            for entry in filtered:
                self._text.insert("end", format_log_line(entry) + "\n", entry.level)
            self._text.see("end")
        self._text.configure(state="disabled")
        self._update_summary_label()

    def _export_visible_logs(self) -> None:
        entries = self._live_entries
        filtered = [e for e in entries if self._matches_filter(e)]
        if not filtered:
            messagebox.showinfo("提示", "当前没有可导出的日志内容。", parent=self._root_win)
            return
        logs_dir = get_logs_dir()
        os.makedirs(logs_dir, exist_ok=True)
        default_name = f"auto_dust_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        save_path = filedialog.asksaveasfilename(
            parent=self._root_win,
            initialdir=logs_dir,
            initialfile=default_name,
            defaultextension=".log",
            filetypes=[("日志文件", "*.log;*.txt"), ("所有文件", "*.*")],
            title="导出运行日志",
        )
        if not save_path:
            return
        try:
            with open(save_path, "w", encoding="utf-8") as f:
                for entry in filtered:
                    f.write(format_log_line(entry) + "\n")
            messagebox.showinfo("导出成功", f"已导出 {len(filtered)} 条日志至：\n{save_path}", parent=self._root_win)
        except Exception as exc:
            messagebox.showerror("导出失败", f"保存日志失败：{exc}", parent=self._root_win)
