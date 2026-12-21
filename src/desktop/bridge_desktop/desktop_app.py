"""Gemini Bridge Desktop — Apple HIG 风格的常规桌面窗口。

左侧边栏导航（概览 / 审批 / 记忆 / 权限 / 设置），右侧为可滚动的分组卡片内容区；
关闭窗口默认最小化到系统托盘，全局热键与托盘后台常驻。
"""

from __future__ import annotations

import os
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Any, Callable
import webbrowser

from . import __version__
from .bridge_client import BridgeClient, BridgeClientError
from .browser_helper import (
    browser_profile_dir,
    clear_isolated_browser_state,
    get_isolated_browser_info,
    import_cookies_to_isolated_browser,
    open_isolated_browser,
)
from .config import desktop_config_dir, bridge_state_dir, load_config, save_config
from .memory_store import (
    build_checkpoint_injection_prompt,
    build_memories_injection_prompt,
    list_checkpoints,
    list_memories,
    list_memory_projects,
)
from .memory_studio import MemoryStudioWindow
from .prompts import build_compact_prompt, mention_prefix
from .self_updater import (
    RELEASES_PAGE_URL,
    apply_desktop_update,
    check_desktop_update,
    get_install_root,
    relaunch_desktop_app,
)
from .sound import play_chime_async
from .ui_kit import (
    FONT_ICON,
    PillButton,
    ScrollArea,
    SegmentedControl,
    Slider,
    ToggleSwitch,
    icon_font,
    make_entry,
    mono_font,
    px,
    set_ui_scale,
    ui_font,
)
from .win32_dock import (
    GlobalHotkeyListener,
    NativeTrayIcon,
    detect_windows_dark_mode,
    enable_high_dpi,
    find_gemini_desktop_window,
    focus_and_paste_into_gemini,
    set_clipboard_text,
)

HOTKEY_LABEL = "Alt + Shift + G"

# ---- Apple 语义色（浅色 / 深色），对比度满足 4.5:1 正文要求 ----
PALETTES: dict[str, dict[str, Any]] = {
    "light": {
        "bg": "#F2F2F7",
        "sidebar": "#E9E9EE",
        "sidebar_hover": "#DFDFE6",
        "surface": "#FFFFFF",
        "surface_alt": "#F2F2F7",
        "border": "#D1D1D6",
        "divider": "#E5E5EA",
        "ink": "#1C1C1E",
        "muted": "#636368",
        "accent": "#007AFF",
        "accent_hover": "#0062CE",
        "accent_soft": "#E5F1FF",
        "accent_fill": "#0071EC",
        "accent_text": "#0062CE",
        "ok": "#1F7A37",
        "ok_soft": "#E6F6EA",
        "switch_on": "#34C759",
        "switch_off": "#E9E9EB",
        "warn": "#A95500",
        "warn_soft": "#FFF4E5",
        "danger": "#D70015",
        "danger_soft": "#FFEBEA",
        "btn_bg": "#E5E5EA",
        "btn_hover": "#D6D6DC",
        "input_bg": "#FFFFFF",
        "segment_track": "#E4E4EA",
        "segment_selected": "#FFFFFF",
        "border_rgb": (209, 209, 214),
        "dark": False,
    },
    "dark": {
        "bg": "#000000",
        "sidebar": "#151517",
        "sidebar_hover": "#242426",
        "surface": "#1C1C1E",
        "surface_alt": "#2C2C2E",
        "border": "#3A3A3C",
        "divider": "#2C2C2E",
        "ink": "#F5F5F7",
        "muted": "#98989D",
        "accent": "#0A84FF",
        "accent_hover": "#3F9EFF",
        "accent_soft": "#102A44",
        "accent_fill": "#0974DF",
        "accent_text": "#4DA3FF",
        "ok": "#32D74B",
        "ok_soft": "#122F1A",
        "switch_on": "#30D158",
        "switch_off": "#48484A",
        "warn": "#FF9F0A",
        "warn_soft": "#3A2A10",
        "danger": "#FF6961",
        "danger_soft": "#3B1B1B",
        "btn_bg": "#2C2C2E",
        "btn_hover": "#3A3A3C",
        "input_bg": "#2C2C2E",
        "segment_track": "#2C2C2E",
        "segment_selected": "#636366",
        "border_rgb": (58, 58, 60),
        "dark": True,
    },
}

POLICY_LABELS: list[tuple[str, str]] = [
    ("read", "项目只读"),
    ("write", "项目写入"),
    ("delete", "移入回收站"),
    ("command", "项目命令"),
    ("push", "Git 推送"),
    ("plugin:machine_ops", "全机读写与任意目录命令"),
    ("plugin:web", "内置浏览器与 Web 预览"),
]

DECISION_CHOICES: list[tuple[str, str]] = [
    ("allow", "允许"),
    ("ask", "询问"),
    ("deny", "禁止"),
]

# 侧边栏导航：(页面 id, 中文标签, Segoe MDL2 图标, 无图标字体时的回退字符)
NAV_ITEMS: list[tuple[str, str, str, str]] = [
    ("overview", "概览", "\uE80F", "◎"),
    ("approvals", "审批", "\uE8FB", "✓"),
    ("memory", "记忆", "\uE8F1", "▤"),
    ("permissions", "权限", "\uE72E", "◈"),
    ("settings", "设置", "\uE713", "⚙"),
]


def resolve_palette(theme_setting: str) -> dict[str, Any]:
    if theme_setting == "dark":
        return PALETTES["dark"]
    if theme_setting == "light":
        return PALETTES["light"]
    return PALETTES["dark"] if detect_windows_dark_mode() else PALETTES["light"]


def format_approval_risk(approval: dict[str, Any]) -> tuple[str, str]:
    action = str(approval.get("action") or "")
    impact = str(approval.get("impact") or "").lower()
    if impact in ("high", "critical") or action.startswith("machine_") or action in ("delete", "push", "power"):
        return "高权限操作", "danger"
    return "需要本机确认", "warn"


def summarize_tokens(activities: list[dict[str, Any]]) -> str:
    total = 0
    for item in activities:
        try:
            total += int(item.get("estTokens") or item.get("est_tokens") or 0)
        except (TypeError, ValueError):
            pass
    if total >= 1000:
        return f"{total / 1000:.1f}K"
    return str(total)


def format_tokens_short(n: int) -> str:
    val = max(0, int(n))
    if val >= 1_000_000:
        return f"{val / 1_000_000:.1f}M".replace(".0M", "M")
    if val >= 1000:
        return f"{val // 1000}K" if val >= 10_000 else f"{val / 1000:.1f}K"
    return str(val)


def compute_desktop_context_metrics(
    activities: list[dict[str, Any]],
    *,
    limit_tokens: int = 256000,
    baseline_seq: int = 0,
    base_tokens: int = 12000,
) -> dict[str, Any]:
    """基于本机 MCP 工具调用历史估算对话负载与警戒水位。"""
    lim = int(limit_tokens) if int(limit_tokens) in (128000, 256000, 1000000) else 256000
    tool_tokens = 0
    tool_calls = 0
    max_seq = int(baseline_seq or 0)
    for idx, item in enumerate(activities or []):
        try:
            seq_val = int(item.get("seq") or item.get("id_num") or 0)
        except (TypeError, ValueError):
            seq_val = 0
        if seq_val > max_seq:
            max_seq = seq_val
        if baseline_seq > 0 and seq_val > 0 and seq_val <= baseline_seq:
            continue
        if baseline_seq > 0 and seq_val == 0 and idx >= 0:
            continue
        tool_calls += 1
        try:
            t = int(item.get("estTokens") or item.get("est_tokens") or 0)
        except (TypeError, ValueError):
            t = 0
        tool_tokens += max(t, 450)
    total = int(base_tokens) + tool_tokens
    pct = min(100.0, (total / float(lim)) * 100.0)
    level = "danger" if pct >= 80.0 else ("warn" if pct >= 55.0 else "ok")
    return {
        "totalTokens": total,
        "baseTokens": int(base_tokens),
        "toolTokens": tool_tokens,
        "toolCalls": tool_calls,
        "limitTokens": lim,
        "pct": pct,
        "level": level,
        "maxSeq": max_seq,
    }


