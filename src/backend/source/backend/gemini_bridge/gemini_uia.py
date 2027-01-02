"""Shared Windows Win32 & UI Automation helpers for Gemini Desktop.

Single source of truth imported by both `gb_watcher.py` (Service Session-1 worker)
and `scripts/gb.py` (standalone CLI dispatcher).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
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
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
MAX_CLIPBOARD_WCHARS = 1_048_576


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


if sys.platform == "win32":
    _expected_input_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(_INPUT) == _expected_input_size, (
        f"Unexpected Win32 INPUT size: {ctypes.sizeof(_INPUT)} != {_expected_input_size}"
    )


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


_WIN32_LOCK = threading.Lock()
_USER32 = None
_KERNEL32 = None


def bind_win32_apis():
    """Bind all Win32 functions with explicit 64-bit safe argtypes/restype."""
    global _USER32, _KERNEL32
    if _USER32 is not None and _KERNEL32 is not None:
        return _USER32, _KERNEL32
    with _WIN32_LOCK:
        if _USER32 is not None and _KERNEL32 is not None:
            return _USER32, _KERNEL32
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        # Window enumeration & focus
        u32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        u32.EnumWindows.restype = wintypes.BOOL
        u32.IsWindow.argtypes = [wintypes.HWND]
        u32.IsWindow.restype = wintypes.BOOL
        u32.IsWindowVisible.argtypes = [wintypes.HWND]
        u32.IsWindowVisible.restype = wintypes.BOOL
        u32.IsIconic.argtypes = [wintypes.HWND]
        u32.IsIconic.restype = wintypes.BOOL
        u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
        u32.GetWindowRect.restype = wintypes.BOOL
        u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u32.GetWindowTextLengthW.restype = ctypes.c_int
        u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetWindowTextW.restype = ctypes.c_int
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u32.GetWindowThreadProcessId.restype = wintypes.DWORD
        u32.GetForegroundWindow.argtypes = []
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.SetForegroundWindow.argtypes = [wintypes.HWND]
        u32.SetForegroundWindow.restype = wintypes.BOOL
        u32.BringWindowToTop.argtypes = [wintypes.HWND]
        u32.BringWindowToTop.restype = wintypes.BOOL
        u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.ShowWindow.restype = wintypes.BOOL
        u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        u32.AttachThreadInput.restype = wintypes.BOOL

        # Input & idle
        u32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
        u32.GetLastInputInfo.restype = wintypes.BOOL
        u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u32.GetAsyncKeyState.restype = ctypes.c_short
        u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        u32.SendInput.restype = wintypes.UINT

        # Clipboard
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.CloseClipboard.argtypes = []
        u32.CloseClipboard.restype = wintypes.BOOL
        u32.EmptyClipboard.argtypes = []
        u32.EmptyClipboard.restype = wintypes.BOOL
        u32.GetClipboardData.argtypes = [wintypes.UINT]
        u32.GetClipboardData.restype = ctypes.c_void_p
        u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
        u32.SetClipboardData.restype = ctypes.c_void_p

        # Kernel32 memory, process & sync
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.restype = wintypes.BOOL
        k32.GlobalFree.argtypes = [ctypes.c_void_p]
        k32.GlobalFree.restype = ctypes.c_void_p
        k32.GlobalSize.argtypes = [ctypes.c_void_p]
        k32.GlobalSize.restype = ctypes.c_size_t
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
        ]
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.GetCurrentThreadId.argtypes = []
        k32.GetCurrentThreadId.restype = wintypes.DWORD
        k32.GetTickCount.argtypes = []
        k32.GetTickCount.restype = wintypes.DWORD
        k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenEventW.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD

        _USER32, _KERNEL32 = u32, k32
        return _USER32, _KERNEL32


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def desktop_config_path() -> Optional[Path]:
    override = os.environ.get("GEMINI_BRIDGE_DESKTOP_DIR", "").strip()
    if override:
        return Path(override) / "config.json"
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "GeminiBridgeDesktop" / "config.json"
    return None


def default_state_dir() -> Path:
    override = os.environ.get("GEMINI_BRIDGE_STATE_DIR", "").strip()
    if override:
        return Path(override)
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "GeminiBridge"
    return Path.home() / ".gemini-bridge"


def load_effective_config(state_dir: Optional[Path] = None) -> dict[str, Any]:
    sdir = Path(state_dir) if state_dir is not None else default_state_dir()
    prefs = _read_json(sdir / "preferences.json")
    dpath = desktop_config_path()
    desktop_cfg = _read_json(dpath) if dpath else {}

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

    connector = str(
        prefs.get("connectorName") or desktop_cfg.get("connectorName") or "Gemini Bridge"
    ).strip().lstrip("@")
    if not connector:
        connector = "Gemini Bridge"

    target_model = prefs.get("targetModel")
    if not isinstance(target_model, str):
        target_model = desktop_cfg.get("targetModel")
    if not isinstance(target_model, str):
        target_model = "Neon"

    return {
        "goalModeEnabled": _bool("goalModeEnabled", False),
        "goalBackgroundUia": _bool("goalBackgroundUia", False),
        "geminiRunCommandPolicy": str(raw_pol),
        "connectorName": connector,
        "targetModel": target_model.strip(),
    }


def _open_clipboard_with_retry(u32, retries: int = 5, delay_s: float = 0.02) -> bool:
    for _ in range(retries):
        if u32.OpenClipboard(None):
            return True
        time.sleep(delay_s)
    return False


def get_clipboard_text() -> Optional[str]:
    if sys.platform != "win32":
        return None
    u32, k32 = bind_win32_apis()
    if not _open_clipboard_with_retry(u32):
        return None
    try:
        handle = u32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        byte_size = int(k32.GlobalSize(ctypes.c_void_p(handle)) or 0)
        max_wchars = min(byte_size // 2, MAX_CLIPBOARD_WCHARS) if byte_size > 0 else MAX_CLIPBOARD_WCHARS
        if max_wchars <= 0:
            return ""
        ptr = k32.GlobalLock(ctypes.c_void_p(handle))
        if not ptr:
            return None
        try:
            raw = ctypes.string_at(ptr, max_wchars * 2)
            text = raw.decode("utf-16-le", errors="replace")
            nul = text.find("\x00")
            return text[:nul] if nul >= 0 else text
        finally:
            k32.GlobalUnlock(ctypes.c_void_p(handle))
    finally:
        u32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    if sys.platform != "win32":
        return False
    u32, k32 = bind_win32_apis()
    encoded = (text + "\0").encode("utf-16-le")
    if not _open_clipboard_with_retry(u32):
        return False
    try:
        u32.EmptyClipboard()
        hmem = k32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = k32.GlobalLock(ctypes.c_void_p(hmem))
        if not ptr:
            k32.GlobalFree(ctypes.c_void_p(hmem))
            return False
        ctypes.memmove(ptr, encoded, len(encoded))
        k32.GlobalUnlock(ctypes.c_void_p(hmem))
        if not u32.SetClipboardData(CF_UNICODETEXT, ctypes.c_void_p(hmem)):
            k32.GlobalFree(ctypes.c_void_p(hmem))
            return False
        return True
    finally:
        u32.CloseClipboard()


def user_idle_ms() -> int:
    if sys.platform != "win32":
        return 10**9
    u32, k32 = bind_win32_apis()
    info = _LASTINPUTINFO(cbSize=ctypes.sizeof(_LASTINPUTINFO), dwTime=0)
    if not u32.GetLastInputInfo(ctypes.byref(info)):
        return 10**9
    return (int(k32.GetTickCount()) - int(info.dwTime)) & 0xFFFFFFFF


def wait_modifiers_released(timeout_ms: int = 250) -> None:
    if sys.platform != "win32":
        return
    u32, _ = bind_win32_apis()
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        if (
            not (u32.GetAsyncKeyState(VK_MENU) & 0x8000)
            and not (u32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
            and not (u32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
        ):
            return
        time.sleep(0.015)


def send_key_chord(vks: list[int]) -> bool:
    if sys.platform != "win32" or not vks:
        return False
    u32, _ = bind_win32_apis()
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
    sent = u32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return int(sent) == len(events)


def find_gemini_window() -> Optional[int]:
    """Locate the primary Gemini Desktop window using size, foreground, and title scoring."""
    if sys.platform != "win32":
        return None
    u32, k32 = bind_win32_apis()
    own_pid = os.getpid()
    fg_hwnd = u32.GetForegroundWindow()
    candidates: list[tuple[int, int]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _exe_basename(pid: int) -> str:
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            sz = wintypes.DWORD(len(buf))
            if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(sz)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))

    @EnumWindowsProc
    def _cb(hwnd, _lp):
        if not u32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value or int(pid.value) == own_pid:
            return True
        if _exe_basename(int(pid.value)) != "gemini.exe":
            return True
        rect = _RECT()
        iconic = bool(u32.IsIconic(hwnd))
        area_bonus = 0
        if not iconic and u32.GetWindowRect(hwnd, ctypes.byref(rect)):
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w < 320 or h < 220:
                return True
            area_bonus = min((w * h) // 50_000, 40)
        length = u32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip().lower()
        score = 100 + area_bonus
        if "gemini" in title:
            score += 40
        if title:
            score += 10
        if fg_hwnd and int(hwnd) == int(fg_hwnd):
            score += 30
        if iconic:
            score -= 10
        candidates.append((score, int(hwnd)))
        return True

    cb = _cb
    u32.EnumWindows(ctypes.cast(cb, ctypes.c_void_p), 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def activate_hwnd(target_hwnd: int, prev_hwnd: Optional[int] = None) -> bool:
    if sys.platform != "win32" or not target_hwnd:
        return False
    u32, k32 = bind_win32_apis()
    if not u32.IsWindow(target_hwnd):
        return False
    if prev_hwnd is None:
        prev_hwnd = u32.GetForegroundWindow()
    if u32.IsIconic(target_hwnd):
        u32.ShowWindow(target_hwnd, SW_RESTORE)
        time.sleep(0.04)
    cur_tid = k32.GetCurrentThreadId()
    fg_tid = u32.GetWindowThreadProcessId(prev_hwnd, None) if prev_hwnd else 0
    target_tid = u32.GetWindowThreadProcessId(target_hwnd, None)
    attached_fg = bool(fg_tid and fg_tid != cur_tid and u32.AttachThreadInput(cur_tid, fg_tid, True))
    attached_target = bool(
        target_tid and target_tid != cur_tid and target_tid != fg_tid and u32.AttachThreadInput(cur_tid, target_tid, True)
    )
    try:
        u32.BringWindowToTop(target_hwnd)
        u32.SetForegroundWindow(target_hwnd)
    finally:
        if attached_target:
            u32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            u32.AttachThreadInput(cur_tid, fg_tid, False)
    fg_now = u32.GetForegroundWindow()
    return bool(fg_now and int(fg_now) == int(target_hwnd))


def restore_if_stolen(prev_hwnd: Optional[int], gemini_hwnd: int) -> None:
    if sys.platform != "win32" or not prev_hwnd or int(prev_hwnd) == int(gemini_hwnd):
        return
    u32, _ = bind_win32_apis()
    if not u32.IsWindow(prev_hwnd):
        return
    fg = u32.GetForegroundWindow()
    if fg and int(fg) == int(gemini_hwnd):
        activate_hwnd(int(prev_hwnd), int(fg))
        return
    time.sleep(0.12)
    fg2 = u32.GetForegroundWindow()
    if fg2 and int(fg2) == int(gemini_hwnd) and u32.IsWindow(prev_hwnd):
        activate_hwnd(int(prev_hwnd), int(fg2))


def foreground_send(
    hwnd: int,
    text: str,
    *,
    require_idle: bool = True,
    idle_ms_threshold: int = 5000,
    restore_prev: bool = True,
) -> tuple[bool, str]:
    """Method A fallback: clipboard backup/restore + foreground paste + Enter."""
    if sys.platform != "win32":
        return False, "windows_only"
    u32, _ = bind_win32_apis()
    if require_idle and user_idle_ms() < idle_ms_threshold:
        return False, "user_busy"
    saved_clip = get_clipboard_text()
    if not set_clipboard_text(text):
        return False, "clipboard_write_failed"
    prev_hwnd = u32.GetForegroundWindow()
    if not prev_hwnd or int(prev_hwnd) != int(hwnd):
        activate_hwnd(hwnd, prev_hwnd)
        time.sleep(0.10)
    else:
        time.sleep(0.03)
    fg_now = u32.GetForegroundWindow()
    if not fg_now or int(fg_now) != int(hwnd):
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
    if restore_prev and prev_hwnd and int(prev_hwnd) != int(hwnd) and u32.IsWindow(prev_hwnd):
        activate_hwnd(int(prev_hwnd), int(hwnd))
    return (True, "sent") if pasted else (False, "sendinput_failed")


# Persistent PowerShell UIA Worker Script (JSON lines over stdin -> stdout).
# Keeps CLR + UIAutomation assemblies warm across requests instead of spawning
# powershell.exe every 2.5 seconds.
_UIA_WORKER_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$condText = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::Text
)
$condBtn = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::Button
)
$condDlg = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Pane)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Group))
)
$condEdit = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document))
)
$condModeItem = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::RadioButton)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::MenuItem)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))
)

$restRe = '休息一下|休息一会|休息一会儿|休息片刻|注意休息|稍微休息|聊了好一会儿|而不是真人|长时间.{0,6}(?:使用|对话)|take\s+a\s+break|time\s+for\s+a\s+break|step\s+away|been\s+chatting\s+for'
$unsafeRe = '风险|权限|命令|敏感|允许|拒绝|删除|risk|permission|command|approve|deny|delete|security'
$restBtnRe = '^(我知道了|知道了|继续|继续聊天|确定|好的|继续使用|关闭|Got it|Continue|OK|Okay|Dismiss|Keep going|Close)$'
$excludeEditRe = '在页面中查找|查找|搜索|地址栏|Find in page|Search|Address'
$preferEditNameRe = '为\s*Gemini\s*输入提示|接着提问|输入提示|Ask Gemini|Enter a prompt'
$preferEditClsRe = 'ql-editor|rich-textarea'

function Dismiss-RestDialog($root) {
    $dlgs = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condDlg)
    for ($d = $dlgs.Count - 1; $d -ge 0; $d--) {
        try {
            $dlg = $dlgs.Item($d)
            $locType = [string]$dlg.Current.LocalizedControlType
            if ($dlg.Current.ControlType -ne [System.Windows.Automation.ControlType]::Window -and $locType -notmatch '(?i)dialog|对话框') {
                continue
            }
            $dlgText = [string]$dlg.Current.Name
            $txtNodes = $dlg.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condText)
            for ($i = 0; $i -lt $txtNodes.Count; $i++) {
                try { $dlgText += ' ' + [string]$txtNodes.Item($i).Current.Name } catch { continue }
                if ($dlgText.Length -gt 650) { break }
            }
            if (-not $dlgText -or $dlgText.Length -gt 650) { continue }
            if ($dlgText -notmatch $restRe -or $dlgText -match $unsafeRe) { continue }
            $restBtns = $dlg.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtn)
            for ($i = $restBtns.Count - 1; $i -ge 0; $i--) {
                try {
                    $b = $restBtns.Item($i)
                    if (-not $b.Current.IsEnabled) { continue }
                    $bn = ([string]$b.Current.Name).Trim()
                    if ($bn -match $restBtnRe) {
                        $rip = $null
                        if ($b.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$rip)) {
                            $rip.Invoke()
                            Start-Sleep -Milliseconds 220
                            return $true
                        }
                    }
                } catch { continue }
            }
        } catch { continue }
    }
    return $false
}

function Handle-RunCommand($root, [string]$pol) {
    if ($pol -ne 'allow' -and $pol -ne 'deny') { return $false }
    $txts = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condText)
    $hasRunCmd = $false
    for ($i = $txts.Count - 1; $i -ge 0; $i--) {
        try {
            $n = ([string]$txts.Item($i).Current.Name).Trim()
            if ($n -match '^(运行命令|Run command)$') { $hasRunCmd = $true; break }
        } catch { continue }
    }
    if (-not $hasRunCmd) { return $false }
    $btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtn)
    $targetBtn = $null
    if ($pol -eq 'deny') {
        for ($i = $btns.Count - 1; $i -ge 0; $i--) {
            try {
                $b = $btns.Item($i)
                if (-not $b.Current.IsEnabled) { continue }
                if (([string]$b.Current.Name).Trim() -match '^(拒绝|Deny)$') { $targetBtn = $b; break }
            } catch { continue }
        }
    } else {
        $fallbackBtn = $null
        for ($i = $btns.Count - 1; $i -ge 0; $i--) {
            try {
                $b = $btns.Item($i)
                if (-not $b.Current.IsEnabled) { continue }
                $bn = ([string]$b.Current.Name).Trim()
                if ($bn -match '^(始终允许|总是允许|Always allow)$') { $targetBtn = $b; break }
                if ($null -eq $fallbackBtn -and $bn -match '^(允许|Allow)$') { $fallbackBtn = $b }
            } catch { continue }
        }
        if ($null -eq $targetBtn) { $targetBtn = $fallbackBtn }
    }
    if ($null -ne $targetBtn) {
        try {
            $ip = $null
            if ($targetBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {
                $ip.Invoke()
                return $true
            }
        } catch {}
    }
    return $false
}

function Ensure-TargetModel($root, [string]$targetModel) {
    if (-not $targetModel) { return }
    $escaped = [Regex]::Escape($targetModel)
    $pickerBtns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtn)
    $modeBtn = $null
    for ($i = $pickerBtns.Count - 1; $i -ge 0; $i--) {
        try {
            $b = $pickerBtns.Item($i)
            if (-not $b.Current.IsEnabled) { continue }
            $cls = [string]$b.Current.ClassName
            $nm = ([string]$b.Current.Name).Trim()
            if ($cls -match 'input-area-switch' -or $nm -match '打开模式选择器|mode picker|Switch model') {
                $modeBtn = $b; break
            }
        } catch { continue }
    }
    if ($null -eq $modeBtn) { return }
    try {
        $curModeName = ([string]$modeBtn.Current.Name).Trim()
        if ($curModeName -match "(?i)\b$escaped\b") { return }
    } catch { return }
    $opened = $false
    $ep = $null
    try {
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
    } catch { return }
    if (-not $opened) { return }
    Start-Sleep -Milliseconds 220
    $items = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condModeItem)
    $matchItem = $null
    $extraAlias = if ($targetModel -ieq 'Neon') { '|更深入的分析' } else { '' }
    for ($i = $items.Count - 1; $i -ge 0; $i--) {
        try {
            $it = $items.Item($i)
            if (-not $it.Current.IsEnabled) { continue }
            $inm = ([string]$it.Current.Name).Trim()
            if ($inm -match "(?i)\b$escaped\b$extraAlias" -and $inm -notmatch '打开模式选择器|mode picker') {
                $matchItem = $it; break
            }
        } catch { continue }
    }
    $switched = $false
    if ($null -ne $matchItem) {
        try {
            $nip = $null
            $nsp = $null
            if ($matchItem.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$nip)) {
                $nip.Invoke()
                $switched = $true
            } elseif ($matchItem.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$nsp)) {
                $nsp.Select()
                $switched = $true
            }
        } catch {}
    }
    if ($switched) {
        Start-Sleep -Milliseconds 350
    } elseif ($null -ne $ep) {
        try { $ep.Collapse() } catch {}
    }
}

function Send-Message($root, [string]$msg, [string]$targetModel, [bool]$dismissRest) {
    if (-not $msg) { return @{ ok = $false; code = 2; error = 'empty_message' } }
    if ($dismissRest) { $null = Dismiss-RestDialog $root }
    Ensure-TargetModel $root $targetModel
    $edits = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condEdit)
    $target = $null
    $fallback = $null
    for ($i = $edits.Count - 1; $i -ge 0; $i--) {
        try {
            $el = $edits.Item($i)
            if (-not $el.Current.IsEnabled) { continue }
            $en = ([string]$el.Current.Name).Trim()
            $cls = ([string]$el.Current.ClassName).Trim()
            if ($en -match $excludeEditRe) { continue }
            $vp = $null
            if (-not $el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { continue }
            if ($vp.Current.IsReadOnly) { continue }
            if ($cls -match $preferEditClsRe -or $en -match $preferEditNameRe) {
                $target = $el; break
            }
            if ($null -eq $fallback -and -not $el.Current.IsOffscreen -and $el.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit) {
                $fallback = $el
            }
        } catch { continue }
    }
    if ($null -eq $target) { $target = $fallback }
    if ($null -eq $target) { return @{ ok = $false; code = 4; error = 'composer_not_found' } }
    $vp = $null
    if (-not $target.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
        return @{ ok = $false; code = 5; error = 'value_pattern_missing' }
    }
    $vp.SetValue($msg)
    $sendBtn = $null
    for ($attempt = 0; $attempt -lt 10 -and $null -eq $sendBtn; $attempt++) {
        Start-Sleep -Milliseconds 150
        $btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condBtn)
        $sendBtnFallback = $null
        for ($i = $btns.Count - 1; $i -ge 0; $i--) {
            try {
                $b = $btns.Item($i)
                if (-not $b.Current.IsEnabled) { continue }
                $name = ([string]$b.Current.Name).Trim()
                if ($name -match '^(发送|发送消息|提交|Send|Send message)$' -or (
                    $name -match '发送|Send' -and $name -notmatch '反馈|feedback|允许|拒绝|风险|权限|命令|Allow|Deny|Delete'
                )) {
                    if (-not $b.Current.IsOffscreen) { $sendBtn = $b; break }
                    if ($null -eq $sendBtnFallback) { $sendBtnFallback = $b }
                }
            } catch { continue }
        }
        if ($null -eq $sendBtn) { $sendBtn = $sendBtnFallback }
    }
    if ($null -eq $sendBtn) { return @{ ok = $false; code = 6; error = 'send_button_not_found' } }
    $ip = $null
    if (-not $sendBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {
        return @{ ok = $false; code = 7; error = 'invoke_pattern_missing' }
    }
    $ip.Invoke()
    return @{ ok = $true; code = 0 }
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    if (-not $line.Trim()) { continue }
    $resp = @{ ok = $false; code = 1; error = 'unknown' }
    try {
        $req = $line | ConvertFrom-Json
        $hwndVal = [IntPtr]::new([Int64]$req.hwnd)
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwndVal)
        if ($null -eq $root) {
            $resp = @{ ok = $false; code = 3; error = 'root_not_found' }
        } elseif ($req.op -eq 'scan') {
            $events = @()
            if ([bool]$req.dismissRest) {
                if (Dismiss-RestDialog $root) { $events += 'rest_dismissed' }
            }
            $pol = [string]$req.runCmdPolicy
            if ($pol -eq 'allow' -or $pol -eq 'deny') {
                if (Handle-RunCommand $root $pol) { $events += "run_cmd_$pol" }
            }
            $resp = @{ ok = $true; code = 0; events = ($events -join ',') }
        } elseif ($req.op -eq 'send') {
            $resp = Send-Message $root ([string]$req.text) ([string]$req.targetModel) ([bool]$req.dismissRest)
        } else {
            $resp = @{ ok = $false; code = 1; error = 'unsupported_op' }
        }
    } catch {
        $resp = @{ ok = $false; code = 9; error = $_.Exception.Message }
    }
    [Console]::Out.WriteLine(($resp | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
}
"""


