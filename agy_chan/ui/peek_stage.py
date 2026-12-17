"""Peeking mascot stage rendered above the chat card."""
from __future__ import annotations

import math
import random
import time

from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QRegion
from PyQt6.QtWidgets import QSizePolicy, QWidget

from .. import IS_WINDOWS
from ..backends import get_backend, set_input_mask
from .effects import (
    draw_call_burst,
    draw_call_pill,
    draw_done_sparkles,
    draw_sparkles,
    draw_thought_cloud,
)
from .sprites import SpriteSet


class PeekStage(QWidget):
    """Peeking mascot stage above the chat window: clickable and draggable."""
    poked = pyqtSignal()

    GAZE_POSES = ("peek_down", "peek_down_left", "peek_down_right")
    SCALE = 0.85

    def __init__(self, sprites: SpriteSet, owner: QWidget):
        if IS_WINDOWS:
            super().__init__(owner)
        else:
            super().__init__(owner, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.sprites = sprites
        self._owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        if IS_WINDOWS:
            self.setFixedHeight(108)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Drag to move · Right-click to minimize")

        self._busy = False
        self._busy_style = 0
        self._call_reason = ""
        self._done_until = 0.0
        self._done_style = 0
        self._gaze = "peek_down"
        self._next_gaze = time.monotonic() + random.uniform(2.5, 5.0)
        self._typing_until = 0.0
        self._drag = None if IS_WINDOWS else get_backend().create_popup_drag(owner)
        self._win_press_pos: QPoint | None = None
        self._win_origin: QPoint | None = None
        self._win_dragging = False
        self._poke_t = 0.0

        self._t = 0.0
        self._blink_until = 0.0
        self._next_blink = time.monotonic() + random.uniform(2.6, 5.0)
        self._double_blink = False
        self._last_mask_key: tuple | None = None

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def _repaint(self) -> None:
        if self.isVisible():
            self.update()

    def refresh_sprites(self) -> None:
        self._last_mask_key = None
        self._update_mask()
        self._repaint()

    def _update_mask(self) -> None:
        if IS_WINDOWS:
            return
        set_input_mask(self, self.current_mask_region())

    def _desired_width(self) -> int:
        now = time.monotonic()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        if self._call_reason or done_active or (self._busy and (self._busy_style + int(self._t / 5.0)) % 3 == 1):
            return min(self._owner.width(), 240)
        if self._busy:
            return min(self._owner.width(), 150)
        return min(self._owner.width(), 124)

    def attach_to_owner(self, force_reposition: bool = False) -> None:
        if IS_WINDOWS or not self._owner.isVisible():
            return
        w = max(110, self._desired_width())
        ox = (self._owner.width() - w) // 2
        target = self._owner.mapToGlobal(QPoint(ox, -107))
        if self.isVisible() and (force_reposition or self.width() != w or self.pos() != target):
            self.hide()
        if self.width() != w or self.height() != 108:
            self.resize(w, 108)
        self.move(target)
        if not self.isVisible():
            self.show()
        self._update_mask()
        self._repaint()

    def recenter_if_slid(self) -> None:
        if IS_WINDOWS or not self._owner.isVisible():
            return
        w = max(110, self._desired_width())
        ox = (self._owner.width() - w) // 2
        target = self._owner.mapToGlobal(QPoint(ox, -107))
        if not self.isVisible() or self.width() != w or self.pos() != target:
            self.attach_to_owner(force_reposition=True)

    def _mask_state_key(self) -> tuple:
        now = time.monotonic()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        if self._call_reason:
            return ("call", int(self._t / 3.5) % 2, self._call_reason)
        if done_active:
            return ("done", self._done_style)
        if self._busy:
            return ("busy", (self._busy_style + int(self._t / 5.0)) % 3)
        return ("idle",)

    def _sync_mask(self) -> None:
        key = self._mask_state_key()
        if key != self._last_mask_key:
            self._last_mask_key = key
            if IS_WINDOWS:
                return
            if self.isVisible() and self._desired_width() != self.width():
                self.attach_to_owner(force_reposition=True)
            else:
                self._update_mask()

    def current_mask_region(self) -> QRegion:
        key = self._mask_state_key()
        self._last_mask_key = key
        kind = key[0]
        if kind == "call":
            sp_name = "peek_call"
        elif kind == "done":
            sp_name = "peek_happy_wave" if key[1] == 0 else "peek_call"
        elif kind == "busy":
            sp_name = "peek_down" if key[1] == 2 else "peek_think"
        else:
            sp_name = "peek_down"

        pm = self.sprites.get(sp_name)
        if pm is None:
            return QRegion()
        sw = pm.width() * self.SCALE
        sh = pm.height() * self.SCALE
        ox = round((self.width() - sw) / 2.0)
        oy = round(self.height() - sh)
        region = QRegion(self.sprites.get_region(sp_name, scale=self.SCALE))
        region.translate(ox, oy)
        return region

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._done_until = 0.0
            self._busy_style = random.randint(0, 2)
        self._sync_mask()
        self._repaint()

    def set_call_reason(self, reason: str) -> None:
        self._call_reason = reason
        if reason:
            self._done_until = 0.0
        self._sync_mask()
        self._repaint()

    def trigger_done(self) -> None:
        self._done_style = random.randint(0, 1)
        self._done_until = time.monotonic() + 4.5
        self._sync_mask()
        self._repaint()

    def clear_done(self) -> None:
        if self._done_until:
            self._done_until = 0.0
            self._sync_mask()
            self._repaint()

    def on_user_typing(self) -> None:
        self._done_until = 0.0
        self._gaze = "peek_down"
        self._typing_until = time.monotonic() + 1.4
        self._next_gaze = time.monotonic() + random.uniform(3.0, 5.5)
        self._sync_mask()

    def _tick(self) -> None:
        now = time.monotonic()
        self._t += 0.033
        if self._poke_t > 0.0:
            self._poke_t = max(0.0, self._poke_t - 0.08)

        done_active = now < self._done_until
        if not self._busy and not self._call_reason and not done_active:
            if now >= self._next_gaze and now >= self._typing_until:
                choices = [g for g in self.GAZE_POSES if g != self._gaze]
                self._gaze = random.choice(choices)
                self._next_gaze = now + random.uniform(2.5, 6.0)

            if now >= self._next_blink:
                self._blink_until = now + 0.14
                if not self._double_blink and random.random() < 0.22:
                    self._double_blink = True
                    self._next_blink = now + 0.24
                else:
                    self._double_blink = False
                    self._next_blink = now + random.uniform(2.5, 5.0)

        self._sync_mask()
        self._repaint()

    def paintEvent(self, _):
        p = QPainter(self)
        if IS_WINDOWS:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self.rect(), Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        now = time.monotonic()
        poke_dy = -math.sin(self._poke_t * math.pi) * 8.0 if self._poke_t > 0.0 else 0.0
        blinking = now < self._blink_until
        done_active = now < self._done_until and not self._busy and not self._call_reason
        deg = 0.0
        dx = 0.0

        if self._call_reason:
            alt = int(self._t / 3.5) % 2
            if alt == 0:
                key = "peek_call"
                dy = -abs(math.sin(self._t * 5.2)) * 5.0 + poke_dy
            else:
                key = "peek_call" if int(self._t * 3.0) % 2 == 0 else "peek_happy_wave"
                dy = -abs(math.sin(self._t * 4.0)) * 3.0 + poke_dy
                deg = math.sin(self._t * 5.5) * 3.0
        elif done_active:
            if self._done_style == 0:
                key = "peek_happy_wave"
                dy = -abs(math.sin(self._t * 5.0)) * 4.5 + poke_dy
            else:
                key = "peek_call"
                dy = -abs(math.sin(self._t * 4.2)) * 3.0 + poke_dy
                deg = math.sin(self._t * 4.2) * 2.5
        elif self._busy:
            style = (self._busy_style + int(self._t / 5.0)) % 3
            if style == 0:
                key = "peek_think"
                dy = math.sin(self._t * 2.2) * 1.5 + poke_dy
                deg = math.sin(self._t * 1.6) * 2.5
            elif style == 1:
                key = "peek_think"
                dy = math.sin(self._t * 2.4) * 1.6 + poke_dy
                dx = math.sin(self._t * 1.5) * 2.2
            else:
                key = "peek_down_left" if int(self._t / 1.1) % 2 == 0 else "peek_down_right"
                dy = (0.5 - 0.5 * math.cos(self._t * 2.4)) * 1.5 + poke_dy
        else:
            key = "peek_blink" if blinking else self._gaze
            typing_bob = math.sin(self._t * 9.0) * 0.8 if now < self._typing_until else 0.0
            dy = (0.5 - 0.5 * math.cos(self._t * 2.2)) * 1.5 + typing_bob + poke_dy

        pm = self.sprites.get(key)
        if pm is not None:
            scale = 0.85
            sw = pm.width() * scale
            sh = pm.height() * scale
            x = (self.width() - sw) / 2.0 + dx
            y = self.height() - sh + dy + (1.0 if IS_WINDOWS else 0.0)
            if abs(deg) < 0.05:
                p.drawPixmap(QRectF(x, y, sw, sh), pm, QRectF(pm.rect()))
            else:
                p.save()
                p.translate(x + sw / 2.0, y + sh)
                p.rotate(deg)
                p.drawPixmap(QRectF(-sw / 2.0, -sh, sw, sh), pm, QRectF(pm.rect()))
                p.restore()

        w = float(self.width())
        if self._call_reason:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            if int(self._t / 3.5) % 2 == 1:
                draw_call_burst(p, min(w - 22.0, w / 2.0 + 46.0), 24.0 + dy, self._t)
            draw_call_pill(p, self._call_reason, w / 2.0 + 52.0, 14.0 + dy * 0.5, pulse, max_w=w)
        elif done_active:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            draw_done_sparkles(p, w / 2.0, 42.0 + dy, self._t)
            label = "Done!" if self._done_style == 0 else "All set!"
            draw_call_pill(p, label, w / 2.0 + 52.0, 14.0 + dy * 0.5, pulse, accent="#ffd166", max_w=w)
        elif self._busy:
            style = (self._busy_style + int(self._t / 5.0)) % 3
            if style == 1:
                draw_thought_cloud(p, w / 2.0 + 56.0, 22.0 + dy, self._t, max_w=w)
            else:
                draw_sparkles(p, w / 2.0, 44.0 + dy, self._t, radius=58.0)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton and self.current_mask_region().contains(e.position().toPoint()):
            self._owner.hide()
            return
        if e.button() == Qt.MouseButton.LeftButton and self.current_mask_region().contains(e.position().toPoint()):
            if IS_WINDOWS:
                self._win_press_pos = e.globalPosition().toPoint()
                self._win_origin = self._owner.pos()
                self._win_dragging = False
            else:
                self._drag.start(e.position().toPoint())

    def mouseMoveEvent(self, e):
        if IS_WINDOWS:
            if self._win_press_pos is not None and self._win_origin is not None:
                gp = e.globalPosition().toPoint()
                delta = gp - self._win_press_pos
                if not self._win_dragging and delta.manhattanLength() > 6:
                    self._win_dragging = True
                if self._win_dragging:
                    self._owner.move(self._win_origin + delta)
            return
        self._drag.move(e.position().toPoint())

    def mouseReleaseEvent(self, e):
        if IS_WINDOWS:
            if e.button() == Qt.MouseButton.LeftButton and self._win_press_pos is not None:
                was_click = not self._win_dragging
                self._win_press_pos = None
                self._win_origin = None
                self._win_dragging = False
                if was_click:
                    self._poke_t = 1.0
                    self.clear_done()
                    self.poked.emit()
            return
        if e.button() == Qt.MouseButton.LeftButton and self._drag.end():
            self._poke_t = 1.0
            self.clear_done()
            self.poked.emit()

