from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Callable

from PIL import Image, ImageTk

from core.config import AppConfig, DEFAULT_REL_POSITIONS, SPEED_PRESETS
from core.paths import (
    get_logs_dir,
    get_user_assets_dir,
    is_custom_template_active,
    remove_custom_template,
    resolve_template_path,
    save_custom_template_from_file,
    save_custom_template_from_image,
)
from core.engine import resolve_layout_from_client_rect
from core.vision import find_image_center, find_image_center_full_res, load_template
from core.window import compute_virtual_stage, find_hearthstone_window, screen_to_rel
from ui.overlay import MatchHighlightOverlay
from ui.snip_tool import ScreenSnipOverlay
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
    FG_MUTED,
    FG_SUBTEXT,
    FG_TEXT,
    FONT_FAMILY,
    FONT_MONO,
    ScrollableFrame,
)

TEMPLATE_ANCHOR_FIELDS: dict[str, str] = {
    "disenchant.png": "rel_disenchant_btn",
    "confirm.png": "rel_confirm_btn",
    "deck_warning.png": "rel_deck_warning",
    "gift_card.png": "rel_gift_notice",
    "uncraftable.png": "rel_uncraftable",
}

TEMPLATE_SPECS = [
    (
        "disenchant.png",
        "分解按钮模板",
        "右键点开卡牌后，底部的蓝色「分解」按钮区域（必须）。",
    ),
    (
        "confirm.png",
        "确认弹窗按钮模板",
        "分解卡牌触发二次确认时，弹出的「确认」按钮（用于自动确认或跳过）。",
    ),
    (
        "deck_warning.png",
        "卡组使用警告文案模板",
        "弹窗内的「你确定吗？以下套牌将无法运作：」文案（白名单防误拆）。",
    ),
    (
        "gift_card.png",
        "免费赠送卡提示模板",
        "免费赠送卡详情页的红色提示文字「这张牌为免费赠送卡牌…」（用于自动跳过赠送卡）。",
    ),
    (
        "uncraftable.png",
        "无法制作标识模板",
        "不可分解卡牌详情页底部的「无法制作」横幅（识别到后立即关闭跳过，无需等待超时）。",
    ),
]


