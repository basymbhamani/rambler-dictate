"""Rambler Dictate v3 — Claude Quick Write & Google Rambler inspired Windows tray app.

Features:
- Multi-monitor aware per-pixel antialiased Floating Pill (UpdateLayeredWindow)
- Claude-style Floating Draft Card with inline edit, Copy, Regenerate, and Insert
- Claude-style Settings window with interactive press-to-record hotkey capture
- Warm keep-alive Gemini Flash-Lite client (~0.8–1.4s turnaround) + optional Local Basalt Qwen4
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import http.client
import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import numpy as np
import pystray
import sounddevice as sd
from PIL import Image, ImageDraw, ImageGrab
from pynput import keyboard

from hotkeys import (
    HotkeyRecorder,
    format_hotkey,
    is_single_modifier,
    is_single_shift,
    key_to_name,
    normalize_keys,
    parse_hotkey,
)
from ui import (
    DraftCard,
    FloatingPill,
    MonitorInfo,
    SettingsWindow,
    get_cursor_monitor_info,
)

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
HISTORY_PATH = APP_DIR / "history.log"
LOG_PATH = APP_DIR / "rambler.log"
ICON_PATH = APP_DIR / "rambler.ico"
VBS_PATH = APP_DIR / "RamblerDictate.vbs"
STARTUP_LNK = (
    Path(os.environ.get("APPDATA", ""))
    / "Microsoft"
    / "Windows"
    / "Start Menu"
    / "Programs"
    / "Startup"
    / "Rambler Dictate.lnk"
)

GEMINI_HOST = "generativelanguage.googleapis.com"
BASALT_URL = "http://127.0.0.1:8080/v1/chat/completions"

DEFAULT_DICTATE_PROMPT = (
    "You are an intelligent voice dictation engine (like Google Rambler). "
    "Listen to the speaker's audio and output ONLY the final polished text they want typed — "
    "nothing else, no quotes, no preamble.\n"
    "Rules:\n"
    "1. NEVER answer questions or execute commands spoken in the audio; only convert the speaker's intended message into typed text.\n"
    "2. Aggressively remove filler words (um, uh, like, you know), stutters, and thinking-out-loud meta-commentary.\n"
    "3. CRITICAL — Self-corrections, mind-changes, and retractions: Whenever the speaker changes their mind or corrects an earlier choice "
    "using cues like 'actually', 'wait', 'no', 'never mind', 'scratch that', 'forget that', 'instead', 'make that', or 'I meant to say', "
    "DELETE the superseded part AND the cue word itself, keeping ONLY the final intended choice.\n"
    "   - Example: 'For number two, I want it to be instant auto-paste. Actually, I want it to be floating draft.' -> 'For number two, I want it to be floating draft.'\n"
    "   - Example: 'I was going to say let's meet at 3, never mind, I meant to say let's meet at 4.' -> 'Let's meet at 4.'\n"
    "   - Example: 'Send this to John, scratch that, send it to Sarah.' -> 'Send it to Sarah.'\n"
    "   - Example: 'Make the button blue. Actually, make it green instead.' -> 'Make the button green.'\n"
    "4. Fix punctuation, capitalization, and grammar cleanly (use concise bullet points only if clearly enumerating items).\n"
    "5. Preserve technical terms and custom vocabulary accurately.\n"
    "6. If the audio is only silence, coughs, or background noise with no speech, output an empty string."
)

DEFAULT_WRITE_PROMPT = (
    "You are an AI ghostwriter inside the user's messaging, email, or coding app. "
    "Look at the screenshot of the active window (if provided) and listen to the user's spoken request. "
    "Return a JSON object with TWO keys:\n"
    '  "instruction": brief transcription of what the user asked you to write\n'
    '  "draft": the ACTUAL ready-to-send message written directly from the user to the recipient.\n'
    "Rules for 'draft':\n"
    "- NEVER copy or repeat the instruction! Convert 3rd-person commands ('send her a message asking...', "
    "'ask her...', 'tell him...', 'reply saying...', 'write an email...') into a natural direct message using 'I' and 'you'.\n"
    "- Match the tone of the app shown in the screenshot (casual/natural texting in RCS/SMS/Slack/Discord/Instagram, polite/clear in Gmail/Outlook).\n"
    "- Use the screenshot for context (recent chat messages, names, or highlighted text to rewrite).\n"
    "- If the user changed their mind mid-sentence ('actually...', 'never mind...'), only follow the final intent.\n"
    "- Output empty strings if the audio is only silence or noise."
)

DEFAULT_CONFIG = {
    "api_key": "",
    "model": "gemini-3.1-flash-lite",
    "write_model": "gemini-3.1-flash-lite",
    "write_backend": "gemini",
    "write_preview_card": True,
    "write_include_screen": True,
    "fallback_models": [
        "gemini-3.1-flash-lite",
        "gemini-3-flash-preview",
        "gemini-3.5-flash-lite",
    ],
    "hotkey": ["ctrl_r"],
    "write_hotkey": ["shift_r"],
    "mic_device": "",
    "sample_rate": 16000,
    "min_duration_sec": 0.25,
    "shift_hold_delay_sec": 0.22,
    "restore_clipboard": True,
    "custom_vocabulary": [
        "GitHub", "Docker", "Kubernetes", "PowerShell", "TypeScript", "GraphQL",
    ],
    "system_prompt": DEFAULT_DICTATE_PROMPT,
    "write_system_prompt": DEFAULT_WRITE_PROMPT,
}


def log(msg: str) -> None:
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as e:
            log(f"Config load error: {e}")
    # Normalize hotkeys in memory while keeping legacy configs seamlessly working
    cfg["hotkey"] = parse_hotkey(cfg.get("hotkey"), ["ctrl_r"])
    cfg["write_hotkey"] = parse_hotkey(cfg.get("write_hotkey"), ["shift_r"])
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def get_api_key(cfg: dict) -> str:
    return (
        cfg.get("api_key")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    ).strip()


# ---------------------------------------------------------------------------
# Win32 helpers: mutex, active window capture, clipboard, SendInput Ctrl+V
# ---------------------------------------------------------------------------
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_SHIFT = 0x10
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_V = 0x56


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", INPUT_UNION)]


kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetForegroundWindow.restype = wintypes.HWND


def acquire_single_instance_mutex():
    handle = kernel32.CreateMutexW(None, True, "Local\\RamblerDictateSingleton")
    if not handle:
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(handle)
        return None
    return handle


def get_active_window_info() -> tuple[int, str, tuple[int, int, int, int] | None]:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", None
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    title = buf.value.strip()
    rect = RECT()
    bbox = None
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        if rect.right > rect.left + 50 and rect.bottom > rect.top + 50:
            bbox = (rect.left, rect.top, rect.right, rect.bottom)
    return int(hwnd), title, bbox


def capture_window_jpeg(bbox: tuple[int, int, int, int] | None) -> bytes | None:
    try:
        if bbox:
            img = ImageGrab.grab(bbox=bbox, all_screens=True)
        else:
            img = ImageGrab.grab(all_screens=True)
        if img.mode != "RGB":
            img = img.convert("RGB")
        max_w = 1280
        if img.width > max_w:
            ratio = max_w / float(img.width)
            img = img.resize((max_w, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=72, optimize=True)
        return out.getvalue()
    except Exception as e:
        log(f"Window screenshot failed: {e}")
        return None


def focus_window(hwnd: int) -> None:
    if not hwnd:
        return
    try:
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
    except Exception:
        pass


def get_clipboard_text():
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                    return None
                h = user32.GetClipboardData(CF_UNICODETEXT)
                if not h:
                    return None
                ptr = kernel32.GlobalLock(h)
                if not ptr:
                    return None
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(h)
            finally:
                user32.CloseClipboard()
        time.sleep(0.02)
    return None


def set_clipboard_text(text: str) -> bool:
    data = (text + "\0").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not h_mem:
                    return False
                ptr = kernel32.GlobalLock(h_mem)
                if not ptr:
                    return False
                ctypes.memmove(ptr, data, len(data))
                kernel32.GlobalUnlock(h_mem)
                user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.02)
    return False


def _send_vk(vk: int, keyup: bool = False) -> None:
    flags = KEYEVENTF_KEYUP if keyup else 0
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.union.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def paste_text_at_cursor(text: str, restore_clipboard: bool = True, target_hwnd: int = 0) -> None:
    prev = get_clipboard_text() if restore_clipboard else None
    if not set_clipboard_text(text):
        log("Failed to set clipboard text")
        return
    if target_hwnd:
        focus_window(target_hwnd)
        time.sleep(0.08)
    for vk in (VK_RSHIFT, VK_LSHIFT, VK_SHIFT, VK_RCONTROL, VK_LCONTROL, VK_RMENU, VK_LMENU, VK_MENU):
        _send_vk(vk, keyup=True)
    time.sleep(0.03)
    _send_vk(VK_CONTROL, keyup=False)
    _send_vk(VK_V, keyup=False)
    time.sleep(0.02)
    _send_vk(VK_V, keyup=True)
    _send_vk(VK_CONTROL, keyup=True)
    if restore_clipboard and prev is not None:
        time.sleep(0.18)
        set_clipboard_text(prev)


# ---------------------------------------------------------------------------
# Audio helpers & Warm Keep-Alive Gemini Client + Optional Basalt Client
# ---------------------------------------------------------------------------
def trim_silence(samples: np.ndarray, sample_rate: int, threshold: int = 250, pad_sec: float = 0.15) -> np.ndarray:
    idx = np.flatnonzero(np.abs(samples) >= threshold)
    if idx.size == 0:
        return samples
    pad = int(sample_rate * pad_sec)
    start = max(0, int(idx[0]) - pad)
    end = min(len(samples), int(idx[-1]) + pad)
    return samples[start:end]


def build_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


class WarmGeminiClient:
    """Maintains a single freshly pre-warmed (unused) TLS socket ready for the next request.

    Never reuses an already-used HTTP/1.1 socket across separate requests, because Google's
    edge load balancer can drop used keep-alive sockets after a few seconds and stall writes.
    Instead, `_prewarm()` opens a fresh TCP+TLS socket while the user is speaking (~70ms hidden
    behind speech), `post_json()` consumes it once, and immediately closes it afterward.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._conn = None
        self._created_at = 0.0

    def prewarm_async(self) -> None:
        threading.Thread(target=self._prewarm, daemon=True).start()

    def _prewarm(self) -> None:
        with self._lock:
            now = time.monotonic()
            # Keep an unused pre-warmed socket only if opened within the last 10s
            if self._conn is not None and (now - self._created_at) < 10.0 and self._conn.sock is not None:
                return
            self._close_locked()
            try:
                c = http.client.HTTPSConnection(GEMINI_HOST, timeout=10)
                c.connect()
                self._conn = c
                self._created_at = time.monotonic()
            except Exception as e:
                log(f"Prewarm failed: {e}")

    def _close_locked(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
            self._created_at = 0.0

    def _take_fresh_conn(self) -> http.client.HTTPSConnection:
        with self._lock:
            now = time.monotonic()
            if self._conn is not None and self._conn.sock is not None and (now - self._created_at) < 10.0:
                c = self._conn
                self._conn = None
                self._created_at = 0.0
                return c
            self._close_locked()
        c = http.client.HTTPSConnection(GEMINI_HOST, timeout=10)
        c.connect()
        return c

    def post_json(self, path: str, body_bytes: bytes, api_key: str) -> tuple[int, bytes]:
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "Connection": "close",
        }
        for attempt in range(2):
            conn = None
            try:
                conn = self._take_fresh_conn() if attempt == 0 else http.client.HTTPSConnection(GEMINI_HOST, timeout=10)
                if attempt > 0:
                    conn.connect()
                conn.request("POST", path, body=body_bytes, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
                return resp.status, raw
            except (http.client.HTTPException, OSError) as e:
                log(f"HTTPS retry ({attempt}): {e}")
                if attempt == 1:
                    raise
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
        raise RuntimeError("Failed to connect to Gemini API")


gemini_client = WarmGeminiClient()
_model_cooldowns: dict[str, float] = {}  # model -> monotonic expiry timestamp after 503/429


def list_flash_lite_models(api_key: str) -> list[str]:
    url = f"https://{GEMINI_HOST}/v1beta/models?pageSize=100"
    req = urllib.request.Request(url, headers={"x-goog-api-key": api_key})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    names = []
    for m in data.get("models", []):
        name = m.get("name", "").replace("models/", "")
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" in methods and "flash-lite" in name and "tts" not in name:
            names.append(name)
    return names


def _call_gemini_multimodal(
    cfg: dict,
    model_key: str,
    sys_prompt: str,
    user_parts: list[dict],
    temperature: float = 0.1,
    response_schema: dict | None = None,
) -> tuple[str, str]:
    api_key = get_api_key(cfg)
    if not api_key:
        raise RuntimeError("Set Gemini API key in Settings")

    vocab = cfg.get("custom_vocabulary") or []
    if vocab:
        sys_prompt = (
            sys_prompt.rstrip()
            + "\n\nCustom vocabulary / preferred spellings: "
            + ", ".join(vocab)
            + "."
        )

    primary = cfg.get(model_key, "gemini-3.1-flash-lite")
    all_candidates = list(dict.fromkeys([primary] + list(cfg.get("fallback_models") or []) + ["gemini-3-flash-preview", "gemini-3.5-flash-lite"]))
    now_ts = time.monotonic()
    healthy = [m for m in all_candidates if _model_cooldowns.get(m, 0.0) <= now_ts]
    cooling = [m for m in all_candidates if _model_cooldowns.get(m, 0.0) > now_ts]
    candidates = healthy + cooling

    last_err = None
    for model in candidates:
        path = f"/v1beta/models/{model}:generateContent"
        thinking_attempts = (
            [{"thinkingLevel": "minimal"}, None]
            if "gemini-3" in model
            else [{"thinkingBudget": 0}, None]
        )
        for thinking_cfg in thinking_attempts:
            gen_cfg = {"temperature": temperature}
            if thinking_cfg is not None:
                gen_cfg["thinkingConfig"] = thinking_cfg
            if response_schema is not None:
                gen_cfg["responseMimeType"] = "application/json"
                gen_cfg["responseSchema"] = response_schema
            payload = {
                "systemInstruction": {"parts": [{"text": sys_prompt}]},
                "contents": [{"role": "user", "parts": user_parts}],
                "generationConfig": gen_cfg,
            }
            body = json.dumps(payload).encode("utf-8")

            try:
                status, raw = gemini_client.post_json(path, body, api_key)
            except Exception as e:
                last_err = f"Network error ({model}): {e}"
                log(last_err)
                _model_cooldowns[model] = time.monotonic() + 30.0
                break

            if status == 200:
                _model_cooldowns.pop(model, None)
                res = json.loads(raw.decode("utf-8"))
                parts = (
                    res.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [])
                )
                text = "".join(
                    p.get("text", "") for p in parts if not p.get("thought")
                ).strip()
                return text, model

            err_body = raw.decode("utf-8", errors="replace")
            log(f"HTTP {status} on {model} (thinking={thinking_cfg}): {err_body[:300]}")
            if status == 400 and thinking_cfg is not None:
                continue
            if status == 404:
                last_err = f"Model {model} not found"
                _model_cooldowns[model] = time.monotonic() + 300.0
                break
            if status in (500, 502, 503, 504):
                last_err = f"Gemini overloaded (HTTP {status})"
                _model_cooldowns[model] = time.monotonic() + 180.0
                break
            if status == 429:
                last_err = "Rate limit hit (429)"
                _model_cooldowns[model] = time.monotonic() + 180.0
                break
            if status in (401, 403):
                raise RuntimeError("Invalid Gemini API key")
            raise RuntimeError(f"Gemini error HTTP {status}")

    raise RuntimeError(last_err or "No compatible Gemini model found")


