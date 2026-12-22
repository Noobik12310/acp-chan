"""Setuptools hook to bundle built-in sprites, mascots, and icon into wheels."""
from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

_ROOT = Path(__file__).resolve().parent
_BUILTIN_MASCOT_IDS = ("claude", "codex", "deepseek")


def _iter_data_mappings() -> list[tuple[Path, Path]]:
    """Return `(src, rel_dst)` pairs for built-in assets placed under `acp_chan/_data/`."""
    pairs: list[tuple[Path, Path]] = []
    sprites_dir = _ROOT / "sprites"
    if sprites_dir.is_dir():
        for png in sorted(sprites_dir.glob("*.png")):
            if png.is_file():
                pairs.append((png, Path("_data") / "sprites" / png.name))

    icon = _ROOT / "assets" / "icon.png"
    if icon.is_file():
        pairs.append((icon, Path("_data") / "assets" / "icon.png"))

    mascots_dir = _ROOT / "mascots"
    for pack_id in _BUILTIN_MASCOT_IDS:
        pack_dir = mascots_dir / pack_id
        if not pack_dir.is_dir():
            continue
        meta = pack_dir / "pack.json"
        if meta.is_file():
            pairs.append((meta, Path("_data") / "mascots" / pack_id / "pack.json"))
        for png in sorted(pack_dir.glob("*.png")):
            if png.is_file():
                pairs.append((png, Path("_data") / "mascots" / pack_id / png.name))
    return pairs


class build_py(_build_py):
    """Copy built-in assets into `acp_chan/_data/` for non-editable builds."""

    def run(self) -> None:
        super().run()
        if getattr(self, "editable_mode", False):
            return
        pkg_out = Path(self.build_lib) / "acp_chan"
        for src, rel_dst in _iter_data_mappings():
            dst = pkg_out / rel_dst
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def get_outputs(self, include_bytecode: bool = True) -> list[str]:
        outputs = list(super().get_outputs(include_bytecode=include_bytecode))
        if getattr(self, "editable_mode", False):
            return outputs
        pkg_out = Path(self.build_lib) / "acp_chan"
        for _src, rel_dst in _iter_data_mappings():
            outputs.append(str(pkg_out / rel_dst))
        return outputs


setup(cmdclass={"build_py": build_py})
