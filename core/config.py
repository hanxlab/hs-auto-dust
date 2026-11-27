from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field

from core.paths import get_config_path

# Default normalized coordinates calibrated on a standard 16:9 Hearthstone client area (2560x1440)
DEFAULT_REL_POSITIONS = {
    "rel_card_top_left": [0.2145, 0.338],
    "rel_card_bottom_right": [0.5875, 0.69],
    # Placed on the far-left blank margin and above the mid-height prev-page arrow (x≈0.132, y≈0.506)
    # so clicking blank on an empty slot never accidentally triggers "previous page" (even on 4:3).
    "rel_blank": [0.07, 0.32],
    "rel_next_page": [0.6615, 0.506],
    "rel_class_bar": [0.155, 0.046],
}

# Previous default rel_blank overlapped with the left "previous page" arrow (<) on empty slots.
_LEGACY_DEFAULT_REL_BLANK = (0.132, 0.506)

SPEED_PRESETS = {
    "fast": {
        "label": "极速（高配/低延迟）",
        "disenchant_wait_timeout": 0.6,
        "confirm_wait_timeout": 0.4,
        "post_disenchant_delay": 0.6,
        "page_turn_delay": 0.7,
    },
    "standard": {
        "label": "标准（默认推荐）",
        "disenchant_wait_timeout": 0.8,
        "confirm_wait_timeout": 0.5,
        "post_disenchant_delay": 0.8,
        "page_turn_delay": 0.9,
    },
    "stable": {
        "label": "稳健（低配/高延迟）",
        "disenchant_wait_timeout": 1.2,
        "confirm_wait_timeout": 0.8,
        "post_disenchant_delay": 1.1,
        "page_turn_delay": 1.3,
    },
}

CONFIRM_ACTIONS = ("confirm", "skip", "ignore")


@dataclass
class AppConfig:
    # Normalized coordinates relative to the centered 16:9 virtual stage inside Hearthstone
    rel_card_top_left: list[float] = field(
        default_factory=lambda: list(DEFAULT_REL_POSITIONS["rel_card_top_left"])
    )
    rel_card_bottom_right: list[float] = field(
        default_factory=lambda: list(DEFAULT_REL_POSITIONS["rel_card_bottom_right"])
    )
    rel_blank: list[float] = field(
        default_factory=lambda: list(DEFAULT_REL_POSITIONS["rel_blank"])
    )
    rel_next_page: list[float] = field(
        default_factory=lambda: list(DEFAULT_REL_POSITIONS["rel_next_page"])
    )
    rel_class_bar: list[float] = field(
        default_factory=lambda: list(DEFAULT_REL_POSITIONS["rel_class_bar"])
    )

    # User-facing toggles
    skip_plus_one_dust: bool = True
    auto_confirm_dialog: bool = True
    confirm_dialog_action: str = "confirm"  # confirm | skip | ignore
    stop_on_class_switch: bool = True
    dry_run: bool = False
    play_sound_on_finish: bool = True
    auto_mini_mode: bool = True
    always_on_top: bool = True
    auto_focus_hearthstone: bool = True
    save_debug_screenshots: bool = False
    tips_acknowledged: bool = False
    language: str = "zh_CN"

    # Lifetime usage stats (persisted across sessions)
    total_disenchanted: int = 0
    total_dust_gained: int = 0
    total_page_turns: int = 0
    total_runs: int = 0

    # Most recent real run summary (persisted across sessions)
    last_run_disenchanted: int = 0
    last_run_dust_gained: int = 0
    last_run_dust_unknown: int = 0
    last_run_skipped: int = 0
    last_run_page_turns: int = 0
    last_run_elapsed_seconds: float = 0.0
    last_run_reason: str = ""
    last_run_time: str = ""
    run_history: list[dict] = field(default_factory=list)

    # Controls & thresholds
    stop_key: str = "f8"
    confidence: float = 0.75
    max_count: int = 200
    countdown_seconds: float = 3.0
    window_keywords: list[str] = field(default_factory=lambda: ["炉石传说", "Hearthstone"])

    # Timing & detection tuning
    disenchant_wait_timeout: float = 0.8
    confirm_wait_timeout: float = 0.5
    post_disenchant_delay: float = 0.8
    page_turn_delay: float = 0.9
    class_switch_threshold: float = 8.0

    def reset_coordinates(self) -> None:
        self.rel_card_top_left = list(DEFAULT_REL_POSITIONS["rel_card_top_left"])
        self.rel_card_bottom_right = list(DEFAULT_REL_POSITIONS["rel_card_bottom_right"])
        self.rel_blank = list(DEFAULT_REL_POSITIONS["rel_blank"])
        self.rel_next_page = list(DEFAULT_REL_POSITIONS["rel_next_page"])
        self.rel_class_bar = list(DEFAULT_REL_POSITIONS["rel_class_bar"])

    def apply_speed_preset(self, preset_key: str) -> None:
        preset = SPEED_PRESETS.get(preset_key)
        if not preset:
            return
        self.disenchant_wait_timeout = float(preset["disenchant_wait_timeout"])
        self.confirm_wait_timeout = float(preset["confirm_wait_timeout"])
        self.post_disenchant_delay = float(preset["post_disenchant_delay"])
        self.page_turn_delay = float(preset["page_turn_delay"])

    def clear_stats(self) -> None:
        """Reset both lifetime and most-recent-run disenchant statistics."""
        self.total_disenchanted = 0
        self.total_dust_gained = 0
        self.total_page_turns = 0
        self.total_runs = 0
        self.last_run_disenchanted = 0
        self.last_run_dust_gained = 0
        self.last_run_dust_unknown = 0
        self.last_run_skipped = 0
        self.last_run_page_turns = 0
        self.last_run_elapsed_seconds = 0.0
        self.last_run_reason = ""
        self.last_run_time = ""
        self.run_history = []

    def reset_all_defaults(self, keep_tips_ack: bool = True) -> None:
        ack = self.tips_acknowledged if keep_tips_ack else False
        saved_stats = {
            "total_disenchanted": self.total_disenchanted,
            "total_dust_gained": self.total_dust_gained,
            "total_page_turns": self.total_page_turns,
            "total_runs": self.total_runs,
            "last_run_disenchanted": self.last_run_disenchanted,
            "last_run_dust_gained": self.last_run_dust_gained,
            "last_run_dust_unknown": self.last_run_dust_unknown,
            "last_run_skipped": self.last_run_skipped,
            "last_run_page_turns": self.last_run_page_turns,
            "last_run_elapsed_seconds": self.last_run_elapsed_seconds,
            "last_run_reason": self.last_run_reason,
            "last_run_time": self.last_run_time,
            "run_history": list(self.run_history),
        }
        fresh = AppConfig(tips_acknowledged=ack, **saved_stats)
        for field_name in AppConfig.__dataclass_fields__:
            setattr(self, field_name, getattr(fresh, field_name))


