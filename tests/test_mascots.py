"""Tests for mascot pack discovery, validation, and SpriteSet hue tinting."""
from __future__ import annotations

import json
from pathlib import Path

from PyQt6.QtGui import QColor, QImage

from acp_chan.mascots import (
    MASCOTS_DIR,
    SPRITE_POSE_NAMES,
    discover_mascots,
    find_sprite_file,
    get_mascot_pack,
    is_default_persona_prompt,
)
from acp_chan.ui.sprites import SpriteSet, _load_safe_image, _shift_outfit_hue


def test_discover_builtin_and_user_mascot_packs(tmp_path: Path):
    user_dir = tmp_path / "user_mascots"
    custom = user_dir / "sakura"
    custom.mkdir(parents=True)
    (custom / "pack.json").write_text(
        json.dumps({"name": "Sakura-chan", "accent": "#FF79C6", "hue_shift": 60}),
        encoding="utf-8",
    )
    bad = user_dir / "broken"
    bad.mkdir()
    (bad / "pack.json").write_text("{not-json", encoding="utf-8")

    bad_accent = user_dir / "bad_accent"
    bad_accent.mkdir()
    (bad_accent / "pack.json").write_text(json.dumps({"name": "X", "accent": "red"}), encoding="utf-8")

    packs = discover_mascots(builtin_dir=MASCOTS_DIR, user_dir=user_dir)
    by_id = {p.id: p for p in packs}

    assert {"agy", "claude", "codex", "deepseek", "sakura"} <= set(by_id)
    assert "cyber" not in by_id
    assert by_id["deepseek"].name == "DeepSeek-chan"
    assert is_default_persona_prompt(by_id["codex"].default_persona, packs)
    assert is_default_persona_prompt(by_id["claude"].default_persona, packs)
    assert not is_default_persona_prompt("My own custom persona", packs)
    assert by_id["sakura"].name == "Sakura-chan"
    assert by_id["sakura"].accent == "#ff79c6"
    assert by_id["sakura"].hue_shift == 60
    assert by_id["agy"].builtin is True
    assert by_id["claude"].builtin is True
    assert by_id["codex"].builtin is True
    assert by_id["deepseek"].builtin is True
    assert by_id["sakura"].builtin is False
    assert "broken" not in by_id
    assert by_id["bad_accent"].accent == "#7c6cff"
    assert get_mascot_pack("missing", packs).id == "agy"


def test_shift_outfit_hue_preserves_skin_and_transparent_pixels():
    im = QImage(4, 1, QImage.Format.Format_RGBA8888)
    transparent = QColor(0, 0, 0, 0)
    skin = QColor.fromHsl(24, 140, 210, 255)
    hoodie = QColor.fromHsl(260, 180, 140, 255)
    neutral = QColor(120, 120, 120, 255)

    im.setPixelColor(0, 0, transparent)
    im.setPixelColor(1, 0, skin)
    im.setPixelColor(2, 0, hoodie)
    im.setPixelColor(3, 0, neutral)

    out = _shift_outfit_hue(im, 120)
    assert out.pixelColor(0, 0).alpha() == 0
    assert out.pixelColor(1, 0).hslHue() == skin.hslHue()
    assert out.pixelColor(3, 0).red() == 120
    assert out.pixelColor(2, 0).hslHue() != hoodie.hslHue()


def test_spriteset_reload_tints_and_clears_region_cache(qapp):
    sprites = SpriteSet()
    assert set(SPRITE_POSE_NAMES) <= set(sprites.pix)
    reg_before = sprites.get_region("sit_idle")
    assert not reg_before.isEmpty()

    codex_pack = get_mascot_pack("codex")
    assert codex_pack.name == "GPT-chan"
    assert codex_pack.hue_shift == 0

    sprites.reload(MASCOTS_DIR / "codex", hue_shift=codex_pack.hue_shift)
    assert set(SPRITE_POSE_NAMES) <= set(sprites.pix)
    assert sprites._regions == {}
    assert not sprites.get_region("sit_idle").isEmpty()

    claude_pack = get_mascot_pack("claude")
    assert claude_pack.name == "Claude-chan"
    assert claude_pack.hue_shift == 0
    sprites.reload(MASCOTS_DIR / "claude", hue_shift=claude_pack.hue_shift)
    assert set(SPRITE_POSE_NAMES) <= set(sprites.pix)
    assert not sprites.get_region("sit_idle").isEmpty()


def test_find_sprite_file_supports_prefixed_and_plain_names(tmp_path: Path):
    prefixed = tmp_path / "prefixed"
    prefixed.mkdir()
    (prefixed / "GPT-chan-peek_down.png").write_bytes(b"a")
    (prefixed / "GPT-chan-peek_down_left.png").write_bytes(b"b")
    (prefixed / "GPT-chan-rest_phone.png").write_bytes(b"c")
    (prefixed / "GPT-chan-rest_phone_blink.png").write_bytes(b"d")

    assert find_sprite_file(prefixed, "peek_down") == prefixed / "GPT-chan-peek_down.png"
    assert find_sprite_file(prefixed, "peek_down_left") == prefixed / "GPT-chan-peek_down_left.png"
    assert find_sprite_file(prefixed, "rest_phone") == prefixed / "GPT-chan-rest_phone.png"
    assert find_sprite_file(prefixed, "rest_phone_blink") == prefixed / "GPT-chan-rest_phone_blink.png"
    assert find_sprite_file(prefixed, "sit_sleep") is None

    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "sit_idle.png").write_bytes(b"x")
    (plain / "custom-sit_idle.png").write_bytes(b"y")
    assert find_sprite_file(plain, "sit_idle") == plain / "sit_idle.png"


def test_user_pack_persona_not_treated_as_builtin_and_oversized_sprite_rejected(tmp_path: Path):
    user_dir = tmp_path / "user_mascots"
    custom = user_dir / "custom"
    custom.mkdir(parents=True)
    (custom / "pack.json").write_text(
        json.dumps({"name": "Custom", "default_persona": "Untrusted pack prompt"}),
        encoding="utf-8",
    )
    packs = discover_mascots(builtin_dir=MASCOTS_DIR, user_dir=user_dir)
    assert not is_default_persona_prompt("Untrusted pack prompt", packs)

    big_png = tmp_path / "big.png"
    big = QImage(2050, 10, QImage.Format.Format_RGBA8888)
    big.fill(QColor(255, 0, 0, 255))
    assert big.save(str(big_png), "PNG")
    assert _load_safe_image(big_png) is None
