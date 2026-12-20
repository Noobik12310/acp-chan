# Mascot Packs

You can add custom mascot packs in either:
- `~/.config/acp-chan/mascots/<pack-id>/` (Linux) or `%APPDATA%\acp-chan\mascots\<pack-id>\` (Windows) — **recommended**
- `<repo>/mascots/<pack-id>/` (gitignored so custom packs do not block git updates)

Each pack folder can contain:
- Optional `pack.json`:
  ```json
  {
    "name": "My Mascot",
    "accent": "#ff79c6",
    "hue_shift": 0,
    "description": "Custom look",
    "default_persona": "Optional default persona text..."
  }
  ```
- Optional transparent PNG sprites named either `<pose>.png` or `<prefix>-<pose>.png` (for example `GPT-chan-sit_idle.png` or `sit_idle.png`), for poses: `sit_idle`, `sit_blink`, `sit_sleep`, `rest_phone`, `rest_phone_blink`, `peek_down`, `peek_down_left`, `peek_down_right`, `peek_blink`, `peek_think`, `peek_call`, `peek_happy_wave`.
  If no PNGs are present in the folder, the built-in `sprites/` are used with `hue_shift` applied.