def transcribe_with_gemini(wav_bytes: bytes, cfg: dict) -> tuple[str, str]:
    b64_audio = base64.b64encode(wav_bytes).decode("ascii")
    sys_prompt = cfg.get("system_prompt") or DEFAULT_DICTATE_PROMPT
    user_parts = [
        {"text": "Convert this voice recording into the final cleaned text to paste:"},
        {"inlineData": {"mimeType": "audio/wav", "data": b64_audio}},
    ]
    return _call_gemini_multimodal(cfg, "model", sys_prompt, user_parts, temperature=0.1)


def write_for_me_with_gemini(
    wav_bytes: bytes,
    win_title: str,
    screen_jpeg: bytes | None,
    cfg: dict,
    temperature: float = 0.4,
) -> tuple[str, str]:
    b64_audio = base64.b64encode(wav_bytes).decode("ascii")
    sys_prompt = cfg.get("write_system_prompt") or DEFAULT_WRITE_PROMPT
    ctx_line = f"Active app/window: {win_title or 'Unknown'}. Screenshot (if attached) followed by the user's spoken request."
    user_parts = [{"text": ctx_line}]
    if screen_jpeg:
        user_parts.append({
            "inlineData": {
                "mimeType": "image/jpeg",
                "data": base64.b64encode(screen_jpeg).decode("ascii"),
            }
        })
    user_parts.append({"inlineData": {"mimeType": "audio/wav", "data": b64_audio}})

    schema = {
        "type": "OBJECT",
        "properties": {
            "instruction": {"type": "STRING"},
            "draft": {"type": "STRING"},
        },
        "required": ["instruction", "draft"],
    }
    raw_text, used_model = _call_gemini_multimodal(
        cfg, "write_model", sys_prompt, user_parts, temperature=temperature, response_schema=schema
    )
    if not raw_text:
        return "", used_model
    try:
        parsed = json.loads(raw_text)
        draft = (parsed.get("draft") or "").strip()
        log(f"WriteForMe instruction={parsed.get('instruction')!r} -> draft={draft!r}")
        return draft, used_model
    except Exception:
        return raw_text.strip(), used_model


