from __future__ import annotations

import datetime
import os
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox

import keyboard

from core.config import AppConfig, load_config, save_config
from core.engine import AutoDustEngine, EngineStats
from core.paths import get_app_icon_path, get_logs_dir
from core.version import APP_VERSION_TAG, UpdateInfo, check_for_updates_async
from core.window import (
    apply_dark_window_backdrop,
    compute_right_aligned_pos,
    find_hearthstone_window,
    focus_window,
    get_foreground_window_info,
    get_root_hwnd,
    get_work_area,
    hide_window_no_activate,
    is_current_process_admin,
    is_window_process_elevated,
    set_window_cloaked,
    show_window_no_activate,
)
from ui.calibrate_wizard import CalibrateWizard
from ui.config_view import ConfigTabView
from ui.overlay import PreviewOverlay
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
from ui.support_view import SummaryTabView, SupportTabView
from ui.tips_view import FirstRunTipsDialog, TipsTabView

APP_TITLE = "炉石传说自动分卡助手"

CONFIRM_ACTION_LABELS = {
    "confirm": "自动点击「确认」",
    "skip": "自动取消并跳过该卡",
    "ignore": "不处理（保留弹窗）",
}
LABEL_TO_CONFIRM_ACTION = {v: k for k, v in CONFIRM_ACTION_LABELS.items()}

_KEYSYM_MAP = {
    "prior": "page up",
    "next": "page down",
    "return": "enter",
    "kp_enter": "enter",
    "backspace": "backspace",
    "delete": "delete",
    "insert": "insert",
    "home": "home",
    "end": "end",
    "pause": "pause",
    "scroll_lock": "scroll lock",
    "space": "space",
    "minus": "-",
    "equal": "=",
    "bracketleft": "[",
    "bracketright": "]",
    "backslash": "\\",
    "semicolon": ";",
    "apostrophe": "'",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "grave": "`",
    **{f"kp_{d}": str(d) for d in range(10)},
}
_IGNORED_MODIFIERS = {
    "shift_l",
    "shift_r",
    "control_l",
    "control_r",
    "alt_l",
    "alt_r",
    "super_l",
    "super_r",
    "win_l",
    "win_r",
    "caps_lock",
    "num_lock",
}


