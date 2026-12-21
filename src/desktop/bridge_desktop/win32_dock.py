"""Windows 原生交互层：Gemini 窗口探测、剪贴板粘贴、系统托盘、全局热键与单实例。

严格零侵入设计：仅通过标准 Win32 API 与官方 Gemini.exe 交互，
绝不注入、Hook 或修改官方桌面端任何文件与内存。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import sys
import threading
import time
from typing import Callable

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    shell32 = ctypes.windll.shell32
else:  # pragma: no cover
    user32 = kernel32 = shell32 = None

# Win32 常量
SW_RESTORE = 9
SW_SHOW = 5
GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

MOD_ALT = 0x0001
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_USER = 0x0400
WM_TRAY = WM_USER + 42
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_DESTROY = 0x0002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_V = 0x56
VK_ESCAPE = 0x1B
VK_O = 0x4F

if IS_WINDOWS:
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.LoadIconW.restype = wintypes.HICON
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = wintypes.SHORT
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


@dataclass(frozen=True)
class GeminiWindowState:
    found: bool
    hwnd: int = 0
    rect: Rect | None = None
    minimized: bool = False
    is_foreground: bool = False
    title: str = ""


def enable_high_dpi() -> None:
    """启用 Windows Per-Monitor DPI v2，确保高分屏下字体与控件锐利清晰。"""
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def detect_windows_dark_mode() -> bool:
    """读取 Windows 应用浅/深色系统主题，默认浅色。"""
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return False


def _get_window_rect(hwnd: int) -> Rect | None:
    if not IS_WINDOWS or not hwnd:
        return None
    r = wintypes.RECT()
    if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
        return Rect(r.left, r.top, r.right, r.bottom)
    return None


def _get_process_basename(pid: int) -> str:
    if not IS_WINDOWS or pid <= 0:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    except Exception:
        pass
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _get_window_title(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(wintypes.HWND(hwnd), buf, length + 1)
    return buf.value


_CACHED_GEMINI_HWND: int = 0


def resolve_toplevel_hwnd(hwnd: int) -> int:
    """将 Tk 的 winfo_id() 子句柄解析为真实的 Win32 顶层窗口句柄（GA_ROOT）。"""
    if not IS_WINDOWS or not hwnd:
        return int(hwnd or 0)
    try:
        top = int(user32.GetAncestor(wintypes.HWND(hwnd), GA_ROOT) or 0)
        return top if top else int(hwnd)
    except Exception:
        return int(hwnd)


def find_gemini_desktop_window(own_hwnds: set[int] | None = None) -> GeminiWindowState:
    """查找官方 Gemini Windows 桌面端（Gemini.exe）主窗口句柄。"""
    global _CACHED_GEMINI_HWND
    if not IS_WINDOWS:
        return GeminiWindowState(found=False)

    skip = own_hwnds or set()
    own_pid = os.getpid()
    fg_hwnd = int(user32.GetForegroundWindow() or 0)

    if _CACHED_GEMINI_HWND and _CACHED_GEMINI_HWND not in skip:
        cached = wintypes.HWND(_CACHED_GEMINI_HWND)
        if user32.IsWindow(cached) and user32.IsWindowVisible(cached):
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(cached, ctypes.byref(pid))
            if int(pid.value) != own_pid and _get_process_basename(int(pid.value)) == "gemini.exe":
                minimized = bool(user32.IsIconic(cached))
                rect = _get_window_rect(_CACHED_GEMINI_HWND)
                is_fg = _CACHED_GEMINI_HWND == fg_hwnd
                fg_is_other_gemini = False
                if not is_fg and fg_hwnd and fg_hwnd not in skip:
                    fg_pid = wintypes.DWORD(0)
                    user32.GetWindowThreadProcessId(wintypes.HWND(fg_hwnd), ctypes.byref(fg_pid))
                    if int(fg_pid.value) != own_pid and _get_process_basename(int(fg_pid.value)) == "gemini.exe":
                        fg_is_other_gemini = True
                if not fg_is_other_gemini and (minimized or (rect is not None and rect.width >= 320 and rect.height >= 220)):
                    return GeminiWindowState(
                        found=True,
                        hwnd=_CACHED_GEMINI_HWND,
                        rect=rect or Rect(0, 0, 0, 0),
                        minimized=minimized,
                        is_foreground=is_fg,
                        title=_get_window_title(_CACHED_GEMINI_HWND),
                    )
        _CACHED_GEMINI_HWND = 0

    candidates: list[tuple[int, int, Rect, bool, bool, str]] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd_val: int, _lparam: int) -> bool:
        hwnd_int = int(hwnd_val)
        if hwnd_int in skip:
            return True
        if not user32.IsWindowVisible(hwnd_val):
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd_val, ctypes.byref(pid))
        if int(pid.value) == own_pid:
            return True
        if _get_process_basename(int(pid.value)) != "gemini.exe":
            return True
        minimized = bool(user32.IsIconic(hwnd_val))
        rect = _get_window_rect(hwnd_int)
        if not minimized and (rect is None or rect.width < 320 or rect.height < 220):
            return True
        title = _get_window_title(hwnd_int)
        area = (rect.width * rect.height) if rect else 0
        is_fg = hwnd_int == fg_hwnd
        score = (10_000_000 if is_fg else 0) + (5_000_000 if "gemini" in title.lower() else 0) + area
        candidates.append((score, hwnd_int, rect or Rect(0, 0, 0, 0), minimized, is_fg, title))
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    if not candidates:
        return GeminiWindowState(found=False)

    candidates.sort(key=lambda item: item[0], reverse=True)
    _, hwnd_int, rect, minimized, is_fg, title = candidates[0]
    _CACHED_GEMINI_HWND = hwnd_int
    return GeminiWindowState(
        found=True,
        hwnd=hwnd_int,
        rect=rect,
        minimized=minimized,
        is_foreground=is_fg,
        title=title,
    )


def activate_existing_window(title: str = "Gemini Bridge") -> bool:
    """激活已经运行的同名窗口（用于重复启动时唤出已有实例）。"""
    if not IS_WINDOWS:
        return False
    try:
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def set_clipboard_text(text: str) -> bool:
    """通过 Win32 API 安全写入 UTF-16 文本到系统剪贴板。"""
    if not IS_WINDOWS:
        return False
    data = (text + "\0").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return False
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            return False
        return True
    finally:
        user32.CloseClipboard()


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
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _wait_modifiers_released(timeout_sec: float = 0.25) -> None:
    """若由全局快捷键 Alt+Shift+G 触发，等待修饰键抬起再发送组合键防止串键。"""
    if not IS_WINDOWS:
        return
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        alt_down = bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000)
        shift_down = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
        ctrl_down = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
        if not alt_down and not shift_down and not ctrl_down:
            return
        time.sleep(0.015)


def _send_key_chord(vks: list[int]) -> bool:
    """使用标准 40 字节 64 位 INPUT 结构发送组合键（依次按下，逆序抬起）。"""
    if not IS_WINDOWS or not vks:
        return False
    events: list[tuple[int, int]] = [(vk, 0) for vk in vks] + [(vk, KEYEVENTF_KEYUP) for vk in reversed(vks)]
    arr = (_INPUT * len(events))()
    for idx, (vk, flags) in enumerate(events):
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].union.ki.wVk = vk
        arr[idx].union.ki.dwFlags = flags
    sent = int(user32.SendInput(len(events), ctypes.byref(arr), ctypes.sizeof(_INPUT)))
    return sent == len(events)


def _send_ctrl_v() -> bool:
    return _send_key_chord([VK_CONTROL, VK_V])


def focus_and_paste_into_gemini(
    text: str,
    gemini_hwnd: int = 0,
    *,
    paste: bool = True,
    new_chat: bool = False,
) -> tuple[bool, str]:
    """写入剪贴板；使用官方原生快捷键（Shift+Esc 聚焦输入框 / Ctrl+Shift+O 新建对话）+ Ctrl+V 零点击贴入。"""
    if not set_clipboard_text(text):
        return False, "写入系统剪贴板失败"
    if not paste or not IS_WINDOWS:
        return True, "已复制到剪贴板"

    hwnd = gemini_hwnd
    if not hwnd or not user32.IsWindow(wintypes.HWND(hwnd)):
        st = find_gemini_desktop_window()
        hwnd = st.hwnd if st.found else 0
    if not hwnd:
        return True, "已复制到剪贴板（未检测到 Gemini 桌面端窗口）"

    try:
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, SW_RESTORE)
        if int(user32.GetForegroundWindow() or 0) != hwnd:
            user32.SetForegroundWindow(h)
            time.sleep(0.08)
        else:
            time.sleep(0.03)
        _wait_modifiers_released()
        if new_chat:
            _send_key_chord([VK_CONTROL, VK_SHIFT, VK_O])
            time.sleep(0.45)
        _send_key_chord([VK_SHIFT, VK_ESCAPE])
        time.sleep(0.07)
        if _send_ctrl_v():
            return True, "已新开对话并贴入 Gemini" if new_chat else "已自动聚焦输入框并贴入 Gemini"
        return True, "已复制到剪贴板，请直接按 Ctrl+V"
    except Exception:
        return True, "已复制到剪贴板，请直接按 Ctrl+V"


class GlobalHotkeyListener:
    """后台线程监听全局快捷键 Alt+Shift+G（无需外部 keyboard 库）。"""

    HOTKEY_ID = 0xB1D6

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._thread: threading.Thread | None = None
        self._tid: int = 0
        self._stop = threading.Event()
        self.registered: bool | None = None  # None=尚未检测，True=已注册，False=被占用/失败

    def start(self) -> None:
        if not IS_WINDOWS or self._thread is not None:
            return
        self._stop.clear()
        self.registered = None
        self._thread = threading.Thread(target=self._run, name="bridge-desktop-hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if IS_WINDOWS and self._tid:
            try:
                user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        self._thread = None

    def _run(self) -> None:
        self._tid = int(kernel32.GetCurrentThreadId())
        ok = user32.RegisterHotKey(None, self.HOTKEY_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, 0x47)
        self.registered = bool(ok)
        if not ok:
            return
        msg = wintypes.MSG()
        try:
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    try:
                        self._on_trigger()
                    except Exception:
                        pass
        finally:
            try:
                user32.UnregisterHotKey(None, self.HOTKEY_ID)
            except Exception:
                pass


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
    ]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NativeTrayIcon:
    """零依赖 Win32 原生系统托盘图标（左键切换显隐、右键菜单、气泡通知）。"""

    CMD_TOGGLE = 1001
    CMD_PASTE_MENTION = 1002
    CMD_OPEN_MEMORY = 1003
    CMD_OPEN_SETTINGS = 1004
    CMD_QUIT = 1005

    def __init__(
        self,
        *,
        tooltip: str,
        on_toggle: Callable[[], None],
        on_paste_mention: Callable[[], None],
        on_open_memory: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._tooltip = tooltip[:120]
        self._on_toggle = on_toggle
        self._on_paste_mention = on_paste_mention
        self._on_open_memory = on_open_memory
        self._on_open_settings = on_open_settings
        self._on_quit = on_quit
        self._thread: threading.Thread | None = None
        self._hwnd: int = 0
        self._nid: _NOTIFYICONDATAW | None = None
        self._nid_lock = threading.Lock()
        self._wndproc_ref = None

    def start(self) -> None:
        if not IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="bridge-desktop-tray", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if IS_WINDOWS and self._hwnd:
            try:
                user32.PostMessageW(wintypes.HWND(self._hwnd), WM_DESTROY, 0, 0)
            except Exception:
                pass
        self._thread = None

    def notify(self, title: str, message: str) -> None:
        """弹出系统托盘气泡通知（不抢焦点）。"""
        if not IS_WINDOWS:
            return
        with self._nid_lock:
            nid = self._nid
            if nid is None:
                return
            nid.uFlags = nid.uFlags | NIF_INFO
            nid.szInfo = str(message)[:255]
            nid.szInfoTitle = str(title)[:63]
            nid.uVersion = 5000
            nid.dwInfoFlags = NIIF_INFO
            try:
                shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
            except Exception:
                pass

    def _show_menu(self, hwnd: int) -> None:
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            user32.AppendMenuW(hmenu, MF_STRING, self.CMD_TOGGLE, "显示 Gemini Bridge")
            user32.AppendMenuW(hmenu, MF_STRING, self.CMD_PASTE_MENTION, "贴 @ 到 Gemini (Alt+Shift+G)")
            user32.AppendMenuW(hmenu, MF_STRING, self.CMD_OPEN_MEMORY, "打开记忆管理台")
            user32.AppendMenuW(hmenu, MF_STRING, self.CMD_OPEN_SETTINGS, "打开设置")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, self.CMD_QUIT, "退出 Gemini Bridge")

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(wintypes.HWND(hwnd))
            cmd = int(
                user32.TrackPopupMenu(
                    hmenu,
                    TPM_RIGHTBUTTON | TPM_RETURNCMD,
                    pt.x,
                    pt.y,
                    0,
                    wintypes.HWND(hwnd),
                    None,
                )
            )
            if cmd == self.CMD_TOGGLE:
                self._on_toggle()
            elif cmd == self.CMD_PASTE_MENTION:
                self._on_paste_mention()
            elif cmd == self.CMD_OPEN_MEMORY:
                self._on_open_memory()
            elif cmd == self.CMD_OPEN_SETTINGS:
                self._on_open_settings()
            elif cmd == self.CMD_QUIT:
                self._on_quit()
        finally:
            user32.DestroyMenu(hmenu)

    def _run(self) -> None:
        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        )
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t

        def _proc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAY:
                ev = int(lparam) & 0xFFFF
                if ev == WM_LBUTTONUP:
                    try:
                        self._on_toggle()
                    except Exception:
                        pass
                    return 0
                if ev == WM_RBUTTONUP:
                    try:
                        self._show_menu(int(hwnd))
                    except Exception:
                        pass
                    return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_proc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"GeminiBridgeDesktopTray_{os.getpid()}"
        wc = _WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            return
        self._hwnd = int(hwnd)

        hicon = user32.LoadIconW(None, ctypes.c_void_p(32512))
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = hicon
        nid.szTip = self._tooltip
        with self._nid_lock:
            self._nid = nid
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            with self._nid_lock:
                self._nid = None
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            try:
                user32.DestroyWindow(hwnd)
            except Exception:
                pass
            self._hwnd = 0


class SingleInstanceMutex:
    """Windows 单实例命名互斥锁，避免重复打开多个窗口实例。"""

    def __init__(self, name: str = "Local\\GeminiBridgeDesktopCompanionMutex") -> None:
        self.name = name
        self._handle = None

    def acquire(self) -> bool:
        if not IS_WINDOWS:
            return True
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            return True
        last_err = kernel32.GetLastError()
        if last_err == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if IS_WINDOWS and self._handle:
            try:
                kernel32.ReleaseMutex(self._handle)
            except Exception:
                pass
            try:
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
