from __future__ import annotations

import time
import tkinter as tk
from typing import Callable

import keyboard
from PIL import Image, ImageEnhance, ImageGrab, ImageTk

from core.window import focus_window, get_root_hwnd, get_virtual_screen_rect
from ui.theme import ACCENT_GOLD, BG_MAIN, FG_TEXT, FONT_FAMILY


class ScreenSnipOverlay:
    """Fullscreen drag-to-snip overlay that captures a crisp crop for custom templates."""

    def __init__(
        self,
        parent: tk.Misc,
        prompt_text: str,
        on_captured: Callable[[Image.Image, tuple[int, int, int, int]], None],
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._parent = parent
        self._on_captured = on_captured
        self._on_cancel = on_cancel

        # Grab full virtual desktop (all monitors) before creating overlay
        self._raw_img = ImageGrab.grab(all_screens=True)
        # Compute virtual screen origin via Win32 metrics so multi-monitor coordinates match
        vrect = get_virtual_screen_rect()
        self._virt_left, self._virt_top = vrect.left, vrect.top
        self._w, self._h = self._raw_img.size

        dimmed = ImageEnhance.Brightness(self._raw_img).enhance(0.45)
        self._dim_tk = ImageTk.PhotoImage(dimmed)

        self._win = tk.Toplevel(parent)
        self._win.overrideredirect(True)
        self._win.attributes("-topmost", True)
        self._win.geometry(f"{self._w}x{self._h}+{self._virt_left}+{self._virt_top}")
        self._win.configure(bg=BG_MAIN, cursor="crosshair")

        self._canvas = tk.Canvas(
            self._win,
            width=self._w,
            height=self._h,
            highlightthickness=0,
            bg=BG_MAIN,
            cursor="crosshair",
        )
        self._canvas.pack(fill="both", expand=True)
        self._canvas.create_image(0, 0, anchor="nw", image=self._dim_tk)

        # Top prompt banner centered on primary monitor
        prim_w = self._win.winfo_screenwidth()
        banner_cx = max(260, prim_w // 2 - self._virt_left)
        self._canvas.create_rectangle(
            banner_cx - 260,
            18,
            banner_cx + 260,
            56,
            fill="#1a1b26",
            outline=ACCENT_GOLD,
            width=2,
        )
        self._canvas.create_text(
            banner_cx,
            37,
            text=f"{prompt_text}  |  左键拖拽框选，右键或 ESC 取消",
            fill=FG_TEXT,
            font=(FONT_FAMILY, 10, "bold"),
        )

        self._start_x = 0
        self._start_y = 0
        self._dragging = False
        self._last_bright_ts = 0.0
        self._rect_id: int | None = None
        self._bright_id: int | None = None
        self._bright_tk: ImageTk.PhotoImage | None = None
        self._size_bg_id: int | None = None
        self._size_txt_id: int | None = None
        self._closed = False
        self._esc_poll_id: str | None = None

        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._canvas.bind("<Button-3>", lambda _e: self._cancel())
        self._win.bind("<Escape>", lambda _e: self._cancel())
        self._canvas.bind("<Escape>", lambda _e: self._cancel())

        # Ensure Win32 foreground focus so ESC is captured by the overlay instead of Hearthstone
        self._win.update_idletasks()
        try:
            focus_window(get_root_hwnd(self._win.winfo_id()))
        except Exception:
            pass
        self._win.focus_force()
        self._canvas.focus_set()
        self._poll_escape()

    def _poll_escape(self) -> None:
        if self._closed or not self._win.winfo_exists():
            return
        try:
            if keyboard.is_pressed("esc"):
                self._cancel()
                return
        except Exception:
            pass
        self._esc_poll_id = self._win.after(40, self._poll_escape)

    def _on_press(self, event) -> None:
        self._start_x = int(event.x)
        self._start_y = int(event.y)
        self._dragging = True
        self._last_bright_ts = 0.0
        self._clear_selection_items()

    def _clear_selection_items(self) -> None:
        for item_id in (self._bright_id, self._rect_id, self._size_bg_id, self._size_txt_id):
            if item_id is not None:
                self._canvas.delete(item_id)
        self._bright_id = None
        self._rect_id = None
        self._size_bg_id = None
        self._size_txt_id = None

    def _on_drag(self, event) -> None:
        if not self._dragging:
            return
        x0 = max(0, min(self._start_x, int(event.x)))
        y0 = max(0, min(self._start_y, int(event.y)))
        x1 = min(self._w, max(self._start_x, int(event.x)))
        y1 = min(self._h, max(self._start_y, int(event.y)))
        cw, ch = x1 - x0, y1 - y0

        if cw < 4 or ch < 4:
            self._clear_selection_items()
            return

        now = time.monotonic()
        if self._bright_id is None or (now - self._last_bright_ts) >= 0.025:
            self._last_bright_ts = now
            crop = self._raw_img.crop((x0, y0, x1, y1))
            self._bright_tk = ImageTk.PhotoImage(crop)
            if self._bright_id is None:
                self._bright_id = self._canvas.create_image(
                    x0, y0, anchor="nw", image=self._bright_tk
                )
            else:
                self._canvas.coords(self._bright_id, x0, y0)
                self._canvas.itemconfigure(self._bright_id, image=self._bright_tk)

        if self._rect_id is None:
            self._rect_id = self._canvas.create_rectangle(
                x0, y0, x1, y1, outline=ACCENT_GOLD, width=2
            )
        else:
            self._canvas.coords(self._rect_id, x0, y0, x1, y1)
            self._canvas.tag_raise(self._rect_id)

        label_y = y0 - 16 if y0 > 26 else y1 + 16
        if self._size_bg_id is None:
            self._size_bg_id = self._canvas.create_rectangle(
                x0, label_y - 10, x0 + 96, label_y + 10, fill="#1a1b26", outline=ACCENT_GOLD
            )
        else:
            self._canvas.coords(self._size_bg_id, x0, label_y - 10, x0 + 96, label_y + 10)
            self._canvas.tag_raise(self._size_bg_id)

        if self._size_txt_id is None:
            self._size_txt_id = self._canvas.create_text(
                x0 + 48,
                label_y,
                text=f"{cw} × {ch}",
                fill=ACCENT_GOLD,
                font=(FONT_FAMILY, 9, "bold"),
            )
        else:
            self._canvas.coords(self._size_txt_id, x0 + 48, label_y)
            self._canvas.itemconfigure(self._size_txt_id, text=f"{cw} × {ch}")
            self._canvas.tag_raise(self._size_txt_id)

    def _on_release(self, event) -> None:
        if not self._dragging:
            return
        self._dragging = False
        x0 = max(0, min(self._start_x, int(event.x)))
        y0 = max(0, min(self._start_y, int(event.y)))
        x1 = min(self._w, max(self._start_x, int(event.x)))
        y1 = min(self._h, max(self._start_y, int(event.y)))

        if (x1 - x0) < 10 or (y1 - y0) < 10:
            self._cancel()
            return

        cropped = self._raw_img.crop((x0, y0, x1, y1)).copy()
        screen_rect = (self._virt_left + x0, self._virt_top + y0, x1 - x0, y1 - y0)
        self._close()
        self._on_captured(cropped, screen_rect)

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._esc_poll_id is not None:
            try:
                self._win.after_cancel(self._esc_poll_id)
            except Exception:
                pass
            self._esc_poll_id = None
        if self._win.winfo_exists():
            self._win.destroy()

    def _cancel(self) -> None:
        if self._closed:
            return
        self._close()
        if self._on_cancel:
            self._on_cancel()
