# Agy-chan

A lightweight floating desktop client for **ACP-compatible AI agents** (`agy`, **Claude Code**, **Codex CLI**, **OpenCode**, **Cursor**, **DeepSeek Harness**, and custom agents) with customizable anime mascots, built with **PyQt6** for **Windows 10/11** and **Linux (Wayland/Hyprland)**.

![version](https://img.shields.io/badge/version-0.0.3-7c6cff?style=flat-square)
![python](https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square)
![pyqt6](https://img.shields.io/badge/UI-PyQt6-41cd52?style=flat-square)
![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20%7C%20Linux%20(Hyprland)-56ccf2?style=flat-square)
![license](https://img.shields.io/badge/license-GPL--3.0-f29bd4?style=flat-square)
![vibe-coded](https://img.shields.io/badge/vibe--coded-with%20AI-ffd166?style=flat-square)

<div align="center">
<table>
  <tr>
    <td align="center"><img src="sprites/agy-chan-sit_idle.png" width="96" alt="sit_idle"><br><sub>Sitting in the corner</sub></td>
    <td align="center"><img src="sprites/agy-chan-rest_phone.png" width="96" alt="rest_phone"><br><sub>Scrolling her phone</sub></td>
    <td align="center"><img src="sprites/agy-chan-peek_down.png" width="96" alt="peek_down"><br><sub>Peeking at chat</sub></td>
    <td align="center"><img src="sprites/agy-chan-peek_think.png" width="96" alt="peek_think"><br><sub>Thinking</sub></td>
    <td align="center"><img src="sprites/agy-chan-peek_happy_wave.png" width="96" alt="peek_happy_wave"><br><sub>Calling / done!</sub></td>
  </tr>
</table>
<br>
<img src="assets/chat_preview.png" width="300" alt="Agy-chan live chat preview">
</div>

---

## Honestly: 100% Vibe-Coded

This project is **vibe-coded with AI from start to finish** — from the concept and mascot sprites to the PyQt6 UI, the Windows port, and all the glue around it. **Even this Git repository itself** (its layout, README, license, commits, and release) was completely put together by AI.

- Originally built "just for myself" on **Linux (Wayland / Hyprland)**.
- Later ported the exact same way to **Windows 10/11**.
- Current version is **`0.0.3`** (early alpha): it works and looks cute, but it's an experimental pet project — expect rough edges and occasional quirks.

---

## How It Works

```text
┌──────────────────────────────────────────────────────────┐
│  agy_chan.py (PyQt6 GUI)                                 │
│  • MascotWindow (corner mascot)                          │
│  • ChatWindow + PeekStage (chat + peeking mascot)        │
│  • QLocalServer (single instance + --toggle/--show/--quit)│
└───────────────────────────┬──────────────────────────────┘
                            │ JSON-RPC 2.0 (stdin / stdout)
                            ▼
                 ┌────────────────────┐
                 │      agy acp       │  ← Antigravity CLI
                 └──────────┬─────────┘
                            │
                            ▼
              Antigravity Models (cloud)
```

1. **Single-instance & fast toggle:** on startup, the app listens on a `QLocalServer` socket. Running `agy_chan.py --toggle`, `--show`, or `--quit` forwards the command to the running instance instead of spawning duplicates.
2. **Agent communication (`AcpClient`):** spawns `agy acp` in the background and talks over ACP (JSON-RPC via stdio) — receiving streamed replies, tool call updates, permission prompts, model lists, and modes.
3. **Platform backends:**
   - **Windows 10/11:** layered transparent always-on-top windows (`WA_TranslucentBackground`, `WindowStaysOnTopHint`), global hotkey via Win32 `RegisterHotKey`, system tray (`QSystemTrayIcon`) with startup registry toggle (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`), and native screen capture via `QScreen.grabWindow(0)`.
   - **Linux (Wayland / Hyprland):** 10×10 anchor + `xdg_popup` with `wl_surface` input mask (`setMask`), Hyprland IPC window dragging/positioning, and `grim` screenshots.

---

## Features

- **Collapsed corner mascot:** sits in a screen corner, blinks, pulls out her phone, nods off, and falls asleep (with dream bubbles and `Zzz`).
- **Peeking chat:** click the mascot to open a compact chat window while she peeks over the top edge and tracks the conversation.
- **Live reactions:** thinks with sparkles or a thought cloud while the agent works, celebrates when done, and calls/waves (`Need OK!`, `Question!`) when waiting on you.
- **Multi-agent ACP support:** switch live between **Antigravity (`agy acp`)**, **Claude Code**, **Codex CLI**, **OpenCode**, **Cursor Agent**, **DeepSeek Harness**, or your own `custom_agents` entries in `config.json`, with automatic capability detection (`images`, `history`, `configOptions`).
- **Mascot packs & themes (`♡` / right-click):** switch between built-in mascots (`Agy-chan`, `GPT-chan`, `Claude-chan`, `Cyber-chan`) or drop your own 12-PNG pack into [mascots/](mascots/) or `~/.config/agy-chan/mascots/`.
- **Models, modes & history:** switch models and agent modes right from the header, browse recent sessions, view Markdown responses, tool cards, and interactive permission prompts.
- **Custom persona (`♡`):** optional warm Agy-chan behavior prompt with an inline ON/OFF toggle and custom system prompt editor saved in `config.json`.
- **Screen sharing (`📷`):** briefly hides the chat/mascot, captures the active screen as JPEG, and attaches it to your prompt.
- **Remembered position & hotkeys:** remembers where you dragged the window between open/close; the `↘` button resets it to the default corner.
  - Windows: `Win + Shift + A` (or `Ctrl + Alt + A` fallback if taken) + system tray controls.
  - Hyprland: `SUPER + SHIFT + A`.

---

## Setup & Usage

### Requirements
- **Python 3.11+** and **PyQt6** (`pip install -r requirements.txt`)
- **Antigravity CLI (`agy`)**, signed in to your Google account

### Windows 10 / 11

1. Install **Antigravity CLI (`agy`)** in PowerShell:
   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   ```
   Run `agy` once if you need to sign in (if you are already signed in to the Antigravity desktop app, the CLI usually picks up your session automatically).

2. Clone the repository and run the setup script:
   ```powershell
   git clone https://github.com/Noobik12310/agy-chan.git
   cd agy-chan
   powershell -ExecutionPolicy Bypass -File .\install_windows.ps1
   ```
   The script verifies/installs `PyQt6`, generates an `.ico` in `%LOCALAPPDATA%\agy-chan`, and creates an **Agy-chan** shortcut in the Start Menu. Pass `-Autostart` to enable Windows startup and `-AutoUpdateTask` to register a Task Scheduler job running `update_windows.ps1`.

3. Launch without a console window:
   ```powershell
   pythonw agy_chan.pyw
   ```
   Or launch **Agy-chan** from the Start Menu.
   - **Global hotkey:** `Win + Shift + A` (falls back to `Ctrl + Alt + A`).
   - **System tray:** left-click toggles chat; right-click gives position reset, pose switch, **Start with Windows**, **Auto-update (main)**, **Check for updates**, and Quit.
   - **Manual/scripted update:** run `powershell -ExecutionPolicy Bypass -File .\update_windows.ps1` (supports `-CheckOnly` and `-Restart`).

### Linux (Wayland / Hyprland)

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   # plus `grim` for screenshots and `agy` CLI (https://antigravity.google/cli/install.sh)
   ```
2. Run from terminal:
   ```bash
   python3 agy_chan.py            # start (mascot in the corner)
   python3 agy_chan.py --debug    # start with verbose debug logging
   python3 agy_chan.py --toggle   # show/hide chat
   python3 agy_chan.py --show     # show chat
   python3 agy_chan.py --quit     # quit
   python3 agy_chan.py --version  # print version
   ```
3. Hyprland config: [hypr-agy-chan.lua](hypr-agy-chan.lua) targets Hyprland Lua configs (`hl.*` API). Copy it to `~/.config/hypr/config/agy_chan.lua`, update the path to `agy_chan.py` if needed, and load it in `hyprland.lua` via `require("config.agy_chan")`. If you use plain `hyprland.conf`, port the equivalent `windowrulev2` and `bind` rules manually.

---

## Risks & Limitations (`v0.0.3`)

- **The agent can run commands and edit files.** The client proxies prompts to your chosen ACP agent (defaulting `cwd` to your home directory). Always review permission prompts carefully before clicking Allow.
- **Screenshots (`📷`) capture the whole screen.** Clicking the camera button grabs your entire active display and sends a JPEG to the cloud model — don't attach screenshots if passwords, tokens, or private info are visible.
- **Early alpha `0.0.3`.** Window placement may have quirks on unusual multi-monitor layouts or fractional DPI scaling.
- **Windows hotkey reservation.** On Windows 11, `Win + Shift + A` may already be reserved by the OS — when that happens, the app automatically falls back to `Ctrl + Alt + A` (check the tray icon tooltip to see which hotkey is active).
- **GPL-3.0 license.** Chosen for compatibility with `PyQt6`'s GPLv3 license (see [LICENSE](LICENSE)).

---

## Repository Structure

| File / Directory | Description |
| --- | --- |
| [agy_chan/](agy_chan/) | Core application package (`app`, `acp_client`, `providers`, `mascots`, `ipc`, `config`, `backends/`, `ui/`) |
| [agy_chan.py](agy_chan.py) | Thin CLI entrypoint |
| [agy_chan.pyw](agy_chan.pyw) | Console-less Windows launcher |
| [install_windows.ps1](install_windows.ps1), [update_windows.ps1](update_windows.ps1) | Windows setup helper (`PyQt6`, `.ico`, Start Menu shortcut, `-Autostart`, `-AutoUpdateTask`) and standalone git fast-forward updater |
| [pyproject.toml](pyproject.toml), [requirements.txt](requirements.txt) | Packaging metadata, dependencies (`PyQt6>=6.5,<7`), pytest & ruff config |
| [tests/](tests/) | Automated offscreen unit test suite (`pytest`) |
| [sprites/](sprites/), [mascots/](mascots/) | Default PNG mascot sprites and custom mascot packs |
| [hypr-agy-chan.lua](hypr-agy-chan.lua) | Hyprland Lua window rules, autostart, and hotkey |
| [agy-chan.desktop](agy-chan.desktop), [assets/icon.png](assets/icon.png) | Linux desktop entry and app icon |
| [CHANGELOG.md](CHANGELOG.md) | Release history |
| [LICENSE](LICENSE) | GNU GPL v3.0 license |
