"""Procedural 2D animations and overlay badges drawn over the mascot."""
from __future__ import annotations

import math

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient


def draw_pixmap_tilted(p: QPainter, pm: QPixmap, x: float, y: float, deg: float) -> None:
    if abs(deg) < 0.05:
        p.drawPixmap(QPoint(round(x), round(y)), pm)
        return
    p.save()
    px = x + pm.width() / 2.0
    py = y + pm.height()
    p.translate(px, py)
    p.rotate(deg)
    p.drawPixmap(QPoint(round(-pm.width() / 2.0), round(-pm.height())), pm)
    p.restore()


def draw_sparkles(p: QPainter, cx: float, cy: float, phase: float, radius: float = 34.0) -> None:
    colors = (QColor("#56ccf2"), QColor("#9a8cff"), QColor("#f29bd4"))
    p.save()
    for i in range(3):
        ang = phase * 1.9 + i * (2.0 * math.pi / 3.0)
        sx = cx + math.cos(ang) * radius
        sy = cy + math.sin(ang * 1.3) * 14.0
        alpha = int(155 + 90 * math.sin(phase * 3.2 + i * 1.7))
        c = QColor(colors[i])
        c.setAlpha(max(40, min(255, alpha)))
        sz = 5.0 + 1.8 * math.sin(phase * 2.5 + i)
        star = QPainterPath()
        star.moveTo(sx, sy - sz)
        star.quadTo(sx, sy, sx + sz, sy)
        star.quadTo(sx, sy, sx, sy + sz)
        star.quadTo(sx, sy, sx - sz, sy)
        star.quadTo(sx, sy, sx, sy - sz)
        p.fillPath(star, c)
    p.restore()


def draw_thought_cloud(p: QPainter, cx: float, cy: float, phase: float, max_w: float | None = None) -> None:
    if max_w is not None:
        cx = min(cx, max_w - 42.0)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bg = QColor("#202436")
    bg.setAlpha(235)
    p.setBrush(QBrush(bg))
    p.setPen(QPen(QColor("#69c7ff"), 1.3))
    p.drawEllipse(QRectF(cx - 26, cy + 16, 6, 6))
    p.drawEllipse(QRectF(cx - 18, cy + 7, 9, 9))
    cloud = QRectF(cx - 10, cy - 16, 46, 24)
    p.drawRoundedRect(cloud, 12, 12)
    for i in range(3):
        b = 0.5 + 0.5 * math.sin(phase * 4.5 - i * 1.0)
        dc = QColor("#9cd4ff")
        dc.setAlpha(int(100 + 155 * b))
        p.setBrush(dc)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx + i * 11, cy - 6 - b * 2.5, 5, 5))
    p.restore()


def draw_dream_bubble(p: QPainter, cx: float, cy: float, phase: float) -> None:
    icons = ("✦", "♡", "☁", "⚡")
    idx = int(phase / 2.2) % len(icons)
    bob = math.sin(phase * 1.8) * 2.5
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bg = QColor("#24223a")
    bg.setAlpha(230)
    p.setBrush(QBrush(bg))
    p.setPen(QPen(QColor("#a89cff"), 1.3))
    p.drawEllipse(QRectF(cx - 18, cy + 14 + bob * 0.4, 5, 5))
    p.drawEllipse(QRectF(cx - 11, cy + 6 + bob * 0.7, 8, 8))
    rect = QRectF(cx - 3, cy - 18 + bob, 32, 24)
    p.drawRoundedRect(rect, 12, 12)
    p.setPen(QColor("#f29bd4" if idx % 2 else "#7fd8ff"))
    font = QFont()
    font.setPixelSize(13)
    p.setFont(font)
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, icons[idx])
    p.restore()


_SCREEN_BASE_CACHE: dict[int, QImage] = {}


