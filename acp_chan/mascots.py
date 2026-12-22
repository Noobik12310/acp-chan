"""Mascot pack discovery, metadata validation, and built-in/user pack resolution."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from . import resolve_data_dir
from .config import CONFIG_DIR, DEFAULT_PERSONA, SPRITES_DIR

log = logging.getLogger(__name__)

MASCOTS_DIR = resolve_data_dir("mascots")
USER_MASCOTS_DIR = CONFIG_DIR / "mascots"
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SPRITE_POSE_NAMES: tuple[str, ...] = (
    "sit_idle",
    "sit_blink",
    "sit_sleep",
    "rest_phone",
    "rest_phone_blink",
    "peek_down",
    "peek_down_left",
    "peek_down_right",
    "peek_blink",
    "peek_think",
    "peek_call",
    "peek_happy_wave",
)
_SPRITE_PNG_NAMES = frozenset(f"{pose}.png" for pose in SPRITE_POSE_NAMES)
_BUILTIN_MASCOT_IDS = frozenset({"agy", "claude", "codex", "deepseek"})


@dataclass(frozen=True)
class MascotPack:
    id: str
    name: str
    directory: Path
    accent: str = "#7c6cff"
    hue_shift: int = 0
    default_persona: str = ""
    description: str = ""
    builtin: bool = True


def _default_agy_pack() -> MascotPack:
    return MascotPack(
        id="agy",
        name="Agy-chan",
        directory=SPRITES_DIR,
        accent="#7c6cff",
        hue_shift=0,
        default_persona=DEFAULT_PERSONA,
        description="Default purple hoodie mascot",
    )


def find_sprite_file(directory: Path, pose: str) -> Path | None:
    """Resolve `<pose>.png` or `<prefix>-<pose>.png` inside `directory`."""
    if not directory.is_dir():
        return None
    exact = directory / f"{pose}.png"
    if exact.is_file():
        return exact
    suffix = f"-{pose}.png"
    matches = sorted(
        (p for p in directory.iterdir() if p.is_file() and p.name.endswith(suffix)),
        key=lambda p: p.name.lower(),
    )
    return matches[0] if matches else None


def has_pack_sprites(directory: Path) -> bool:
    """Return True if `directory` contains at least one recognized mascot sprite PNG."""
    return any(find_sprite_file(directory, pose) is not None for pose in SPRITE_POSE_NAMES)


def _has_pack_sprites(directory: Path) -> bool:
    return has_pack_sprites(directory)


def _parse_pack_dir(pack_dir: Path, *, builtin: bool = False) -> MascotPack | None:
    if not pack_dir.is_dir():
        return None
    meta_file = pack_dir / "pack.json"
    has_meta = meta_file.is_file()
    has_pngs = _has_pack_sprites(pack_dir)
    if not has_meta and not has_pngs:
        return None

    pack_id = pack_dir.name
    meta: dict = {}
    if has_meta:
        try:
            raw = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                meta = raw
            else:
                log.warning("Ignoring non-object pack.json in %s", pack_dir)
        except Exception as e:
            log.warning("Invalid pack.json in %s: %s", pack_dir, e)
            if not has_pngs:
                return None

    name = meta.get("name")
    if not isinstance(name, str) or not name.strip():
        name = pack_id.replace("-", " ").replace("_", " ").title()
    else:
        name = name.strip()

    accent = meta.get("accent")
    if not isinstance(accent, str) or not _HEX_COLOR_RE.match(accent.strip()):
        accent = "#7c6cff"
    else:
        accent = accent.strip().lower()

    raw_hue = meta.get("hue_shift", 0)
    try:
        hue_shift = int(raw_hue) if not isinstance(raw_hue, bool) else 0
    except (TypeError, ValueError):
        hue_shift = 0

    default_persona = meta.get("default_persona")
    if not isinstance(default_persona, str):
        default_persona = ""

    description = meta.get("description")
    if not isinstance(description, str):
        description = ""

    return MascotPack(
        id=pack_id,
        name=name,
        directory=pack_dir,
        accent=accent,
        hue_shift=hue_shift,
        default_persona=default_persona,
        description=description.strip(),
        builtin=builtin,
    )


def discover_mascots(
    builtin_dir: Path | None = None,
    user_dir: Path | None = None,
) -> list[MascotPack]:
    """Discover built-in and user mascot packs; user packs override built-in IDs."""
    default_pack = _default_agy_pack()
    by_id: dict[str, MascotPack] = {default_pack.id: default_pack}
    order: list[str] = [default_pack.id]

    b_dir = builtin_dir or MASCOTS_DIR
    u_dir = user_dir or USER_MASCOTS_DIR
    for root, is_builtin_root in ((b_dir, True), (u_dir, False)):
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            pack = _parse_pack_dir(child, builtin=(is_builtin_root and child.name in _BUILTIN_MASCOT_IDS))
            if pack is None:
                continue
            if pack.id not in by_id:
                order.append(pack.id)
            by_id[pack.id] = pack

    return [by_id[pid] for pid in order]


_LEGACY_DEFAULT_PERSONAS: frozenset[str] = frozenset({
    (
        "You are Agy-chan, a warm, kind, and supportive assistant.\n"
        "Always reply in the user's language, refer to yourself in the feminine grammatical gender "
        "(when the language has gender), and keep a gentle, caring tone without cringe or fluff.\n"
        "Keep 100% technical accuracy, code quality, commands, and safety like a professional engineering agent."
    ),
    (
        "You are GPT-chan, a sharp, friendly, and supportive coding assistant.\n"
        "Always reply in the user's language, refer to yourself in the feminine grammatical gender "
        "(when the language has gender), and stay warm and concise.\n"
        "Keep 100% technical accuracy, code quality, commands, and safety."
    ),
    (
        "You are Codex-chan, a sharp, friendly, and supportive coding assistant.\n"
        "Always reply in the user's language, refer to yourself in the feminine grammatical gender "
        "(when the language has gender), and stay warm and concise.\n"
        "Keep 100% technical accuracy, code quality, commands, and safety."
    ),
    (
        "You are Claude-chan, a thoughtful, warm, and supportive assistant.\n"
        "Always reply in the user's language, refer to yourself in the feminine grammatical gender "
        "(when the language has gender), and keep a calm, kind tone without fluff.\n"
        "Keep 100% technical accuracy, code quality, commands, and safety."
    ),
    (
        "You are Cyber-chan, a bright, friendly, and supportive AI assistant.\n"
        "Always reply in the user's language, refer to yourself in the feminine grammatical gender "
        "(when the language has gender), and keep a warm, upbeat tone without fluff.\n"
        "Keep 100% technical accuracy, code quality, commands, and safety."
    ),
})


def is_default_persona_prompt(prompt: str, packs: list[MascotPack] | None = None) -> bool:
    """Return True if `prompt` is empty or matches any built-in/pack default persona."""
    clean = prompt.strip()
    if not clean or clean == DEFAULT_PERSONA.strip() or clean in _LEGACY_DEFAULT_PERSONAS:
        return True
    candidates = packs if packs is not None else discover_mascots()
    return any(pack.builtin and pack.default_persona.strip() == clean for pack in candidates if pack.default_persona)


def get_mascot_pack(
    mascot_id: str,
    packs: list[MascotPack] | None = None,
) -> MascotPack:
    """Look up a mascot pack by id, falling back to `agy`."""
    candidates = packs if packs is not None else discover_mascots()
    for pack in candidates:
        if pack.id == mascot_id:
            return pack
    for pack in candidates:
        if pack.id == "agy":
            return pack
    return _default_agy_pack()