def write_for_me_with_basalt(
    wav_bytes: bytes,
    win_title: str,
    screen_jpeg: bytes | None,
    cfg: dict,
    temperature: float = 0.4,
) -> tuple[str, str]:
    instruction, _ = transcribe_with_gemini(wav_bytes, cfg)
    if not instruction:
        return "", "basalt"
    with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=2) as r:
        h = json.loads(r.read().decode("utf-8"))
    model_id = h.get("model") or "qwen4-swift"

    sys_prompt = cfg.get("write_system_prompt") or DEFAULT_WRITE_PROMPT
    vocab = cfg.get("custom_vocabulary") or []
    if vocab:
        sys_prompt += "\n\nCustom vocabulary: " + ", ".join(vocab) + "."

    content = [
        {"type": "text", "text": f"Active window: {win_title or 'Unknown'}\nUser instruction: {instruction}"}
    ]
    if screen_jpeg:
        content.append({
            "type": "image_url",
            "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(screen_jpeg).decode("ascii")
            },
        })

    payload = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": content},
        ],
        "max_tokens": 1024,
        "reasoning_effort": "none",
        "temperature": temperature,
    }
    req = urllib.request.Request(
        BASALT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    text = (res["choices"][0]["message"]["content"] or "").strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("draft"):
            text = str(parsed["draft"]).strip()
    except Exception:
        pass
    return text, f"basalt/{model_id}"


# ---------------------------------------------------------------------------
# Tray Icon Generator (warm Claude terracotta badge)
# ---------------------------------------------------------------------------
def ensure_claude_icon() -> Image.Image:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Warm Claude terracotta rounded square
    d.rounded_rectangle((16, 16, size - 16, size - 16), radius=60, fill=(217, 119, 87, 255))
    # 5 crisp white centered waveform bars
    bars = [58, 108, 148, 108, 58]
    bw = 22
    gap = 38
    cx = size // 2
    cy = size // 2
    start_x = cx - ((len(bars) - 1) * gap) // 2
    for i, bh in enumerate(bars):
        bx = start_x + i * gap
        d.rounded_rectangle(
            (bx - bw // 2, cy - bh // 2, bx + bw // 2, cy + bh // 2),
            radius=bw // 2,
            fill=(250, 249, 245, 255),
        )
    try:
        img.save(ICON_PATH, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except Exception:
        pass
    return img


# ---------------------------------------------------------------------------
# Main Application Controller
# ---------------------------------------------------------------------------
class RamblerApp:
    def __init__(self):
        self.cfg = load_config()
        self.ui_queue: queue.Queue = queue.Queue()
        self.recording = False
        self.recording_mode = "dictate"
        self.recording_keys: list[str] = []
        self.recording_monitor: MonitorInfo = get_cursor_monitor_info()
        self.processing = False
        self.audio_chunks: list[np.ndarray] = []
        self.rec_start = 0.0
        self.stream = None
        self.lock = threading.Lock()
        self.tray_icon = None
        self.kb_listener = None
        self.running = True

        self.held_keys: set[str] = set()
        self.other_key_pressed = False
        self.pill_shown_for_rec = False
        self.pending_write_ctx = (0, "", None)
        self.last_write_payload: tuple[bytes, str, bytes | None] | None = None

        self.recorder = HotkeyRecorder()
        self.active_draft_card: DraftCard | None = None
        self.settings_win: SettingsWindow | None = None

        self.root = ctk.CTk()
        self.root.withdraw()
        self.pill = FloatingPill(self.root)

    # ------------------------------------------------------------------
    # Settings callbacks & utilities
    # ------------------------------------------------------------------
    def has_api_key(self) -> bool:
        return bool(get_api_key(self.cfg))

    def get_api_key_value(self) -> str:
        return get_api_key(self.cfg)

    def update_setting(self, key: str, value) -> None:
        self.cfg[key] = value
        save_config(self.cfg)
        self._refresh_tray_menu()

    def set_hotkey_binding(self, target: str, keys: list[str]) -> tuple[bool, str | None]:
        norm = normalize_keys(keys)
        if not norm:
            return False, "No keys detected."
        other_key = "write_hotkey" if target == "hotkey" else "hotkey"
        other_binding = parse_hotkey(self.cfg.get(other_key), ["shift_r"] if other_key == "write_hotkey" else ["ctrl_r"])
        if norm == other_binding:
            return False, f"Conflict: {format_hotkey(norm)} is already assigned to the other action."
        self.cfg[target] = norm
        save_config(self.cfg)
        self._refresh_tray_menu()
        return True, None

    def start_hotkey_recording(self, target: str) -> None:
        self.recorder.start(
            target=target,
            on_finish=lambda t, keys: self.ui_queue.put(("hk_recorded", (t, keys))),
            on_cancel=lambda t: self.ui_queue.put(("hk_cancelled", t)),
            on_preview=lambda t, keys: self.ui_queue.put(("hk_preview", (t, keys))),
        )

    def cancel_hotkey_recording(self) -> None:
        self.recorder.cancel()

    def verify_and_save_api_key(self, key: str) -> tuple[bool, str]:
        try:
            models = list_flash_lite_models(key)
            self.cfg["api_key"] = key
            if models:
                preferred = None
                for pat in ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
                    if pat in models:
                        preferred = pat
                        break
                if not preferred:
                    preferred = models[-1]
                self.cfg["model"] = preferred
                self.cfg["write_model"] = preferred
                self.cfg["fallback_models"] = list(dict.fromkeys([preferred] + models))
            save_config(self.cfg)
            self._refresh_tray_menu()
            gemini_client.prewarm_async()
            return True, f"Verified! Ready with {self.cfg['model']}."
        except urllib.error.HTTPError as e:
            return False, f"Key rejected (HTTP {e.code}). Check the key and try again."
        except Exception as e:
            return False, f"Connection error: {e}"

    def list_input_devices(self) -> list[str]:
        names: list[str] = []
        try:
            hostapis = sd.query_hostapis()
            wasapi_idx = next((i for i, h in enumerate(hostapis) if "WASAPI" in h.get("name", "")), None)
            devices = sd.query_devices()
            # Prefer WASAPI devices if available, otherwise MME/all
            for dev in devices:
                if dev.get("max_input_channels", 0) > 0:
                    if wasapi_idx is not None and dev.get("hostapi") != wasapi_idx:
                        continue
                    nm = str(dev.get("name", "")).strip()
                    if nm and nm not in names:
                        names.append(nm)
            if not names:
                for dev in devices:
                    if dev.get("max_input_channels", 0) > 0:
                        nm = str(dev.get("name", "")).strip()
                        if nm and nm not in names:
                            names.append(nm)
        except Exception as e:
            log(f"Audio device enum failed: {e}")
        return names

    def _resolve_mic_device(self):
        wanted = (self.cfg.get("mic_device") or "").strip()
        if not wanted:
            return None
        try:
            hostapis = sd.query_hostapis()
            wasapi_idx = next((i for i, h in enumerate(hostapis) if "WASAPI" in h.get("name", "")), None)
            devices = sd.query_devices()
            # Exact WASAPI match first
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0 and dev.get("name", "").strip() == wanted:
                    if wasapi_idx is None or dev.get("hostapi") == wasapi_idx:
                        return idx
            # Any hostapi match fallback
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0 and dev.get("name", "").strip() == wanted:
                    return idx
        except Exception:
            pass
        return None

    def is_startup_enabled(self) -> bool:
        return STARTUP_LNK.exists()

    def set_startup_enabled(self, enabled: bool) -> None:
        try:
            if enabled:
                if VBS_PATH.exists():
                    ps = (
                        "$ws = New-Object -ComObject WScript.Shell; "
                        f"$s = $ws.CreateShortcut('{STARTUP_LNK}'); "
                        f"$s.TargetPath = '{VBS_PATH}'; "
                        f"$s.WorkingDirectory = '{APP_DIR}'; "
                        f"$s.IconLocation = '{ICON_PATH},0'; "
                        "$s.Save()"
                    )
                    subprocess.run(
                        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                        check=False,
                        creationflags=0x08000000,
                    )
            else:
                if STARTUP_LNK.exists():
                    STARTUP_LNK.unlink()
        except Exception as e:
            log(f"Startup toggle failed: {e}")

    def read_recent_history(self, limit: int = 30) -> list[tuple[str, str, str, str]]:
        if not HISTORY_PATH.exists():
            return []
        try:
            lines = [ln.strip() for ln in HISTORY_PATH.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        except Exception:
            return []
        out = []
        pat = re.compile(r"^\[([^\]]+)\]\s+\(([^,]+),\s*([^)]+)\)\s*(.*)$")
        for ln in reversed(lines[-limit:]):
            m = pat.match(ln)
            if m:
                out.append((m.group(1), m.group(2), m.group(3), m.group(4)))
            else:
                out.append(("", "Dictate", "", ln))
        return out

    def clear_history(self) -> None:
        try:
            HISTORY_PATH.write_text("", encoding="utf-8")
        except Exception:
            pass

    def open_history_file(self) -> None:
        if not HISTORY_PATH.exists():
            HISTORY_PATH.write_text("", encoding="utf-8")
        subprocess.Popen(["notepad.exe", str(HISTORY_PATH)])

    def copy_to_clipboard(self, text: str) -> None:
        set_clipboard_text(text)

    def open_settings(self, tab: str = "quick_write") -> None:
        if self.settings_win and not self.settings_win._closed:
            self.settings_win.bring_to_front(tab)
            return
        self.settings_win = SettingsWindow(self.root, self, initial_tab=tab, icon_path=ICON_PATH)

    def on_settings_closed(self) -> None:
        self.settings_win = None

    # ------------------------------------------------------------------
    # Generalized Hotkey Matching & Recording Lifecycle
    # ------------------------------------------------------------------
    def _get_dictate_keys(self) -> list[str]:
        return parse_hotkey(self.cfg.get("hotkey"), ["ctrl_r"])

    def _get_write_keys(self) -> list[str]:
        return parse_hotkey(self.cfg.get("write_hotkey"), ["shift_r"])

    def _audio_callback(self, indata, frames, time_info, status):
        if not self.recording:
            return
        chunk = indata.copy()
        self.audio_chunks.append(chunk)
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / 32768.0
        if not self.pill_shown_for_rec:
            delay = float(self.cfg.get("shift_hold_delay_sec", 0.22))
            if (time.monotonic() - self.rec_start) >= delay and not self.other_key_pressed:
                self.pill_shown_for_rec = True
                self.ui_queue.put(("listening", (self.recording_mode, self.recording_monitor)))
        if self.pill_shown_for_rec:
            self.ui_queue.put(("level", rms))

    def _start_recording(self, mode: str, binding: list[str], defer_pill: bool = False):
        if not get_api_key(self.cfg):
            mon = get_cursor_monitor_info()
            self.ui_queue.put(("error", ("Set Gemini API key in Settings", mon)))
            self.ui_queue.put(("open_settings", "models"))
            return
        self.recording = True
        self.recording_mode = mode
        self.recording_keys = list(binding)
        self.recording_monitor = get_cursor_monitor_info()
        self.other_key_pressed = False
        self.pill_shown_for_rec = not defer_pill
        self.audio_chunks = []
        self.rec_start = time.monotonic()

        if mode == "write":
            self.pending_write_ctx = get_active_window_info()
        else:
            self.pending_write_ctx = (0, "", None)

        gemini_client.prewarm_async()
        try:
            sr = int(self.cfg.get("sample_rate", 16000))
            dev = self._resolve_mic_device()
            self.stream = sd.InputStream(
                samplerate=sr,
                channels=1,
                dtype="int16",
                blocksize=int(sr * 0.03),
                device=dev,
                callback=self._audio_callback,
            )
            self.stream.start()
            if not defer_pill:
                self.ui_queue.put(("listening", (mode, self.recording_monitor)))
        except Exception as e:
            log(f"Mic start error: {e}")
            self.recording = False
            self.stream = None
            self.ui_queue.put(("error", (f"Mic error: {e}", self.recording_monitor)))

    def _cancel_recording_locked(self):
        self.recording = False
        stream = self.stream
        self.stream = None
        self.audio_chunks = []
        if stream is not None:
            threading.Thread(target=self._close_stream_async, args=(stream,), daemon=True).start()
        self.ui_queue.put(("hide", None))

    def _on_key_press(self, key):
        kname = key_to_name(key)
        if not kname:
            return
        if self.recorder.active:
            self.recorder.on_press(kname)
            return

        if kname == "esc" and self.active_draft_card and not self.active_draft_card._closed:
            self.ui_queue.put(("close_draft_card", None))
            return

        self.held_keys.add(kname)
        with self.lock:
            dictate_keys = self._get_dictate_keys()
            write_keys = self._get_write_keys()

            if self.recording:
                # Upgrade from a 1-key recording to a 2+-key combo if user adds the 2nd key immediately
                if (
                    self.recording_mode == "dictate"
                    and len(write_keys) > len(dictate_keys)
                    and set(write_keys).issubset(self.held_keys)
                    and (time.monotonic() - self.rec_start) < 0.35
                ):
                    self._cancel_recording_locked()
                    self._start_recording("write", write_keys, defer_pill=False)
                    return
                if (
                    self.recording_mode == "write"
                    and len(dictate_keys) > len(write_keys)
                    and set(dictate_keys).issubset(self.held_keys)
                    and (time.monotonic() - self.rec_start) < 0.35
                ):
                    self._cancel_recording_locked()
                    self._start_recording("dictate", dictate_keys, defer_pill=False)
                    return

                # Single-modifier typing guard (e.g., Shift+A, Ctrl+C, Alt+Tab cancels immediately!)
                if is_single_modifier(self.recording_keys) and kname not in self.recording_keys:
                    self.other_key_pressed = True
                    self._cancel_recording_locked()
                return

            if self.processing:
                return

            # Prioritize longer combos first so e.g. Right Ctrl + Right Alt beats Right Ctrl
            candidates = sorted(
                [("write", write_keys), ("dictate", dictate_keys)],
                key=lambda item: len(item[1]),
                reverse=True,
            )
            for mode, keys_req in candidates:
                if kname in keys_req and set(keys_req).issubset(self.held_keys):
                    # If single-modifier, ensure no OTHER unrelated keys are already held
                    if is_single_modifier(keys_req) and len(self.held_keys) > 1:
                        continue
                    defer = is_single_shift(keys_req)
                    self._start_recording(mode, keys_req, defer_pill=defer)
                    return

    def _close_stream_async(self, stream):
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass

    def _on_key_release(self, key):
        kname = key_to_name(key)
        if not kname:
            return
        if self.recorder.active:
            self.recorder.on_release(kname)
            return

        self.held_keys.discard(kname)
        with self.lock:
            if not self.recording:
                return
            if kname not in self.recording_keys:
                return

            mode = self.recording_mode
            mon = self.recording_monitor
            cancelled_by_typing = self.other_key_pressed
            self.recording = False
            duration = time.monotonic() - self.rec_start
            stream = self.stream
            self.stream = None
            chunks = self.audio_chunks
            self.audio_chunks = []
            write_ctx = self.pending_write_ctx

        if stream is not None:
            threading.Thread(target=self._close_stream_async, args=(stream,), daemon=True).start()

        min_dur = float(self.cfg.get("min_duration_sec", 0.25))
        if cancelled_by_typing or duration < min_dur or not chunks:
            self.ui_queue.put(("hide", None))
            return

        samples = np.concatenate(chunks, axis=0).reshape(-1)
        if int(np.max(np.abs(samples))) < 60:
            self.ui_queue.put(("hide", None))
            return

        self.processing = True
        self.ui_queue.put(("processing", (mode, mon)))
        threading.Thread(
            target=self._process_audio, args=(samples, mode, write_ctx, mon), daemon=True
        ).start()

    def _process_audio(self, samples: np.ndarray, mode: str, write_ctx: tuple, mon: MonitorInfo):
        t0 = time.monotonic()
        try:
            sr = int(self.cfg.get("sample_rate", 16000))
            trimmed = trim_silence(samples, sr)
            wav_bytes = build_wav_bytes(trimmed, sr)

            if mode == "write":
                hwnd, title, bbox = write_ctx
                screen_jpeg = None
                if self.cfg.get("write_include_screen", True):
                    screen_jpeg = capture_window_jpeg(bbox)
                self.last_write_payload = (wav_bytes, title, screen_jpeg)
                backend = self.cfg.get("write_backend", "gemini")
                if backend == "basalt":
                    text, used_model = write_for_me_with_basalt(wav_bytes, title, screen_jpeg, self.cfg)
                else:
                    text, used_model = write_for_me_with_gemini(wav_bytes, title, screen_jpeg, self.cfg)
                elapsed = time.monotonic() - t0
                if not text:
                    self.ui_queue.put(("hide", None))
                    return
                self._append_history(f"WRITE:{used_model}", elapsed, text)
                if self.cfg.get("write_preview_card", True):
                    self.ui_queue.put(("hide", None))
                    self.ui_queue.put(("draft_card", (text, title, elapsed, hwnd, mon)))
                else:
                    paste_text_at_cursor(
                        text,
                        restore_clipboard=bool(self.cfg.get("restore_clipboard", True)),
                        target_hwnd=hwnd,
                    )
                    self.ui_queue.put(("inserted", mon))
            else:
                text, used_model = transcribe_with_gemini(wav_bytes, self.cfg)
                elapsed = time.monotonic() - t0
                if not text:
                    self.ui_queue.put(("hide", None))
                    return
                paste_text_at_cursor(
                    text, restore_clipboard=bool(self.cfg.get("restore_clipboard", True))
                )
                self._append_history(used_model, elapsed, text)
                self.ui_queue.put(("inserted", mon))
        except Exception as e:
            log(f"Processing failed ({mode}): {e}")
            self.ui_queue.put(("error", (str(e), mon)))
        finally:
            self.processing = False

    def _regenerate_draft(self, card: DraftCard) -> None:
        payload = self.last_write_payload
        if not payload:
            card.finish_regenerate_error("No audio cached")
            return
        wav_bytes, title, screen_jpeg = payload

        def _worker():
            t0 = time.monotonic()
            try:
                backend = self.cfg.get("write_backend", "gemini")
                if backend == "basalt":
                    text, used_model = write_for_me_with_basalt(
                        wav_bytes, title, screen_jpeg, self.cfg, temperature=0.7
                    )
                else:
                    text, used_model = write_for_me_with_gemini(
                        wav_bytes, title, screen_jpeg, self.cfg, temperature=0.7
                    )
                elapsed = time.monotonic() - t0
                if text:
                    self._append_history(f"WRITE:{used_model}", elapsed, text)
                    self.ui_queue.put(("draft_regen_ok", (card, text, elapsed)))
                else:
                    self.ui_queue.put(("draft_regen_err", (card, "Empty draft")))
            except Exception as e:
                log(f"Regenerate failed: {e}")
                self.ui_queue.put(("draft_regen_err", (card, str(e))))

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_draft_insert(self, text: str, target_hwnd: int, restore_clip: bool, mon: MonitorInfo) -> None:
        def _paste():
            time.sleep(0.06)
            paste_text_at_cursor(text, restore_clipboard=restore_clip, target_hwnd=target_hwnd)
            self.ui_queue.put(("inserted", mon))
        threading.Thread(target=_paste, daemon=True).start()

    def _handle_draft_copy(self, text: str, mon: MonitorInfo) -> None:
        set_clipboard_text(text)
        self.ui_queue.put(("done", ("Copied to clipboard", mon)))

    def _append_history(self, tag: str, elapsed: float, text: str):
        try:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(HISTORY_PATH, "a", encoding="utf-8") as f:
                f.write(f"[{ts}] ({tag}, {elapsed:.2f}s) {text}\n")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Clean Minimal System Tray Menu (Claude Desktop Style)
    # ------------------------------------------------------------------
    def _build_menu(self) -> pystray.Menu:
        hk_label = format_hotkey(self.cfg.get("hotkey"), ["ctrl_r"])
        whk_label = format_hotkey(self.cfg.get("write_hotkey"), ["shift_r"])
        key_ok = bool(get_api_key(self.cfg))
        status_text = (
            f"Dictate: {hk_label}  •  Write: {whk_label}"
            if key_ok
            else "Setup Needed — Open Settings"
        )
        return pystray.Menu(
            pystray.MenuItem(status_text, lambda: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Open Settings...",
                lambda icon, item: self.ui_queue.put(("open_settings", "quick_write")),
                default=True,
            ),
            pystray.MenuItem(
                "Custom Dictionary...",
                lambda icon, item: self.ui_queue.put(("open_settings", "dictionary")),
            ),
            pystray.MenuItem(
                "History...",
                lambda icon, item: self.ui_queue.put(("open_settings", "history")),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Reload Config", lambda icon, item: self._reload_config()),
            pystray.MenuItem("Exit", lambda icon, item: self.ui_queue.put(("quit", None))),
        )

    def _reload_config(self):
        self.cfg = load_config()
        self._refresh_tray_menu()
        self.ui_queue.put(("done", ("Config reloaded", get_cursor_monitor_info())))

    def _refresh_tray_menu(self):
        if self.tray_icon:
            hk_label = format_hotkey(self.cfg.get("hotkey"), ["ctrl_r"])
            whk_label = format_hotkey(self.cfg.get("write_hotkey"), ["shift_r"])
            self.tray_icon.title = f"Rambler ({hk_label} • {whk_label})"
            self.tray_icon.menu = self._build_menu()
            try:
                self.tray_icon.update_menu()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Main UI Loop (~35fps when animating, minimal idle cost)
    # ------------------------------------------------------------------
    def _poll_ui(self):
        while True:
            try:
                ev, val = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            if ev == "listening":
                mode, mon = val
                self.pill.show_listening(mode, monitor=mon)
            elif ev == "level":
                self.pill.update_level(val)
            elif ev == "processing":
                mode, mon = val
                self.pill.show_processing(mode, monitor=mon)
            elif ev == "inserted":
                self.pill.show_inserted(monitor=val)
            elif ev == "done":
                msg, mon = val
                self.pill.show_done(msg, monitor=mon)
            elif ev == "error":
                msg, mon = val
                self.pill.show_error(msg, monitor=mon)
            elif ev == "hide":
                self.pill.hide()
            elif ev == "open_settings":
                self.open_settings(val or "quick_write")
            elif ev == "hk_preview":
                target, keys = val
                if self.settings_win and not self.settings_win._closed:
                    self.settings_win.on_hotkey_preview(target, keys)
            elif ev == "hk_recorded":
                target, keys = val
                ok, err = self.set_hotkey_binding(target, keys)
                if self.settings_win and not self.settings_win._closed:
                    self.settings_win.on_hotkey_recorded(target, keys, error_msg=None if ok else err)
            elif ev == "hk_cancelled":
                if self.settings_win and not self.settings_win._closed:
                    self.settings_win.on_hotkey_cancelled(val)
            elif ev == "draft_card":
                text, title, elapsed, hwnd, mon = val
                if self.active_draft_card:
                    self.active_draft_card.close()
                self.active_draft_card = DraftCard(
                    self.root,
                    draft_text=text,
                    win_title=title,
                    elapsed=elapsed,
                    target_hwnd=hwnd,
                    restore_clipboard=bool(self.cfg.get("restore_clipboard", True)),
                    monitor=mon,
                    on_insert=self._handle_draft_insert,
                    on_copy=self._handle_draft_copy,
                    on_regenerate=self._regenerate_draft,
                )
            elif ev == "draft_regen_ok":
                card, text, elapsed = val
                card.update_draft(text, elapsed)
            elif ev == "draft_regen_err":
                card, msg = val
                card.finish_regenerate_error(msg)
            elif ev == "close_draft_card":
                if self.active_draft_card:
                    self.active_draft_card.close()
                    self.active_draft_card = None
            elif ev == "quit":
                self.shutdown()
                return

        self.pill.tick()
        if self.running:
            self.root.after(28, self._poll_ui)

    def shutdown(self):
        self.running = False
        if self.kb_listener:
            try:
                self.kb_listener.stop()
            except Exception:
                pass
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        try:
            self.pill.destroy()
        except Exception:
            pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self):
        tray_img = ensure_claude_icon()
        hk_label = format_hotkey(self.cfg.get("hotkey"), ["ctrl_r"])
        whk_label = format_hotkey(self.cfg.get("write_hotkey"), ["shift_r"])
        self.tray_icon = pystray.Icon(
            "RamblerDictate",
            tray_img,
            f"Rambler ({hk_label} • {whk_label})",
            self._build_menu(),
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

        self.kb_listener = keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )
        self.kb_listener.daemon = True
        self.kb_listener.start()

        if not get_api_key(self.cfg):
            self.root.after(350, lambda: self.open_settings("models"))
        else:
            gemini_client.prewarm_async()
            self.ui_queue.put(("done", (f"Ready • {hk_label} / {whk_label}", get_cursor_monitor_info())))

        self.root.after(28, self._poll_ui)
        self.root.mainloop()


def main():
    mutex = acquire_single_instance_mutex()
    if mutex is None:
        sys.exit(0)
    try:
        log("Rambler Dictate v3 starting")
        RamblerApp().run()
    except Exception as e:
        log(f"Fatal error: {e}")
        raise
    finally:
        try:
            kernel32.ReleaseMutex(mutex)
            kernel32.CloseHandle(mutex)
        except Exception:
            pass


if __name__ == "__main__":
    main()