class PersistentUiaWorker:
    """Thread-safe persistent PowerShell UIA worker with hard per-request timeout."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None

    def _start_locked(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self.close_locked()
        self._proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                _UIA_WORKER_PS,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        return self._proc

    def close_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except OSError:
                pass
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self.close_locked()

    def request(self, payload: dict[str, Any], timeout_s: float = 15.0) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"ok": False, "code": 1, "error": "windows_only"}
        with self._lock:
            try:
                proc = self._start_locked()
                assert proc.stdin is not None and proc.stdout is not None
                line_in = json.dumps(payload, ensure_ascii=False) + "\n"
                proc.stdin.write(line_in)
                proc.stdin.flush()

                out_holder: list[str] = []
                err_holder: list[BaseException] = []

                def _reader() -> None:
                    try:
                        out_holder.append(proc.stdout.readline())
                    except BaseException as exc:
                        err_holder.append(exc)

                t = threading.Thread(target=_reader, daemon=True)
                t.start()
                t.join(timeout=timeout_s)
                if t.is_alive():
                    self.close_locked()
                    return {"ok": False, "code": 124, "error": "uia_timeout"}
                if err_holder or not out_holder or not out_holder[0].strip():
                    self.close_locked()
                    return {"ok": False, "code": 10, "error": "uia_worker_closed"}
                return json.loads(out_holder[0])
            except (OSError, ValueError) as exc:
                self.close_locked()
                return {"ok": False, "code": 11, "error": str(exc)}


def uia_send_message(
    worker: PersistentUiaWorker,
    hwnd: int,
    text: str,
    *,
    target_model: str = "Neon",
    dismiss_rest: bool = True,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    """Send a prompt via UIA and restore prev_hwnd if Chromium grabbed focus."""
    if sys.platform != "win32":
        return {"ok": False, "code": 1, "error": "windows_only"}
    u32, _ = bind_win32_apis()
    prev_hwnd = u32.GetForegroundWindow()
    try:
        return worker.request(
            {
                "op": "send",
                "hwnd": int(hwnd),
                "text": text,
                "targetModel": target_model,
                "dismissRest": bool(dismiss_rest),
            },
            timeout_s=timeout_s,
        )
    finally:
        restore_if_stolen(prev_hwnd, hwnd)
