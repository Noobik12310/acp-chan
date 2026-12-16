"""Mascot sprite loading, silhouette hit-mask building, and app icon."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QIcon, QImage, QPainter, QPixmap, QRegion

from ..config import ASSETS_DIR, SPRITES_DIR


def build_sprite_region(
    pm: QPixmap, scale: float = 1.0,
    pad_x: int = 5, pad_top: int = 10, pad_bot: int = 4, step: int = 2,
) -> QRegion:
    """Build a compact QRegion hit mask from the opaque sprite silhouette."""
    im = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    if abs(scale - 1.0) > 1e-3:
        im = im.scaled(
            max(1, round(im.width() * scale)),
            max(1, round(im.height() * scale)),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
    w, h = im.width(), im.height()
    ptr = im.constBits()
    ptr.setsize(im.sizeInBytes())
    buf = memoryview(ptr)
    region = QRegion()
    for y in range(0, h, step):
        row = y * w * 4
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
    return region


class SpriteSet:
    NAMES = (
        "sit_idle", "sit_blink", "sit_sleep", "rest_phone", "rest_phone_blink",
        "peek_down", "peek_down_left", "peek_down_right", "peek_blink",
        "peek_think", "peek_call", "peek_happy_wave",
    )

    def __init__(self, directory: Path = SPRITES_DIR):
        self.pix: dict[str, QPixmap] = {}
        self._regions: dict[tuple[str, float], QRegion] = {}
        for name in self.NAMES:
            p = directory / f"{name}.png"
            if p.exists():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    self.pix[name] = pm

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
