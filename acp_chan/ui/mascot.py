"""Collapsed corner mascot window and Wayland popup canvas."""
from __future__ import annotations

import math
import random
import time
from typing import Callable

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QPainter, QRegion
from PyQt6.QtWidgets import QMenu, QWidget

from .. import IS_WINDOWS
from ..backends import get_backend, set_input_mask
from .effects import (
    draw_call_burst,
    draw_call_pill,
    draw_done_sparkles,
    draw_dream_bubble,
    draw_phone_glow,
    draw_pixmap_tilted,
    draw_sleep_zs,
    draw_sparkles,
    draw_thought_cloud,
)
from .sprites import SpriteSet


class MascotCanvas(QWidget):
    """Mascot popup window (xdg_popup): receives clicks outside the 10x10 anchor and stays hidden from screenshotters."""

    def __init__(self, owner: MascotWindow):
        super().__init__(owner, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self._owner = owner
        self._drag = get_backend().create_popup_drag(owner)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setFixedSize(owner.CANVAS_W, owner.CANVAS_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("ACP-chan — click to open chat")

    def paintEvent(self, _):
        p = QPainter(self)
        self._owner._paint_mascot(p, self.width(), self.height())

    def enterEvent(self, e) -> None:
        self._owner._hover = True
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._owner._hover = False
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag.start(e.position().toPoint())
            self._owner.wake()

    def mouseMoveEvent(self, e):
        self._drag.move(e.position().toPoint())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._drag.end():
            self._owner.clicked.emit()

    def contextMenuEvent(self, e):
        self._owner._open_context_menu(e.globalPos(), parent=self)


class MascotWindow(QWidget):
    """Mascot window (10x10 anchor + canvas on Wayland; single translucent window on Windows)."""
    clicked = pyqtSignal()
    quit_requested = pyqtSignal()
    reset_position_requested = pyqtSignal()
    agent_selected = pyqtSignal(str)
    mascot_selected = pyqtSignal(str)

    ANCHOR_SIZE = 10
    CANVAS_W = 188
    CANVAS_H = 184
    CANVAS_OX = -178
    CANVAS_OY = -174

    SLEEP_IDLE_SECS = 35.0
    REST_MODES = ("sit", "phone", "nod")
    SLEEP_MODES = ("sleep_zzz", "sleep_dream")

    def __init__(self, sprites: SpriteSet):
        super().__init__()
        self.sprites = sprites
        self.setWindowTitle("ACP-chan")
        if IS_WINDOWS:
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setFixedSize(self.CANVAS_W, self.CANVAS_H)
            self.setMouseTracking(True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setFixedSize(self.ANCHOR_SIZE, self.ANCHOR_SIZE)
        self.setToolTip("ACP-chan — click to open chat")

        self._allow_close = False
        self._busy = False
        self._call_reason = ""
        self._done_until = 0.0
        self._done_variant = 0
        self._manual_sleep = False
        self._sleeping_now = False
        self._sleep_mode = "sleep_zzz"
        self._rest_mode = "sit"
        self._next_rest_switch = time.monotonic() + random.uniform(22.0, 38.0)

        self._hover = False
        self._hover_lift = 0.0
        self._last_wake = time.monotonic()

        self._t = 0.0
        self._blink_until = 0.0
        self._next_blink = time.monotonic() + random.uniform(2.6, 5.0)
        self._double_blink = False
        self._last_mask_key: tuple | None = None

        self._win_press_pos: QPoint | None = None
        self._win_origin: QPoint | None = None
        self._win_dragging = False

        self.canvas: MascotCanvas | None = None if IS_WINDOWS else MascotCanvas(self)
        self._get_agents: Callable[[], list[tuple[str, str, bool]]] | None = None
        self._get_mascots: Callable[[], list[tuple[str, str, bool]]] | None = None

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def _attach_canvas(self, force_reposition: bool = False) -> None:
        if self.canvas is None or not self.isVisible():
            return
        target = self.mapToGlobal(QPoint(self.CANVAS_OX, self.CANVAS_OY))
        if self.canvas.isVisible() and (force_reposition or self.canvas.pos() != target):
            self.canvas.hide()
        self.canvas.move(target)
        if not self.canvas.isVisible():
            self.canvas.show()
        self._update_mask()
        self.canvas.update()

    def _recenter_canvas_if_slid(self) -> None:
        if self.canvas is None or not self.isVisible():
            return
        target = self.mapToGlobal(QPoint(self.CANVAS_OX, self.CANVAS_OY))
        if not self.canvas.isVisible() or self.canvas.pos() != target:
            self._attach_canvas(force_reposition=True)

    def _repaint(self) -> None:
        if self.canvas is None:
            if self.isVisible():
                self.update()
        elif self.canvas.isVisible():
            self.canvas.update()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._done_until = 0.0
            self._manual_sleep = False
            self._sleeping_now = False
            self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def set_call_reason(self, reason: str) -> None:
        self._call_reason = reason
        if reason:
            self._done_until = 0.0
            self._manual_sleep = False
            self._sleeping_now = False
            self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def trigger_done(self) -> None:
        self._done_variant = random.randint(0, 1)
        self._done_until = time.monotonic() + 6.0
        self._manual_sleep = False
        self._sleeping_now = False
        self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def clear_done(self) -> None:
        if self._done_until:
            self._done_until = 0.0
            self._sync_mask()
            self._repaint()

    def wake(self) -> None:
        self._manual_sleep = False
        self._sleeping_now = False
        self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def _enter_sleep(self, manual: bool = False) -> None:
        if not self._sleeping_now:
            self._sleep_mode = random.choice(self.SLEEP_MODES)
        self._sleeping_now = True
        if manual:
            self._manual_sleep = True

    def _is_sleeping(self) -> bool:
        if self._call_reason or self._busy or time.monotonic() < self._done_until:
            return False
        if self._manual_sleep:
            return True
        return (time.monotonic() - self._last_wake) >= self.SLEEP_IDLE_SECS

    def _mask_state_key(self) -> tuple:
        now = time.monotonic()
        sleeping = self._is_sleeping()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        if self._call_reason:
            return ("call", int(self._t / 3.5) % 2, self._call_reason)
        if done_active:
            return ("done", self._done_variant)
        if self._busy:
            return ("busy", int(self._t / 5.0) % 2)
        if sleeping:
            return ("sleep", self._sleep_mode)
        return ("rest", self._rest_mode)

    def _update_mask(self) -> None:
        key = self._mask_state_key()
        self._last_mask_key = key
        if self.canvas is None:
            return
        kind = key[0]
        if kind == "call":
            sp_name = "peek_call" if key[1] == 0 else "peek_happy_wave"
        elif kind == "done":
            sp_name = "peek_happy_wave" if key[1] == 0 else "peek_call"
        elif kind == "busy":
            sp_name = "peek_think"
        elif kind == "sleep":
            sp_name = "sit_sleep"
        else:
            sp_name = "rest_phone" if key[1] == "phone" else "sit_idle"

        set_input_mask(self, QRegion())
        pm = self.sprites.get(sp_name)
        if pm is None:
            set_input_mask(self.canvas, QRegion())
            return
        ox = round((self.CANVAS_W - pm.width()) / 2.0)
        oy = round(self.CANVAS_H - pm.height() - 4.0)
        region = QRegion(self.sprites.get_region(sp_name, scale=1.0))
        region.translate(ox, oy)
        set_input_mask(self.canvas, region)

    def _sync_mask(self) -> None:
        if self._mask_state_key() != self._last_mask_key:
            self._update_mask()

    def _cycle_pose(self) -> None:
        if self._is_sleeping():
            self._sleep_mode = self.SLEEP_MODES[(self.SLEEP_MODES.index(self._sleep_mode) + 1) % len(self.SLEEP_MODES)]
        else:
            choices = [m for m in self.REST_MODES if m != self._rest_mode]
            self._rest_mode = random.choice(choices)
            self._next_rest_switch = time.monotonic() + random.uniform(24.0, 42.0)
        self._sync_mask()
        self._repaint()

    def _tick(self) -> None:
        now = time.monotonic()
        self._t += 0.033
        sleeping = self._is_sleeping()
        target_lift = 5.0 if (self._hover and not sleeping) else 0.0
        self._hover_lift += (target_lift - self._hover_lift) * 0.28

        if sleeping and not self._sleeping_now:
            self._enter_sleep(manual=False)
        elif not sleeping:
            self._sleeping_now = False

        if not sleeping and not self._busy and not self._call_reason and now >= self._next_rest_switch:
            choices = [m for m in self.REST_MODES if m != self._rest_mode]
            self._rest_mode = random.choice(choices)
            self._next_rest_switch = now + random.uniform(22.0, 42.0)

        if now >= self._next_blink and not sleeping and self._rest_mode != "nod":
            self._blink_until = now + 0.14
            if not self._double_blink and random.random() < 0.22:
                self._double_blink = True
                self._next_blink = now + 0.24
            else:
                self._double_blink = False
                self._next_blink = now + random.uniform(2.6, 5.2)

        self._sync_mask()
        self._repaint()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        if IS_WINDOWS:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            self._paint_mascot(p, self.width(), self.height())

    def _paint_mascot(self, p: QPainter, cw: int, ch: int) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        now = time.monotonic()
        blinking = now < self._blink_until
        sleeping = self._is_sleeping()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        deg = 0.0
        dx = 0.0

        if self._call_reason:
            alt = int(self._t / 3.5) % 2
            key = "peek_call" if alt == 0 else "peek_happy_wave"
            dy = (-abs(math.sin(self._t * 5.2)) * 6.0 if alt == 0 else -abs(math.sin(self._t * 4.2)) * 3.5) - self._hover_lift
            deg = 0.0 if alt == 0 else math.sin(self._t * 5.5) * 3.0
        elif done_active:
            key = "peek_happy_wave" if self._done_variant == 0 else "peek_call"
            dy = -abs(math.sin(self._t * 5.0)) * 5.0 - self._hover_lift
            deg = math.sin(self._t * 4.0) * 2.5
        elif self._busy:
            alt = int(self._t / 5.0) % 2
            key = "peek_think"
            dy = math.sin(self._t * 2.4) * 1.8 - self._hover_lift
            dx = math.sin(self._t * 1.5) * 1.5
            deg = math.sin(self._t * 1.6) * 2.2 if alt == 0 else 0.0
        elif sleeping:
            key = "sit_sleep"
            dy = math.sin(self._t * 1.4) * 1.5 - self._hover_lift
            deg = -3.0 if self._sleep_mode == "sleep_dream" else 0.0
        elif self._rest_mode == "phone":
            key = "rest_phone_blink" if blinking else "rest_phone"
            dy = math.sin(self._t * 2.2) * 1.6 + abs(math.sin(self._t * 7.0)) * 0.5 - self._hover_lift
        elif self._rest_mode == "nod":
            # nodding off: smooth downward droop followed by a quick startle
            cycle = self._t % 4.5
            if cycle < 3.4:
                droop = math.sin((cycle / 3.4) * (math.pi * 0.5))
                deg = droop * 4.2
                dy = droop * 2.5 - self._hover_lift
                key = "sit_blink"
            elif cycle < 3.7:
                deg = -1.2
                dy = -2.0 - self._hover_lift
                key = "sit_idle"
            else:
                deg = 0.0
                dy = math.sin(self._t * 2.2) * 1.5 - self._hover_lift
                key = "sit_idle"
        else:
            key = "sit_blink" if blinking else "sit_idle"
            dy = math.sin(self._t * 2.3) * 2.0 - self._hover_lift
            deg = math.sin(self._t * 1.2) * 2.0

        pm = self.sprites.get(key)
        if pm is not None:
            x = (cw - pm.width()) / 2.0 + dx
            y = ch - pm.height() - 4.0 + dy
            if self._rest_mode == "phone" and not sleeping and not self._busy and not self._call_reason and not done_active:
                draw_phone_glow(p, cw * 0.57, ch * 0.49 + dy, self._t)
            draw_pixmap_tilted(p, pm, x, y, deg)
        else:
            r = QRect(0, 0, cw, ch).adjusted(58, 58, -58, -58)
            p.setBrush(QColor("#7c6cff"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(r)

        if self._call_reason:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            if int(self._t / 3.5) % 2 == 1:
                draw_call_burst(p, cw * 0.72, 34.0 + dy, self._t)
            draw_call_pill(p, self._call_reason, 22.0, 6.0 + dy * 0.5, pulse)
        elif done_active:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            draw_done_sparkles(p, cw / 2.0, 62.0 + dy, self._t)
            draw_call_pill(p, "Done!", 58.0, 6.0 + dy * 0.5, pulse, accent="#ffd166")
        elif self._busy:
            if int(self._t / 5.0) % 2 == 0:
                draw_sparkles(p, cw / 2.0, 58.0 + dy, self._t, radius=54.0)
            else:
                draw_thought_cloud(p, cw * 0.72, 24.0 + dy, self._t)
        elif sleeping:
            if self._sleep_mode == "sleep_dream":
                draw_dream_bubble(p, cw * 0.74, 28.0 + dy, self._t)
                draw_sleep_zs(p, cw * 0.25, 48.0 + dy, self._t, count=1)
            else:
                draw_sleep_zs(p, cw * 0.70, 42.0 + dy, self._t, count=3)

    def enterEvent(self, e) -> None:
        if IS_WINDOWS:
            self._hover = True
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if IS_WINDOWS:
            self._hover = False
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if IS_WINDOWS and e.button() == Qt.MouseButton.LeftButton:
            self._win_press_pos = e.globalPosition().toPoint()
            self._win_origin = self.pos()
            self._win_dragging = False
            self.wake()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if IS_WINDOWS and self._win_press_pos is not None and self._win_origin is not None:
            gp = e.globalPosition().toPoint()
            delta = gp - self._win_press_pos
            if not self._win_dragging and delta.manhattanLength() > 6:
                self._win_dragging = True
            if self._win_dragging:
                self.move(self._win_origin + delta)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if IS_WINDOWS and e.button() == Qt.MouseButton.LeftButton and self._win_press_pos is not None:
            was_click = not self._win_dragging
            self._win_press_pos = None
            self._win_origin = None
            self._win_dragging = False
            if was_click:
                self.clicked.emit()
            return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e) -> None:
        if IS_WINDOWS:
            self._open_context_menu(e.globalPos(), parent=self)
            return
        super().contextMenuEvent(e)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._timer.isActive():
            self._timer.start(33)
        if self.canvas is not None:
            self._attach_canvas()
            QTimer.singleShot(50, self._attach_canvas)
            QTimer.singleShot(260, self._recenter_canvas_if_slid)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        if self.canvas is not None:
            self.canvas.hide()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:
        if not self._allow_close:
            e.ignore()

    def set_switcher_providers(
        self,
        get_agents: Callable[[], list[tuple[str, str, bool]]] | None,
        get_mascots: Callable[[], list[tuple[str, str, bool]]] | None,
    ) -> None:
        self._get_agents = get_agents
        self._get_mascots = get_mascots

    def refresh_sprites(self, name: str = "ACP-chan") -> None:
        tip = f"{name} — click to open chat"
        self.setToolTip(tip)
        if self.canvas is not None:
            self.canvas.setToolTip(tip)
        self._last_mask_key = None
        self._update_mask()
        self._repaint()

    def _open_context_menu(self, global_pos: QPoint, parent: QWidget | None = None) -> None:
        m = QMenu(parent or self)
        open_act = QAction("Open chat", m)
        open_act.triggered.connect(self.clicked.emit)
        m.addAction(open_act)

        if self._get_agents is not None:
            agents = self._get_agents()
            if agents:
                sub = m.addMenu("Switch agent")
                for aid, label, is_cur in agents:
                    mark = "✓ " if is_cur else "   "
                    act = QAction(f"{mark}{label}", sub)
                    act.triggered.connect(lambda _=False, pid=aid: self.agent_selected.emit(pid))
                    sub.addAction(act)

        if self._get_mascots is not None:
            mascots = self._get_mascots()
            if mascots:
                sub = m.addMenu("Switch mascot")
                for mid, label, is_cur in mascots:
                    mark = "✓ " if is_cur else "   "
                    act = QAction(f"{mark}{label}", sub)
                    act.triggered.connect(lambda _=False, m_id=mid: self.mascot_selected.emit(m_id))
                    sub.addAction(act)

        pose_act = QAction("Switch pose", m)
        pose_act.triggered.connect(self._cycle_pose)
        m.addAction(pose_act)

        sleep_lbl = "Wake up" if self._is_sleeping() else "Sleep"
        sleep_act = QAction(sleep_lbl, m)
        sleep_act.triggered.connect(self._toggle_sleep)
        m.addAction(sleep_act)

        if IS_WINDOWS:
            reset_act = QAction("Reset position", m)
            reset_act.triggered.connect(self.reset_position_requested.emit)
            m.addAction(reset_act)

        m.addSeparator()
        quit_act = QAction("Quit", m)
        quit_act.triggered.connect(self.quit_requested.emit)
        m.addAction(quit_act)
        m.exec(global_pos)

    def _toggle_sleep(self) -> None:
        if self._is_sleeping():
            self.wake()
        else:
            self._enter_sleep(manual=True)
            self._repaint()

