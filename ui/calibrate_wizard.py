from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

import keyboard
import pyautogui

from core.config import AppConfig
from core.window import (
    compute_right_aligned_pos,
    compute_virtual_stage,
    find_hearthstone_window,
    get_work_area,
    screen_to_rel,
)

STEPS = [
    (
        "rel_card_top_left",
        "第 1 步 / 共 5 步：左上角第 1 张卡牌",
        "把鼠标移到第一行最左边【第 1 张卡牌正中间】（不用点击），然后按 F9 保存。",
    ),
    (
        "rel_card_bottom_right",
        "第 2 步 / 共 5 步：右下角第 8 张卡牌",
        "把鼠标移到第二行最右边【第 8 张卡牌正中间】（不用点击），然后按 F9 保存。",
    ),
    (
        "rel_blank",
        "第 3 步 / 共 5 步：空白退出区域",
        "右键点开任意一张卡，把鼠标移到最左侧或四周【没有按钮的空白暗色处】（注意避开左侧上一页箭头 <），然后按 F9 保存。",
    ),
    (
        "rel_next_page",
        "第 4 步 / 共 5 步：右侧翻页箭头",
        "点空白退回收藏列表，把鼠标移到卡牌书右侧的【下一页箭头 >】上，然后按 F9 保存。",
    ),
    (
        "rel_class_bar",
        "第 5 步 / 共 5 步：顶部职业图标栏",
        "把鼠标移到页面最上方那一排【职业图标栏】的任意一个图标中间，然后按 F9 保存。",
    ),
]


