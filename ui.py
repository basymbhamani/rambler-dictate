"""Claude-style UI components for Rambler Dictate.

Includes:
- Win32 multi-monitor cursor/window geometry & DPI helpers
- Per-pixel antialiased FloatingPill rendered via 2x supersampled Pillow + UpdateLayeredWindow
- Claude Quick Write style Floating DraftCard (customtkinter + Win11 DWM)
- Claude-style SettingsWindow with interactive press-to-record hotkey capture
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import math
import os
import platform
import re
import time
import tkinter as tk
import webbrowser
from dataclasses import dataclass
from pathlib import Path

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from hotkeys import format_hotkey, key_badge_labels, parse_hotkey

# ---------------------------------------------------------------------------
# Anthropic / Claude Desktop Warm Dark Palette
# ---------------------------------------------------------------------------
THEME = {
    "bg_main": "#1F1E1D",
    "bg_sidebar": "#161514",
    "bg_card": "#262523",
    "bg_card_alt": "#2A2926",
    "bg_input": "#1B1A18",
    "bg_hover": "#33312E",
    "border": "#3B3935",
    "border_subtle": "#2F2D2A",
    "text_primary": "#FAF9F5",
    "text_secondary": "#9C9A92",
    "text_muted": "#6E6C66",
    "accent": "#D97757",
    "accent_hover": "#E58869",
    "accent_soft": "#34241E",
    "write_blue": "#60A5FA",
    "write_blue_hi": "#93C5FD",
    "write_blue_soft": "#1D2838",
    "success": "#34D399",
    "warning": "#FBBF24",
    "danger": "#F87171",
    "keycap_bg": "#1A1917",
    "keycap_border": "#4D4A44",
}

ctk.set_appearance_mode("dark")

# ---------------------------------------------------------------------------
# Win32 Multi-Monitor, DPI, DWM & UpdateLayeredWindow Bindings (64-bit safe)
# ---------------------------------------------------------------------------
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi
try:
    shcore = ctypes.windll.shcore
except Exception:
    shcore = None

MONITOR_DEFAULTTONEAREST = 2
MDT_EFFECTIVE_DPI = 0

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOACTIVATE = 0x0010
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040

AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
ULW_ALPHA = 0x02
DIB_RGB_COLORS = 0

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWCP_ROUND = 2


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


# Explicit 64-bit-safe argtypes & restypes
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
    ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

if shcore is not None:
    try:
        shcore.GetDpiForMonitor.argtypes = [
            wintypes.HMONITOR, ctypes.c_int,
            ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT),
        ]
        shcore.GetDpiForMonitor.restype = ctypes.c_long
    except Exception:
        pass


@dataclass
class MonitorInfo:
    left: int
    top: int
    right: int
    bottom: int
    work_left: int
    work_top: int
    work_right: int
    work_bottom: int
    dpi: int = 96

    @property
    def scale(self) -> float:
        return max(1.0, self.dpi / 96.0)

    @property
    def work_width(self) -> int:
        return max(1, self.work_right - self.work_left)

    @property
    def work_height(self) -> int:
        return max(1, self.work_bottom - self.work_top)


def _info_from_hmonitor(hmon) -> MonitorInfo:
    if not hmon:
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        return MonitorInfo(0, 0, w, h, 0, 0, w, h - 48, 96)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        return MonitorInfo(0, 0, w, h, 0, 0, w, h - 48, 96)
    dpi = 96
    if shcore is not None:
        dx = wintypes.UINT(96)
        dy = wintypes.UINT(96)
        try:
            if shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                dpi = int(dx.value) or 96
        except Exception:
            pass
    return MonitorInfo(
        left=int(mi.rcMonitor.left),
        top=int(mi.rcMonitor.top),
        right=int(mi.rcMonitor.right),
        bottom=int(mi.rcMonitor.bottom),
        work_left=int(mi.rcWork.left),
        work_top=int(mi.rcWork.top),
        work_right=int(mi.rcWork.right),
        work_bottom=int(mi.rcWork.bottom),
        dpi=dpi,
    )


def get_cursor_monitor_info() -> MonitorInfo:
    """Return geometry & DPI of the monitor currently holding the mouse cursor."""
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        return _info_from_hmonitor(hmon)
    return _info_from_hmonitor(None)


def get_window_monitor_info(hwnd: int) -> MonitorInfo:
    if hwnd:
        hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
        if hmon:
            return _info_from_hmonitor(hmon)
    return get_cursor_monitor_info()


def compute_pill_position(mon: MonitorInfo, phys_w: int, phys_h: int, bottom_margin_logical: int = 20) -> tuple[int, int]:
    """Bottom-center of the active monitor's work area (above taskbar)."""
    x = mon.work_left + (mon.work_width - phys_w) // 2
    y = mon.work_bottom - phys_h - int(round(bottom_margin_logical * mon.scale))
    x = max(mon.work_left + 8, min(x, mon.work_right - phys_w - 8))
    y = max(mon.work_top + 8, min(y, mon.work_bottom - phys_h - 8))
    return int(x), int(y)


def compute_card_position(mon: MonitorInfo, phys_w: int, phys_h: int, bottom_margin_logical: int = 58) -> tuple[int, int]:
    """Bottom-center position for the Floating Draft Card on the active monitor."""
    x = mon.work_left + (mon.work_width - phys_w) // 2
    y = mon.work_bottom - phys_h - int(round(bottom_margin_logical * mon.scale))
    x = max(mon.work_left + 12, min(x, mon.work_right - phys_w - 12))
    y = max(mon.work_top + 12, min(y, mon.work_bottom - phys_h - 12))
    return int(x), int(y)


def compute_centered_position(mon: MonitorInfo, phys_w: int, phys_h: int) -> tuple[int, int]:
    """Dead-center position on the active monitor's work area."""
    x = mon.work_left + (mon.work_width - phys_w) // 2
    y = mon.work_top + (mon.work_height - phys_h) // 2
    x = max(mon.work_left + 12, min(x, mon.work_right - phys_w - 12))
    y = max(mon.work_top + 12, min(y, mon.work_bottom - phys_h - 12))
    return int(x), int(y)


def _hex_to_colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_win11_dwm(
    win: tk.Misc,
    caption_hex: str | None = "#161514",
    border_hex: str | None = "#3B3935",
    round_corners: bool = True,
) -> None:
    """Apply native Windows 11 dark mode, rounded corners, border & titlebar color."""
    try:
        win.update_idletasks()
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        if not hwnd:
            return
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark), ctypes.sizeof(dark),
        )
        if round_corners:
            pref = ctypes.c_int(DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(pref), ctypes.sizeof(pref),
            )
        if border_hex:
            col = ctypes.c_int(_hex_to_colorref(border_hex))
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), DWMWA_BORDER_COLOR,
                ctypes.byref(col), ctypes.sizeof(col),
            )
        if caption_hex:
            col = ctypes.c_int(_hex_to_colorref(caption_hex))
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), DWMWA_CAPTION_COLOR,
                ctypes.byref(col), ctypes.sizeof(col),
            )
    except Exception:
        pass


def set_physical_geometry(win: tk.Toplevel, phys_w: int, phys_h: int, phys_x: int, phys_y: int) -> None:
    """Bypass CTk's coordinate scaling so exact physical multi-monitor coords never drift."""
    tk.Wm.wm_geometry(win, f"{int(phys_w)}x{int(phys_h)}+{int(phys_x)}+{int(phys_y)}")


