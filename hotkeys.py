"""Generalized hotkey parsing, formatting, matching, and interactive recording.

Strictly distinguishes Left vs Right modifiers (shift_l vs shift_r, ctrl_l vs ctrl_r,
alt_l vs alt_r) and stays backward-compatible with legacy string hotkey configs.
"""

from __future__ import annotations

from pynput import keyboard

# Canonical modifier order when formatting or normalizing combos
MODIFIER_ORDER = [
    "ctrl_l", "ctrl_r",
    "alt_l", "alt_r",
    "shift_l", "shift_r",
    "cmd_l", "cmd_r",
]
MODIFIER_SET = set(MODIFIER_ORDER)

SHIFT_KEYS = {"shift_l", "shift_r"}

LEGACY_ALIASES: dict[str, list[str]] = {
    "ctrl_r": ["ctrl_r"],
    "ctrl_l": ["ctrl_l"],
    "shift_r": ["shift_r"],
    "shift_l": ["shift_l"],
    "alt_r": ["alt_r"],
    "alt_l": ["alt_l"],
    "ctrl_alt_r": ["ctrl_r", "alt_r"],
    "f9": ["f9"],
    "f10": ["f10"],
    "pause": ["pause"],
}

DISPLAY_NAMES: dict[str, str] = {
    "ctrl_l": "Left Ctrl",
    "ctrl_r": "Right Ctrl",
    "shift_l": "Left Shift",
    "shift_r": "Right Shift",
    "alt_l": "Left Alt",
    "alt_r": "Right Alt",
    "cmd_l": "Left Win",
    "cmd_r": "Right Win",
    "space": "Space",
    "tab": "Tab",
    "enter": "Enter",
    "backspace": "Backspace",
    "caps_lock": "Caps Lock",
    "esc": "Esc",
    "insert": "Insert",
    "delete": "Delete",
    "home": "Home",
    "end": "End",
    "page_up": "Page Up",
    "page_down": "Page Down",
    "pause": "Pause",
    "print_screen": "PrtSc",
    "scroll_lock": "Scroll Lock",
    "num_lock": "Num Lock",
    "menu": "Menu",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "backtick": "`",
    "minus": "-",
    "equal": "=",
    "lbracket": "[",
    "rbracket": "]",
    "backslash": "\\",
    "semicolon": ";",
    "quote": "'",
    "comma": ",",
    "period": ".",
    "slash": "/",
}

# Windows virtual-key codes for printable OEM keys & digits/letters so Ctrl+Key still maps cleanly
_VK_TO_NAME: dict[int, str] = {
    0x20: "space",
    0x09: "tab",
    0x0D: "enter",
    0x08: "backspace",
    0x1B: "esc",
    0x14: "caps_lock",
    0x13: "pause",
    0x2C: "print_screen",
    0x91: "scroll_lock",
    0x90: "num_lock",
    0x2D: "insert",
    0x2E: "delete",
    0x24: "home",
    0x23: "end",
    0x21: "page_up",
    0x22: "page_down",
    0x5D: "menu",
    0xA0: "shift_l",
    0xA1: "shift_r",
    0xA2: "ctrl_l",
    0xA3: "ctrl_r",
    0xA4: "alt_l",
    0xA5: "alt_r",
    0x5B: "cmd_l",
    0x5C: "cmd_r",
    0xC0: "backtick",
    0xBD: "minus",
    0xBB: "equal",
    0xDB: "lbracket",
    0xDD: "rbracket",
    0xDC: "backslash",
    0xBA: "semicolon",
    0xDE: "quote",
    0xBC: "comma",
    0xBE: "period",
    0xBF: "slash",
}
for _vk in range(0x30, 0x3A):  # 0-9
    _VK_TO_NAME[_vk] = chr(_vk)
for _vk in range(0x41, 0x5B):  # A-Z -> a-z
    _VK_TO_NAME[_vk] = chr(_vk).lower()
for _i in range(1, 25):  # F1-F24
    _VK_TO_NAME[0x6F + _i] = f"f{_i}"

_SPECIAL_KEY_MAP: dict[keyboard.Key, str] = {
    keyboard.Key.ctrl_l: "ctrl_l",
    keyboard.Key.ctrl_r: "ctrl_r",
    keyboard.Key.ctrl: "ctrl_l",
    keyboard.Key.shift_l: "shift_l",
    keyboard.Key.shift_r: "shift_r",
    keyboard.Key.shift: "shift_l",
    keyboard.Key.alt_l: "alt_l",
    keyboard.Key.alt_r: "alt_r",
    keyboard.Key.alt_gr: "alt_r",
    keyboard.Key.alt: "alt_l",
    keyboard.Key.cmd_l: "cmd_l",
    keyboard.Key.cmd_r: "cmd_r",
    keyboard.Key.cmd: "cmd_l",
    keyboard.Key.space: "space",
    keyboard.Key.tab: "tab",
    keyboard.Key.enter: "enter",
    keyboard.Key.backspace: "backspace",
    keyboard.Key.caps_lock: "caps_lock",
    keyboard.Key.esc: "esc",
    keyboard.Key.insert: "insert",
    keyboard.Key.delete: "delete",
    keyboard.Key.home: "home",
    keyboard.Key.end: "end",
    keyboard.Key.page_up: "page_up",
    keyboard.Key.page_down: "page_down",
    keyboard.Key.pause: "pause",
    keyboard.Key.print_screen: "print_screen",
    keyboard.Key.scroll_lock: "scroll_lock",
    keyboard.Key.num_lock: "num_lock",
    keyboard.Key.menu: "menu",
    keyboard.Key.up: "up",
    keyboard.Key.down: "down",
    keyboard.Key.left: "left",
    keyboard.Key.right: "right",
}
for _i in range(1, 25):
    _attr = f"f{_i}"
    if hasattr(keyboard.Key, _attr):
        _SPECIAL_KEY_MAP[getattr(keyboard.Key, _attr)] = _attr