class HearthstoneAutoDustApp:
    def __init__(self) -> None:
        self.cfg: AppConfig = load_config()
        self.root = tk.Tk()
        # Hide default small white Tk window until full dark UI and geometry are ready
        self.root.withdraw()
        self.root.title(f"{APP_TITLE} {APP_VERSION_TAG}")
        self._apply_window_icon(self.root)
        self._dpi_scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        win_w = int(round(540 * self._dpi_scale))
        min_h = int(round(400 * self._dpi_scale))
        hs_found = find_hearthstone_window(self.cfg.window_keywords)
        work_area = get_work_area(hs_found[0] if hs_found else None)
        max_fit_h = max(min_h, work_area.height - int(round(48 * self._dpi_scale)))
        win_h = min(int(round(win_w * 1.5)), max_fit_h)
        win_x, win_y = compute_right_aligned_pos(
            win_w,
            win_h,
            work_area,
            anchor="center",
            margin_right=int(round(28 * self._dpi_scale)),
            margin_y=int(round(24 * self._dpi_scale)),
        )
        self.root.geometry(f"{win_w}x{win_h}+{win_x}+{win_y}")
        self.root.minsize(int(round(500 * self._dpi_scale)), min_h)
        self.root.configure(bg=BG_MAIN)
        self.root.attributes("-topmost", self.cfg.always_on_top)

        self._self_hwnd: int | None = None
        self._overlay: PreviewOverlay | None = None
        self._calibrate_wizard: CalibrateWizard | None = None
        self._mini_win: tk.Toplevel | None = None
        self._mini_hwnd: int | None = None
        self._is_mini_mode = False
        self._closing = False
        self._stats_recorded_for_run = False
        self._run_lock_widgets: list[tk.Widget] = []
        self._confirm_popup: tk.Toplevel | None = None
        self._mini_stats_var = tk.StringVar(value="分解 0 | +0 尘 | 跳过 0 | 翻页 0")
        self._mini_status_var = tk.StringVar(value="运行中...")
        self._recording_hotkey = False
        self._hotkey_focus_bind_id: str | None = None
        self._active_tab = "home"
        self._tab_buttons: dict[str, tuple[tk.Frame, tk.Label, tk.Label, tk.Frame]] = {}
        self._tab_frames: dict[str, tk.Frame] = {}

        self._init_vars()
        self._build_ui()

        self.root.update_idletasks()
        child_hwnd = self.root.winfo_id()
        self._self_hwnd = get_root_hwnd(child_hwnd)
        apply_dark_window_backdrop(self._self_hwnd, BG_MAIN, child_hwnd=child_hwnd)
        self._show_window_without_flash(
            self.root,
            self._self_hwnd,
            topmost=self.cfg.always_on_top,
            activate=True,
        )

        self.engine = AutoDustEngine(
            on_log=self._on_engine_log,
            on_stats=self._on_engine_stats,
            on_finished=self._on_engine_finished,
            exclude_hwnd=self._self_hwnd,
        )

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_hearthstone_status()
        check_for_updates_async(self._on_update_available)

        if not self.cfg.tips_acknowledged:
            self.root.after(220, self._show_first_run_tips)

    @staticmethod
    def _apply_window_icon(win: tk.Misc) -> None:
        icon_path = get_app_icon_path()
        if icon_path:
            try:
                win.iconbitmap(icon_path)  # type: ignore[attr-defined]
            except Exception:
                pass

    def _init_vars(self) -> None:
        self.var_dry_run = tk.BooleanVar(value=self.cfg.dry_run)
        self.var_skip_plus_one = tk.BooleanVar(value=self.cfg.skip_plus_one_dust)
        self.var_stop_class = tk.BooleanVar(value=self.cfg.stop_on_class_switch)
        self.var_auto_focus = tk.BooleanVar(value=self.cfg.auto_focus_hearthstone)
        self.var_auto_mini = tk.BooleanVar(value=self.cfg.auto_mini_mode)
        self.var_sound = tk.BooleanVar(value=self.cfg.play_sound_on_finish)
        self.var_always_on_top = tk.BooleanVar(value=self.cfg.always_on_top)

        action_label = CONFIRM_ACTION_LABELS.get(
            self.cfg.confirm_dialog_action, CONFIRM_ACTION_LABELS["confirm"]
        )
        self.var_confirm_action = tk.StringVar(value=action_label)
        self.var_max_count = tk.StringVar(value=str(self.cfg.max_count))
        self.var_stop_key = tk.StringVar(value=self.cfg.stop_key.upper())

        self.var_hs_status = tk.StringVar(value="正在检测炉石传说窗口...")
        self.var_stat_cards = tk.StringVar(value="0")
        self.var_stat_dust_gained = tk.StringVar(value="+0")
        self.var_stat_page = tk.StringVar(value="0")
        self.var_stat_state = tk.StringVar(value="就绪")

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_MAIN, padx=14, pady=10)
        outer.pack(fill="both", expand=True)

        # Header
        header = tk.Frame(outer, bg=BG_MAIN)
        header.pack(fill="x", pady=(0, 6))
        tk.Label(
            header,
            text=APP_TITLE,
            bg=BG_MAIN,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 15, "bold"),
        ).pack(side="left")

        tk.Label(
            header,
            text=APP_VERSION_TAG,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            padx=6,
            pady=2,
        ).pack(side="left", padx=(8, 0), pady=(4, 0))

        self._hs_badge = tk.Label(
            header,
            textvariable=self.var_hs_status,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
            padx=10,
            pady=4,
        )
        self._hs_badge.pack(side="right")

        # Non-intrusive update notification banner (hidden unless a newer release exists)
        self._update_banner = tk.Frame(outer, bg="#1f2d3d", padx=10, pady=5)
        self._update_banner_label = tk.Label(
            self._update_banner,
            text="",
            bg="#1f2d3d",
            fg=ACCENT_CYAN,
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        )
        self._update_banner_label.pack(side="left", fill="x", expand=True)
        self._update_download_btn = tk.Button(
            self._update_banner,
            text="前往下载 ›",
            bg=ACCENT_BLUE,
            fg="#1a1b26",
            activebackground="#9ab8ff",
            activeforeground="#1a1b26",
            relief="flat",
            font=(FONT_FAMILY, 8, "bold"),
            padx=8,
            pady=2,
            cursor="hand2",
        )
        self._update_download_btn.pack(side="left", padx=(6, 4))
        tk.Button(
            self._update_banner,
            text="✕",
            command=lambda: self._update_banner.pack_forget(),
            bg="#1f2d3d",
            fg=FG_MUTED,
            activebackground="#1f2d3d",
            activeforeground=FG_TEXT,
            relief="flat",
            font=(FONT_FAMILY, 8, "bold"),
            padx=4,
            cursor="hand2",
        ).pack(side="right")

        # Admin warning banner (hidden unless needed)
        self._admin_banner = tk.Label(
            outer,
            text="⚠ 检测到炉石传说以管理员权限运行，本程序当前权限不足！请关闭后右键「以管理员身份运行」。",
            bg="#3b2029",
            fg=ACCENT_RED,
            font=(FONT_FAMILY, 9, "bold"),
            padx=10,
            pady=6,
            anchor="w",
            wraplength=560,
            justify="left",
        )

        # Custom dark tab bar
        self._nav_bar = tk.Frame(outer, bg=BG_MAIN)
        self._nav_bar.pack(fill="x", pady=(2, 6))
        nav_sep = tk.Frame(outer, bg=BORDER_SUBTLE, height=1)
        nav_sep.pack(fill="x", pady=(0, 8))

        for key, icon, label in (
            ("home", "🏠", "分解"),
            ("summary", "📊", "结算"),
            ("config", "⚙", "配置"),
            ("tips", "📖", "提示"),
        ):
            self._create_tab_item(key, icon, label, side="left", padx=(0, 6))

        # Right-aligned in-app Support tab
        self._create_tab_item("support", "☕", "支持", side="right", padx=(6, 0))

        # Content stack
        self._content_area = tk.Frame(outer, bg=BG_MAIN)
        self._content_area.pack(fill="both", expand=True)

        self._home_scroller = ScrollableFrame(
            self._content_area, bg=BG_MAIN, fill_viewport=True
        )
        self._build_home_tab(self._home_scroller.inner)
        self._tab_frames["home"] = self._home_scroller

        self._summary_view = SummaryTabView(
            self._content_area,
            cfg=self.cfg,
            on_clear_stats=self._clear_stats,
            on_go_home=lambda: self._switch_tab("home"),
            on_go_support=lambda: self._switch_tab("support"),
        )
        self._tab_frames["summary"] = self._summary_view

        self._config_view = ConfigTabView(
            self._content_area,
            root_win=self.root,
            cfg=self.cfg,
            get_exclude_hwnd=lambda: self._self_hwnd,
            is_engine_running=lambda: self.engine.is_running,
            on_config_changed=self._save_config_silent,
            on_reset_all=self._reset_all_defaults,
            on_log=self._append_log,
        )
        self._tab_frames["config"] = self._config_view

        self._tips_view = TipsTabView(
            self._content_area,
            on_go_home=lambda: self._switch_tab("home"),
            on_go_config=lambda: self._switch_tab("config"),
            on_open_support=lambda: self._switch_tab("support"),
        )
        self._tab_frames["tips"] = self._tips_view

        self._support_view = SupportTabView(
            self._content_area,
            cfg=self.cfg,
            on_go_home=lambda: self._switch_tab("home"),
            on_go_summary=lambda: self._switch_tab("summary"),
        )
        self._tab_frames["support"] = self._support_view

        outer.bind(
            "<Configure>",
            lambda e: self._admin_banner.config(wraplength=max(200, e.width - 40)),
        )

        self._switch_tab("home")

    def _create_tab_item(
        self,
        key: str,
        icon: str,
        label: str,
        *,
        side: str,
        padx: tuple[int, int],
    ) -> None:
        tab_wrap = tk.Frame(self._nav_bar, bg=BG_MAIN)
        tab_wrap.pack(side=side, padx=padx)

        btn_box = tk.Frame(tab_wrap, bg=BG_MAIN, padx=11, pady=8, cursor="hand2")
        btn_box.pack(fill="x")

        icon_lbl = tk.Label(
            btn_box,
            text=icon,
            bg=BG_MAIN,
            fg=ACCENT_GOLD if key == "support" else FG_MUTED,
            font=("Segoe UI Emoji", 10),
            cursor="hand2",
            anchor="center",
            pady=0,
        )
        icon_lbl.pack(side="left", padx=(0, 5), pady=(1, 0))

        text_lbl = tk.Label(
            btn_box,
            text=label,
            bg=BG_MAIN,
            fg=ACCENT_GOLD if key == "support" else FG_MUTED,
            font=(FONT_FAMILY, 10, "bold"),
            cursor="hand2",
            anchor="center",
            pady=0,
        )
        text_lbl.pack(side="left")

        indicator = tk.Frame(tab_wrap, bg=BG_MAIN, height=3)
        indicator.pack(fill="x")

        def _on_enter(_e, k=key):
            if self._active_tab != k:
                for w in (btn_box, icon_lbl, text_lbl):
                    w.configure(bg=BG_HOVER)

        def _on_leave(_e, k=key):
            if self._active_tab != k:
                for w in (btn_box, icon_lbl, text_lbl):
                    w.configure(bg=BG_MAIN)

        for widget in (btn_box, icon_lbl, text_lbl):
            widget.bind("<Button-1>", lambda _e, k=key: self._switch_tab(k))
            widget.bind("<Enter>", _on_enter)
            widget.bind("<Leave>", _on_leave)

        self._tab_buttons[key] = (btn_box, icon_lbl, text_lbl, indicator)

    def _switch_tab(self, tab_key: str) -> None:
        if self._recording_hotkey:
            self._cancel_hotkey_record()
        if self._active_tab == "config" and tab_key != "config":
            self._config_view.save_pending_fields()
        self._active_tab = tab_key
        for key, frame in self._tab_frames.items():
            if key == tab_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        for key, (btn_box, icon_lbl, text_lbl, indicator) in self._tab_buttons.items():
            if key == tab_key:
                bg = BG_CARD
                fg = ACCENT_GOLD
                ind_bg = ACCENT_GOLD
            else:
                bg = BG_MAIN
                fg = ACCENT_GOLD if key == "support" else FG_MUTED
                ind_bg = BG_MAIN
            btn_box.configure(bg=bg)
            icon_lbl.configure(bg=bg, fg=fg)
            text_lbl.configure(bg=bg, fg=fg)
            indicator.configure(bg=ind_bg)

        if tab_key == "home":
            self._home_scroller._update_scrollregion()
        elif tab_key == "summary":
            self._summary_view.refresh()
            self._summary_view.scroll_to_top()
        elif tab_key == "config":
            self._config_view.refresh_all_templates()
            self._config_view._scroller.scroll_to_top()
        elif tab_key == "tips":
            self._tips_view.scroll_to_top()
        elif tab_key == "support":
            self._support_view.refresh()
            self._support_view.scroll_to_top()

    def _build_home_tab(self, parent: tk.Frame) -> None:
        # Compact Pre-flight reminder banner with link to full tips
        tip_frame = tk.Frame(parent, bg=BG_CARD_ALT, padx=10, pady=7)
        tip_frame.pack(fill="x", pady=(0, 8))

        tip_top = tk.Frame(tip_frame, bg=BG_CARD_ALT)
        tip_top.pack(fill="x")
        tip_label = tk.Label(
            tip_top,
            text="使用前请确认：已在炉石「我的收藏」左下角筛好目标扩展包，并停留在目标职业第 1 页；首次建议先勾「演练模式」。",
            bg=BG_CARD_ALT,
            fg=FG_SUBTEXT,
            font=(FONT_FAMILY, 9),
            justify="left",
            anchor="w",
        )
        tip_label.pack(side="left", fill="x", expand=True)

        tk.Button(
            tip_top,
            text="详细提示 ›",
            command=lambda: self._switch_tab("tips"),
            bg=BG_CARD_ALT,
            fg=ACCENT_CYAN,
            activebackground=BG_CARD,
            activeforeground=ACCENT_GOLD,
            relief="flat",
            font=(FONT_FAMILY, 8, "bold"),
            padx=6,
            cursor="hand2",
        ).pack(side="right", padx=(6, 0))

        tip_frame.bind(
            "<Configure>",
            lambda e: tip_label.config(wraplength=max(200, e.width - 105)),
        )

        # Primary Action Buttons
        action_bar = tk.Frame(parent, bg=BG_MAIN)
        action_bar.pack(fill="x", pady=(0, 8))

        self._btn_start = tk.Button(
            action_bar,
            text="▶ 开始自动分解",
            command=self._toggle_start_stop,
            bg=ACCENT_GOLD,
            fg="#1a1b26",
            activebackground="#ebb975",
            activeforeground="#1a1b26",
            relief="flat",
            font=(FONT_FAMILY, 10, "bold"),
            padx=14,
            pady=8,
            cursor="hand2",
        )
        self._btn_start.pack(side="left", padx=(0, 6))

        self._btn_preview = self._make_secondary_btn(
            action_bar, "👁 预览落点", self._show_preview_overlay
        )
        self._btn_preview.pack(side="left", padx=(0, 6))

        self._btn_calibrate = self._make_secondary_btn(
            action_bar, "🎯 校准坐标", self._open_calibrate_wizard
        )
        self._btn_calibrate.pack(side="left", padx=(0, 6))

        self._btn_reset = self._make_secondary_btn(
            action_bar, "↺ 恢复坐标", self._reset_coordinates
        )
        self._btn_reset.pack(side="left")

        # Settings Card
        settings_card = tk.Frame(parent, bg=BG_CARD, padx=12, pady=10)
        settings_card.pack(fill="x", pady=(0, 8))

        hdr_row = tk.Frame(settings_card, bg=BG_CARD)
        hdr_row.pack(fill="x", pady=(0, 6))
        tk.Label(
            hdr_row,
            text="常用运行设置",
            bg=BG_CARD,
            fg=ACCENT_BLUE,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side="left")

        tk.Button(
            hdr_row,
            text="识别不准？去替换模板 / 调参数 ›",
            command=lambda: self._switch_tab("config"),
            bg=BG_CARD,
            fg=FG_MUTED,
            activebackground=BG_CARD,
            activeforeground=ACCENT_GOLD,
            relief="flat",
            font=(FONT_FAMILY, 8),
            cursor="hand2",
        ).pack(side="right")

        # Checkboxes in 2 columns
        chk_grid = tk.Frame(settings_card, bg=BG_CARD)
        chk_grid.pack(fill="x", pady=(0, 6))
        chk_grid.columnconfigure(0, weight=1)
        chk_grid.columnconfigure(1, weight=1)

        chk_dry = self._make_checkbox(
            chk_grid, "演练模式（仅识别不点击分解，首次推荐）", self.var_dry_run, fg=ACCENT_GOLD
        )
        chk_dry.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))

        chk_skip = self._make_checkbox(chk_grid, "跳过免费赠送卡", self.var_skip_plus_one)
        chk_skip.grid(row=1, column=0, sticky="w", pady=2)
        chk_class = self._make_checkbox(chk_grid, "跨职业自动停止保护", self.var_stop_class)
        chk_class.grid(row=1, column=1, sticky="w", pady=2)
        chk_focus = self._make_checkbox(chk_grid, "开始时自动切到炉石窗口", self.var_auto_focus)
        chk_focus.grid(row=2, column=0, sticky="w", pady=2)
        chk_mini = self._make_checkbox(chk_grid, "运行时切换为置顶悬浮条", self.var_auto_mini)
        chk_mini.grid(row=2, column=1, sticky="w", pady=2)
        chk_sound = self._make_checkbox(chk_grid, "结束时播放提示音", self.var_sound)
        chk_sound.grid(row=3, column=0, sticky="w", pady=2)
        chk_top = self._make_checkbox(chk_grid, "窗口始终置顶", self.var_always_on_top)
        chk_top.grid(row=3, column=1, sticky="w", pady=2)
        self._run_lock_widgets.extend(
            [chk_dry, chk_skip, chk_class, chk_focus, chk_mini, chk_sound, chk_top]
        )

        # Confirm dialog strategy row
        confirm_row = tk.Frame(settings_card, bg=BG_CARD)
        confirm_row.pack(fill="x", pady=(6, 4))
        tk.Label(
            confirm_row,
            text="遇到二次确认弹窗：",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", padx=(0, 6))

        self._confirm_box = tk.Frame(
            confirm_row,
            bg=BG_INPUT,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            cursor="hand2",
        )
        self._confirm_box.pack(side="left")

        self._confirm_lbl = tk.Label(
            self._confirm_box,
            textvariable=self.var_confirm_action,
            bg=BG_INPUT,
            fg=FG_TEXT,
            font=(FONT_FAMILY, 9),
            width=16,
            anchor="w",
            padx=8,
            pady=4,
            cursor="hand2",
        )
        self._confirm_lbl.pack(side="left")

        self._confirm_arrow = tk.Label(
            self._confirm_box,
            text="▾",
            bg=BG_INPUT,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 9),
            padx=7,
            pady=4,
            cursor="hand2",
        )
        self._confirm_arrow.pack(side="right")

        for widget in (self._confirm_box, self._confirm_lbl, self._confirm_arrow):
            widget.bind("<Button-1>", self._toggle_confirm_popup)
            widget.bind("<Enter>", lambda _e: self._set_confirm_hover(True))
            widget.bind("<Leave>", lambda _e: self._set_confirm_hover(False))

        # Numeric & click-to-record hotkey row
        params_row = tk.Frame(settings_card, bg=BG_CARD)
        params_row.pack(fill="x", pady=(6, 0))

        max_entry = self._make_inline_field(
            params_row, "最大分解数(0不限):", self.var_max_count, width=6
        )
        self._run_lock_widgets.append(max_entry)

        tk.Label(
            params_row,
            text="停止快捷键:",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", padx=(6, 4))

        self._hotkey_btn = tk.Button(
            params_row,
            textvariable=self.var_stop_key,
            command=self._start_hotkey_record,
            bg=BG_INPUT,
            fg=ACCENT_GOLD,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_MONO, 9, "bold"),
            width=10,
            pady=2,
            cursor="hand2",
        )
        self._hotkey_btn.pack(side="left")
        tk.Label(
            params_row,
            text="(点击按键录制)",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
        ).pack(side="left", padx=(6, 0))

        # Live Stats Card
        stats_card = tk.Frame(parent, bg=BG_CARD, padx=12, pady=8)
        stats_card.pack(fill="x", pady=(0, 8))
        for i in range(4):
            stats_card.columnconfigure(i, weight=1)

        self._make_stat_cell(stats_card, "已分解", self.var_stat_cards, ACCENT_GREEN, 0)
        self._make_stat_cell(stats_card, "获得奥术之尘", self.var_stat_dust_gained, ACCENT_GOLD, 1)
        self._make_stat_cell(stats_card, "已翻页", self.var_stat_page, ACCENT_BLUE, 2)
        self._make_stat_cell(stats_card, "当前状态", self.var_stat_state, ACCENT_CYAN, 3)

        # Log Panel
        log_header = tk.Frame(parent, bg=BG_MAIN)
        log_header.pack(fill="x", pady=(0, 4))
        tk.Label(
            log_header,
            text="运行日志",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left")

        tk.Button(
            log_header,
            text="清空日志",
            command=self._clear_logs,
            bg=BG_MAIN,
            fg=FG_MUTED,
            activebackground=BG_CARD,
            activeforeground=FG_TEXT,
            relief="flat",
            font=(FONT_FAMILY, 8),
            cursor="hand2",
        ).pack(side="right")

        tk.Button(
            log_header,
            text="导出日志",
            command=self._export_logs,
            bg=BG_MAIN,
            fg=FG_MUTED,
            activebackground=BG_CARD,
            activeforeground=ACCENT_CYAN,
            relief="flat",
            font=(FONT_FAMILY, 8),
            cursor="hand2",
        ).pack(side="right", padx=(0, 8))

        self._log_box = tk.Text(
            parent,
            height=6,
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
        self._log_box.pack(fill="both", expand=True)
        self._log_box.tag_config("info", foreground=FG_TEXT)
        self._log_box.tag_config("success", foreground=ACCENT_GREEN)
        self._log_box.tag_config("warn", foreground=ACCENT_GOLD)
        self._log_box.tag_config("error", foreground=ACCENT_RED)

        self._append_log(
            "info",
            "程序已就绪。点击「预览落点」可检查对齐，或先勾选「演练模式」试跑；识别不准可到「⚙ 配置」替换按钮图。",
        )

    def _show_first_run_tips(self) -> None:
        def on_done(ack: bool, open_guide: bool) -> None:
            if ack:
                self.cfg.tips_acknowledged = True
                save_config(self.cfg)
            if open_guide:
                self._switch_tab("tips")

        FirstRunTipsDialog(self.root, on_done=on_done)

    def _start_hotkey_record(self) -> None:
        if self.engine.is_running:
            return
        if self._recording_hotkey:
            self._cancel_hotkey_record()
            return
        self._recording_hotkey = True
        self.var_stop_key.set("请按键...")
        self._hotkey_btn.configure(bg=ACCENT_GOLD, fg="#1a1b26")
        self.root.bind("<KeyPress>", self._on_hotkey_capture)
        self._hotkey_focus_bind_id = self.root.bind(
            "<FocusOut>", self._on_hotkey_focus_out, add="+"
        )
        self.root.focus_force()

    def _cancel_hotkey_record(self) -> None:
        if not self._recording_hotkey:
            return
        self._recording_hotkey = False
        try:
            self.root.unbind("<KeyPress>")
            if self._hotkey_focus_bind_id:
                self.root.unbind("<FocusOut>", self._hotkey_focus_bind_id)
        except Exception:
            pass
        self._hotkey_focus_bind_id = None
        self._hotkey_btn.configure(bg=BG_INPUT, fg=ACCENT_GOLD)
        self.var_stop_key.set(self.cfg.stop_key.upper())

    def _on_hotkey_focus_out(self, event) -> None:
        # Cancel recording if the whole window lost focus
        if self._recording_hotkey and event.widget is self.root:
            self._cancel_hotkey_record()

    def _on_hotkey_capture(self, event) -> None:
        if not self._recording_hotkey:
            return
        keysym = str(event.keysym or "")
        lower = keysym.lower()
        if lower in _IGNORED_MODIFIERS:
            return

        self._cancel_hotkey_record()

        if lower == "escape":
            return

        mapped = _KEYSYM_MAP.get(lower, lower)
        if not mapped:
            return
        try:
            keyboard.parse_hotkey(mapped)
        except Exception:
            self._append_log("warn", f"按键 [{keysym}] 暂不支持作为全局停止快捷键，请换用 F1-F12 或常规按键。")
            return

        self.cfg.stop_key = mapped
        self.var_stop_key.set(mapped.upper())
        save_config(self.cfg)
        self._append_log("info", f"停止快捷键已设置为 [{mapped.upper()}]。")

    def _make_secondary_btn(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=BG_CARD,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=9,
            pady=8,
            cursor="hand2",
        )

    def _make_checkbox(
        self, parent: tk.Misc, text: str, variable: tk.BooleanVar, fg: str = FG_TEXT
    ) -> tk.Checkbutton:
        return tk.Checkbutton(
            parent,
            text=text,
            variable=variable,
            bg=BG_CARD,
            fg=fg,
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            activeforeground=fg,
            font=(FONT_FAMILY, 9),
            command=self._sync_and_save_config,
            cursor="hand2",
        )

    def _make_inline_field(
        self, parent: tk.Misc, label: str, var: tk.StringVar, width: int = 6
    ) -> tk.Entry:
        tk.Label(
            parent,
            text=label,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", padx=(0, 4))
        entry = tk.Entry(
            parent,
            textvariable=var,
            width=width,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief="flat",
            font=(FONT_MONO, 9),
            justify="center",
        )
        entry.pack(side="left", padx=(0, 10), ipady=3)
        entry.bind("<FocusOut>", lambda _e: self._sync_and_save_config())
        return entry

    def _make_stat_cell(
        self, parent: tk.Misc, label: str, var: tk.StringVar, color: str, col: int
    ) -> None:
        cell = tk.Frame(parent, bg=BG_CARD)
        cell.grid(row=0, column=col, sticky="nsew", padx=4)
        tk.Label(
            cell, text=label, bg=BG_CARD, fg=FG_MUTED, font=(FONT_FAMILY, 8)
        ).pack()
        tk.Label(
            cell,
            textvariable=var,
            bg=BG_CARD,
            fg=color,
            font=(FONT_FAMILY, 12, "bold"),
        ).pack()

    def _set_confirm_hover(self, hovered: bool) -> None:
        bg = BG_HOVER if hovered else BG_INPUT
        border = ACCENT_GOLD if hovered else BORDER_SUBTLE
        self._confirm_box.configure(bg=bg, highlightbackground=border)
        self._confirm_lbl.configure(bg=bg)
        self._confirm_arrow.configure(bg=bg)

    def _close_confirm_popup(self) -> None:
        if self._confirm_popup is not None:
            try:
                if self._confirm_popup.winfo_exists():
                    self._confirm_popup.destroy()
            except Exception:
                pass
            self._confirm_popup = None

    def _toggle_confirm_popup(self, _event=None) -> None:
        if self.engine.is_running:
            return
        if self._confirm_popup is not None and self._confirm_popup.winfo_exists():
            self._close_confirm_popup()
            return

        self.root.update_idletasks()
        x = self._confirm_box.winfo_rootx()
        y = self._confirm_box.winfo_rooty() + self._confirm_box.winfo_height() + 2
        w = max(160, self._confirm_box.winfo_width())

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=BORDER_SUBTLE)

        inner = tk.Frame(popup, bg=BG_CARD, padx=0, pady=2)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        current = self.var_confirm_action.get()
        for label in CONFIRM_ACTION_LABELS.values():
            is_cur = label == current
            item = tk.Label(
                inner,
                text=label,
                bg=BG_CARD,
                fg=ACCENT_GOLD if is_cur else FG_TEXT,
                font=(FONT_FAMILY, 9, "bold" if is_cur else "normal"),
                anchor="w",
                padx=10,
                pady=5,
                cursor="hand2",
            )
            item.pack(fill="x")
            item.bind("<Enter>", lambda _e, lbl=item: lbl.configure(bg=BG_HOVER, fg=ACCENT_GOLD))
            item.bind(
                "<Leave>",
                lambda _e, lbl=item, sel=is_cur: lbl.configure(
                    bg=BG_CARD, fg=ACCENT_GOLD if sel else FG_TEXT
                ),
            )
            item.bind("<Button-1>", lambda _e, v=label: self._select_confirm_action(v))

        popup.update_idletasks()
        h = popup.winfo_reqheight()
        popup.geometry(f"{w}x{h}+{x}+{y}")
        popup.bind("<FocusOut>", lambda _e: self._close_confirm_popup())
        popup.bind("<Escape>", lambda _e: self._close_confirm_popup())
        popup.focus_force()
        self._confirm_popup = popup

    def _select_confirm_action(self, label: str) -> None:
        self._close_confirm_popup()
        self.var_confirm_action.set(label)
        self._sync_and_save_config()

    def _save_config_silent(self) -> None:
        save_config(self.cfg)

    def _sync_and_save_config(self) -> bool:
        self.cfg.dry_run = self.var_dry_run.get()
        self.cfg.skip_plus_one_dust = self.var_skip_plus_one.get()
        self.cfg.stop_on_class_switch = self.var_stop_class.get()
        self.cfg.auto_focus_hearthstone = self.var_auto_focus.get()
        self.cfg.auto_mini_mode = self.var_auto_mini.get()
        self.cfg.play_sound_on_finish = self.var_sound.get()
        self.cfg.always_on_top = self.var_always_on_top.get()
        self.root.attributes("-topmost", self.cfg.always_on_top)

        self.cfg.confirm_dialog_action = LABEL_TO_CONFIRM_ACTION.get(
            self.var_confirm_action.get(), "confirm"
        )
        self.cfg.auto_confirm_dialog = self.cfg.confirm_dialog_action == "confirm"

        try:
            max_c = int(self.var_max_count.get().strip())
            if max_c < 0:
                raise ValueError
            self.cfg.max_count = max_c
        except ValueError:
            self.var_max_count.set(str(self.cfg.max_count))

        save_config(self.cfg)
        return True

    def _refresh_home_vars_from_config(self) -> None:
        self.var_dry_run.set(self.cfg.dry_run)
        self.var_skip_plus_one.set(self.cfg.skip_plus_one_dust)
        self.var_stop_class.set(self.cfg.stop_on_class_switch)
        self.var_auto_focus.set(self.cfg.auto_focus_hearthstone)
        self.var_auto_mini.set(self.cfg.auto_mini_mode)
        self.var_sound.set(self.cfg.play_sound_on_finish)
        self.var_always_on_top.set(self.cfg.always_on_top)
        self.root.attributes("-topmost", self.cfg.always_on_top)
        action_lbl = CONFIRM_ACTION_LABELS.get(
            self.cfg.confirm_dialog_action, CONFIRM_ACTION_LABELS["confirm"]
        )
        self.var_confirm_action.set(action_lbl)
        self.var_max_count.set(str(self.cfg.max_count))
        self.var_stop_key.set(self.cfg.stop_key.upper())

    def _reset_all_defaults(self) -> None:
        self.cfg.reset_all_defaults(keep_tips_ack=True)
        save_config(self.cfg)
        self._refresh_home_vars_from_config()
        self._append_log("info", "已将所有坐标、运行选项和高级参数恢复为出厂默认值。")

    def _poll_hearthstone_status(self) -> None:
        found = find_hearthstone_window(self.cfg.window_keywords, exclude_hwnd=self._self_hwnd)
        if found:
            hwnd, _title, rect = found
            self.var_hs_status.set(f"● 已检测到炉石 ({rect.width}×{rect.height})")
            self._hs_badge.config(fg=ACCENT_GREEN)

            elevated = is_window_process_elevated(hwnd)
            if elevated is True and not is_current_process_admin():
                if not self._admin_banner.winfo_ismapped():
                    self._admin_banner.pack(fill="x", pady=(0, 6), before=self._nav_bar)
            else:
                if self._admin_banner.winfo_ismapped():
                    self._admin_banner.pack_forget()
        else:
            self.var_hs_status.set("○ 未检测到炉石传说窗口")
            self._hs_badge.config(fg=FG_MUTED)
            if self._admin_banner.winfo_ismapped():
                self._admin_banner.pack_forget()

        self.root.after(1500, self._poll_hearthstone_status)

    def _show_preview_overlay(self) -> None:
        if self._overlay is not None:
            self._overlay.close()
            self._overlay = None
            return

        self._sync_and_save_config()
        found = find_hearthstone_window(self.cfg.window_keywords, exclude_hwnd=self._self_hwnd)
        if not found:
            messagebox.showwarning(
                "未找到炉石传说",
                "请先打开炉石传说（窗口化或无边框全屏，不要最小化），再点击「预览落点」。",
                parent=self.root,
            )
            return

        _hwnd, _title, client_rect = found
        self._overlay = PreviewOverlay(
            self.root,
            self.cfg,
            client_rect,
            duration_ms=5000,
            on_close=self._on_overlay_closed,
        )
        self._append_log(
            "info",
            f"已在炉石窗口 ({client_rect.width}×{client_rect.height}) 上显示落点预览（5 秒后自动关闭）。",
        )

    def _on_overlay_closed(self) -> None:
        self._overlay = None

    def _open_calibrate_wizard(self) -> None:
        if self.engine.is_running:
            return
        if self._calibrate_wizard is not None and self._calibrate_wizard.is_open():
            self._calibrate_wizard.focus()
            return
        self._sync_and_save_config()
        self._calibrate_wizard = CalibrateWizard(
            self.root,
            self.cfg,
            exclude_hwnd=self._self_hwnd,
            on_saved=self._on_calibration_saved,
            on_closed=self._on_calibration_closed,
        )

    def _on_calibration_closed(self) -> None:
        self._calibrate_wizard = None

    def _on_calibration_saved(self) -> None:
        save_config(self.cfg)
        self._append_log("success", "已完成 5 点相对坐标校准并保存！可点击「预览落点」确认效果。")

    def _reset_coordinates(self) -> None:
        if self.engine.is_running:
            return
        if messagebox.askyesno("恢复默认坐标", "确定要将 5 个点击坐标恢复为默认居中比例吗？", parent=self.root):
            self.cfg.reset_coordinates()
            save_config(self.cfg)
            self._append_log("info", "已恢复默认居中比例坐标。")

    def _toggle_start_stop(self) -> None:
        if self.engine.is_running:
            self.engine.stop("用户点击了停止按钮，正在安全停止...")
            return

        if self._recording_hotkey:
            self._cancel_hotkey_record()
        self._close_confirm_popup()
        self._config_view.save_pending_fields()
        self._sync_and_save_config()
        if self._overlay is not None:
            self._overlay.close()
            self._overlay = None
        self._config_view.close_overlays()

        found = find_hearthstone_window(self.cfg.window_keywords, exclude_hwnd=self._self_hwnd)
        if not found:
            if not messagebox.askyesno(
                "未检测到炉石传说",
                "当前未检测到已打开的炉石传说窗口，仍要开始倒计时吗？",
                parent=self.root,
            ):
                return

        self._stats_recorded_for_run = False
        self._set_running_ui(True)
        self.engine.start(self.cfg)
        if self.cfg.auto_mini_mode:
            self._enter_mini_mode(preserve_focus=True)

    def _set_running_ui(self, running: bool) -> None:
        widget_state = "disabled" if running else "normal"
        if running:
            self._btn_start.config(
                text=f"■ 停止 ({self.cfg.stop_key.upper()})",
                bg=ACCENT_RED,
                fg="#1a1b26",
                activebackground="#ff8fa3",
            )
        else:
            self._btn_start.config(
                text="▶ 开始自动分解",
                bg=ACCENT_GOLD,
                fg="#1a1b26",
                activebackground="#ebb975",
            )
        self._btn_calibrate.config(state=widget_state)
        self._btn_reset.config(state=widget_state)
        self._hotkey_btn.config(state=widget_state)
        for w in self._run_lock_widgets:
            try:
                w.config(state=widget_state)
            except Exception:
                pass

    def _ensure_mini_window(self) -> None:
        if self._mini_win is not None and self._mini_win.winfo_exists():
            return
        self.root.update_idletasks()
        root_x = self.root.winfo_x()
        root_y = self.root.winfo_y()
        root_w = self.root.winfo_width()
        work_area = get_work_area(self._self_hwnd)

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title("自动分解运行中")
        self._apply_window_icon(win)
        mini_w = int(round(390 * self._dpi_scale))
        mini_h = int(round(62 * self._dpi_scale))
        mini_x = root_x + (root_w - mini_w) // 2
        mini_y = root_y
        mini_x = max(work_area.left, min(work_area.right - mini_w, mini_x))
        mini_y = max(work_area.top, min(work_area.bottom - mini_h, mini_y))
        win.geometry(f"{mini_w}x{mini_h}+{mini_x}+{mini_y}")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.configure(bg=BG_MAIN)
        win.protocol(
            "WM_DELETE_WINDOW",
            lambda: self.engine.stop("用户关闭了悬浮条，正在安全停止..."),
        )

        bar = tk.Frame(win, bg=BG_MAIN, padx=10, pady=8)
        bar.pack(fill="both", expand=True)

        left = tk.Frame(bar, bg=BG_MAIN)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(
            left,
            textvariable=self._mini_status_var,
            bg=BG_MAIN,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 9, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            left,
            textvariable=self._mini_stats_var,
            bg=BG_MAIN,
            fg=FG_TEXT,
            font=(FONT_FAMILY, 8),
            anchor="w",
        ).pack(fill="x")

        stop_key_label = (self.cfg.stop_key or "f8").upper()
        tk.Label(
            bar,
            text=f"按 {stop_key_label} 停止",
            bg="#3b2029",
            fg=ACCENT_RED,
            font=(FONT_FAMILY, 8, "bold"),
            padx=8,
            pady=4,
        ).pack(side="right", padx=(6, 0))

        win.update_idletasks()
        mini_child_hwnd = win.winfo_id()
        mini_root_hwnd = get_root_hwnd(mini_child_hwnd)
        apply_dark_window_backdrop(mini_root_hwnd, BG_MAIN, child_hwnd=mini_child_hwnd)
        self._mini_win = win
        self._mini_hwnd = mini_root_hwnd

    def _show_window_without_flash(
        self,
        win: tk.Tk | tk.Toplevel,
        hwnd: int | None,
        *,
        topmost: bool,
        activate: bool,
    ) -> None:
        """先在 DWM 隐身状态下完成完整重绘，再取消隐身显示窗口，消除暗黑界面恢复时的白屏闪烁。"""
        cloaked = set_window_cloaked(hwnd, True) if hwnd else False
        used_alpha_fallback = False
        if not cloaked:
            try:
                win.attributes("-alpha", 0.0)
                used_alpha_fallback = True
            except Exception:
                pass
        try:
            try:
                if bool(win.attributes("-topmost")) != bool(topmost):
                    win.attributes("-topmost", topmost)
            except Exception:
                pass

            if hwnd:
                show_window_no_activate(hwnd, topmost=topmost)
            if activate:
                win.deiconify()
                win.lift()
            elif not hwnd:
                win.deiconify()

            # 必须执行完整 update() 让 Win32 派发 WM_PAINT 且 Tk 完成全部深色控件绘制
            win.update()
        finally:
            if cloaked and hwnd:
                set_window_cloaked(hwnd, False)
            elif used_alpha_fallback:
                try:
                    win.attributes("-alpha", 1.0)
                except Exception:
                    pass

    def _enter_mini_mode(self, preserve_focus: bool = False) -> None:
        prev_fg = get_foreground_window_info()[0] if preserve_focus else 0
        self._ensure_mini_window()
        if self._self_hwnd:
            hide_window_no_activate(self._self_hwnd)
        else:
            self.root.withdraw()
        if self._mini_win is not None:
            self._show_window_without_flash(
                self._mini_win,
                self._mini_hwnd,
                topmost=True,
                activate=False,
            )
        self._is_mini_mode = True
        if preserve_focus and prev_fg and prev_fg not in (self._self_hwnd, self._mini_hwnd):
            if get_foreground_window_info()[0] != prev_fg:
                focus_window(prev_fg)

    def _exit_mini_mode(self, preserve_focus: bool = False, destroy_mini: bool = False) -> None:
        was_mini = self._is_mini_mode
        prev_fg = get_foreground_window_info()[0] if preserve_focus else 0
        if destroy_mini:
            if self._mini_win is not None:
                try:
                    if self._mini_win.winfo_exists():
                        self._mini_win.destroy()
                except Exception:
                    pass
                self._mini_win = None
                self._mini_hwnd = None
        elif self._mini_hwnd:
            hide_window_no_activate(self._mini_hwnd)
        elif self._mini_win is not None:
            try:
                self._mini_win.withdraw()
            except Exception:
                pass

        self._is_mini_mode = False
        if not was_mini and not preserve_focus:
            # 主窗口原本就处于可见状态，仅按需置前，避免重复隐藏/显示造成重绘闪烁
            if bool(self.root.attributes("-topmost")) != bool(self.cfg.always_on_top):
                self.root.attributes("-topmost", self.cfg.always_on_top)
            self.root.lift()
            return

        if preserve_focus:
            self._show_window_without_flash(
                self.root,
                self._self_hwnd,
                topmost=True,
                activate=False,
            )
            if prev_fg and prev_fg not in (self._self_hwnd, self._mini_hwnd):
                if get_foreground_window_info()[0] != prev_fg:
                    focus_window(prev_fg)
        else:
            self._show_window_without_flash(
                self.root,
                self._self_hwnd,
                topmost=self.cfg.always_on_top,
                activate=True,
            )

    def _safe_ui_after(self, fn) -> None:
        if self._closing:
            return
        try:
            self.root.after(0, fn)
        except (tk.TclError, RuntimeError):
            pass

    def _on_engine_log(self, level: str, msg: str) -> None:
        def _do() -> None:
            if self._closing or not self.root.winfo_exists():
                return
            self._append_log(level, msg)

        self._safe_ui_after(_do)

    def _on_engine_stats(self, stats: EngineStats) -> None:
        def update() -> None:
            if self._closing or not self.root.winfo_exists():
                return
            self.var_stat_cards.set(str(stats.disenchanted))
            dust_text = f"+{stats.dust_gained:,}" if stats.dust_gained > 0 else "+0"
            if stats.dust_unknown_cards > 0 and stats.dust_gained > 0:
                dust_text = f"≥{dust_text}"
            self.var_stat_dust_gained.set(dust_text)
            self.var_stat_page.set(str(stats.page_turns))
            self.var_stat_state.set(stats.status_text[:10])
            self._mini_status_var.set(stats.status_text)
            self._mini_stats_var.set(
                f"分解 {stats.disenchanted} | {dust_text} 尘 | 跳过 {stats.skipped} | 翻页 {stats.page_turns}"
            )

        self._safe_ui_after(update)

    def _on_update_available(self, info: UpdateInfo) -> None:
        def show_banner() -> None:
            try:
                if not self.root.winfo_exists():
                    return
                self._update_banner_label.config(
                    text=f"🎉 发现新版本 {info.latest_version}（当前 {APP_VERSION_TAG}）"
                )
                self._update_download_btn.config(
                    command=lambda url=info.release_url: webbrowser.open(url)
                )
                if not self._update_banner.winfo_ismapped():
                    self._update_banner.pack(fill="x", pady=(0, 6), before=self._nav_bar)
            except Exception:
                pass

        self.root.after(0, show_banner)

    def _clear_stats(self) -> None:
        if self.engine.is_running:
            messagebox.showinfo("提示", "运行期间无法清空统计，请先停止自动分解。", parent=self.root)
            return
        if not messagebox.askyesno(
            "清空统计记录",
            "确定要清空「总历史记录」和「最近一次记录」吗？\n（不会影响坐标校准、模板和运行参数）",
            parent=self.root,
        ):
            return
        self.cfg.clear_stats()
        save_config(self.cfg)
        self._summary_view.refresh()
        self._support_view.refresh()
        self._append_log("info", "已清空历史与最近一次分解结算记录。")

    def _record_run_stats(self, stats: EngineStats, reason: str) -> bool:
        """Persist non-dry-run disenchant stats once per run; returns True if recorded."""
        if self._stats_recorded_for_run or stats.dry_run or stats.disenchanted <= 0:
            return False
        self._stats_recorded_for_run = True
        self.cfg.total_disenchanted += stats.disenchanted
        self.cfg.total_dust_gained += stats.dust_gained
        self.cfg.total_page_turns += stats.page_turns
        self.cfg.total_runs += 1
        self.cfg.last_run_disenchanted = stats.disenchanted
        self.cfg.last_run_dust_gained = stats.dust_gained
        self.cfg.last_run_dust_unknown = stats.dust_unknown_cards
        self.cfg.last_run_skipped = stats.skipped
        self.cfg.last_run_page_turns = stats.page_turns
        self.cfg.last_run_elapsed_seconds = stats.elapsed_seconds
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cfg.last_run_reason = reason
        self.cfg.last_run_time = now_str
        history = list(self.cfg.run_history) if isinstance(self.cfg.run_history, list) else []
        history.insert(
            0,
            {
                "time": now_str,
                "disenchanted": stats.disenchanted,
                "dust_gained": stats.dust_gained,
                "dust_unknown": stats.dust_unknown_cards,
                "page_turns": stats.page_turns,
                "skipped": stats.skipped,
                "elapsed_seconds": round(stats.elapsed_seconds, 1),
                "reason": reason,
            },
        )
        self.cfg.run_history = history[:20]
        save_config(self.cfg)
        return True

    def _on_engine_finished(self, stats: EngineStats, reason: str) -> None:
        def finish() -> None:
            if self._closing or not self.root.winfo_exists():
                return
            self._set_running_ui(False)
            if self._record_run_stats(stats, reason):
                self._summary_view.refresh()
                self._support_view.refresh()
                self._switch_tab("summary")
            # 所有状态更新与标签页切换完成后再切回主窗口，避免显露后再切页引起二次闪烁
            self._exit_mini_mode(preserve_focus=False, destroy_mini=True)

        self._safe_ui_after(finish)

    def _append_log(self, level: str, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._log_box.configure(state="normal")
        self._log_box.insert("end", f"[{ts}] {msg}\n", level)
        self._log_box.see("end")
        self._log_box.configure(state="disabled")

    def _clear_logs(self) -> None:
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.configure(state="disabled")

    def _export_logs(self) -> None:
        content = self._log_box.get("1.0", "end").strip()
        if not content:
            messagebox.showinfo("提示", "当前没有可导出的日志内容。", parent=self.root)
            return
        logs_dir = get_logs_dir()
        os.makedirs(logs_dir, exist_ok=True)
        default_name = f"auto_dust_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        save_path = filedialog.asksaveasfilename(
            parent=self.root,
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
                f.write(content + "\n")
            self._append_log("success", f"日志已导出至：{save_path}")
        except Exception as exc:
            messagebox.showerror("导出失败", f"保存日志失败：{exc}", parent=self.root)

    def _on_close(self) -> None:
        self._closing = True
        if self._recording_hotkey:
            self._cancel_hotkey_record()
        was_running = self.engine.is_running
        if was_running:
            self.engine.stop("关闭窗口，正在停止...")
            self.engine.join(timeout=2.5)
            snap = self.engine.get_stats_snapshot()
            self._record_run_stats(snap, snap.status_text or "关闭窗口停止")
        if self._overlay is not None:
            self._overlay.close()
        self._close_confirm_popup()
        self._config_view.save_pending_fields()
        self._config_view.close_overlays()
        self._sync_and_save_config()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def run_app() -> None:
    app = HearthstoneAutoDustApp()
    app.run()
