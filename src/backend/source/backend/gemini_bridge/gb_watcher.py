#!/usr/bin/env python3
"""Headless Session-1 watcher managed by GeminiBridgeMCPService.

Responsibilities (independent of whether the desktop UI window is open):
  1. Read shared configuration from preferences.json (fallback to desktop config.json).
  2. When goalModeEnabled is true and active_goal.json has status == 'active':
     - Detect idle stall (>= 120s with no active tool call).
     - Dismiss safe rest-reminder dialogs ("休息一下") and auto-send continuation prompt
       via background UIA (when goalBackgroundUia is true) with Method A foreground fallback.
  3. When geminiRunCommandPolicy is 'allow' or 'deny':
     - Auto-click enabled Allow / Deny button on Gemini Desktop's "运行命令" prompt via UIA.
  4. Write lightweight status heartbeat to watcher_status.json.

Lifecycle:
  Spawned and supervised by session_watcher.py inside GeminiBridgeMCPService.
  Terminates cleanly when the service stops (named stop event or Job Object close).
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from typing import Any, Optional

SW_RESTORE = 9
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_RETURN = 0x0D
VK_V = 0x56
CREATE_NO_WINDOW = 0x08000000
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0x00000000

LOOP_INTERVAL_S = 2.5
GOAL_STALL_IDLE_S = 120.0
GOAL_RETRY_COOLDOWN_S = 180.0
GOAL_FAIL_BACKOFF_S = 15.0
GOAL_MAX_RETRIES = 5
USER_IDLE_THRESHOLD_MS = 5000

# Combined UIA scan:
# - Safely dismisses "休息一下" dialogs when $env:GB_DISMISS_REST == '1'
# - Clicks Allow/Deny on Gemini "运行命令" prompt when $env:GB_RUN_CMD in ('allow','deny')
UIA_SCAN_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$hwndVal = [IntPtr]::new([Int64]$env:GB_HWND)
$dismissRest = $env:GB_DISMISS_REST -eq '1'
$runCmdPol = [string]$env:GB_RUN_CMD
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwndVal)
if ($null -eq $root) { exit 3 }

$result = @()

if ($dismissRest) {
    $restRe = '休息一下|休息一会|休息一会儿|休息片刻|注意休息|稍微休息|聊了好一会儿|而不是真人|长时间.{0,6}(?:使用|对话)|take\s+a\s+break|time\s+for\s+a\s+break|step\s+away|been\s+chatting\s+for'
    $unsafeRe = '风险|权限|命令|敏感|允许|拒绝|删除|risk|permission|command|approve|deny|delete|security'
    $btnRe = '^(我知道了|知道了|继续|继续聊天|确定|好的|继续使用|关闭|Got it|Continue|OK|Okay|Dismiss|Keep going|Close)$'
    $condDlg = New-Object System.Windows.Automation.OrCondition(
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)),
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::LocalizedControlTypeProperty, 'dialog')),
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::LocalizedControlTypeProperty, '对话框'))
    )
    $condText = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
    $condBtnAll = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    $dlgs = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condDlg)
    for ($d = $dlgs.Count - 1; $d -ge 0; $d--) {
        $dlg = $dlgs.Item($d)
        $locType = [string]$dlg.Current.LocalizedControlType
        if ($dlg.Current.ControlType -ne [System.Windows.Automation.ControlType]::Window -and $locType -notmatch 'dialog|对话框') {
            continue
        }
        $dlgText = [string]$dlg.Current.Name
        $txtNodes = $dlg.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condText)
        for ($i = 0; $i -lt $txtNodes.Count; $i++) {
            $dlgText += ' ' + [string]$txtNodes.Item($i).Current.Name
            if ($dlgText.Length -gt 650) { break }
        }
        if (-not $dlgText -or $dlgText.Length -gt 650) { continue }
        if ($dlgText -notmatch $restRe -or $dlgText -match $unsafeRe) { continue }
        $restBtns = $dlg.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtnAll)
        $done = $false
        for ($i = $restBtns.Count - 1; $i -ge 0; $i--) {
            $b = $restBtns.Item($i)
            if (-not $b.Current.IsEnabled) { continue }
            $bn = ([string]$b.Current.Name).Trim()
            if ($bn -match $btnRe) {
                $rip = $null
                if ($b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$rip)) {
                    $rip.Invoke()
                    $result += 'rest_dismissed'
                    $done = $true
                    break
                }
            }
        }
        if ($done) { break }
    }
}

if ($runCmdPol -eq 'allow' -or $runCmdPol -eq 'deny') {
    $condText2 = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
    $txts = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condText2)
    $hasRunCmd = $false
    for ($i = $txts.Count - 1; $i -ge 0; $i--) {
        $n = ([string]$txts.Item($i).Current.Name).Trim()
        if ($n -match '^(运行命令|Run command)$') { $hasRunCmd = $true; break }
    }
    if ($hasRunCmd) {
        $targetRe = if ($runCmdPol -eq 'deny') { '^(拒绝|Deny)$' } else { '^(允许|Allow)$' }
        $condBtn2 = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
        $btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtn2)
        for ($i = $btns.Count - 1; $i -ge 0; $i--) {
            $b = $btns.Item($i)
            if (-not $b.Current.IsEnabled) { continue }
            $bn = ([string]$b.Current.Name).Trim()
            if ($bn -match $targetRe) {
                $ip = $null
                if ($b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {
                    $ip.Invoke()
                    $result += "run_cmd_$runCmdPol"
                    break
                }
            }
        }
    }
}

Write-Output ($result -join ',')
exit 0
"""

