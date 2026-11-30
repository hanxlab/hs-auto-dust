from __future__ import annotations

import copy
import datetime
import os
import random
import threading
import time
from dataclasses import dataclass
from typing import Callable

import keyboard
import numpy as np
import pyautogui

from core.config import AppConfig
from core.paths import get_logs_dir, is_custom_template_active, resolve_template_path
from core.vision import (
    build_stage_scales,
    compute_card_slots,
    compute_class_bar_change,
    detect_gift_card_red_notice,
    find_image_center,
    get_button_visual_stats,
    get_class_bar_region,
    get_grid_region,
    grab_grayscale_array,
    grab_screen_region,
    load_template,
    match_deck_warning_in_gray,
    read_card_dust_value,
    read_panel_total_dust,
    wait_for_any_image,
    wait_for_image,
)
from core.window import (
    WindowRect,
    compute_virtual_stage,
    find_hearthstone_window,
    find_hearthstone_window_handle,
    focus_window,
    is_hearthstone_active,
    rel_to_screen,
)

try:
    import winsound
except ImportError:
    winsound = None

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0


@dataclass
class EngineStats:
    disenchanted: int = 0
    dust_gained: int = 0
    dust_unknown_cards: int = 0
    skipped: int = 0
    page_turns: int = 0
    current_slot: int = 0
    state: str = "idle"  # idle | countdown | running | stopping | finished | error
    status_text: str = "就绪"
    elapsed_seconds: float = 0.0
    dry_run: bool = False


def reliable_click(
    x: int,
    y: int,
    button: str = "left",
    jitter: int = 3,
    pre_wait: float = 0.02,
    hold_range: tuple[float, float] = (0.04, 0.06),
    post_wait: float = 0.05,
) -> None:
    """Click with slight human-like jitter and hold/settle durations for Unity game reliability."""
    tx = int(x) + random.randint(-jitter, jitter)
    ty = int(y) + random.randint(-jitter, jitter)
    pyautogui.moveTo(tx, ty, duration=random.uniform(0.015, 0.03))
    if pre_wait > 0:
        time.sleep(pre_wait)
    pyautogui.mouseDown(x=tx, y=ty, button=button)
    time.sleep(random.uniform(hold_range[0], hold_range[1]))
    pyautogui.mouseUp(x=tx, y=ty, button=button)
    # Keep cursor over the button briefly so Unity consumes MouseUp inside the button hitbox
    if post_wait > 0:
        time.sleep(post_wait)


