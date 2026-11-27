"""CLI entrypoint for Hearthstone Auto Dust (for headless/terminal users)."""
from __future__ import annotations

import argparse
import threading

from core.config import load_config
from core.engine import AutoDustEngine
from core.window import enable_dpi_awareness


def main() -> None:
    enable_dpi_awareness()
    parser = argparse.ArgumentParser(description="炉石传说自动分卡助手（命令行模式）")
    parser.add_argument("--dry-run", action="store_true", help="演练模式：仅识别不实际点击分解")
    parser.add_argument("--max-count", type=int, default=None, help="单次最大分解张数（0 表示不限）")
    args = parser.parse_args()

    cfg = load_config()
    if args.dry_run:
        cfg.dry_run = True
    if args.max_count is not None:
        cfg.max_count = args.max_count

    done = threading.Event()
    engine = AutoDustEngine(
        on_log=lambda level, msg: print(f"[{level.upper()}] {msg}"),
        on_finished=lambda _stats, _reason: done.set(),
    )
    engine.start(cfg)
    try:
        while not done.wait(0.2):
            pass
    except KeyboardInterrupt:
        engine.stop("收到 Ctrl+C，正在安全停止...")
        done.wait(3.0)


if __name__ == "__main__":
    main()
