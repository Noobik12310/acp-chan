# AGENTS.md — ACP-chan

PyQt6 universal floating desktop client for ACP-compatible AI agents (`agy`, Claude Code, Codex, DeepSeek, custom) with customizable anime mascots (Python 3.11+, GPL-3.0, Windows 10/11 & Linux / Hyprland 0.57+).

## Module Map
- `acp_chan.py` / `acp_chan.pyw` — thin root entrypoints (`acp_chan.pyw` imports `main` from `acp_chan/__init__.py` for console-less `pythonw.exe`).
- `acp_chan/__init__.py` — `APP_ID` (`acp-chan`), `__version__`, `IS_WINDOWS`, `ROOT_DIR`, `resolve_data_dir()` (repo root → wheel `_data/`), lazy `main()`.
- `acp_chan/config.py` — OS paths (`%APPDATA%\acp-chan` / `$XDG_CONFIG_HOME/acp-chan`, migrates legacy `agy-chan/config.json`), atomic `config.json` (`0o600`), rotating logs (`2 MB × 3`, `0o600`).
- `acp_chan/acp_client.py` — `AcpClient` (multi-agent ACP NDJSON JSON-RPC 2.0 stdio, `agentCapabilities`, `configOptions`, `_state_lock`).
- `acp_chan/providers.py` — ACP agent registry (`agy`, Claude Code, Codex, DeepSeek, `custom_agents`).
- `acp_chan/mascots.py`, `mascots/` — built-in & user mascot pack discovery (`pack.json`, hue-tinted fallback, dynamic accent).
- `acp_chan/ipc.py` — `InstanceLock` (`QLockFile`), `send_ipc()`, `IpcServer` (`QLocalServer` user-only async control).
- `acp_chan/updater.py` — `check_for_updates()`, `apply_update()` (fast-forward-only on `main`, `GIT_TERMINAL_PROMPT=0`, `CREATE_NO_WINDOW`), `spawn_relaunch()`, `AutoUpdater`.
- `acp_chan/app.py` — `App` wiring, `install_crash_guard()` (sys/thread/Qt hooks), CLI `main()` (`--debug`/`--toggle`/`--show`/`--quit`).
- `acp_chan/backends/` — `base.py` (`PlatformBackend` + `capture_screenshot_async`), `hyprland.py`, `windows.py`, `__init__.py` (`get_backend()`).
- `acp_chan/ui/` — `sprites.py`, `effects.py`, `mascot.py`, `peek_stage.py`, `widgets.py` (`STYLE`, `MessageView` http/https-only links, `Input`), `chat.py` (`ChatWindow`, throttled streaming, permission guard).
- `pyproject.toml`, `setup.py`, `MANIFEST.in`, `tests/`, `.github/workflows/ci.yml` — packaging (bundles built-in assets into `_data/`), offscreen `pytest`, Linux+Windows CI (Python 3.11–3.13).
- `hypr-acp-chan.lua` — Hyprland 0.57+ Lua-only config (`hl.window_rule` for `ACP-chan` `10x10` and `ACP-chan Chat` `270x355`, autostart, `SUPER+SHIFT+A`).
- `install_windows.ps1` / `update_windows.ps1` — Windows setup (`PyQt6`, `acp-chan.ico`, Start Menu `.lnk`, `-Autostart`, `-AutoUpdateTask`) and standalone fast-forward updater.

## Architectural Invariants & Pitfalls
- **Package vs root script:** `acp_chan/` shadows `acp_chan.py` on import; keep `main()` exported in `acp_chan/__init__.py` so `acp_chan.pyw` stays unbroken.
- **Strict OS isolation:** `get_backend()` lazily imports `.windows` or `.hyprland` by `sys.platform`. Keep `winreg`/`ctypes.wintypes` strictly inside `backends/windows.py` and Hyprland IPC inside `backends/hyprland.py`.
- **PyQt6 threading:** never touch Qt widgets directly from background threads (e.g., `AcpClient` reader); always marshal UI updates via `pyqtSignal` and avoid blocking the main GUI thread with synchronous subprocesses.
- **ACP protocol (`acp_client.py`, `providers.py`):**
  - Spawns active provider CLI (`CREATE_NO_WINDOW` on Windows) with npm update-notifier env disabled (`npx` init timeout 60s); `custom_agents` must validate `command` as `list[str]` (never `shell=True`).
  - Lifecycle: `initialize` (`protocolVersion: 1`, parse `agentCapabilities`) → `session/new` → apply saved `provider_prefs` via `session/set_model`/`session/set_mode` or `session/set_config_option` (`configOptions` fallback); `is_connected`/`_ready_snapshot()` hide internal locks and `_session_op_lock`/`_session_op_gen` serialize session ops.
  - `session/prompt` runs with `timeout=None`; cancel via `session/cancel`; `session/request_permission` replies with chosen `optionId` or `cancelled`.
