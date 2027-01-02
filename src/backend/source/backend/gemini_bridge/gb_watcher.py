#!/usr/bin/env python3
"""Headless Session-1 watcher managed by GeminiBridgeMCPService.

Responsibilities (independent of whether the desktop UI window is open):
  1. Read shared configuration from preferences.json (fallback to desktop config.json).
  2. Use a persistent PowerShell UIA worker (no per-tick process spawn churn) to:
     - Dismiss safe rest-reminder dialogs ("休息一下") when goalModeEnabled is true.
     - Auto-click 始终允许/允许 (allow) or 拒绝 (deny) on Gemini Desktop's "运行命令" prompt.
  3. When goalModeEnabled is true and active_goal.json has status == 'active':
     - Check active_tool_calls (real SQLite table) & recent activity.
     - On idle stall (>= 120s), ensure Neon model & auto-send continuation prompt via
       background UIA (when goalBackgroundUia is true), falling back to 40B-safe Method A.
  4. Write lightweight status heartbeat to watcher_status.json.

Lifecycle:
  Spawned and supervised by session_watcher.py inside GeminiBridgeMCPService.
  Exits cleanly on named stop event, parent-service exit, or Job Object close.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any, Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from gemini_bridge.gemini_uia import (
        PROCESS_QUERY_LIMITED_INFORMATION,
        PersistentUiaWorker,
        SYNCHRONIZE,
        WAIT_OBJECT_0,
        WAIT_TIMEOUT,
        bind_win32_apis,
        default_state_dir,
        find_gemini_window,
        foreground_send,
        load_effective_config,
        uia_send_message,
    )
    from gemini_bridge.goal_engine import build_goal_continue_prompt
else:
    from .gemini_uia import (
        PROCESS_QUERY_LIMITED_INFORMATION,
        PersistentUiaWorker,
        SYNCHRONIZE,
        WAIT_OBJECT_0,
        WAIT_TIMEOUT,
        bind_win32_apis,
        default_state_dir,
        find_gemini_window,
        foreground_send,
        load_effective_config,
        uia_send_message,
    )
    from .goal_engine import build_goal_continue_prompt

LOG = logging.getLogger(__name__)

LOOP_INTERVAL_S = 2.5
GOAL_STALL_IDLE_S = 120.0
GOAL_RETRY_COOLDOWN_S = 180.0
GOAL_FAIL_BACKOFF_S = 15.0
GOAL_MAX_RETRIES = 5


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def read_goal_state(state_dir: Path) -> tuple[Optional[dict[str, Any]], int, float]:
    """Return (active_goal, active_tool_call_count, last_activity_epoch)."""
    goal = _read_json(state_dir / "active_goal.json")
    if not goal or goal.get("status") != "active":
        return None, 0, 0.0

    db_path = state_dir / "control.sqlite3"
    active_calls = 0
    last_ts = 0.0
    if db_path.is_file():
        con = None
        try:
            con = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
            try:
                row = con.execute("SELECT COUNT(*) FROM active_tool_calls").fetchone()
                active_calls = int(row[0] or 0) if row else 0
            except sqlite3.Error as exc:
                LOG.warning("Failed reading active_tool_calls: %s", exc)
            try:
                row = con.execute("SELECT MAX(finished) FROM last_tool_calls").fetchone()
                if row and row[0] is not None:
                    last_ts = max(last_ts, float(row[0]))
            except sqlite3.Error:
                pass
            try:
                row = con.execute("SELECT MAX(created) FROM activity").fetchone()
                if row and row[0] is not None:
                    last_ts = max(last_ts, float(row[0]))
            except sqlite3.Error:
                pass
        except sqlite3.Error as exc:
            LOG.warning("Failed opening control.sqlite3: %s", exc)
        finally:
            if con is not None:
                try:
                    con.close()
                except sqlite3.Error:
                    pass
    if last_ts <= 0:
        try:
            last_ts = float(goal.get("updatedAt") or 0.0)
        except (TypeError, ValueError):
            last_ts = 0.0
    return goal, active_calls, last_ts


def _open_stop_event(name: str):
    if not name or sys.platform != "win32":
        return None
    _, k32 = bind_win32_apis()
    handle = k32.OpenEventW(SYNCHRONIZE, False, name)
    return ctypes.c_void_p(handle) if handle else None


def _open_parent_process(parent_pid: int):
    if parent_pid <= 0 or sys.platform != "win32":
        return None
    _, k32 = bind_win32_apis()
    handle = k32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, parent_pid)
    return ctypes.c_void_p(handle) if handle else None


def _should_stop(stop_event, parent_handle) -> bool:
    if sys.platform != "win32":
        return True
    _, k32 = bind_win32_apis()
    if stop_event and k32.WaitForSingleObject(stop_event, 0) == WAIT_OBJECT_0:
        return True
    if parent_handle and k32.WaitForSingleObject(parent_handle, 0) != WAIT_TIMEOUT:
        return True
    return False


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Gemini Bridge Session-1 background watcher")
    parser.add_argument("--state-dir", default="", help="GeminiBridge state directory")
    parser.add_argument("--stop-event", default="", help="Named Win32 stop event")
    parser.add_argument("--parent-pid", type=int, default=0, help="Supervisor service PID")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        return 0

    state_dir = Path(args.state_dir) if args.state_dir else default_state_dir()
    status_path = state_dir / "watcher_status.json"
    stop_event = _open_stop_event(args.stop_event)
    parent_handle = _open_parent_process(args.parent_pid)
    worker = PersistentUiaWorker()
    _, k32 = bind_win32_apis()

    nudged_key = ""
    nudged_at = 0.0
    nudged_count = 0
    fail_backoff_until = 0.0
    last_event = "started"

    try:
        while not _should_stop(stop_event, parent_handle):
            now = time.time()
            cfg = load_effective_config(state_dir)
            goal_on = bool(cfg["goalModeEnabled"])
            run_pol = str(cfg["geminiRunCommandPolicy"])
            need_scan = goal_on or run_pol in ("allow", "deny")

            hwnd = find_gemini_window() if need_scan else None
            if hwnd is not None and need_scan:
                scan_res = worker.request(
                    {
                        "op": "scan",
                        "hwnd": int(hwnd),
                        "dismissRest": goal_on,
                        "runCmdPolicy": run_pol,
                    },
                    timeout_s=12.0,
                )
                events = str(scan_res.get("events") or "").strip()
                if events:
                    last_event = events
            elif not need_scan:
                worker.close()

            if goal_on and hwnd is not None:
                goal, active_calls, last_ts = read_goal_state(state_dir)
                # Respect web-owned goal lease if browser extension claimed it recently.
                owner_client = str((goal or {}).get("ownerClient") or "").strip().lower()
                last_ext_nudge = float((goal or {}).get("lastNudgedAt") or 0.0)
                if (
                    goal is None
                    or active_calls > 0
                    or (owner_client == "web" and (now - last_ext_nudge) < GOAL_RETRY_COOLDOWN_S)
                ):
                    nudged_key = ""
                    nudged_at = 0.0
                    nudged_count = 0
                else:
                    idle_s = (now - last_ts) if last_ts > 0 else 0.0
                    if idle_s >= GOAL_STALL_IDLE_S and now >= fail_backoff_until:
                        key = f"{goal.get('goalId')}:{goal.get('turnCount', 0)}:{int(last_ts)}"
                        if key != nudged_key:
                            nudged_key = ""
                            nudged_at = 0.0
                            nudged_count = 0
                        should_send = (
                            nudged_count == 0
                            or (nudged_count < GOAL_MAX_RETRIES and (now - nudged_at) >= GOAL_RETRY_COOLDOWN_S)
                        )
                        if should_send:
                            prompt = build_goal_continue_prompt(goal, cfg["connectorName"])
                            if prompt:
                                sent_mode = ""
                                if cfg["goalBackgroundUia"]:
                                    uia_res = uia_send_message(
                                        worker,
                                        hwnd,
                                        prompt,
                                        target_model=cfg["targetModel"],
                                        dismiss_rest=True,
                                        timeout_s=15.0,
                                    )
                                    if uia_res.get("ok"):
                                        sent_mode = "uia"
                                if not sent_mode:
                                    ok_fg, res_fg = foreground_send(
                                        hwnd, prompt, require_idle=True, restore_prev=True
                                    )
                                    if ok_fg:
                                        sent_mode = "foreground"
                                    elif res_fg == "user_busy":
                                        last_event = "goal_deferred_user_busy"
                                    else:
                                        last_event = f"goal_error:{res_fg}"
                                        fail_backoff_until = time.time() + GOAL_FAIL_BACKOFF_S
                                if sent_mode:
                                    nudged_key = key
                                    nudged_at = time.time()
                                    nudged_count += 1
                                    last_event = f"goal_sent:{sent_mode}:{nudged_count}"
            else:
                nudged_key = ""
                nudged_at = 0.0
                nudged_count = 0

            _write_json_atomic(
                status_path,
                {
                    "pid": os.getpid(),
                    "updatedAt": int(time.time()),
                    "goalModeEnabled": goal_on,
                    "goalBackgroundUia": bool(cfg["goalBackgroundUia"]),
                    "geminiRunCommandPolicy": run_pol,
                    "targetModel": cfg["targetModel"],
                    "geminiWindowFound": hwnd is not None,
                    "nudgedCount": nudged_count,
                    "lastEvent": last_event,
                },
            )
            if stop_event:
                if k32.WaitForSingleObject(stop_event, int(LOOP_INTERVAL_S * 1000)) == WAIT_OBJECT_0:
                    break
            else:
                time.sleep(LOOP_INTERVAL_S)
    finally:
        worker.close()
        if stop_event:
            k32.CloseHandle(stop_event)
        if parent_handle:
            k32.CloseHandle(parent_handle)
        _write_json_atomic(
            status_path,
            {"pid": os.getpid(), "updatedAt": int(time.time()), "stopped": True, "lastEvent": "stopped"},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
