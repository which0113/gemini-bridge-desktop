#!/usr/bin/env python3
"""Minimal one-way dispatcher for Gemini Desktop (Windows).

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
import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
import time
from typing import Optional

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

UIA_SEND_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$hwndVal = [IntPtr]::new([Int64]$env:GB_HWND)
$msg = [string]$env:GB_TEXT
if (-not $msg) { exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwndVal)
if ($null -eq $root) { exit 3 }

# Dismiss safe rest-reminder dialogs only (strictly exclude security/permission/risk dialogs).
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
$dismissed = $false
for ($d = $dlgs.Count - 1; $d -ge 0 -and -not $dismissed; $d--) {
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
    for ($i = $restBtns.Count - 1; $i -ge 0; $i--) {
        $b = $restBtns.Item($i)
        if (-not $b.Current.IsEnabled) { continue }
        $bn = ([string]$b.Current.Name).Trim()
        if ($bn -match $btnRe) {
            $rip = $null
            if ($b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$rip)) {
                $rip.Invoke()
                Start-Sleep -Milliseconds 250
                $dismissed = $true
                break
            }
        }
    }
}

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

# Target Gemini chat composer, strictly excluding Chromium's Ctrl+F find box / search / address bar.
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


def load_connector_name() -> str:
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        cfg_path = os.path.join(local_app, "GeminiBridgeDesktop", "config.json")
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                name = str(data.get("connectorName") or "").strip().lstrip("@")
                if name:
                    return name
            except Exception:
                pass
    return "Gemini Bridge"


def format_message(text: str, raw: bool = False) -> str:
    body = text.strip()
    if not body or raw or body.startswith("@"):
        return body
    return f"@{load_connector_name()} {body}"


def find_gemini_window() -> Optional[int]:
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    candidates: list[tuple[int, int, str]] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _get_exe_basename(pid: int) -> str:
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            kernel32.CloseHandle(handle)

    @EnumWindowsProc
    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.strip()
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        exe = _get_exe_basename(pid.value)
        if exe == "gemini.exe":
            score = 100
            if "gemini" in title.lower():
                score += 40
            if title:
                score += 10
            if user32.IsIconic(hwnd):
                score -= 5
            candidates.append((score, int(hwnd), title))
        return True

    user32.EnumWindows(_cb, 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def user_idle_ms() -> int:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    info = _LASTINPUTINFO(cbSize=ctypes.sizeof(_LASTINPUTINFO), dwTime=0)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 10**9
    tick = kernel32.GetTickCount()
    return (tick - info.dwTime) & 0xFFFFFFFF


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
    user32 = ctypes.windll.user32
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
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return sent == len(events)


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


def try_uia_send(hwnd: int, text: str) -> tuple[bool, int]:
    user32, _ = _bind_focus_apis()
    prev_hwnd = user32.GetForegroundWindow()
    env = os.environ.copy()
    env["GB_HWND"] = str(hwnd)
    env["GB_TEXT"] = text
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                UIA_SEND_SCRIPT,
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        return proc.returncode == 0, proc.returncode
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


def foreground_send(
    hwnd: int,
    text: str,
    require_idle: bool = False,
    restore_prev: bool = True,
) -> tuple[bool, str]:
    user32, _ = _bind_focus_apis()
    if require_idle and user_idle_ms() < 5000:
        return False, "user_busy"
    saved_clip = get_clipboard_text()
    if not set_clipboard_text(text):
        return False, "clipboard_write_failed"
    prev_hwnd = user32.GetForegroundWindow()
    if prev_hwnd != hwnd:
        _activate_hwnd(hwnd, prev_hwnd)
        time.sleep(0.10)
    else:
        time.sleep(0.03)
    if user32.GetForegroundWindow() != hwnd:
        if saved_clip is not None:
            set_clipboard_text(saved_clip)
        return False, "foreground_blocked"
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
    if restore_prev and prev_hwnd and int(prev_hwnd) != int(hwnd):
        _activate_hwnd(int(prev_hwnd), int(hwnd))
    return (True, "sent") if pasted else (False, "sendinput_failed")


def emit(payload: dict, as_json: bool) -> int:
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
    p_send.add_argument("--require-idle", action="store_true", help="In foreground mode, abort if user was active < 5s ago")
    p_send.add_argument("--no-restore", action="store_true", help="Do not restore previous foreground window")
    p_send.add_argument("--json", action="store_true", help="Print structured JSON result")
    p_send.add_argument("--dry-run", action="store_true", help="Resolve window and message without sending")
    args = parser.parse_args()

    if args.cmd != "send":
        return 1

    if sys.platform != "win32":
        return emit({"ok": False, "error": "windows_only"}, args.json)

    raw_text = sys.stdin.read() if args.message == "-" or (args.message is None and not sys.stdin.isatty()) else (args.message or "")
    text = format_message(raw_text, raw=args.raw)
    if not text:
        return emit({"ok": False, "error": "empty_message"}, args.json)

    hwnd = find_gemini_window()
    if hwnd is None:
        return emit({"ok": False, "error": "gemini_window_not_found"}, args.json)

    if args.dry_run:
        return emit({"ok": True, "mode": "dry-run", "hwnd": hwnd, "text": text}, args.json)

    if args.mode in ("auto", "uia"):
        ok, code = try_uia_send(hwnd, text)
        if ok:
            return emit({"ok": True, "mode": "uia", "hwnd": hwnd}, args.json)
        if args.mode == "uia":
            return emit({"ok": False, "mode": "uia", "hwnd": hwnd, "error": f"uia_failed_exit_{code}"}, args.json)

    ok, detail = foreground_send(
        hwnd,
        text,
        require_idle=args.require_idle,
        restore_prev=not args.no_restore,
    )
    if ok:
        return emit({"ok": True, "mode": "foreground", "hwnd": hwnd}, args.json)
    return emit({"ok": False, "mode": "foreground", "hwnd": hwnd, "error": detail}, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
