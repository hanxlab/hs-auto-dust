from __future__ import annotations

import os
import threading
import time

import cv2
import numpy as np
from PIL import Image, ImageGrab

from core.paths import get_digit_templates_dir
from core.window import WindowRect, get_virtual_screen_rect

# Multi-scale template matching ratios (cached after first hit for ~10ms lookup)
MATCH_SCALES = [1.0, 0.75, 0.5, 1.25, 1.33, 1.5, 0.8, 0.67, 0.9, 1.1, 1.2, 1.4]
DOWNSCALE = 0.5

# Valid single-card disenchant dust values in Hearthstone (normal, golden, full-refund, gift)
VALID_CARD_DUST_VALUES = frozenset({1, 5, 20, 40, 50, 100, 400, 800, 1600, 3200})

_DIGIT_TEMPLATES_CACHE: dict[str, np.ndarray] | None = None


def load_template(path: str | None) -> np.ndarray | None:
    """Load a template image as grayscale numpy array (supports Unicode Windows paths)."""
    if not path or not os.path.isfile(path):
        return None
    with Image.open(path) as img:
        return np.asarray(img.convert("L"), dtype=np.uint8)


def compute_card_slots(
    top_left: tuple[int, int], bottom_right: tuple[int, int], rows: int = 2, cols: int = 4
) -> list[tuple[int, int]]:
    """Interpolate all 2x4 card slot centers from slot 1 (top-left) and slot 8 (bottom-right)."""
    x0, y0 = top_left
    x1, y1 = bottom_right
    slots: list[tuple[int, int]] = []
    for r in range(rows):
        y = round(y0 + (y1 - y0) * r / (rows - 1)) if rows > 1 else y0
        for c in range(cols):
            x = round(x0 + (x1 - x0) * c / (cols - 1)) if cols > 1 else x0
            slots.append((x, y))
    return slots


def grab_screen_region(region: tuple[int, int, int, int] | None = None) -> Image.Image:
    """Capture a screen region across all monitors (supports negative/secondary monitor coords)."""
    if region is None:
        return ImageGrab.grab(all_screens=True)
    left, top, width, height = region
    bbox = (int(left), int(top), int(left) + max(1, int(width)), int(top) + max(1, int(height)))
    return ImageGrab.grab(bbox=bbox, all_screens=True)


def get_grid_region(
    top_left: tuple[int, int], bottom_right: tuple[int, int], stage: WindowRect
) -> tuple[int, int, int, int]:
    """Return (left, top, width, height) covering the card grid for page-turn diff detection."""
    pad = max(16, int(round(stage.height * (40 / 1440.0))))
    vrect = get_virtual_screen_rect()
    left = max(vrect.left, min(top_left[0], bottom_right[0]) - pad)
    top = max(vrect.top, min(top_left[1], bottom_right[1]) - pad)
    right = min(vrect.right, max(top_left[0], bottom_right[0]) + pad)
    bottom = min(vrect.bottom, max(top_left[1], bottom_right[1]) + pad)
    return (left, top, max(1, right - left), max(1, bottom - top))


def get_class_bar_region(
    top_left: tuple[int, int],
    bottom_right: tuple[int, int],
    pos_class_bar: tuple[int, int],
    stage: WindowRect,
) -> tuple[int, int, int, int]:
    """Return the upper-arch strip of the top class icon bar, avoiding lower red new-card badges."""
    scale = stage.height / 1440.0
    vrect = get_virtual_screen_rect()
    left = max(
        vrect.left,
        min(
            int(pos_class_bar[0]) - int(round(80 * scale)),
            min(top_left[0], bottom_right[0]) - int(round(200 * scale)),
        ),
    )
    right = min(
        vrect.right,
        max(
            int(pos_class_bar[0]) + int(round(80 * scale)),
            max(top_left[0], bottom_right[0]) + int(round(220 * scale)),
        ),
    )
    cy = int(pos_class_bar[1])
    top = max(vrect.top, cy - int(round(42 * scale)))
    bottom = min(
        vrect.bottom,
        max(top + max(12, int(round(20 * scale))), cy - int(round(6 * scale))),
    )
    return (left, top, max(1, right - left), max(1, bottom - top))


