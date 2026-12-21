"""Apple HIG 风格的轻量 Tk 组件库。

用 Canvas 自绘圆角按钮、开关、分段控件与滑块，配合系统字体与 Apple 语义色，
让常规桌面窗口在 Tkinter 下也能呈现接近 macOS 的克制观感。
所有像素尺寸统一乘以 DPI 缩放因子 px()，避免高缩放比下文字被裁剪。
"""

from __future__ import annotations

from typing import Any, Callable

import tkinter as tk
import tkinter.font as tkfont

FONT_UI = "Microsoft YaHei UI"
FONT_MONO = "Consolas"
FONT_ICON = "Segoe MDL2 Assets"

_SCALE = 1.0


def set_ui_scale(scale: float) -> None:
    """设置全局 UI 缩放因子（1.0 = 96 DPI）。"""
    global _SCALE
    try:
        _SCALE = max(1.0, min(2.5, float(scale)))
    except Exception:
        _SCALE = 1.0


def ui_scale() -> float:
    return _SCALE


def px(value: float) -> int:
    return int(round(value * _SCALE))


def ui_font(size: int = 10, weight: str = "normal") -> tuple[str, int, str]:
    return (FONT_UI, int(size), weight)


def mono_font(size: int = 9, weight: str = "normal") -> tuple[str, int, str]:
    return (FONT_MONO, int(size), weight)


def icon_font(size: int = 12) -> tuple[str, int]:
    return (FONT_ICON, int(size))


def measure_text(text: str, font: tuple) -> int:
    try:
        return int(tkfont.Font(font=font).measure(text))
    except Exception:
        return len(text) * 9


def round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float = 8, **kwargs: Any) -> int:
    """在 Canvas 上绘制平滑圆角矩形（smooth polygon）。"""
    r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    kwargs.setdefault("outline", "")
    return int(canvas.create_polygon(points, smooth=True, **kwargs))


def _invoke_later(widget: tk.Misc, fn: Callable[[], None]) -> None:
    try:
        widget.winfo_toplevel().after(0, fn)
    except Exception:
        fn()


class PillButton(tk.Canvas):
    """圆角按钮：primary / secondary / tinted / ghost / destructive。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        text: str,
        command: Callable[[], None],
        palette: dict[str, Any],
        kind: str = "secondary",
        size: str = "md",
        font_size: int = 10,
        bold: bool = False,
        min_width: int = 0,
        enabled: bool = True,
    ) -> None:
        self.p = palette
        self.kind = kind
        self.command = command
        self._enabled = enabled
        self._hover = False
        self._pressed = False
        self._focus = False
        self._text = text
        self._font = ui_font(font_size, "bold" if bold else "normal")
        self._size = size
        pad_x = px(14) if size == "md" else px(9)
        height = px(32) if size == "md" else px(25)
        width = max(int(min_width), measure_text(text, self._font) + pad_x * 2)
        self._pad_x = pad_x
        self._radius = px(8) if size == "md" else px(6)
        try:
            parent_bg = str(parent.cget("bg"))
        except Exception:
            parent_bg = palette["bg"]
        self._parent_bg = parent_bg
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2" if enabled else "arrow",
            takefocus=1 if enabled else 0,
        )
        self._bw = width
        self._bh = height
        self._draw()
        if enabled:
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<ButtonRelease-1>", self._on_release)
            self.bind("<Return>", lambda _e: self._fire())
            self.bind("<space>", lambda _e: self._fire())
            self.bind("<FocusIn>", self._on_focus_in)
            self.bind("<FocusOut>", self._on_focus_out)

    def _palette_pair(self) -> tuple[str, str, str]:
        p = self.p
        if self.kind == "primary":
            return p["accent_fill"], "#FFFFFF", p["accent_hover"]
        if self.kind == "secondary":
            return p["btn_bg"], p["ink"], p["btn_hover"]
        if self.kind == "tinted":
            return p["accent_soft"], p["accent_text"], p["btn_hover"]
        if self.kind == "destructive":
            return self._parent_bg, p["danger"], p["danger_soft"]
        return self._parent_bg, p["accent_text"], p["accent_soft"]

    def _draw(self) -> None:
        self.delete("all")
        base, fg, hover = self._palette_pair()
        if not self._enabled:
            fg = self.p["muted"]
        bg = hover if (self._hover or self._pressed) else base
        if self._pressed and self.kind == "secondary":
            bg = self.p["btn_hover"]
        if self._pressed and self.kind == "primary":
            bg = self.p["accent_hover"]
        if bg != self._parent_bg:
            round_rect(self, 1, 1, self._bw - 1, self._bh - 1, self._radius, fill=bg)
        if self._focus:
            round_rect(self, 1, 1, self._bw - 1, self._bh - 1, self._radius, fill="", outline=self.p["accent"], width=2)
        self.create_text(self._bw / 2, self._bh / 2, text=self._text, fill=fg, font=self._font)

    def _on_enter(self, _e: Any) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _e: Any) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e: Any) -> None:
        self._pressed = True
        self._draw()

    def _on_release(self, event: Any) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        inside = 0 <= int(event.x) <= self._bw and 0 <= int(event.y) <= self._bh
        if was_pressed and inside:
            self._fire()

    def _fire(self) -> None:
        if not self._enabled:
            return
        _invoke_later(self, self.command)

    def _on_focus_in(self, _e: Any) -> None:
        self._focus = True
        self._draw()

    def _on_focus_out(self, _e: Any) -> None:
        self._focus = False
        self._draw()


class ToggleSwitch(tk.Canvas):
    """Apple 风格开关（开启为绿色胶囊 + 白色滑块）。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        value: bool,
        command: Callable[[bool], None],
        palette: dict[str, Any],
        enabled: bool = True,
    ) -> None:
        self.p = palette
        self.value = bool(value)
        self.command = command
        self._enabled = enabled
        self._focus = False
        self._hover = False
        self._cw = px(46)
        self._ch = px(26)
        try:
            parent_bg = str(parent.cget("bg"))
        except Exception:
            parent_bg = palette["surface"]
        super().__init__(
            parent,
            width=self._cw,
            height=self._ch,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2" if enabled else "arrow",
            takefocus=1 if enabled else 0,
        )
        self._draw()
        if enabled:
            self.bind("<ButtonRelease-1>", self._toggle)
            self.bind("<Return>", lambda _e: self._toggle(None))
            self.bind("<space>", lambda _e: self._toggle(None))
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<FocusIn>", self._on_focus_in)
            self.bind("<FocusOut>", self._on_focus_out)

    def _draw(self) -> None:
        self.delete("all")
        p = self.p
        track_on = p["switch_on"]
        track_off = p["switch_off"]
        if not self._enabled:
            track_on = p["border"]
            track_off = p["surface_alt"]
        track = track_on if self.value else track_off
        r = px(9)
        round_rect(self, px(3), px(4), px(43), px(22), r, fill=track)
        knob_x = px(32) if self.value else px(14)
        self.create_oval(knob_x - r, px(4), knob_x + r, px(22), fill="#FFFFFF", outline="")
        if self._focus:
            round_rect(self, px(1), px(2), px(45), px(24), px(11), fill="", outline=p["accent"], width=2)

    def _toggle(self, _e: Any) -> None:
        if not self._enabled:
            return
        new_val = not self.value
        self.value = new_val
        self._draw()
        _invoke_later(self, lambda v=new_val: self.command(v))

    def _on_enter(self, _e: Any) -> None:
        self._hover = True

    def _on_leave(self, _e: Any) -> None:
        self._hover = False

    def _on_focus_in(self, _e: Any) -> None:
        self._focus = True
        self._draw()

    def _on_focus_out(self, _e: Any) -> None:
        self._focus = False
        self._draw()