# ---------------------------------------------------------------------------
# Font loader for Pillow pill rendering
# ---------------------------------------------------------------------------
_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _load_font(weight: str, px: int) -> ImageFont.FreeTypeFont:
    key = (weight, px)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = (
        ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"]
        if weight == "semibold"
        else ["segoeui.ttf", "arial.ttf"]
    )
    font = None
    for fname in candidates:
        p = fonts_dir / fname
        if p.exists():
            try:
                font = ImageFont.truetype(str(p), px)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _draw_sparkle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill: tuple) -> None:
    """Crisp 4-point Claude/Quick-Write sparkle glyph."""
    inner = r * 0.28
    pts = [
        (cx, cy - r),
        (cx + inner, cy - inner),
        (cx + r, cy),
        (cx + inner, cy + inner),
        (cx, cy + r),
        (cx - inner, cy + inner),
        (cx - r, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(pts, fill=fill)


def _draw_mic_glyph(draw: ImageDraw.ImageDraw, cx: float, cy: float, s: float, color: tuple) -> None:
    """Crisp vector microphone icon centered at (cx, cy)."""
    # Capsule head
    mw = 3.2 * s
    mh = 5.4 * s
    draw.rounded_rectangle(
        (cx - mw, cy - mh - 1.2 * s, cx + mw, cy + 1.8 * s),
        radius=mw,
        fill=color,
    )
    # Cradle arc
    aw = 5.6 * s
    draw.arc(
        (cx - aw, cy - 3.0 * s, cx + aw, cy + 4.4 * s),
        start=10, end=170, fill=color, width=max(2, int(round(1.5 * s))),
    )
    # Stem + base
    lw = max(2, int(round(1.5 * s)))
    draw.line((cx, cy + 4.2 * s, cx, cy + 7.0 * s), fill=color, width=lw)
    draw.line((cx - 3.2 * s, cy + 7.0 * s, cx + 3.2 * s, cy + 7.0 * s), fill=color, width=lw)


def _draw_checkmark(draw: ImageDraw.ImageDraw, cx: float, cy: float, s: float, color: tuple) -> None:
    lw = max(2, int(round(2.1 * s)))
    p1 = (cx - 4.2 * s, cy + 0.3 * s)
    p2 = (cx - 1.2 * s, cy + 3.4 * s)
    p3 = (cx + 4.6 * s, cy - 3.2 * s)
    draw.line([p1, p2, p3], fill=color, width=lw, joint="curve")


def render_pill_image(
    state: str,
    mode: str = "dictate",
    bars: list[float] | None = None,
    phase: float = 0.0,
    message: str = "",
    scale: float = 1.25,
) -> Image.Image:
    """Render a 2x-supersampled, per-pixel antialiased Claude-style floating pill (RGBA)."""
    SS = 2
    s = scale * SS

    font_sb = _load_font("semibold", int(round(13.0 * s)))
    font_reg = _load_font("regular", int(round(12.2 * s)))

    # Measure dynamic logical width per state
    tmp = ImageDraw.Draw(Image.new("RGBA", (8, 8)))

    def text_w(txt: str, fnt) -> float:
        box = tmp.textbbox((0, 0), txt, font=fnt)
        return float(box[2] - box[0])

    pill_h_log = 44.0
    if state == "listening":
        if mode == "write":
            pill_w_log = 246.0
        else:
            pill_w_log = 216.0
    elif state == "processing":
        lbl = "Drafting..." if mode == "write" else "Cleaning up..."
        pill_w_log = max(186.0, 68.0 + text_w(lbl, font_sb) / s + 22.0)
    elif state == "inserted":
        w1 = text_w("Inserted", font_sb) / s
        w2 = text_w("Ctrl+Z to undo", font_reg) / s
        pill_w_log = 46.0 + w1 + 22.0 + w2 + 20.0
        pill_h_log = 42.0
    elif state == "done":
        lbl = (message or "Done")[:34]
        pill_w_log = max(150.0, 46.0 + text_w(lbl, font_sb) / s + 22.0)
        pill_h_log = 42.0
    else:  # error
        lbl = (message or "Error")[:42]
        pill_w_log = max(170.0, 44.0 + text_w(lbl, font_sb) / s + 22.0)
        pill_h_log = 42.0

    # Extra transparent canvas margin for real soft elevation drop shadow
    pad_x = int(round(16 * s))
    pad_top = int(round(10 * s))
    pad_bot = int(round(20 * s))

    pill_w = int(round(pill_w_log * s))
    pill_h = int(round(pill_h_log * s))
    cw = pill_w + pad_x * 2
    ch = pill_h + pad_top + pad_bot

    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    # 1. Soft Gaussian drop shadow beneath pill
    shadow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sh_y = int(round(4.5 * s))
    x1, y1 = pad_x, pad_top
    x2, y2 = pad_x + pill_w, pad_top + pill_h
    radius = pill_h // 2
    sd.rounded_rectangle(
        (x1, y1 + sh_y, x2, y2 + sh_y),
        radius=radius,
        fill=(0, 0, 0, 145),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=6.5 * s))
    canvas.alpha_composite(shadow_layer)

    # 2. Pill body (Claude warm obsidian #1A1917 + subtle hairline border #3E3C37)
    body = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    bd.rounded_rectangle(
        (x1, y1, x2, y2),
        radius=radius,
        fill=(26, 25, 23, 248),
        outline=(64, 61, 56, 255),
        width=max(2, int(round(1.15 * s))),
    )
    # Subtle top-edge inner sheen for depth
    inset = max(2, int(round(1.5 * s)))
    bd.rounded_rectangle(
        (x1 + inset, y1 + inset, x2 - inset, y2 - inset),
        radius=max(1, radius - inset),
        outline=(255, 255, 255, 16),
        width=max(1, int(round(0.8 * s))),
    )
    canvas.alpha_composite(body)

    # 3. Foreground content
    fg = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(fg)
    cy = y1 + pill_h / 2.0

    if state == "listening":
        is_write = (mode == "write")
        accent_outer = (96, 165, 250) if is_write else (217, 119, 87)
        accent_inner = (165, 206, 255) if is_write else (244, 166, 134)

        # Subtle glowing icon badge on the left
        icon_cx = x1 + 24.0 * s
        pulse = 0.5 + 0.5 * math.sin(phase * 2.2)
        glow_r = (11.0 + 1.8 * pulse) * s
        glow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_layer)
        gd.ellipse(
            (icon_cx - glow_r, cy - glow_r, icon_cx + glow_r, cy + glow_r),
            fill=(*accent_outer, int(42 + 24 * pulse)),
        )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=3.5 * s))
        canvas.alpha_composite(glow_layer)

        # Icon circle backing
        cr = 11.5 * s
        d.ellipse(
            (icon_cx - cr, cy - cr, icon_cx + cr, cy + cr),
            fill=(*accent_outer, 34),
        )
        if is_write:
            _draw_sparkle(d, icon_cx, cy, 6.4 * s, (*accent_inner, 255))
            label = "Write for me"
        else:
            _draw_mic_glyph(d, icon_cx, cy, s * 0.92, (*accent_inner, 255))
            label = "Dictate"

        lbl_x = x1 + 43.0 * s
        d.text((lbl_x, cy), label, font=font_sb, fill=(250, 249, 245, 245), anchor="lm")

        # 9 smooth audio waveform bars on right half
        n_bars = 9
        vals = bars if (bars and len(bars) >= n_bars) else [0.25] * n_bars
        bar_w = max(2, int(round(2.9 * s)))
        bar_gap = 6.8 * s
        total_bw = (n_bars - 1) * bar_gap
        start_x = x2 - 20.0 * s - total_bw
        max_bh = 20.0 * s
        min_bh = 4.2 * s

        for i in range(n_bars):
            center_dist = abs(i - (n_bars - 1) / 2.0) / ((n_bars - 1) / 2.0)
            env = 1.0 - 0.35 * (center_dist ** 1.6)
            amp = max(0.08, min(1.0, vals[i])) * env
            bh = min_bh + amp * (max_bh - min_bh)
            bx = start_x + i * bar_gap
            col = _lerp_rgb(accent_inner, accent_outer, center_dist)
            d.rounded_rectangle(
                (bx - bar_w / 2.0, cy - bh / 2.0, bx + bar_w / 2.0, cy + bh / 2.0),
                radius=bar_w / 2.0,
                fill=(*col, 255),
            )

    elif state == "processing":
        is_write = (mode == "write")
        accent_outer = (96, 165, 250) if is_write else (217, 119, 87)
        accent_inner = (165, 206, 255) if is_write else (244, 166, 134)
        # 5 traveling wave bars on left
        bar_w = max(2, int(round(2.8 * s)))
        bar_gap = 6.2 * s
        start_x = x1 + 22.0 * s
        for i in range(5):
            w = 0.5 + 0.5 * math.sin(phase * 3.6 - i * 0.72)
            bh = (4.5 + w * 13.5) * s
            bx = start_x + i * bar_gap
            col = _lerp_rgb(accent_outer, accent_inner, w)
            d.rounded_rectangle(
                (bx - bar_w / 2.0, cy - bh / 2.0, bx + bar_w / 2.0, cy + bh / 2.0),
                radius=bar_w / 2.0,
                fill=(*col, 255),
            )
        lbl = "Drafting..." if is_write else "Cleaning up..."
        d.text((x1 + 64.0 * s, cy), lbl, font=font_sb, fill=(250, 249, 245, 240), anchor="lm")

    elif state == "inserted":
        # Claude Desktop signature confirmation toast:  ✓ Inserted  |  Ctrl+Z to undo
        icx = x1 + 22.0 * s
        cr = 10.5 * s
        d.ellipse((icx - cr, cy - cr, icx + cr, cy + cr), fill=(52, 211, 153, 38))
        _draw_checkmark(d, icx, cy, s * 0.85, (52, 211, 153, 255))

        tx = x1 + 40.0 * s
        d.text((tx, cy), "Inserted", font=font_sb, fill=(250, 249, 245, 250), anchor="lm")
        w1 = text_w("Inserted", font_sb)

        div_x = tx + w1 + 11.0 * s
        d.line((div_x, cy - 7.0 * s, div_x, cy + 7.0 * s), fill=(72, 69, 63, 255), width=max(1, int(round(1.0 * s))))

        d.text((div_x + 11.0 * s, cy), "Ctrl+Z to undo", font=font_reg, fill=(156, 154, 146, 255), anchor="lm")

    elif state == "done":
        icx = x1 + 22.0 * s
        cr = 10.5 * s
        d.ellipse((icx - cr, cy - cr, icx + cr, cy + cr), fill=(52, 211, 153, 38))
        _draw_checkmark(d, icx, cy, s * 0.85, (52, 211, 153, 255))
        lbl = (message or "Done")[:34]
        d.text((x1 + 40.0 * s, cy), lbl, font=font_sb, fill=(250, 249, 245, 248), anchor="lm")

    else:  # error
        icx = x1 + 22.0 * s
        cr = 9.5 * s
        d.ellipse((icx - cr, cy - cr, icx + cr, cy + cr), fill=(251, 191, 36, 40))
        dr = 3.8 * s
        d.ellipse((icx - dr, cy - dr, icx + dr, cy + dr), fill=(251, 191, 36, 255))
        lbl = (message or "Error")[:42]
        d.text((x1 + 39.0 * s, cy), lbl, font=font_sb, fill=(254, 243, 199, 245), anchor="lm")

    canvas.alpha_composite(fg)

    # Downsample 2x -> 1x with Lanczos for silky-smooth per-pixel antialiasing
    final_w = max(1, cw // SS)
    final_h = max(1, ch // SS)
    return canvas.resize((final_w, final_h), Image.Resampling.LANCZOS)


class FloatingPill:
    """Zero-focus-steal per-pixel layered Win32 pill that follows the active cursor monitor."""

    _CLASS_NAME = "RamblerClaudePillWindow"
    _CLASS_REGISTERED = False
    _WNDPROC_REF = None

    def __init__(self, root: tk.Misc):
        self.root = root
        self.state = "hidden"
        self.mode = "dictate"
        self.message = ""
        self.level = 0.0
        self.bar_levels = [0.12] * 9
        self.phase = 0.0
        self.last_tick = time.monotonic()
        self.alpha = 0.0
        self.target_alpha = 0.0
        self.hide_after_id = None
        self.active_monitor: MonitorInfo = get_cursor_monitor_info()
        self._visible = False
        self._hwnd = self._create_layered_hwnd()

    def _create_layered_hwnd(self) -> int:
        hinst = kernel32.GetModuleHandleW(None)
        if not FloatingPill._CLASS_REGISTERED:
            @WNDPROC
            def _wndproc(hwnd, msg, wparam, lparam):
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            FloatingPill._WNDPROC_REF = _wndproc
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = _wndproc
            wc.hInstance = hinst
            wc.lpszClassName = self._CLASS_NAME
            user32.RegisterClassExW(ctypes.byref(wc))
            FloatingPill._CLASS_REGISTERED = True

        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        hwnd = user32.CreateWindowExW(
            ex_style, self._CLASS_NAME, "", WS_POPUP,
            0, 0, 10, 10, None, None, hinst, None,
        )
        return int(hwnd or 0)

    def _push_rgba_to_window(self, img: Image.Image, alpha_mult: float) -> None:
        if not self._hwnd:
            return
        w, h = img.size
        x, y = compute_pill_position(self.active_monitor, w, h, bottom_margin_logical=16)

        arr = np.asarray(img, dtype=np.uint8)
        a16 = arr[:, :, 3].astype(np.uint16)
        bgra = np.empty_like(arr)
        bgra[:, :, 0] = (arr[:, :, 2].astype(np.uint16) * a16 // 255).astype(np.uint8)
        bgra[:, :, 1] = (arr[:, :, 1].astype(np.uint16) * a16 // 255).astype(np.uint8)
        bgra[:, :, 2] = (arr[:, :, 0].astype(np.uint16) * a16 // 255).astype(np.uint8)
        bgra[:, :, 3] = arr[:, :, 3]
        raw_bytes = np.ascontiguousarray(bgra).tobytes()

        hdc_screen = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0

        bits_ptr = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(
            hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0
        )
        if not hbmp or not bits_ptr.value:
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(None, hdc_screen)
            return

        old_bmp = gdi32.SelectObject(hdc_mem, hbmp)
        ctypes.memmove(bits_ptr.value, raw_bytes, len(raw_bytes))

        pt_dst = wintypes.POINT(x, y)
        pt_src = wintypes.POINT(0, 0)
        sz = SIZE(w, h)
        const_alpha = max(0, min(255, int(round(alpha_mult * 255))))
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, const_alpha, AC_SRC_ALPHA)

        user32.UpdateLayeredWindow(
            wintypes.HWND(self._hwnd),
            hdc_screen,
            ctypes.byref(pt_dst),
            ctypes.byref(sz),
            hdc_mem,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )

        gdi32.SelectObject(hdc_mem, old_bmp)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)

        if not self._visible:
            user32.ShowWindow(wintypes.HWND(self._hwnd), SW_SHOWNOACTIVATE)
            user32.SetWindowPos(
                wintypes.HWND(self._hwnd), HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
            self._visible = True

    def _render_now(self) -> None:
        if self.state == "hidden" and self.alpha <= 0.02:
            if self._visible and self._hwnd:
                user32.ShowWindow(wintypes.HWND(self._hwnd), SW_HIDE)
                self._visible = False
            return
        img = render_pill_image(
            state=self.state if self.state != "hidden" else "done",
            mode=self.mode,
            bars=self.bar_levels,
            phase=self.phase,
            message=self.message,
            scale=self.active_monitor.scale,
        )
        self._push_rgba_to_window(img, self.alpha)

    def _cancel_hide(self) -> None:
        if self.hide_after_id is not None:
            try:
                self.root.after_cancel(self.hide_after_id)
            except Exception:
                pass
            self.hide_after_id = None

    def show_listening(self, mode: str = "dictate", monitor: MonitorInfo | None = None) -> None:
        self._cancel_hide()
        self.active_monitor = monitor or get_cursor_monitor_info()
        self.mode = mode
        self.state = "listening"
        self.level = 0.16
        self.bar_levels = [0.16] * 9
        self.target_alpha = 1.0
        self.alpha = max(self.alpha, 0.25)
        self.last_tick = time.monotonic()
        self._render_now()

    def update_level(self, rms: float) -> None:
        if self.state == "listening":
            target = min(1.0, rms * 15.0)
            self.level = 0.45 * self.level + 0.55 * target

    def show_processing(self, mode: str = "dictate", monitor: MonitorInfo | None = None) -> None:
        self._cancel_hide()
        if monitor is not None:
            self.active_monitor = monitor
        elif not self._visible:
            self.active_monitor = get_cursor_monitor_info()
        self.mode = mode
        self.state = "processing"
        self.target_alpha = 1.0
        self.alpha = max(self.alpha, 0.45)
        self.last_tick = time.monotonic()
        self._render_now()

    def show_inserted(self, duration_ms: int = 1900, monitor: MonitorInfo | None = None) -> None:
        self._cancel_hide()
        self.active_monitor = monitor or get_cursor_monitor_info()
        self.state = "inserted"
        self.message = "Inserted"
        self.target_alpha = 1.0
        self.alpha = max(self.alpha, 0.35)
        self.last_tick = time.monotonic()
        self._render_now()
        self.hide_after_id = self.root.after(duration_ms, self.fade_out)

    def show_done(self, msg: str, duration_ms: int = 1400, monitor: MonitorInfo | None = None) -> None:
        self._cancel_hide()
        self.active_monitor = monitor or get_cursor_monitor_info()
        self.state = "done"
        self.message = msg
        self.target_alpha = 1.0
        self.alpha = max(self.alpha, 0.35)
        self.last_tick = time.monotonic()
        self._render_now()
        self.hide_after_id = self.root.after(duration_ms, self.fade_out)

    def show_error(self, msg: str, duration_ms: int = 3200, monitor: MonitorInfo | None = None) -> None:
        self._cancel_hide()
        self.active_monitor = monitor or get_cursor_monitor_info()
        self.state = "error"
        self.message = msg
        self.target_alpha = 1.0
        self.alpha = max(self.alpha, 0.35)
        self.last_tick = time.monotonic()
        self._render_now()
        self.hide_after_id = self.root.after(duration_ms, self.fade_out)

    def fade_out(self) -> None:
        self._cancel_hide()
        self.target_alpha = 0.0

    def hide(self) -> None:
        self._cancel_hide()
        self.state = "hidden"
        self.alpha = 0.0
        self.target_alpha = 0.0
        if self._visible and self._hwnd:
            user32.ShowWindow(wintypes.HWND(self._hwnd), SW_HIDE)
            self._visible = False

    def tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.005, now - self.last_tick))
        self.last_tick = now

        needs_render = False
        if self.alpha != self.target_alpha:
            speed = 8.5 if self.target_alpha > self.alpha else 6.0
            step = speed * dt
            if self.alpha < self.target_alpha:
                self.alpha = min(self.target_alpha, self.alpha + step)
            else:
                self.alpha = max(self.target_alpha, self.alpha - step)
            needs_render = True
            if self.alpha <= 0.02 and self.target_alpha == 0.0:
                self.hide()
                return

        if self.state == "listening":
            self.phase += dt * 5.2
            # Natural spring-eased organic multi-bar response
            for i in range(9):
                harmonic = (
                    0.55
                    + 0.28 * math.sin(self.phase * 1.45 + i * 0.85)
                    + 0.17 * math.cos(self.phase * 2.35 - i * 1.25)
                )
                target_b = max(0.10, min(1.0, (0.14 + self.level * 1.15) * harmonic))
                self.bar_levels[i] += (target_b - self.bar_levels[i]) * min(1.0, dt * 18.0)
            # Decay RMS slightly when quiet so bars relax smoothly
            self.level = max(0.05, self.level * (1.0 - dt * 2.4))
            needs_render = True
        elif self.state == "processing":
            self.phase += dt * 4.5
            needs_render = True

        if needs_render:
            self._render_now()

    def destroy(self) -> None:
        self._cancel_hide()
        if self._hwnd:
            try:
                user32.DestroyWindow(wintypes.HWND(self._hwnd))
            except Exception:
                pass
            self._hwnd = 0


# ---------------------------------------------------------------------------
# Claude Quick Write Floating Draft Card
# ---------------------------------------------------------------------------
def _clean_app_name(win_title: str) -> str:
    if not win_title:
        return "Quick Write"
    parts = [p.strip() for p in re.split(r"\s[-—–|]\s", win_title) if p.strip()]
    name = parts[-1] if parts else win_title.strip()
    return name[:28]


class DraftCard:
    """Claude Desktop Quick Write style floating draft card positioned on the active monitor."""

    def __init__(
        self,
        root: ctk.CTk,
        draft_text: str,
        win_title: str,
        elapsed: float,
        target_hwnd: int,
        restore_clipboard: bool,
        monitor: MonitorInfo,
        on_insert,
        on_copy,
        on_regenerate=None,
    ):
        self.root = root
        self.target_hwnd = target_hwnd
        self.restore_clipboard = restore_clipboard
        self.monitor = monitor or get_cursor_monitor_info()
        self.on_insert = on_insert
        self.on_copy = on_copy
        self.on_regenerate = on_regenerate
        self._closed = False
        self._drag_offset = (0, 0)

        self.win = ctk.CTkToplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(fg_color=THEME["bg_main"])

        # Outer border frame (provides crisp 1px warm outline even on borderless toplevel)
        outer = ctk.CTkFrame(
            self.win,
            fg_color=THEME["bg_main"],
            border_color=THEME["border"],
            border_width=1,
            corner_radius=14,
        )
        outer.pack(fill="both", expand=True)

        # 1. Header row (packed TOP, draggable)
        hdr = ctk.CTkFrame(outer, fg_color="transparent")
        hdr.pack(side="top", fill="x", padx=14, pady=(12, 8))

        chip = ctk.CTkFrame(
            hdr,
            fg_color=THEME["bg_card_alt"],
            border_color=THEME["border"],
            border_width=1,
            corner_radius=12,
        )
        chip.pack(side="left")

        ctk.CTkLabel(
            chip,
            text="✦",
            text_color=THEME["write_blue"],
            font=("Segoe UI Semibold", 12),
        ).pack(side="left", padx=(10, 5), pady=3)

        app_name = _clean_app_name(win_title)
        ctk.CTkLabel(
            chip,
            text=app_name,
            text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 12),
        ).pack(side="left", padx=(0, 10), pady=3)

        close_btn = ctk.CTkButton(
            hdr,
            text="✕",
            width=28,
            height=28,
            corner_radius=8,
            fg_color="transparent",
            hover_color=THEME["bg_hover"],
            text_color=THEME["text_secondary"],
            font=("Segoe UI", 12),
            command=self.close,
        )
        close_btn.pack(side="right")

        self.meta_lbl = ctk.CTkLabel(
            hdr,
            text=f"{elapsed:.1f}s",
            text_color=THEME["text_muted"],
            font=("Segoe UI", 11),
        )
        self.meta_lbl.pack(side="right", padx=(0, 8))

        # Allow dragging the card from the header
        for w in (hdr, chip, self.meta_lbl):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)

        # 2. Footer action bar (packed BOTTOM FIRST so buttons NEVER clip at any DPI!)
        footer_wrap = ctk.CTkFrame(outer, fg_color="transparent")
        footer_wrap.pack(side="bottom", fill="x", padx=14, pady=(0, 12))

        ctk.CTkFrame(footer_wrap, fg_color=THEME["border_subtle"], height=1).pack(
            side="top", fill="x", pady=(6, 10)
        )

        btns = ctk.CTkFrame(footer_wrap, fg_color="transparent")
        btns.pack(side="top", fill="x")

        self.copy_btn = ctk.CTkButton(
            btns,
            text="Copy",
            width=72,
            height=34,
            corner_radius=9,
            fg_color=THEME["bg_card_alt"],
            hover_color=THEME["bg_hover"],
            border_color=THEME["border"],
            border_width=1,
            text_color=THEME["text_primary"],
            font=("Segoe UI", 12),
            command=self.copy_only,
        )
        self.copy_btn.pack(side="left")

        if on_regenerate is not None:
            self.regen_btn = ctk.CTkButton(
                btns,
                text="↻  Regenerate",
                width=112,
                height=34,
                corner_radius=9,
                fg_color=THEME["bg_card_alt"],
                hover_color=THEME["bg_hover"],
                border_color=THEME["border"],
                border_width=1,
                text_color=THEME["text_primary"],
                font=("Segoe UI", 12),
                command=self._handle_regenerate,
            )
            self.regen_btn.pack(side="left", padx=(8, 0))
        else:
            self.regen_btn = None

        self.insert_btn = ctk.CTkButton(
            btns,
            text="Insert  ↵",
            width=108,
            height=34,
            corner_radius=9,
            fg_color=THEME["accent"],
            hover_color=THEME["accent_hover"],
            text_color="#FAF9F5",
            font=("Segoe UI Semibold", 12.5),
            command=self.insert_draft,
        )
        self.insert_btn.pack(side="right")

        ctk.CTkLabel(
            btns,
            text="Ctrl+Enter  •  Esc",
            text_color=THEME["text_muted"],
            font=("Segoe UI", 11),
        ).pack(side="right", padx=(0, 12))

        # 3. Editable draft text area fills remaining middle space cleanly
        self.text_box = ctk.CTkTextbox(
            outer,
            fg_color=THEME["bg_card"],
            border_color=THEME["border_subtle"],
            border_width=1,
            corner_radius=10,
            text_color=THEME["text_primary"],
            font=("Segoe UI", 13.5),
            wrap="word",
            activate_scrollbars=True,
        )
        self.text_box.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 4))
        self.text_box.insert("1.0", draft_text)

        # Size & position accurately in physical pixels on the target monitor
        scale = self.monitor.scale
        phys_w = int(round(560 * scale))
        phys_h = int(round(268 * scale))
        px, py = compute_card_position(self.monitor, phys_w, phys_h, bottom_margin_logical=54)
        set_physical_geometry(self.win, phys_w, phys_h, px, py)
        apply_win11_dwm(self.win, caption_hex=None, border_hex=THEME["border"], round_corners=True)

        self.win.lift()
        self.win.focus_force()
        self.text_box.focus_set()
        try:
            self.text_box._textbox.focus_set()
        except Exception:
            pass

        def _on_escape(_e=None):
            self.close()
            return "break"

        def _on_ctrl_enter(_e=None):
            self.insert_draft()
            return "break"

        self.win.bind("<Escape>", _on_escape)
        self.win.bind("<Control-Return>", _on_ctrl_enter)
        self.text_box.bind("<Escape>", _on_escape)
        self.text_box.bind("<Control-Return>", _on_ctrl_enter)
        try:
            self.text_box._textbox.bind("<Escape>", _on_escape)
            self.text_box._textbox.bind("<Control-Return>", _on_ctrl_enter)
        except Exception:
            pass

    def _start_drag(self, event) -> None:
        self._drag_offset = (event.x_root - self.win.winfo_x(), event.y_root - self.win.winfo_y())

    def _do_drag(self, event) -> None:
        nx = event.x_root - self._drag_offset[0]
        ny = event.y_root - self._drag_offset[1]
        tk.Wm.wm_geometry(self.win, f"+{nx}+{ny}")

    def _get_text(self) -> str:
        return self.text_box.get("1.0", "end-1c").strip()

    def _handle_regenerate(self) -> None:
        if not self.on_regenerate:
            return
        if self.regen_btn:
            self.regen_btn.configure(state="disabled", text="Drafting...")
        self.insert_btn.configure(state="disabled")
        self.meta_lbl.configure(text="regenerating...")
        self.on_regenerate(self)

    def update_draft(self, new_text: str, elapsed: float) -> None:
        if self._closed:
            return
        try:
            self.text_box.delete("1.0", "end")
            self.text_box.insert("1.0", new_text)
            self.meta_lbl.configure(text=f"{elapsed:.1f}s")
            if self.regen_btn:
                self.regen_btn.configure(state="normal", text="↻  Regenerate")
            self.insert_btn.configure(state="normal")
            self.text_box.focus_set()
        except Exception:
            pass

    def finish_regenerate_error(self, msg: str) -> None:
        if self._closed:
            return
        try:
            self.meta_lbl.configure(text=msg[:24])
            if self.regen_btn:
                self.regen_btn.configure(state="normal", text="↻  Regenerate")
            self.insert_btn.configure(state="normal")
        except Exception:
            pass

    def insert_draft(self) -> None:
        txt = self._get_text()
        self.close()
        if txt:
            self.on_insert(txt, self.target_hwnd, self.restore_clipboard, self.monitor)

    def copy_only(self) -> None:
        txt = self._get_text()
        self.close()
        if txt:
            self.on_copy(txt, self.monitor)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.win.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Claude-Style Settings Window (Sidebar + Interactive Hotkey Recorder)