def compute_class_bar_change(bar_a: np.ndarray, bar_b: np.ndarray, slices: int = 12) -> float:
    """Split class bar into 12 horizontal slices and take the 2nd largest slice diff.

    - Single-class new-card badge updates affect at most 1 slice -> 2nd largest stays ~0.
    - Real class switch lowers old tab & raises new tab -> at least 2 slices spike.
    """
    diff = np.abs(bar_a - bar_b)
    w = diff.shape[1]
    if w < slices:
        return float(np.mean(diff))
    step = w // slices
    slice_diffs: list[float] = []
    for i in range(slices):
        x0 = i * step
        x1 = w if i == slices - 1 else (i + 1) * step
        slice_diffs.append(float(np.mean(diff[:, x0:x1])))
    slice_diffs.sort(reverse=True)
    return slice_diffs[1] if len(slice_diffs) >= 2 else slice_diffs[0]


def grab_grayscale_array(region: tuple[int, int, int, int]) -> np.ndarray:
    img = grab_screen_region(region).convert("L")
    return np.asarray(img, dtype=np.int16)


def _grab_gray_and_downscaled(
    region: tuple[int, int, int, int] | None = None,
    exclude_rect: tuple[int, int, int, int] | None = None,
) -> tuple[np.ndarray, np.ndarray, int, int, tuple[int, int]] | None:
    """Capture region once, apply optional exclusion mask, and return full-res & downscaled grayscale."""
    try:
        screenshot = grab_screen_region(region)
        screen_gray = np.asarray(screenshot.convert("L"), dtype=np.uint8).copy()
    except Exception:
        return None

    sh, sw = screen_gray.shape[:2]
    if region is not None:
        offset_x, offset_y = region[0], region[1]
    else:
        vrect = get_virtual_screen_rect()
        offset_x, offset_y = vrect.left, vrect.top

    if exclude_rect is not None:
        ex, ey, ew, eh = exclude_rect
        rx0 = max(0, ex - offset_x)
        ry0 = max(0, ey - offset_y)
        rx1 = min(sw, ex + ew - offset_x)
        ry1 = min(sh, ey + eh - offset_y)
        if rx1 > rx0 and ry1 > ry0:
            screen_gray[ry0:ry1, rx0:rx1] = 0

    small_w = max(1, int(round(sw * DOWNSCALE)))
    small_h = max(1, int(round(sh * DOWNSCALE)))
    screen_small = cv2.resize(screen_gray, (small_w, small_h), interpolation=cv2.INTER_AREA)
    return screen_gray, screen_small, offset_x, offset_y, (sw, sh)


def _grab_downscaled_gray(
    region: tuple[int, int, int, int] | None = None,
    exclude_rect: tuple[int, int, int, int] | None = None,
) -> tuple[np.ndarray, int, int, tuple[int, int]] | None:
    """Capture region once, apply optional exclusion mask, and return downscaled grayscale image."""
    captured = _grab_gray_and_downscaled(region=region, exclude_rect=exclude_rect)
    if captured is None:
        return None
    _screen_gray, screen_small, offset_x, offset_y, screen_size = captured
    return screen_small, offset_x, offset_y, screen_size


def _verify_match_full_res(
    screen_gray: np.ndarray,
    template_gray: np.ndarray,
    center_pos: tuple[int, int],
    scale: float,
    offset_x: int,
    offset_y: int,
    pad: int = 16,
) -> float:
    """在全分辨率灰度图的命中位置局部窗口内二次匹配，过滤降采样小模板带来的文本横幅误识别。"""
    sh, sw = screen_gray.shape[:2]
    orig_h, orig_w = template_gray.shape[:2]
    tw = max(1, int(round(orig_w * scale)))
    th = max(1, int(round(orig_h * scale)))
    if sh < th or sw < tw or tw < 12 or th < 12:
        return 0.0

    rel_cx = center_pos[0] - offset_x
    rel_cy = center_pos[1] - offset_y
    x0 = max(0, int(round(rel_cx - tw / 2.0)) - pad)
    y0 = max(0, int(round(rel_cy - th / 2.0)) - pad)
    x1 = min(sw, int(round(rel_cx + tw / 2.0)) + pad)
    y1 = min(sh, int(round(rel_cy + th / 2.0)) + pad)
    if (x1 - x0) < tw or (y1 - y0) < th:
        return 0.0

    roi = screen_gray[y0:y1, x0:x1]
    tpl = cv2.resize(template_gray, (tw, th), interpolation=cv2.INTER_AREA)
    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, _ = cv2.minMaxLoc(res)
    return float(max_val)


