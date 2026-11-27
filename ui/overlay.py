from __future__ import annotations

import ctypes
import ctypes.wintypes
import tkinter as tk

from core.config import AppConfig
from core.engine import resolve_layout_from_client_rect
from core.window import WindowRect, get_root_hwnd

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
LWA_COLORKEY = 0x00000001
HWND_TOPMOST = ctypes.wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
TRANSPARENT_KEY = "#010101"
TRANSPARENT_COLORREF = 0x00010101  # 0x00BBGGRR for #010101

_user32 = ctypes.windll.user32
_user32.GetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = ctypes.c_long
_user32.SetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
_user32.SetWindowLongW.restype = ctypes.c_long
_user32.SetLayeredWindowAttributes.argtypes = [
    ctypes.wintypes.HWND,
    ctypes.wintypes.COLORREF,
    ctypes.wintypes.BYTE,
    ctypes.wintypes.DWORD,
]
_user32.SetLayeredWindowAttributes.restype = ctypes.wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    ctypes.wintypes.HWND,
    ctypes.wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.wintypes.UINT,
]
_user32.SetWindowPos.restype = ctypes.wintypes.BOOL


class PreviewOverlay:
    """Click-through transparent overlay drawn over Hearthstone to preview click targets."""

    def __init__(
        self,
        parent: tk.Misc,
        cfg: AppConfig,
        client_rect: WindowRect,
        duration_ms: int = 5000,
        on_close=None,
    ) -> None:
        self._parent = parent
        self._on_close = on_close
        self._after_id: str | None = None

        self._win = tk.Toplevel(parent)
        self._win.withdraw()
        self._win.overrideredirect(True)
        self._win.attributes("-topmost", True)
        self._win.attributes("-transparentcolor", TRANSPARENT_KEY)
        self._win.configure(bg=TRANSPARENT_KEY)
        self._win.geometry(
            f"{client_rect.width}x{client_rect.height}+{client_rect.left}+{client_rect.top}"
        )

        canvas = tk.Canvas(
            self._win,
            width=client_rect.width,
            height=client_rect.height,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
        )
        canvas.pack(fill="both", expand=True)

        self._draw_markers(canvas, cfg, client_rect)
        self._win.deiconify()
        self._win.update_idletasks()
        self._make_click_through()

        if duration_ms > 0:
            self._after_id = self._win.after(duration_ms, self.close)

    def _make_click_through(self) -> None:
        try:
            # Tk's winfo_id() returns the inner child HWND; layered/click-through styles
            # MUST be applied to the top-level wrapper HWND, otherwise setting WS_EX_LAYERED
            # on the child HWND breaks parent LWA_COLORKEY compositing and renders solid black.
            hwnd = get_root_hwnd(self._win.winfo_id())
            if not hwnd:
                return
            style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = (
                style
                | WS_EX_LAYERED
                | WS_EX_TRANSPARENT
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE
            )
            _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            _user32.SetLayeredWindowAttributes(hwnd, TRANSPARENT_COLORREF, 255, LWA_COLORKEY)
            _user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def _draw_markers(self, canvas: tk.Canvas, cfg: AppConfig, client_rect: WindowRect) -> None:
        layout = resolve_layout_from_client_rect(cfg, client_rect)
        ox, oy = client_rect.left, client_rect.top
        stage = layout["stage"]

        # 1. Centered 16:9 virtual stage outline (clamped to visible client area)
        sx0 = max(0, stage.left - ox)
        sy0 = max(0, stage.top - oy)
        sx1 = min(client_rect.width, stage.right - ox)
        sy1 = min(client_rect.height, stage.bottom - oy)
        canvas.create_rectangle(
            sx0 + 2, sy0 + 2, sx1 - 2, sy1 - 2, outline="#7aa2f7", width=2, dash=(8, 6)
        )

        # 2. Top class bar monitoring strip
        cb_l, cb_t, cb_w, cb_h = layout["class_bar_region"]
        canvas.create_rectangle(
            cb_l - ox,
            cb_t - oy,
            cb_l - ox + cb_w,
            cb_t - oy + cb_h,
            outline="#e0af68",
            width=3,
        )
        canvas.create_text(
            cb_l - ox + cb_w // 2,
            cb_t - oy + cb_h + 14,
            text="顶部职业栏监测区（防跨职业）",
            fill="#e0af68",
            font=("Microsoft YaHei UI", 10, "bold"),
        )

        # 3. 8 Card slot target circles
        for idx, (cx, cy) in enumerate(layout["slots"], start=1):
            rx, ry = cx - ox, cy - oy
            r = 18
            canvas.create_oval(
                rx - r, ry - r, rx + r, ry + r, outline="#f7768e", width=3
            )
            canvas.create_line(rx - 8, ry, rx + 8, ry, fill="#f7768e", width=2)
            canvas.create_line(rx, ry - 8, rx, ry + 8, fill="#f7768e", width=2)
            canvas.create_text(
                rx,
                ry - r - 12,
                text=f"卡槽 {idx}",
                fill="#ff9e64",
                font=("Microsoft YaHei UI", 10, "bold"),
            )

        # 4. Blank exit position
        bx, by = layout["pos_blank"][0] - ox, layout["pos_blank"][1] - oy
        canvas.create_oval(bx - 16, by - 16, bx + 16, by + 16, outline="#9ece6a", width=3)
        canvas.create_text(
            bx,
            by - 28,
            text="空白退出",
            fill="#9ece6a",
            font=("Microsoft YaHei UI", 10, "bold"),
        )

        # 5. Next page arrow position
        nx, ny = layout["pos_next_page"][0] - ox, layout["pos_next_page"][1] - oy
        canvas.create_oval(nx - 16, ny - 16, nx + 16, ny + 16, outline="#7dcfff", width=3)
        canvas.create_text(
            nx,
            ny - 28,
            text="下一页",
            fill="#7dcfff",
            font=("Microsoft YaHei UI", 10, "bold"),
        )

        # Bottom hint banner
        banner_cx = (sx0 + sx1) // 2
        canvas.create_rectangle(
            banner_cx - 220,
            sy1 - 46,
            banner_cx + 220,
            sy1 - 12,
            fill="#1a1b26",
            outline="#e0af68",
            width=2,
        )
        canvas.create_text(
            banner_cx,
            sy1 - 29,
            text="落点预览中（5 秒后自动消失，如位置偏差请点击「校准坐标」）",
            fill="#c0caf5",
            font=("Microsoft YaHei UI", 10, "bold"),
        )

    def close(self) -> None:
        if self._after_id is not None:
            try:
                self._win.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._win.winfo_exists():
            self._win.destroy()
        if self._on_close:
            self._on_close()