def draw_phone_glow(p: QPainter, pm: QPixmap, x: float, y: float, deg: float, phase: float) -> None:
    """Draw `pm` lit on its face/chest/hands by screen light clipped strictly to the sprite alpha."""
    key = pm.cacheKey()
    base = _SCREEN_BASE_CACHE.get(key)
    if base is None:
        if len(_SCREEN_BASE_CACHE) >= 8:
            _SCREEN_BASE_CACHE.clear()
        base = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        _SCREEN_BASE_CACHE[key] = base

    w, h = base.width(), base.height()
    pulse = 0.5 + 0.35 * math.sin(phase * 3.0) + 0.15 * math.sin(phase * 7.3)
    pulse = max(0.0, min(1.0, pulse))

    light = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    light.fill(QColor(0, 0, 0, 0))
    lp = QPainter(light)
    lp.setRenderHint(QPainter.RenderHint.Antialiasing)
    lp.setPen(Qt.PenStyle.NoPen)

    # Upward screen cast from device (~0.55, 0.53) across chest, hands, chin, and face
    a_cast = int(42 + 65 * pulse)
    g1 = QRadialGradient(QPointF(w * 0.50, h * 0.41), w * 0.31, QPointF(w * 0.55, h * 0.53))
    c0 = QColor("#4ad2ff")
    c0.setAlpha(a_cast)
    c1 = QColor("#2fb8ff")
    c1.setAlpha(int(a_cast * 0.48))
    c2 = QColor("#2fb8ff")
    c2.setAlpha(0)
    g1.setColorAt(0.0, c0)
    g1.setColorAt(0.55, c1)
    g1.setColorAt(1.0, c2)
    lp.setBrush(g1)
    lp.drawEllipse(QPointF(w * 0.50, h * 0.41), w * 0.31, h * 0.29)

    # Focused lower-face / glasses / chin bounce highlight
    a_face = int(38 + 62 * pulse)
    g2 = QRadialGradient(QPointF(w * 0.48, h * 0.33), w * 0.19, QPointF(w * 0.50, h * 0.38))
    f0 = QColor("#7ce6ff")
    f0.setAlpha(a_face)
    f1 = QColor("#45ccff")
    f1.setAlpha(int(a_face * 0.42))
    f2 = QColor("#45ccff")
    f2.setAlpha(0)
    g2.setColorAt(0.0, f0)
    g2.setColorAt(0.55, f1)
    g2.setColorAt(1.0, f2)
    lp.setBrush(g2)
    lp.drawEllipse(QPointF(w * 0.48, h * 0.33), w * 0.19, h * 0.16)

    lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    lp.drawImage(0, 0, base)
    lp.end()

    out = QImage(base)
    op = QPainter(out)
    op.setCompositionMode(QPainter.CompositionMode.CompositionMode_SoftLight)
    op.drawImage(0, 0, light)
    op.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
    op.setOpacity(0.55)
    op.drawImage(0, 0, light)
    op.setOpacity(1.0)
    op.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    op.drawImage(0, 0, base)
    op.end()

    if abs(deg) < 0.05:
        p.drawImage(QPoint(round(x), round(y)), out)
        return
    p.save()
    p.translate(x + w / 2.0, y + h)
    p.rotate(deg)
    p.drawImage(QPoint(round(-w / 2.0), round(-h)), out)
    p.restore()


def draw_done_sparkles(p: QPainter, cx: float, cy: float, phase: float) -> None:
    palette = (QColor("#ffd166"), QColor("#f29bd4"), QColor("#56ccf2"))
    p.save()
    for i in range(5):
        prog = (phase * 0.75 + i * 0.2) % 1.0
        ang = -math.pi * 0.85 + i * 0.42
        dist = 32.0 + prog * 34.0
        sx = cx + math.cos(ang) * dist * 1.15
        sy = cy + math.sin(ang) * dist * 0.65 - prog * 14.0
        alpha = int(240 * math.sin(prog * math.pi))
        c = QColor(palette[i % len(palette)])
        c.setAlpha(max(0, min(255, alpha)))
        sz = 4.5 + 2.5 * math.sin(prog * math.pi)
        star = QPainterPath()
        star.moveTo(sx, sy - sz)
        star.quadTo(sx, sy, sx + sz, sy)
        star.quadTo(sx, sy, sx, sy + sz)
        star.quadTo(sx, sy, sx - sz, sy)
        star.quadTo(sx, sy, sx, sy - sz)
        p.fillPath(star, c)
    p.restore()


def draw_call_burst(p: QPainter, cx: float, cy: float, phase: float) -> None:
    p.save()
    pulse = 0.5 + 0.5 * math.sin(phase * 7.5)
    c = QColor("#ffd166" if pulse > 0.5 else "#f29bd4")
    c.setAlpha(int(150 + 100 * pulse))
    p.setPen(QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for ang_deg in (-55, -25, 5):
        ang = math.radians(ang_deg)
        r0 = 8.0 + pulse * 3.0
        r1 = 16.0 + pulse * 4.0
        p.drawLine(
            QPoint(round(cx + math.cos(ang) * r0), round(cy + math.sin(ang) * r0)),
            QPoint(round(cx + math.cos(ang) * r1), round(cy + math.sin(ang) * r1)),
        )
    p.restore()


def draw_sleep_zs(p: QPainter, ox: float, oy: float, phase: float, count: int = 3) -> None:
    p.save()
    font = QFont()
    font.setBold(True)
    items = (("z", 11), ("Z", 14), ("Z", 17))[:count]
    for i, (ch, sz) in enumerate(items):
        prog = (phase * 0.38 + i * 0.33) % 1.0
        alpha = int(255 * math.sin(prog * math.pi))
        x = ox + math.sin(prog * 4.5 + i) * 6.0 + prog * 14.0
        y = oy - prog * 34.0
        font.setPixelSize(sz)
        p.setFont(font)
        p.setPen(QColor(150, 220, 255, max(0, min(255, alpha))))
        p.drawText(QPoint(int(x), int(y)), ch)
    p.restore()


def draw_call_pill(
    p: QPainter, text: str, x: float, y: float, pulse: float,
    accent: str = "#f29bd4", max_w: float | None = None,
) -> None:
    p.save()
    font = QFont()
    font.setPixelSize(11)
    font.setBold(True)
    p.setFont(font)
    fm = p.fontMetrics()
    tw = fm.horizontalAdvance(text) + 16
    th = 22
    if max_w is not None:
        x = max(6.0, min(x, max_w - tw - 6.0))
    rect = QRectF(x, y, tw, th)
    bg = QColor("#2a2240")
    border = QColor(accent if pulse > 0.5 else "#69c7ff")
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(bg))
    p.setPen(QPen(border, 1.5))
    p.drawRoundedRect(rect, 11, 11)
    p.setPen(QColor("#ffffff"))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    p.restore()