UIA_SEND_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$hwndVal = [IntPtr]::new([Int64]$env:GB_HWND)
$msg = [string]$env:GB_TEXT
if (-not $msg) { exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwndVal)
if ($null -eq $root) { exit 3 }

# Ensure model selector is set to Neon before sending (Gemini occasionally switches to Helium).
$condPickerBtn = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$pickerBtns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condPickerBtn)
$modeBtn = $null
for ($i = $pickerBtns.Count - 1; $i -ge 0; $i--) {
    $b = $pickerBtns.Item($i)
    if (-not $b.Current.IsEnabled) { continue }
    $cls = [string]$b.Current.ClassName
    $nm = ([string]$b.Current.Name).Trim()
    if ($cls -match 'input-area-switch' -or $nm -match '打开模式选择器|mode picker|Switch model') {
        $modeBtn = $b
        break
    }
}
if ($null -ne $modeBtn) {
    $curModeName = ([string]$modeBtn.Current.Name).Trim()
    if ($curModeName -notmatch '(?i)\bNeon\b') {
        $opened = $false
        $ep = $null
        if ($modeBtn.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$ep)) {
            $ep.Expand()
            $opened = $true
        } else {
            $mip = $null
            if ($modeBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$mip)) {
                $mip.Invoke()
                $opened = $true
            }
        }
        if ($opened) {
            Start-Sleep -Milliseconds 220
            $condItem = New-Object System.Windows.Automation.OrCondition(
                (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::RadioButton)),
                (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::MenuItem)),
                (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)),
                (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))
            )
            $items = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condItem)
            $neonItem = $null
            for ($i = $items.Count - 1; $i -ge 0; $i--) {
                $it = $items.Item($i)
                if (-not $it.Current.IsEnabled) { continue }
                $inm = ([string]$it.Current.Name).Trim()
                if ($inm -match '(?i)\bNeon\b|更深入的分析' -and $inm -notmatch '打开模式选择器|Helium|Carbon') {
                    $neonItem = $it
                    break
                }
            }
            if ($null -ne $neonItem) {
                $nip = $null
                $nsp = $null
                if ($neonItem.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$nip)) {
                    $nip.Invoke()
                    Start-Sleep -Milliseconds 350
                } elseif ($neonItem.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$nsp)) {
                    $nsp.Select()
                    Start-Sleep -Milliseconds 350
                }
            }
        }
    }
}