class MatchHighlightOverlay:
    """Click-through transparent overlay highlighting a matched template box on Hearthstone."""

    def __init__(
        self,
        parent: tk.Misc,
        client_rect: WindowRect,
        center: tuple[int, int],
        box_size: tuple[int, int],
        label: str,
        color: str = "#9ece6a",
        duration_ms: int = 3200,
        on_close=None,
    ) -> None:
        self._on_close = on_close
        self._after_id: str | None = None

        self._win = tk.Toplevel(parent)
        self._win.withdraw()
        self._win.overrideredirect(True)
        self._win.attributes("-topmost", True)
        self._win.attributes("-transparentcolor", TRANSPARENT_KEY)
        self._win.configure(bg=TRANSPARENT_KEY)
        self._win.geometry(
            f"{client_rect.width}x{client_rect.height}+{client_rect.left}+{client_rect.top}"
        )

        canvas = tk.Canvas(
            self._win,
            width=client_rect.width,
            height=client_rect.height,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
        )
        canvas.pack(fill="both", expand=True)

        ox, oy = client_rect.left, client_rect.top
        cx, cy = center[0] - ox, center[1] - oy
        bw, bh = max(16, int(box_size[0])), max(16, int(box_size[1]))
        x0, y0 = cx - bw // 2, cy - bh // 2
        x1, y1 = cx + bw // 2, cy + bh // 2

        canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=3)
        canvas.create_line(cx - 10, cy, cx + 10, cy, fill=color, width=2)
        canvas.create_line(cx, cy - 10, cx, cy + 10, fill=color, width=2)

        tag_y = max(24, y0 - 18)
        canvas.create_rectangle(
            max(4, cx - 140),
            tag_y - 13,
            min(client_rect.width - 4, cx + 140),
            tag_y + 13,
            fill="#1a1b26",
            outline=color,
            width=2,
        )
        canvas.create_text(
            cx,
            tag_y,
            text=label,
            fill=color,
            font=("Microsoft YaHei UI", 10, "bold"),
        )

        self._win.deiconify()
        self._win.update_idletasks()
        self._make_click_through()

        if duration_ms > 0:
            self._after_id = self._win.after(duration_ms, self.close)

    def _make_click_through(self) -> None:
        try:
            hwnd = get_root_hwnd(self._win.winfo_id())
            if not hwnd:
                return
            style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = (
                style
                | WS_EX_LAYERED
                | WS_EX_TRANSPARENT
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE
            )
            _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            _user32.SetLayeredWindowAttributes(hwnd, TRANSPARENT_COLORREF, 255, LWA_COLORKEY)
            _user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def close(self) -> None:
        if self._after_id is not None:
            try:
                self._win.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._win.winfo_exists():
            self._win.destroy()
        if self._on_close:
            self._on_close()
