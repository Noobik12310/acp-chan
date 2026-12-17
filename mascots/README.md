# Mascot Packs

You can add custom mascot packs in either:
- `<repo>/mascots/<pack-id>/`
- `~/.config/agy-chan/mascots/<pack-id>/` (Linux) or `%APPDATA%\agy-chan\mascots\<pack-id>\` (Windows)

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
- Optional transparent PNG sprites (`sit_idle.png`, `sit_blink.png`, `sit_sleep.png`, `rest_phone.png`, `rest_phone_blink.png`, `peek_down.png`, `peek_down_left.png`, `peek_down_right.png`, `peek_blink.png`, `peek_think.png`, `peek_call.png`, `peek_happy_wave.png`).
  If no PNGs are present in the folder, the built-in sprites are used with `hue_shift` applied.
