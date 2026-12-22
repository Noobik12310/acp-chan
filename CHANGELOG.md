# Changelog

All notable changes to **ACP-chan** (formerly **Agy-chan**) are documented in this file.

## [0.0.5a] — 2026-12-22

Packaging fixes, `AcpClient` thread-safety hardening, Windows tray icon sync, Hyprland IPC fallback, expanded CI, and refreshed README previews.

### Fixed
- **Wheel & Sdist Data Bundling (`setup.py`, `MANIFEST.in`, `acp_chan/__init__.py`, `acp_chan/config.py`, `acp_chan/mascots.py`):** bundled `sprites/*.png`, `assets/icon.png`, and built-in mascot packs (`claude`, `codex`, `deepseek`) into `acp_chan/_data/` for non-editable builds and resolved data directories via `resolve_data_dir()` (repo root first, then bundled `_data/`).
- **`AcpClient` Thread Safety & Serialization (`acp_chan/acp_client.py`, `acp_chan/ui/chat.py`):** added `_session_op_lock`, `_session_op_gen`, `is_connected`, and `_ready_snapshot()` (emitting copied lists); made `_apply_session_meta` atomic under `_state_lock`; serialized `set_model`, `set_mode`, `new_session`, and `load_session` while dropping stale results; and removed direct `client.proc.poll()` access from `ChatWindow._select_cwd()`.
- **Windows Tray Icon Sync (`acp_chan/backends/base.py`, `acp_chan/backends/windows.py`, `acp_chan/app.py`):** added `on_mascot_changed()` so switching mascots updates the Windows system tray icon immediately.
- **Hyprland IPC Move Fallback (`acp_chan/backends/hyprland.py`):** fell back to standard `dispatch movewindowpixel exact` when `eval hl.dispatch(...)` returns a non-`ok` error response while keeping the window-title allowlist intact.
- **Default Model (`acp_chan/config.py`):** cleared the hardcoded `DEFAULT_CONFIG["model"]` value to `""` so active ACP agents supply their own default.

### Changed
- **Expanded CI & Windows-Safe IPC Tests (`.github/workflows/ci.yml`, `tests/test_ipc.py`):** added `windows-latest` and Python `3.13` to the CI matrix (`ubuntu-latest` + `windows-latest`, Python `3.11`–`3.13`), added `setup.py` checks and wheel asset verification, and moved raw `QLocalSocket` sends in `test_ipc.py` onto worker threads.
- **SPDX License Metadata (`pyproject.toml`):** updated `setuptools>=77` and replaced deprecated `license = { file = "LICENSE" }` with `license = "GPL-3.0-only"` and `license-files = ["LICENSE"]`.
- **Docs & Live Previews (`README.md`, `AGENTS.md`, `assets/`):** added animated `assets/demo.gif`, refreshed `v0.0.5` theme previews (`Agy-chan`, `GPT-chan`, and new `Claude-chan`), and updated `AGENTS.md` to match the current architecture.

## [0.0.5] — 2026-12-20

Project folder switcher, clipboard/drag-and-drop image attachments, and optional agent-to-mascot auto-sync.

### Added
- **Project Folder (`cwd`) Switcher (`acp_chan/ui/chat.py`, `acp_chan/acp_client.py`, `acp_chan/config.py`):** added a slim `📁 ~/... ▾` bar below the header with a folder picker dialog, Home (`~`) shortcut, and up to 6 recent project folders (`recent_cwds`); switching folders persists `cwd` and opens a fresh ACP session in that directory via `AcpClient.set_cwd`.
- **Clipboard Paste & Drag-and-Drop Images (`acp_chan/ui/widgets.py`, `acp_chan/ui/chat.py`):** supported `Ctrl+V` clipboard images and drag-and-drop local image files (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`) with a `24×24` thumbnail preview strip, JPEG scaling/encoding (max `1920px` / 4 MB, file cap 25 MB / `8192px`, white background for alpha), image-only sends, and capability-aware gating.
- **Agent-to-Mascot Auto-Sync (`acp_chan/app.py`, `acp_chan/ui/chat.py`, `acp_chan/config.py`):** added `sync_mascot_with_agent` (default `True`) to switch to each provider's `default_mascot` when changing agents, plus an **Auto-switch with agent** checkbox in the `♡` panel while preserving the `builtin` mascot persona safety guard.

## [0.0.4a] — 2026-12-20

Security hardening and reliability fixes across the ACP client, chat UI, config storage, updater, and backends.

### Security
- **Opt-in Auto-Update (`acp_chan/config.py`, `acp_chan/updater.py`, `acp_chan/app.py`, `acp_chan/backends/windows.py`):** disabled `auto_update` by default (`False`) and stopped passing `--user` to `pip` when running inside a virtualenv.
- **Permission Card Hardening (`acp_chan/ui/chat.py`, `acp_chan/acp_client.py`):** forced `Qt.TextFormat.PlainText` on permission titles (prevents HTML spoofing), included all non-empty `run_command` arguments (`Cwd` and extras) plus head+tail context on truncated previews, and fell back to a `Cancel`-only button when `options` is empty.
- **Custom Mascot Persona Guard (`acp_chan/mascots.py`, `acp_chan/app.py`, `acp_chan/ui/chat.py`):** tagged mascot packs with `builtin`, stopped auto-applying `default_persona` from custom packs, and required explicit confirmation via a plain-text warning dialog before loading custom prompts.
- **Stderr Redaction (`acp_chan/acp_client.py`):** redacted common credentials/tokens (`Bearer`, `Basic`, `sk-`, `ghp_`, `github_pat_`, `AIza`, `xox*-`, `token=`, etc.) and capped logged stderr line length at 500 characters.
- **Private Lock File Location (`acp_chan/config.py`, `acp_chan/ipc.py`):** moved POSIX single-instance lock files out of shared `/tmp` into `$XDG_RUNTIME_DIR` (falling back to owner-only `0o700` `CONFIG_DIR`).

### Fixed
- **ACP Reader Robustness & Race Fixes (`acp_chan/acp_client.py`):** validated JSON-RPC message types and hashable IDs, isolated per-message exceptions so malformed messages do not kill the reader thread, replied `-32601 Method not found` to unknown incoming requests, and eliminated stale-reader and `switch_provider` race conditions.
- **Corrupt Config Preservation (`acp_chan/config.py`):** backed up unparseable or non-object `config.json` files atomically to `config.json.bak` (`0o600`) and skipped overwriting them during `update_config`.
- **Custom Mascot Packs vs. Git Updates (`.gitignore`, `mascots/README.md`):** ignored user-dropped `mascots/*/` folders (keeping built-in packs tracked) so custom packs do not mark the checkout dirty, and recommended the config directory.
- **Chat UX & Memory Bounds (`acp_chan/ui/chat.py`):** added sticky autoscroll (stops snapping down when scrolled up, resets on send) and bounded message history (`MAX_MESSAGES = 400`) while preserving active streams and unresolved permission cards.
- **Sprite Loading & Hyprland Drag (`acp_chan/ui/sprites.py`, `acp_chan/backends/hyprland.py`):** rejected sprites exceeding `2048px`, optimized hue shifting with `memoryview` + RGB lookup cache and bounded `_TINT_CACHE`, and throttled Hyprland popup drag IPC moves to 16 ms.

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