class ConfigTabView(tk.Frame):
    """Template management (upload/snip/test/reset) and advanced parameter tuning tab."""

    def __init__(
        self,
        parent: tk.Misc,
        root_win: tk.Tk,
        cfg: AppConfig,
        get_exclude_hwnd: Callable[[], int | None],
        is_engine_running: Callable[[], bool],
        on_config_changed: Callable[[], None],
        on_reset_all: Callable[[], None],
        on_log: Callable[[str, str], None],
        on_preview_overlay: Callable[[], None] | None = None,
        on_open_calibrate: Callable[[], None] | None = None,
        on_reset_coordinates: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=BG_MAIN)
        self._root = root_win
        self._cfg = cfg
        self._get_exclude_hwnd = get_exclude_hwnd
        self._is_engine_running = is_engine_running
        self._on_config_changed = on_config_changed
        self._on_reset_all = on_reset_all
        self._on_log = on_log
        self._on_preview_overlay = on_preview_overlay
        self._on_open_calibrate = on_open_calibrate
        self._on_reset_coordinates = on_reset_coordinates

        self._thumb_refs: dict[str, ImageTk.PhotoImage] = {}
        self._tpl_widgets: dict[str, dict] = {}
        self._highlight_overlay: MatchHighlightOverlay | None = None
        self._preview_win: tk.Toplevel | None = None
        self._preview_img_ref: ImageTk.PhotoImage | None = None
        self._btn_calibrate: tk.Button | None = None
        self._btn_reset_coords: tk.Button | None = None

        self._init_vars()
        self._build_ui()
        self.refresh_from_config()

    def _init_vars(self) -> None:
        self.var_confidence = tk.DoubleVar(value=self._cfg.confidence)
        self.var_conf_text = tk.StringVar(value=f"{self._cfg.confidence:.2f}")
        self.var_countdown = tk.StringVar(value=f"{self._cfg.countdown_seconds:g}")
        self.var_disenchant_timeout = tk.StringVar(value=f"{self._cfg.disenchant_wait_timeout:g}")
        self.var_confirm_timeout = tk.StringVar(value=f"{self._cfg.confirm_wait_timeout:g}")
        self.var_post_delay = tk.StringVar(value=f"{self._cfg.post_disenchant_delay:g}")
        self.var_page_delay = tk.StringVar(value=f"{self._cfg.page_turn_delay:g}")
        self.var_class_thresh = tk.StringVar(value=f"{self._cfg.class_switch_threshold:g}")
        self.var_keywords = tk.StringVar(value=", ".join(self._cfg.window_keywords))
        self.var_debug_shots = tk.BooleanVar(value=self._cfg.save_debug_screenshots)

    def _build_ui(self) -> None:
        self._scroller = ScrollableFrame(self, bg=BG_MAIN, fill_viewport=True)
        self._scroller.pack(fill="both", expand=True)
        body = self._scroller.inner

        # ─── Section 0: Coordinate Alignment & Calibration ────────────
        if self._on_preview_overlay or self._on_open_calibrate or self._on_reset_coordinates:
            coord_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=10)
            coord_card.pack(fill="x", pady=(2, 10))

            tk.Label(
                coord_card,
                text="点击坐标与落点校准",
                bg=BG_CARD,
                fg=ACCENT_GOLD,
                font=(FONT_FAMILY, 10, "bold"),
                anchor="w",
            ).pack(fill="x")
            tk.Label(
                coord_card,
                text="首次使用或更换窗口比例后，可先预览落点检查红圈是否对齐；若偏移请执行 4 点校准。",
                bg=BG_CARD,
                fg=FG_MUTED,
                font=(FONT_FAMILY, 8),
                anchor="w",
            ).pack(fill="x", pady=(2, 8))

            coord_btns = tk.Frame(coord_card, bg=BG_CARD)
            coord_btns.pack(fill="x")
            if self._on_preview_overlay:
                tk.Button(
                    coord_btns,
                    text="👁 预览落点",
                    command=self._on_preview_overlay,
                    bg=BG_INPUT,
                    fg=FG_TEXT,
                    activebackground=BG_HOVER,
                    activeforeground="#ffffff",
                    relief="flat",
                    font=(FONT_FAMILY, 9),
                    padx=10,
                    pady=5,
                    cursor="hand2",
                ).pack(side="left", padx=(0, 6))
            if self._on_open_calibrate:
                self._btn_calibrate = tk.Button(
                    coord_btns,
                    text="🎯 校准坐标",
                    command=self._on_open_calibrate,
                    bg=BG_INPUT,
                    fg=ACCENT_CYAN,
                    activebackground=BG_HOVER,
                    activeforeground="#ffffff",
                    relief="flat",
                    font=(FONT_FAMILY, 9, "bold"),
                    padx=10,
                    pady=5,
                    cursor="hand2",
                )
                self._btn_calibrate.pack(side="left", padx=(0, 6))
            if self._on_reset_coordinates:
                self._btn_reset_coords = tk.Button(
                    coord_btns,
                    text="↺ 恢复默认坐标",
                    command=self._on_reset_coordinates,
                    bg=BG_INPUT,
                    fg=FG_SUBTEXT,
                    activebackground=BG_HOVER,
                    activeforeground="#ffffff",
                    relief="flat",
                    font=(FONT_FAMILY, 9),
                    padx=10,
                    pady=5,
                    cursor="hand2",
                )
                self._btn_reset_coords.pack(side="left")

        # ─── Section 1: Template Management ───────────────────────────
        tpl_header = tk.Frame(body, bg=BG_MAIN)
        tpl_header.pack(fill="x", pady=(2, 8))
        tk.Label(
            tpl_header,
            text="图像模板管理（框选可替换图片并同步记忆大致识别位置）",
            bg=BG_MAIN,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side="left")

        tk.Button(
            tpl_header,
            text="📂 打开自定义目录",
            command=self._open_custom_dir,
            bg=BG_CARD,
            fg=FG_SUBTEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side="right")

        for filename, title, desc in TEMPLATE_SPECS:
            self._build_template_card(body, filename, title, desc)

        # ─── Section 2: Speed, Confidence & Advanced Tuning ───────────
        adv_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=12)
        adv_card.pack(fill="x", pady=(4, 10))

        tk.Label(
            adv_card,
            text="识别阈值与速度档位",
            bg=BG_CARD,
            fg=ACCENT_BLUE,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        # Speed Presets Row
        preset_row = tk.Frame(adv_card, bg=BG_CARD)
        preset_row.pack(fill="x", pady=(0, 10))
        tk.Label(
            preset_row,
            text="速度档位：",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 9),
        ).pack(side="left", padx=(0, 6))

        for key, label in (
            ("fast", "⚡ 极速"),
            ("standard", "⚖ 标准(推荐)"),
            ("stable", "🐢 稳健(低配)"),
        ):
            tk.Button(
                preset_row,
                text=label,
                command=lambda k=key: self._apply_speed_preset(k),
                bg=BG_INPUT,
                fg=FG_TEXT,
                activebackground=BG_HOVER,
                activeforeground="#ffffff",
                relief="flat",
                font=(FONT_FAMILY, 8),
                padx=8,
                pady=4,
                cursor="hand2",
            ).pack(side="left", padx=(0, 6))

        # Confidence Slider
        conf_row = tk.Frame(adv_card, bg=BG_CARD)
        conf_row.pack(fill="x", pady=(0, 4))
        tk.Label(
            conf_row,
            text="识别相似度阈值：",
            bg=BG_CARD,
            fg=FG_TEXT,
            font=(FONT_FAMILY, 9),
        ).pack(side="left")

        tk.Label(
            conf_row,
            textvariable=self.var_conf_text,
            bg=BG_INPUT,
            fg=ACCENT_GOLD,
            font=(FONT_MONO, 9, "bold"),
            width=5,
            pady=2,
        ).pack(side="right")

        conf_scale = tk.Scale(
            conf_row,
            from_=0.50,
            to=0.95,
            resolution=0.01,
            orient="horizontal",
            variable=self.var_confidence,
            command=self._on_conf_slide,
            showvalue=False,
            bg=BG_CARD,
            fg=FG_TEXT,
            troughcolor=BG_INPUT,
            activebackground=ACCENT_GOLD,
            highlightthickness=0,
            bd=0,
        )
        conf_scale.pack(side="right", padx=(8, 8), fill="x", expand=True)

        tk.Label(
            adv_card,
            text="提示：默认 0.75；常误识别调高，常漏识别调低或替换上方模板。",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            anchor="w",
        ).pack(fill="x", pady=(0, 2))

        # Fine-tuning details (always expanded)
        self._adv_detail_frame = tk.Frame(adv_card, bg=BG_CARD)
        self._adv_detail_frame.pack(fill="x", pady=(2, 0))

        tk.Frame(self._adv_detail_frame, bg="#2f3549", height=1).pack(fill="x", pady=(8, 8))

        # Numeric grid (2 columns x 3 rows)
        grid = tk.Frame(self._adv_detail_frame, bg=BG_CARD)
        grid.pack(fill="x", pady=(0, 10))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        fields = [
            ("启动倒计时 (秒):", self.var_countdown),
            ("跨职业检测灵敏度:", self.var_class_thresh),
            ("分解按钮超时 (秒):", self.var_disenchant_timeout),
            ("确认弹窗超时 (秒):", self.var_confirm_timeout),
            ("分解后等待 (秒):", self.var_post_delay),
            ("翻页后等待 (秒):", self.var_page_delay),
        ]
        for idx, (lbl, var) in enumerate(fields):
            r, c = divmod(idx, 2)
            cell = tk.Frame(grid, bg=BG_CARD)
            cell.grid(row=r, column=c, sticky="ew", padx=(0, 12 if c == 0 else 0), pady=5)
            tk.Label(
                cell, text=lbl, bg=BG_CARD, fg=FG_SUBTEXT, font=(FONT_FAMILY, 9), anchor="w"
            ).pack(side="left")
            entry = tk.Entry(
                cell,
                textvariable=var,
                width=7,
                bg=BG_INPUT,
                fg=FG_TEXT,
                insertbackground=FG_TEXT,
                relief="flat",
                font=(FONT_MONO, 9),
                justify="center",
            )
            entry.pack(side="right", ipady=2)
            entry.bind("<FocusOut>", lambda _e: self._save_advanced_fields())

        # Window keywords
        kw_row = tk.Frame(self._adv_detail_frame, bg=BG_CARD)
        kw_row.pack(fill="x", pady=(4, 10))
        tk.Label(
            kw_row,
            text="游戏窗口标题关键词（逗号分隔）：",
            bg=BG_CARD,
            fg=FG_SUBTEXT,
            font=(FONT_FAMILY, 9),
        ).pack(side="left")
        kw_entry = tk.Entry(
            kw_row,
            textvariable=self.var_keywords,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief="flat",
            font=(FONT_FAMILY, 9),
        )
        kw_entry.pack(side="right", fill="x", expand=True, padx=(6, 0), ipady=3)
        kw_entry.bind("<FocusOut>", lambda _e: self._save_advanced_fields())

        # Debug screenshot option + open logs
        dbg_row = tk.Frame(self._adv_detail_frame, bg=BG_CARD)
        dbg_row.pack(fill="x", pady=(2, 0))
        tk.Checkbutton(
            dbg_row,
            text="识别失败时自动保存现场截图到 logs/（排查用）",
            variable=self.var_debug_shots,
            command=self._save_advanced_fields,
            bg=BG_CARD,
            fg=FG_TEXT,
            selectcolor=BG_INPUT,
            activebackground=BG_CARD,
            activeforeground=FG_TEXT,
            font=(FONT_FAMILY, 9),
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            dbg_row,
            text="📂 日志目录",
            command=self._open_logs_dir,
            bg=BG_INPUT,
            fg=FG_SUBTEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side="right")

        # Spacer + Bottom action buttons pinned neatly at bottom
        tk.Frame(body, bg=BG_MAIN).pack(fill="both", expand=True)
        bottom = tk.Frame(body, bg=BG_MAIN)
        bottom.pack(fill="x", pady=(4, 4))

        tk.Button(
            bottom,
            text="💾 保存高级配置",
            command=self._save_advanced_fields_explicit,
            bg=ACCENT_GOLD,
            fg="#1a1b26",
            activebackground="#ebb975",
            activeforeground="#1a1b26",
            relief="flat",
            font=(FONT_FAMILY, 9, "bold"),
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=(0, 8))

        tk.Button(
            bottom,
            text="↺ 恢复全部默认设置",
            command=self._confirm_reset_all,
            bg=BG_CARD,
            fg=ACCENT_RED,
            activebackground=BG_HOVER,
            activeforeground=ACCENT_RED,
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="right")

    def set_running_state(self, running: bool) -> None:
        """运行期间禁用坐标校准与恢复按钮。"""
        state = "disabled" if running else "normal"
        for btn in (self._btn_calibrate, self._btn_reset_coords):
            if btn is not None:
                try:
                    btn.configure(state=state)
                except Exception:
                    pass

    def _build_template_card(
        self, parent: tk.Misc, filename: str, title: str, desc: str
    ) -> None:
        card = tk.Frame(parent, bg=BG_CARD, padx=10, pady=9)
        card.pack(fill="x", pady=(0, 8))

        top_row = tk.Frame(card, bg=BG_CARD)
        top_row.pack(fill="x")

        # Left thumbnail box (click to inspect full-size template image)
        thumb_frame = tk.Frame(
            top_row,
            bg=BG_INPUT,
            width=92,
            height=54,
            highlightthickness=1,
            highlightbackground="#2f3549",
            cursor="hand2",
        )
        thumb_frame.pack(side="left", padx=(0, 8))
        thumb_frame.pack_propagate(False)
        thumb_lbl = tk.Label(
            thumb_frame, bg=BG_INPUT, fg=FG_MUTED, text="无预览", font=(FONT_FAMILY, 8), cursor="hand2"
        )
        thumb_lbl.pack(expand=True)
        for tw in (thumb_frame, thumb_lbl):
            tw.bind("<Button-1>", lambda _e, f=filename, t=title: self._preview_template_image(f, t))
            tw.bind(
                "<Enter>",
                lambda _e, fr=thumb_frame: fr.configure(highlightbackground=ACCENT_GOLD),
            )
            tw.bind(
                "<Leave>",
                lambda _e, fr=thumb_frame: fr.configure(highlightbackground="#2f3549"),
            )

        # Right info & buttons
        info = tk.Frame(top_row, bg=BG_CARD)
        info.pack(side="left", fill="both", expand=True)

        title_row = tk.Frame(info, bg=BG_CARD)
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text=title,
            bg=BG_CARD,
            fg=FG_TEXT,
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(side="left")

        badge_lbl = tk.Label(
            title_row,
            text="内置默认",
            bg=BG_INPUT,
            fg=ACCENT_BLUE,
            font=(FONT_FAMILY, 8),
            padx=6,
            pady=1,
        )
        badge_lbl.pack(side="left", padx=(8, 0))

        size_lbl = tk.Label(
            title_row,
            text="",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_MONO, 8),
        )
        size_lbl.pack(side="right")

        desc_lbl = tk.Label(
            info,
            text=desc,
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            justify="left",
            anchor="w",
        )
        desc_lbl.pack(fill="x", pady=(2, 6))
        info.bind(
            "<Configure>",
            lambda e, lbl=desc_lbl: lbl.configure(wraplength=max(160, e.width - 6)),
            add="+",
        )

        btn_row = tk.Frame(info, bg=BG_CARD)
        btn_row.pack(fill="x")

        self._make_small_btn(
            btn_row, "✂ 框选并校准", lambda f=filename, t=title: self._snip_template(f, t)
        ).pack(side="left", padx=(0, 5))
        self._make_small_btn(
            btn_row, "📁 上传", lambda f=filename: self._upload_template(f)
        ).pack(side="left", padx=(0, 5))
        self._make_small_btn(
            btn_row, "🔍 测试识别", lambda f=filename, t=title: self._test_template(f, t), fg=ACCENT_CYAN
        ).pack(side="left", padx=(0, 5))
        reset_btn = self._make_small_btn(
            btn_row, "↺ 恢复默认", lambda f=filename: self._reset_template(f), fg=FG_MUTED
        )
        reset_btn.pack(side="left")

        status_lbl = tk.Label(
            card,
            text="",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
            justify="left",
            anchor="w",
        )
        card.bind(
            "<Configure>",
            lambda e, lbl=status_lbl: lbl.configure(wraplength=max(200, e.width - 24)),
            add="+",
        )
        # Keep status label hidden until there is feedback text, avoiding dead vertical space

        self._tpl_widgets[filename] = {
            "thumb": thumb_lbl,
            "badge": badge_lbl,
            "size": size_lbl,
            "reset_btn": reset_btn,
            "status": status_lbl,
        }

    def _make_small_btn(
        self, parent: tk.Misc, text: str, command, fg: str = FG_TEXT
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=BG_INPUT,
            fg=fg,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=8,
            pady=3,
            cursor="hand2",
        )

    def refresh_from_config(self) -> None:
        self.var_confidence.set(self._cfg.confidence)
        self.var_conf_text.set(f"{self._cfg.confidence:.2f}")
        self.var_countdown.set(f"{self._cfg.countdown_seconds:g}")
        self.var_disenchant_timeout.set(f"{self._cfg.disenchant_wait_timeout:g}")
        self.var_confirm_timeout.set(f"{self._cfg.confirm_wait_timeout:g}")
        self.var_post_delay.set(f"{self._cfg.post_disenchant_delay:g}")
        self.var_page_delay.set(f"{self._cfg.page_turn_delay:g}")
        self.var_class_thresh.set(f"{self._cfg.class_switch_threshold:g}")
        self.var_keywords.set(", ".join(self._cfg.window_keywords))
        self.var_debug_shots.set(self._cfg.save_debug_screenshots)
        self.refresh_all_templates()

    def refresh_all_templates(self) -> None:
        for filename, _title, _desc in TEMPLATE_SPECS:
            self._refresh_template_card(filename)

    def _is_anchor_customized(self, filename: str) -> bool:
        field_name = TEMPLATE_ANCHOR_FIELDS.get(filename)
        if not field_name:
            return False
        cur = getattr(self._cfg, field_name, None)
        default = DEFAULT_REL_POSITIONS.get(field_name)
        if not cur or not default or len(cur) != 2:
            return False
        return abs(cur[0] - default[0]) > 1e-4 or abs(cur[1] - default[1]) > 1e-4

    def _refresh_template_card(self, filename: str) -> None:
        w = self._tpl_widgets.get(filename)
        if not w:
            return
        path = resolve_template_path(filename, self._cfg.language)
        is_custom = is_custom_template_active(filename)
        anchor_custom = self._is_anchor_customized(filename)

        if path and os.path.isfile(path):
            try:
                with Image.open(path) as img:
                    orig_w, orig_h = img.size
                    preview = img.copy()
                preview.thumbnail((86, 48), Image.Resampling.LANCZOS)
                tk_img = ImageTk.PhotoImage(preview)
                self._thumb_refs[filename] = tk_img
                w["thumb"].configure(image=tk_img, text="")
                w["size"].configure(text=f"{orig_w}×{orig_h} px")
            except Exception:
                w["thumb"].configure(image="", text="加载失败")
                w["size"].configure(text="")
        else:
            w["thumb"].configure(image="", text="缺失")
            w["size"].configure(text="未找到")

        if is_custom and anchor_custom:
            w["badge"].configure(text="自定义+已校准位置", fg=ACCENT_GOLD)
            w["reset_btn"].configure(state="normal", fg=ACCENT_RED)
        elif is_custom:
            w["badge"].configure(text="用户自定义", fg=ACCENT_GOLD)
            w["reset_btn"].configure(state="normal", fg=ACCENT_RED)
        elif anchor_custom:
            w["badge"].configure(text="内置+已校准位置", fg=ACCENT_CYAN)
            w["reset_btn"].configure(state="normal", fg=ACCENT_RED)
        elif path:
            w["badge"].configure(text="内置默认", fg=ACCENT_BLUE)
            w["reset_btn"].configure(state="disabled", fg=FG_MUTED)
        else:
            w["badge"].configure(text="缺失", fg=ACCENT_RED)
            w["reset_btn"].configure(state="disabled", fg=FG_MUTED)

    def _upload_template(self, filename: str) -> None:
        if self._is_engine_running():
            messagebox.showinfo("提示", "请先停止自动分解再替换模板图片。", parent=self._root)
            return
        src = filedialog.askopenfilename(
            parent=self._root,
            title=f"选择替换 {filename} 的按钮截图",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.bmp;*.webp"), ("所有文件", "*.*")],
        )
        if not src:
            return
        try:
            saved = save_custom_template_from_file(src, filename)
            self._refresh_template_card(filename)
            self._set_tpl_status(filename, f"✅ 已替换为自定义图片：{os.path.basename(src)}", ACCENT_GREEN)
            self._on_log("success", f"已更新自定义模板 {filename} -> {saved}")
        except ValueError as exc:
            messagebox.showwarning("图片不符合要求", str(exc), parent=self._root)

    def _snip_template(self, filename: str, title: str) -> None:
        if self._is_engine_running():
            messagebox.showinfo("提示", "请先停止自动分解再进行框选截图。", parent=self._root)
            return

        # Briefly hide main window so it doesn't cover Hearthstone during snip
        was_topmost = bool(self._root.attributes("-topmost"))
        self._root.withdraw()

        def launch_snip() -> None:
            def on_captured(pil_img: Image.Image, screen_rect: tuple[int, int, int, int]) -> None:
                self._root.deiconify()
                self._root.attributes("-topmost", was_topmost)
                self._root.lift()
                try:
                    saved = save_custom_template_from_image(pil_img, filename)
                    anchor_hint = ""
                    field_name = TEMPLATE_ANCHOR_FIELDS.get(filename)
                    if field_name:
                        found = find_hearthstone_window(
                            self._cfg.window_keywords, exclude_hwnd=self._get_exclude_hwnd()
                        )
                        if found:
                            _hwnd, _t, client_rect = found
                            rx, ry, rw, rh = screen_rect
                            cx, cy = rx + rw // 2, ry + rh // 2
                            if (
                                client_rect.left <= cx <= client_rect.right
                                and client_rect.top <= cy <= client_rect.bottom
                            ):
                                stage = compute_virtual_stage(client_rect)
                                rel_pt = screen_to_rel((cx, cy), stage)
                                setattr(self._cfg, field_name, rel_pt)
                                self._on_config_changed()
                                anchor_hint = f"，并记忆大致识别位置 ({rel_pt[0]:.2f}, {rel_pt[1]:.2f})"
                    self._refresh_template_card(filename)
                    self._set_tpl_status(
                        filename,
                        f"✅ 框选保存成功 ({pil_img.width}×{pil_img.height} px){anchor_hint}",
                        ACCENT_GREEN,
                    )
                    self._on_log(
                        "success",
                        f"已通过框选更新模板 {filename} -> {saved}{anchor_hint}",
                    )
                except ValueError as exc:
                    messagebox.showwarning("截图不符合要求", str(exc), parent=self._root)

            def on_cancel() -> None:
                self._root.deiconify()
                self._root.attributes("-topmost", was_topmost)
                self._root.lift()

            ScreenSnipOverlay(
                self._root,
                prompt_text=f"正在框选并校准：{title}",
                on_captured=on_captured,
                on_cancel=on_cancel,
            )

        self._root.after(180, launch_snip)

    def _reset_template(self, filename: str) -> None:
        if self._is_engine_running():
            return
        removed = remove_custom_template(filename)
        anchor_reset = False
        field_name = TEMPLATE_ANCHOR_FIELDS.get(filename)
        if field_name and self._is_anchor_customized(filename):
            setattr(self._cfg, field_name, list(DEFAULT_REL_POSITIONS[field_name]))
            self._on_config_changed()
            anchor_reset = True
        if removed or anchor_reset:
            self._refresh_template_card(filename)
            self._set_tpl_status(filename, "已恢复为内置默认模板与默认识别位置。", FG_MUTED)
            self._on_log("info", f"已恢复 {filename} 为内置默认模板与默认识别位置。")

    def _get_self_window_rect(self) -> tuple[int, int, int, int] | None:
        try:
            self._root.update_idletasks()
            x = self._root.winfo_rootx()
            y = self._root.winfo_rooty()
            w = self._root.winfo_width()
            h = self._root.winfo_height()
            if w > 0 and h > 0:
                return (x, y, w, h)
        except Exception:
            pass
        return None

    def _test_template(self, filename: str, title: str) -> None:
        self._save_advanced_fields()
        if self._highlight_overlay is not None:
            self._highlight_overlay.close()
            self._highlight_overlay = None

        found = find_hearthstone_window(
            self._cfg.window_keywords, exclude_hwnd=self._get_exclude_hwnd()
        )
        if not found:
            self._set_tpl_status(filename, "⚠ 未检测到炉石传说窗口，请先打开游戏并显示对应画面。", ACCENT_GOLD)
            return

        _hwnd, _title, client_rect = found
        path = resolve_template_path(filename, self._cfg.language)
        tpl = load_template(path)
        if tpl is None:
            self._set_tpl_status(filename, "❌ 模板文件缺失，请先上传或框选截图。", ACCENT_RED)
            return

        self_rect = self._get_self_window_rect()
        threshold = self._cfg.confidence
        layout = resolve_layout_from_client_rect(self._cfg, client_rect)
        stage_scale = round(layout["stage"].height / 1440.0, 3)

        roi_map = {
            "disenchant.png": layout["disenchant_region"],
            "confirm.png": layout["confirm_dialog_region"],
            "deck_warning.png": layout["deck_warning_region"],
            "gift_card.png": layout["flavor_box_region"],
            "uncraftable.png": layout["uncraftable_region"],
        }
        search_roi = roi_map.get(filename, client_rect.as_tuple())

        if filename == "deck_warning.png":
            threshold = min(self._cfg.confidence, 0.72)
            pos, score, best_scale, _ = find_image_center_full_res(
                tpl,
                confidence=threshold,
                region=search_roi,
                exclude_rect=self_rect,
                extra_scales=[stage_scale],
            )
        else:
            pos, score, best_scale, _ = find_image_center(
                tpl,
                confidence=threshold,
                region=search_roi,
                exclude_rect=self_rect,
                extra_scales=[stage_scale],
            )

        if pos is not None:
            th, tw = tpl.shape[:2]
            box_w = int(round(tw * (best_scale or 1.0)))
            box_h = int(round(th * (best_scale or 1.0)))
            self._set_tpl_status(
                filename,
                f"✅ 识别成功！相似度 {score:.2f} ≥ {threshold:.2f}（缩放 {best_scale:.2f}x），已在游戏画面标出。",
                ACCENT_GREEN,
            )
            self._highlight_overlay = MatchHighlightOverlay(
                self._root,
                client_rect,
                center=pos,
                box_size=(box_w, box_h),
                label=f"{title} 命中 ({score:.2f})",
                color=ACCENT_GREEN,
                duration_ms=3200,
                on_close=self._on_highlight_closed,
            )
            self._on_log("success", f"[识别测试] {title} 命中，相似度 {score:.2f} (缩放 {best_scale:.2f}x)")
        else:
            self._set_tpl_status(
                filename,
                f"❌ 未匹配到（最高相似度 {score:.2f} < 阈值 {threshold:.2f}）。请确保炉石正显示该按钮，或尝试替换截图/调低阈值。",
                ACCENT_RED,
            )
            self._on_log("warn", f"[识别测试] {title} 未命中，最高相似度 {score:.2f} < {threshold:.2f}")

    def _on_highlight_closed(self) -> None:
        self._highlight_overlay = None

    def _set_tpl_status(self, filename: str, text: str, color: str) -> None:
        w = self._tpl_widgets.get(filename)
        if w:
            lbl = w["status"]
            lbl.configure(text=text, fg=color)
            if text:
                if not lbl.winfo_ismapped():
                    lbl.pack(fill="x", pady=(4, 0))
            else:
                if lbl.winfo_ismapped():
                    lbl.pack_forget()
            self._scroller._update_scrollregion()

    def _on_conf_slide(self, value: str) -> None:
        try:
            v = round(float(value), 2)
            self.var_conf_text.set(f"{v:.2f}")
            self._cfg.confidence = v
            self._on_config_changed()
        except Exception:
            pass

    def _apply_speed_preset(self, preset_key: str) -> None:
        self._cfg.apply_speed_preset(preset_key)
        self.var_disenchant_timeout.set(f"{self._cfg.disenchant_wait_timeout:g}")
        self.var_confirm_timeout.set(f"{self._cfg.confirm_wait_timeout:g}")
        self.var_post_delay.set(f"{self._cfg.post_disenchant_delay:g}")
        self.var_page_delay.set(f"{self._cfg.page_turn_delay:g}")
        self._on_config_changed()
        self._on_log("info", f"已应用速度预设：{SPEED_PRESETS[preset_key]['label']}。")

    def _parse_float(self, var: tk.StringVar, fallback: float, min_val: float, max_val: float) -> float:
        try:
            v = float(var.get().strip())
            v = max(min_val, min(max_val, v))
            var.set(f"{v:g}")
            return v
        except Exception:
            var.set(f"{fallback:g}")
            return fallback

    def _save_advanced_fields(self) -> None:
        self._cfg.confidence = round(float(self.var_confidence.get()), 2)
        self._cfg.countdown_seconds = self._parse_float(
            self.var_countdown, self._cfg.countdown_seconds, 1.0, 15.0
        )
        self._cfg.disenchant_wait_timeout = self._parse_float(
            self.var_disenchant_timeout, self._cfg.disenchant_wait_timeout, 0.2, 5.0
        )
        self._cfg.confirm_wait_timeout = self._parse_float(
            self.var_confirm_timeout, self._cfg.confirm_wait_timeout, 0.15, 3.0
        )
        self._cfg.post_disenchant_delay = self._parse_float(
            self.var_post_delay, self._cfg.post_disenchant_delay, 0.2, 4.0
        )
        self._cfg.page_turn_delay = self._parse_float(
            self.var_page_delay, self._cfg.page_turn_delay, 0.3, 4.0
        )
        self._cfg.class_switch_threshold = self._parse_float(
            self.var_class_thresh, self._cfg.class_switch_threshold, 2.0, 30.0
        )

        raw_kw = self.var_keywords.get().replace("，", ",")
        kws = [k.strip() for k in raw_kw.split(",") if k.strip()]
        if kws:
            self._cfg.window_keywords = kws
            self.var_keywords.set(", ".join(kws))
        else:
            self.var_keywords.set(", ".join(self._cfg.window_keywords))

        self._cfg.save_debug_screenshots = bool(self.var_debug_shots.get())
        self._on_config_changed()

    def _save_advanced_fields_explicit(self) -> None:
        self._save_advanced_fields()
        self._on_log("success", "高级识别与速度配置已保存。")
        messagebox.showinfo("保存成功", "高级配置已保存并立即生效。", parent=self._root)

    def _confirm_reset_all(self) -> None:
        if self._is_engine_running():
            messagebox.showinfo("提示", "请先停止自动分解再恢复默认设置。", parent=self._root)
            return
        if messagebox.askyesno(
            "恢复全部默认设置",
            "确定要将所有坐标、运行选项和高级参数恢复为出厂默认值吗？\n（自定义模板图片不会自动删除，可在上方单独恢复）",
            parent=self._root,
        ):
            self._on_reset_all()
            self.refresh_from_config()

    def _open_custom_dir(self) -> None:
        path = get_user_assets_dir()
        os.makedirs(path, exist_ok=True)
        os.startfile(path)

    def _open_logs_dir(self) -> None:
        path = get_logs_dir()
        os.makedirs(path, exist_ok=True)
        os.startfile(path)

    def save_pending_fields(self) -> None:
        """Flush any un-blurred advanced input fields into config and persist."""
        self._save_advanced_fields()

    def _close_image_preview(self) -> None:
        if self._preview_win is not None:
            try:
                if self._preview_win.winfo_exists():
                    self._preview_win.destroy()
            except Exception:
                pass
            self._preview_win = None
        self._preview_img_ref = None

    def _preview_template_image(self, filename: str, title: str) -> None:
        path = resolve_template_path(filename, self._cfg.language)
        if not path or not os.path.isfile(path):
            return
        self._close_image_preview()
        try:
            with Image.open(path) as img:
                orig_w, orig_h = img.size
                full_img = img.copy()
        except Exception:
            return

        win = tk.Toplevel(self._root)
        win.title(f"模板大图预览 - {title}")
        win.configure(bg=BG_MAIN)
        win.transient(self._root)
        win.attributes("-topmost", True)
        win.resizable(False, False)

        # Fit comfortably within screen bounds while preserving 1:1 clarity for normal templates
        max_w = max(320, int(win.winfo_screenwidth() * 0.8))
        max_h = max(200, int(win.winfo_screenheight() * 0.75))
        disp_img = full_img
        scaled_hint = ""
        if orig_w > max_w or orig_h > max_h:
            disp_img = full_img.copy()
            disp_img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
            scaled_hint = f"（已按比例缩放显示，原图 {orig_w}×{orig_h} px）"

        tk_img = ImageTk.PhotoImage(disp_img)
        self._preview_img_ref = tk_img
        self._preview_win = win

        outer = tk.Frame(win, bg=BG_MAIN, padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        hdr = tk.Frame(outer, bg=BG_MAIN)
        hdr.pack(fill="x", pady=(0, 8))
        tk.Label(
            hdr,
            text=f"{title}  ({orig_w}×{orig_h} px){scaled_hint}",
            bg=BG_MAIN,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(side="left")

        img_box = tk.Frame(
            outer, bg=BG_INPUT, padx=12, pady=12, highlightthickness=1, highlightbackground="#2f3549"
        )
        img_box.pack(fill="both", expand=True)
        img_lbl = tk.Label(img_box, image=tk_img, bg=BG_INPUT, cursor="hand2")
        img_lbl.pack()

        footer = tk.Frame(outer, bg=BG_MAIN)
        footer.pack(fill="x", pady=(8, 0))
        tk.Label(
            footer,
            text=f"文件：{os.path.basename(path)}  |  点击图片或按 ESC 关闭",
            bg=BG_MAIN,
            fg=FG_MUTED,
            font=(FONT_FAMILY, 8),
        ).pack(side="left")
        tk.Button(
            footer,
            text="关闭",
            command=self._close_image_preview,
            bg=BG_CARD,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 8),
            padx=12,
            pady=3,
            cursor="hand2",
        ).pack(side="right")

        img_lbl.bind("<Button-1>", lambda _e: self._close_image_preview())
        win.bind("<Escape>", lambda _e: self._close_image_preview())
        win.protocol("WM_DELETE_WINDOW", self._close_image_preview)

        win.update_idletasks()
        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        px = self._root.winfo_rootx() + (self._root.winfo_width() - w) // 2
        py = self._root.winfo_rooty() + (self._root.winfo_height() - h) // 2
        px = max(20, min(win.winfo_screenwidth() - w - 20, px))
        py = max(20, min(win.winfo_screenheight() - h - 40, py))
        win.geometry(f"{w}x{h}+{px}+{py}")
        win.focus_force()

    def close_overlays(self) -> None:
        if self._highlight_overlay is not None:
            self._highlight_overlay.close()
            self._highlight_overlay = None
        self._close_image_preview()