_COORD_FIELDS = frozenset(DEFAULT_REL_POSITIONS.keys())


def _is_valid_coord_pair(val: object) -> bool:
    return (
        isinstance(val, list)
        and len(val) == 2
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in val)
    )


def _coerce_field_value(key: str, value: object, default: object) -> object:
    """Validate and coerce a loaded JSON field against its default value's type."""
    if key in _COORD_FIELDS:
        return [float(value[0]), float(value[1])] if _is_valid_coord_pair(value) else default
    if key == "window_keywords":
        if isinstance(value, list):
            kws = [str(k).strip() for k in value if isinstance(k, str) and k.strip()]
            return kws if kws else default
        return default
    if key == "run_history":
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)][:20]
        return default
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, int):
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        return default
    if isinstance(default, float):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return default
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return value


def load_config(path: str | None = None) -> AppConfig:
    cfg_path = path or get_config_path()
    cfg = AppConfig()
    if not os.path.isfile(cfg_path):
        return cfg

    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return cfg

    if not isinstance(data, dict):
        return cfg

    valid_fields = set(AppConfig.__dataclass_fields__.keys())
    for key, value in data.items():
        if key in valid_fields:
            default_val = getattr(cfg, key)
            setattr(cfg, key, _coerce_field_value(key, value, default_val))

    # Migrate legacy default rel_blank that overlapped with the left "previous page" arrow
    if (
        abs(cfg.rel_blank[0] - _LEGACY_DEFAULT_REL_BLANK[0]) < 1e-6
        and abs(cfg.rel_blank[1] - _LEGACY_DEFAULT_REL_BLANK[1]) < 1e-6
    ):
        cfg.rel_blank = list(DEFAULT_REL_POSITIONS["rel_blank"])

    # Backward compatibility: derive confirm_dialog_action from auto_confirm_dialog
    if "confirm_dialog_action" not in data:
        cfg.confirm_dialog_action = "confirm" if cfg.auto_confirm_dialog else "ignore"
    elif cfg.confirm_dialog_action not in CONFIRM_ACTIONS:
        cfg.confirm_dialog_action = "confirm"
    cfg.auto_confirm_dialog = cfg.confirm_dialog_action == "confirm"
    return cfg


def save_config(cfg: AppConfig, path: str | None = None) -> None:
    cfg.auto_confirm_dialog = cfg.confirm_dialog_action == "confirm"
    cfg_path = path or get_config_path()
    parent = os.path.dirname(os.path.abspath(cfg_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".config_", suffix=".tmp", dir=parent or None)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(cfg), f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, cfg_path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