class SegmentedControl(tk.Canvas):
    """Apple 风格分段控件：浅灰轨道 + 选中段浮起。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        options: list[tuple[str, str]],
        value: str,
        command: Callable[[str], None],
        palette: dict[str, Any],
        font_size: int = 9,
        min_segment_width: int = 44,
    ) -> None:
        self.p = palette
        self.options = options
        self.value = value
        self.command = command
        self._font = ui_font(font_size)
        self._height = px(28)
        self._widths = [max(px(min_segment_width), measure_text(label, self._font) + px(20)) for _v, label in options]
        total = sum(self._widths) + px(4)
        try:
            parent_bg = str(parent.cget("bg"))
        except Exception:
            parent_bg = palette["surface"]
        super().__init__(
            parent,
            width=total,
            height=self._height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._total = total
        self._draw()
        self.bind("<ButtonRelease-1>", self._on_click)

    def _draw(self) -> None:
        p = self.p
        self.delete("all")
        round_rect(self, 0, px(2), self._total, self._height - px(2), px(7), fill=p["segment_track"])
        x = px(2)
        for (val, label), w in zip(self.options, self._widths):
            selected = val == self.value
            if selected:
                round_rect(self, x, px(4), x + w, self._height - px(4), px(5), fill=p["segment_selected"], outline=p["border"], width=1)
            fg = p["ink"] if selected else p["muted"]
            self.create_text(
                x + w / 2,
                self._height / 2,
                text=label,
                fill=fg,
                font=ui_font(9, "bold" if selected else "normal"),
            )
            x += w

    def _on_click(self, event: Any) -> None:
        x = int(event.x)
        cursor = px(2)
        for (val, _label), w in zip(self.options, self._widths):
            if cursor <= x <= cursor + w:
                if val != self.value:
                    _invoke_later(self, lambda v=val: self.command(v))
                return
            cursor += w


class Slider(tk.Canvas):
    """极简滑块：4px 轨道 + 圆形滑块，拖动实时回调、松手提交保存。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        value: int,
        palette: dict[str, Any],
        on_change: Callable[[int], None] | None = None,
        on_commit: Callable[[int], None] | None = None,
        width: int = 132,
    ) -> None:
        self.p = palette
        self._width = px(width)
        self._height = px(24)
        self._value = max(0, min(100, int(value)))
        self._on_change = on_change
        self._on_commit = on_commit
        try:
            parent_bg = str(parent.cget("bg"))
        except Exception:
            parent_bg = palette["surface"]
        super().__init__(
            parent,
            width=self._width,
            height=self._height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._draw()
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _draw(self) -> None:
        p = self.p
        self.delete("all")
        inset = px(8)
        x0, x1 = inset, self._width - inset
        cy = self._height / 2
        round_rect(self, x0, cy - px(2), x1, cy + px(2), px(2), fill=p["segment_track"])
        frac = self._value / 100.0
        kx = x0 + (x1 - x0) * frac
        if kx > x0:
            round_rect(self, x0, cy - px(2), kx, cy + px(2), px(2), fill=p["accent"])
        r = px(8)
        self.create_oval(kx - r, cy - r, kx + r, cy + r, fill="#FFFFFF", outline=p["border"], width=1)

    def _set_from_x(self, x: int) -> None:
        inset = px(8)
        x0, x1 = inset, self._width - inset
        frac = max(0.0, min(1.0, (x - x0) / float(x1 - x0)))
        new_value = int(round(frac * 100))
        if new_value != self._value:
            self._value = new_value
            self._draw()
            if self._on_change:
                self._on_change(new_value)

    def _on_press(self, event: Any) -> None:
        self._set_from_x(int(event.x))

    def _on_drag(self, event: Any) -> None:
        self._set_from_x(int(event.x))

    def _on_release(self, event: Any) -> None:
        self._set_from_x(int(event.x))
        if self._on_commit:
            _invoke_later(self, lambda v=self._value: self._on_commit(v))


class ScrollArea(tk.Frame):
    """纵向滚动容器：内容放在 `.inner` 中，自绘极简滚动指示条按需显示。"""

    def __init__(self, parent: tk.Misc, *, palette: dict[str, Any]) -> None:
        self.p = palette
        super().__init__(parent, bg=palette["bg"])
        self.canvas = tk.Canvas(self, bg=palette["bg"], highlightthickness=0, bd=0)
        self.vbar = tk.Canvas(self, width=px(12), bg=palette["bg"], highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=palette["bg"])
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self.vbar.bind("<ButtonPress-1>", self._on_bar_click)
        self.vbar.bind("<B1-Motion>", self._on_bar_click)
        self._bar_shown = False
        self._first = 0.0
        self._last = 1.0

    def _on_scroll(self, first: str, last: str) -> None:
        try:
            f, l = float(first), float(last)
        except Exception:
            f, l = 0.0, 1.0
        self._first, self._last = f, l
        if f <= 0.0 and l >= 1.0:
            if self._bar_shown:
                self.vbar.pack_forget()
                self._bar_shown = False
        else:
            if not self._bar_shown:
                self.vbar.pack(side="right", fill="y")
                self._bar_shown = True
            self._draw_bar()

    def _draw_bar(self) -> None:
        c = self.vbar
        c.delete("all")
        h = max(1, int(c.winfo_height()))
        w = max(8, int(c.winfo_width()))
        thumb = max(px(28), int((self._last - self._first) * h))
        y1 = int(self._first * h) + px(2)
        y2 = min(h - px(2), y1 + thumb - px(4))
        if y2 - y1 < px(24):
            y2 = min(h - px(2), y1 + px(24))
        tw = px(5)
        round_rect(c, (w - tw) / 2, y1, (w + tw) / 2, y2, tw / 2, fill=self.p["border"])

    def _on_bar_click(self, event: Any) -> None:
        h = max(1, int(self.vbar.winfo_height()))
        frac = max(0.0, min(1.0, float(event.y) / h))
        self.canvas.yview_moveto(max(0.0, min(1.0, frac - (self._last - self._first) / 2)))

    def _on_inner_configure(self, _e: Any) -> None:
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            if self._bar_shown:
                self._draw_bar()
        except Exception:
            pass

    def _on_canvas_configure(self, event: Any) -> None:
        try:
            self.canvas.itemconfigure(self._win, width=event.width)
            if self._bar_shown:
                self._draw_bar()
        except Exception:
            pass

    def _bind_wheel(self, _e: Any) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _e: Any) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event: Any) -> None:
        try:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    def clear(self) -> None:
        for ch in self.inner.winfo_children():
            ch.destroy()
        try:
            self.canvas.yview_moveto(0.0)
        except Exception:
            pass


def make_entry(
    parent: tk.Misc,
    *,
    palette: dict[str, Any],
    textvariable: tk.StringVar | None = None,
    width: int = 18,
    font_size: int = 10,
) -> tk.Entry:
    """统一样式的文本输入框。"""
    return tk.Entry(
        parent,
        textvariable=textvariable,
        width=width,
        bg=palette["input_bg"],
        fg=palette["ink"],
        insertbackground=palette["ink"],
        relief="flat",
        highlightthickness=1,
        highlightbackground=palette["border"],
        highlightcolor=palette["accent"],
        font=ui_font(font_size),
    )