def _match_template_in_small_screen(
    screen_small: np.ndarray,
    template_gray: np.ndarray,
    confidence: float,
    offset_x: int,
    offset_y: int,
    cached_scale: float | None = None,
    extra_scales: list[float] | None = None,
) -> tuple[tuple[int, int] | None, float, float]:
    """Run multi-scale template matching on a pre-downscaled grayscale frame."""
    small_h, small_w = screen_small.shape[:2]
    orig_h, orig_w = template_gray.shape[:2]
    if cached_scale is not None:
        scales_to_try = [cached_scale]
    elif extra_scales:
        scales_to_try = list(extra_scales) + [s for s in MATCH_SCALES if s not in extra_scales]
    else:
        scales_to_try = MATCH_SCALES

    best_score = 0.0
    best_pos = None
    best_scale = cached_scale if cached_scale is not None else 1.0

    for scale in scales_to_try:
        tw = max(1, int(round(orig_w * scale * DOWNSCALE)))
        th = max(1, int(round(orig_h * scale * DOWNSCALE)))
        if small_h < th or small_w < tw or tw < 8 or th < 8:
            continue

        tpl = cv2.resize(template_gray, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(screen_small, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        score = float(max_val)

        if score > best_score:
            best_score = score
            best_scale = scale
            if score >= confidence:
                cx = offset_x + int(round((max_loc[0] + tw / 2.0) / DOWNSCALE))
                cy = offset_y + int(round((max_loc[1] + th / 2.0) / DOWNSCALE))
                best_pos = (cx, cy)
                if cached_scale is not None or score >= max(confidence + 0.05, 0.78):
                    return best_pos, best_score, best_scale

    return best_pos, best_score, best_scale


def find_image_center(
    template_gray: np.ndarray,
    confidence: float,
    region: tuple[int, int, int, int] | None = None,
    cached_scale: float | None = None,
    exclude_rect: tuple[int, int, int, int] | None = None,
    extra_scales: list[float] | None = None,
):
    """Find template center using multi-scale downsampled OpenCV template matching."""
    captured = _grab_downscaled_gray(region=region, exclude_rect=exclude_rect)
    if captured is None:
        return None, 0.0, cached_scale, (0, 0)
    screen_small, offset_x, offset_y, screen_size = captured
    best_pos, best_score, best_scale = _match_template_in_small_screen(
        screen_small,
        template_gray,
        confidence=confidence,
        offset_x=offset_x,
        offset_y=offset_y,
        cached_scale=cached_scale,
        extra_scales=extra_scales,
    )
    return best_pos, best_score, best_scale, screen_size


def find_image_center_full_res(
    template_gray: np.ndarray,
    confidence: float,
    region: tuple[int, int, int, int] | None = None,
    cached_scale: float | None = None,
    exclude_rect: tuple[int, int, int, int] | None = None,
    extra_scales: list[float] | None = None,
):
    """在局部区域内执行全分辨率多尺度模板匹配，适用于细长中文提示文案（如卡组使用警告），避免降采样丢失字形细节。"""
    captured = _grab_gray_and_downscaled(region=region, exclude_rect=exclude_rect)
    if captured is None:
        return None, 0.0, cached_scale, (0, 0)
    screen_gray, _screen_small, offset_x, offset_y, screen_size = captured
    sh, sw = screen_gray.shape[:2]
    orig_h, orig_w = template_gray.shape[:2]

    scales_to_try: list[float] = []
    seen: set[float] = set()

    def _add_scale(val: float | None) -> None:
        if val is None or val <= 0.15 or val > 3.0:
            return
        r = round(float(val), 4)
        if r not in seen:
            seen.add(r)
            scales_to_try.append(r)

    if cached_scale is not None:
        _add_scale(cached_scale)
    else:
        for base in extra_scales or []:
            _add_scale(base)
        for base in extra_scales or []:
            if base and base > 0:
                for mult in (0.95, 1.05, 0.90, 1.10, 0.85, 1.15):
                    _add_scale(base * mult)
        for s in MATCH_SCALES:
            _add_scale(s)

    best_score = 0.0
    best_pos = None
    best_scale = cached_scale if cached_scale is not None else 1.0

    for scale in scales_to_try:
        tw = max(1, int(round(orig_w * scale)))
        th = max(1, int(round(orig_h * scale)))
        if sh < th or sw < tw or tw < 12 or th < 8:
            continue

        tpl = cv2.resize(template_gray, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(screen_gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        score = float(max_val)

        if score > best_score:
            best_score = score
            best_scale = scale
            if score >= confidence:
                cx = offset_x + int(round(max_loc[0] + tw / 2.0))
                cy = offset_y + int(round(max_loc[1] + th / 2.0))
                best_pos = (cx, cy)
                if cached_scale is not None or score >= max(confidence + 0.05, 0.80):
                    return best_pos, best_score, best_scale, screen_size

    return best_pos, best_score, best_scale, screen_size


def detect_gift_card_red_notice(
    flavor_region: tuple[int, int, int, int],
) -> tuple[bool, float]:
    """检测卡牌详情右侧羊皮纸说明框内是否包含免费赠送卡的红色警示文字。

    普通卡牌说明框内仅为深褐/黑灰色文字（红字占比 ~0%），而免费赠送卡说明框内有
    两行醒目深红色提示文字，集中在羊皮纸中部的水平文字带内（全框占比约 1.0%+，
    局部文字带占比约 4%~5%，背景几乎全为暖米色羊皮纸）。
    返回: (detected, red_ratio)
    """
    left, top, width, height = flavor_region
    if width < 40 or height < 30:
        return False, 0.0
    roi = _capture_rgb_region(left, top, left + width, top + height)
    if roi is None or roi.size == 0:
        return False, 0.0

    r = roi[:, :, 0].astype(np.int16)
    g = roi[:, :, 1].astype(np.int16)
    b = roi[:, :, 2].astype(np.int16)
    # 羊皮纸上的深红提示文字（实测 R≈149~171, G≈28~110, B≈28~83），过滤暗红木纹/边框杂色
    red_mask = (r - g >= 65) & (r - b >= 75) & (r >= 120) & (g <= 105) & (b <= 95)
    red_count = int(red_mask.sum())
    roi_h, roi_w = roi.shape[:2]
    ratio = red_count / float(roi_h * roi_w)
    if red_count < 120 or ratio < 0.0075:
        return False, ratio

    # 寻找红字最集中的水平文字带（约占 ROI 高度 22%），校验局部密度、水平跨度与羊皮纸背景
    band_h = max(12, int(round(roi_h * 0.22)))
    row_counts = red_mask.sum(axis=1)
    if roi_h > band_h:
        csum = np.concatenate(([0], np.cumsum(row_counts)))
        window_sums = csum[band_h:] - csum[:-band_h]
        best_y = int(np.argmax(window_sums))
        band_red_count = int(window_sums[best_y])
    else:
        best_y = 0
        band_h = roi_h
        band_red_count = red_count

    band_ratio = band_red_count / float(band_h * roi_w)
    if band_ratio < 0.022:
        return False, ratio

    band_red = red_mask[best_y : best_y + band_h, :]
    xs = np.where(band_red)[1]
    if xs.size == 0:
        return False, ratio
    x0, x1 = int(xs.min()), int(xs.max())
    if (x1 - x0) < int(roi_w * 0.30):
        return False, ratio

    # 校验红字所在水平包围盒的非红字背景是否为暖米色羊皮纸，排除暗色/红色UI边框误报
    sub_red = band_red[:, x0 : x1 + 1]
    non_red = ~sub_red
    non_red_count = int(non_red.sum())
    if non_red_count < 50:
        return False, ratio
    sub_r = r[best_y : best_y + band_h, x0 : x1 + 1]
    sub_g = g[best_y : best_y + band_h, x0 : x1 + 1]
    sub_b = b[best_y : best_y + band_h, x0 : x1 + 1]
    parchment_mask = (
        non_red
        & (sub_r >= 130)
        & (sub_g >= 100)
        & (sub_b >= 55)
        & (sub_r >= sub_g)
        & (sub_g >= sub_b)
    )
    if int(parchment_mask.sum()) / float(non_red_count) < 0.40:
        return False, ratio
    return True, ratio


def wait_for_any_image(
    templates: list[tuple[str, np.ndarray, float | None]],
    timeout: float,
    confidence: float,
    stop_event: threading.Event,
    region: tuple[int, int, int, int] | None = None,
    poll_interval: float = 0.04,
    per_template_options: dict[str, dict] | None = None,
):
    """单次截屏同时轮询多个模板，按优先级返回首个命中的模板信息。

    per_template_options 可按模板名单独覆盖:
      - confidence: 单独的粗匹配阈值
      - region: 仅在指定屏幕子区域 (left, top, width, height) 内搜索
      - verify_full_res: 命中后在同一帧全分辨率图像上做局部二次核验
      - full_res_confidence: 全分辨率核验阈值（默认同 confidence）

    返回: (hit_name, pos, hit_score, hit_scale, screen_size, best_scores)
    未命中时 hit_name 和 pos 均为 None，best_scores 记录各模板在等待期间的最高相似度。
    """
    deadline = time.monotonic() + timeout
    best_scores: dict[str, float] = {name: 0.0 for name, _, _ in templates}
    last_size = (0, 0)
    opts_map = per_template_options or {}
    while not stop_event.is_set():
        remaining = deadline - time.monotonic()
        captured = _grab_gray_and_downscaled(region=region)
        if captured is not None:
            screen_gray, screen_small, offset_x, offset_y, screen_size = captured
            last_size = screen_size
            sh_s, sw_s = screen_small.shape[:2]
            for name, template_gray, cached_scale in templates:
                opts = opts_map.get(name) or {}
                tpl_conf = float(opts.get("confidence", confidence))
                sub_region = opts.get("region")
                target_small = screen_small
                target_ox, target_oy = offset_x, offset_y
                if sub_region is not None:
                    sx, sy, sw_r, sh_r = sub_region
                    rx0 = max(0, int(round((sx - offset_x) * DOWNSCALE)))
                    ry0 = max(0, int(round((sy - offset_y) * DOWNSCALE)))
                    rx1 = min(sw_s, int(round((sx + sw_r - offset_x) * DOWNSCALE)))
                    ry1 = min(sh_s, int(round((sy + sh_r - offset_y) * DOWNSCALE)))
                    if rx1 <= rx0 or ry1 <= ry0:
                        continue
                    target_small = screen_small[ry0:ry1, rx0:rx1]
                    target_ox = offset_x + int(round(rx0 / DOWNSCALE))
                    target_oy = offset_y + int(round(ry0 / DOWNSCALE))

                pos, score, hit_scale = _match_template_in_small_screen(
                    target_small,
                    template_gray,
                    confidence=tpl_conf,
                    offset_x=target_ox,
                    offset_y=target_oy,
                    cached_scale=cached_scale,
                )
                if pos is not None and opts.get("verify_full_res"):
                    full_score = _verify_match_full_res(
                        screen_gray,
                        template_gray,
                        pos,
                        hit_scale,
                        offset_x=offset_x,
                        offset_y=offset_y,
                    )
                    full_conf = float(opts.get("full_res_confidence", tpl_conf))
                    score = min(score, full_score)
                    if full_score < full_conf:
                        pos = None
                if score > best_scores[name]:
                    best_scores[name] = score
                if pos is not None:
                    return name, pos, score, hit_scale, last_size, best_scores
        if remaining <= 0:
            return None, None, 0.0, None, last_size, best_scores
        stop_event.wait(min(poll_interval, remaining))
    return None, None, 0.0, None, last_size, best_scores


def wait_for_image(
    template_gray: np.ndarray,
    timeout: float,
    confidence: float,
    stop_event: threading.Event,
    region: tuple[int, int, int, int] | None = None,
    poll_interval: float = 0.04,
    cached_scale: float | None = None,
):
    deadline = time.monotonic() + timeout
    best_score = 0.0
    best_scale = cached_scale
    last_size = (0, 0)
    while not stop_event.is_set():
        remaining = deadline - time.monotonic()
        pos, score, hit_scale, screen_size = find_image_center(
            template_gray,
            confidence=confidence,
            region=region,
            cached_scale=cached_scale,
        )
        last_size = screen_size
        if score > best_score:
            best_score = score
            best_scale = hit_scale
        if pos is not None:
            return pos, best_score, hit_scale, last_size
        if remaining <= 0:
            return None, best_score, best_scale, last_size
        stop_event.wait(min(poll_interval, remaining))
    return None, best_score, best_scale, last_size


def get_button_visual_stats(
    center_pos: tuple[int, int], template_gray: np.ndarray, scale: float
) -> tuple[float, float, float]:
    """Return (95th-percentile brightness, mean brightness, 90th-percentile saturation)
    to reliably distinguish an enabled golden-framed button from a grayed-out disabled button.
    """
    vrect = get_virtual_screen_rect()
    orig_h, orig_w = template_gray.shape[:2]
    bw = max(20, int(round(orig_w * (scale or 1.0))))
    bh = max(16, int(round(orig_h * (scale or 1.0))))
    left = max(vrect.left, int(center_pos[0]) - bw // 2)
    top = max(vrect.top, int(center_pos[1]) - bh // 2)
    right = min(vrect.right, left + bw)
    bottom = min(vrect.bottom, top + bh)
    w, h = right - left, bottom - top
    if w <= 10 or h <= 10:
        return 0.0, 0.0, 0.0
    try:
        shot = grab_screen_region((left, top, w, h))
        roi_gray = np.asarray(shot.convert("L"), dtype=np.uint8)
        roi_rgb = np.asarray(shot.convert("RGB"), dtype=np.int16)
        max_c = np.max(roi_rgb, axis=2)
        min_c = np.min(roi_rgb, axis=2)
        sat = max_c - min_c
        return (
            float(np.percentile(roi_gray, 95)),
            float(np.mean(roi_gray)),
            float(np.percentile(sat, 90)),
        )
    except Exception:
        return 0.0, 0.0, 0.0


def get_button_brightness_stats(
    center_pos: tuple[int, int], template_gray: np.ndarray, scale: float
) -> tuple[float, float]:
    """Return (95th-percentile brightness, mean brightness) to detect enabled vs grayed-out button."""
    p95, mean, _sat = get_button_visual_stats(center_pos, template_gray, scale)
    return p95, mean


def load_digit_templates() -> dict[str, np.ndarray]:
    """Load and cache 0-9 Hearthstone Belwe digit binary templates."""
    global _DIGIT_TEMPLATES_CACHE
    if _DIGIT_TEMPLATES_CACHE is not None:
        return _DIGIT_TEMPLATES_CACHE
    templates: dict[str, np.ndarray] = {}
    digits_dir = get_digit_templates_dir()
    if digits_dir:
        for ch in "0123456789":
            path = os.path.join(digits_dir, f"{ch}.png")
            if os.path.isfile(path):
                try:
                    with Image.open(path) as img:
                        arr = np.asarray(img.convert("L"), dtype=np.uint8)
                    templates[ch] = (arr > 128).astype(np.float32)
                except Exception:
                    pass
    _DIGIT_TEMPLATES_CACHE = templates
    return templates


def recognize_belwe_number(
    roi_rgb: np.ndarray, min_score: float = 0.55
) -> tuple[int | None, float]:
    """Recognize white Belwe-font integer digits from an RGB ROI using OpenCV templates."""
    digit_tpls = load_digit_templates()
    if len(digit_tpls) < 10 or roi_rgb is None or roi_rgb.size == 0:
        return None, 0.0

    r = roi_rgb[:, :, 0].astype(np.int16)
    g = roi_rgb[:, :, 1].astype(np.int16)
    b = roi_rgb[:, :, 2].astype(np.int16)
    min_c = np.minimum(np.minimum(r, g), b)
    max_c = np.maximum(np.maximum(r, g), b)
    sat = max_c - min_c
    # Pure white digits have high brightness across all channels and low color saturation
    mask = ((min_c >= 180) & (sat <= 60)).astype(np.uint8) * 255

    num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    h_img, _w_img = mask.shape[:2]
    comps: list[tuple[int, int, int, int, int]] = []
    for i in range(1, num_labels):
        x, y, w, h, area = (int(v) for v in stats[i])
        if h < max(8, int(h_img * 0.25)) or h > int(h_img * 0.96) or w < 3 or area < 14:
            continue
        comps.append((x, y, w, h, area))

    if not comps:
        return None, 0.0

    comps.sort(key=lambda c: c[0])
    matched: list[tuple[int, int, str, float]] = []
    for x, y, w, h, _area in comps:
        crop = (mask[y : y + h, x : x + w] > 128).astype(np.float32)
        ar_c = w / float(h)
        best_d: str | None = None
        best_s = -1.0
        for d, dt in digit_tpls.items():
            ar_t = dt.shape[1] / float(dt.shape[0])
            if abs(ar_c - ar_t) > 0.35:
                continue
            resized = cv2.resize(crop, (dt.shape[1], dt.shape[0]), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(resized, dt, cv2.TM_CCOEFF_NORMED)
            sc = float(res[0, 0])
            if sc > best_s:
                best_s = sc
                best_d = d
        if best_d is not None and best_s >= min_score:
            matched.append((x, h, best_d, best_s))

    if not matched:
        return None, 0.0

    if len(matched) >= 2:
        med_h = float(np.median([m[1] for m in matched]))
        matched = [m for m in matched if 0.65 * med_h <= m[1] <= 1.45 * med_h]
        if not matched:
            return None, 0.0

    digits_str = "".join(m[2] for m in matched)
    worst_score = min(m[3] for m in matched)
    try:
        return int(digits_str), worst_score
    except ValueError:
        return None, 0.0


def _capture_rgb_region(
    left: int, top: int, right: int, bottom: int
) -> np.ndarray | None:
    vrect = get_virtual_screen_rect()
    x0 = max(vrect.left, int(round(left)))
    y0 = max(vrect.top, int(round(top)))
    x1 = min(vrect.right, int(round(right)))
    y1 = min(vrect.bottom, int(round(bottom)))
    w, h = x1 - x0, y1 - y0
    if w < 12 or h < 12:
        return None
    try:
        return np.asarray(grab_screen_region((x0, y0, w, h)).convert("RGB"), dtype=np.uint8)
    except Exception:
        return None


def _resolve_disenchant_button_size(
    template_gray: np.ndarray,
    scale: float | None,
    stage_height: int | None = None,
) -> tuple[float, float]:
    """返回分解按钮标准尺寸 (bw, bh)，避免用户紧裁剪 disenchant.png 导致尘数 OCR 偏移。"""
    s = float(scale or 1.0)
    orig_h, orig_w = template_gray.shape[:2]
    bw = orig_w * s
    bh = orig_h * s
    if stage_height and stage_height > 0:
        ref_scale = stage_height / 1440.0
        bw = max(bw, 222.0 * ref_scale)
        bh = max(bh, 120.0 * ref_scale)
    return bw, bh


def read_card_dust_value(
    disenchant_pos: tuple[int, int],
    template_gray: np.ndarray,
    scale: float | None,
    stage_height: int | None = None,
) -> int | None:
    """Read the +N dust value from the green bar directly below the Disenchant button."""
    bw, bh = _resolve_disenchant_button_size(template_gray, scale, stage_height=stage_height)
    cx, cy = disenchant_pos
    roi = _capture_rgb_region(
        cx - 0.48 * bw,
        cy + 0.55 * bh,
        cx + 0.30 * bw,
        cy + 1.15 * bh,
    )
    if roi is None:
        return None
    val, _score = recognize_belwe_number(roi, min_score=0.55)
    if val in VALID_CARD_DUST_VALUES:
        return val
    return None


def read_panel_total_dust(
    disenchant_pos: tuple[int, int],
    template_gray: np.ndarray,
    scale: float | None,
    stage_height: int | None = None,
) -> int | None:
    """Read the user's current total dust shown at the bottom of the Disenchant panel."""
    bw, bh = _resolve_disenchant_button_size(template_gray, scale, stage_height=stage_height)
    cx, cy = disenchant_pos
    roi = _capture_rgb_region(
        cx + 0.05 * bw,
        cy + 1.15 * bh,
        cx + 1.30 * bw,
        cy + 1.88 * bh,
    )
    if roi is None:
        return None
    val, _score = recognize_belwe_number(roi, min_score=0.65)
    return val