# ---------------------------------------------------------------------------
class SettingsWindow:
    """Modern Claude-style Settings window with interactive press-to-record hotkeys."""

    TABS = [
        ("quick_write", "✦  Quick Write"),
        ("dictionary", "Aa  Dictionary"),
        ("models", "⚙  Models & Audio"),
        ("history", "◷  History"),
    ]

    def __init__(
        self,
        root: ctk.CTk,
        app,
        initial_tab: str = "quick_write",
        icon_path: Path | None = None,
    ):
        self.root = root
        self.app = app
        self.current_tab = initial_tab
        self.monitor = get_cursor_monitor_info()
        self._closed = False
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._nav_bars: dict[str, ctk.CTkFrame] = {}
        self._tab_frames: dict[str, ctk.CTkFrame] = {}

        # Hotkey card widget refs
        self._hk_badge_frames: dict[str, ctk.CTkFrame] = {}
        self._hk_record_btns: dict[str, ctk.CTkButton] = {}
        self._hk_status_lbl: ctk.CTkLabel | None = None
        self._recording_target: str | None = None

        # Other dynamic refs
        self._dict_chips_frame: ctk.CTkScrollableFrame | None = None
        self._dict_count_lbl: ctk.CTkLabel | None = None
        self._dict_entry: ctk.CTkEntry | None = None
        self._history_list_frame: ctk.CTkScrollableFrame | None = None
        self._sidebar_status_dot: ctk.CTkLabel | None = None
        self._sidebar_status_lbl: ctk.CTkLabel | None = None
        self._sidebar_model_lbl: ctk.CTkLabel | None = None
        self._api_status_lbl: ctk.CTkLabel | None = None

        self.win = ctk.CTkToplevel(root)
        self.win.title("Rambler Dictate — Settings")
        self.win.configure(fg_color=THEME["bg_main"])
        self.win.resizable(False, False)
        if icon_path and icon_path.exists():
            try:
                self.win.iconbitmap(str(icon_path))
            except Exception:
                pass
        self.win.protocol("WM_DELETE_WINDOW", self.close)

        # Layout: Left sidebar + Right content pane
        self.sidebar = ctk.CTkFrame(
            self.win, width=204, fg_color=THEME["bg_sidebar"], corner_radius=0
        )
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        # Vertical hairline divider
        ctk.CTkFrame(self.win, width=1, fg_color=THEME["border_subtle"], corner_radius=0).pack(
            side="left", fill="y"
        )

        self.content = ctk.CTkFrame(self.win, fg_color=THEME["bg_main"], corner_radius=0)
        self.content.pack(side="right", fill="both", expand=True)

        self._build_sidebar()
        self._build_quick_write_tab()
        self._build_dictionary_tab()
        self._build_models_tab()
        self._build_history_tab()

        # Center on active monitor in exact physical pixels
        scale = self.monitor.scale
        phys_w = int(round(800 * scale))
        phys_h = int(round(650 * scale))
        px, py = compute_centered_position(self.monitor, phys_w, phys_h)
        set_physical_geometry(self.win, phys_w, phys_h, px, py)
        apply_win11_dwm(self.win, caption_hex=THEME["bg_sidebar"], border_hex=THEME["border"], round_corners=True)

        self.select_tab(initial_tab)
        self.win.lift()
        self.win.focus_force()

    def _build_sidebar(self) -> None:
        # Brand header
        brand = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(20, 18))

        badge = ctk.CTkFrame(brand, width=34, height=34, fg_color=THEME["accent"], corner_radius=10)
        badge.pack(side="left")
        badge.pack_propagate(False)
        ctk.CTkLabel(
            badge, text="✦", text_color="#FAF9F5", font=("Segoe UI Semibold", 17)
        ).place(relx=0.5, rely=0.46, anchor="center")

        btxt = ctk.CTkFrame(brand, fg_color="transparent")
        btxt.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(
            btxt, text="Rambler", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 15), anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            btxt, text="Quick Write", text_color=THEME["text_secondary"],
            font=("Segoe UI", 11), anchor="w",
        ).pack(anchor="w")

        # Navigation buttons
        nav_wrap = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        nav_wrap.pack(fill="x", padx=10, pady=(4, 0))

        for tab_id, label in self.TABS:
            row = ctk.CTkFrame(nav_wrap, fg_color="transparent", height=38)
            row.pack(fill="x", pady=2)
            row.pack_propagate(False)

            bar = ctk.CTkFrame(row, width=3, height=20, fg_color="transparent", corner_radius=2)
            bar.pack(side="left", padx=(2, 4))

            btn = ctk.CTkButton(
                row,
                text=label,
                anchor="w",
                height=36,
                corner_radius=9,
                fg_color="transparent",
                hover_color=THEME["bg_card"],
                text_color=THEME["text_secondary"],
                font=("Segoe UI", 13),
                command=lambda tid=tab_id: self.select_tab(tid),
            )
            btn.pack(side="left", fill="both", expand=True)
            self._nav_buttons[tab_id] = btn
            self._nav_bars[tab_id] = bar

        # Bottom connection status card
        status_card = ctk.CTkFrame(
            self.sidebar,
            fg_color=THEME["bg_card"],
            border_color=THEME["border_subtle"],
            border_width=1,
            corner_radius=10,
        )
        status_card.pack(side="bottom", fill="x", padx=12, pady=14)

        top_st = ctk.CTkFrame(status_card, fg_color="transparent")
        top_st.pack(fill="x", padx=10, pady=(8, 2))
        self._sidebar_status_dot = ctk.CTkLabel(
            top_st, text="●", font=("Segoe UI", 10), text_color=THEME["success"]
        )
        self._sidebar_status_dot.pack(side="left")
        self._sidebar_status_lbl = ctk.CTkLabel(
            top_st, text="Connected", font=("Segoe UI Semibold", 11.5),
            text_color=THEME["text_primary"],
        )
        self._sidebar_status_lbl.pack(side="left", padx=(6, 0))

        self._sidebar_model_lbl = ctk.CTkLabel(
            status_card,
            text="",
            font=("Segoe UI", 10.5),
            text_color=THEME["text_secondary"],
            anchor="w",
        )
        self._sidebar_model_lbl.pack(fill="x", padx=10, pady=(0, 8))
        self.refresh_sidebar_status()

    def refresh_sidebar_status(self) -> None:
        if self._closed or not self._sidebar_status_lbl:
            return
        key_ok = bool(self.app.has_api_key())
        self._sidebar_status_dot.configure(
            text_color=THEME["success"] if key_ok else THEME["warning"]
        )
        self._sidebar_status_lbl.configure(
            text="Gemini Ready" if key_ok else "API Key Needed"
        )
        model_short = self.app.cfg.get("model", "gemini-3.1-flash-lite").replace("gemini-", "")
        raw_arch = platform.machine().upper()
        arch_tag = "ARM64" if "ARM64" in raw_arch else ("x64" if raw_arch in ("AMD64", "X86_64") else raw_arch)
        self._sidebar_model_lbl.configure(text=f"{model_short}  •  {arch_tag}")

    def select_tab(self, tab_id: str) -> None:
        if tab_id not in self._tab_frames:
            tab_id = "quick_write"
        # Cancel active hotkey recording if leaving Quick Write tab
        if self._recording_target and tab_id != "quick_write":
            self.app.cancel_hotkey_recording()
        self.current_tab = tab_id
        for tid, frame in self._tab_frames.items():
            if tid == tab_id:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for tid, btn in self._nav_buttons.items():
            if tid == tab_id:
                btn.configure(
                    fg_color=THEME["bg_card_alt"],
                    text_color=THEME["text_primary"],
                    font=("Segoe UI Semibold", 13),
                )
                self._nav_bars[tid].configure(fg_color=THEME["accent"])
            else:
                btn.configure(
                    fg_color="transparent",
                    text_color=THEME["text_secondary"],
                    font=("Segoe UI", 13),
                )
                self._nav_bars[tid].configure(fg_color="transparent")
        if tab_id == "dictionary":
            self._refresh_dictionary_chips()
        elif tab_id == "history":
            self._refresh_history_list()
        elif tab_id == "quick_write":
            self._refresh_hotkey_badges()

    # ------------------------------------------------------------------
    # Tab 1: Quick Write (Hotkeys + Recorder + Behavior Switches)
    # ------------------------------------------------------------------
    def _build_quick_write_tab(self) -> None:
        tab = ctk.CTkScrollableFrame(
            self.content,
            fg_color=THEME["bg_main"],
            scrollbar_button_color=THEME["bg_hover"],
            scrollbar_button_hover_color=THEME["border"],
        )
        self._tab_frames["quick_write"] = tab

        ctk.CTkLabel(
            tab, text="Quick Write", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 20), anchor="w",
        ).pack(fill="x", padx=24, pady=(18, 2))
        ctk.CTkLabel(
            tab,
            text="Hold a hotkey anywhere to dictate or draft context-aware replies. Follows your active monitor.",
            text_color=THEME["text_secondary"],
            font=("Segoe UI", 12), anchor="w",
        ).pack(fill="x", padx=24, pady=(0, 14))

        # Hotkey 1 Card — Dictate
        self._build_hotkey_card(
            parent=tab,
            target="hotkey",
            title="Dictate",
            badge_color=THEME["accent"],
            description="Hold to speak — cleans fillers & self-corrections, auto-pastes at cursor.",
            default_keys=["ctrl_r"],
        )

        # Hotkey 2 Card — Write for me
        self._build_hotkey_card(
            parent=tab,
            target="write_hotkey",
            title="Write for me",
            badge_color=THEME["write_blue"],
            description="Sees your active app and drafts natural messages, replies, or emails.",
            default_keys=["shift_r"],
        )

        self._hk_status_lbl = ctk.CTkLabel(
            tab,
            text="Tip: Click Record Hotkey and press any single key or combo (Left & Right Shift/Ctrl/Alt are distinct).",
            text_color=THEME["text_muted"],
            font=("Segoe UI", 11.5),
            anchor="w",
        )
        self._hk_status_lbl.pack(fill="x", padx=24, pady=(2, 14))

        # Behavior Card
        beh_card = ctk.CTkFrame(
            tab,
            fg_color=THEME["bg_card"],
            border_color=THEME["border_subtle"],
            border_width=1,
            corner_radius=12,
        )
        beh_card.pack(fill="x", padx=24, pady=(0, 16))

        ctk.CTkLabel(
            beh_card, text="Behavior", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 13.5), anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 6))

        self._add_switch_row(
            beh_card,
            "Show Floating Draft Card",
            "Review, edit, or regenerate Write-for-Me drafts before inserting",
            initial=bool(self.app.cfg.get("write_preview_card", True)),
            on_toggle=lambda v: self.app.update_setting("write_preview_card", v),
        )
        self._add_switch_row(
            beh_card,
            "Include Active Window Screenshot",
            "Share a quick snapshot of your active window so replies match context",
            initial=bool(self.app.cfg.get("write_include_screen", True)),
            on_toggle=lambda v: self.app.update_setting("write_include_screen", v),
        )
        self._add_switch_row(
            beh_card,
            "Restore Clipboard After Paste",
            "Keep your previous clipboard text intact after dictating",
            initial=bool(self.app.cfg.get("restore_clipboard", True)),
            on_toggle=lambda v: self.app.update_setting("restore_clipboard", v),
        )
        self._add_switch_row(
            beh_card,
            "Launch on Windows Startup",
            "Start silently in the system tray when you sign in to Windows",
            initial=self.app.is_startup_enabled(),
            on_toggle=lambda v: self.app.set_startup_enabled(v),
            is_last=True,
        )

    def _build_hotkey_card(
        self,
        parent,
        target: str,
        title: str,
        badge_color: str,
        description: str,
        default_keys: list[str],
    ) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=THEME["bg_card"],
            border_color=THEME["border_subtle"],
            border_width=1,
            corner_radius=12,
        )
        card.pack(fill="x", padx=24, pady=(0, 10))

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 4))

        dot = ctk.CTkFrame(top, width=8, height=8, fg_color=badge_color, corner_radius=4)
        dot.pack(side="left", padx=(0, 8))

        ctk.CTkLabel(
            top, text=title, text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 14),
        ).pack(side="left")

        reset_btn = ctk.CTkButton(
            top,
            text="Reset",
            width=54,
            height=26,
            corner_radius=7,
            fg_color="transparent",
            hover_color=THEME["bg_hover"],
            text_color=THEME["text_muted"],
            font=("Segoe UI", 11.5),
            command=lambda t=target, dk=default_keys: self._reset_hotkey(t, dk),
        )
        reset_btn.pack(side="right")

        ctk.CTkLabel(
            card, text=description, text_color=THEME["text_secondary"],
            font=("Segoe UI", 12), anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 10))

        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", padx=16, pady=(0, 12))

        badge_wrap = ctk.CTkFrame(bottom, fg_color="transparent")
        badge_wrap.pack(side="left", fill="x", expand=True)
        self._hk_badge_frames[target] = badge_wrap

        rec_btn = ctk.CTkButton(
            bottom,
            text="Record Hotkey",
            width=142,
            height=34,
            corner_radius=9,
            fg_color=THEME["bg_card_alt"],
            hover_color=THEME["bg_hover"],
            border_color=THEME["border"],
            border_width=1,
            text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 12),
            command=lambda t=target: self._toggle_record_hotkey(t),
        )
        rec_btn.pack(side="right")
        self._hk_record_btns[target] = rec_btn

    def _add_switch_row(
        self, parent, title: str, subtitle: str, initial: bool, on_toggle, is_last: bool = False
    ) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(6, 12 if is_last else 6))

        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=(0, 12))
        ctk.CTkLabel(
            left, text=title, text_color=THEME["text_primary"],
            font=("Segoe UI", 13), anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            left, text=subtitle, text_color=THEME["text_secondary"],
            font=("Segoe UI", 11.5), anchor="w",
        ).pack(anchor="w")

        var = ctk.BooleanVar(value=initial)
        sw = ctk.CTkSwitch(
            row,
            text="",
            variable=var,
            width=44,
            progress_color=THEME["accent"],
            button_color="#FAF9F5",
            button_hover_color="#FFFFFF",
            fg_color=THEME["bg_hover"],
            command=lambda: on_toggle(bool(var.get())),
        )
        sw.pack(side="right")

        if not is_last:
            ctk.CTkFrame(parent, fg_color=THEME["border_subtle"], height=1).pack(fill="x", padx=16)

    def _render_keycaps(self, target: str, keys: list[str], highlight: bool = False) -> None:
        wrap = self._hk_badge_frames.get(target)
        if not wrap:
            return
        for child in wrap.winfo_children():
            child.destroy()

        labels = key_badge_labels(keys)
        border_col = THEME["accent"] if highlight else THEME["keycap_border"]
        for idx, lbl in enumerate(labels):
            if idx > 0:
                ctk.CTkLabel(
                    wrap, text="+", text_color=THEME["text_muted"],
                    font=("Segoe UI Semibold", 12),
                ).pack(side="left", padx=6)
            cap = ctk.CTkFrame(
                wrap,
                fg_color=THEME["keycap_bg"],
                border_color=border_col,
                border_width=1,
                corner_radius=7,
            )
            cap.pack(side="left")
            ctk.CTkLabel(
                cap,
                text=lbl,
                text_color=THEME["text_primary"],
                font=("Segoe UI Semibold", 12),
            ).pack(padx=11, pady=5)

    def _refresh_hotkey_badges(self) -> None:
        if self._closed:
            return
        hk = parse_hotkey(self.app.cfg.get("hotkey"), ["ctrl_r"])
        whk = parse_hotkey(self.app.cfg.get("write_hotkey"), ["shift_r"])
        self._render_keycaps("hotkey", hk)
        self._render_keycaps("write_hotkey", whk)

    def _reset_hotkey(self, target: str, default_keys: list[str]) -> None:
        if self._recording_target:
            self.app.cancel_hotkey_recording()
        self.app.set_hotkey_binding(target, default_keys)
        self._refresh_hotkey_badges()
        if self._hk_status_lbl:
            self._hk_status_lbl.configure(
                text=f"Reset to {format_hotkey(default_keys)}.",
                text_color=THEME["success"],
            )

    def _toggle_record_hotkey(self, target: str) -> None:
        if self._recording_target == target:
            self.app.cancel_hotkey_recording()
            return
        if self._recording_target is not None:
            self.app.cancel_hotkey_recording()

        self._recording_target = target
        btn = self._hk_record_btns[target]
        btn.configure(
            text="Press key(s)... (Esc)",
            fg_color=THEME["accent"],
            hover_color=THEME["accent_hover"],
            border_color=THEME["accent"],
            text_color="#FAF9F5",
        )
        if self._hk_status_lbl:
            self._hk_status_lbl.configure(
                text="Listening for keys — press any single key or combination, then release. Press Esc to cancel.",
                text_color=THEME["accent"],
            )
        self.app.start_hotkey_recording(target)

    def on_hotkey_preview(self, target: str, keys: list[str]) -> None:
        if self._closed or target not in self._hk_badge_frames:
            return
        self._render_keycaps(target, keys, highlight=True)

    def on_hotkey_recorded(self, target: str, keys: list[str], error_msg: str | None = None) -> None:
        if self._closed:
            return
        self._recording_target = None
        for t, btn in self._hk_record_btns.items():
            btn.configure(
                text="Record Hotkey",
                fg_color=THEME["bg_card_alt"],
                hover_color=THEME["bg_hover"],
                border_color=THEME["border"],
                text_color=THEME["text_primary"],
            )
        self._refresh_hotkey_badges()
        if self._hk_status_lbl:
            if error_msg:
                self._hk_status_lbl.configure(text=error_msg, text_color=THEME["warning"])
            else:
                self._hk_status_lbl.configure(
                    text=f"Saved! Bound to {format_hotkey(keys)} — active immediately.",
                    text_color=THEME["success"],
                )

    def on_hotkey_cancelled(self, target: str | None) -> None:
        if self._closed:
            return
        self._recording_target = None
        for btn in self._hk_record_btns.values():
            btn.configure(
                text="Record Hotkey",
                fg_color=THEME["bg_card_alt"],
                hover_color=THEME["bg_hover"],
                border_color=THEME["border"],
                text_color=THEME["text_primary"],
            )
        self._refresh_hotkey_badges()
        if self._hk_status_lbl:
            self._hk_status_lbl.configure(
                text="Recording cancelled.",
                text_color=THEME["text_muted"],
            )

    # ------------------------------------------------------------------
    # Tab 2: Dictionary (Modern Chip Tag Manager)
    # ------------------------------------------------------------------
    def _build_dictionary_tab(self) -> None:
        tab = ctk.CTkFrame(self.content, fg_color=THEME["bg_main"])
        self._tab_frames["dictionary"] = tab

        hdr = ctk.CTkFrame(tab, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 2))
        ctk.CTkLabel(
            hdr, text="Custom Dictionary", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 20),
        ).pack(side="left")
        self._dict_count_lbl = ctk.CTkLabel(
            hdr, text="", text_color=THEME["text_muted"], font=("Segoe UI", 12),
        )
        self._dict_count_lbl.pack(side="right", pady=(6, 0))

        ctk.CTkLabel(
            tab,
            text="Add names, slang, or technical terms so Gemini always spells them accurately.",
            text_color=THEME["text_secondary"], font=("Segoe UI", 12), anchor="w",
        ).pack(fill="x", padx=24, pady=(0, 14))

        add_row = ctk.CTkFrame(tab, fg_color="transparent")
        add_row.pack(fill="x", padx=24, pady=(0, 14))

        self._dict_entry = ctk.CTkEntry(
            add_row,
            height=38,
            corner_radius=10,
            fg_color=THEME["bg_input"],
            border_color=THEME["border"],
            text_color=THEME["text_primary"],
            placeholder_text="Type word(s), comma-separated (e.g. Kubernetes, GraphQL, TypeScript)...",
            placeholder_text_color=THEME["text_muted"],
            font=("Segoe UI", 12.5),
        )
        self._dict_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._dict_entry.bind("<Return>", lambda _e: self._add_dict_words())

        ctk.CTkButton(
            add_row,
            text="Add",
            width=82,
            height=38,
            corner_radius=10,
            fg_color=THEME["accent"],
            hover_color=THEME["accent_hover"],
            text_color="#FAF9F5",
            font=("Segoe UI Semibold", 12.5),
            command=self._add_dict_words,
        ).pack(side="right")

        self._dict_chips_frame = ctk.CTkScrollableFrame(
            tab,
            fg_color=THEME["bg_card"],
            border_color=THEME["border_subtle"],
            border_width=1,
            corner_radius=12,
            scrollbar_button_color=THEME["bg_hover"],
        )
        self._dict_chips_frame.pack(fill="both", expand=True, padx=24, pady=(0, 20))

    def _add_dict_words(self) -> None:
        if not self._dict_entry:
            return
        raw = self._dict_entry.get().strip()
        if not raw:
            return
        vocab = list(self.app.cfg.get("custom_vocabulary") or [])
        added = False
        for part in raw.split(","):
            w = part.strip()
            if w and w not in vocab:
                vocab.append(w)
                added = True
        if added:
            self.app.update_setting("custom_vocabulary", vocab)
            self._refresh_dictionary_chips()
        self._dict_entry.delete(0, "end")

    def _remove_dict_word(self, word: str) -> None:
        vocab = [w for w in (self.app.cfg.get("custom_vocabulary") or []) if w != word]
        self.app.update_setting("custom_vocabulary", vocab)
        self._refresh_dictionary_chips()

    def _refresh_dictionary_chips(self) -> None:
        if self._closed or not self._dict_chips_frame:
            return
        for child in self._dict_chips_frame.winfo_children():
            child.destroy()

        vocab = list(self.app.cfg.get("custom_vocabulary") or [])
        if self._dict_count_lbl:
            self._dict_count_lbl.configure(text=f"{len(vocab)} terms")

        if not vocab:
            ctk.CTkLabel(
                self._dict_chips_frame,
                text="No custom words yet. Add names or jargon above.",
                text_color=THEME["text_muted"],
                font=("Segoe UI", 12),
            ).pack(pady=30)
            return

        # Clean 3-column grid of sleek removable pill tags
        cols = 3
        for c in range(cols):
            self._dict_chips_frame.grid_columnconfigure(c, weight=1, uniform="chip")

        for idx, word in enumerate(vocab):
            r, c = divmod(idx, cols)
            chip = ctk.CTkFrame(
                self._dict_chips_frame,
                fg_color=THEME["bg_card_alt"],
                border_color=THEME["border"],
                border_width=1,
                corner_radius=9,
            )
            chip.grid(row=r, column=c, padx=5, pady=5, sticky="ew")

            ctk.CTkLabel(
                chip,
                text=word,
                text_color=THEME["text_primary"],
                font=("Segoe UI", 12.5),
                anchor="w",
            ).pack(side="left", padx=(10, 4), pady=6, fill="x", expand=True)

            ctk.CTkButton(
                chip,
                text="✕",
                width=24,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=THEME["bg_hover"],
                text_color=THEME["text_muted"],
                font=("Segoe UI", 11),
                command=lambda w=word: self._remove_dict_word(w),
            ).pack(side="right", padx=(0, 4))

    # ------------------------------------------------------------------
    # Tab 3: Models & Audio (API Key, Model Pickers, Backend, Mic)
    # ------------------------------------------------------------------
    def _build_models_tab(self) -> None:
        tab = ctk.CTkScrollableFrame(
            self.content,
            fg_color=THEME["bg_main"],
            scrollbar_button_color=THEME["bg_hover"],
        )
        self._tab_frames["models"] = tab

        ctk.CTkLabel(
            tab, text="Models & Audio", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 20), anchor="w",
        ).pack(fill="x", padx=24, pady=(18, 2))
        ctk.CTkLabel(
            tab,
            text="Manage your Gemini API key, AI models, Write-for-Me backend, and microphone.",
            text_color=THEME["text_secondary"], font=("Segoe UI", 12), anchor="w",
        ).pack(fill="x", padx=24, pady=(0, 14))

        # --- Card 1: Gemini API Key ---
        key_card = ctk.CTkFrame(
            tab, fg_color=THEME["bg_card"], border_color=THEME["border_subtle"],
            border_width=1, corner_radius=12,
        )
        key_card.pack(fill="x", padx=24, pady=(0, 12))

        ctk.CTkLabel(
            key_card, text="Gemini API Key", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 13.5), anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 6))

        key_row = ctk.CTkFrame(key_card, fg_color="transparent")
        key_row.pack(fill="x", padx=16, pady=(0, 8))

        self._api_key_entry = ctk.CTkEntry(
            key_row,
            height=36,
            corner_radius=9,
            fg_color=THEME["bg_input"],
            border_color=THEME["border"],
            text_color=THEME["text_primary"],
            font=("Consolas", 12),
            show="•",
        )
        self._api_key_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        existing_key = self.app.get_api_key_value()
        if existing_key:
            self._api_key_entry.insert(0, existing_key)

        self._key_shown = False

        def toggle_key_vis():
            self._key_shown = not self._key_shown
            self._api_key_entry.configure(show="" if self._key_shown else "•")
            show_btn.configure(text="Hide" if self._key_shown else "Show")

        show_btn = ctk.CTkButton(
            key_row, text="Show", width=62, height=36, corner_radius=9,
            fg_color=THEME["bg_card_alt"], hover_color=THEME["bg_hover"],
            border_color=THEME["border"], border_width=1,
            text_color=THEME["text_secondary"], font=("Segoe UI", 12),
            command=toggle_key_vis,
        )
        show_btn.pack(side="right")

        key_actions = ctk.CTkFrame(key_card, fg_color="transparent")
        key_actions.pack(fill="x", padx=16, pady=(0, 6))

        ctk.CTkButton(
            key_actions, text="Get Free Key (AI Studio)", width=164, height=32, corner_radius=8,
            fg_color=THEME["bg_card_alt"], hover_color=THEME["bg_hover"],
            border_color=THEME["border"], border_width=1,
            text_color=THEME["text_primary"], font=("Segoe UI", 12),
            command=lambda: webbrowser.open("https://aistudio.google.com/apikey"),
        ).pack(side="left")

        ctk.CTkButton(
            key_actions, text="Save & Verify", width=116, height=32, corner_radius=8,
            fg_color=THEME["accent"], hover_color=THEME["accent_hover"],
            text_color="#FAF9F5", font=("Segoe UI Semibold", 12),
            command=self._verify_api_key,
        ).pack(side="right")

        self._api_status_lbl = ctk.CTkLabel(
            key_card,
            text="Free Flash-Lite tier: ~500 calls/day, 0 MB local VRAM.",
            text_color=THEME["text_muted"], font=("Segoe UI", 11.5), anchor="w",
        )
        self._api_status_lbl.pack(fill="x", padx=16, pady=(2, 12))

        # --- Card 2: AI Models & Backend ---
        mod_card = ctk.CTkFrame(
            tab, fg_color=THEME["bg_card"], border_color=THEME["border_subtle"],
            border_width=1, corner_radius=12,
        )
        mod_card.pack(fill="x", padx=24, pady=(0, 12))

        ctk.CTkLabel(
            mod_card, text="AI Models", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 13.5), anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 8))

        cur_model = self.app.cfg.get("model", "gemini-3.1-flash-lite")
        cur_wmodel = self.app.cfg.get("write_model", cur_model)
        models = list(dict.fromkeys([cur_model, cur_wmodel, "gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-3.5-flash-lite"] + (self.app.cfg.get("fallback_models") or [])))

        # Dictate model row
        r1 = ctk.CTkFrame(mod_card, fg_color="transparent")
        r1.pack(fill="x", padx=16, pady=5)
        ctk.CTkLabel(r1, text="Dictate Model", text_color=THEME["text_primary"], font=("Segoe UI", 13)).pack(side="left")
        m1 = ctk.CTkOptionMenu(
            r1, values=models, width=230, height=32, corner_radius=8,
            fg_color=THEME["bg_input"], button_color=THEME["bg_card_alt"],
            button_hover_color=THEME["bg_hover"], dropdown_fg_color=THEME["bg_card"],
            dropdown_hover_color=THEME["bg_hover"], text_color=THEME["text_primary"],
            command=lambda val: self._set_model_choice("model", val),
        )
        m1.set(cur_model)
        m1.pack(side="right")

        # Write model row
        r2 = ctk.CTkFrame(mod_card, fg_color="transparent")
        r2.pack(fill="x", padx=16, pady=5)
        ctk.CTkLabel(r2, text="Write-for-Me Model", text_color=THEME["text_primary"], font=("Segoe UI", 13)).pack(side="left")
        m2 = ctk.CTkOptionMenu(
            r2, values=models, width=230, height=32, corner_radius=8,
            fg_color=THEME["bg_input"], button_color=THEME["bg_card_alt"],
            button_hover_color=THEME["bg_hover"], dropdown_fg_color=THEME["bg_card"],
            dropdown_hover_color=THEME["bg_hover"], text_color=THEME["text_primary"],
            command=lambda val: self._set_model_choice("write_model", val),
        )
        m2.set(cur_wmodel)
        m2.pack(side="right")

        # Backend toggle row
        r3 = ctk.CTkFrame(mod_card, fg_color="transparent")
        r3.pack(fill="x", padx=16, pady=(8, 14))
        ctk.CTkLabel(r3, text="Write-for-Me Engine", text_color=THEME["text_primary"], font=("Segoe UI", 13)).pack(side="left")
        seg = ctk.CTkSegmentedButton(
            r3,
            values=["Gemini Flash-Lite", "Local Basalt Qwen4"],
            height=32,
            corner_radius=8,
            fg_color=THEME["bg_input"],
            selected_color=THEME["accent"],
            selected_hover_color=THEME["accent_hover"],
            unselected_color=THEME["bg_input"],
            unselected_hover_color=THEME["bg_hover"],
            text_color=THEME["text_primary"],
            command=lambda v: self.app.update_setting(
                "write_backend", "basalt" if "Basalt" in v else "gemini"
            ),
        )
        seg.set(
            "Local Basalt Qwen4"
            if self.app.cfg.get("write_backend", "gemini") == "basalt"
            else "Gemini Flash-Lite"
        )
        seg.pack(side="right")

        # --- Card 3: Microphone ---
        mic_card = ctk.CTkFrame(
            tab, fg_color=THEME["bg_card"], border_color=THEME["border_subtle"],
            border_width=1, corner_radius=12,
        )
        mic_card.pack(fill="x", padx=24, pady=(0, 18))

        r_mic = ctk.CTkFrame(mic_card, fg_color="transparent")
        r_mic.pack(fill="x", padx=16, pady=12)
        left_m = ctk.CTkFrame(r_mic, fg_color="transparent")
        left_m.pack(side="left", fill="x", expand=True, padx=(0, 14))
        ctk.CTkLabel(
            left_m, text="Microphone", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 13.5), anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            left_m, text="Follows Windows default or pick a specific mic",
            text_color=THEME["text_secondary"], font=("Segoe UI", 11.5), anchor="w",
        ).pack(anchor="w")

        mic_choices = ["System Default"] + self.app.list_input_devices()
        cur_mic = self.app.cfg.get("mic_device") or "System Default"
        if cur_mic not in mic_choices:
            mic_choices.append(cur_mic)

        mic_menu = ctk.CTkOptionMenu(
            r_mic, values=mic_choices, width=250, height=34, corner_radius=8,
            fg_color=THEME["bg_input"], button_color=THEME["bg_card_alt"],
            button_hover_color=THEME["bg_hover"], dropdown_fg_color=THEME["bg_card"],
            dropdown_hover_color=THEME["bg_hover"], text_color=THEME["text_primary"],
            command=lambda val: self.app.update_setting(
                "mic_device", "" if val == "System Default" else val
            ),
        )
        mic_menu.set(cur_mic)
        mic_menu.pack(side="right")

    def _set_model_choice(self, key: str, val: str) -> None:
        self.app.update_setting(key, val)
        self.refresh_sidebar_status()

    def _verify_api_key(self) -> None:
        key = self._api_key_entry.get().strip()
        if not key:
            self._api_status_lbl.configure(text="Please paste an API key first.", text_color=THEME["warning"])
            return
        self._api_status_lbl.configure(text="Verifying key with Google AI Studio...", text_color=THEME["text_secondary"])
        self.win.update_idletasks()
        ok, msg = self.app.verify_and_save_api_key(key)
        self._api_status_lbl.configure(
            text=msg, text_color=THEME["success"] if ok else THEME["danger"]
        )
        self.refresh_sidebar_status()

    # ------------------------------------------------------------------
    # Tab 4: History
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> None:
        tab = ctk.CTkFrame(self.content, fg_color=THEME["bg_main"])
        self._tab_frames["history"] = tab

        hdr = ctk.CTkFrame(tab, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 2))
        ctk.CTkLabel(
            hdr, text="History", text_color=THEME["text_primary"],
            font=("Segoe UI Semibold", 20),
        ).pack(side="left")

        ctk.CTkButton(
            hdr, text="Clear All", width=80, height=30, corner_radius=8,
            fg_color=THEME["bg_card_alt"], hover_color=THEME["bg_hover"],
            border_color=THEME["border"], border_width=1,
            text_color=THEME["text_secondary"], font=("Segoe UI", 12),
            command=self._clear_history,
        ).pack(side="right")

        ctk.CTkButton(
            hdr, text="Open Log", width=84, height=30, corner_radius=8,
            fg_color=THEME["bg_card_alt"], hover_color=THEME["bg_hover"],
            border_color=THEME["border"], border_width=1,
            text_color=THEME["text_primary"], font=("Segoe UI", 12),
            command=self.app.open_history_file,
        ).pack(side="right", padx=(0, 8))

        ctk.CTkLabel(
            tab, text="Recent dictations and Write-for-Me drafts (latest 30).",
            text_color=THEME["text_secondary"], font=("Segoe UI", 12), anchor="w",
        ).pack(fill="x", padx=24, pady=(0, 12))

        self._history_list_frame = ctk.CTkScrollableFrame(
            tab,
            fg_color="transparent",
            scrollbar_button_color=THEME["bg_hover"],
        )
        self._history_list_frame.pack(fill="both", expand=True, padx=18, pady=(0, 16))

    def _clear_history(self) -> None:
        self.app.clear_history()
        self._refresh_history_list()

    def _refresh_history_list(self) -> None:
        if self._closed or not self._history_list_frame:
            return
        for child in self._history_list_frame.winfo_children():
            child.destroy()

        entries = self.app.read_recent_history(limit=30)
        if not entries:
            ctk.CTkLabel(
                self._history_list_frame,
                text="No dictation history yet. Hold your hotkey and start speaking!",
                text_color=THEME["text_muted"],
                font=("Segoe UI", 12.5),
            ).pack(pady=40)
            return

        for ts, tag, speed, text in entries:
            is_write = tag.startswith("WRITE:")
            card = ctk.CTkFrame(
                self._history_list_frame,
                fg_color=THEME["bg_card"],
                border_color=THEME["border_subtle"],
                border_width=1,
                corner_radius=10,
            )
            card.pack(fill="x", padx=6, pady=4)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=12, pady=(8, 4))

            pill_bg = THEME["write_blue_soft"] if is_write else THEME["accent_soft"]
            pill_fg = THEME["write_blue_hi"] if is_write else THEME["accent_hover"]
            pill_txt = "✦ Write" if is_write else "Dictate"

            badge = ctk.CTkFrame(top, fg_color=pill_bg, corner_radius=6)
            badge.pack(side="left")
            ctk.CTkLabel(
                badge, text=pill_txt, text_color=pill_fg, font=("Segoe UI Semibold", 11)
            ).pack(padx=7, pady=2)

            ctk.CTkLabel(
                top, text=f"{ts}  •  {speed}", text_color=THEME["text_muted"],
                font=("Segoe UI", 11),
            ).pack(side="left", padx=(8, 0))

            copy_btn = ctk.CTkButton(
                top, text="Copy", width=58, height=24, corner_radius=6,
                fg_color=THEME["bg_card_alt"], hover_color=THEME["bg_hover"],
                text_color=THEME["text_secondary"], font=("Segoe UI", 11),
            )
            copy_btn.configure(
                command=lambda t=text, b=copy_btn: self._copy_history_item(t, b)
            )
            copy_btn.pack(side="right")

            ctk.CTkLabel(
                card,
                text=text,
                text_color=THEME["text_primary"],
                font=("Segoe UI", 12.5),
                anchor="w",
                justify="left",
                wraplength=490,
            ).pack(fill="x", padx=12, pady=(2, 10))

    def _copy_history_item(self, text: str, btn: ctk.CTkButton) -> None:
        self.app.copy_to_clipboard(text)
        try:
            btn.configure(text="Copied ✓", text_color=THEME["success"])
            self.win.after(1200, lambda: btn.configure(text="Copy", text_color=THEME["text_secondary"]))
        except Exception:
            pass

    def bring_to_front(self, tab_id: str | None = None) -> None:
        if self._closed:
            return
        if tab_id:
            self.select_tab(tab_id)
        # Re-center on current cursor monitor if iconified or brought up from other monitor
        mon = get_cursor_monitor_info()
        scale = mon.scale
        phys_w = int(round(800 * scale))
        phys_h = int(round(650 * scale))
        px, py = compute_centered_position(mon, phys_w, phys_h)
        set_physical_geometry(self.win, phys_w, phys_h, px, py)
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def close(self) -> None:
        if self._closed:
            return
        if self._recording_target:
            self.app.cancel_hotkey_recording()
        self._closed = True
        try:
            self.win.destroy()
        except Exception:
            pass
        self.app.on_settings_closed()