def key_to_name(key) -> str | None:
    """Convert a pynput Key or KeyCode to a canonical portable key name."""
    if isinstance(key, keyboard.Key):
        if key in _SPECIAL_KEY_MAP:
            return _SPECIAL_KEY_MAP[key]
        val = getattr(key, "value", None)
        vk = getattr(val, "vk", None) if val is not None else None
        if vk in _VK_TO_NAME:
            return _VK_TO_NAME[vk]
        return key.name.lower() if getattr(key, "name", None) else None

    if isinstance(key, keyboard.KeyCode):
        vk = getattr(key, "vk", None)
        if vk in _VK_TO_NAME:
            return _VK_TO_NAME[vk]
        ch = getattr(key, "char", None)
        if ch and ch.isprintable() and not ch.isspace():
            return ch.lower()
        if vk is not None:
            return f"vk_{vk}"
    return None


def normalize_keys(keys: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    """Deduplicate and order keys with modifiers first in canonical order."""
    seen: list[str] = []
    for k in keys:
        k_clean = str(k).strip().lower()
        if k_clean and k_clean not in seen:
            seen.append(k_clean)
    mods = [m for m in MODIFIER_ORDER if m in seen]
    rest = sorted(k for k in seen if k not in MODIFIER_SET)
    return mods + rest


def parse_hotkey(value, default: list[str]) -> list[str]:
    """Parse legacy strings, '+'-joined strings, or lists into a canonical key list."""
    if isinstance(value, (list, tuple)):
        res = normalize_keys([str(v) for v in value])
        return res if res else list(default)
    if isinstance(value, str):
        s = value.strip().lower()
        if not s:
            return list(default)
        if s in LEGACY_ALIASES:
            return list(LEGACY_ALIASES[s])
        if "+" in s:
            res = normalize_keys(s.split("+"))
            return res if res else list(default)
        return [s]
    return list(default)


def format_key_name(name: str) -> str:
    n = name.strip().lower()
    if n in DISPLAY_NAMES:
        return DISPLAY_NAMES[n]
    if n.startswith("f") and n[1:].isdigit():
        return n.upper()
    if len(n) == 1:
        return n.upper()
    return n.replace("_", " ").title()


def key_badge_labels(keys: list[str]) -> list[str]:
    return [format_key_name(k) for k in normalize_keys(keys)]


def format_hotkey(value, default: list[str] | None = None) -> str:
    keys = parse_hotkey(value, default or ["ctrl_r"])
    return " + ".join(key_badge_labels(keys))


def is_single_modifier(keys: list[str]) -> bool:
    return len(keys) == 1 and keys[0] in MODIFIER_SET


def is_single_shift(keys: list[str]) -> bool:
    return len(keys) == 1 and keys[0] in SHIFT_KEYS


class HotkeyRecorder:
    """Captures the exact set of keys pressed together until first key release."""

    def __init__(self):
        self.active = False
        self.target: str | None = None  # "hotkey" or "write_hotkey"
        self._held: set[str] = set()
        self._peak: list[str] = []
        self._on_finish = None
        self._on_cancel = None
        self._on_preview = None

    def start(self, target: str, on_finish, on_cancel, on_preview=None) -> None:
        self.active = True
        self.target = target
        self._held.clear()
        self._peak = []
        self._on_finish = on_finish
        self._on_cancel = on_cancel
        self._on_preview = on_preview

    def cancel(self) -> None:
        if not self.active:
            return
        cb = self._on_cancel
        target = self.target
        self._reset()
        if cb:
            cb(target)

    def _reset(self) -> None:
        self.active = False
        self.target = None
        self._held.clear()
        self._peak = []
        self._on_finish = None
        self._on_cancel = None
        self._on_preview = None

    def on_press(self, key_name: str) -> bool:
        """Returns True if event was consumed by recorder."""
        if not self.active:
            return False
        if key_name == "esc" and not self._held:
            self.cancel()
            return True
        if key_name == "esc":
            # Pressing Esc while holding something also cancels cleanly
            self.cancel()
            return True
        self._held.add(key_name)
        cur = normalize_keys(self._held)
        if len(cur) >= len(self._peak):
            self._peak = cur
        if self._on_preview:
            self._on_preview(self.target, list(self._peak))
        return True

    def on_release(self, key_name: str) -> bool:
        """Returns True if event was consumed by recorder."""
        if not self.active:
            return False
        self._held.discard(key_name)
        if self._peak:
            result = list(self._peak)
            target = self.target
            cb = self._on_finish
            self._reset()
            if cb:
                cb(target, result)
        return True
