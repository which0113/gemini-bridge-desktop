#!/usr/bin/env python3
"""Minimal one-way dispatcher for Gemini Desktop (Windows).

Thin CLI wrapper over the shared `gemini_bridge.gemini_uia` module.

Usage:
    python scripts/gb.py send "你的任务内容"
    python scripts/gb.py send -            # read message from stdin
    python scripts/gb.py send --raw "..."  # do not prepend @<connectorName>
    python scripts/gb.py send --mode uia "..."
    python scripts/gb.py send --mode foreground "..."
    python scripts/gb.py send --json "..." # structured output for agents
    python scripts/gb.py send --dry-run "..."
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

# Ensure UTF-8 stdio on Windows consoles (avoids CP936/GBK mojibake).
for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

_BACKEND_PARENT = Path(__file__).resolve().parent.parent / "src" / "backend" / "source" / "backend"
if str(_BACKEND_PARENT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_PARENT))

from gemini_bridge.gemini_uia import (  # noqa: E402
    PersistentUiaWorker,
    find_gemini_window,
    foreground_send,
    get_clipboard_text,
    load_effective_config,
    uia_send_message,
)


def format_message(text: str, raw: bool = False) -> str:
    body = text.strip()
    if not body or raw or body.startswith("@"):
        return body
    cfg = load_effective_config()
    return f"@{cfg['connectorName']} {body}"


def emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
    elif payload.get("ok"):
        print(f"OK ({payload.get('mode')}) hwnd={payload.get('hwnd')}")
    else:
        print(f"ERROR: {payload.get('error')}", file=sys.stderr)
    return 0 if payload.get("ok") else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="gb", description="Send a one-way message to Gemini Desktop.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_send = sub.add_parser("send", help="Send a prompt message to Gemini Desktop")
    p_send.add_argument("message", nargs="?", help="Message text, or '-' to read from stdin")
    p_send.add_argument("--raw", action="store_true", help="Do not prepend @<connectorName>")
    p_send.add_argument("--mode", choices=("auto", "uia", "foreground"), default="auto", help="Send path (default: auto)")
    p_send.add_argument("--model", default=None, help="Target Gemini model before sending (default from config, '' to skip)")
    p_send.add_argument("--timeout", type=float, default=15.0, help="UIA send timeout in seconds (default: 15)")
    p_send.add_argument("--require-idle", action="store_true", help="In foreground mode, abort if user was active < 5s ago")
    p_send.add_argument("--no-restore", action="store_true", help="Do not restore previous foreground window")
    p_send.add_argument("--json", action="store_true", help="Print structured JSON result")
    p_send.add_argument("--dry-run", action="store_true", help="Resolve window and message without sending")
    args = parser.parse_args()

    if args.cmd != "send":
        return 1

    if sys.platform != "win32":
        return emit({"ok": False, "error": "windows_only"}, args.json)

    raw_text = (
        sys.stdin.read()
        if args.message == "-" or (args.message is None and not sys.stdin.isatty())
        else (args.message or "")
    )
    text = format_message(raw_text, raw=args.raw)
    if not text:
        return emit({"ok": False, "error": "empty_message"}, args.json)

    hwnd = find_gemini_window()
    if hwnd is None:
        return emit({"ok": False, "error": "gemini_window_not_found"}, args.json)

    cfg = load_effective_config()
    target_model = cfg["targetModel"] if args.model is None else str(args.model).strip()

    if args.dry_run:
        return emit({"ok": True, "mode": "dry-run", "hwnd": hwnd, "text": text, "targetModel": target_model}, args.json)

    uia_res: dict[str, Any] = {}
    if args.mode in ("auto", "uia"):
        worker = PersistentUiaWorker()
        try:
            uia_res = uia_send_message(
                worker,
                hwnd,
                text,
                target_model=target_model,
                dismiss_rest=True,
                timeout_s=max(3.0, float(args.timeout)),
            )
        finally:
            worker.close()
        if uia_res.get("ok"):
            return emit({"ok": True, "mode": "uia", "hwnd": hwnd}, args.json)
        if args.mode == "uia":
            return emit(
                {
                    "ok": False,
                    "mode": "uia",
                    "hwnd": hwnd,
                    "error": f"uia_failed_exit_{uia_res.get('code', 1)}",
                    "uiaError": uia_res.get("error", ""),
                },
                args.json,
            )

    ok, detail = foreground_send(
        hwnd,
        text,
        require_idle=args.require_idle,
        restore_prev=not args.no_restore,
    )
    if ok:
        return emit({"ok": True, "mode": "foreground", "hwnd": hwnd}, args.json)
    payload: dict[str, Any] = {"ok": False, "mode": "foreground", "hwnd": hwnd, "error": detail}
    if uia_res:
        payload["uiaExitCode"] = uia_res.get("code")
        payload["uiaError"] = uia_res.get("error", "")
    return emit(payload, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
