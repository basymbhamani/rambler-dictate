# Rambler Dictate

A lightweight, silent Windows 11 system tray app for **ultra-fast voice dictation** and **context-aware "Write for me" drafting** — combining Google Rambler-style self-correction cleanup with a Claude Desktop Quick Write-inspired UI.

Runs at **0 MB VRAM** (~70 MB RAM) using Google AI Studio's free Gemini Flash-Lite tier (~0.8–1.4s turnaround via pre-warmed HTTPS keep-alive), with an optional **Local Basalt LLM** backend for private drafting.

## Features

- **Hotkey 1 — Dictate (default: Hold `Right Ctrl`)**
  - Removes filler words (*um, uh, like*) and handles mid-sentence self-corrections (*"actually..."*, *"never mind..."*, *"scratch that..."*).
  - Pastes directly at your active cursor and restores your previous clipboard automatically.
- **Hotkey 2 — Write for Me (default: Hold `Right Shift`)**
  - Captures your active window context (optional screenshot + window title) and drafts ready-to-send replies, texts, or emails directly in 1st/2nd person.
  - Opens a sleek **Floating Draft Card** where you can edit, **Copy**, **Regenerate**, or **Insert** (`Ctrl+Enter` to insert, `Esc` to dismiss).
  - Smart single-modifier guard prevents false triggers when typing capital letters (`Shift+A`) or keyboard shortcuts.
- **Multi-Monitor Aware**
  - Both the per-pixel antialiased floating waveform pill (`UpdateLayeredWindow`) and the Floating Draft Card automatically appear on whichever monitor your cursor is currently on.
- **Claude-Style Settings Window** (double-click the tray icon)
  - **Interactive Hotkey Recorder:** Click *Record Hotkey* and press any key or key combo (distinguishes Left vs. Right `Shift`, `Ctrl`, and `Alt`).
  - **Custom Dictionary:** Tag-chip manager for names, jargon, and technical spellings.
  - **Models & Audio:** API key manager, separate Dictate / Write-for-Me model pickers, Gemini vs. Local Basalt toggle, and microphone device selector.
  - **History & Startup:** Searchable recent dictation history with 1-click copy, plus a *Launch on Windows Startup* toggle.

## Quick Start (Windows 10 / 11 — x64 & ARM64)

### Option 1: One-Click Universal Installer (Recommended)
1. Download **`RamblerDictate-Setup.exe`** from the [latest release](https://github.com/basymbhamani/rambler-dictate/releases/latest) (universal **x64 & ARM64 / Snapdragon** build).
2. Run it — it auto-detects your Windows architecture (`x64` or `ARM64`), detects existing **Python 3.11+** (or downloads & installs the matching **Python 3.12** `amd64` / `arm64` build silently if missing), creates an isolated `.venv` with native wheels, and adds your Start Menu shortcut.
3. Double-click the terracotta waveform icon in your system tray → **Models & Audio** → paste a free API key from [Google AI Studio](https://aistudio.google.com/apikey) → **Save & Verify**.

### Option 2: From Source / Zip
1. Install **Python 3.11+** (tested on Python 3.12).
2. Clone this repo or download the source zip:
   ```powershell
   git clone https://github.com/basymbhamani/rambler-dictate.git
   cd rambler-dictate
   .\install.ps1
   ```
3. Launch **Rambler Dictate** from the Start Menu (or double-click `RamblerDictate.vbs`).

## Configuration

Your personal settings and API key are saved locally in `config.json` (gitignored). See `config.example.json` for all available keys.

## License

MIT