- **Single-instance IPC (`ipc.py`):** `InstanceLock` (`QLockFile`) + user-only socket `acp-chan-<uid>` (Linux) / `acp-chan-<user>` (Windows). `main()` runs `send_ipc()` before instantiating `App`/`SpriteSet` so `--toggle`/`--show`/`--quit` return fast without loading 12 PNGs. On Windows named pipes (`QWindowsPipeWriter`), never call `send_ipc()` synchronously on the same thread as `IpcServer` in tests (run client in a thread/process while pumping `processEvents()`).
- **Auto-update (`updater.py`):** only fast-forwards (`--ff-only`) when on `update_branch` (`main`) with a clean working tree; validates ref names against option injection; passes relaunch paths via `sys.argv`; defers restart while `client.running`.
- **UI security (`ui/widgets.py`, `ui/chat.py`):** keep `MessageView` restricted to `http`/`https` links; never auto-focus "Allow" buttons on permission cards (350 ms click guard).
- **Persona (`ui/chat.py`, `acp_client.py`):** inline `♡` editor toggles/saves `persona_enabled`/`persona_prompt` in `config.json`; `<acp-chan-persona>` (and legacy `<agy-chan-persona>`) is stripped on `user_message_chunk` replay.
- **Mascot sprites (`mascots.py`, `ui/sprites.py`):** `find_sprite_file()` resolves `<pose>.png` or `<prefix>-<pose>.png` (`sprites/agy-chan-*.png`, `mascots/codex/GPT-chan-*.png`); packs with own PNGs set `hue_shift: 0`.
- **Hyprland 0.57+ backend (`backends/hyprland.py`):**
  - **Lua-only:** do not add or migrate to legacy `hyprland.conf` syntax.
  - **Window titles are contracts:** `ACP-chan` (`10x10` anchor) and `ACP-chan Chat` (`270x355` card) must match `hypr-acp-chan.lua` and `_hypr_window_pos` / `_hypr_move_window`.
  - **Popups, not subsurfaces:** `MascotCanvas` and `PeekStage` use `Qt.WindowType.ToolTip` (`xdg_popup`) to stay out of `j/clients` and receive pointer input outside the parent rect.
  - **Input mask:** use `QWindow.setMask()` (`set_input_mask`), never `QWidget.setMask()` (breaks `WA_TranslucentBackground` on Wayland).
  - **Drag & position sync:** `_PopupWindowDrag` moves the parent via `$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket.sock` (`eval hl.dispatch(hl.dsp.window.move(...))`, falling back to `dispatch movewindowpixel exact` on non-`ok` error). `restore_window_pos` (`15/60/160ms`) and `recenter_if_slid` (`260/450ms`) compensate for `xdg_toplevel` recreation and open-animation `SLIDE_X`.
  - **Screenshots:** `capture_screenshot_async` runs `grim` off the GUI thread (focused monitor via `j/monitors`); requires `grim` in `PATH`.
- **Windows backend (`backends/windows.py`):**
  - Under `pythonw.exe`, `sys.stdout` and `sys.stderr` can be `None` — never assume a console exists.
  - `MascotWindow` (`188x184`) and `ChatWindow` (`270x462` with embedded `PeekStage` + `QSizeGrip`) use `WindowStaysOnTopHint | Tool` + `WA_TranslucentBackground` (`set_input_mask` is a no-op).
  - Global hotkey via Win32 `RegisterHotKey` (`Win+Shift+A`, fallback `Ctrl+Alt+A`); tray updates its icon via `on_mascot_changed` and toggles `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, `Auto-update (main)`, and `Check for updates`; screenshots via `QScreen.grabWindow(0)` to JPEG `QBuffer`.
- **Idle CPU:** `MascotWindow._timer` and `PeekStage._timer` stop in `hideEvent`.

## Workflow, Security & Git Rules
- Stay strictly scoped to the user's current task — do not refactor unrelated modules or change UI/features unless requested.
- Never log user prompts, chat contents, tokens, or screenshots.
- Git: make clean, focused local commits only when asked. Never `git push` or create GitHub releases unless explicitly instructed.
- Versioning: branches and releases for internal fixes, refactoring, and stabilization use alphabetical suffixes (`0.0.1a`, `0.0.1b`, `0.0.1c`, ...); bump the version number (`0.0.2`, `0.0.3`, ...) only when adding user-facing features.
- Keeping `AGENTS.md` current: if a task changes module layout, contracts, or uncovers a real platform pitfall, suggest a brief update to `AGENTS.md` at the end of your reply (keep the file under ~80 lines), and only edit it after the user confirms.

## Local Verification & Run
```bash
# Syntax, tests & lint
python3 -m compileall -q acp_chan tests acp_chan.py acp_chan.pyw
QT_QPA_PLATFORM=offscreen pytest
ruff check acp_chan tests acp_chan.py acp_chan.pyw

# Entrypoint & lazy backend check (Linux)
python3 acp_chan.py --version && python3 acp_chan.pyw --version
XDG_CONFIG_HOME=/tmp/acp-test QT_QPA_PLATFORM=offscreen python3 -c \
  "import sys; from acp_chan.app import App; assert 'acp_chan.backends.windows' not in sys.modules"

# Run / control instance
python3 acp_chan.py            # start (mascot in corner)
python3 acp_chan.py --toggle   # show/hide chat
python3 acp_chan.py --quit     # clean exit (do not use `pkill -f acp_chan.py`)
```
