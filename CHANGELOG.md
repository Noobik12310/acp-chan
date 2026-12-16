# Changelog

All notable changes to **Agy-chan** are documented in this file.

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