class CalibrateWizard:
    """Always-on-top visual 5-step coordinate calibration wizard saving relative coordinates."""

    def __init__(
        self,
        parent: tk.Misc,
        cfg: AppConfig,
        exclude_hwnd: int | None,
        on_saved,
        on_closed=None,
    ) -> None:
        self._parent = parent
        self._cfg = cfg
        self._exclude_hwnd = exclude_hwnd
        self._on_saved = on_saved
        self._on_closed = on_closed
        self._closed = False
        self._step_idx = 0
        self._captured: dict[str, list[float]] = {}
        self._polling_id: str | None = None
        self._f9_was_down = False

        self._win = tk.Toplevel(parent)
        self._win.title("可视化 5 步校准向导")
        dpi_scale = max(1.0, self._win.winfo_fpixels("1i") / 96.0)
        wiz_w = int(round(480 * dpi_scale))
        wiz_h = int(round(270 * dpi_scale))
        hs_found = find_hearthstone_window(self._cfg.window_keywords, exclude_hwnd=self._exclude_hwnd)
        work_area = get_work_area(hs_found[0] if hs_found else self._exclude_hwnd)
        wiz_x, wiz_y = compute_right_aligned_pos(
            wiz_w,
            wiz_h,
            work_area,
            anchor="top",
            margin_right=int(round(28 * dpi_scale)),
            margin_y=int(round(24 * dpi_scale)),
        )
        self._win.geometry(f"{wiz_w}x{wiz_h}+{wiz_x}+{wiz_y}")
        self._win.resizable(False, False)
        self._win.attributes("-topmost", True)
        self._win.configure(bg="#1a1b26")
        self._win.protocol("WM_DELETE_WINDOW", self._cancel)
        self._wrap_width = int(round(430 * dpi_scale))

        self._build_ui()
        self._update_step_display()
        self._poll_input()

    def _build_ui(self) -> None:
        container = tk.Frame(self._win, bg="#1a1b26", padx=20, pady=16)
        container.pack(fill="both", expand=True)

        self._step_label = tk.Label(
            container,
            text="",
            bg="#1a1b26",
            fg="#e0af68",
            font=("Microsoft YaHei UI", 12, "bold"),
            anchor="w",
        )
        self._step_label.pack(fill="x", pady=(0, 8))

        self._desc_label = tk.Label(
            container,
            text="",
            bg="#1a1b26",
            fg="#c0caf5",
            font=("Microsoft YaHei UI", 10),
            justify="left",
            wraplength=self._wrap_width,
            anchor="w",
        )
        self._desc_label.pack(fill="x", pady=(0, 14))

        self._pos_var = tk.StringVar(value="当前鼠标位置: X=0, Y=0")
        tk.Label(
            container,
            textvariable=self._pos_var,
            bg="#24283b",
            fg="#7dcfff",
            font=("Consolas", 10),
            padx=10,
            pady=8,
            anchor="w",
        ).pack(fill="x", pady=(0, 14))

        self._progress = ttk.Progressbar(container, maximum=len(STEPS), mode="determinate")
        self._progress.pack(fill="x", pady=(0, 14))

        btn_row = tk.Frame(container, bg="#1a1b26")
        btn_row.pack(fill="x")

        tk.Label(
            btn_row,
            text="提示：对准位置后按键盘 F9 采集，按 ESC 取消",
            bg="#1a1b26",
            fg="#787c99",
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left")

        tk.Button(
            btn_row,
            text="取消",
            command=self._cancel,
            bg="#3b4261",
            fg="#c0caf5",
            activebackground="#4e5880",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=4,
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        ).pack(side="right")

    def _update_step_display(self) -> None:
        _, title, desc = STEPS[self._step_idx]
        self._step_label.config(text=title)
        self._desc_label.config(text=desc)
        self._progress["value"] = self._step_idx

    def _poll_input(self) -> None:
        if not self._win.winfo_exists():
            return

        pos = pyautogui.position()
        self._pos_var.set(f"当前鼠标位置: X={pos.x}, Y={pos.y}  |  按 [F9] 采集")

        try:
            if keyboard.is_pressed("esc"):
                self._cancel()
                return

            f9_down = keyboard.is_pressed("f9")
            if f9_down and not self._f9_was_down:
                self._f9_was_down = True
                self._capture_current_point((pos.x, pos.y))
                return
            if not f9_down:
                self._f9_was_down = False
        except Exception:
            pass

        self._polling_id = self._win.after(40, self._poll_input)

    def _capture_current_point(self, screen_pos: tuple[int, int]) -> None:
        found = find_hearthstone_window(self._cfg.window_keywords, exclude_hwnd=self._exclude_hwnd)
        if not found:
            messagebox.showwarning(
                "未找到炉石传说窗口",
                "请先打开炉石传说窗口（不要最小化），然后再按 F9 采集。",
                parent=self._win,
            )
            self._polling_id = self._win.after(80, self._poll_input)
            return

        _hwnd, _title, client_rect = found
        stage = compute_virtual_stage(client_rect)
        field_name = STEPS[self._step_idx][0]
        self._captured[field_name] = screen_to_rel(screen_pos, stage)

        self._step_idx += 1
        if self._step_idx >= len(STEPS):
            for k, v in self._captured.items():
                setattr(self._cfg, k, v)
            self._cleanup()
            if self._on_saved:
                self._on_saved()
            messagebox.showinfo(
                "校准完成",
                "全部 5 个坐标已保存为窗口相对比例！\n\n后续拖动或缩放炉石窗口也无需重新校准。",
                parent=self._parent,
            )
            return

        self._update_step_display()
        self._polling_id = self._win.after(120, self._poll_input)

    def is_open(self) -> bool:
        try:
            return not self._closed and bool(self._win.winfo_exists())
        except Exception:
            return False

    def focus(self) -> None:
        if self.is_open():
            self._win.deiconify()
            self._win.lift()
            self._win.focus_force()

    def _cleanup(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._polling_id is not None:
            try:
                self._win.after_cancel(self._polling_id)
            except Exception:
                pass
            self._polling_id = None
        if self._win.winfo_exists():
            self._win.destroy()
        if self._on_closed:
            self._on_closed()

    def _cancel(self) -> None:
        self._cleanup()
