from __future__ import annotations

import os
import sys
from PIL import Image

MAX_TEMPLATE_WIDTH = 1200
MAX_TEMPLATE_HEIGHT = 800
MIN_TEMPLATE_SIZE = 8


def is_frozen() -> bool:
    """Return True when running as a PyInstaller-packaged executable."""
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def get_bundle_dir() -> str:
    """Return directory containing bundled read-only resources (assets/templates)."""
    if is_frozen():
        return sys._MEIPASS  # type: ignore[attr-defined]
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_app_dir() -> str:
    """Return writable directory next to the executable (or repo root in dev)."""
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_config_path() -> str:
    return os.path.join(get_app_dir(), "config.json")


def get_user_assets_dir() -> str:
    return os.path.join(get_app_dir(), "custom_assets")


def get_logs_dir() -> str:
    return os.path.join(get_app_dir(), "logs")


def get_custom_template_path(filename: str) -> str:
    return os.path.join(get_user_assets_dir(), filename)


def get_builtin_template_path(filename: str, language: str = "zh_CN") -> str | None:
    candidates = [
        os.path.join(get_bundle_dir(), "assets", "templates", language, filename),
        os.path.join(get_bundle_dir(), "assets", filename),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def get_qr_asset_path(filename: str) -> str | None:
    """Resolve bundled QR code image path under assets/qr/."""
    path = os.path.join(get_bundle_dir(), "assets", "qr", filename)
    if os.path.isfile(path):
        return path
    return None


def get_digit_templates_dir() -> str | None:
    """Resolve bundled Belwe digit templates directory under assets/templates/digits/."""
    path = os.path.join(get_bundle_dir(), "assets", "templates", "digits")
    if os.path.isdir(path):
        return path
    return None


def get_app_icon_path() -> str | None:
    """Resolve bundled application .ico icon path under assets/."""
    path = os.path.join(get_bundle_dir(), "assets", "app_icon.ico")
    if os.path.isfile(path):
        return path
    return None


def is_custom_template_active(filename: str) -> bool:
    return os.path.isfile(get_custom_template_path(filename))


def resolve_template_path(filename: str, language: str = "zh_CN") -> str | None:
    """Resolve template image path with priority:
    1. User override in <app_dir>/custom_assets/<filename>
    2. Built-in language template in <bundle_dir>/assets/templates/<language>/<filename>
    3. Legacy path in <bundle_dir>/assets/<filename>
    """
    custom_path = get_custom_template_path(filename)
    if os.path.isfile(custom_path):
        return custom_path
    return get_builtin_template_path(filename, language=language)


def validate_template_image(img: Image.Image) -> tuple[bool, str]:
    w, h = img.size
    if w < MIN_TEMPLATE_SIZE or h < MIN_TEMPLATE_SIZE:
        return False, f"图片尺寸过小 ({w}×{h})，请至少截取 {MIN_TEMPLATE_SIZE}×{MIN_TEMPLATE_SIZE} 像素以上的清晰按钮图。"
    if w > MAX_TEMPLATE_WIDTH or h > MAX_TEMPLATE_HEIGHT:
        return (
            False,
            f"图片尺寸过大 ({w}×{h})，请只裁剪目标按钮区域（不超过 {MAX_TEMPLATE_WIDTH}×{MAX_TEMPLATE_HEIGHT}），不要上传整张屏幕截图。",
        )
    return True, ""


def save_custom_template_from_image(img: Image.Image, filename: str) -> str:
    ok, err = validate_template_image(img)
    if not ok:
        raise ValueError(err)
    target_dir = get_user_assets_dir()
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, filename)
    img.convert("RGB").save(target_path, format="PNG")
    return target_path


def save_custom_template_from_file(src_path: str, filename: str) -> str:
    if not src_path or not os.path.isfile(src_path):
        raise ValueError("所选文件不存在。")
    try:
        with Image.open(src_path) as img:
            img.load()
            return save_custom_template_from_image(img, filename)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"无法读取该图片文件：{exc}") from exc


def remove_custom_template(filename: str) -> bool:
    custom_path = get_custom_template_path(filename)
    if os.path.isfile(custom_path):
        os.remove(custom_path)
        return True
    return False
