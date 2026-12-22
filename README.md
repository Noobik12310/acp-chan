# ACP-chan

A lightweight floating desktop client for **ACP-compatible AI agents** (**Antigravity `agy`**, **Claude Code**, **Codex CLI**, **DeepSeek Harness**, and custom agents) with customizable anime mascots, built with **PyQt6** for **Windows 10/11** and **Linux (Wayland/Hyprland)**.

![version](https://img.shields.io/badge/version-0.0.5a-7c6cff?style=flat-square)
![python](https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square)
![pyqt6](https://img.shields.io/badge/UI-PyQt6-41cd52?style=flat-square)
![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20%7C%20Linux%20(Hyprland)-56ccf2?style=flat-square)
![license](https://img.shields.io/badge/license-GPL--3.0-f29bd4?style=flat-square)
![vibe-coded](https://img.shields.io/badge/vibe--coded-with%20AI-ffd166?style=flat-square)

<div align="center">

### Meet the Mascots

<table>
  <tr>
    <th>Mascot</th>
    <th align="center">Sitting</th>
    <th align="center">Device</th>
    <th align="center">Sleeping</th>
    <th align="center">Peeking</th>
    <th align="center">Reaction</th>
  </tr>
  <tr>
    <td align="center"><b>Agy-chan</b><br><sub>Antigravity</sub></td>
    <td align="center"><img src="sprites/agy-chan-sit_idle.png" width="90" alt="Agy-chan sitting"></td>
    <td align="center"><img src="sprites/agy-chan-rest_phone.png" width="90" alt="Agy-chan phone"></td>
    <td align="center"><img src="sprites/agy-chan-sit_sleep.png" width="90" alt="Agy-chan sleeping"></td>
    <td align="center"><img src="sprites/agy-chan-peek_down.png" width="90" alt="Agy-chan peeking"></td>
    <td align="center"><img src="sprites/agy-chan-peek_happy_wave.png" width="90" alt="Agy-chan waving"></td>
  </tr>
  <tr>
    <td align="center"><b>GPT-chan</b><br><sub>ChatGPT / Codex</sub></td>
    <td align="center"><img src="mascots/codex/GPT-chan-sit_idle.png" width="90" alt="GPT-chan sitting"></td>
    <td align="center"><img src="mascots/codex/GPT-chan-rest_phone.png" width="90" alt="GPT-chan phone"></td>
    <td align="center"><img src="mascots/codex/GPT-chan-sit_sleep.png" width="90" alt="GPT-chan sleeping"></td>
    <td align="center"><img src="mascots/codex/GPT-chan-peek_down.png" width="90" alt="GPT-chan peeking"></td>
    <td align="center"><img src="mascots/codex/GPT-chan-peek_happy_wave.png" width="90" alt="GPT-chan waving"></td>
  </tr>
  <tr>
    <td align="center"><b>Claude-chan</b><br><sub>Claude Code</sub></td>
    <td align="center"><img src="mascots/claude/Claude-chan-sit_idle.png" width="90" alt="Claude-chan sitting"></td>
    <td align="center"><img src="mascots/claude/Claude-chan-rest_phone.png" width="90" alt="Claude-chan MacBook"></td>
    <td align="center"><img src="mascots/claude/Claude-chan-sit_sleep.png" width="90" alt="Claude-chan sleeping"></td>
    <td align="center"><img src="mascots/claude/Claude-chan-peek_down.png" width="90" alt="Claude-chan peeking"></td>
    <td align="center"><img src="mascots/claude/Claude-chan-peek_happy_wave.png" width="90" alt="Claude-chan waving"></td>
  </tr>
</table>

<sub>✨ <b>More anime mascots coming soon!</b> Dedicated original character art for DeepSeek-chan is planned for a future update. For now, <code>DeepSeek-chan</code> uses a color-tinted palette (with her own distinct personality), and you can also drop your own mascot pack into <code>mascots/</code>.</sub>

<br><br>

### Live Preview

<img src="assets/demo.gif" width="560" alt="ACP-chan live animations and themes">
<br>
<sub>Animated peeking, thinking, done &amp; call reactions, MacBook/phone screen glow, sleep dreams, and live themes</sub>

<br><br>

<table>
  <tr>
    <td align="center"><img src="assets/chat_preview_agy.png" width="230" alt="ACP-chan with Agy-chan (purple theme)"><br><sub><b>Agy-chan</b> · purple accent</sub></td>
    <td align="center"><img src="assets/chat_preview_gpt.png" width="230" alt="ACP-chan with GPT-chan (mint theme)"><br><sub><b>GPT-chan</b> · mint accent</sub></td>
    <td align="center"><img src="assets/chat_preview_claude.png" width="230" alt="ACP-chan with Claude-chan (terracotta theme)"><br><sub><b>Claude-chan</b> · terracotta accent</sub></td>
  </tr>
</table>

</div>

---

## Honestly: 100% Vibe-Coded

This project is **vibe-coded with AI from start to finish** — from the concept and mascot sprites to the PyQt6 UI, the Windows port, multi-agent ACP support, and all the glue around it. **Even this Git repository itself** (its layout, README, license, commits, and releases) was put together with AI.

- Originally built "just for myself" on **Linux (Wayland / Hyprland)** as **Agy-chan**.
- Ported to **Windows 10/11** and expanded into **ACP-chan** to work with any ACP-compatible coding agent and multiple anime mascots.
- Current version is **`0.0.5a`** (early alpha): it works and looks cute, but it's an experimental pet project — expect rough edges and occasional quirks.

---

## How It Works

```text
┌─────────────────────────────────────────────────────────────┐
│  acp_chan.py (PyQt6 GUI)                                    │
│  • MascotWindow (corner mascot + animations)                │
│  • ChatWindow + PeekStage (peeking mascot + dynamic theme)  │
│  • QLocalServer (single instance + --toggle/--show/--quit)  │
└──────────────────────────────┬──────────────────────────────┘
                               │ JSON-RPC 2.0 (NDJSON stdio)
                               ▼
                 ┌───────────────────────────┐
                 │  ACP Provider Registry    │
                 │  • agy acp                │
                 │  • Claude Code ACP        │
                 │  • Codex CLI ACP          │
                 │  • DeepSeek Harness ACP   │
                 │  • custom_agents          │
                 └─────────────┬─────────────┘
                               │
                               ▼
                  AI Models (cloud or local)
```

1. **Single-instance & fast toggle:** on startup, the app listens on a user-only `QLocalServer` socket. Running `acp_chan.py --toggle`, `--show`, or `--quit` forwards the command to the running instance without spawning duplicates or loading sprites.
2. **Universal ACP client (`AcpClient`):** spawns the active ACP agent CLI in the background and talks over Agent Client Protocol (JSON-RPC 2.0 via stdio) — handling streaming Markdown replies, tool cards, permission prompts, capability detection (`images`, `history`), models, modes, and `configOptions`.
3. **Platform backends:**
   - **Windows 10/11:** layered transparent always-on-top windows (`WA_TranslucentBackground`, `WindowStaysOnTopHint`), global hotkey via Win32 `RegisterHotKey`, system tray (`QSystemTrayIcon`) with startup registry toggle (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`) & built-in git auto-update, and native screen capture via `QScreen.grabWindow(0)`.
   - **Linux (Wayland / Hyprland):** 10×10 anchor + `xdg_popup` with `wl_surface` input mask (`QWindow.setMask`), Hyprland IPC window dragging/positioning, and async `grim` screenshots.

---

## Supported ACP Agents

Switch agents live from the chat header (`✦ ... → Switch agent`) or the mascot right-click menu. Model and mode choices are saved per provider in `config.json`.

| Agent | Provider ID | Command(s) | Default Mascot |
| --- | --- | --- | --- |
| **Antigravity (`agy`)** | `agy` | `agy acp` | `Agy-chan` (energetic & upbeat) |
| **Claude Code** | `claude-code` | `claude-agent-acp`, `claude-acp`, or `npx -y @agentclientprotocol/claude-agent-acp` | `Claude-chan` (mature, cozy, lightly tsundere) |
| **Codex CLI** | `codex` | `codex-acp` or `npx -y @agentclientprotocol/codex-acp` | `GPT-chan` (calm, sweet & composed) |
| **DeepSeek Harness** | `deepseek` | `dsh --profile acp`, `dsh-acp`, or `npx -y @deepseek-ai/dsh-acp` | `DeepSeek-chan` (sharp late-night coder) |
| **Custom Agents** | any | Configured via `custom_agents` in `config.json` | configurable |

Example `custom_agents` entry in `~/.config/acp-chan/config.json` (or `%APPDATA%\acp-chan\config.json`):

```json
{
  "custom_agents": [
    {
      "id": "my-agent",
      "name": "My ACP Agent",
      "command": ["my-agent-cli", "acp"],
      "default_mascot": "codex"
    }
  ]
}
```

---

## Features

- **Collapsed corner mascot:** sits in a screen corner, blinks smoothly, uses her phone or MacBook with live screen light on her face, and falls asleep (with dream bubbles and `Zzz`).
- **Peeking chat:** click the mascot to open a compact chat window while she peeks over the top edge and tracks the conversation.
- **Live reactions:** thinks with sparkles or a thought cloud while the agent works, celebrates when done, and calls/waves (`Need OK!`, `Question!`) when waiting on you.
- **Multi-agent ACP support:** switch live between any built-in or custom ACP agent with automatic capability detection (disables `📷` or `🕘` cleanly if an agent doesn't support images or history), plus optional **Auto-switch with agent** mascot syncing.
- **Project folder switcher (`📁`):** pick a working directory (`cwd`) right from the chat bar, jump back to Home (`~`), or switch between recent project folders without editing `config.json`.
- **Mascot packs & dynamic themes (`♡` / right-click):** switch between **Agy-chan**, **GPT-chan**, **Claude-chan**, and **DeepSeek-chan** — or drop your own custom pack (`pack.json` + `<prefix>-<pose>.png` or `<pose>.png`) into [mascots/](mascots/) or `~/.config/acp-chan/mascots/`. See [mascots/README.md](mascots/README.md).
- **Per-mascot personalities (`♡`):** each mascot has her own built-in personality that switches automatically with the mascot (without overwriting custom prompts), plus an inline ON/OFF toggle and editor saved in `config.json`.
- **Screen sharing & image attachments (`📷`, `Ctrl+V`, drag-and-drop):** capture the active screen as JPEG, paste images from the clipboard, or drag-and-drop local image files with an inline preview strip.
- **Remembered position & hotkeys:** remembers where you dragged the window between open/close; `↘` resets it to the default corner.
  - Windows: `Win + Shift + A` (or `Ctrl + Alt + A` fallback if reserved) + system tray controls.
  - Hyprland: `SUPER + SHIFT + A`.

---

## Setup & Usage

### Requirements
- **Python 3.11+** and **PyQt6** (`pip install -r requirements.txt`)
- At least one **ACP-compatible CLI agent** installed and signed in (e.g. `agy`, Claude Code ACP, Codex ACP, or DeepSeek Harness)

### Windows 10 / 11

1. Install at least one ACP agent (for example **Antigravity CLI (`agy`)** in PowerShell, or Node.js for `claude-code` / `codex`):
   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   ```
   Sign in once if needed (`agy` usually reuses an existing Antigravity desktop login automatically).

2. Clone the repository and run the setup script:
   ```powershell
   git clone https://github.com/Noobik12310/acp-chan.git
   cd acp-chan
   powershell -ExecutionPolicy Bypass -File .\install_windows.ps1
   ```
   The script verifies/installs `PyQt6`, generates an `.ico` in `%LOCALAPPDATA%\acp-chan`, and creates an **ACP-chan** shortcut in the Start Menu. Pass `-Autostart` to enable Windows startup and `-AutoUpdateTask` to register a Task Scheduler job running `update_windows.ps1`.

3. Launch without a console window:
   ```powershell
   pythonw acp_chan.pyw
   ```
   Or launch **ACP-chan** from the Start Menu.
   - **Global hotkey:** `Win + Shift + A` (falls back to `Ctrl + Alt + A`).
   - **System tray:** left-click toggles chat; right-click gives position reset, pose switch, **Start with Windows**, **Auto-update (main)**, **Check for updates**, and Quit.
   - **Manual/scripted update:** run `powershell -ExecutionPolicy Bypass -File .\update_windows.ps1` (supports `-CheckOnly` and `-Restart`).

### Linux (Wayland / Hyprland)

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   # plus `grim` for screenshots and your preferred ACP agent CLI (e.g. `agy`)
   ```
2. Run from terminal:
   ```bash
   python3 acp_chan.py            # start (mascot in the corner)
   python3 acp_chan.py --debug    # start with verbose debug logging
   python3 acp_chan.py --toggle   # show/hide chat
   python3 acp_chan.py --show     # show chat
   python3 acp_chan.py --quit     # quit
   python3 acp_chan.py --version  # print version
   ```
3. Hyprland config: [hypr-acp-chan.lua](hypr-acp-chan.lua) targets Hyprland Lua configs (`hl.*` API). Copy it to `~/.config/hypr/config/acp_chan.lua`, update the path to `acp_chan.py` if needed, and load it in `hyprland.lua` via `require("config.acp_chan")`. If you use plain `hyprland.conf`, port the equivalent `windowrulev2` and `bind` rules manually.

> **Upgrading from `agy-chan`:** ACP-chan automatically migrates your existing `~/.config/agy-chan/config.json` (or `%APPDATA%\agy-chan\config.json`) on first run. On Hyprland, replace your old `agy_chan.lua` window rules with [hypr-acp-chan.lua](hypr-acp-chan.lua).

---

## Risks & Limitations (`v0.0.5a`)

- **The agent can run commands and edit files.** The client proxies prompts to your chosen ACP agent (defaulting `cwd` to your home directory). Always review permission prompts carefully before clicking Allow.
- **Screenshots (`📷`) capture the whole screen.** Clicking the camera button grabs your entire active display and sends a JPEG to the model — don't attach screenshots if passwords, tokens, or private info are visible.
- **Early alpha `0.0.5a`.** Window placement may have quirks on unusual multi-monitor layouts or fractional DPI scaling.
- **Windows hotkey reservation.** On Windows 11, `Win + Shift + A` may already be reserved by the OS — when that happens, the app automatically falls back to `Ctrl + Alt + A` (check the tray icon tooltip to see which hotkey is active).
- **GPL-3.0 license.** Chosen for compatibility with `PyQt6`'s GPLv3 license (see [LICENSE](LICENSE)).

---

## Repository Structure

| File / Directory | Description |
| --- | --- |
| [acp_chan/](acp_chan/) | Core application package (`app`, `acp_client`, `providers`, `mascots`, `ipc`, `config`, `updater`, `backends/`, `ui/`) |
| [acp_chan.py](acp_chan.py) | Thin CLI entrypoint |
| [acp_chan.pyw](acp_chan.pyw) | Console-less Windows launcher |
| [install_windows.ps1](install_windows.ps1), [update_windows.ps1](update_windows.ps1) | Windows setup helper (`PyQt6`, `.ico`, Start Menu shortcut, `-Autostart`, `-AutoUpdateTask`) and standalone git fast-forward updater |
| [pyproject.toml](pyproject.toml), [setup.py](setup.py), [MANIFEST.in](MANIFEST.in), [requirements.txt](requirements.txt) | Packaging metadata, wheel/sdist data bundling, dependencies (`PyQt6>=6.5,<7`), pytest & ruff config |
| [tests/](tests/) | Automated offscreen unit test suite (`pytest`) |
| [sprites/](sprites/), [mascots/](mascots/) | Default `Agy-chan` sprites (`agy-chan-*.png`) and mascot packs (`GPT-chan`, `Claude-chan`, `DeepSeek-chan`) |
| [hypr-acp-chan.lua](hypr-acp-chan.lua) | Hyprland Lua window rules, autostart, and hotkey |
| [acp-chan.desktop](acp-chan.desktop), [assets/](assets/) | Linux desktop entry, app icon, animated demo GIF, and live preview screenshots |
| [CHANGELOG.md](CHANGELOG.md) | Release history |
| [LICENSE](LICENSE) | GNU GPL v3.0 license |