def auto_approve_pending_items(
    client: BridgeClient,
    approvals: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """完全自动审批模式：立即在本地放行所有待确认审批，返回 (剩余项, 本轮已放行项)。"""
    remaining: list[dict[str, Any]] = []
    approved: list[dict[str, Any]] = []
    for item in approvals:
        if item.get("status", "pending") != "pending":
            continue
        aid = str(item.get("id") or "")
        if not aid:
            remaining.append(item)
            continue
        try:
            client.decide_approval(aid, "allow_once")
            approved.append(item)
        except Exception:
            remaining.append(item)
    return remaining, approved


class DesktopApp:
    """常规桌面窗口主控制器：Tk 主线程渲染 + 后台线程轮询本机 Bridge。"""

    WINDOW_W = 980
    WINDOW_H = 700
    MIN_W = 840
    MIN_H = 560
    SIDEBAR_W = 214

    def __init__(
        self,
        *,
        config_dir=None,
        state_dir=None,
        start_minimized: bool = False,
        enable_system_hooks: bool = True,
    ) -> None:
        enable_high_dpi()
        self.config_dir = config_dir
        self.cfg = load_config(config_dir)
        self.client = BridgeClient(state_dir or bridge_state_dir(self.cfg.get("bridgeStateDir", "")))
        self.palette = resolve_palette(self.cfg.get("theme", "auto"))

        # 运行时状态
        self.page: str = "overview"
        self.dashboard: dict[str, Any] | None = None
        self.approvals: list[dict[str, Any]] = []
        self.activities: list[dict[str, Any]] = []
        self.last_error: str = ""
        self.selected_project_id: str = ""
        self.auto_approved_count: int = 0
        self._closing: bool = False
        self._hidden: bool = False
        self._tray_hint_shown: bool = False
        self._poll_inflight: bool = False
        self._page_sig: str = ""
        self._sidebar_sig: str = ""
        self._seen_approval_ids: set[str] = set()
        self._active_call_ids: set[str] = set()
        self._active_call_since: float = 0.0
        self._update_info: dict[str, Any] = {}
        self._update_checking: bool = False
        self._update_applying: bool = False
        self._update_notified_ver: str = ""
        self._memory_studio: MemoryStudioWindow | None = None
        self._mem_tab: str = "memories"
        self._mem_search: str = ""
        self._mem_search_var: tk.StringVar | None = None
        self._mem_list_frame: tk.Frame | None = None
        self._toast_after: str = ""
        self._toast_label: tk.Label | None = None
        self._volume_label: tk.Label | None = None
        self._hotkey: GlobalHotkeyListener | None = None
        self._tray: NativeTrayIcon | None = None
        self._layout: tk.Frame | None = None
        self._nav_holder: tk.Frame | None = None
        self._sidebar_sub: tk.Label | None = None
        self._scroll: ScrollArea | None = None
        self._start_minimized = start_minimized

        # 主窗口（常规可缩放桌面窗口）
        self.root = tk.Tk()
        self.root.title("Gemini Bridge")
        try:
            scaling = float(self.root.tk.call("tk", "scaling"))
            set_ui_scale(scaling / (96.0 / 72.0))
        except Exception:
            set_ui_scale(1.0)
        self.WINDOW_W = px(self.WINDOW_W)
        self.WINDOW_H = px(self.WINDOW_H)
        self.MIN_W = px(self.MIN_W)
        self.MIN_H = px(self.MIN_H)
        self.SIDEBAR_W = px(self.SIDEBAR_W)
        self.root.configure(bg=self.palette["bg"])
        self.root.minsize(self.MIN_W, self.MIN_H)
        self._center_window(self.WINDOW_W, self.WINDOW_H)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        try:
            self._icon_font_ok = FONT_ICON in tkfont.families(self.root)
        except Exception:
            self._icon_font_ok = False

        self._build_shell()
        if enable_system_hooks:
            self._init_system_hooks()
        self._write_pid_file()

    # ------------------------------------------------------------------
    # 基础壳层
    # ------------------------------------------------------------------

    def _center_window(self, width: int, height: int) -> None:
        try:
            sw = int(self.root.winfo_screenwidth())
            sh = int(self.root.winfo_screenheight())
            x = max(0, (sw - width) // 2)
            y = max(30, (sh - height) // 2 - 20)
            self.root.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            self.root.geometry(f"{width}x{height}")

    def _pid_file_path(self):
        root = self.config_dir or desktop_config_dir()
        try:
            root.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return root / "app.pid"

    def _write_pid_file(self) -> None:
        try:
            self._pid_file_path().write_text(str(os.getpid()), encoding="utf-8")
        except Exception:
            pass

    def _remove_pid_file(self) -> None:
        try:
            path = self._pid_file_path()
            if path.is_file() and path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                path.unlink()
        except Exception:
            pass

    def _icon_text(self, glyph: str, fallback: str) -> str:
        return glyph if self._icon_font_ok else fallback

    def _build_shell(self) -> None:
        p = self.palette
        self._layout = tk.Frame(self.root, bg=p["bg"])
        self._layout.pack(fill="both", expand=True)

        # 左侧边栏
        sidebar = tk.Frame(self._layout, bg=p["sidebar"], width=self.SIDEBAR_W)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        header = tk.Frame(sidebar, bg=p["sidebar"])
        header.pack(fill="x", padx=px(16), pady=(px(20), px(14)))
        mark = tk.Canvas(header, width=px(34), height=px(34), bg=p["sidebar"], highlightthickness=0)
        mark.pack(side="left")
        from .ui_kit import round_rect

        round_rect(mark, 1, 1, px(33), px(33), px(9), fill=p["accent_fill"])
        mark.create_text(px(17), px(17), text="G", fill="#FFFFFF", font=ui_font(14, "bold"))
        title_box = tk.Frame(header, bg=p["sidebar"])
        title_box.pack(side="left", padx=(px(10), 0))
        tk.Label(
            title_box,
            text="Gemini Bridge",
            bg=p["sidebar"],
            fg=p["ink"],
            font=ui_font(11, "bold"),
            anchor="w",
        ).pack(anchor="w")
        self._sidebar_sub = tk.Label(
            title_box,
            text=f"桌面伴侣 v{__version__}",
            bg=p["sidebar"],
            fg=p["muted"],
            font=ui_font(8),
            anchor="w",
        )
        self._sidebar_sub.pack(anchor="w")

        self._nav_holder = tk.Frame(sidebar, bg=p["sidebar"])
        self._nav_holder.pack(fill="x", padx=px(10))

        # 右侧内容区
        right = tk.Frame(self._layout, bg=p["bg"])
        right.pack(side="left", fill="both", expand=True)
        tk.Frame(right, bg=p["border"], width=1).pack(side="left", fill="y")
        self._scroll = ScrollArea(right, palette=p)
        self._scroll.pack(side="left", fill="both", expand=True)

        # 底部悬浮 Toast
        if self._toast_label is not None:
            try:
                self._toast_label.destroy()
            except Exception:
                pass
        self._toast_label = tk.Label(
            self.root,
            text="",
            bg=p["ok_soft"],
            fg=p["ok"],
            padx=px(16),
            pady=px(9),
            font=ui_font(9, "bold"),
            wraplength=px(460),
            justify="center",
        )
        self._toast_label.place_forget()

    def _init_system_hooks(self) -> None:
        self._apply_hotkey_setting()
        self._tray = NativeTrayIcon(
            tooltip=f"Gemini Bridge v{__version__}",
            on_toggle=lambda: self._schedule(self.toggle_window),
            on_paste_mention=lambda: self._schedule(self._on_paste_mention),
            on_open_memory=lambda: self._schedule(self.open_memory_studio),
            on_open_settings=lambda: self._schedule(lambda: self._show_page("settings")),
            on_quit=lambda: self._schedule(self.shutdown),
        )
        self._tray.start()

    def _apply_hotkey_setting(self) -> None:
        enabled = bool(self.cfg.get("hotkeyEnabled", True))
        if enabled:
            if self._hotkey is None:
                self._hotkey = GlobalHotkeyListener(lambda: self._schedule(self._on_paste_mention))
                self._hotkey.start()
        else:
            if self._hotkey is not None:
                self._hotkey.stop()
                self._hotkey = None

    def _schedule(self, fn: Callable[[], None]) -> None:
        if self._closing:
            return
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 侧边栏
    # ------------------------------------------------------------------

    def _update_sidebar(self, *, force: bool = False) -> None:
        if self._nav_holder is None or self._sidebar_sub is None:
            return
        svc = (self.dashboard or {}).get("service") or {}
        svc_state = svc.get("state") or ("error" if self.last_error else "offline")
        sig = f"{self.page}|{len(self.approvals)}|{svc_state}"
        if not force and sig == self._sidebar_sig:
            return
        self._sidebar_sig = sig
        p = self.palette

        if svc_state == "ready" and not self.last_error:
            self._sidebar_sub.configure(text=f"桌面伴侣 v{__version__} · 已连接", fg=p["ok"])
        else:
            self._sidebar_sub.configure(text=f"桌面伴侣 v{__version__} · 未连接", fg=p["danger"])

        for ch in self._nav_holder.winfo_children():
            ch.destroy()

        for key, label, glyph, fallback in NAV_ITEMS:
            selected = key == self.page
            badge = len(self.approvals) if key == "approvals" else 0
            item = tk.Canvas(
                self._nav_holder,
                width=self.SIDEBAR_W - px(20),
                height=px(36),
                bg=p["sidebar"],
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            )
            item.pack(fill="x", pady=px(1))
            self._draw_nav_item(item, selected, self._icon_text(glyph, fallback), label, badge)
            item.bind("<Button-1>", lambda _e, k=key: self._schedule(lambda name=k: self._go_page(name)))
            item.bind("<Enter>", lambda _e, it=item, k=key, lb=label, g=self._icon_text(glyph, fallback), bd=badge: self._draw_nav_item(it, self.page == k, g, lb, bd, hover=True))
            item.bind("<Leave>", lambda _e, it=item, k=key, lb=label, g=self._icon_text(glyph, fallback), bd=badge: self._draw_nav_item(it, self.page == k, g, lb, bd, hover=False))

    def _draw_nav_item(
        self,
        canvas: tk.Canvas,
        selected: bool,
        icon: str,
        label: str,
        badge: int,
        *,
        hover: bool = False,
    ) -> None:
        from .ui_kit import round_rect

        p = self.palette
        w = self.SIDEBAR_W - px(20)
        canvas.delete("all")
        if selected:
            round_rect(canvas, 0, px(2), w, px(34), px(8), fill=p["accent_soft"])
        elif hover:
            round_rect(canvas, 0, px(2), w, px(34), px(8), fill=p["sidebar_hover"])
        icon_fg = p["accent_text"] if selected else p["accent"]
        text_fg = p["accent_text"] if selected else p["ink"]
        canvas.create_text(px(16), px(18), text=icon, fill=icon_fg, font=icon_font(11), anchor="w")
        canvas.create_text(px(40), px(18), text=label, fill=text_fg, font=ui_font(10, "bold" if selected else "normal"), anchor="w")
        if badge > 0:
            txt = str(badge if badge < 100 else "99+")
            bw = max(px(20), px(12) + len(txt) * px(7))
            x2 = w - px(10)
            round_rect(canvas, x2 - bw, px(9), x2, px(27), px(9), fill=p["danger"])
            canvas.create_text(x2 - bw / 2, px(18), text=txt, fill="#FFFFFF", font=ui_font(8, "bold"))

    # ------------------------------------------------------------------
    # 文案 / 卡片 / 通用小部件
    # ------------------------------------------------------------------

    def _text(
        self,
        parent: tk.Misc,
        text: str,
        *,
        size: int = 10,
        weight: str = "normal",
        fg: str | None = None,
        wrap: int | None = None,
        justify: str = "left",
        anchor: str = "w",
        bg: str | None = None,
        font: tuple | None = None,
    ) -> tk.Label:
        p = self.palette
        base_bg = bg or self._bg_of(parent)
        lbl = tk.Label(
            parent,
            text=text,
            bg=base_bg,
            fg=fg or p["ink"],
            font=font or ui_font(size, weight),
            anchor=anchor,
            justify=justify,
        )
        if wrap:
            lbl.configure(wraplength=wrap)
        return lbl

    def _bg_of(self, widget: tk.Misc) -> str:
        try:
            return str(widget.cget("bg"))
        except Exception:
            return self.palette["bg"]

    def _page_header(
        self,
        parent: tk.Frame,
        title: str,
        subtitle: str = "",
        build_actions: Callable[[tk.Frame], None] | None = None,
    ) -> None:
        p = self.palette
        head = tk.Frame(parent, bg=p["bg"])
        head.pack(fill="x", pady=(0, px(18)))
        left = tk.Frame(head, bg=p["bg"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, bg=p["bg"], fg=p["ink"], font=ui_font(17, "bold"), anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(
                left,
                text=subtitle,
                bg=p["bg"],
                fg=p["muted"],
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=px(500),
            ).pack(fill="x", pady=(px(4), 0))
        if build_actions is not None:
            right = tk.Frame(head, bg=p["bg"])
            right.pack(side="right", anchor="n")
            build_actions(right)

    def _section(
        self,
        parent: tk.Frame,
        title: str,
        *,
        right_text: str = "",
        action: Callable[[tk.Frame], None] | None = None,
        top: int = 4,
        bottom: int = 8,
    ) -> None:
        p = self.palette
        row = tk.Frame(parent, bg=p["bg"])
        row.pack(fill="x", pady=(px(top), px(bottom)))
        tk.Label(row, text=title, bg=p["bg"], fg=p["ink"], font=ui_font(11, "bold"), anchor="w").pack(side="left")
        if right_text:
            tk.Label(row, text=right_text, bg=p["bg"], fg=p["muted"], font=ui_font(8)).pack(side="left", padx=(8, 0))
        if action is not None:
            holder = tk.Frame(row, bg=p["bg"])
            holder.pack(side="right")
            action(holder)

    def _card(
        self,
        parent: tk.Frame,
        *,
        pady: tuple[int, int] = (0, 0),
        padx: int = 18,
        ipady: int = 14,
        bg: str | None = None,
    ) -> tuple[tk.Frame, tk.Frame]:
        p = self.palette
        fill = bg or p["surface"]
        outer = tk.Frame(parent, bg=fill, highlightthickness=1, highlightbackground=p["divider"])
        outer.pack(fill="x", pady=(px(pady[0]), px(pady[1])))
        inner = tk.Frame(outer, bg=fill)
        inner.pack(fill="both", expand=True, padx=px(padx), pady=px(ipady))
        return outer, inner

    def _divider(self, parent: tk.Misc, *, pady: int = 10) -> None:
        tk.Frame(parent, bg=self.palette["divider"], height=1).pack(fill="x", pady=px(pady))

    def show_toast(self, text: str, tone: str = "ok", duration_sec: float = 2.8) -> None:
        p = self.palette
        if self._hidden:
            if self._tray is not None:
                try:
                    self._tray.notify("Gemini Bridge", text)
                except Exception:
                    pass
            return
        if self._toast_label is None:
            return
        if tone == "danger":
            bg, fg = p["danger_soft"], p["danger"]
        elif tone == "warn":
            bg, fg = p["warn_soft"], p["warn"]
        else:
            bg, fg = p["ok_soft"], p["ok"]
        self._toast_label.configure(text=text, bg=bg, fg=fg)
        self._toast_label.place(relx=0.5, rely=1.0, anchor="s", y=-px(16), relwidth=None)
        self._toast_label.lift()
        if self._toast_after:
            try:
                self.root.after_cancel(self._toast_after)
            except Exception:
                pass
        self._toast_after = self.root.after(int(duration_sec * 1000), self._hide_toast)

    def _hide_toast(self) -> None:
        self._toast_after = ""
        if self._toast_label is not None:
            self._toast_label.place_forget()

    def _make_switch(self, parent: tk.Misc, key: str, value: bool, *, command: Callable[[bool], None] | None = None) -> ToggleSwitch:
        cmd = command or (lambda v, k=key: self._set_cfg_flag(k, v))
        return ToggleSwitch(parent, value=value, command=cmd, palette=self.palette)

    # ------------------------------------------------------------------
    # 页面导航与渲染
    # ------------------------------------------------------------------

    def _go_page(self, name: str) -> None:
        if name == self.page:
            self._refresh_page(force=True)
            return
        self.page = name
        self._render_page()
        self._update_sidebar(force=True)

    def _show_page(self, name: str) -> None:
        self.show_window()
        self._go_page(name)

    def _page_signature(self) -> str:
        svc = (self.dashboard or {}).get("service") or {}
        mi = (self.dashboard or {}).get("memoryInfo") or {}
        base = (
            f"{self.page}|{svc.get('state')}|{self.last_error}|"
            f"{int(bool(self.cfg.get('autoApproveAll'))) if hasattr(self, 'cfg') else 0}|"
            f"{self._update_checking}|{self._update_applying}|{self._update_info.get('latestVersion')}|"
            f"{int(bool(self._update_info.get('hasUpdate')))}|{self._update_info.get('error')}"
        )
        if self.page == "overview":
            apr = ",".join(str(a.get("id")) for a in self.approvals)
            calls = ",".join(str(c.get("id") or c.get("action")) for c in ((self.dashboard or {}).get("activeCalls") or []))
            acts = ",".join(f"{a.get('id') or a.get('seq')}:{a.get('status')}" for a in self.activities[:5])
            return f"{base}|{apr}|{calls}|{acts}|{self.selected_project_id}|{mi.get('memoryCount')}|{self.cfg.get('pasteDirectlyIntoGemini')}|{self.cfg.get('hotkeyEnabled')}|{self.auto_approved_count}"
        if self.page == "approvals":
            pieces = [f"{a.get('id')}:{a.get('status', 'pending')}" for a in self.approvals]
            return f"{base}|{'|'.join(pieces)}"
        if self.page == "memory":
            return (
                f"{base}|{self._mem_tab}|{mi.get('enabled')}|{mi.get('memoryCount')}|"
                f"{mi.get('checkpointCount')}|{mi.get('pinnedCount')}|{mi.get('memoryDir')}|"
                f"{self.cfg.get('connectorName')}"
            )
        if self.page == "permissions":
            pols = (self.dashboard or {}).get("policies") or []
            revs = ",".join(f"{x.get('projectId')}:{x.get('revision')}" for x in pols)
            projs = ",".join(str(x.get("id")) for x in ((self.dashboard or {}).get("projects") or []))
            return f"{base}|{self.selected_project_id}|{revs}|{projs}|{self.auto_approved_count}"
        if self.page == "settings":
            reg = None if self._hotkey is None else getattr(self._hotkey, "registered", None)
            ck = self.cfg
            return (
                f"{base}|{ck.get('connectorName')}|{ck.get('hotkeyEnabled')}|{reg}|"
                f"{ck.get('pasteDirectlyIntoGemini')}|{ck.get('soundEnabled')}|{ck.get('taskDoneSound')}|"
                f"{ck.get('autoCheckUpdates')}|{ck.get('theme')}|{ck.get('soundVolume')}|{self.palette['dark']}"
            )
        return base

    def _is_editing(self) -> bool:
        try:
            focused = self.root.focus_get()
        except Exception:
            return False
        return isinstance(focused, tk.Entry)

    def _refresh_page(self, *, force: bool = False) -> None:
        if self._closing:
            return
        if not force and self._is_editing():
            return
        sig = self._page_signature()
        if not force and sig == self._page_sig:
            self._update_sidebar()
            return
        self._render_page()

    def _render_page(self) -> None:
        p = self.palette
        self._page_sig = self._page_signature()
        if self._scroll is None:
            return
        self._scroll.clear()
        host = tk.Frame(self._scroll.inner, bg=p["bg"])
        host.pack(fill="both", expand=True, padx=px(30), pady=px(24))
        builders = {
            "overview": self._render_overview,
            "approvals": self._render_approvals,
            "memory": self._render_memory,
            "permissions": self._render_permissions,
            "settings": self._render_settings,
        }
        builder = builders.get(self.page, self._render_overview)
        builder(host)
        self._update_sidebar()

    # ------------------------------------------------------------------
    # 概览页
    # ------------------------------------------------------------------

    def _status_summary(self) -> tuple[str, str, str]:
        p = self.palette
        svc = (self.dashboard or {}).get("service") or {}
        svc_state = svc.get("state") or ("error" if self.last_error else "offline")
        projects = (self.dashboard or {}).get("projects") or []
        proj = next((x for x in projects if x.get("id") == self.selected_project_id), None)
        if proj is None and projects:
            proj = next((x for x in projects if x.get("isDefault")), projects[0])
        proj_name = str((proj or {}).get("id") or "未登记项目")
        active = (self.dashboard or {}).get("activeCalls") or []
        if self.approvals:
            return p["warn"], f"等待确认（{len(self.approvals)} 项）", "允许或拒绝后，Gemini 才会继续执行本机操作。"
        if active:
            action = str(active[0].get("action") or "本机操作")[:16]
            return p["accent"], f"正在执行：{action}", "Gemini 正在调用本机工具，结束后这里会自动更新。"
        if svc_state == "ready" and not self.last_error:
            return p["ok"], "已连接", f"当前项目 {proj_name} · 通道 {self.client.transport_mode} · 本机 MCP 服务运行正常。"
        return (
            p["danger"],
            "未连接到本机服务",
            self.last_error or "请确认 GeminiBridgeMCPService 服务正在运行（端口 47645），稍后会自动重试。",
        )

    def _render_overview(self, host: tk.Frame) -> None:
        p = self.palette
        self._page_header(host, "概览", "查看本机服务状态，并向 Gemini 桌面端发送指令。")

        mi = (self.dashboard or {}).get("memoryInfo") or {}
        dot_color, title, desc = self._status_summary()
        _, inner = self._card(host, pady=(0, 14), padx=20, ipady=18)

        row = tk.Frame(inner, bg=p["surface"])
        row.pack(fill="x")
        left = tk.Frame(row, bg=p["surface"])
        left.pack(side="left", fill="x", expand=True)

        top_line = tk.Frame(left, bg=p["surface"])
        top_line.pack(fill="x")
        dot = tk.Canvas(top_line, width=px(12), height=px(12), bg=p["surface"], highlightthickness=0)
        dot.create_oval(1, 1, px(11), px(11), fill=dot_color, outline="")
        dot.pack(side="left", padx=(0, px(8)))
        tk.Label(top_line, text=title, bg=p["surface"], fg=p["ink"], font=ui_font(14, "bold")).pack(side="left")
        tk.Label(
            left,
            text=desc,
            bg=p["surface"],
            fg=p["muted"],
            font=ui_font(9),
            anchor="w",
            justify="left",
            wraplength=px(440),
        ).pack(fill="x", pady=(px(6), 0))

        right = tk.Frame(row, bg=p["surface"])
        right.pack(side="right", anchor="n")
        PillButton(right, text="贴 @ 到 Gemini", command=self._on_paste_mention, palette=p, kind="primary", bold=True).pack(anchor="e")
        hint = f"全局热键 {HOTKEY_LABEL}" if self.cfg.get("hotkeyEnabled", True) else "热键已关闭"
        tk.Label(right, text=hint, bg=p["surface"], fg=p["muted"], font=ui_font(8)).pack(anchor="e", pady=(px(5), 0))

        # 三格统计
        tiles = tk.Frame(host, bg=p["bg"])
        tiles.pack(fill="x", pady=(0, px(16)))
        stats = [
            ("待审批", str(len(self.approvals)), "项"),
            ("近期工具调用", str(len(self.activities)), "次"),
            ("记忆", str(mi.get("memoryCount", 0)), "条"),
        ]
        for idx, (label, value, unit) in enumerate(stats):
            card = tk.Frame(tiles, bg=p["surface"], highlightthickness=1, highlightbackground=p["divider"])
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else px(10), 0))
            tiles.columnconfigure(idx, weight=1)
            box = tk.Frame(card, bg=p["surface"])
            box.pack(fill="x", padx=px(16), pady=px(12))
            tk.Label(box, text=label, bg=p["surface"], fg=p["muted"], font=ui_font(9), anchor="w").pack(fill="x")
            val_row = tk.Frame(box, bg=p["surface"])
            val_row.pack(fill="x", pady=(px(3), 0))
            tk.Label(val_row, text=value, bg=p["surface"], fg=p["ink"], font=ui_font(18, "bold")).pack(side="left")
            tk.Label(val_row, text=unit, bg=p["surface"], fg=p["muted"], font=ui_font(9)).pack(side="left", anchor="s", padx=(4, 0), pady=(0, 3))

        # 待审批预览
        if self.approvals:
            extra = f"共 {len(self.approvals)} 项" if len(self.approvals) > 1 else ""
            self._section(host, "需要确认", right_text=extra, top=2, bottom=8)
            self._build_approval_card(host, self.approvals[0], pady=(0, 14))
            if len(self.approvals) > 1:
                PillButton(
                    host,
                    text="查看全部待审批",
                    command=lambda: self._go_page("approvals"),
                    palette=p,
                    kind="tinted",
                    size="sm",
                ).pack(anchor="w", pady=(0, 14))

        # 最近活动
        self._section(
            host,
            "最近活动",
            action=lambda f: PillButton(f, text="刷新", command=self._trigger_poll_now, palette=p, kind="ghost", size="sm").pack(side="right"),
        )
        _, act_inner = self._card(host, pady=(0, 8), padx=18, ipady=6)
        if not self.activities:
            tk.Label(
                act_inner,
                text="暂无本机工具调用记录。在 Gemini 桌面端输入 @Gemini Bridge 调用本机工具后，记录会显示在这里。",
                bg=p["surface"],
                fg=p["muted"],
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=px(560),
            ).pack(fill="x", pady=10)
        else:
            for idx, item in enumerate(self.activities[:5]):
                self._build_activity_row(act_inner, item, last=(idx == min(len(self.activities), 5) - 1))

    def _build_activity_row(self, parent: tk.Frame, item: dict[str, Any], *, last: bool) -> None:
        p = self.palette
        status = str(item.get("status") or "")
        status_map = {
            "succeeded": ("成功", p["ok"]),
            "failed": ("失败", p["danger"]),
            "denied": ("已拒绝", p["danger"]),
            "running": ("执行中", p["accent"]),
        }
        st_text, st_color = status_map.get(status, (status or "完成", p["muted"]))
        row = tk.Frame(parent, bg=p["surface"])
        row.pack(fill="x", pady=(7, 7))
        top = tk.Frame(row, bg=p["surface"])
        top.pack(fill="x")
        tk.Label(top, text=str(item.get("action") or "tool"), bg=p["surface"], fg=p["ink"], font=mono_font(9, "bold")).pack(side="left")
        tk.Label(top, text=st_text, bg=p["surface"], fg=st_color, font=ui_font(8, "bold")).pack(side="right")
        summary = str(item.get("summary") or "").replace("\n", " ").strip()
        if summary:
            tk.Label(
                row,
                text=summary[:110] + ("…" if len(summary) > 110 else ""),
                bg=p["surface"],
                fg=p["muted"],
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=px(600),
            ).pack(fill="x", pady=(2, 0))
        if not last:
            tk.Frame(parent, bg=p["divider"], height=1).pack(fill="x")

    # ------------------------------------------------------------------
    # 审批页
    # ------------------------------------------------------------------

    def _render_approvals(self, host: tk.Frame) -> None:
        p = self.palette
        self._page_header(host, "审批", "以下本机操作正在等待你的确认。允许后 Gemini 才会继续执行。")
        if not self.approvals:
            _, inner = self._card(host, pady=(0, 14), padx=24, ipady=34)
            tk.Label(inner, text="✓", bg=p["surface"], fg=p["ok"], font=ui_font(22, "bold")).pack()
            tk.Label(inner, text="没有待审批的操作", bg=p["surface"], fg=p["ink"], font=ui_font(12, "bold")).pack(pady=(6, 4))
            tk.Label(
                inner,
                text="需要你确认的本机工具调用会出现在这里，并会播放提示音提醒。",
                bg=p["surface"],
                fg=p["muted"],
                font=ui_font(9),
                justify="center",
                wraplength=px(420),
            ).pack()
            btn_row = tk.Frame(inner, bg=p["surface"])
            btn_row.pack(pady=(14, 0))
            PillButton(btn_row, text="打开权限设置", command=lambda: self._go_page("permissions"), palette=p, kind="secondary", size="sm").pack()
            return
        for apr in self.approvals:
            self._build_approval_card(host, apr, pady=(0, 12))

    def _build_approval_card(self, parent: tk.Frame, apr: dict[str, Any], *, pady: tuple[int, int] = (0, 10)) -> None:
        p = self.palette
        risk_label, risk_tone = format_approval_risk(apr)
        outer = tk.Frame(parent, bg=p["surface"], highlightthickness=1, highlightbackground=p["divider"])
        outer.pack(fill="x", pady=(px(pady[0]), px(pady[1])))
        inner = tk.Frame(outer, bg=p["surface"])
        inner.pack(fill="both", expand=True, padx=px(18), pady=px(14))

        head = tk.Frame(inner, bg=p["surface"])
        head.pack(fill="x")
        badge_bg = p["danger_soft"] if risk_tone == "danger" else p["warn_soft"]
        badge_fg = p["danger"] if risk_tone == "danger" else p["warn"]
        tk.Label(head, text=risk_label, bg=badge_bg, fg=badge_fg, padx=px(8), pady=px(2), font=ui_font(8, "bold")).pack(side="left")
        tk.Label(head, text=str(apr.get("action") or ""), bg=p["surface"], fg=p["muted"], font=mono_font(9)).pack(side="left", padx=(px(8), 0))
        if len(self.approvals) > 1:
            tk.Label(head, text=f"共 {len(self.approvals)} 项待确认", bg=p["surface"], fg=p["muted"], font=ui_font(8)).pack(side="right")

        summary = str(apr.get("summary") or "请求执行本机操作")
        tk.Label(
            inner,
            text=summary,
            bg=p["surface"],
            fg=p["ink"],
            font=ui_font(11, "bold"),
            anchor="w",
            justify="left",
            wraplength=px(620),
        ).pack(fill="x", pady=(px(8), px(6)))

        targets = apr.get("targets") or []
        if targets:
            tk.Label(
                inner,
                text="\n".join(str(t) for t in targets[:4]),
                bg=p["surface_alt"],
                fg=p["muted"],
                font=mono_font(8),
                anchor="w",
                justify="left",
                padx=px(10),
                pady=px(6),
                wraplength=px(600),
            ).pack(fill="x", pady=(0, px(10)))

        aid = str(apr.get("id") or "")
        actions = tk.Frame(inner, bg=p["surface"])
        actions.pack(fill="x")
        allow_opts = apr.get("allowOptions") or [{"decision": "allow_once", "label": "允许一次"}]
        left_btns = tk.Frame(actions, bg=p["surface"])
        left_btns.pack(side="left")
        for idx, opt in enumerate(allow_opts[:2]):
            dec = str(opt.get("decision") or "allow_once")
            label = str(opt.get("label") or ("允许一次" if idx == 0 else "允许全部"))
            PillButton(
                left_btns,
                text=label,
                command=lambda a_id=aid, d=dec: self._submit_decision(a_id, d),
                palette=p,
                kind="primary" if idx == 0 else "tinted",
                size="sm",
            ).pack(side="left", padx=(0, 8))
        PillButton(
            actions,
            text="拒绝",
            command=lambda a_id=aid: self._submit_decision(a_id, "deny"),
            palette=p,
            kind="destructive",
            size="sm",
        ).pack(side="right")

    def _submit_decision(self, approval_id: str, decision: str) -> None:
        def _worker() -> None:
            try:
                self.client.decide_approval(approval_id, decision)
                msg = "已拒绝该操作" if decision == "deny" else "已批准并放行"
                self._schedule(lambda: (self.show_toast(msg, "ok"), self._trigger_poll_now()))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"审批提交失败：{m}", "danger", 3.5))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # 记忆页
    # ------------------------------------------------------------------

    def _render_memory(self, host: tk.Frame) -> None:
        p = self.palette
        mi = (self.dashboard or {}).get("memoryInfo") or {}
        enabled = bool(mi.get("enabled", True))

        def _actions(frame: tk.Frame) -> None:
            PillButton(frame, text="打开管理台", command=self.open_memory_studio, palette=p, kind="primary", size="sm").pack(side="right")
            PillButton(frame, text="记忆文件夹", command=lambda: self._open_memory_dir("memory"), palette=p, kind="secondary", size="sm").pack(side="right", padx=(0, 8))

        self._page_header(host, "记忆", "浏览、搜索并一键注入项目记忆与检查点快照。", build_actions=_actions)

        bar = tk.Frame(host, bg=p["bg"])
        bar.pack(fill="x", pady=(0, 12))
        self._mem_search_var = tk.StringVar(value=self._mem_search)
        ent = make_entry(bar, palette=p, textvariable=self._mem_search_var, width=30)
        ent.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 10))
        self._mem_search_var.trace_add("write", self._on_mem_search)

        SegmentedControl(
            bar,
            options=[("memories", "记忆"), ("checkpoints", "快照"), ("projects", "项目包")],
            value=self._mem_tab,
            command=self._set_mem_tab,
            palette=p,
        ).pack(side="right")

        self._mem_list_frame = tk.Frame(host, bg=p["bg"])
        self._mem_list_frame.pack(fill="x")
        self._populate_memory_list()

        # 底部防失忆工具条
        _, inner = self._card(host, pady=(16, 0), padx=18, ipady=12)
        row = tk.Frame(inner, bg=p["surface"])
        row.pack(fill="x")
        left = tk.Frame(row, bg=p["surface"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="自动防失忆", bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            left,
            text="开启后会在会话中自动维护记忆与检查点。",
            bg=p["surface"],
            fg=p["muted"],
            font=ui_font(9),
            anchor="w",
        ).pack(fill="x", pady=(2, 0))
        self._make_switch(row, "", enabled, command=self._toggle_auto_memory).pack(side="right")
        PillButton(
            row,
            text="/compact 存档",
            command=self._on_paste_compact,
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right", padx=(0, 8))
        PillButton(
            row,
            text="更改位置",
            command=self._pick_and_set_memory_dir,
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right", padx=(0, 8))

    def _on_mem_search(self, *_args: Any) -> None:
        if self._mem_search_var is not None:
            self._mem_search = self._mem_search_var.get()
        self._populate_memory_list()

    def _set_mem_tab(self, tab: str) -> None:
        self._mem_tab = tab
        self._mem_search = ""
        self._render_page()

    def _populate_memory_list(self) -> None:
        frame = self._mem_list_frame
        if frame is None:
            return
        try:
            if not frame.winfo_exists():
                return
        except Exception:
            return
        p = self.palette
        for ch in frame.winfo_children():
            ch.destroy()
        mdir, cdir = self._get_memory_dirs()
        q = self._mem_search.strip()
        conn_name = str(self.cfg.get("connectorName", "Gemini Bridge"))

        def _empty(text: str) -> None:
            tk.Label(
                frame,
                text=text,
                bg=p["bg"],
                fg=p["muted"],
                font=ui_font(9),
                pady=24,
            ).pack()

        if self._mem_tab == "checkpoints":
            ckpts = list_checkpoints(cdir, query=q)[:25]
            if not ckpts:
                _empty("没有匹配的检查点快照。可在下方点击「/compact 存档」生成。")
                return
            for ck in ckpts:
                self._build_checkpoint_card(frame, ck, conn_name)
        elif self._mem_tab == "projects":
            projs = list_memory_projects(mdir)
            if q:
                projs = [(pn, cnt) for pn, cnt in projs if q.casefold() in pn.casefold()]
            if not projs:
                _empty("还没有项目记忆库。")
                return
            for pname, cnt in projs[:20]:
                self._build_project_card(frame, mdir, pname, cnt, conn_name)
        else:
            mems = list_memories(mdir, query=q, limit=40)
            if not mems:
                _empty("没有匹配的记忆。可以点击右上角「打开管理台」新建或编辑。")
                return
            for rec in mems:
                self._build_memory_card(frame, rec, conn_name)

    def _build_memory_card(self, parent: tk.Frame, rec: Any, conn_name: str) -> None:
        p = self.palette
        card = tk.Frame(parent, bg=p["surface"], highlightthickness=1, highlightbackground=p["divider"])
        card.pack(fill="x", pady=(0, px(8)))
        inner = tk.Frame(card, bg=p["surface"])
        inner.pack(fill="x", padx=px(14), pady=px(10))

        top = tk.Frame(inner, bg=p["surface"])
        top.pack(fill="x")
        tk.Label(top, text=rec.kind_label, bg=p["surface"], fg=p.get(rec.kind_tone, p["muted"]), font=ui_font(8, "bold")).pack(side="left")
        tk.Label(top, text=rec.project_display[:18], bg=p["surface"], fg=p["muted"], font=ui_font(8)).pack(side="left", padx=(6, 0))
        PillButton(
            top,
            text="新对话",
            command=lambda r=rec: self._paste_text_action(build_memories_injection_prompt(conn_name, [r]), f"注入·{r.title[:12]}", new_chat=True),
            palette=p,
            kind="tinted",
            size="sm",
        ).pack(side="right")
        PillButton(
            top,
            text="注入",
            command=lambda r=rec: self._paste_text_action(build_memories_injection_prompt(conn_name, [r]), f"注入·{r.title[:12]}", new_chat=False),
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right", padx=(0, 6))

        tk.Label(inner, text=rec.title, bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold"), anchor="w", justify="left", wraplength=px(620)).pack(fill="x", pady=(6, 2))
        if rec.snippet:
            tk.Label(inner, text=rec.snippet, bg=p["surface"], fg=p["muted"], font=ui_font(9), anchor="w", justify="left", wraplength=px(620)).pack(fill="x")

    def _build_checkpoint_card(self, parent: tk.Frame, ck: Any, conn_name: str) -> None:
        p = self.palette
        card = tk.Frame(parent, bg=p["surface"], highlightthickness=1, highlightbackground=p["divider"])
        card.pack(fill="x", pady=(0, px(8)))
        inner = tk.Frame(card, bg=p["surface"])
        inner.pack(fill="x", padx=px(14), pady=px(10))

        top = tk.Frame(inner, bg=p["surface"])
        top.pack(fill="x")
        tag = "自动快照" if ck.auto else "检查点"
        tk.Label(top, text=f"{tag} · {ck.created_at[:16]}", bg=p["surface"], fg=p["accent_text"], font=ui_font(8, "bold")).pack(side="left")
        PillButton(
            top,
            text="新对话",
            command=lambda c=ck: self._paste_text_action(build_checkpoint_injection_prompt(conn_name, c), f"快照·{c.display_title[:12]}", new_chat=True),
            palette=p,
            kind="tinted",
            size="sm",
        ).pack(side="right")
        PillButton(
            top,
            text="注入",
            command=lambda c=ck: self._paste_text_action(build_checkpoint_injection_prompt(conn_name, c), f"快照·{c.display_title[:12]}", new_chat=False),
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right", padx=(0, 6))
        tk.Label(inner, text=ck.display_title, bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold"), anchor="w", justify="left", wraplength=px(620)).pack(fill="x", pady=(6, 2))
        if ck.preview:
            tk.Label(inner, text=" ".join(ck.preview.split())[:96], bg=p["surface"], fg=p["muted"], font=ui_font(9), anchor="w", justify="left", wraplength=px(620)).pack(fill="x")

    def _build_project_card(self, parent: tk.Frame, mdir: str, project_name: str, count: int, conn_name: str) -> None:
        p = self.palette
        card = tk.Frame(parent, bg=p["surface"], highlightthickness=1, highlightbackground=p["divider"])
        card.pack(fill="x", pady=(0, px(8)))
        inner = tk.Frame(card, bg=p["surface"])
        inner.pack(fill="x", padx=px(14), pady=px(10))

        def _inject(new_chat: bool) -> None:
            items = list_memories(mdir, project=project_name, kind="pin")
            if not items:
                items = list_memories(mdir, project=project_name)[:8]
            else:
                extras = [m for m in list_memories(mdir, project=project_name) if m.kind != "pin"][:3]
                items = (items[:8] + extras)[:10]
            prompt = build_memories_injection_prompt(conn_name, items)
            self._paste_text_action(prompt, f"项目包·{project_name[:12]}", new_chat=new_chat)

        row = tk.Frame(inner, bg=p["surface"])
        row.pack(fill="x")
        tk.Label(row, text=project_name, bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold")).pack(side="left")
        tk.Label(row, text=f"{count} 条记忆", bg=p["surface"], fg=p["muted"], font=ui_font(8)).pack(side="left", padx=(8, 0))
        PillButton(row, text="新对话注入", command=lambda: _inject(True), palette=p, kind="tinted", size="sm").pack(side="right")
        PillButton(row, text="注入当前", command=lambda: _inject(False), palette=p, kind="secondary", size="sm").pack(side="right", padx=(0, 6))

    # ------------------------------------------------------------------
    # 权限页
    # ------------------------------------------------------------------

    def _render_permissions(self, host: tk.Frame) -> None:
        p = self.palette
        self._page_header(host, "权限", "控制 Gemini 调用本机工具时是否需要确认，改动会立即生效。")
        auto_on = bool(self.cfg.get("autoApproveAll", False))

        _, inner = self._card(host, pady=(0, 16), padx=20, ipady=16, bg=p["ok_soft"] if auto_on else p["surface"])
        bg = p["ok_soft"] if auto_on else p["surface"]
        row = tk.Frame(inner, bg=bg)
        row.pack(fill="x")
        left = tk.Frame(row, bg=bg)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="完全自动审批", bg=bg, fg=p["ink"], font=ui_font(11, "bold"), anchor="w").pack(fill="x")
        desc = (
            "开启后会把所有项目策略设为「允许」，并在 0.4 秒内自动放行新到的本机审批。"
            "只影响本机 MCP 操作，可随时关闭。"
        )
        tk.Label(left, text=desc, bg=bg, fg=p["muted"], font=ui_font(9), anchor="w", justify="left", wraplength=px(480)).pack(fill="x", pady=(4, 0))
        if auto_on:
            tk.Label(
                left,
                text=f"本次运行已自动放行 {self.auto_approved_count} 次",
                bg=bg,
                fg=p["ok"],
                font=ui_font(9, "bold"),
                anchor="w",
            ).pack(fill="x", pady=(6, 0))
        self._make_switch(row, "", auto_on, command=self._set_auto_approve_mode).pack(side="right", anchor="n", padx=(12, 0))

        if not auto_on:
            btn_row = tk.Frame(inner, bg=bg)
            btn_row.pack(fill="x", pady=(12, 0))
            PillButton(btn_row, text="恢复默认询问策略", command=self._reset_policies_to_ask, palette=p, kind="secondary", size="sm").pack(side="left")

        policies = (self.dashboard or {}).get("policies") or []
        entry = next((x for x in policies if x.get("projectId") == self.selected_project_id), None) or (policies[0] if policies else None)
        if not entry:
            _, empty = self._card(host, pady=(0, 14), padx=24, ipady=26)
            tk.Label(empty, text="未找到项目权限策略", bg=p["surface"], fg=p["ink"], font=ui_font(11, "bold")).pack()
            tk.Label(
                empty,
                text="请确认本机 Gemini Bridge 服务正在运行，并已登记工作区项目。",
                bg=p["surface"],
                fg=p["muted"],
                font=ui_font(9),
            ).pack(pady=(6, 12))
            PillButton(empty, text="重新检测", command=self._trigger_poll_now, palette=p, kind="secondary", size="sm").pack()
            return

        pid = str(entry.get("projectId") or "")
        rev = int(entry.get("revision") or 1)
        policy_obj = dict(entry.get("policy") or {})
        plugins_map = dict(policy_obj.get("plugins") or {})

        self._section(host, "项目权限", right_text=f"项目：{pid}", top=2, bottom=8)
        _, card = self._card(host, pady=(0, 14), padx=20, ipady=12)

        projects = [x for x in ((self.dashboard or {}).get("projects") or []) if x.get("id")]
        if len(projects) > 1:
            pr = tk.Frame(card, bg=p["surface"])
            pr.pack(fill="x", pady=(0, 8))
            tk.Label(pr, text="切换项目", bg=p["surface"], fg=p["muted"], font=ui_font(9)).pack(side="left")
            SegmentedControl(
                pr,
                options=[(str(x.get("id")), str(x.get("id"))[:12]) for x in projects[:4]],
                value=pid if pid in [str(x.get("id")) for x in projects[:4]] else str(projects[0].get("id")),
                command=self._select_project,
                palette=p,
                font_size=8,
                min_segment_width=40,
            ).pack(side="right")
            self._divider(card, pady=8)

        for idx, (key, label) in enumerate(POLICY_LABELS):
            cur_val = plugins_map.get(key.split(":", 1)[1], "ask") if key.startswith("plugin:") else policy_obj.get(key, "ask")
            row = tk.Frame(card, bg=p["surface"])
            row.pack(fill="x", pady=(7, 7))
            tk.Label(row, text=label, bg=p["surface"], fg=p["ink"], font=ui_font(10), anchor="w").pack(side="left")
            SegmentedControl(
                row,
                options=DECISION_CHOICES,
                value=str(cur_val or "ask"),
                command=lambda v, k=key, pr_id=pid, rv=rev, po=policy_obj: self._update_policy_field(pr_id, rv, po, k, v),
                palette=p,
                min_segment_width=40,
            ).pack(side="right")
            if idx < len(POLICY_LABELS) - 1:
                tk.Frame(card, bg=p["divider"], height=1).pack(fill="x")

    def _select_project(self, project_id: str) -> None:
        self.selected_project_id = project_id
        self._render_page()

    def _set_auto_approve_mode(self, enabled: bool) -> None:
        self.cfg["autoApproveAll"] = bool(enabled)
        save_config(self.cfg, self.config_dir)
        if enabled:
            self._apply_bulk_policy("allow", toast_ok="已开启完全自动审批：所有本机 MCP 操作免确认放行")
            self._trigger_poll_now()
        else:
            self.show_toast("已关闭完全自动审批（已有策略保持不变）", "ok")
        self._refresh_page(force=True)

    def _reset_policies_to_ask(self) -> None:
        self.cfg["autoApproveAll"] = False
        save_config(self.cfg, self.config_dir)
        self._apply_bulk_policy("ask", keep_read_allow=True, toast_ok="已恢复默认安全询问策略（只读保持允许）")

    def _apply_bulk_policy(self, decision: str, *, keep_read_allow: bool = False, toast_ok: str = "策略已更新") -> None:
        policies = list((self.dashboard or {}).get("policies") or [])

        def _worker() -> None:
            try:
                for entry in policies:
                    pid = str(entry.get("projectId") or "")
                    if not pid:
                        continue
                    rev = int(entry.get("revision") or 1)
                    next_policy = dict(entry.get("policy") or {})
                    next_plugins = dict(next_policy.get("plugins") or {})
                    for key, _label in POLICY_LABELS:
                        val = "allow" if (keep_read_allow and key == "read") else decision
                        if key.startswith("plugin:"):
                            next_plugins[key.split(":", 1)[1]] = val
                        else:
                            next_policy[key] = val
                    next_policy["plugins"] = next_plugins
                    self.client.save_policy(pid, next_policy, rev)
                self._schedule(lambda: (self.show_toast(toast_ok, "ok"), self._trigger_poll_now(), self._refresh_page(force=True)))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"批量更新策略失败：{m}", "danger", 3.5))

        if policies:
            threading.Thread(target=_worker, daemon=True).start()
        else:
            self.show_toast(toast_ok, "ok")

    def _update_policy_field(self, project_id: str, revision: int, base_policy: dict[str, Any], key: str, value: str) -> None:
        next_policy = dict(base_policy)
        next_plugins = dict(next_policy.get("plugins") or {})
        if key.startswith("plugin:"):
            next_plugins[key.split(":", 1)[1]] = value
            next_policy["plugins"] = next_plugins
        else:
            next_policy[key] = value

        def _worker() -> None:
            try:
                self.client.save_policy(project_id, next_policy, revision)
                self._schedule(lambda: (self.show_toast("权限已生效", "ok", 2.0), self._trigger_poll_now()))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"保存权限失败：{m}", "danger", 3.5))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # 设置页
    # ------------------------------------------------------------------

    def _setting_row(
        self,
        parent: tk.Frame,
        title: str,
        desc: str = "",
        *,
        desc_color: str | None = None,
    ) -> tuple[tk.Frame, tk.Frame]:
        p = self.palette
        row = tk.Frame(parent, bg=p["surface"])
        row.pack(fill="x", pady=px(9))
        left = tk.Frame(row, bg=p["surface"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold"), anchor="w").pack(fill="x")
        if desc:
            tk.Label(
                left,
                text=desc,
                bg=p["surface"],
                fg=desc_color or p["muted"],
                font=ui_font(9),
                anchor="w",
                justify="left",
                wraplength=px(470),
            ).pack(fill="x", pady=(2, 0))
        right = tk.Frame(row, bg=p["surface"])
        right.pack(side="right", anchor="n", padx=(px(12), 0))
        return row, right

    def _render_settings(self, host: tk.Frame) -> None:
        p = self.palette
        self._page_header(host, "设置", "连接、通知、内置浏览器与软件更新。")

        # 1. 连接
        self._section(host, "连接", top=0, bottom=8)
        _, card = self._card(host, pady=(0, 16), padx=20, ipady=6)
        name_var = tk.StringVar(value=str(self.cfg.get("connectorName", "Gemini Bridge")))
        _, right = self._setting_row(card, "连接器名称", "贴 @ 时使用的名称，需要与 Gemini 内的连接器名称一致。")
        ent = make_entry(right, palette=p, textvariable=name_var, width=16)
        ent.pack(side="left", ipady=3)
        PillButton(
            right,
            text="保存",
            command=lambda v=name_var: self._save_connector_name(v),
            palette=p,
            kind="primary",
            size="sm",
        ).pack(side="left", padx=(8, 0))
        self._divider(card, pady=6)

        hotkey_enabled = bool(self.cfg.get("hotkeyEnabled", True))
        hotkey_desc = f"在任意窗口按下 {HOTKEY_LABEL}，即可将 @连接器名 贴入 Gemini 输入框。"
        hotkey_desc_color = None
        if hotkey_enabled and self._hotkey is not None and getattr(self._hotkey, "registered", None) is False:
            hotkey_desc += " 当前注册失败：快捷键可能被其他程序占用。"
            hotkey_desc_color = p["danger"]
        _, right = self._setting_row(card, "全局热键", hotkey_desc, desc_color=hotkey_desc_color)
        self._make_switch(right, "hotkeyEnabled", hotkey_enabled).pack(side="right")

        # 2. 通用
        self._section(host, "通用", bottom=8)
        _, card = self._card(host, pady=(0, 16), padx=20, ipady=6)
        toggles = [
            ("直接粘贴进 Gemini", "开启后「贴 @」会自动聚焦 Gemini 并粘贴；关闭时只写入剪贴板。", "pasteDirectlyIntoGemini"),
            ("待审批时播放提示音", "有新的本机操作等待确认时提醒。", "soundEnabled"),
            ("任务完成时播放提示音", "后台本机工具调用结束后提醒。", "taskDoneSound"),
            ("自动检查更新", "每 6 小时在后台检查桌面端更新。", "autoCheckUpdates"),
        ]
        for idx, (title, desc, key) in enumerate(toggles):
            _, right = self._setting_row(card, title, desc)
            self._make_switch(right, key, bool(self.cfg.get(key, True))).pack(side="right")
            self._divider(card, pady=6)

        _, right = self._setting_row(card, "外观", "默认跟随 Windows 系统浅色 / 深色设置。")
        SegmentedControl(
            right,
            options=[("auto", "跟随系统"), ("light", "浅色"), ("dark", "深色")],
            value=str(self.cfg.get("theme", "auto")),
            command=self._change_theme,
            palette=p,
        ).pack(side="right")
        self._divider(card, pady=6)

        vol = int(self.cfg.get("soundVolume", 80))
        _, right = self._setting_row(card, "提示音量")
        self._volume_label = tk.Label(right, text=f"{vol}%", bg=p["surface"], fg=p["muted"], font=ui_font(9), width=4, anchor="e")
        self._volume_label.pack(side="right", padx=(6, 0))
        Slider(
            right,
            value=vol,
            palette=p,
            on_change=self._on_volume_change,
            on_commit=self._on_volume_commit,
        ).pack(side="right", padx=(10, 4))
        PillButton(
            right,
            text="试听完成",
            command=lambda: play_chime_async("done", int(self.cfg.get("soundVolume", 80))),
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right", padx=(0, 6))
        PillButton(
            right,
            text="试听审批",
            command=lambda: play_chime_async("normal", int(self.cfg.get("soundVolume", 80))),
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right")

        # 3. 内置浏览器
        self._section(host, "内置浏览器", bottom=8)
        b_info = get_isolated_browser_info(self.client.state_dir)
        if b_info.get("hasLocalProfile") or b_info.get("hasSyncedCookies"):
            b_status = f"已存登录态 · {b_info.get('sizeMB', 0.0)} MB"
        elif b_info.get("exists"):
            b_status = f"已就绪 · {b_info.get('sizeMB', 0.0)} MB"
        else:
            b_status = "尚未打开"
        _, inner = self._card(host, pady=(0, 16), padx=20, ipady=12)
        row = tk.Frame(inner, bg=p["surface"])
        row.pack(fill="x")
        left = tk.Frame(row, bg=p["surface"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="独立隔离环境", bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            left,
            text=f"供网页操作工具使用，与日常浏览器完全隔离。当前状态：{b_status}",
            bg=p["surface"],
            fg=p["muted"],
            font=ui_font(9),
            anchor="w",
            justify="left",
            wraplength=px(470),
        ).pack(fill="x", pady=(2, 0))
        btns = tk.Frame(inner, bg=p["surface"])
        btns.pack(fill="x", pady=(10, 0))
        PillButton(btns, text="打开内置浏览器", command=self._open_isolated_browser_action, palette=p, kind="secondary", size="sm").pack(side="left")
        PillButton(btns, text="导入 Cookies", command=self._import_cookies_action, palette=p, kind="secondary", size="sm").pack(side="left", padx=(8, 0))
        PillButton(btns, text="清理登录态", command=self._clear_isolated_browser_action, palette=p, kind="secondary", size="sm").pack(side="left", padx=(8, 0))
        PillButton(btns, text="打开目录", command=self._open_browser_profile_dir, palette=p, kind="ghost", size="sm").pack(side="left", padx=(8, 0))

        # 4. 软件更新
        self._section(host, "软件更新", bottom=8)
        has_upd = bool(self._update_info.get("hasUpdate"))
        upd_bg = p["warn_soft"] if has_upd else p["surface"]
        if self._update_applying:
            upd_txt, upd_fg = "正在下载并更新，请稍候…", p["accent_text"]
        elif self._update_checking:
            upd_txt, upd_fg = "正在检查更新…", p["muted"]
        elif has_upd:
            upd_txt = f"发现新版本 v{self._update_info.get('latestVersion')}（当前 v{__version__}）"
            upd_fg = p["warn"]
        elif self._update_info.get("error"):
            upd_txt = f"检查更新失败：{str(self._update_info.get('error'))[:32]}"
            upd_fg = p["danger"]
        elif self._update_info.get("latestVersion"):
            upd_txt, upd_fg = f"已是最新版本 v{__version__}", p["ok"]
        else:
            upd_txt, upd_fg = f"当前版本 v{__version__}", p["muted"]
        _, inner = self._card(host, pady=(0, 16), padx=20, ipady=12, bg=upd_bg)
        row = tk.Frame(inner, bg=upd_bg)
        row.pack(fill="x")
        left = tk.Frame(row, bg=upd_bg)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="Gemini Bridge Desktop", bg=upd_bg, fg=p["ink"], font=ui_font(10, "bold"), anchor="w").pack(fill="x")
        tk.Label(left, text=upd_txt, bg=upd_bg, fg=upd_fg, font=ui_font(9), anchor="w").pack(fill="x", pady=(2, 0))
        btns = tk.Frame(row, bg=upd_bg)
        btns.pack(side="right", anchor="n")
        if has_upd and self._update_info.get("downloadUrl") and not self._update_applying:
            PillButton(btns, text="更新并重启", command=self._apply_update_async, palette=p, kind="primary", size="sm").pack(side="right")
        PillButton(
            btns,
            text="检查中…" if self._update_checking else "检查更新",
            command=lambda: self._check_update_async(force=True, notify_up_to_date=True),
            palette=p,
            kind="secondary",
            size="sm",
        ).pack(side="right", padx=(8, 0))
        PillButton(
            btns,
            text="发布页",
            command=lambda: webbrowser.open(str(self._update_info.get("releaseUrl") or RELEASES_PAGE_URL)),
            palette=p,
            kind="ghost",
            size="sm",
        ).pack(side="right", padx=(8, 0))

        # 5. 关于与退出
        _, inner = self._card(host, pady=(4, 0), padx=20, ipady=12)
        row = tk.Frame(inner, bg=p["surface"])
        row.pack(fill="x")
        left = tk.Frame(row, bg=p["surface"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="Gemini Bridge Desktop", bg=p["surface"], fg=p["ink"], font=ui_font(10, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            left,
            text="关闭窗口后会最小化到系统托盘并在后台继续运行；如需彻底退出请点击右侧按钮。",
            bg=p["surface"],
            fg=p["muted"],
            font=ui_font(9),
            anchor="w",
            justify="left",
            wraplength=px(470),
        ).pack(fill="x", pady=(2, 0))
        PillButton(row, text="退出应用", command=self.shutdown, palette=p, kind="destructive", size="sm").pack(side="right", anchor="n")

    def _save_connector_name(self, var: tk.StringVar) -> None:
        self.cfg["connectorName"] = var.get().strip() or "Gemini Bridge"
        save_config(self.cfg, self.config_dir)
        self.show_toast(f"已保存连接器名称：{self.cfg['connectorName']}", "ok")
        self._refresh_page(force=True)

    def _set_cfg_flag(self, key: str, value: Any) -> None:
        self.cfg[key] = value
        save_config(self.cfg, self.config_dir)
        if key == "hotkeyEnabled":
            self._apply_hotkey_setting()
        self._refresh_page(force=True)

    def _change_theme(self, theme_val: str) -> None:
        self.cfg["theme"] = theme_val
        save_config(self.cfg, self.config_dir)
        self.palette = resolve_palette(theme_val)
        if self._memory_studio is not None:
            try:
                self._memory_studio.win.destroy()
            except Exception:
                pass
            self._memory_studio = None
        if self._layout is not None:
            try:
                self._layout.destroy()
            except Exception:
                pass
        self._build_shell()
        self._sidebar_sig = ""
        self._page_sig = ""
        self._render_page()
        self._update_sidebar(force=True)

    def _on_volume_change(self, value: int) -> None:
        self.cfg["soundVolume"] = int(value)
        if self._volume_label is not None:
            try:
                self._volume_label.configure(text=f"{int(value)}%")
            except Exception:
                pass

    def _on_volume_commit(self, value: int) -> None:
        self.cfg["soundVolume"] = int(value)
        save_config(self.cfg, self.config_dir)

    # ------------------------------------------------------------------
    # 动作：贴 @ / 记忆 / 浏览器
    # ------------------------------------------------------------------

    def _paste_text_action(self, text: str, label: str, *, new_chat: bool = False) -> None:
        paste = bool(self.cfg.get("pasteDirectlyIntoGemini", True))

        def _worker() -> None:
            hwnd = 0
            try:
                st = find_gemini_desktop_window()
                if st.found:
                    hwnd = st.hwnd
            except Exception:
                hwnd = 0
            ok, msg = focus_and_paste_into_gemini(text, hwnd, paste=paste, new_chat=new_chat)

            def _done() -> None:
                self.show_toast(f"{label}：{msg}", "ok" if ok else "danger", 3.0)

            self._schedule(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_paste_mention(self) -> None:
        name = self.cfg.get("connectorName", "Gemini Bridge")
        self._paste_text_action(mention_prefix(name), f"@{name}")

    def _on_paste_compact(self) -> None:
        name = self.cfg.get("connectorName", "Gemini Bridge")
        self._paste_text_action(build_compact_prompt(name), "/compact")

    def _get_memory_dirs(self) -> tuple[str, str]:
        mi = (self.dashboard or {}).get("memoryInfo") or {}
        mdir = str(mi.get("memoryDir") or "")
        cdir = str(mi.get("checkpointDir") or "")
        if not mdir:
            mdir = str(os.path.join(os.path.expanduser("~"), ".gemini", "bridge_memory"))
        if not cdir:
            cdir = str(os.path.join(os.path.expanduser("~"), ".gemini", "bridge_checkpoints"))
        return mdir, cdir

    def _open_memory_dir(self, kind: str = "memory") -> None:
        def _worker() -> None:
            try:
                self.client.open_memory_dir(kind=kind)
                label = "记忆文件夹" if kind == "memory" else "检查点文件夹"
                self._schedule(lambda: self.show_toast(f"已打开{label}", "ok"))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"打开目录失败：{m}", "danger", 3.5))

        threading.Thread(target=_worker, daemon=True).start()

    def open_memory_studio(self) -> None:
        if self._memory_studio is not None:
            try:
                if self._memory_studio.win.winfo_exists():
                    self._memory_studio.bring_to_front()
                    return
            except Exception:
                self._memory_studio = None

        def _copy_only(text: str, label: str) -> None:
            ok = set_clipboard_text(text)
            self.show_toast(f"{label}：已复制到剪贴板" if ok else "复制失败", "ok" if ok else "danger")

        def _on_studio_close() -> None:
            self._memory_studio = None

        self.show_window()
        self._memory_studio = MemoryStudioWindow(
            self.root,
            palette=self.palette,
            get_dirs=self._get_memory_dirs,
            get_connector_name=lambda: str(self.cfg.get("connectorName", "Gemini Bridge")),
            on_inject=lambda text, label, new_chat: self._paste_text_action(text, label, new_chat=new_chat),
            on_copy_only=_copy_only,
            on_open_dir=self._open_memory_dir,
            on_mutated=self._trigger_poll_now,
            on_close=_on_studio_close,
        )

    def _toggle_auto_memory(self, value: bool) -> None:
        def _worker() -> None:
            try:
                self.client.set_preferences(autoMemoryAnchor=value)
                self._schedule(lambda: (self.show_toast(f"自动防失忆已{'开启' if value else '关闭'}", "ok"), self._trigger_poll_now()))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"切换失败：{m}", "danger", 3.5))

        threading.Thread(target=_worker, daemon=True).start()

    def _pick_and_set_memory_dir(self) -> None:
        def _worker() -> None:
            try:
                picked = self.client.pick_memory_dir()
                if not picked.get("picked") or not picked.get("path"):
                    return
                res = self.client.set_preferences(customMemoryDir=str(picked["path"]))
                migrated = int(res.get("migratedFiles") or 0)
                self._schedule(
                    lambda: (
                        self.show_toast(f"已切换记忆库位置（同步 {migrated} 项数据）", "ok", 3.5),
                        self._trigger_poll_now(),
                    )
                )
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"更改位置失败：{m}", "danger", 4.0))

        threading.Thread(target=_worker, daemon=True).start()

    def _open_isolated_browser_action(self) -> None:
        state_dir = self.client.state_dir

        def _worker() -> None:
            try:
                open_isolated_browser(state_dir)
                self._schedule(lambda: self.show_toast("已打开内置浏览器。登录常用网站后，AI 操作网页会自动复用登录态。", "ok", 3.6))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"打开内置浏览器失败：{m}", "danger", 4.0))

        threading.Thread(target=_worker, name="bridge-desktop-open-browser", daemon=True).start()

    def _import_cookies_action(self) -> None:
        from tkinter import filedialog

        raw_text = ""
        try:
            chosen = filedialog.askopenfilename(
                parent=self.root,
                title="选择 Cookies 文件（取消则尝试读取剪贴板）",
                filetypes=[("Cookies 文件", "*.json *.txt"), ("所有文件", "*.*")],
            )
        except Exception:
            chosen = ""

        if chosen:
            try:
                with open(chosen, "r", encoding="utf-8", errors="ignore") as fh:
                    raw_text = fh.read()
            except OSError as exc:
                self.show_toast(f"读取 Cookies 文件失败：{exc}", "danger", 3.6)
                return
        else:
            try:
                clip = self.root.clipboard_get()
            except Exception:
                clip = ""
            if clip and (clip.lstrip().startswith("[") or clip.lstrip().startswith("{") or "\t" in clip):
                raw_text = clip
            else:
                self.show_toast("已取消。可选择 .json / .txt 文件，或复制 Cookies JSON 后再试。", "warn", 3.6)
                return

        try:
            res = import_cookies_to_isolated_browser(self.client.state_dir, raw_text)
            imp = int(res.get("imported") or 0)
            skip = int(res.get("skippedGoogle") or 0)
            extra = f"（已自动排除 {skip} 条 Google 域名）" if skip > 0 else "（已自动排除 Google 域名）"
            self.show_toast(f"已导入 {imp} 条 Cookies{extra}", "ok", 4.0)
            self._refresh_page(force=True)
        except Exception as exc:
            self.show_toast(f"导入 Cookies 失败：{exc}", "danger", 4.0)

    def _clear_isolated_browser_action(self) -> None:
        state_dir = self.client.state_dir

        def _worker() -> None:
            try:
                res = clear_isolated_browser_state(state_dir)
                locked = int(res.get("locked") or 0)
                if locked > 0:
                    msg, tone = "已写入清理标记（部分文件正被内置浏览器占用，关闭窗口后生效）", "warn"
                else:
                    msg, tone = "已清理内置浏览器的 Cookies 与登录态（不影响日常浏览器）", "ok"
                self._schedule(lambda m=msg, t=tone: (self.show_toast(m, t, 3.6), self._refresh_page(force=True)))
            except Exception as exc:
                self._schedule(lambda m=str(exc): self.show_toast(f"清理登录态失败：{m}", "danger", 3.8))

        threading.Thread(target=_worker, name="bridge-desktop-clear-browser", daemon=True).start()

    def _open_browser_profile_dir(self) -> None:
        pdir = browser_profile_dir(self.client.state_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(pdir))  # type: ignore[attr-defined]
            self.show_toast("已打开内置浏览器隔离目录", "ok")
        except Exception as exc:
            self.show_toast(f"打开目录失败：{exc}", "danger", 3.2)

    # ------------------------------------------------------------------
    # 更新
    # ------------------------------------------------------------------

    def _check_update_async(self, *, force: bool = False, notify_up_to_date: bool = False) -> None:
        if self._update_checking or self._update_applying or self._closing:
            return
        self._update_checking = True
        self._refresh_page(force=True)
        cfg_root = self.config_dir or desktop_config_dir()

        def _worker() -> None:
            info = check_desktop_update(cfg_root, force=force)

            def _done() -> None:
                self._update_checking = False
                self._update_info = info
                if info.get("hasUpdate"):
                    latest = str(info.get("latestVersion") or "")
                    if force or latest != self._update_notified_ver:
                        self._update_notified_ver = latest
                        self.show_toast(f"发现新版本 v{latest}", "warn", 4.0)
                elif info.get("error"):
                    if notify_up_to_date:
                        self.show_toast(f"检查更新失败：{info['error']}", "danger", 3.4)
                elif notify_up_to_date:
                    self.show_toast(f"当前已是最新版本 v{__version__}", "ok", 2.4)
                self._refresh_page(force=True)

            self._schedule(_done)

        threading.Thread(target=_worker, name="bridge-desktop-update-check", daemon=True).start()

    def _apply_update_async(self) -> None:
        dl_url = str(self._update_info.get("downloadUrl") or "").strip()
        if not dl_url or self._update_applying:
            return
        self._update_applying = True
        self.show_toast("正在下载并更新，请稍候…", "ok", 8.0)
        self._refresh_page(force=True)
        install_root = get_install_root()

        def _worker() -> None:
            try:
                res = apply_desktop_update(install_root, dl_url)
                new_ver = str(res.get("version") or self._update_info.get("latestVersion") or "")

                def _restart() -> None:
                    self._update_applying = False
                    self.show_toast(f"已更新至 v{new_ver}，正在重启…", "ok", 2.0)
                    if relaunch_desktop_app(install_root):
                        self.root.after(450, self.shutdown)

                self._schedule(_restart)
            except Exception as exc:
                err_msg = str(exc)

                def _fail() -> None:
                    self._update_applying = False
                    self.show_toast(f"更新失败：{err_msg}", "danger", 4.5)
                    self._refresh_page(force=True)

                self._schedule(_fail)

        threading.Thread(target=_worker, name="bridge-desktop-update-apply", daemon=True).start()

    def _schedule_update_check_loop(self) -> None:
        if self._closing:
            return
        if self.cfg.get("autoCheckUpdates", True):
            self._check_update_async(force=False, notify_up_to_date=False)
        self.root.after(6 * 3600 * 1000, self._schedule_update_check_loop)

    # ------------------------------------------------------------------
    # 轮询与状态同步
    # ------------------------------------------------------------------

    def _trigger_poll_now(self) -> None:
        if self._poll_inflight or self._closing:
            return
        self._poll_inflight = True

        def _worker() -> None:
            dash = None
            approvals: list[dict[str, Any]] = []
            auto_approved: list[dict[str, Any]] = []
            activities: list[dict[str, Any]] = []
            err = ""
            auto_mode = bool(self.cfg.get("autoApproveAll", False))
            try:
                dash = self.client.get_dashboard()
                svc_state = (dash.get("service") or {}).get("state")
                if svc_state == "ready":
                    approvals = self.client.list_approvals()
                    if auto_mode and approvals:
                        approvals, auto_approved = auto_approve_pending_items(self.client, approvals)
                    activities = self.client.list_activity()
            except Exception as exc:
                err = str(exc)

            def _apply() -> None:
                self._poll_inflight = False
                self._apply_poll_result(dash, approvals, activities, err, auto_approved=auto_approved)

            self._schedule(_apply)

        threading.Thread(target=_worker, name="bridge-desktop-poll", daemon=True).start()

    def _apply_poll_result(
        self,
        dash: dict[str, Any] | None,
        approvals: list[dict[str, Any]],
        activities: list[dict[str, Any]],
        err: str,
        *,
        auto_approved: list[dict[str, Any]] | None = None,
    ) -> None:
        if self._closing:
            return
        self.dashboard = dash
        self.last_error = err
        pending = [a for a in approvals if a.get("status", "pending") == "pending"]
        self.approvals = pending
        if activities:
            self.activities = activities[:20]

        if auto_approved:
            self.auto_approved_count += len(auto_approved)
            last_item = auto_approved[-1]
            label = str(last_item.get("summary") or last_item.get("action") or "本机操作").replace("\n", " ")
            self.show_toast(f"已自动放行：{label[:28]}", "ok", 1.8)

        projects = (dash or {}).get("projects") or []
        if projects and not any(pr.get("id") == self.selected_project_id for pr in projects):
            default_proj = next((pr for pr in projects if pr.get("isDefault")), projects[0])
            self.selected_project_id = str(default_proj.get("id") or "")

        # 新到达的审批：提示音 + 托盘通知
        pending_ids = {str(a.get("id") or "") for a in pending if a.get("id")}
        new_ids = pending_ids - self._seen_approval_ids
        self._seen_approval_ids = pending_ids
        if new_ids:
            if self.cfg.get("soundEnabled", True):
                _, risk_tone = format_approval_risk(pending[0])
                play_chime_async("high" if risk_tone == "danger" else "normal", int(self.cfg.get("soundVolume", 80)))
            if self._hidden and self._tray is not None:
                first = next((a for a in pending if str(a.get("id") or "") in new_ids), pending[0])
                summary = str(first.get("summary") or first.get("action") or "本机操作")
                try:
                    self._tray.notify("Gemini Bridge · 待审批", summary[:64])
                except Exception:
                    pass

        # 任务完成提示音
        cur_calls = (dash or {}).get("activeCalls") or []
        cur_call_ids = {str(c.get("id") or c.get("action") or "") for c in cur_calls if isinstance(c, dict)}
        now_ts = time.time()
        if cur_call_ids:
            if not self._active_call_ids:
                self._active_call_since = now_ts
            self._active_call_ids = cur_call_ids
        elif self._active_call_ids:
            elapsed = now_ts - self._active_call_since
            self._active_call_ids = set()
            self._active_call_since = 0.0
            if elapsed >= 2.0 and not pending and self.cfg.get("taskDoneSound", True):
                play_chime_async("done", int(self.cfg.get("soundVolume", 80)))
                self.show_toast("本机工具任务已完成", "ok", 2.4)

        self._update_sidebar()
        self._refresh_page()

    def _schedule_poll_loop(self) -> None:
        if self._closing:
            return
        self._trigger_poll_now()
        if self.cfg.get("autoApproveAll", False):
            interval = 600
        elif self.approvals:
            interval = 1000
        else:
            interval = 1800
        self.root.after(interval, self._schedule_poll_loop)

    # ------------------------------------------------------------------
    # 窗口显隐 / 生命周期
    # ------------------------------------------------------------------

    def hide_to_tray(self) -> None:
        if self._closing:
            return
        self._hidden = True
        try:
            self.root.withdraw()
        except Exception:
            pass
        if not self._tray_hint_shown and self._tray is not None:
            self._tray_hint_shown = True
            try:
                self._tray.notify("Gemini Bridge 仍在后台运行", f"点击托盘图标可重新打开；按 {HOTKEY_LABEL} 可继续贴 @。")
            except Exception:
                pass

    def show_window(self) -> None:
        if self._closing:
            return
        self._hidden = False
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass
        self._refresh_page()

    def toggle_window(self) -> None:
        try:
            viewable = bool(self.root.winfo_viewable())
        except Exception:
            viewable = False
        if self._hidden or not viewable:
            self.show_window()
        else:
            self.hide_to_tray()

    def run(self) -> None:
        if self._start_minimized:
            self._hidden = True
            try:
                self.root.withdraw()
            except Exception:
                pass
        self.root.after(120, self._trigger_poll_now)
        self.root.after(200, self._schedule_poll_loop)
        self.root.after(4500, self._schedule_update_check_loop)
        try:
            self.root.mainloop()
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self._memory_studio is not None:
            try:
                self._memory_studio.win.destroy()
            except Exception:
                pass
            self._memory_studio = None
        if self._hotkey is not None:
            try:
                self._hotkey.stop()
            except Exception:
                pass
            self._hotkey = None
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        try:
            self.client.close()
        except Exception:
            pass
        self._remove_pid_file()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