def _clamp_to_client(pt: tuple[int, int], client_rect: WindowRect, margin: int = 16) -> tuple[int, int]:
    """Keep a click target safely inside the visible Hearthstone client area."""
    m_x = min(margin, max(1, client_rect.width // 4))
    m_y = min(margin, max(1, client_rect.height // 4))
    x = max(client_rect.left + m_x, min(client_rect.right - m_x, int(pt[0])))
    y = max(client_rect.top + m_y, min(client_rect.bottom - m_y, int(pt[1])))
    return (x, y)


def _compute_safe_hover_point(
    disenchant_pos: tuple[int, int],
    stage: WindowRect,
    client_rect: WindowRect,
) -> tuple[int, int]:
    """在分解按钮正上方生成局部避让坐标，避免软件光标遮挡按钮或底部尘数，也不再将鼠标甩到屏幕左侧。"""
    offset_y = max(90, int(round(0.11 * stage.height)))
    return _clamp_to_client((disenchant_pos[0], disenchant_pos[1] - offset_y), client_rect)


def compute_card_reconciliation(
    actual_delta: int,
    expected_dust: int,
    recorded_clicks: int,
    unit_dust: int | None,
    unknown_clicks: int,
) -> tuple[int, int, int]:
    """根据面板总尘数实际增量计算需要修正的 (dust_delta, card_delta, unknown_delta)。

    - dust_delta: 叠加到 dust_gained（负数表示扣减多计尘数，正数表示补全未知卡尘数）
    - card_delta: 叠加到 disenchanted（负数表示扣减多计张数）
    - unknown_delta: 从 dust_unknown_cards 中消除的未知计数（非负）
    """
    if recorded_clicks <= 0:
        return 0, 0, 0

    if unknown_clicks == 0:
        if 0 <= actual_delta < expected_dust:
            if unit_dust is not None and unit_dust > 0:
                if actual_delta % unit_dust != 0:
                    # 非单卡尘数整数倍时视为 OCR 抖动，避免误扣
                    return 0, 0, 0
                actual_cards = min(recorded_clicks, actual_delta // unit_dust)
                diff_cards = recorded_clicks - actual_cards
                diff_dust = expected_dust - actual_delta
                return -diff_dust, -diff_cards, 0
            diff_dust = expected_dust - actual_delta
            return -diff_dust, 0, 0
        return 0, 0, 0

    if actual_delta == 0:
        return -expected_dust, -recorded_clicks, unknown_clicks
    if 0 < actual_delta <= expected_dust + unknown_clicks * 3200:
        diff_dust = actual_delta - expected_dust
        return diff_dust, 0, unknown_clicks
    return 0, 0, 0


def _is_button_still_enabled(
    enabled_stats: tuple[float, float, float],
    after_stats: tuple[float, float, float],
) -> bool:
    """结合亮度与边框色彩饱和度判断分解按钮是否仍处于可点击状态。"""
    enabled_p95, enabled_mean, enabled_sat = enabled_stats
    after_p95, after_mean, after_sat = after_stats
    if enabled_p95 <= 0:
        return False
    sat_ok = enabled_sat < 30.0 or after_sat >= enabled_sat * 0.55
    return (
        after_p95 >= enabled_p95 - 22.0
        and after_mean >= enabled_mean - 14.0
        and sat_ok
    )


def _make_stage_roi(
    rel_center: list[float] | tuple[float, float],
    pad_left: float,
    pad_right: float,
    pad_top: float,
    pad_bottom: float,
    stage: WindowRect,
    client_rect: WindowRect,
) -> tuple[int, int, int, int]:
    """根据虚拟参考框内的相对锚点与四周容差，生成裁剪到游戏客户区内的识别子区域。"""
    cx, cy = float(rel_center[0]), float(rel_center[1])
    left = max(client_rect.left, stage.left + int(round((cx - pad_left) * stage.width)))
    top = max(client_rect.top, stage.top + int(round((cy - pad_top) * stage.height)))
    right = min(client_rect.right, stage.left + int(round((cx + pad_right) * stage.width)))
    bottom = min(client_rect.bottom, stage.top + int(round((cy + pad_bottom) * stage.height)))
    return (left, top, max(1, right - left), max(1, bottom - top))


def resolve_layout_from_client_rect(cfg: AppConfig, client_rect: WindowRect) -> dict:
    """Resolve all screen coordinates and monitoring regions from a Hearthstone client rect."""
    stage = compute_virtual_stage(client_rect)
    pos_tl = _clamp_to_client(rel_to_screen(cfg.rel_card_top_left, stage), client_rect)
    pos_br = _clamp_to_client(rel_to_screen(cfg.rel_card_bottom_right, stage), client_rect)
    pos_next_page = _clamp_to_client(rel_to_screen(cfg.rel_next_page, stage), client_rect)
    pos_class_bar = _clamp_to_client(rel_to_screen(cfg.rel_class_bar, stage), client_rect)
    slots = compute_card_slots(pos_tl, pos_br, rows=2, cols=4)
    grid_region = get_grid_region(pos_tl, pos_br, stage)
    class_bar_region = get_class_bar_region(pos_tl, pos_br, pos_class_bar, stage)

    # Localized recognition ROIs derived from per-template memorized/default anchor centers
    disenchant_region = _make_stage_roi(
        cfg.rel_disenchant_btn, 0.16, 0.16, 0.11, 0.11, stage, client_rect
    )
    confirm_dialog_region = _make_stage_roi(
        cfg.rel_confirm_btn, 0.20, 0.22, 0.18, 0.24, stage, client_rect
    )
    deck_warning_region = _make_stage_roi(
        cfg.rel_deck_warning, 0.22, 0.22, 0.34, 0.16, stage, client_rect
    )
    uncraftable_region = _make_stage_roi(
        cfg.rel_uncraftable, 0.24, 0.24, 0.12, 0.12, stage, client_rect
    )
    flavor_box_region = _make_stage_roi(
        cfg.rel_gift_notice, 0.13, 0.13, 0.15, 0.15, stage, client_rect
    )
    return {
        "stage": stage,
        "pos_tl": pos_tl,
        "pos_br": pos_br,
        "pos_next_page": pos_next_page,
        "pos_class_bar": pos_class_bar,
        "slots": slots,
        "grid_region": grid_region,
        "class_bar_region": class_bar_region,
        "disenchant_region": disenchant_region,
        "confirm_dialog_region": confirm_dialog_region,
        "deck_warning_region": deck_warning_region,
        "uncraftable_region": uncraftable_region,
        "flavor_box_region": flavor_box_region,
    }


class AutoDustEngine:
    """Decoupled background automation engine with callback hooks for GUI or CLI."""

    def __init__(
        self,
        on_log: Callable[[str, str], None] | None = None,
        on_stats: Callable[[EngineStats], None] | None = None,
        on_finished: Callable[[EngineStats, str], None] | None = None,
        exclude_hwnd: int | None = None,
    ) -> None:
        self._on_log = on_log
        self._on_stats = on_stats
        self._on_finished = on_finished
        self._exclude_hwnd = exclude_hwnd

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._stats = EngineStats()
        self._hotkey_handle = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _log(self, level: str, msg: str) -> None:
        if self._on_log:
            self._on_log(level, msg)

    def _emit_stats(self) -> None:
        if self._on_stats:
            self._on_stats(
                EngineStats(
                    disenchanted=self._stats.disenchanted,
                    dust_gained=self._stats.dust_gained,
                    dust_unknown_cards=self._stats.dust_unknown_cards,
                    skipped=self._stats.skipped,
                    page_turns=self._stats.page_turns,
                    current_slot=self._stats.current_slot,
                    state=self._stats.state,
                    status_text=self._stats.status_text,
                    elapsed_seconds=self._stats.elapsed_seconds,
                    dry_run=self._stats.dry_run,
                )
            )

    def start(self, cfg: AppConfig) -> bool:
        if self.is_running:
            return False
        # Snapshot config so mid-run UI edits cannot race with the worker thread
        cfg_snapshot = copy.deepcopy(cfg)
        self._stop_event.clear()
        self._stats = EngineStats(
            state="countdown",
            status_text="准备启动...",
            dry_run=bool(cfg_snapshot.dry_run),
        )
        self._emit_stats()
        self._thread = threading.Thread(
            target=self._run_worker, args=(cfg_snapshot,), daemon=True
        )
        self._thread.start()
        return True

    def stop(self, reason: str | None = None) -> None:
        if not self._stop_event.is_set():
            if reason:
                self._log("warn", reason)
            self._stats.state = "stopping"
            self._stats.status_text = "正在停止..."
            self._emit_stats()
            self._stop_event.set()

    def join(self, timeout: float = 2.5) -> None:
        """Wait for the worker thread to finish cleanly (e.g. during window close)."""
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)

    def get_stats_snapshot(self) -> EngineStats:
        return EngineStats(
            disenchanted=self._stats.disenchanted,
            dust_gained=self._stats.dust_gained,
            dust_unknown_cards=self._stats.dust_unknown_cards,
            skipped=self._stats.skipped,
            page_turns=self._stats.page_turns,
            current_slot=self._stats.current_slot,
            state=self._stats.state,
            status_text=self._stats.status_text,
            elapsed_seconds=self._stats.elapsed_seconds,
            dry_run=self._stats.dry_run,
        )

    def _interruptible_sleep(self, seconds: float) -> bool:
        return self._stop_event.wait(max(0.0, seconds))

    def _play_finish_sound(self, enabled: bool) -> None:
        if enabled and winsound is not None:
            try:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

    def _save_debug_capture(self, region: tuple[int, int, int, int], tag: str) -> str | None:
        try:
            logs_dir = get_logs_dir()
            os.makedirs(logs_dir, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
            out_path = os.path.join(logs_dir, f"debug_{tag}_{ts}.png")
            grab_screen_region(region).save(out_path)
            return out_path
        except Exception:
            return None

    def _wait_class_bar_bright(
        self,
        class_bar_region: tuple[int, int, int, int],
        base_brightness: float,
        timeout: float = 0.9,
        drop_threshold: float = 10.0,
    ) -> bool:
        """轮询等待顶部职业栏亮度恢复，确认卡牌弹窗遮罩已完全淡出。"""
        deadline = time.monotonic() + max(0.0, timeout)
        while not self._stop_event.is_set():
            cur_b = float(np.mean(grab_grayscale_array(class_bar_region)))
            if cur_b >= base_brightness - drop_threshold:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if self._interruptible_sleep(min(0.05, remaining)):
                return False
        return False

    def _close_card_modal_safely(
        self,
        class_bar_region: tuple[int, int, int, int],
        base_brightness: float,
        *,
        settle_after: float = 0.12,
        drop_threshold: float = 10.0,
    ) -> bool:
        """安全关闭卡牌详情弹窗：仅在确认背景仍暗（弹窗未关闭）时按 ESC，并等待淡出完成，避免列表页误按 ESC 呼出游戏菜单。"""
        cur_b = float(np.mean(grab_grayscale_array(class_bar_region)))
        if cur_b >= base_brightness - drop_threshold:
            return True

        pyautogui.press("esc")
        recovered = self._wait_class_bar_bright(
            class_bar_region,
            base_brightness,
            timeout=1.0,
            drop_threshold=drop_threshold,
        )
        if not recovered and not self._stop_event.is_set():
            recheck_b = float(np.mean(grab_grayscale_array(class_bar_region)))
            if recheck_b < base_brightness - drop_threshold:
                pyautogui.press("esc")
                recovered = self._wait_class_bar_bright(
                    class_bar_region,
                    base_brightness,
                    timeout=0.9,
                    drop_threshold=drop_threshold,
                )
        if settle_after > 0 and not self._stop_event.is_set():
            self._interruptible_sleep(settle_after)
        return recovered

    def _dismiss_confirm_dialog(
        self,
        *,
        confirm_img: np.ndarray,
        confirm_scale: float | None,
        confidence: float,
        confirm_dialog_region: tuple[int, int, int, int],
    ) -> None:
        """通过 ESC 关闭二次确认弹窗：按前确认弹窗仍在，按后轮询等待消失（最多尝试 2 次）。"""
        for _attempt in range(2):
            still_pos, _, _, _ = find_image_center(
                confirm_img,
                confidence=confidence,
                region=confirm_dialog_region,
                cached_scale=confirm_scale,
            )
            if still_pos is None:
                break
            pyautogui.press("esc")
            deadline = time.monotonic() + 0.6
            dismissed = False
            while not self._stop_event.is_set():
                if self._interruptible_sleep(0.08):
                    return
                check_pos, _, _, _ = find_image_center(
                    confirm_img,
                    confidence=confidence,
                    region=confirm_dialog_region,
                    cached_scale=confirm_scale,
                )
                if check_pos is None:
                    dismissed = True
                    break
                if time.monotonic() >= deadline:
                    break
            if dismissed:
                break

    def _run_worker(self, cfg: AppConfig) -> None:
        stop_reason = "运行结束"
        start_ts = time.monotonic()
        try:
            disenchant_path = resolve_template_path("disenchant.png", cfg.language)
            disenchant_img = load_template(disenchant_path)
            if disenchant_img is None:
                self._stats.state = "error"
                self._stats.status_text = "缺少分解按钮模板"
                self._emit_stats()
                self._log("error", "未找到分解按钮模板图 (disenchant.png)，无法启动。")
                stop_reason = "缺少模板文件"
                return

            confirm_action = cfg.confirm_dialog_action
            if confirm_action not in ("confirm", "skip", "ignore"):
                confirm_action = "confirm" if cfg.auto_confirm_dialog else "ignore"

            confirm_img = load_template(resolve_template_path("confirm.png", cfg.language))
            if confirm_img is None:
                self._log(
                    "warn",
                    "未找到确认弹窗模板 (confirm.png)，遇到二次确认弹窗时将无法自动检测或处理。",
                )

            gift_card_img = None
            if cfg.skip_plus_one_dust:
                gift_card_img = load_template(
                    resolve_template_path("gift_card.png", cfg.language)
                )
                if gift_card_img is not None:
                    self._log("info", "已开启免费赠送卡自动跳过保护。")
                else:
                    self._log("warn", "未找到免费赠送卡提示模板 (gift_card.png)，免费赠送卡跳过保护未生效。")

            uncraftable_img = load_template(
                resolve_template_path("uncraftable.png", cfg.language)
            )
            disenchant_is_custom = is_custom_template_active("disenchant.png")
            uncraftable_is_custom = is_custom_template_active("uncraftable.png")
            confirm_is_custom = is_custom_template_active("confirm.png")
            gift_card_is_custom = is_custom_template_active("gift_card.png")

            deck_warning_img = None
            deck_warning_wide_search = True
            if cfg.skip_deck_cards:
                deck_warning_img = load_template(
                    resolve_template_path("deck_warning.png", cfg.language)
                )
                deck_warning_wide_search = is_custom_template_active(
                    "deck_warning.png"
                ) or is_custom_template_active("confirm.png")
                if deck_warning_img is not None:
                    self._log("info", "已开启卡组白名单防误拆保护（检测到套牌使用警告将自动取消并跳过）。")
                else:
                    self._log(
                        "warn",
                        "未找到卡组使用警告模板 (deck_warning.png)，白名单防误拆保护未生效。",
                    )

            # Register global stop hotkey
            stop_key = (cfg.stop_key or "f8").strip().lower()
            try:
                self._hotkey_handle = keyboard.add_hotkey(
                    stop_key,
                    lambda: self.stop(f"检测到停止键 [{stop_key.upper()}]，正在安全停止..."),
                )
            except Exception as exc:
                self._log(
                    "warn",
                    f"全局热键 [{stop_key.upper()}] 注册失败（{exc}），仍可通过点击停止按钮、切出游戏或鼠标甩左上角终止。",
                )

            mode_label = "【演练模式 - 不会实际分解】" if cfg.dry_run else "【正式分解模式】"
            confirm_label = {
                "confirm": "自动确认",
                "skip": "取消并跳过",
                "ignore": "不处理",
            }.get(confirm_action, "自动确认")
            self._log(
                "info",
                f"启动 {mode_label} | 停止键: {stop_key.upper()} | 阈值: {cfg.confidence:.2f} | "
                f"弹窗策略: {confirm_label} | 上限: {cfg.max_count if cfg.max_count > 0 else '不限'}",
            )

            # 默认开始时自动切到炉石窗口（含还原最小化窗口）
            auto_focused = False
            found_hs = find_hearthstone_window_handle(
                cfg.window_keywords,
                exclude_hwnd=self._exclude_hwnd,
                include_minimized=True,
            )
            if found_hs and focus_window(found_hs[0]):
                auto_focused = True
                self._log("info", "已自动将炉石传说窗口置前。")

            # Countdown for user to switch into Hearthstone (shorter if already auto-focused)
            base_countdown = max(1, int(round(cfg.countdown_seconds)))
            countdown = min(base_countdown, 2) if auto_focused else base_countdown
            for sec in range(countdown, 0, -1):
                self._stats.status_text = (
                    f"即将开始 ({sec}s)..." if auto_focused else f"请切回炉石窗口 ({sec}s)..."
                )
                self._emit_stats()
                self._log(
                    "info",
                    f"倒计时 {sec} 秒，{'即将开始扫描...' if auto_focused else '请切换到炉石传说「我的收藏」页面...'}",
                )
                if self._interruptible_sleep(1.0):
                    stop_reason = "启动前已取消"
                    return

            # 扫描前最后确认炉石位于前台
            active_now, _, _, _ = is_hearthstone_active(
                cfg.window_keywords, exclude_hwnd=self._exclude_hwnd
            )
            if not active_now:
                found_hs = find_hearthstone_window_handle(
                    cfg.window_keywords,
                    exclude_hwnd=self._exclude_hwnd,
                    include_minimized=True,
                )
                if found_hs and focus_window(found_hs[0]):
                    if self._interruptible_sleep(0.25):
                        stop_reason = "启动前已取消"
                        return

            self._stats.state = "running"
            self._stats.status_text = "演练扫描中..." if cfg.dry_run else "自动分解中..."
            self._emit_stats()

            slot_idx = 0
            initial_class_bar = None
            disenchant_scale = None
            confirm_scale = None
            deck_warning_scale = None
            gift_card_scale = None
            uncraftable_scale = None
            layout = None
            last_client_rect = None
            consecutive_misses = 0
            debug_shots_saved = 0
            max_debug_shots = 5
            prev_card_total: int | None = None
            prev_card_expected_dust = 0
            prev_card_clicks = 0
            prev_card_unit_dust: int | None = None
            prev_card_unknown = 0

            while not self._stop_event.is_set():
                if not cfg.dry_run and cfg.max_count > 0 and self._stats.disenchanted >= cfg.max_count:
                    stop_reason = f"已达到最大分解上限 ({cfg.max_count} 张)"
                    self._log("success", f"{stop_reason}，自动停止。")
                    break

                active, _hwnd, title, client_rect = is_hearthstone_active(
                    cfg.window_keywords, exclude_hwnd=self._exclude_hwnd
                )
                if not active or client_rect is None:
                    stop_reason = f"已离开炉石传说窗口（当前前台：{title or '未知'}）"
                    self._log("warn", f"{stop_reason}，脚本自动停止。")
                    break

                # Recompute coordinates automatically if window moved or resized
                if layout is None or client_rect != last_client_rect:
                    layout = resolve_layout_from_client_rect(cfg, client_rect)
                    last_client_rect = client_rect
                    stage = layout["stage"]
                    self._log(
                        "info",
                        f"已锁定炉石窗口 ({client_rect.width}×{client_rect.height})，"
                        f"居中参考框 ({stage.width}×{stage.height})。",
                    )
                    # Reset baselines & scale caches if window geometry changed
                    initial_class_bar = None
                    disenchant_scale = None
                    confirm_scale = None
                    deck_warning_scale = None
                    gift_card_scale = None
                    uncraftable_scale = None

                slots = layout["slots"]
                pos_next_page = layout["pos_next_page"]
                grid_region = layout["grid_region"]
                class_bar_region = layout["class_bar_region"]
                disenchant_region = layout["disenchant_region"]
                confirm_dialog_region = layout["confirm_dialog_region"]
                deck_warning_region = layout["deck_warning_region"]
                flavor_box_region = layout["flavor_box_region"]
                search_region = client_rect.as_tuple()

                # Class-switch protection check
                if cfg.stop_on_class_switch:
                    current_class_bar = grab_grayscale_array(class_bar_region)
                    if initial_class_bar is None:
                        initial_class_bar = current_class_bar
                    else:
                        init_brightness = float(np.mean(initial_class_bar))
                        if float(np.mean(current_class_bar)) < init_brightness - 12.0:
                            # 仅等待可能仍在进行的淡出动画，绝不在此处盲按 ESC，防止在列表页误呼出游戏菜单
                            self._wait_class_bar_bright(
                                class_bar_region,
                                init_brightness,
                                timeout=0.65,
                                drop_threshold=12.0,
                            )
                            current_class_bar = grab_grayscale_array(class_bar_region)
                        if self._stop_event.is_set():
                            break

                        class_diff = compute_class_bar_change(current_class_bar, initial_class_bar)
                        cur_brightness = float(np.mean(current_class_bar))
                        if class_diff > cfg.class_switch_threshold and cur_brightness >= init_brightness - 12.0:
                            if self._interruptible_sleep(0.5):
                                break
                            recheck_bar = grab_grayscale_array(class_bar_region)
                            recheck_diff = compute_class_bar_change(recheck_bar, initial_class_bar)
                            recheck_brightness = float(np.mean(recheck_bar))
                            if (
                                recheck_diff > cfg.class_switch_threshold
                                and recheck_brightness >= init_brightness - 12.0
                            ):
                                stop_reason = f"检测到职业切换（变化值 {recheck_diff:.1f}），防误拆自动停止"
                                self._log("success", f"{stop_reason}！")
                                break

                # End of current page -> turn page
                if slot_idx >= len(slots):
                    before_page = grab_grayscale_array(grid_region)
                    reliable_click(pos_next_page[0], pos_next_page[1], button="left", jitter=2)
                    if self._interruptible_sleep(cfg.page_turn_delay):
                        break
                    after_page = grab_grayscale_array(grid_region)

                    if cfg.stop_on_class_switch and initial_class_bar is not None:
                        after_class_bar = grab_grayscale_array(class_bar_region)
                        class_diff = compute_class_bar_change(after_class_bar, initial_class_bar)
                        if class_diff > cfg.class_switch_threshold:
                            stop_reason = f"翻页后检测到职业切换（变化值 {class_diff:.1f}），本职业已扫完"
                            self._log("success", f"{stop_reason}，自动停止！")
                            break

                    page_diff = float(np.mean(np.abs(after_page - before_page)))
                    if page_diff < 2.0:
                        stop_reason = "已到达最后一页，全部扫描完成"
                        self._log("success", f"{stop_reason}！")
                        break

                    self._stats.page_turns += 1
                    slot_idx = 0
                    self._stats.current_slot = 1
                    self._emit_stats()
                    self._log("info", f"--- 已翻到下一页（第 {self._stats.page_turns} 次翻页）---")
                    continue

                self._stats.current_slot = slot_idx + 1
                self._emit_stats()
                card_x, card_y = slots[slot_idx]
                before_click_brightness = float(np.mean(grab_grayscale_array(class_bar_region)))

                # 1. Right-click card slot to open detail view
                reliable_click(card_x, card_y, button="right")

                # 2. Wait for Disenchant button (or "无法制作" banner for fast skip) within localized ROIs
                stage_h = layout["stage"].height
                disenchant_extra_scales = build_stage_scales(
                    stage_h, prefer_native=disenchant_is_custom
                )
                uncraftable_extra_scales = build_stage_scales(
                    stage_h,
                    prefer_native=uncraftable_is_custom,
                    hint_scales=(
                        [disenchant_scale]
                        if (not disenchant_is_custom and not uncraftable_is_custom)
                        else None
                    ),
                )
                watch_templates: list[tuple[str, np.ndarray, float | None]] = [
                    ("disenchant", disenchant_img, disenchant_scale)
                ]
                watch_options: dict[str, dict] = {
                    "disenchant": {
                        "region": disenchant_region,
                        "extra_scales": disenchant_extra_scales,
                    },
                }
                if uncraftable_img is not None:
                    watch_templates.append(("uncraftable", uncraftable_img, uncraftable_scale))
                    # 宁可漏检走超时跳过，绝不误杀可分解卡：
                    # 粗匹配放宽至 0.65 以兼容不同分辨率降采样量化误差，再通过局部全分辨率微调缩放 + 高阈值核验把关
                    watch_options["uncraftable"] = {
                        "confidence": min(cfg.confidence, 0.65),
                        "full_res_confidence": max(cfg.confidence + 0.05, 0.80),
                        "region": layout["uncraftable_region"],
                        "verify_full_res": True,
                        "extra_scales": uncraftable_extra_scales,
                    }

                hit_name, hit_pos, hit_score, hit_scale, _, best_scores = wait_for_any_image(
                    watch_templates,
                    timeout=cfg.disenchant_wait_timeout,
                    confidence=cfg.confidence,
                    stop_event=self._stop_event,
                    region=search_region,
                    per_template_options=watch_options,
                )
                if self._stop_event.is_set():
                    break

                if hit_name == "uncraftable":
                    # 仅在高置信度清晰命中时锁定缓存缩放，避免偶发动画中间帧锁错倍率导致后续漏检
                    if hit_score >= 0.84:
                        uncraftable_scale = hit_scale
                    consecutive_misses = 0
                    self._stats.skipped += 1
                    self._emit_stats()
                    self._log(
                        "info",
                        f"[跳过] 第 {slot_idx + 1} 格无法分解（检测到「无法制作」，相似度 {hit_score:.2f}）",
                    )
                    self._close_card_modal_safely(
                        class_bar_region, before_click_brightness, settle_after=0.10
                    )
                    slot_idx += 1
                    if self._stop_event.is_set():
                        break
                    continue

                disenchant_pos = hit_pos if hit_name == "disenchant" else None
                disenchant_score = hit_score if hit_name == "disenchant" else best_scores.get("disenchant", 0.0)
                best_scale = hit_scale if hit_name == "disenchant" else disenchant_scale

                if disenchant_pos is None and disenchant_scale is not None and not self._stop_event.is_set():
                    # Fallback full-scale search in case cached scale drifted or became stale
                    fb_pos, fb_score, fb_scale, _ = find_image_center(
                        disenchant_img,
                        confidence=cfg.confidence,
                        region=disenchant_region,
                        cached_scale=None,
                        extra_scales=disenchant_extra_scales,
                    )
                    if fb_pos is not None:
                        disenchant_pos = fb_pos
                        disenchant_score = fb_score
                        best_scale = fb_scale
                        disenchant_scale = fb_scale
                if self._stop_event.is_set():
                    break

                if (
                    disenchant_pos is None
                    and uncraftable_img is not None
                    and uncraftable_scale is not None
                    and not self._stop_event.is_set()
                ):
                    # 若详情弹窗确已打开但缓存倍率未命中，执行单帧无缓存兜底以自动修复过期倍率
                    cur_b = float(np.mean(grab_grayscale_array(class_bar_region)))
                    if cur_b < before_click_brightness - 10.0:
                        fb_uc_name, _, fb_uc_score, fb_uc_scale, _, _ = wait_for_any_image(
                            [("uncraftable", uncraftable_img, None)],
                            timeout=0.0,
                            confidence=cfg.confidence,
                            stop_event=self._stop_event,
                            region=search_region,
                            per_template_options={"uncraftable": watch_options["uncraftable"]},
                        )
                        if fb_uc_name == "uncraftable":
                            uncraftable_scale = fb_uc_scale if fb_uc_score >= 0.84 else None
                            consecutive_misses = 0
                            self._stats.skipped += 1
                            self._emit_stats()
                            self._log(
                                "info",
                                f"[跳过] 第 {slot_idx + 1} 格无法分解（检测到「无法制作」，相似度 {fb_uc_score:.2f}）",
                            )
                            self._close_card_modal_safely(
                                class_bar_region, before_click_brightness, settle_after=0.10
                            )
                            slot_idx += 1
                            if self._stop_event.is_set():
                                break
                            continue

                if disenchant_pos is None:
                    consecutive_misses += 1
                    self._stats.skipped += 1
                    self._emit_stats()
                    self._log(
                        "info",
                        f"[跳过] 第 {slot_idx + 1} 格不可分解或为空槽（相似度 {disenchant_score:.2f} < {cfg.confidence:.2f}）",
                    )
                    if (
                        cfg.save_debug_screenshots
                        and debug_shots_saved < max_debug_shots
                        and (disenchant_score >= 0.45 or consecutive_misses == 3)
                    ):
                        saved = self._save_debug_capture(
                            search_region, f"miss_slot{slot_idx + 1}"
                        )
                        if saved:
                            debug_shots_saved += 1
                            self._log("warn", f"[调试] 已保存识别失败现场截图：{saved}")

                    # 仅在确认背景变暗（确实打开了卡牌弹窗）时按 ESC 并等待淡出，避免空槽误按 ESC 弹出游戏菜单
                    self._close_card_modal_safely(
                        class_bar_region, before_click_brightness, settle_after=0.12
                    )
                    slot_idx += 1
                    if self._stop_event.is_set():
                        break
                    continue

                consecutive_misses = 0

                # 3. Wait for slide-in animation to settle and re-locate button;
                # only lock disenchant_scale after animation settles to avoid caching a mid-animation scale.
                if self._interruptible_sleep(0.14):
                    break
                settled_pos, _, settled_scale, _ = find_image_center(
                    disenchant_img,
                    confidence=cfg.confidence,
                    region=disenchant_region,
                    cached_scale=disenchant_scale,
                    extra_scales=disenchant_extra_scales,
                )
                if settled_pos is None and disenchant_scale is not None:
                    settled_pos, _, settled_scale, _ = find_image_center(
                        disenchant_img,
                        confidence=cfg.confidence,
                        region=disenchant_region,
                        cached_scale=None,
                        extra_scales=disenchant_extra_scales,
                    )
                if settled_pos is not None:
                    disenchant_pos = settled_pos
                    disenchant_scale = settled_scale
                elif disenchant_scale is None:
                    disenchant_scale = best_scale

                # Read per-card +N dust value from the green bar below Disenchant button
                card_dust = read_card_dust_value(
                    disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                )

                # Free gift card protection (3 independent safeguards: +1 dust, template match, red notice text)
                if cfg.skip_plus_one_dust:
                    gift_skip_reason: str | None = None

                    if card_dust == 1:
                        gift_skip_reason = "分解仅 +1 尘"

                    if gift_skip_reason is None and gift_card_img is not None:
                        gift_extra_scales = build_stage_scales(
                            stage_h, prefer_native=gift_card_is_custom
                        )
                        gift_conf = min(cfg.confidence, 0.65)
                        gift_pos, gift_score, hit_gift_scale, _ = find_image_center(
                            gift_card_img,
                            confidence=gift_conf,
                            region=flavor_box_region,
                            cached_scale=gift_card_scale,
                            extra_scales=gift_extra_scales,
                        )
                        if gift_pos is None and gift_card_scale is not None:
                            gift_pos, gift_score, hit_gift_scale, _ = find_image_center(
                                gift_card_img,
                                confidence=gift_conf,
                                region=flavor_box_region,
                                cached_scale=None,
                                extra_scales=gift_extra_scales,
                            )
                        if gift_pos is not None:
                            gift_card_scale = hit_gift_scale
                            gift_skip_reason = f"模板匹配相似度 {gift_score:.2f}"

                    if gift_skip_reason is None:
                        red_hit, red_ratio = detect_gift_card_red_notice(
                            layout["flavor_box_region"]
                        )
                        if red_hit:
                            gift_skip_reason = f"检测到说明框红色赠送提示 ({red_ratio * 100:.2f}%)"

                    if gift_skip_reason is not None:
                        self._stats.skipped += 1
                        self._emit_stats()
                        self._log(
                            "info",
                            f"[跳过] 第 {slot_idx + 1} 格为免费赠送卡（{gift_skip_reason}）",
                        )
                        self._close_card_modal_safely(
                            class_bar_region, before_click_brightness, settle_after=0.10
                        )
                        slot_idx += 1
                        if self._stop_event.is_set():
                            break
                        continue

                # Dry-run mode: hover on Disenchant button without clicking, then advance slot
                if cfg.dry_run:
                    pyautogui.moveTo(disenchant_pos[0], disenchant_pos[1], duration=0.12)
                    dust_hint = f"，预计 +{card_dust} 尘" if card_dust is not None else ""
                    self._log(
                        "success",
                        f"[演练] 第 {slot_idx + 1} 格识别到「分解」按钮（相似度 {disenchant_score:.2f}{dust_hint}，未实际点击）",
                    )
                    if self._interruptible_sleep(0.45):
                        break
                    self._close_card_modal_safely(
                        class_bar_region, before_click_brightness, settle_after=0.12
                    )
                    slot_idx += 1
                    if self._stop_event.is_set():
                        break
                    continue

                # Cross-check previous card's actual dust arrival using bottom panel total dust
                cur_panel_total = read_panel_total_dust(
                    disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                )
                if prev_card_total is not None and cur_panel_total is not None:
                    actual_delta = cur_panel_total - prev_card_total
                    dust_adj, card_adj, unk_adj = compute_card_reconciliation(
                        actual_delta=actual_delta,
                        expected_dust=prev_card_expected_dust,
                        recorded_clicks=prev_card_clicks,
                        unit_dust=prev_card_unit_dust,
                        unknown_clicks=prev_card_unknown,
                    )
                    if dust_adj != 0 or card_adj != 0 or unk_adj != 0:
                        self._stats.dust_gained = max(0, self._stats.dust_gained + dust_adj)
                        self._stats.disenchanted = max(0, self._stats.disenchanted + card_adj)
                        if unk_adj > 0:
                            self._stats.dust_unknown_cards = max(
                                0, self._stats.dust_unknown_cards - unk_adj
                            )
                        self._emit_stats()
                        if card_adj < 0 or dust_adj < 0:
                            adj_parts = []
                            if card_adj < 0:
                                adj_parts.append(f"{card_adj} 张")
                            if dust_adj < 0:
                                adj_parts.append(f"{dust_adj} 尘")
                            self._log(
                                "info",
                                f"[校准] 上一格实际到账 +{actual_delta} 尘（已修正 {' / '.join(adj_parts)}）。",
                            )
                    prev_card_total = None
                    prev_card_expected_dust = 0
                    prev_card_clicks = 0
                    prev_card_unit_dust = None
                    prev_card_unknown = 0

                # Move cursor off Disenchant button only when it is actually near the button
                safe_hover_pos = _compute_safe_hover_point(
                    disenchant_pos, layout["stage"], client_rect
                )
                cur_mx, cur_my = pyautogui.position()
                if (
                    abs(cur_mx - disenchant_pos[0])
                    < max(120, int(round(0.12 * layout["stage"].width)))
                    and abs(cur_my - disenchant_pos[1])
                    < max(90, int(round(0.10 * layout["stage"].height)))
                ):
                    pyautogui.moveTo(safe_hover_pos[0], safe_hover_pos[1], duration=0.015)
                    if self._interruptible_sleep(0.03):
                        break
                enabled_stats = get_button_visual_stats(
                    disenchant_pos, disenchant_img, disenchant_scale
                )

                same_card_clicks = 0
                card_expected_dust = 0
                card_unknown_clicks = 0
                combo_retries = 0
                max_same_card_clicks = 15
                skipped_by_confirm = False
                stop_for_ignored_confirm = False
                while not self._stop_event.is_set() and same_card_clicks < max_same_card_clicks:
                    if cfg.max_count > 0 and self._stats.disenchanted >= cfg.max_count:
                        break

                    reliable_click(disenchant_pos[0], disenchant_pos[1], button="left")

                    confirmed = False
                    confirm_failed = False
                    confirm_extra_scales = build_stage_scales(
                        stage_h, prefer_native=confirm_is_custom
                    )
                    if confirm_img is not None:
                        confirm_pos, _, hit_confirm_scale, _ = wait_for_image(
                            confirm_img,
                            timeout=cfg.confirm_wait_timeout,
                            confidence=cfg.confidence,
                            stop_event=self._stop_event,
                            region=confirm_dialog_region,
                            cached_scale=confirm_scale,
                            extra_scales=confirm_extra_scales,
                        )
                        if self._stop_event.is_set():
                            break
                        if confirm_pos is not None:
                            popup_settled = False
                            settled_confirm_pos = None
                            settled_confirm_scale = None
                            # 白名单防误拆：通过连续帧差确认弹窗动画停稳后，复用清晰帧执行两阶段极速高准检测
                            if cfg.skip_deck_cards and deck_warning_img is not None:
                                if self._interruptible_sleep(0.15):
                                    break
                                popup_settled = True

                                # 将搜索区下沿裁在确认按钮上沿之上，排除底部亮金按钮干扰亮字裁剪，
                                # 上沿保留高弹窗空间，完整覆盖多套牌使用警告。
                                est_btn_scale = float(confirm_scale or hit_confirm_scale or 1.0)
                                btn_half_h = max(20, int(round(confirm_img.shape[0] * est_btn_scale * 0.55)))
                                dw_left, dw_top, dw_w, dw_h = deck_warning_region
                                dw_bottom = max(
                                    dw_top + 60,
                                    min(client_rect.bottom, int(confirm_pos[1]) - btn_half_h),
                                )
                                active_dw_region = (
                                    dw_left,
                                    dw_top,
                                    dw_w,
                                    max(1, dw_bottom - dw_top),
                                )

                                # 动态等待弹窗动画停稳：连续两帧像素平均差 < 1.2 即证明弹窗已完全静止
                                prev_dw_frame = np.asarray(
                                    grab_screen_region(active_dw_region).convert("L"),
                                    dtype=np.uint8,
                                )
                                cur_dw_frame = prev_dw_frame
                                popup_is_static = False
                                for _wait_i in range(4):
                                    if self._interruptible_sleep(0.055):
                                        break
                                    cur_dw_frame = np.asarray(
                                        grab_screen_region(active_dw_region).convert("L"),
                                        dtype=np.uint8,
                                    )
                                    frame_diff = float(
                                        np.mean(
                                            np.abs(
                                                cur_dw_frame.astype(np.int16)
                                                - prev_dw_frame.astype(np.int16)
                                            )
                                        )
                                    )
                                    if frame_diff < 1.2:
                                        popup_is_static = True
                                        break
                                    prev_dw_frame = cur_dw_frame

                                if self._stop_event.is_set():
                                    break

                                dw_conf = min(cfg.confidence, 0.72)
                                dw_extra_scales = build_stage_scales(
                                    stage_h,
                                    hint_scales=[confirm_scale, hit_confirm_scale],
                                )

                                dw_pos = None
                                dw_score = 0.0
                                hit_dw_scale = deck_warning_scale
                                # 弹窗已确认静止时仅需 1 次检测；若极端卡顿仍在动则最多补复核 1 帧
                                max_dw_checks = (
                                    1
                                    if (popup_is_static or confirm_action != "confirm")
                                    else 2
                                )
                                for dw_round in range(max_dw_checks):
                                    if dw_round > 0:
                                        if self._interruptible_sleep(0.12):
                                            break
                                        cur_dw_frame = np.asarray(
                                            grab_screen_region(active_dw_region).convert("L"),
                                            dtype=np.uint8,
                                        )
                                    use_cached = deck_warning_scale if dw_round == 0 else None
                                    r_pos, r_score, r_scale = match_deck_warning_in_gray(
                                        cur_dw_frame,
                                        deck_warning_img,
                                        confidence=dw_conf,
                                        offset_x=active_dw_region[0],
                                        offset_y=active_dw_region[1],
                                        cached_scale=use_cached,
                                        extra_scales=dw_extra_scales,
                                        wide_search=deck_warning_wide_search,
                                    )
                                    if r_pos is None and use_cached is not None:
                                        r_pos, r_score, r_scale = match_deck_warning_in_gray(
                                            cur_dw_frame,
                                            deck_warning_img,
                                            confidence=dw_conf,
                                            offset_x=active_dw_region[0],
                                            offset_y=active_dw_region[1],
                                            cached_scale=None,
                                            extra_scales=dw_extra_scales,
                                            wide_search=deck_warning_wide_search,
                                        )
                                    if r_score > dw_score:
                                        dw_score = r_score
                                    if r_pos is not None:
                                        dw_pos = r_pos
                                        dw_score = r_score
                                        hit_dw_scale = r_scale
                                        break

                                if self._stop_event.is_set():
                                    break
                                if dw_pos is not None:
                                    deck_warning_scale = hit_dw_scale
                                    self._dismiss_confirm_dialog(
                                        confirm_img=confirm_img,
                                        confirm_scale=confirm_scale,
                                        confidence=cfg.confidence,
                                        confirm_dialog_region=confirm_dialog_region,
                                    )
                                    skipped_by_confirm = True
                                    self._stats.skipped += 1
                                    self._emit_stats()
                                    self._log(
                                        "warn",
                                        f"[白名单保护] 第 {slot_idx + 1} 格卡牌正在套牌中使用（相似度 {dw_score:.2f}），已自动取消并跳过。",
                                    )
                                    break
                                elif (
                                    cfg.save_debug_screenshots
                                    and debug_shots_saved < max_debug_shots
                                    and dw_score >= 0.45
                                ):
                                    saved = self._save_debug_capture(
                                        active_dw_region, f"deck_warn_miss_slot{slot_idx + 1}"
                                    )
                                    if saved:
                                        debug_shots_saved += 1
                                        self._log(
                                            "warn",
                                            f"[调试] 二次确认未命中套牌警告（最高相似度 {dw_score:.2f}），已保存现场截图：{saved}",
                                        )

                            if confirm_action == "ignore":
                                stop_for_ignored_confirm = True
                                stop_reason = (
                                    f"第 {slot_idx + 1} 格触发二次确认弹窗（策略为不处理），已保留弹窗并自动停止"
                                )
                                self._log("warn", f"[停止] {stop_reason}。")
                                break
                            elif confirm_action == "skip":
                                if not popup_settled and self._interruptible_sleep(0.18):
                                    break
                                self._dismiss_confirm_dialog(
                                    confirm_img=confirm_img,
                                    confirm_scale=settled_confirm_scale or confirm_scale,
                                    confidence=cfg.confidence,
                                    confirm_dialog_region=confirm_dialog_region,
                                )
                                skipped_by_confirm = True
                                self._stats.skipped += 1
                                self._emit_stats()
                                self._log(
                                    "warn",
                                    f"[跳过] 第 {slot_idx + 1} 格触发二次确认弹窗，已自动取消并跳过。",
                                )
                                break
                            else:
                                # Wait for popup scale-in animation to finish, then re-locate
                                # the settled Confirm button so we don't click a mid-animation offset.
                                if settled_confirm_pos is None:
                                    if not popup_settled and self._interruptible_sleep(0.25):
                                        break
                                    settled_confirm_pos, _, settled_confirm_scale, _ = find_image_center(
                                        confirm_img,
                                        confidence=cfg.confidence,
                                        region=confirm_dialog_region,
                                        cached_scale=confirm_scale,
                                        extra_scales=confirm_extra_scales,
                                    )
                                    if settled_confirm_pos is None and confirm_scale is not None:
                                        settled_confirm_pos, _, settled_confirm_scale, _ = find_image_center(
                                            confirm_img,
                                            confidence=cfg.confidence,
                                            region=confirm_dialog_region,
                                            cached_scale=None,
                                            extra_scales=confirm_extra_scales,
                                        )
                                if settled_confirm_pos is not None:
                                    confirm_pos = settled_confirm_pos
                                    confirm_scale = settled_confirm_scale
                                else:
                                    confirm_scale = hit_confirm_scale

                                # Click and verify popup dismissed (retry if animation/focus ate the click)
                                for attempt in range(3):
                                    reliable_click(
                                        confirm_pos[0],
                                        confirm_pos[1],
                                        button="left",
                                        jitter=2,
                                        pre_wait=0.06,
                                        hold_range=(0.06, 0.08),
                                        post_wait=0.08,
                                    )
                                    pyautogui.moveTo(
                                        safe_hover_pos[0], safe_hover_pos[1], duration=0.02
                                    )
                                    if self._interruptible_sleep(0.22):
                                        break
                                    still_pos, _, retry_scale, _ = find_image_center(
                                        confirm_img,
                                        confidence=cfg.confidence,
                                        region=confirm_dialog_region,
                                        cached_scale=None if attempt >= 1 else confirm_scale,
                                        extra_scales=confirm_extra_scales,
                                    )
                                    if still_pos is None:
                                        confirmed = True
                                        break
                                    confirm_pos = still_pos
                                    confirm_scale = retry_scale

                                if self._stop_event.is_set():
                                    break
                                if not confirmed:
                                    confirm_failed = True
                                    self._dismiss_confirm_dialog(
                                        confirm_img=confirm_img,
                                        confirm_scale=confirm_scale,
                                        confidence=cfg.confidence,
                                        confirm_dialog_region=confirm_dialog_region,
                                    )
                                    self._stats.skipped += 1
                                    self._emit_stats()
                                    self._log(
                                        "warn",
                                        f"[提示] 第 {slot_idx + 1} 格二次确认弹窗多次点击未关闭"
                                        f"（坐标 {confirm_pos}，缩放 {confirm_scale}），已取消并跳过该格。",
                                    )
                                    skipped_by_confirm = True
                                    break

                    if confirm_failed or stop_for_ignored_confirm:
                        break

                    # Move cursor just above the Disenchant button so Hearthstone's bright software cursor
                    # does not cover the button or trigger hover highlights during detection.
                    if not confirmed:
                        pyautogui.moveTo(safe_hover_pos[0], safe_hover_pos[1], duration=0.015)
                    # 二次确认弹窗关闭后，炉石需要更长时间完成遮罩淡出、碎裂动画与按钮解锁，
                    # 否则紧接着连拆下一张时点击会被吞掉。
                    settle_wait = random.uniform(0.78, 0.92) if confirmed else random.uniform(0.32, 0.40)
                    if self._interruptible_sleep(settle_wait):
                        break

                    # For combo clicks (2nd+ click on same card), verify total dust actually increased
                    # before counting, preventing disabled-button clicks from over-counting.
                    if (
                        same_card_clicks >= 1
                        and cur_panel_total is not None
                        and card_dust is not None
                    ):
                        expected_after = cur_panel_total + (same_card_clicks + 1) * card_dust
                        after_total = read_panel_total_dust(
                            disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                        )
                        if after_total is not None and after_total < expected_after:
                            if self._interruptible_sleep(0.28):
                                break
                            recheck_total = read_panel_total_dust(
                                disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                            )
                            if recheck_total is not None:
                                after_total = recheck_total
                        if (
                            after_total is not None
                            and after_total <= cur_panel_total + same_card_clicks * card_dust
                        ):
                            # 若按钮仍亮着，说明刚才那次连拆点击被动画/解锁冷却吞掉，补等后重试 1 次而非直接关弹窗
                            retry_stats = get_button_visual_stats(
                                disenchant_pos, disenchant_img, disenchant_scale
                            )
                            if combo_retries < 1 and _is_button_still_enabled(enabled_stats, retry_stats):
                                combo_retries += 1
                                if self._interruptible_sleep(0.35):
                                    break
                                continue
                            break

                    combo_retries = 0
                    self._stats.disenchanted += 1
                    same_card_clicks += 1
                    if card_dust is not None:
                        self._stats.dust_gained += card_dust
                        card_expected_dust += card_dust
                        dust_tag = f" (+{card_dust} 尘)"
                    else:
                        self._stats.dust_unknown_cards += 1
                        card_unknown_clicks += 1
                        dust_tag = ""
                    self._emit_stats()
                    confirm_tag = "（已点确认）" if confirmed else ""
                    combo_tag = f"（连拆第 {same_card_clicks} 张）" if same_card_clicks > 1 else ""
                    self._log(
                        "success",
                        f"[{self._stats.disenchanted}] 第 {slot_idx + 1} 格分解完成{dust_tag} {combo_tag}{confirm_tag}",
                    )

                    if cfg.max_count > 0 and self._stats.disenchanted >= cfg.max_count:
                        break

                    after_stats = get_button_visual_stats(
                        disenchant_pos, disenchant_img, disenchant_scale
                    )
                    if not _is_button_still_enabled(enabled_stats, after_stats):
                        break

                    # 若刚点过确认弹窗且还要连拆下一张，确认前一张尘数已结算再点下一张，避免动画期间点击被吞
                    if confirmed and cur_panel_total is not None and card_dust is not None:
                        expected_cur = cur_panel_total + same_card_clicks * card_dust
                        settled_total = read_panel_total_dust(
                            disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                        )
                        if settled_total is not None and settled_total < expected_cur:
                            if self._interruptible_sleep(0.35):
                                break

                # Immediate in-card reconciliation before closing detail view so the last card
                # of a run is also verified without waiting for a subsequent card.
                reconciled_in_card = False
                if (
                    not self._stop_event.is_set()
                    and same_card_clicks > 0
                    and cur_panel_total is not None
                    and card_dust is not None
                    and card_unknown_clicks == 0
                ):
                    end_total = read_panel_total_dust(
                        disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                    )
                    if end_total is not None:
                        actual_delta = end_total - cur_panel_total
                        if actual_delta == card_expected_dust:
                            reconciled_in_card = True
                        elif 0 <= actual_delta < card_expected_dust:
                            if not self._interruptible_sleep(0.25):
                                recheck_total = read_panel_total_dust(
                                    disenchant_pos, disenchant_img, disenchant_scale, stage_height=stage_h
                                )
                                if recheck_total is not None:
                                    actual_delta = recheck_total - cur_panel_total
                            if actual_delta == card_expected_dust:
                                reconciled_in_card = True
                            elif (actual_delta > 0 or same_card_clicks > 1) and actual_delta < card_expected_dust:
                                dust_adj, card_adj, _ = compute_card_reconciliation(
                                    actual_delta=actual_delta,
                                    expected_dust=card_expected_dust,
                                    recorded_clicks=same_card_clicks,
                                    unit_dust=card_dust,
                                    unknown_clicks=0,
                                )
                                if dust_adj != 0 or card_adj != 0:
                                    self._stats.dust_gained = max(
                                        0, self._stats.dust_gained + dust_adj
                                    )
                                    self._stats.disenchanted = max(
                                        0, self._stats.disenchanted + card_adj
                                    )
                                    self._emit_stats()
                                    adj_parts = []
                                    if card_adj < 0:
                                        adj_parts.append(f"{card_adj} 张")
                                    if dust_adj < 0:
                                        adj_parts.append(f"{dust_adj} 尘")
                                    self._log(
                                        "info",
                                        f"[校准] 本格实际到账 +{actual_delta} 尘（已修正 {' / '.join(adj_parts)}）。",
                                    )
                                    reconciled_in_card = True

                if same_card_clicks > 0 and cur_panel_total is not None and not reconciled_in_card:
                    prev_card_total = cur_panel_total
                    prev_card_expected_dust = card_expected_dust
                    prev_card_clicks = same_card_clicks
                    prev_card_unit_dust = card_dust
                    prev_card_unknown = card_unknown_clicks
                elif same_card_clicks > 0:
                    prev_card_total = None
                    prev_card_expected_dust = 0
                    prev_card_clicks = 0
                    prev_card_unit_dust = None
                    prev_card_unknown = 0

                if stop_for_ignored_confirm or self._stop_event.is_set():
                    break

                # Close card preview via ESC only if modal is still open; advance slot_idx if skipped by confirm dialog
                self._close_card_modal_safely(
                    class_bar_region,
                    before_click_brightness,
                    settle_after=0.18 if skipped_by_confirm else 0.0,
                )
                if self._stop_event.is_set():
                    break
                if skipped_by_confirm:
                    slot_idx += 1
                else:
                    wait_sec = max(0.25, cfg.post_disenchant_delay - 0.2) + random.uniform(0.05, 0.2)
                    if self._interruptible_sleep(wait_sec):
                        break

        except pyautogui.FailSafeException:
            stop_reason = "触发鼠标左上角紧急停止（FailSafe）"
            self._log("warn", stop_reason)
        except Exception as exc:
            stop_reason = f"运行异常：{exc}"
            self._stats.state = "error"
            self._log("error", stop_reason)
        finally:
            if self._hotkey_handle is not None:
                try:
                    keyboard.remove_hotkey(self._hotkey_handle)
                except Exception:
                    pass
                self._hotkey_handle = None

            if self._stats.state != "error":
                self._stats.state = "finished"
            self._stats.elapsed_seconds = max(0.0, time.monotonic() - start_ts)
            self._stats.status_text = stop_reason
            self._emit_stats()
            self._log(
                "info",
                f"运行结束：共分解 {self._stats.disenchanted} 张，获得奥术之尘 +{self._stats.dust_gained:,}，跳过 {self._stats.skipped} 格，翻页 {self._stats.page_turns} 次。",
            )
            self._play_finish_sound(True)
            if self._on_finished:
                self._on_finished(
                    EngineStats(
                        disenchanted=self._stats.disenchanted,
                        dust_gained=self._stats.dust_gained,
                        dust_unknown_cards=self._stats.dust_unknown_cards,
                        skipped=self._stats.skipped,
                        page_turns=self._stats.page_turns,
                        current_slot=self._stats.current_slot,
                        state=self._stats.state,
                        status_text=self._stats.status_text,
                        elapsed_seconds=self._stats.elapsed_seconds,
                        dry_run=self._stats.dry_run,
                    ),
                    stop_reason,
                )
