# Changelog

All notable changes to **ACP-chan** (formerly **Agy-chan**) are documented in this file.

## [0.0.4] — 2026-12-19

Full original **Claude-chan** sprite pack, smooth idle animations, and directional screen-to-face lighting.

### Added
- **Claude-chan 12/12 Sprite Pack (`mascots/claude/Claude-chan-*.png`):** dedicated original anime mascot pack for Claude Code with copper-orange high ponytail, glasses, office blazer with starburst lapel pin, MacBook typing pose (`rest_phone`/`rest_phone_blink`), sleeping pose (`sit_sleep`), and all 7 chat `peek_*` reactions (`hue_shift: 0`).

### Changed
- **Directional Screen-to-Face Lighting (`acp_chan/ui/effects.py`, `acp_chan/ui/mascot.py`):** replaced the floating background glow ellipse behind `rest_phone` with subtle cyan screen light (`SoftLight` + `Screen`) strictly clipped to the sprite's alpha silhouette (`DestinationIn`), illuminating the mascot's face, glasses, chest, and hands without background artifacts.
- **Smooth `sit_idle` Animation (`acp_chan/ui/mascot.py`):** removed the abrupt `"nod"` droop-and-snap idle mode, leaving smooth breathing and gentle sway.

## [0.0.3] — 2026-12-19

Project renamed to **ACP-chan**, multi-agent ACP client architecture, and customizable mascot packs (including custom **GPT-chan** sprites).

### Changed
- **Project Rename (`agy-chan` → `acp-chan`):** renamed package (`acp_chan/`), CLI entrypoints (`acp_chan.py`, `acp_chan.pyw`), Hyprland config (`hypr-acp-chan.lua`), desktop entry (`acp-chan.desktop`), IPC sockets, and config/log paths (`~/.config/acp-chan`, `%APPDATA%\acp-chan`) with automatic one-time migration from legacy `agy-chan/config.json` and `<agy-chan-persona>` history tags.

### Added
- **Universal ACP Provider Registry (`acp_chan/providers.py`):** built-in presets for Antigravity (`agy acp`), Claude Code (`@agentclientprotocol/claude-agent-acp`), Codex CLI (`@agentclientprotocol/codex-acp`), and DeepSeek Harness (`dsh --profile acp`), plus `custom_agents` support in `config.json`.
- **Live Agent Switcher:** switch ACP agents from the header menu or mascot right-click menu even when the current agent is disconnected; stores per-provider model/mode preferences under `provider_prefs`.
- **Capability Detection & `configOptions` Fallback:** reads `agentCapabilities` (`promptCapabilities.image`, `loadSession` / `sessionCapabilities.list`) to disable unsupported buttons (`📷`, `🕘`) cleanly and supports ACP `session/set_config_option`.
- **Mascot Packs, Personalities & Dynamic Themes (`acp_chan/mascots.py`, `mascots/`):** added dedicated `GPT-chan` sprites in `mascots/codex/`, distinct per-mascot personalities (`Agy-chan`, `GPT-chan`, `Claude-chan`, `DeepSeek-chan`) with automatic persona switching when using defaults, renamed default sprites to `sprites/agy-chan-*.png`, added `<prefix>-<pose>.png` resolution, and supported custom packs in `mascots/` or `~/.config/acp-chan/mascots/`.
- **Built-in Auto-Update & Windows Updater (`acp_chan/updater.py`, `update_windows.ps1`):** safe git fast-forward updater tracking `origin/main` with periodic background checks, automatic `requirements.txt` sync, deferred restart when an agent turn is active, Windows tray controls (**Auto-update (main)**, **Check for updates**), and optional `-AutoUpdateTask` scheduling in `install_windows.ps1`.

## [0.0.2] — 2026-12-17

Customizable Agy-chan persona and inline system prompt editor.

### Added
- **Toggleable Persona (`♡`):** built-in warm, kind, feminine-gender persona prompt injected automatically on turns while enabled (`persona_enabled` / `persona_prompt` in `config.json`).
- **Inline Persona Editor:** toggle ON/OFF, write a custom system prompt, or reset to `Default` directly in the chat header without extra windows.
- **Clean History Replay:** automatically strips internal `<agy-chan-persona>` wrappers from `user_message_chunk` when loading previous sessions.

## [0.0.1b] — 2026-12-17

Security hardening, concurrency fixes, UI performance improvements, and automated testing.

