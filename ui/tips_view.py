from __future__ import annotations

import tkinter as tk
from typing import Callable

from ui.theme import (
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GOLD,
    ACCENT_GREEN,
    BG_CARD,
    BG_CARD_ALT,
    BG_HOVER,
    BG_INPUT,
    BG_MAIN,
    FG_MUTED,
    FG_SUBTEXT,
    FG_TEXT,
    FONT_FAMILY,
    ScrollableFrame,
)


class TipsTabView(tk.Frame):
    """Concise onboarding, checklist, safety, and troubleshooting guide tab."""

    def __init__(
        self,
        parent: tk.Misc,
        on_go_home: Callable[[], None],
        on_go_config: Callable[[], None],
        on_open_support: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=BG_MAIN)
        self._on_go_home = on_go_home
        self._on_go_config = on_go_config
        self._on_open_support = on_open_support
        self._wrap_labels: list[tuple[tk.Label, int]] = []
        self._last_wrap_width = 0
        self._build_ui()

    def _build_ui(self) -> None:
        self._scroller = ScrollableFrame(self, bg=BG_MAIN, fill_viewport=True)
        self._scroller.pack(fill="both", expand=True)
        body = self._scroller.inner

        # Hero notice
        hero = tk.Frame(body, bg=BG_CARD_ALT, padx=12, pady=12)
        hero.pack(fill="x", pady=(2, 10))
        tk.Label(
            hero,
            text="使用前温馨提示",
            bg=BG_CARD_ALT,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 11, "bold"),
            anchor="w",
        ).pack(fill="x")
        self._add_wrapped_label(
            hero,
            "纯图像识别模拟键鼠操作，不读取内存、不修改游戏文件。分解不可逆，正式挂机前请先确认以下要点。",
            bg=BG_CARD_ALT,
            fg=FG_SUBTEXT,
            pad=28,
            pady=(3, 0),
        )

        # Card 1: Pre-flight checklist
        self._add_section(
            body,
            "1. 分解前准备",
            ACCENT_BLUE,
            [
                "窗口模式：炉石需设为「窗口化」或「无边框全屏」，不要最小化或独占全屏。",
                "选定范围：进入「我的收藏」，左下角筛好目标扩展包，并停在目标职业第1页。",
                "避免遮挡：隐藏记牌器(HDT/火石)等浮窗，避免挡住卡面、按钮或顶部职业栏。",
            ],
        )

        # Card 2: Recommended 3-step workflow
        self._add_section(
            body,
            "2. 推荐3步流程",
            ACCENT_GREEN,
            [
                "预览落点：首页点「预览落点」检查卡槽红圈是否对齐；若偏移，到「⚙\u00a0配置」点「校准坐标」按4次F9。",
                "演练试跑：首次请勾选「演练模式」，确认识别和悬停位置准确后再取消勾选。",
                "正式分解：设好最大分解数与「确认弹窗策略」，点击开始即可自动挂机。",
            ],
        )

        # Card 3: Safety & Emergency stops
        self._add_section(
            body,
            "3. 防误拆与急停方式",
            ACCENT_GOLD,
            [
                "白名单防误拆：运行前可将不想拆的卡牌加入任意自定义套牌，分解触发「以下套牌将无法运作」警告时脚本会自动点取消并跳过。",
                "自动保护：默认跳过免费赠送卡、跨职业或到达末页自动停止；触发其他二次确认弹窗时可选「自动跳过」。",
                "识别边界：受分辨率、系统缩放或游戏卡顿影响，极少数情况可能漏认保护提示；建议只筛确定要清的旧扩展包，并提前在配置页用「测试识别」确认警告模板命中。",
                "随时急停：鼠标移入悬浮条停止区、按停止键(默认F8)、切出炉石窗口或把鼠标甩到屏幕左上角均可立即停止。",
            ],
        )

        # Card 4: Troubleshooting & Disclaimer
        self._add_section(
            body,
            "4. 常见问题速查",
            ACCENT_CYAN,
            [
                "鼠标动但点不动：炉石以管理员运行时，请右键本软件选择「以管理员身份运行」。",
                "按钮识别不准：到「⚙\u00a0配置」页点「测试识别」，如未命中请用「框选并校准」重新截取模板。",
                "卡顿或漏点：到「⚙\u00a0配置」页将速度档位切换为「稳健(低配/高延迟)」。",
                "风险提示：图像识别无法保证100%准确且分解不可逆，自动化工具亦存在一定账号风险，建议先演练试跑并合理控制单次分解数量。",
            ],
        )

        # Spacer + Quick action buttons pinned neatly at bottom
        tk.Frame(body, bg=BG_MAIN).pack(fill="both", expand=True)
        footer = tk.Frame(body, bg=BG_MAIN)
        footer.pack(fill="x", pady=(4, 4))

        tk.Button(
            footer,
            text="🏠 前往自动分解",
            command=self._on_go_home,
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
            footer,
            text="⚙ 前往配置",
            command=self._on_go_config,
            bg=BG_CARD,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left")

        if self._on_open_support is not None:
            tk.Button(
                footer,
                text="☕ 赞赏与联系我",
                command=self._on_open_support,
                bg=BG_CARD,
                fg=ACCENT_GOLD,
                activebackground=BG_HOVER,
                activeforeground=ACCENT_GOLD,
                relief="flat",
                font=(FONT_FAMILY, 9),
                padx=14,
                pady=6,
                cursor="hand2",
            ).pack(side="right")

        body.bind("<Configure>", self._update_wraps, add="+")

    def _add_section(
        self, parent: tk.Misc, title: str, accent: str, bullets: list[str]
    ) -> None:
        card = tk.Frame(parent, bg=BG_CARD, padx=12, pady=10)
        card.pack(fill="x", pady=(0, 10))

        tk.Label(
            card,
            text=title,
            bg=BG_CARD,
            fg=accent,
            font=(FONT_FAMILY, 10, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        for item in bullets:
            row = tk.Frame(card, bg=BG_CARD)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(
                row,
                text="•",
                bg=BG_CARD,
                fg=accent,
                font=(FONT_FAMILY, 9, "bold"),
                width=2,
                anchor="nw",
            ).pack(side="left", anchor="n")
            lbl = tk.Label(
                row,
                text=item,
                bg=BG_CARD,
                fg=FG_TEXT,
                font=(FONT_FAMILY, 9),
                justify="left",
                anchor="nw",
                wraplength=480,
            )
            lbl.pack(side="left", fill="x", expand=True)
            self._wrap_labels.append((lbl, 52))

    def _add_wrapped_label(
        self,
        parent: tk.Frame,
        text: str,
        *,
        bg: str,
        fg: str,
        pad: int = 30,
        pady: tuple[int, int] = (0, 0),
    ) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=(FONT_FAMILY, 9),
            justify="left",
            anchor="w",
            wraplength=500,
        )
        lbl.pack(fill="x", pady=pady)
        self._wrap_labels.append((lbl, pad))
        return lbl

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


class FirstRunTipsDialog:
    """Modal welcome dialog shown once on first launch with key safety tips."""

    def __init__(
        self,
        parent: tk.Misc,
        on_done: Callable[[bool, bool], None],
    ) -> None:
        self._on_done = on_done
        self._var_dont_show = tk.BooleanVar(value=True)

        self._win = tk.Toplevel(parent)
        self._win.title("欢迎使用 · 温馨提示")
        self._win.configure(bg=BG_MAIN)
        self._win.transient(parent)
        self._win.grab_set()
        self._win.resizable(False, False)

        dpi_scale = max(1.0, self._win.winfo_fpixels("1i") / 96.0)
        w = int(round(450 * dpi_scale))
        h = int(round(345 * dpi_scale))
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - w) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - h) // 2)
        self._win.geometry(f"{w}x{h}+{px}+{py}")
        self._win.protocol("WM_DELETE_WINDOW", lambda: self._finish(open_guide=False))

        outer = tk.Frame(self._win, bg=BG_MAIN, padx=16, pady=14)
        outer.pack(fill="both", expand=True)

        tk.Label(
            outer,
            text="首次使用 · 温馨提示",
            bg=BG_MAIN,
            fg=ACCENT_GOLD,
            font=(FONT_FAMILY, 12, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        card = tk.Frame(outer, bg=BG_CARD, padx=12, pady=10)
        card.pack(fill="both", expand=True, pady=(0, 10))

        tips = [
            "炉石需窗口化或无边框全屏，建议只筛选确定要清的旧扩展包，并停在目标职业第1页。",
            "图像识别无法保证100%准确且分解不可逆，首次请先点「预览落点」并用「演练模式」试跑确认。",
            "运行中移入悬浮条停止区、按F8、切出炉石窗口或鼠标甩到屏幕左上角均可随时急停。",
            "如遇识别不准，可在「⚙\u00a0配置」页点「测试识别」，用「框选并校准」重新截取模板。",
        ]
        wrap_px = int(round(375 * dpi_scale))
        for idx, line in enumerate(tips, start=1):
            row = tk.Frame(card, bg=BG_CARD)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(
                row,
                text=f"{idx}.",
                bg=BG_CARD,
                fg=ACCENT_GOLD,
                font=(FONT_FAMILY, 9, "bold"),
                width=2,
                anchor="nw",
            ).pack(side="left", anchor="n")
            tk.Label(
                row,
                text=line,
                bg=BG_CARD,
                fg=FG_TEXT,
                font=(FONT_FAMILY, 9),
                justify="left",
                anchor="nw",
                wraplength=wrap_px,
            ).pack(side="left", fill="x", expand=True)

        tk.Checkbutton(
            outer,
            text="下次启动不再弹出（随时可在顶部「📖\u00a0提示」查看）",
            variable=self._var_dont_show,
            bg=BG_MAIN,
            fg=FG_MUTED,
            selectcolor=BG_INPUT,
            activebackground=BG_MAIN,
            activeforeground=FG_TEXT,
            font=(FONT_FAMILY, 8),
            cursor="hand2",
        ).pack(anchor="w", pady=(0, 8))

        btn_row = tk.Frame(outer, bg=BG_MAIN)
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="查看温馨提示",
            command=lambda: self._finish(open_guide=True),
            bg=BG_CARD,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground="#ffffff",
            relief="flat",
            font=(FONT_FAMILY, 9),
            padx=12,
            pady=6,
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            btn_row,
            text="我知道了",
            command=lambda: self._finish(open_guide=False),
            bg=ACCENT_GOLD,
            fg="#1a1b26",
            activebackground="#ebb975",
            activeforeground="#1a1b26",
            relief="flat",
            font=(FONT_FAMILY, 9, "bold"),
            padx=16,
            pady=6,
            cursor="hand2",
        ).pack(side="right")

    def _finish(self, open_guide: bool) -> None:
        ack = bool(self._var_dont_show.get())
        if self._win.winfo_exists():
            self._win.destroy()
        self._on_done(ack, open_guide)
