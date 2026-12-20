"""Mascot sprite loading, silhouette hit-mask building, and app icon."""
from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QImageReader, QPainter, QPixmap, QRegion

from ..config import ASSETS_DIR, SPRITES_DIR
from ..mascots import SPRITE_POSE_NAMES, find_sprite_file, has_pack_sprites

log = logging.getLogger(__name__)
_MAX_SPRITE_DIM = 2048
_MAX_TINT_CACHE = 64
_TINT_CACHE: dict[tuple[str, int, int, int], QImage] = {}


def _load_safe_image(path: Path) -> QImage | None:
    """Load a sprite image while rejecting oversized dimensions to bound memory/CPU."""
    reader = QImageReader(str(path))
    sz = reader.size()
    if sz.isValid() and (sz.width() > _MAX_SPRITE_DIM or sz.height() > _MAX_SPRITE_DIM):
        log.warning("Skipping oversized sprite %s (%dx%d)", path.name, sz.width(), sz.height())
        return None
    im = reader.read()
    if im.isNull():
        return None
    if im.width() > _MAX_SPRITE_DIM or im.height() > _MAX_SPRITE_DIM:
        log.warning("Skipping oversized sprite %s (%dx%d)", path.name, im.width(), im.height())
        return None
    return im


def _shift_outfit_hue(im: QImage, deg: int) -> QImage:
    """Shift HSL hue of non-skin colored pixels (hair/hoodie/accents) while preserving skin & neutrals."""
    shift = deg % 360
    if shift == 0:
        return im
    out = im.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = out.width(), out.height()
    if out.isNull() or w <= 0 or h <= 0:
        return out
    stride = out.bytesPerLine()
    ptr = out.bits()
    ptr.setsize(out.sizeInBytes())
    buf = memoryview(ptr)
    rgb_cache: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    try:
        for y in range(h):
            row = y * stride
            row_end = row + w * 4
            for i in range(row, row_end, 4):
                if buf[i + 3] < 20:
                    continue
                key = (buf[i], buf[i + 1], buf[i + 2])
                mapped = rgb_cache.get(key)
                if mapped is None:
                    hue, sat, light, _ = QColor(key[0], key[1], key[2], 255).getHsl()
                    if hue < 0 or sat < 35 or not (120 <= hue <= 345):
                        mapped = key
                    else:
                        tinted = QColor.fromHsl((hue + shift) % 360, sat, light, 255)
                        mapped = (tinted.red(), tinted.green(), tinted.blue())
                    rgb_cache[key] = mapped
                if mapped != key:
                    buf[i], buf[i + 1], buf[i + 2] = mapped
    finally:
        buf.release()
    return out


def build_sprite_region(
    pm: QPixmap, scale: float = 1.0,
    pad_x: int = 5, pad_top: int = 10, pad_bot: int = 4, step: int = 2,
) -> QRegion:
    """Build a compact QRegion hit mask from the opaque sprite silhouette."""
    if pm.isNull():
        return QRegion()
    im = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    if im.isNull():
        return QRegion()
    if abs(scale - 1.0) > 1e-3:
        im = im.scaled(
            max(1, round(im.width() * scale)),
            max(1, round(im.height() * scale)),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
    w, h = im.width(), im.height()
    if w <= 0 or h <= 0:
        return QRegion()
    stride = im.bytesPerLine()
    ptr = im.constBits()
    ptr.setsize(im.sizeInBytes())
    buf = memoryview(ptr)
    region = QRegion()
    try:
        for y in range(0, h, step):
            row = y * stride
            x = 0
            while x < w:
                if buf[row + x * 4 + 3] > 20:
                    x0 = x
                    while x < w and buf[row + x * 4 + 3] > 20:
                        x += 1
                    rx = max(0, x0 - pad_x)
                    ry = max(0, y - pad_top)
                    rw = min(w, x + pad_x) - rx
                    rh = min(h + pad_bot, y + step + pad_bot) - ry
                    if rw > 0 and rh > 0:
                        region = region.united(QRect(rx, ry, rw, rh))
                else:
                    x += 1
    finally:
        buf.release()
    return region


class SpriteSet:
    NAMES = SPRITE_POSE_NAMES

    def __init__(self, directory: Path = SPRITES_DIR, *, hue_shift: int = 0):
        self.directory = directory
        self.hue_shift = hue_shift
        self.pix: dict[str, QPixmap] = {}
        self._regions: dict[tuple[str, float], QRegion] = {}
        self.reload(directory, hue_shift=hue_shift)

    def reload(self, directory: Path = SPRITES_DIR, *, hue_shift: int = 0) -> None:
        self.directory = directory
        self.hue_shift = hue_shift
        self.pix.clear()
        self._regions.clear()

        source_dir = directory
        if source_dir != SPRITES_DIR and not has_pack_sprites(source_dir):
            source_dir = SPRITES_DIR

        shift = hue_shift % 360
        apply_tint = shift != 0
        for name in self.NAMES:
            p = find_sprite_file(source_dir, name)
            if p is None:
                continue
            if apply_tint:
                try:
                    st = p.stat()
                    cache_key = (str(p), st.st_mtime_ns, st.st_size, shift)
                except OSError:
                    cache_key = None
                tinted = _TINT_CACHE.get(cache_key) if cache_key is not None else None
                if tinted is None:
                    im = _load_safe_image(p)
                    if im is None:
                        continue
                    tinted = _shift_outfit_hue(im, shift)
                    if cache_key is not None:
                        if len(_TINT_CACHE) >= _MAX_TINT_CACHE:
                            _TINT_CACHE.clear()
                        _TINT_CACHE[cache_key] = tinted
                self.pix[name] = QPixmap.fromImage(tinted)
            else:
                im = _load_safe_image(p)
                if im is not None:
                    self.pix[name] = QPixmap.fromImage(im)

    def get(self, name: str) -> QPixmap | None:
        return self.pix.get(name) or self.pix.get("peek_down") or self.pix.get("sit_idle")

    def get_region(self, name: str, scale: float = 1.0) -> QRegion:
        key = (name, round(scale, 3))
        if key not in self._regions:
            pm = self.get(name)
            self._regions[key] = build_sprite_region(pm, scale=scale) if pm is not None else QRegion()
        return self._regions[key]


def build_app_icon(sprites: SpriteSet) -> QIcon:
    """Build a square app/tray icon from the mascot sprite."""
    pm = sprites.get("sit_idle")
    if pm is not None and not pm.isNull():
        side = max(pm.width(), pm.height())
        sq = QPixmap(side, side)
        sq.fill(Qt.GlobalColor.transparent)
        p = QPainter(sq)
        p.drawPixmap((side - pm.width()) // 2, (side - pm.height()) // 2, pm)
        p.end()
        return QIcon(sq)
    icon_png = ASSETS_DIR / "icon.png"
    if icon_png.exists():
        return QIcon(str(icon_png))
    return QIcon()