### Added
- Rotating file logging (`2 MB × 3` backups) with `--debug` flag and full crash hooks (`sys.excepthook`, `threading.excepthook`, Qt message handler).
- `pyproject.toml`, GitHub Actions CI workflow (`.github/workflows/ci.yml`), and offscreen `pytest` suite (`tests/`).
- Cross-platform single-instance file lock (`InstanceLock` via `QLockFile`).

### Security
- Removed keyboard focus stealing / auto-focus on the "Allow" button in permission cards and added a 350 ms click guard against accidental approvals.
- Restricted clickable Markdown links in `MessageView` to valid `http://` and `https://` URLs only (blocking `file://`, `smb://`, and custom OS schemes).
- Restricted `QLocalServer` IPC sockets to the current user (`UserAccessOption`), capped message size, and validated commands.
- Fixed path-to-Python string interpolation in `install_windows.ps1` by passing paths via `sys.argv`.
- Allowlisted window titles and cast coordinates to `int` in Hyprland Lua IPC move commands.
- Enforced `0o600` file permissions and `0o700` directory permissions on Linux for `config.json` (atomic temp-file writes) and rotating logs; stopped logging raw invalid ACP JSON lines.
- Expanded inspectable permission input previews up to 4000 chars in a scrollable card view with an explicit truncation notice.

### Fixed
- Added mutex synchronization in `AcpClient` for `_open_permissions`, `running`, `_turn_text_chunks`, and atomic `update_config` writes.
- Fixed history replay (`session/load`) merging consecutive assistant bubbles by emitting `stream_end` before `user_message_chunk`.
- Fixed history button staying permanently disabled when `session/list` fails (`sessions_failed` signal).
- Marked pending permission cards as cancelled/expired when a prompt is cancelled or the session resets.
- Moved Linux `grim` screenshot capture off the main GUI thread, targeted the focused monitor when available, and restored user input instead of sending an image-less prompt on capture failure.
- Coalesced streaming Markdown renders (40 ms timer) to eliminate per-token `O(N^2)` layout reflow.
- Fixed `IpcServer` blocking `waitForReadyRead`, UTF-8 decoding crashes, and `QLocalSocket` leaks.
- Fixed `QHBoxLayout` leak in `ChatWindow._clear_messages()`, missing `windowHandle()` None check, and header monkey-patching.
- Fixed potential infinite recursion in `WindowsBackend._on_autostart_toggled()` and aligned Windows autostart registry entry to `agy_chan.pyw`.
- Added startup auto-retry with backoff in `AcpClient` (`2/4/6/10/15s`) so boot autostart connects automatically once network/keyring/`agy` are ready without showing a transient `Authentication required` error.
- Resolved Windows race conditions in `AcpClient` config persistence (`set_model`/`set_mode`) and IPC test named-pipe handling.
- Updated `README.md` repository structure and `.gitignore`.

## [0.0.1a] — 2026-12-16

Cleanup and modular refactor release.

### Changed
- Split monolithic `agy_chan.py` into the modular `agy_chan/` package (`config`, `acp_client`, `ipc`, `backends/`, `ui/`, `app`) with lazy OS backend loading and thin `agy_chan.py` / `agy_chan.pyw` entrypoints.
- Removed legacy v1 `agy-chan.svg` icon and replaced it with a mascot-based `assets/icon.png` (`256×256`).
- Avoided double-loading `SpriteSet` at startup and skipped sprite loading on fast IPC `--toggle`/`--show`/`--quit` calls.

## [0.0.1] — 2026-12-16

Initial public release (early alpha, vibe-coded with AI).

### Added
- Floating animated anime mascot on a transparent background (`sit_idle`, `sit_blink`, `sit_sleep`, `rest_phone`, nodding off, and dream bubbles).
- Compact chat window with a peeking mascot (`PeekStage`) on top, gaze tracking, thinking animations, attention call pills, and completion sparkles.
- **Antigravity ACP** client (`agy acp`) over JSON-RPC stdio: streaming Markdown replies, model and mode switching, session history, tool execution cards, and interactive permission prompts.
- **Windows 10/11** support: layered transparent always-on-top windows (`WA_TranslucentBackground`), smooth dragging and resizing (`QSizeGrip`), global hotkey (`Win+Shift+A` with `Ctrl+Alt+A` fallback), system tray icon with Windows startup toggle (`HKCU\...\Run`), built-in screen capture (`QScreen.grabWindow(0)`), console-less `agy_chan.pyw` launcher, and `install_windows.ps1` setup script.
- **Linux (Wayland/Hyprland)** support: window rules, Hyprland IPC dragging, `grim` screenshots, and `.desktop` launcher.
