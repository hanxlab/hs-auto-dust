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

# 内置模板实际截取自 2560×1351 窗口化参考框（16:9 居中高度 1351px），
# 兼容历史 1440px 参考高度及用户自定义同分辨率模板 (1.0)。
BUILTIN_TEMPLATE_REF_HEIGHTS = (1351.0, 1440.0)

# Valid single-card disenchant dust values in Hearthstone (normal, golden, full-refund, gift)
VALID_CARD_DUST_VALUES = frozenset({1, 5, 20, 40, 50, 100, 400, 800, 1600, 3200})

_DIGIT_TEMPLATES_CACHE: dict[str, np.ndarray] | None = None


def build_stage_scales(
    stage_height: int,
    *,
    prefer_native: bool = False,
    hint_scales: list[float | None] | None = None,
) -> list[float]:
    """根据当前游戏参考框高度生成优先尝试的精确缩放倍率列表（自动去重）。"""
    raw: list[float] = []
    for hs in hint_scales or []:
        if hs is not None:
            raw.append(float(hs))
    if prefer_native:
        raw.append(1.0)
    if stage_height and stage_height > 0:
        for ref_h in BUILTIN_TEMPLATE_REF_HEIGHTS:
            raw.append(stage_height / ref_h)
    if not prefer_native:
        raw.append(1.0)

    scales: list[float] = []
    for val in raw:
        if val < 0.25 or val > 2.5:
            continue
        r = round(val, 3)
        if all(abs(r - prev) > 0.008 for prev in scales):
            scales.append(r)
    return scales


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

    # 奇数尺寸按 0.5x 缩放会引入非整数比例模糊；裁去末尾 1px 以保证精确 2:1 像素聚合
    even_w = sw - (sw & 1) if sw >= 2 else sw
    even_h = sh - (sh & 1) if sh >= 2 else sh
    small_w = max(1, even_w // 2 if sw >= 2 else 1)
    small_h = max(1, even_h // 2 if sh >= 2 else 1)
    screen_small = cv2.resize(
        screen_gray[:even_h, :even_w], (small_w, small_h), interpolation=cv2.INTER_AREA
    )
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
) -> tuple[float, float]:
    """在全分辨率灰度图的命中位置局部窗口内二次匹配并微调缩放，过滤降采样小模板误识别并消除分辨率微小偏差。"""
    sh, sw = screen_gray.shape[:2]
    orig_h, orig_w = template_gray.shape[:2]
    rel_cx = center_pos[0] - offset_x
    rel_cy = center_pos[1] - offset_y

    best_score = 0.0
    best_scale = float(scale)
    for mult in (1.0, 0.98, 1.02, 0.96, 1.04):
        s = round(float(scale) * mult, 4)
        tw = max(1, int(round(orig_w * s)))
        th = max(1, int(round(orig_h * s)))
        if sh < th or sw < tw or tw < 12 or th < 12:
            continue

        x0 = max(0, int(round(rel_cx - tw / 2.0)) - pad)
        y0 = max(0, int(round(rel_cy - th / 2.0)) - pad)
        x1 = min(sw, int(round(rel_cx + tw / 2.0)) + pad)
        y1 = min(sh, int(round(rel_cy + th / 2.0)) + pad)
        if (x1 - x0) < tw or (y1 - y0) < th:
            continue

        roi = screen_gray[y0:y1, x0:x1]
        tpl = cv2.resize(template_gray, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(res)
        val = float(max_val)
        if val > best_score:
            best_score = val
            best_scale = s
            if best_score >= 0.92:
                break
    return best_score, best_scale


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


def _trim_bright_text_band(template_gray: np.ndarray) -> np.ndarray:
    """自动裁剪暗底亮字横幅模板的主文字行带，去除多余上下留白及底边杂点（如套牌名顶边）。"""
    h, w = template_gray.shape[:2]
    if h < 18 or w < 80:
        return template_gray
    median_bg = float(np.median(template_gray))
    bright_thresh = max(145, int(round(median_bg + 65)))
    row_bright_counts = (template_gray >= bright_thresh).sum(axis=1)
    min_row_pixels = max(10, int(w * 0.03))
    strong_rows = np.where(row_bright_counts >= min_row_pixels)[0]
    if strong_rows.size < 8:
        return template_gray

    # 取最长的连续主文字行带，避免底部孤立亮点被纳入
    splits = np.where(np.diff(strong_rows) > 3)[0] + 1
    bands = np.split(strong_rows, splits)
    main_band = max(bands, key=lambda b: int(b[-1] - b[0] + 1))
    if main_band.size < 8:
        return template_gray

    r0 = max(0, int(main_band[0]) - 2)
    r1 = min(h, int(main_band[-1]) + 3)
    if (r1 - r0) < 12 or (r1 - r0) >= h:
        return template_gray
    return template_gray[r0:r1, :]


def _crop_bright_text_bbox(
    screen_gray: np.ndarray,
    template_gray: np.ndarray,
    pad_x: int = 24,
    pad_y: int = 16,
) -> tuple[np.ndarray, int, int]:
    """当模板为暗底亮字时，裁剪掉 ROI 四周纯暗无字背景，大幅缩小模板匹配面积。"""
    # 仅对明确的暗底亮字模板启用，避免用户自定义非暗底模板被误裁
    if float(np.percentile(template_gray, 95)) - float(np.median(template_gray)) < 60.0:
        return screen_gray, 0, 0
    h, w = screen_gray.shape[:2]
    if h < 40 or w < 100:
        return screen_gray, 0, 0
    med = float(np.median(screen_gray))
    thresh = max(135, min(210, int(round(med + 55))))
    bright = screen_gray >= thresh
    min_row_px = max(6, int(w * 0.01))
    row_has = np.where(bright.sum(axis=1) >= min_row_px)[0]
    col_has = np.where(bright.sum(axis=0) >= 3)[0]
    if row_has.size < 4 or col_has.size < 20:
        return screen_gray, 0, 0
    y0 = max(0, int(row_has[0]) - pad_y)
    y1 = min(h, int(row_has[-1]) + 1 + pad_y)
    x0 = max(0, int(col_has[0]) - pad_x)
    x1 = min(w, int(col_has[-1]) + 1 + pad_x)
    return screen_gray[y0:y1, x0:x1], x0, y0


def _build_deck_warning_coarse_scales(
    cached_scale: float | None,
    extra_scales: list[float] | None,
    wide_search: bool = True,
) -> tuple[list[float], int]:
    """构建 0.5x 粗筛尺度列表，返回 (scales, priority_count)。

    由于第二阶段会在候选尺度周围按 ±1.5%/±3% 全分辨率精搜，
    第一阶段粗筛只需 4% 步长即可保证任意真实缩放距精搜网格 <= 0.75%。
    """
    scales: list[float] = []
    seen: set[float] = set()

    def _add(val: float | None) -> None:
        if val is None or val <= 0.30 or val > 2.2:
            return
        r = round(float(val), 3)
        if r not in seen:
            seen.add(r)
            scales.append(r)

    if cached_scale is not None:
        for mult in (1.0, 0.96, 1.04):
            _add(cached_scale * mult)
        return scales, len(scales)

    bases: list[float] = []
    for b in extra_scales or []:
        if b and 0.30 < b <= 2.2:
            r = round(float(b), 3)
            if all(abs(r - prev) > 0.015 for prev in bases):
                bases.append(r)
    if all(abs(1.0 - prev) > 0.015 for prev in bases):
        bases.append(1.0)

    for b in bases:
        _add(b)
    for mult in (0.96, 1.04, 0.92, 1.08, 0.88, 1.12):
        for b in bases:
            _add(b * mult)
    priority_count = len(scales)

    if wide_search:
        for i in range(26):  # 0.50 ~ 1.50, step 0.04
            s = round(0.50 + i * 0.04, 2)
            if all(abs(s - prev) > 0.018 for prev in scales):
                _add(s)
    return scales, priority_count


def _match_in_local_box(
    screen_gray: np.ndarray,
    tpl: np.ndarray,
    exp_x: int,
    exp_y: int,
    pad_x: int,
    pad_y: int,
) -> tuple[float, tuple[int, int]]:
    """在期望左上角 (exp_x, exp_y) 周围局部窗口内匹配模板，返回 (score, (hit_x, hit_y))。"""
    sh, sw = screen_gray.shape[:2]
    th, tw = tpl.shape[:2]
    x0 = max(0, exp_x - pad_x)
    y0 = max(0, exp_y - pad_y)
    x1 = min(sw, exp_x + tw + pad_x)
    y1 = min(sh, exp_y + th + pad_y)
    if (x1 - x0) < tw or (y1 - y0) < th:
        return 0.0, (exp_x, exp_y)
    roi = screen_gray[y0:y1, x0:x1]
    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    return float(max_val), (x0 + int(max_loc[0]), y0 + int(max_loc[1]))


def match_deck_warning_in_gray(
    screen_gray: np.ndarray,
    template_gray: np.ndarray,
    confidence: float,
    offset_x: int = 0,
    offset_y: int = 0,
    cached_scale: float | None = None,
    extra_scales: list[float] | None = None,
    wide_search: bool = True,
) -> tuple[tuple[int, int] | None, float, float]:
    """两阶段极速高准套牌使用警告检测（亮字裁剪 + 0.5x 分段粗筛 + 全分辨率局部精核）。

    - 阶段 1：裁掉纯暗背景后降采样 0.5x，以短段模板高速筛选可能位置与尺度（非套牌卡仅耗时 ~5~20ms）。
    - 阶段 2：仅对 Top-3 候选在极小局部窗口内执行全分辨率 ±1.5%/±3% 细步长 3 段几何一致性与整图核验，
      兼顾抗缩放高精度与极低延迟。
    """
    trimmed = _trim_bright_text_band(template_gray)
    orig_h, orig_w = trimmed.shape[:2]
    cropped, bx0, by0 = _crop_bright_text_bbox(screen_gray, trimmed)
    sh, sw = cropped.shape[:2]
    if sh < 10 or sw < 24:
        return None, 0.0, cached_scale if cached_scale is not None else 1.0

    coarse_scales, priority_count = _build_deck_warning_coarse_scales(
        cached_scale, extra_scales, wide_search=wide_search
    )
    sm_w = max(1, int(round(sw * DOWNSCALE)))
    sm_h = max(1, int(round(sh * DOWNSCALE)))
    screen_small = cv2.resize(cropped, (sm_w, sm_h), interpolation=cv2.INTER_AREA)

    use_segments = (orig_w >= 120) and (orig_w / float(max(1, orig_h)) >= 3.5)
    seg_specs: list[tuple[int, np.ndarray]] = []
    if use_segments:
        c0_end = int(round(orig_w * 0.36))
        c1_start = int(round(orig_w * 0.33))
        c1_end = int(round(orig_w * 0.69))
        c2_start = int(round(orig_w * 0.64))
        seg_specs = [
            (0, trimmed[:, 0:c0_end]),
            (c1_start, trimmed[:, c1_start:c1_end]),
            (c2_start, trimmed[:, c2_start:orig_w]),
        ]

    seg_conf = min(float(confidence), 0.72)
    coarse_gate = 0.40

    # ---- Stage 1: 0.5x 降采样快速粗筛 ----
    # (coarse_score, scale, anchor_idx, est_x0_in_cropped, est_y0_in_cropped)
    candidates: list[tuple[float, float, int, int, int]] = []
    for idx_s, s in enumerate(coarse_scales):
        th_s = max(1, int(round(orig_h * s * DOWNSCALE)))
        if th_s < 5 or th_s > sm_h:
            continue

        if not use_segments:
            tw_s = max(1, int(round(orig_w * s * DOWNSCALE)))
            if tw_s < 8 or tw_s > sm_w:
                continue
            tpl_s = cv2.resize(trimmed, (tw_s, th_s), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(screen_small, tpl_s, cv2.TM_CCOEFF_NORMED)
            _, val, _, loc = cv2.minMaxLoc(res)
            if val >= coarse_gate:
                candidates.append(
                    (
                        float(val),
                        s,
                        -1,
                        int(round(loc[0] / DOWNSCALE)),
                        int(round(loc[1] / DOWNSCALE)),
                    )
                )
                if val >= 0.74 and idx_s < priority_count:
                    break
            continue

        # 优先尺度同时用中段(1)和尾段(2)锚定；非优先宽尺度只用中段(1)进一步提速
        anchor_indices = (1, 2) if idx_s < priority_count else (1,)
        strong_hit = False
        for a_idx in anchor_indices:
            off_x, s_img = seg_specs[a_idx]
            tw_s = max(1, int(round(s_img.shape[1] * s * DOWNSCALE)))
            if tw_s < 8 or tw_s > sm_w:
                continue
            stpl = cv2.resize(s_img, (tw_s, th_s), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(screen_small, stpl, cv2.TM_CCOEFF_NORMED)
            _, val, _, loc = cv2.minMaxLoc(res)
            if val >= coarse_gate:
                est_x0 = int(round(loc[0] / DOWNSCALE - off_x * s))
                est_y0 = int(round(loc[1] / DOWNSCALE))
                candidates.append((float(val), s, a_idx, est_x0, est_y0))
                if val >= 0.72 and idx_s < priority_count:
                    strong_hit = True
                    break
        if strong_hit:
            break

    if not candidates:
        return None, 0.0, cached_scale if cached_scale is not None else 1.0

    # ---- Stage 2: 仅对 Top-3 去重候选在全分辨率小局部窗口内精核 ----
    candidates.sort(key=lambda c: c[0], reverse=True)
    top_cands: list[tuple[float, float, int, int, int]] = []
    for cand in candidates:
        if all(
            abs(cand[1] - prev[1]) > 0.025 or abs(cand[4] - prev[4]) > 24
            for prev in top_cands
        ):
            top_cands.append(cand)
        if len(top_cands) >= 3:
            break

    best_score = 0.0
    best_pos: tuple[int, int] | None = None
    best_scale = cached_scale if cached_scale is not None else 1.0

    for _cval, base_s, a_idx, est_x0, est_y0 in top_cands:
        for mult in (1.0, 0.985, 1.015, 0.97, 1.03):
            s = round(base_s * mult, 4)
            tw = max(1, int(round(orig_w * s)))
            th = max(1, int(round(orig_h * s)))
            if sh < th or sw < tw or tw < 16 or th < 8:
                continue

            pad_x = max(24, int(round(tw * 0.08)))
            pad_y = max(16, int(round(th * 0.70)))

            if not use_segments:
                full_tpl = cv2.resize(trimmed, (tw, th), interpolation=cv2.INTER_AREA)
                full_sc, full_loc = _match_in_local_box(
                    cropped, full_tpl, est_x0, est_y0, pad_x, pad_y
                )
                if full_sc > best_score:
                    best_score = full_sc
                    best_scale = s
                if full_sc >= confidence:
                    cx = offset_x + bx0 + int(round(full_loc[0] + tw / 2.0))
                    cy = offset_y + by0 + int(round(full_loc[1] + th / 2.0))
                    return (cx, cy), best_score, s
                continue

            a_off, a_img = seg_specs[a_idx]
            a_tw = max(1, int(round(a_img.shape[1] * s)))
            if sh < th or sw < a_tw or a_tw < 12:
                continue
            a_tpl = cv2.resize(a_img, (a_tw, th), interpolation=cv2.INTER_AREA)
            sc_a, loc_a = _match_in_local_box(
                cropped, a_tpl, est_x0 + int(round(a_off * s)), est_y0, pad_x, pad_y
            )
            ref_x0 = loc_a[0] - int(round(a_off * s))
            ref_y0 = loc_a[1]

            tpad_x = max(14, int(round(a_tw * 0.16)))
            tpad_y = max(10, int(round(th * 0.45)))

            seg_scores = [0.0, 0.0, 0.0]
            seg_scores[a_idx] = sc_a
            for oi in (0, 1, 2):
                if oi == a_idx:
                    continue
                o_off, o_img = seg_specs[oi]
                o_tw = max(1, int(round(o_img.shape[1] * s)))
                if sw < o_tw or o_tw < 12:
                    continue
                o_tpl = cv2.resize(o_img, (o_tw, th), interpolation=cv2.INTER_AREA)
                seg_scores[oi], _ = _match_in_local_box(
                    cropped, o_tpl, ref_x0 + int(round(o_off * s)), ref_y0, tpad_x, tpad_y
                )

            full_tpl = cv2.resize(trimmed, (tw, th), interpolation=cv2.INTER_AREA)
            full_sc, full_loc = _match_in_local_box(
                cropped, full_tpl, ref_x0, ref_y0, tpad_x, tpad_y
            )

            hit_indices = [i for i, sc in enumerate(seg_scores) if sc >= seg_conf]
            seg_pair_hit = len(hit_indices) >= 2 and (1 in hit_indices or 2 in hit_indices)
            combined_score = max(full_sc, sorted(seg_scores, reverse=True)[1])

            if combined_score > best_score:
                best_score = combined_score
                best_scale = s

            if full_sc >= confidence or seg_pair_hit:
                hx = (full_loc[0] if full_sc >= confidence else ref_x0) + bx0
                hy = (full_loc[1] if full_sc >= confidence else ref_y0) + by0
                cx = offset_x + int(round(hx + tw / 2.0))
                cy = offset_y + int(round(hy + th / 2.0))
                return (cx, cy), max(best_score, combined_score), s

    return best_pos, best_score, best_scale


def detect_deck_warning(
    template_gray: np.ndarray,
    confidence: float,
    region: tuple[int, int, int, int] | None = None,
    cached_scale: float | None = None,
    exclude_rect: tuple[int, int, int, int] | None = None,
    extra_scales: list[float] | None = None,
    wide_search: bool = True,
):
    """截取局部区域并执行两阶段极速抗缩放套牌使用警告检测，返回 (pos, score, scale, screen_size)。"""
    captured = _grab_gray_and_downscaled(region=region, exclude_rect=exclude_rect)
    if captured is None:
        return None, 0.0, cached_scale, (0, 0)
    screen_gray, _screen_small, offset_x, offset_y, screen_size = captured
    best_pos, best_score, best_scale = match_deck_warning_in_gray(
        screen_gray,
        template_gray,
        confidence=confidence,
        offset_x=offset_x,
        offset_y=offset_y,
        cached_scale=cached_scale,
        extra_scales=extra_scales,
        wide_search=wide_search,
    )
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


def _match_priority_scales_full_res(
    screen_gray: np.ndarray,
    template_gray: np.ndarray,
    full_conf: float,
    offset_x: int,
    offset_y: int,
    priority_scales: list[float],
    sub_region: tuple[int, int, int, int] | None = None,
) -> tuple[tuple[int, int] | None, float, float]:
    """在局部子区域内直接以全分辨率匹配优先尺度，彻底避免小字横幅在 0.5x 降采样下的奇偶像素相位失真。"""
    sh, sw = screen_gray.shape[:2]
    target_gray = screen_gray
    target_ox, target_oy = offset_x, offset_y
    if sub_region is not None:
        sx, sy, sw_r, sh_r = sub_region
        fx0 = max(0, int(sx - offset_x))
        fy0 = max(0, int(sy - offset_y))
        fx1 = min(sw, int(sx + sw_r - offset_x))
        fy1 = min(sh, int(sy + sh_r - offset_y))
        if fx1 <= fx0 or fy1 <= fy0:
            return None, 0.0, priority_scales[0] if priority_scales else 1.0
        target_gray = screen_gray[fy0:fy1, fx0:fx1]
        target_ox = offset_x + fx0
        target_oy = offset_y + fy0

    th_roi, tw_roi = target_gray.shape[:2]
    orig_h, orig_w = template_gray.shape[:2]
    refine_gate = max(0.56, full_conf - 0.24)
    best_score = 0.0
    best_scale = priority_scales[0] if priority_scales else 1.0

    for scale in priority_scales:
        tw = max(1, int(round(orig_w * scale)))
        th = max(1, int(round(orig_h * scale)))
        if th_roi < th or tw_roi < tw or tw < 12 or th < 10:
            continue
        tpl = cv2.resize(template_gray, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(target_gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        val = float(max_val)
        if val > best_score:
            best_score = val
            best_scale = scale
        if val >= refine_gate:
            cx = target_ox + int(round(max_loc[0] + tw / 2.0))
            cy = target_oy + int(round(max_loc[1] + th / 2.0))
            if val >= 0.92:
                return (cx, cy), val, scale
            ref_score, ref_scale = _verify_match_full_res(
                screen_gray,
                template_gray,
                (cx, cy),
                scale,
                offset_x=offset_x,
                offset_y=offset_y,
            )
            final_score = max(val, ref_score)
            final_scale = ref_scale if ref_score >= val else scale
            if final_score > best_score:
                best_score = final_score
                best_scale = final_scale
            if final_score >= full_conf:
                return (cx, cy), final_score, final_scale

    return None, best_score, best_scale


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
      - verify_full_res: 命中后在同一帧全分辨率图像上做局部二次核验（含微调缩放）
      - full_res_confidence: 全分辨率核验阈值（默认同 confidence）
      - extra_scales: 优先尝试的缩放倍率列表

    返回: (hit_name, pos, hit_score, hit_scale, screen_size, best_scores)
    未命中时 hit_name 和 pos 均为 None，best_scores 记录各模板在等待期间的最高相似度。
    """
    deadline = time.monotonic() + timeout
    best_scores: dict[str, float] = {name: 0.0 for name, _, _ in templates}
    last_size = (0, 0)
    opts_map = per_template_options or {}

    # 若所有模板都限定了子区域，仅截取它们的并集框，避免每帧抓取并缩放整块游戏窗口
    capture_region = region
    if templates:
        sub_regions = [
            (opts_map.get(name) or {}).get("region") for name, _, _ in templates
        ]
        if all(r is not None for r in sub_regions):
            u_left = min(int(r[0]) for r in sub_regions)
            u_top = min(int(r[1]) for r in sub_regions)
            u_right = max(int(r[0]) + int(r[2]) for r in sub_regions)
            u_bottom = max(int(r[1]) + int(r[3]) for r in sub_regions)
            if region is not None:
                u_left = max(u_left, int(region[0]))
                u_top = max(u_top, int(region[1]))
                u_right = min(u_right, int(region[0]) + int(region[2]))
                u_bottom = min(u_bottom, int(region[1]) + int(region[3]))
            if u_right > u_left and u_bottom > u_top:
                capture_region = (u_left, u_top, u_right - u_left, u_bottom - u_top)

    while not stop_event.is_set():
        remaining = deadline - time.monotonic()
        captured = _grab_gray_and_downscaled(region=capture_region)
        if captured is not None:
            screen_gray, screen_small, offset_x, offset_y, screen_size = captured
            last_size = screen_size
            sh_s, sw_s = screen_small.shape[:2]
            for name, template_gray, cached_scale in templates:
                opts = opts_map.get(name) or {}
                tpl_conf = float(opts.get("confidence", confidence))
                sub_region = opts.get("region")
                extra_scales = opts.get("extra_scales")

                if opts.get("verify_full_res"):
                    full_conf = float(opts.get("full_res_confidence", tpl_conf))
                    priority_scales = (
                        [cached_scale]
                        if cached_scale is not None
                        else list(extra_scales or [1.0])[:2]
                    )
                    pos, score, hit_scale = _match_priority_scales_full_res(
                        screen_gray,
                        template_gray,
                        full_conf=full_conf,
                        offset_x=offset_x,
                        offset_y=offset_y,
                        priority_scales=priority_scales,
                        sub_region=sub_region,
                    )
                    if score > best_scores[name]:
                        best_scores[name] = score
                    if pos is not None:
                        return name, pos, score, hit_scale, last_size, best_scores
                    # 已缓存倍率时不再退回 0.5x 全表扫；未缓存时继续兜底兼容非常规自定义缩放
                    if cached_scale is not None:
                        continue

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
                    extra_scales=extra_scales,
                )
                if pos is not None and opts.get("verify_full_res"):
                    full_score, full_scale = _verify_match_full_res(
                        screen_gray,
                        template_gray,
                        pos,
                        hit_scale,
                        offset_x=offset_x,
                        offset_y=offset_y,
                    )
                    full_conf = float(opts.get("full_res_confidence", tpl_conf))
                    score = full_score
                    hit_scale = full_scale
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
    extra_scales: list[float] | None = None,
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
            extra_scales=extra_scales,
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