# Target Gemini chat composer, strictly excluding Chromium Ctrl+F / search / address bar.
$condEdit = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document))
)
$edits = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condEdit)
$excludeEditRe = '在页面中查找|查找|搜索|地址栏|Find in page|Search|Address'
$preferEditNameRe = '为\s*Gemini\s*输入提示|接着提问|输入提示|Ask Gemini|Enter a prompt'
$preferEditClsRe = 'ql-editor|rich-textarea'
$target = $null
$fallback = $null
for ($i = $edits.Count - 1; $i -ge 0; $i--) {
    $el = $edits.Item($i)
    if (-not $el.Current.IsEnabled) { continue }
    $en = ([string]$el.Current.Name).Trim()
    $cls = ([string]$el.Current.ClassName).Trim()
    if ($en -match $excludeEditRe) { continue }
    $vp = $null
    if (-not $el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { continue }
    if ($vp.Current.IsReadOnly) { continue }
    if ($cls -match $preferEditClsRe -or $en -match $preferEditNameRe) {
        $target = $el
        break
    }
    if ($null -eq $fallback -and -not $el.Current.IsOffscreen -and $el.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit) {
        $fallback = $el
    }
}
if ($null -eq $target) { $target = $fallback }
if ($null -eq $target) { exit 4 }
$vp = $null
if (-not $target.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { exit 5 }
$vp.SetValue($msg)
$condBtn = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$sendBtn = $null
for ($attempt = 0; $attempt -lt 10 -and $null -eq $sendBtn; $attempt++) {
    Start-Sleep -Milliseconds 150
    $btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtn)
    $sendBtnFallback = $null
    for ($i = $btns.Count - 1; $i -ge 0; $i--) {
        $b = $btns.Item($i)
        if (-not $b.Current.IsEnabled) { continue }
        $name = [string]$b.Current.Name
        if ($name -match '发送|Send' -and $name -notmatch '允许|拒绝|风险|权限|命令|Allow|Deny|Delete') {
            if (-not $b.Current.IsOffscreen) { $sendBtn = $b; break }
            if ($null -eq $sendBtnFallback) { $sendBtnFallback = $b }
        }
    }
    if ($null -eq $sendBtn) { $sendBtn = $sendBtnFallback }
}
if ($null -eq $sendBtn) { exit 6 }
$ip = $null
if (-not $sendBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) { exit 7 }
$ip.Invoke()
exit 0
"""


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _bind_clipboard_apis():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    return user32, kernel32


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
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def load_effective_config(state_dir: Path) -> dict[str, Any]:
    prefs = _read_json(state_dir / "preferences.json")
    desktop_cfg: dict[str, Any] = {}
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        desktop_cfg = _read_json(Path(local_app) / "GeminiBridgeDesktop" / "config.json")

    def _bool(key: str, default: bool = False) -> bool:
        if isinstance(prefs.get(key), bool):
            return prefs[key]
        if isinstance(desktop_cfg.get(key), bool):
            return desktop_cfg[key]
        return default

    raw_pol = prefs.get("geminiRunCommandPolicy")
    if raw_pol not in ("allow", "ask", "deny"):
        raw_pol = desktop_cfg.get("geminiRunCommandPolicy")
    if raw_pol not in ("allow", "ask", "deny"):
        raw_pol = "allow" if _bool("autoAllowGeminiRunCommand", False) else "ask"

    connector = str(prefs.get("connectorName") or desktop_cfg.get("connectorName") or "Gemini Bridge").strip().lstrip("@")
    if not connector:
        connector = "Gemini Bridge"

    return {
        "goalModeEnabled": _bool("goalModeEnabled", False),
        "goalBackgroundUia": _bool("goalBackgroundUia", False),
        "geminiRunCommandPolicy": str(raw_pol),
        "connectorName": connector,
    }


def read_goal_state(state_dir: Path) -> tuple[Optional[dict[str, Any]], int, float]:
    """Return (active_goal, active_call_count, last_activity_epoch)."""
    goal = _read_json(state_dir / "active_goal.json")
    if not goal or goal.get("status") != "active":
        return None, 0, 0.0

    db_path = state_dir / "control.sqlite3"
    active_calls = 0
    last_ts = 0.0
    if db_path.is_file():
        con = None
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            try:
                row = con.execute("SELECT COUNT(*) FROM active_calls").fetchone()
                active_calls = int(row[0] or 0) if row else 0
            except sqlite3.Error:
                active_calls = 0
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
        except sqlite3.Error:
            pass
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


def find_gemini_window() -> Optional[int]:
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    candidates: list[tuple[int, int]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _exe_basename(pid: int) -> str:
        h = kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            sz = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            kernel32.CloseHandle(h)

    @EnumWindowsProc
    def _cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip().lower()
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value and _exe_basename(pid.value) == "gemini.exe":
            score = 100 + (40 if "gemini" in title else 0) + (10 if title else 0)
            if user32.IsIconic(hwnd):
                score -= 5
            candidates.append((score, int(hwnd)))
        return True

    user32.EnumWindows(_cb, 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def user_idle_ms() -> int:
    info = _LASTINPUTINFO(cbSize=ctypes.sizeof(_LASTINPUTINFO), dwTime=0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 10**9
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF


def get_clipboard_text() -> Optional[str]:
    user32, kernel32 = _bind_clipboard_apis()
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(ctypes.c_void_p(handle))
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(ctypes.c_void_p(handle))
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    user32, kernel32 = _bind_clipboard_apis()
    encoded = (text + "\0").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(ctypes.c_void_p(hmem))
        if not ptr:
            kernel32.GlobalFree(ctypes.c_void_p(hmem))
            return False
        ctypes.memmove(ptr, encoded, len(encoded))
        kernel32.GlobalUnlock(ctypes.c_void_p(hmem))
        if not user32.SetClipboardData(CF_UNICODETEXT, ctypes.c_void_p(hmem)):
            kernel32.GlobalFree(ctypes.c_void_p(hmem))
            return False
        return True
    finally:
        user32.CloseClipboard()


def wait_modifiers_released(timeout_ms: int = 250) -> None:
    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        if (
            not (user32.GetAsyncKeyState(VK_MENU) & 0x8000)
            and not (user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
            and not (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
        ):
            return
        time.sleep(0.015)


def send_key_chord(vks: list[int]) -> bool:
    events: list[_INPUT] = []
    for vk in vks:
        events.append(_INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk))))
    for vk in reversed(vks):
        events.append(
            _INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=KEYEVENTF_KEYUP)),
            )
        )
    arr = (_INPUT * len(events))(*events)
    return ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT)) == len(events)


def run_uia_scan(hwnd: int, dismiss_rest: bool, run_cmd_policy: str) -> str:
    env = os.environ.copy()
    env["GB_HWND"] = str(hwnd)
    env["GB_DISMISS_REST"] = "1" if dismiss_rest else "0"
    env["GB_RUN_CMD"] = run_cmd_policy
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", UIA_SCAN_SCRIPT],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _bind_focus_apis():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    return user32, kernel32


def _activate_hwnd(target_hwnd: int, prev_hwnd: Optional[int] = None) -> bool:
    if not target_hwnd:
        return False
    user32, kernel32 = _bind_focus_apis()
    if prev_hwnd is None:
        prev_hwnd = user32.GetForegroundWindow()
    if user32.IsIconic(target_hwnd):
        user32.ShowWindow(target_hwnd, SW_RESTORE)
        time.sleep(0.04)
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(prev_hwnd, None) if prev_hwnd else 0
    target_tid = user32.GetWindowThreadProcessId(target_hwnd, None)
    attached_fg = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
    attached_target = bool(
        target_tid and target_tid != cur_tid and target_tid != fg_tid and user32.AttachThreadInput(cur_tid, target_tid, True)
    )
    try:
        user32.BringWindowToTop(target_hwnd)
        user32.SetForegroundWindow(target_hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    return user32.GetForegroundWindow() == target_hwnd


def try_uia_send(hwnd: int, text: str) -> bool:
    user32, _ = _bind_focus_apis()
    prev_hwnd = user32.GetForegroundWindow()
    env = os.environ.copy()
    env["GB_HWND"] = str(hwnd)
    env["GB_TEXT"] = text
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", UIA_SEND_SCRIPT],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        if prev_hwnd and int(prev_hwnd) != int(hwnd):
            fg = user32.GetForegroundWindow()
            if fg and int(fg) == int(hwnd):
                _activate_hwnd(int(prev_hwnd), int(fg))
            else:
                time.sleep(0.12)
                fg2 = user32.GetForegroundWindow()
                if fg2 and int(fg2) == int(hwnd):
                    _activate_hwnd(int(prev_hwnd), int(fg2))


def foreground_send(hwnd: int, text: str) -> str:
    user32, _ = _bind_focus_apis()
    if user_idle_ms() < USER_IDLE_THRESHOLD_MS:
        return "busy"
    saved_clip = get_clipboard_text()
    if not set_clipboard_text(text):
        return "clipboard_failed"
    prev_hwnd = user32.GetForegroundWindow()
    if prev_hwnd != hwnd:
        _activate_hwnd(hwnd, prev_hwnd)
        time.sleep(0.10)
    else:
        time.sleep(0.03)
    if user32.GetForegroundWindow() != hwnd:
        if saved_clip is not None:
            set_clipboard_text(saved_clip)
        return "foreground_blocked"
    wait_modifiers_released(250)
    send_key_chord([VK_SHIFT, VK_ESCAPE])
    time.sleep(0.07)
    pasted = send_key_chord([VK_CONTROL, VK_V])
    if pasted:
        time.sleep(0.16)
        send_key_chord([VK_RETURN])
        time.sleep(0.12)
    if saved_clip is not None:
        time.sleep(0.12)
        set_clipboard_text(saved_clip)
    if prev_hwnd and int(prev_hwnd) != int(hwnd):
        _activate_hwnd(int(prev_hwnd), int(hwnd))
    return "sent" if pasted else "sendinput_failed"


def build_goal_prompt(goal: dict[str, Any], connector_name: str) -> str:
    objective = str(goal.get("objective") or "").strip()
    if not objective:
        return ""
    criteria = goal.get("criteria") if isinstance(goal.get("criteria"), list) else []
    criteria_text = f"；验收标准：{' / '.join(str(c) for c in criteria[:6])}" if criteria else ""
    return (
        f"@{connector_name} 继续完成目标：{objective}{criteria_text}。"
        "只要无硬性阻塞，请持续执行并轮询运行中的命令，不要停下等待回复；全部验收通过后调用 goal_finish。"
    )


def _open_stop_event(name: str):
    if not name or sys.platform != "win32":
        return None
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenEventW.restype = ctypes.c_void_p
    handle = kernel32.OpenEventW(SYNCHRONIZE, False, name)
    return handle or None


def _should_stop(stop_event) -> bool:
    if not stop_event:
        return False
    return ctypes.windll.kernel32.WaitForSingleObject(stop_event, 0) == WAIT_OBJECT_0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Gemini Bridge Session-1 background watcher")
    parser.add_argument("--state-dir", default="", help="GeminiBridge state directory")
    parser.add_argument("--stop-event", default="", help="Named Win32 stop event")
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        return 0

    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    state_dir = Path(args.state_dir) if args.state_dir else (Path(local_app) / "GeminiBridge")
    status_path = state_dir / "watcher_status.json"
    stop_event = _open_stop_event(args.stop_event)

    nudged_key = ""
    nudged_at = 0.0
    nudged_count = 0
    fail_backoff_until = 0.0
    last_event = "started"

    try:
        while not _should_stop(stop_event):
            now = time.time()
            cfg = load_effective_config(state_dir)
            goal_on = bool(cfg["goalModeEnabled"])
            run_pol = str(cfg["geminiRunCommandPolicy"])
            need_scan = goal_on or run_pol in ("allow", "deny")

            hwnd = find_gemini_window() if need_scan else None
            if hwnd is not None and need_scan:
                scan_out = run_uia_scan(hwnd, dismiss_rest=goal_on, run_cmd_policy=run_pol)
                if scan_out:
                    last_event = scan_out

            if goal_on and hwnd is not None:
                goal, active_calls, last_ts = read_goal_state(state_dir)
                if goal is None or active_calls > 0:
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
                            prompt = build_goal_prompt(goal, cfg["connectorName"])
                            if prompt:
                                sent_mode = ""
                                if cfg["goalBackgroundUia"] and try_uia_send(hwnd, prompt):
                                    sent_mode = "uia"
                                else:
                                    res = foreground_send(hwnd, prompt)
                                    if res == "sent":
                                        sent_mode = "foreground"
                                    elif res == "busy":
                                        last_event = "goal_deferred_user_busy"
                                    else:
                                        last_event = f"goal_error:{res}"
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
                    "geminiWindowFound": hwnd is not None,
                    "nudgedCount": nudged_count,
                    "lastEvent": last_event,
                },
            )
            if stop_event:
                if ctypes.windll.kernel32.WaitForSingleObject(stop_event, int(LOOP_INTERVAL_S * 1000)) == WAIT_OBJECT_0:
                    break
            else:
                time.sleep(LOOP_INTERVAL_S)
    finally:
        if stop_event:
            ctypes.windll.kernel32.CloseHandle(stop_event)
        _write_json_atomic(
            status_path,
            {"pid": os.getpid(), "updatedAt": int(time.time()), "stopped": True, "lastEvent": "stopped"},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
