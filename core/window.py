from __future__ import annotations

import ctypes
import ctypes.wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
except Exception:
    dwmapi = None

GCLP_HBRBACKGROUND = -10
DWMWA_CLOAK = 13
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
DWMWA_CAPTION_COLOR = 35
_DARK_BRUSH_CACHE: dict[str, int] = {}

REF_ASPECT = 16.0 / 9.0
MIN_HEIGHT_LOCKED_ASPECT = 4.0 / 3.0

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20
ERROR_ACCESS_DENIED = 5
GA_ROOT = 2
SPI_GETWORKAREA = 0x0030
MONITOR_DEFAULTTONEAREST = 2
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", ctypes.wintypes.RECT),
        ("rcWork", ctypes.wintypes.RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
    ]


# Explicit Win32 argtypes/restype to prevent 64-bit HANDLE/HWND truncation
user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
user32.GetAncestor.restype = ctypes.wintypes.HWND
user32.MonitorFromWindow.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.DWORD]
user32.MonitorFromWindow.restype = ctypes.wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [ctypes.wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
user32.GetMonitorInfoW.restype = ctypes.wintypes.BOOL
user32.IsWindow.argtypes = [ctypes.wintypes.HWND]
user32.IsWindow.restype = ctypes.wintypes.BOOL
user32.IsIconic.argtypes = [ctypes.wintypes.HWND]
user32.IsIconic.restype = ctypes.wintypes.BOOL
user32.IsWindowVisible.argtypes = [ctypes.wintypes.HWND]
user32.IsWindowVisible.restype = ctypes.wintypes.BOOL
user32.ShowWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = ctypes.wintypes.BOOL
user32.SetWindowPos.argtypes = [
    ctypes.wintypes.HWND,
    ctypes.wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.wintypes.UINT,
]
user32.SetWindowPos.restype = ctypes.wintypes.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = ctypes.wintypes.HWND
user32.SetForegroundWindow.argtypes = [ctypes.wintypes.HWND]
user32.SetForegroundWindow.restype = ctypes.wintypes.BOOL
user32.BringWindowToTop.argtypes = [ctypes.wintypes.HWND]
user32.BringWindowToTop.restype = ctypes.wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [
    ctypes.wintypes.HWND,
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
user32.AttachThreadInput.argtypes = [
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.BOOL,
]
user32.AttachThreadInput.restype = ctypes.wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [ctypes.wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClientRect.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.RECT)]
user32.GetClientRect.restype = ctypes.wintypes.BOOL
user32.ClientToScreen.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.POINT)]
user32.ClientToScreen.restype = ctypes.wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.SystemParametersInfoW.argtypes = [
    ctypes.wintypes.UINT,
    ctypes.wintypes.UINT,
    ctypes.c_void_p,
    ctypes.wintypes.UINT,
]
user32.SystemParametersInfoW.restype = ctypes.wintypes.BOOL

kernel32.OpenProcess.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.BOOL, ctypes.wintypes.DWORD]
kernel32.OpenProcess.restype = ctypes.wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    ctypes.wintypes.HANDLE,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.LPWSTR,
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = ctypes.wintypes.BOOL
kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
kernel32.CloseHandle.restype = ctypes.wintypes.BOOL
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = ctypes.wintypes.DWORD

