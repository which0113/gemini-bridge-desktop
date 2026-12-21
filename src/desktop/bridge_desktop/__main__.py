"""Gemini Bridge Desktop 命令行与单实例启动入口。"""

from __future__ import annotations

import argparse

from . import __version__
from .desktop_app import DesktopApp
from .win32_dock import SingleInstanceMutex, activate_existing_window


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gemini-bridge-desktop",
        description="Gemini Bridge Desktop — 面向官方 Gemini Windows 桌面端的桌面伴侣",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--state-dir", default="", help="指定本机 Gemini Bridge 状态目录（默认自动识别）")
    parser.add_argument("--minimized", action="store_true", help="启动后直接最小化到系统托盘")
    parser.add_argument("--no-hooks", action="store_true", help="禁用系统托盘与全局快捷键（用于调试）")
    args = parser.parse_args(argv)

    mutex = SingleInstanceMutex()
    if not mutex.acquire():
        # 已有实例在运行：尝试把已有窗口唤到前台，而不是静默无反应
        activate_existing_window("Gemini Bridge")
        return 0

    try:
        app = DesktopApp(
            state_dir=args.state_dir or None,
            start_minimized=bool(args.minimized),
            enable_system_hooks=not args.no_hooks,
        )
        app.run()
        return 0
    finally:
        mutex.release()


if __name__ == "__main__":
    raise SystemExit(main())
