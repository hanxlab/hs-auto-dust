from __future__ import annotations

import tkinter as tk

# Dark theme palette (Tokyo Night + Hearthstone Gold accents)
BG_MAIN = "#1a1b26"
BG_CARD = "#24283b"
BG_CARD_ALT = "#252a3f"
BG_INPUT = "#1f2335"
BG_HOVER = "#343b58"
BORDER_SUBTLE = "#2f3549"

FG_TEXT = "#c0caf5"
FG_SUBTEXT = "#a9b1d6"
FG_MUTED = "#787c99"

ACCENT_GOLD = "#e0af68"
ACCENT_GREEN = "#9ece6a"
ACCENT_RED = "#f7768e"
ACCENT_BLUE = "#7aa2f7"
ACCENT_CYAN = "#7dcfff"
ACCENT_ORANGE = "#ff9e64"

SCROLL_TRACK = "#1a1b26"
SCROLL_THUMB = "#3b4261"
SCROLL_THUMB_HOVER = "#565f89"
SCROLL_THUMB_ACTIVE = "#7aa2f7"

FONT_FAMILY = "Microsoft YaHei UI"
FONT_MONO = "Consolas"


class DarkScrollbar(tk.Canvas):
    """Minimal dark-themed thin vertical scrollbar with drag, click, and auto-hide."""

    def __init__(self, parent: tk.Misc, command, bg: str = SCROLL_TRACK, width: int = 8) -> None:
        super().__init__(
            parent,
            width=width,
            bg=bg,
            highlightthickness=0,
            borderwidth=0,
            cursor="hand2",
        )
        self._command = command
        self._first = 0.0
        self._last = 1.0
        self._hovered = False
        self._dragging = False
        self._drag_offset = 0.0
        self._thumb_id: int | None = None

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set(self, first: str | float, last: str | float) -> None:
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(0.0, min(1.0, float(last)))
        except Exception:
            return
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        self._thumb_id = None
        if self._first <= 0.001 and self._last >= 0.999:
            return

        h = max(1, self.winfo_height())
        w = max(1, self.winfo_width())
        y0 = int(round(self._first * h))
        y1 = int(round(self._last * h))
        min_thumb = 26
        if y1 - y0 < min_thumb:
            mid = (y0 + y1) // 2
            y0 = max(0, min(h - min_thumb, mid - min_thumb // 2))
            y1 = min(h, y0 + min_thumb)

        color = (
            SCROLL_THUMB_ACTIVE
            if self._dragging
            else (SCROLL_THUMB_HOVER if self._hovered else SCROLL_THUMB)
        )
        pad_x = 1 if w >= 6 else 0
        self._thumb_id = self.create_rectangle(
            pad_x, y0 + 2, w - pad_x, max(y0 + 4, y1 - 2), fill=color, outline="", width=0
        )

    def _on_enter(self, _event=None) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hovered = False
        if not self._dragging:
            self._redraw()

    def _on_press(self, event) -> None:
        if self._first <= 0.001 and self._last >= 0.999:
            return
        h = max(1, self.winfo_height())
        y0 = self._first * h
        y1 = self._last * h
        if y0 <= event.y <= y1:
            self._dragging = True
            self._drag_offset = event.y - y0
            self._redraw()
        else:
            span = max(0.05, self._last - self._first)
            target = max(0.0, min(1.0 - span, (event.y / h) - span / 2.0))
            self._command("moveto", target)

    def _on_drag(self, event) -> None:
        if not self._dragging:
            return
        h = max(1, self.winfo_height())
        span = max(0.05, self._last - self._first)
        target = max(0.0, min(1.0 - span, (event.y - self._drag_offset) / h))
        self._command("moveto", target)

    def _on_release(self, _event=None) -> None:
        if self._dragging:
            self._dragging = False
            self._redraw()


_DarkScrollbar = DarkScrollbar


class ScrollableFrame(tk.Frame):
    """Vertical scrollable container with sleek dark scrollbar and mousewheel support."""

    def __init__(
        self,
        parent: tk.Misc,
        bg: str = BG_MAIN,
        fill_viewport: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(parent, bg=bg, **kwargs)
        self._fill_viewport = fill_viewport
        self._last_target_h: int = 0
        self._update_job: str | None = None

        self._canvas = tk.Canvas(self, bg=bg, highlightthickness=0, borderwidth=0)
        self._vbar = _DarkScrollbar(self, command=self._canvas.yview, bg=bg, width=8)
        self._canvas.configure(yscrollcommand=self._vbar.set)

        self._vbar.pack(side="right", fill="y", padx=(4, 0))
        self._canvas.pack(side="left", fill="both", expand=True)

        self.inner = tk.Frame(self._canvas, bg=bg)
        self._window_id = self._canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self._canvas.bind("<Configure>", self._on_canvas_configure)

        self._install_toplevel_wheel_handler()

    def _install_toplevel_wheel_handler(self) -> None:
        """Install a single MouseWheel dispatcher on the owning toplevel so nested
        ScrollableFrames never unbind each other's wheel events on <Leave>.
        """
        top = self.winfo_toplevel()
        if not getattr(top, "_hs_wheel_bound", False):
            top._hs_wheel_bound = True  # type: ignore[attr-defined]
            top.bind("<MouseWheel>", ScrollableFrame._dispatch_mousewheel, add="+")

    @staticmethod
    def _dispatch_mousewheel(event) -> None:
        widget = getattr(event, "widget", None)
        if widget is None:
            return
        # Let nested scrollable Text widgets handle their own scroll when scrollable in that direction
        if isinstance(widget, tk.Text):
            try:
                t_first, t_last = widget.yview()
                if t_first > 0.001 or t_last < 0.999:
                    if (event.delta > 0 and t_first > 0.001) or (event.delta < 0 and t_last < 0.999):
                        return
            except Exception:
                pass

        # Walk up from hovered widget to find the nearest ScrollableFrame that can scroll
        cur = widget
        while cur is not None:
            if isinstance(cur, ScrollableFrame) and cur._handle_mousewheel(event):
                return
            cur = getattr(cur, "master", None)

    def _on_inner_configure(self, _event=None) -> None:
        self._schedule_scrollregion()

    def _on_canvas_configure(self, event) -> None:
        if event.width > 1:
            self._canvas.itemconfigure(self._window_id, width=event.width)
        self._schedule_scrollregion()

    def _schedule_scrollregion(self) -> None:
        if self._update_job is not None:
            return
        try:
            self._update_job = self.after_idle(self._run_scheduled_scrollregion)
        except Exception:
            self._update_job = None

    def _run_scheduled_scrollregion(self) -> None:
        self._update_job = None
        self._update_scrollregion()

    def _update_scrollregion(self) -> None:
        if not self._canvas.winfo_exists():
            return
        cw = self._canvas.winfo_width()
        ch = self._canvas.winfo_height()
        if cw <= 1 or ch <= 1:
            return
        self.inner.update_idletasks()
        ih = max(1, self.inner.winfo_reqheight())
        target_h = max(ch, ih)
        if self._fill_viewport and target_h != self._last_target_h:
            self._last_target_h = target_h
            self._canvas.itemconfigure(self._window_id, height=target_h)
        self._canvas.configure(scrollregion=(0, 0, cw, target_h))
        if ih <= ch:
            self._canvas.yview_moveto(0.0)
            self._vbar.set(0.0, 1.0)
        else:
            first, last = self._canvas.yview()
            if first < 0.0:
                self._canvas.yview_moveto(0.0)
            elif last > 1.0:
                self._canvas.yview_moveto(max(0.0, 1.0 - (last - first)))
            else:
                self._vbar.set(first, last)

    def _handle_mousewheel(self, event) -> bool:
        if not self._canvas.winfo_exists():
            return False
        ch = max(1, self._canvas.winfo_height())
        ih = max(1, self.inner.winfo_reqheight())
        if ih <= ch:
            self._canvas.yview_moveto(0.0)
            return False
        first, last = self._canvas.yview()
        span = last - first
        max_first = max(0.0, 1.0 - span)
        # Bubble up to parent ScrollableFrame if already at boundary in scroll direction
        if event.delta > 0 and first <= 0.0005:
            return False
        if event.delta < 0 and first >= max_first - 0.0005:
            return False
        step = -1.0 * (event.delta / 120.0) * (60.0 / ih)
        new_first = max(0.0, min(max_first, first + step))
        self._canvas.yview_moveto(new_first)
        return True

    def scroll_to_top(self) -> None:
        self._canvas.yview_moveto(0.0)
        self._schedule_scrollregion()