advapi32.OpenProcessToken.argtypes = [
    ctypes.wintypes.HANDLE,
    ctypes.wintypes.DWORD,
    ctypes.POINTER(ctypes.wintypes.HANDLE),
]
advapi32.OpenProcessToken.restype = ctypes.wintypes.BOOL
advapi32.GetTokenInformation.argtypes = [
    ctypes.wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.wintypes.DWORD,
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
advapi32.GetTokenInformation.restype = ctypes.wintypes.BOOL

shell32.IsUserAnAdmin.argtypes = []
shell32.IsUserAnAdmin.restype = ctypes.wintypes.BOOL

if dwmapi is not None:
    dwmapi.DwmSetWindowAttribute.argtypes = [
        ctypes.wintypes.HWND,
        ctypes.wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long


def get_root_hwnd(hwnd: int) -> int:
    """Return the top-level root window handle for a Win32/Tk child HWND."""
    if not hwnd:
        return 0
    root = user32.GetAncestor(hwnd, GA_ROOT)
    return int(root) if root else int(hwnd)


def show_window_no_activate(hwnd: int, topmost: bool = True) -> None:
    """Show a window without stealing keyboard/foreground focus from the active app."""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        z_order = ctypes.wintypes.HWND(HWND_TOPMOST if topmost else HWND_NOTOPMOST)
        user32.SetWindowPos(
            ctypes.wintypes.HWND(hwnd),
            z_order,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    except Exception:
        pass


def hide_window_no_activate(hwnd: int) -> None:
    """Hide a window without altering foreground focus."""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        user32.ShowWindow(hwnd, SW_HIDE)
    except Exception:
        pass


def set_window_cloaked(hwnd: int, cloaked: bool) -> bool:
    """通过 DWM 隐身斗篷控制窗口是否参与屏幕合成，避免隐藏恢复时首帧闪白。"""
    if not hwnd or dwmapi is None or not user32.IsWindow(hwnd):
        return False
    try:
        val = ctypes.c_int(1 if cloaked else 0)
        res = dwmapi.DwmSetWindowAttribute(
            ctypes.wintypes.HWND(hwnd),
            DWMWA_CLOAK,
            ctypes.byref(val),
            ctypes.sizeof(val),
        )
        return res == 0
    except Exception:
        return False


def _hex_to_colorref(bg_hex: str) -> int:
    s = bg_hex.strip().lstrip("#")
    if len(s) != 6:
        return 0x00261B1A
    r = int(s[0:2], 16)
    g = int(s[2:4], 16)
    b = int(s[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_dark_window_backdrop(
    hwnd: int, bg_hex: str = "#1a1b26", child_hwnd: int | None = None
) -> None:
    """Set dark Win32 class background brush and DWM dark mode to eliminate white flashes on restore."""
    if not hwnd:
        return
    colorref = _hex_to_colorref(bg_hex)
    try:
        brush = _DARK_BRUSH_CACHE.get(bg_hex)
        if not brush:
            gdi32.CreateSolidBrush.argtypes = [ctypes.wintypes.DWORD]
            gdi32.CreateSolidBrush.restype = ctypes.wintypes.HBRUSH
            brush = int(gdi32.CreateSolidBrush(colorref) or 0)
            if brush:
                _DARK_BRUSH_CACHE[bg_hex] = brush
        if brush:
            set_class_long = (
                user32.SetClassLongPtrW
                if ctypes.sizeof(ctypes.c_void_p) == 8
                else user32.SetClassLongW
            )
            set_class_long.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_class_long.restype = ctypes.c_void_p
            set_class_long(hwnd, GCLP_HBRBACKGROUND, ctypes.c_void_p(brush))
            if child_hwnd and child_hwnd != hwnd:
                set_class_long(child_hwnd, GCLP_HBRBACKGROUND, ctypes.c_void_p(brush))
    except Exception:
        pass

    if dwmapi is not None:
        try:
            dark = ctypes.c_int(1)
            res = dwmapi.DwmSetWindowAttribute(
                ctypes.wintypes.HWND(hwnd),
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                ctypes.byref(dark),
                ctypes.sizeof(dark),
            )
            if res != 0:
                dwmapi.DwmSetWindowAttribute(
                    ctypes.wintypes.HWND(hwnd),
                    DWMWA_USE_IMMERSIVE_DARK_MODE_OLD,
                    ctypes.byref(dark),
                    ctypes.sizeof(dark),
                )
            cap = ctypes.wintypes.DWORD(colorref)
            dwmapi.DwmSetWindowAttribute(
                ctypes.wintypes.HWND(hwnd),
                DWMWA_CAPTION_COLOR,
                ctypes.byref(cap),
                ctypes.sizeof(cap),
            )
        except Exception:
            pass


@dataclass(frozen=True)
class WindowRect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness so Win32 & PyAutoGUI coordinates match."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def is_current_process_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def is_window_process_elevated(hwnd: int) -> bool | None:
    """Check whether the process owning hwnd is elevated (running as Administrator).
    Returns True/False, or None if indeterminate.
    """
    if not hwnd:
        return None
    pid = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None

    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h_proc:
        err = ctypes.get_last_error()
        if err == ERROR_ACCESS_DENIED and not is_current_process_admin():
            return True
        return None

    try:
        h_token = ctypes.wintypes.HANDLE()
        if not advapi32.OpenProcessToken(h_proc, TOKEN_QUERY, ctypes.byref(h_token)):
            err = ctypes.get_last_error()
            if err == ERROR_ACCESS_DENIED and not is_current_process_admin():
                return True
            return None
        try:
            elevation = ctypes.wintypes.DWORD()
            ret_len = ctypes.wintypes.DWORD()
            ok = advapi32.GetTokenInformation(
                h_token,
                TOKEN_ELEVATION,
                ctypes.byref(elevation),
                ctypes.sizeof(elevation),
                ctypes.byref(ret_len),
            )
            if ok:
                return bool(elevation.value)
            return None
        finally:
            kernel32.CloseHandle(h_token)
    finally:
        kernel32.CloseHandle(h_proc)


def get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_client_rect_screen(hwnd: int) -> WindowRect | None:
    """Return the window's client area in screen coordinates (excluding title bar/borders)."""
    if not hwnd or not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return None
    rect = ctypes.wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    pt = ctypes.wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return WindowRect(left=pt.x, top=pt.y, width=width, height=height)


def get_foreground_window_info() -> tuple[int, str, WindowRect | None]:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", None
    title = get_window_title(hwnd)
    rect = get_client_rect_screen(hwnd)
    return int(hwnd), title, rect


_HEARTHSTONE_PROCESS_NAMES = {"hearthstone.exe"}


def _get_window_process_name(hwnd: int) -> str | None:
    """获取窗口所属进程的可执行文件名（小写，例如 'hearthstone.exe'），无权限或失败返回 None。"""
    if not hwnd:
        return None
    pid = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h_proc:
        return None
    try:
        buf_len = ctypes.wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if not kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(buf_len)):
            return None
        full_path = buf.value
        if not full_path:
            return None
        sep_idx = max(full_path.rfind("\\"), full_path.rfind("/"))
        return full_path[sep_idx + 1 :].lower()
    finally:
        kernel32.CloseHandle(h_proc)


def _matches_keywords(title: str, keywords: list[str]) -> bool:
    if not title:
        return False
    title_lower = title.lower()
    # Avoid matching our own app window whose title may contain "炉石传说" / "炉石"
    if (
        "炉石传说自动分卡助手" in title
        or "自动分卡助手" in title
        or "炉石炼尘炉" in title
        or "自动分解助手" in title
        or "hs-auto-dust" in title_lower
    ):
        return False
    return any(kw.lower() in title_lower for kw in keywords if kw.strip())


def _is_hearthstone_window(hwnd: int, title: str, keywords: list[str]) -> bool:
    """结合标题关键词与进程名判断是否为真正的炉石传说窗口，避免误匹配含 Hearthstone 字样的编辑器/浏览器/文件夹窗口。"""
    if not _matches_keywords(title, keywords):
        return False
    proc_name = _get_window_process_name(hwnd)
    if proc_name is not None:
        return proc_name in _HEARTHSTONE_PROCESS_NAMES
    # 若目标进程权限更高导致无法读取进程名，则回退为仅靠标题匹配
    return True


def find_hearthstone_window(
    keywords: list[str], exclude_hwnd: int | None = None
) -> tuple[int, str, WindowRect] | None:
    """Find the first visible top-level Hearthstone window and its client rect."""
    found: list[tuple[int, str, WindowRect]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        if exclude_hwnd and int(hwnd) == int(exclude_hwnd):
            return True
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        title = get_window_title(hwnd)
        if _is_hearthstone_window(int(hwnd), title, keywords):
            rect = get_client_rect_screen(hwnd)
            if rect and rect.width >= 320 and rect.height >= 240:
                found.append((int(hwnd), title, rect))
                return False
        return True

    user32.EnumWindows(enum_cb, 0)
    return found[0] if found else None


def find_hearthstone_window_handle(
    keywords: list[str],
    exclude_hwnd: int | None = None,
    include_minimized: bool = True,
) -> tuple[int, str, bool] | None:
    """查找炉石传说顶层窗口句柄（优先正常可见窗口，可选包含已最小化窗口）。

    返回 (hwnd, title, is_minimized)，未找到返回 None。
    """
    visible_match: list[tuple[int, str, bool]] = []
    minimized_match: list[tuple[int, str, bool]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        if exclude_hwnd and int(hwnd) == int(exclude_hwnd):
            return True
        if not user32.IsWindowVisible(hwnd):
            return True
        title = get_window_title(hwnd)
        if not _is_hearthstone_window(int(hwnd), title, keywords):
            return True
        if user32.IsIconic(hwnd):
            if include_minimized and not minimized_match:
                minimized_match.append((int(hwnd), title, True))
            return True
        rect = get_client_rect_screen(hwnd)
        if rect and rect.width >= 320 and rect.height >= 240:
            visible_match.append((int(hwnd), title, False))
            return False
        return True

    user32.EnumWindows(enum_cb, 0)
    if visible_match:
        return visible_match[0]
    if minimized_match:
        return minimized_match[0]
    return None


def is_hearthstone_active(
    keywords: list[str], exclude_hwnd: int | None = None
) -> tuple[bool, int, str, WindowRect | None]:
    hwnd, title, rect = get_foreground_window_info()
    if exclude_hwnd and hwnd == exclude_hwnd:
        return False, hwnd, title, rect
    matched = _is_hearthstone_window(hwnd, title, keywords)
    return matched, hwnd, title, rect


def focus_window(hwnd: int) -> bool:
    """Bring a target window to the foreground (restoring it if minimized)."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        fg_hwnd = user32.GetForegroundWindow()
        if fg_hwnd == hwnd:
            return True

        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        target_tid = user32.GetWindowThreadProcessId(hwnd, None)
        cur_tid = kernel32.GetCurrentThreadId()

        attached_fg = False
        attached_target = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            if target_tid and target_tid != cur_tid and target_tid != fg_tid:
                attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))

            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached_target:
                user32.AttachThreadInput(cur_tid, target_tid, False)
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)

        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def compute_virtual_stage(client_rect: WindowRect, ref_aspect: float = REF_ASPECT) -> WindowRect:
    """Compute a centered 16:9 virtual UI stage inside client_rect.

    Hearthstone (Unity fixed-vertical-FOV camera) scales its UI strictly by window
    height across standard aspect ratios (>= 4:3, including 3:2, 16:10, 16:9, 21:9,
    and 32:9); window width only adds or crops side margins. Only when narrower than
    4:3 does it fall back to width-constrained scaling.
    """
    w = max(1, client_rect.width)
    h = max(1, client_rect.height)
    current_aspect = w / h

    if current_aspect >= MIN_HEIGHT_LOCKED_ASPECT:
        stage_h = h
        stage_w = max(1, int(round(stage_h * ref_aspect)))
        stage_x = client_rect.left + (w - stage_w) // 2
        stage_y = client_rect.top
    else:
        stage_h = max(1, int(round(w / MIN_HEIGHT_LOCKED_ASPECT)))
        stage_w = max(1, int(round(stage_h * ref_aspect)))
        stage_x = client_rect.left + (w - stage_w) // 2
        stage_y = client_rect.top + (h - stage_h) // 2

    return WindowRect(left=stage_x, top=stage_y, width=stage_w, height=stage_h)


def rel_to_screen(rel_pos: tuple[float, float] | list[float], stage: WindowRect) -> tuple[int, int]:
    """Convert normalized [0..1] virtual-stage coordinates to absolute screen pixels."""
    rx, ry = float(rel_pos[0]), float(rel_pos[1])
    x = stage.left + int(round(rx * stage.width))
    y = stage.top + int(round(ry * stage.height))
    return (x, y)


def screen_to_rel(screen_pos: tuple[int, int], stage: WindowRect) -> list[float]:
    """Convert absolute screen pixel coordinates to normalized virtual-stage coordinates."""
    rx = (screen_pos[0] - stage.left) / max(1, stage.width)
    ry = (screen_pos[1] - stage.top) / max(1, stage.height)
    return [round(rx, 4), round(ry, 4)]


def get_work_area(hwnd: int | None = None) -> WindowRect:
    """Return the desktop work area (excluding taskbar) for hwnd's monitor, or the primary monitor."""
    if hwnd:
        try:
            hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            if hmon:
                info = _MONITORINFO()
                info.cbSize = ctypes.sizeof(_MONITORINFO)
                if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                    r = info.rcWork
                    w, h = r.right - r.left, r.bottom - r.top
                    if w > 0 and h > 0:
                        return WindowRect(left=r.left, top=r.top, width=w, height=h)
        except Exception:
            pass

    try:
        rect = ctypes.wintypes.RECT()
        if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if w > 0 and h > 0:
                return WindowRect(left=rect.left, top=rect.top, width=w, height=h)
    except Exception:
        pass

    return WindowRect(
        left=0,
        top=0,
        width=max(800, int(user32.GetSystemMetrics(0))),
        height=max(600, int(user32.GetSystemMetrics(1))),
    )


def get_virtual_screen_rect() -> WindowRect:
    """Return the bounding rectangle of the entire multi-monitor virtual desktop."""
    try:
        vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        vw = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        vh = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if vw > 0 and vh > 0:
            return WindowRect(left=vx, top=vy, width=vw, height=vh)
    except Exception:
        pass
    return WindowRect(
        left=0,
        top=0,
        width=max(800, int(user32.GetSystemMetrics(0))),
        height=max(600, int(user32.GetSystemMetrics(1))),
    )


def compute_right_aligned_pos(
    win_w: int,
    win_h: int,
    work_area: WindowRect,
    *,
    anchor: str = "center",
    margin_right: int = 28,
    margin_y: int = 24,
) -> tuple[int, int]:
    """Compute top-left (x, y) to place a window on the right side of work_area."""
    x = max(work_area.left, work_area.right - win_w - margin_right)
    if anchor == "top":
        y = work_area.top + margin_y
    elif anchor == "bottom":
        y = work_area.bottom - win_h - margin_y
    else:
        y = work_area.top + (work_area.height - win_h) // 2
    max_y = max(work_area.top, work_area.bottom - win_h)
    y = max(work_area.top, min(max_y, y))
    return (x, y)
