from __future__ import annotations

import json
import re
import threading
import urllib.request
from dataclasses import dataclass
from typing import Callable

APP_VERSION = "1.1.3"
APP_VERSION_TAG = f"v{APP_VERSION}"
OFFICIAL_SITE_URL = "https://hs.sylen.top"
OFFICIAL_CURRENT_API = f"{OFFICIAL_SITE_URL}/api/current"
GITHUB_REPO = "hanxlab/hs-auto-dust"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_REPO}"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
GITHUB_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


@dataclass(frozen=True)
class UpdateInfo:
    latest_version: str
    release_url: str
    release_name: str = ""


def parse_version_tuple(version_str: str) -> tuple[int, ...]:
    """Extract numeric version tuple from strings like 'v2.1.0' or '2.1.0-beta'."""
    nums = re.findall(r"\d+", version_str or "")
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums[:4])


def extract_version_tag(text: str) -> str:
    """Extract a normalized 'vX.Y(.Z)' tag from a version string or filename."""
    if not text:
        return ""
    match = re.search(r"(?:^|[^0-9A-Za-z])v?(\d+\.\d+(?:\.\d+){0,2})(?=$|[^0-9A-Za-z])", text)
    return f"v{match.group(1)}" if match else ""


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    """Return True if `latest` is strictly newer than `current`."""
    l_tup = parse_version_tuple(latest)
    c_tup = parse_version_tuple(current)
    max_len = max(len(l_tup), len(c_tup))
    l_pad = l_tup + (0,) * (max_len - len(l_tup))
    c_pad = c_tup + (0,) * (max_len - len(c_tup))
    return l_pad > c_pad


def fetch_latest_from_official(timeout: float = 4.0) -> UpdateInfo | None:
    """Query the domestic official mirror API (hs.sylen.top) for a newer version."""
    req = urllib.request.Request(
        OFFICIAL_CURRENT_API,
        headers={
            "Accept": "application/json",
            "User-Agent": f"HearthstoneAutoDust/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None

    pkg = payload.get("package") if isinstance(payload, dict) else None
    if not isinstance(pkg, dict):
        return None

    original_name = str(pkg.get("originalName") or "").strip()
    raw_version = str(pkg.get("version") or "").strip()
    tag = extract_version_tag(raw_version) or extract_version_tag(original_name)
    if not tag or not is_newer_version(tag, APP_VERSION):
        return None

    return UpdateInfo(
        latest_version=tag,
        release_url=OFFICIAL_SITE_URL,
        release_name=original_name or tag,
    )


def fetch_latest_from_github(timeout: float = 4.0) -> UpdateInfo | None:
    """Query GitHub Releases API once; return UpdateInfo if a newer version exists."""
    req = urllib.request.Request(
        GITHUB_LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"HearthstoneAutoDust/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None

    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        return None

    tag = str(payload.get("tag_name") or "").strip()
    if not tag or not is_newer_version(tag, APP_VERSION):
        return None

    html_url = str(payload.get("html_url") or GITHUB_RELEASES_URL).strip()
    name = str(payload.get("name") or tag).strip()
    return UpdateInfo(latest_version=tag, release_url=html_url, release_name=name)


def fetch_latest_release(timeout: float = 4.0) -> UpdateInfo | None:
    """Check domestic official mirror first, then fall back to GitHub Releases."""
    info = fetch_latest_from_official(timeout=timeout)
    if info is not None:
        return info
    return fetch_latest_from_github(timeout=timeout)


def check_for_updates_async(
    on_update_available: Callable[[UpdateInfo], None],
    timeout: float = 4.0,
) -> None:
    """Non-blocking background update check; silently ignored on any network error."""

    def _worker() -> None:
        info = fetch_latest_release(timeout=timeout)
        if info is not None:
            try:
                on_update_available(info)
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()
