"""Compact floating chat window with tool cards, permissions, and PeekStage."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QImage, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizeGrip,
    QVBoxLayout,
    QWidget,
)

from .. import IS_WINDOWS
from ..acp_client import AcpClient
from ..config import DEFAULT_PERSONA, update_config
from ..mascots import MascotPack, discover_mascots, get_mascot_pack, is_default_persona_prompt
from ..providers import is_provider_available, load_providers
from .peek_stage import PeekStage
from .sprites import SpriteSet
from .widgets import (
    STYLE,
    ChatScrollArea,
    Input,
    MessageView,
    build_style,
    encode_image_for_prompt,
    first_image_url_path,
    load_image_file_safely,
)


def _format_cwd_label(path_str: str) -> str:
    """Format a project folder path compactly relative to home when possible."""
    if not path_str:
        return "~"
    try:
        p = Path(path_str)
        home = Path.home()
        if p == home:
            return "~"
        rel = p.relative_to(home)
        return f"~/{rel.as_posix()}"
    except (ValueError, OSError):
        return path_str


class _HeaderBar(QWidget):
    """Draggable chat header bar without monkey-patching QWidget event handlers."""

    def __init__(self, owner: ChatWindow):
        super().__init__(objectName="header")
        self._owner = owner

    def mousePressEvent(self, e) -> None:
        self._owner._header_mouse_press(e)

    def mouseMoveEvent(self, e) -> None:
        self._owner._header_mouse_move(e)

    def mouseReleaseEvent(self, e) -> None:
        self._owner._header_mouse_release(e)


class ChatWindow(QWidget):
    screenshot_send_requested = pyqtSignal(str)
    reset_position_requested = pyqtSignal()
    about_to_hide = pyqtSignal()
    visibility_changed = pyqtSignal(bool)
    permission_answered = pyqtSignal()
    call_acknowledged = pyqtSignal()
    agent_selected = pyqtSignal(str)
    mascot_selected = pyqtSignal(str)

    PERMISSION_CLICK_GUARD_MS = 350
    STREAM_RENDER_INTERVAL_MS = 40
    MAX_MESSAGES = 400
    HYPR_DEFAULT_SIZE = (270, 355)
    WIN_DEFAULT_SIZE = (270, 463)

    def __init__(self, client: AcpClient, cfg: dict, sprites: SpriteSet):
        super().__init__()
        self.client, self.cfg = client, cfg
        self._allow_close = False
        self._stream_lbl: MessageView | None = None
        self._stream_buf = ""
        self._stream_dirty = False
        self._stream_timer = QTimer(self)
        self._stream_timer.setSingleShot(True)
        self._stream_timer.timeout.connect(self._flush_stream)
        self._tool_widgets: dict[str, MessageView] = {}
        self._bubbles: list[tuple[MessageView, str]] = []
        self._cards: list[tuple[QFrame, MessageView | None]] = []
        self._pending_permissions: list[Callable[[], None]] = []
        self._models: list[dict] = []
        self._cur_model = client.current_model_id
        self._modes: list[dict] = []
        self._cur_mode = client.current_mode_id
        self._supports_images = True
        self._supports_history = True
        self._mascot_packs: list[MascotPack] = []
        self._status_override = f"{client.active_provider().name}…"
        self._stick_to_bottom = True
        self._attached_image_b64: str | None = None
        self._attached_image_label = ""

        self.setObjectName("chat")
        self.setWindowTitle("ACP-chan Chat")
        self.setAcceptDrops(True)
        if IS_WINDOWS:
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setMinimumSize(250, 358)
            self.resize(*self.WIN_DEFAULT_SIZE)
        else:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setMinimumSize(250, 250)
            self.resize(*self.HYPR_DEFAULT_SIZE)
        self.setStyleSheet(STYLE)

        self._win_drag_press: QPoint | None = None
        self._win_drag_origin: QPoint | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        if IS_WINDOWS:
            self.peek_stage = PeekStage(sprites, self)
            self.peek_stage.poked.connect(self.call_acknowledged.emit)
            root.addWidget(self.peek_stage, 0)

        # chat card
        card_frame = QFrame(objectName="chatcard")
        self._card_frame = card_frame
        card_layout = QVBoxLayout(card_frame)
        card_layout.setContentsMargins(1, 1, 1, 1)
        card_layout.setSpacing(0)

        # compact single-line header (~32px)
        header = _HeaderBar(self)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(8, 4, 6, 4)
        hl.setSpacing(4)

        self.model_btn = QPushButton("✦ connecting…", objectName="status", toolTip="Switch model")
        self.model_btn.setFlat(True)
        self.model_btn.setMinimumWidth(50)
        self.model_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.model_btn.clicked.connect(self._open_model_menu)

        self.mode_btn = QPushButton(self._cur_mode, objectName="modebtn", toolTip="Agent mode")
        self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.clicked.connect(self._open_mode_menu)

        hl.addWidget(self.model_btn, 0)
        hl.addWidget(self.mode_btn, 0)
        hl.addStretch(1)

        self.persona_btn = QPushButton("♡", objectName="personabtn")
        self.persona_btn.clicked.connect(self._toggle_persona_panel)
        self.hist_btn = QPushButton("🕘", toolTip="Chat history")
        self.hist_btn.clicked.connect(self._request_history)
        self.new_btn = QPushButton("🗑", toolTip="New chat")
        self.new_btn.clicked.connect(self.new_chat)
        reset_btn = QPushButton("↘", toolTip="Reset to default position")
        reset_btn.clicked.connect(self.reset_position_requested.emit)
        hide_btn = QPushButton("—", toolTip="Minimize (Esc)")
        hide_btn.clicked.connect(self.hide)
        for b in (self.persona_btn, self.hist_btn, self.new_btn, reset_btn, hide_btn):
            b.setFixedSize(24, 24)
            hl.addWidget(b)
        card_layout.addWidget(header)

        # slim project folder (cwd) bar
        cwd_bar = QWidget(objectName="cwdbar")
        cwd_bar.setFixedHeight(22)
        cl = QHBoxLayout(cwd_bar)
        cl.setContentsMargins(8, 2, 8, 2)
        cl.setSpacing(4)
        self.cwd_btn = QPushButton("", objectName="cwdbtn")
        self.cwd_btn.setFlat(True)
        self.cwd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cwd_btn.clicked.connect(self._open_cwd_menu)
        cl.addWidget(self.cwd_btn, 1)
        card_layout.addWidget(cwd_bar)

        # inline collapsible mascot + persona editor
        self._persona_panel = QFrame(objectName="personapanel")
        self._persona_panel.setVisible(False)
        pl = QVBoxLayout(self._persona_panel)
        pl.setContentsMargins(8, 6, 8, 7)
        pl.setSpacing(5)
        pmascot_row = QHBoxLayout()
        pmascot_row.setSpacing(6)
        pmascot_row.addWidget(QLabel("Mascot:"))
        self._mascot_combo = QComboBox()
        self._mascot_combo.currentIndexChanged.connect(self._on_mascot_combo_changed)
        pmascot_row.addWidget(self._mascot_combo, 1)
        pl.addLayout(pmascot_row)

        self._sync_mascot_chk = QCheckBox("Auto-switch with agent")
        pl.addWidget(self._sync_mascot_chk)

        ptop = QHBoxLayout()
        ptop.setSpacing(6)
        self._persona_chk = QCheckBox("Persona")
        self._persona_reset_btn = QPushButton("Default")
        self._persona_reset_btn.clicked.connect(self._reset_persona_default)
        ptop.addWidget(self._persona_chk)
        ptop.addStretch(1)
        ptop.addWidget(self._persona_reset_btn)
        pl.addLayout(ptop)

        self._persona_edit = QPlainTextEdit()
        self._persona_edit.setPlaceholderText("Custom system prompt for mascot…")
        self._persona_edit.setFixedHeight(84)
        pl.addWidget(self._persona_edit)

        pbot = QHBoxLayout()
        pbot.setSpacing(6)
        pbot.addStretch(1)
        cancel_persona_btn = QPushButton("Cancel")
        cancel_persona_btn.clicked.connect(lambda: self._persona_panel.setVisible(False))
        self._persona_save_btn = QPushButton("Save", objectName="send")
        self._persona_save_btn.clicked.connect(self._save_persona)
        pbot.addWidget(cancel_persona_btn)
        pbot.addWidget(self._persona_save_btn)
        pl.addLayout(pbot)
        card_layout.addWidget(self._persona_panel)

        # messages
        self.scroll = ChatScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box = QWidget(objectName="messages")
        self.msgs = QVBoxLayout(box)
        self.msgs.setContentsMargins(7, 7, 7, 7)
        self.msgs.setSpacing(6)
        self.msgs.addStretch()
        self.scroll.setWidget(box)
        self.scroll.viewport_resized.connect(self._reflow_messages)
        vbar = self.scroll.verticalScrollBar()
        vbar.valueChanged.connect(self._on_scroll_value_changed)
        vbar.rangeChanged.connect(self._on_scroll_range_changed)
        card_layout.addWidget(self.scroll, 1)

        # pasted/dropped image preview strip
        self._attach_bar = QFrame(objectName="attachbar")
        self._attach_bar.setVisible(False)
        al = QHBoxLayout(self._attach_bar)
        al.setContentsMargins(8, 4, 8, 4)
        al.setSpacing(6)
        self._attach_thumb = QLabel()
        self._attach_thumb.setFixedSize(24, 24)
        self._attach_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._attach_label = QLabel()
        self._attach_label.setTextFormat(Qt.TextFormat.PlainText)
        self._attach_clear_btn = QPushButton("✕", objectName="attachclear", toolTip="Remove image")
        self._attach_clear_btn.setFixedSize(20, 20)
        self._attach_clear_btn.clicked.connect(self.clear_attached_image)
        al.addWidget(self._attach_thumb, 0)
        al.addWidget(self._attach_label, 1)
        al.addWidget(self._attach_clear_btn, 0)
        card_layout.addWidget(self._attach_bar)

        # compact input bar
        bar = QWidget(objectName="inputbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 5, 10 if IS_WINDOWS else 6, 5)
        bl.setSpacing(5)
        self.shot_btn = QPushButton("📷", checkable=True, toolTip="Attach screen screenshot")
        self.shot_btn.setFixedSize(30, 30)
        self.shot_btn.toggled.connect(self._on_shot_toggled)
        self.input = Input(placeholderText="Type a message… (Enter)")
        self.input.submitted.connect(self.send)
        self.input.image_pasted.connect(self.attach_image)
        self.input.image_file_dropped.connect(self.attach_image_file)
        self.input.textChanged.connect(self._on_input_changed)
        self.send_btn = QPushButton("➤", objectName="send")
        self.send_btn.setFixedSize(30, 30)
        self.send_btn.clicked.connect(self.send_or_stop)
        bl.addWidget(self.shot_btn, 0, Qt.AlignmentFlag.AlignBottom)
        bl.addWidget(self.input, 1)
        bl.addWidget(self.send_btn, 0, Qt.AlignmentFlag.AlignBottom)
        card_layout.addWidget(bar)

        root.addWidget(card_frame, 1)

        self._size_grip: QSizeGrip | None = None
        if IS_WINDOWS:
            self._size_grip = QSizeGrip(card_frame)
            self._size_grip.setFixedSize(10, 10)
            self._size_grip.setStyleSheet("background: transparent;")
        else:
            # top peeking mascot stage in a separate Wayland subsurface
            self.peek_stage = PeekStage(sprites, self)
            self.peek_stage.poked.connect(self.call_acknowledged.emit)

        client.ready.connect(self._on_ready)
        client.provider_changed.connect(self._on_provider_changed)
        client.cwd_changed.connect(self._on_cwd_changed)
        client.capabilities_changed.connect(self._on_capabilities_changed)
        client.stream_delta.connect(self._on_stream_delta)
        client.stream_end.connect(self._on_stream_end)
        client.user_replay.connect(lambda t: self.add_message("user", t))
        client.tool_event.connect(self._on_tool_event)
        client.permission_request.connect(self._on_permission_request)
        client.info_message.connect(lambda t: self.add_message("info", t))
        client.error_message.connect(lambda t: self.add_message("error", t))
        client.busy.connect(self.set_busy)
        client.status_hint.connect(self._on_status_hint)
        client.sessions_loaded.connect(self._show_history_menu)
        client.sessions_failed.connect(self._on_history_failed)
        client.permissions_cleared.connect(self._on_permissions_cleared)

        self._refresh_cwd_btn()
        self._sync_persona_ui()
        self.add_message("info", f"Connecting to {client.active_provider().name}…")

    # --- messages ---
    def _viewport_w(self) -> int:
        return max(160, self.scroll.viewport().width() or (self.width() - 4))

    def _max_w_for(self, kind: str, vw: int) -> int:
        content_w = max(100, vw - 14)
        if kind in ("user", "assistant"):
            return max(90, int(content_w * 0.88))
        return content_w

    def _reflow_messages(self, vw: int) -> None:
        for view, kind in self._bubbles:
            view.sync_size(self._max_w_for(kind, vw))
        card_max = max(120, vw - 14)
        for card, code in self._cards:
            card.setMaximumWidth(card_max)
            if code is not None:
                code.sync_size(max(80, card_max - 20))

    def _on_scroll_value_changed(self, value: int) -> None:
        vbar = self.scroll.verticalScrollBar()
        self._stick_to_bottom = (vbar.maximum() - value) <= 24

    def _on_scroll_range_changed(self, _min_val: int, max_val: int) -> None:
        if self._stick_to_bottom:
            self.scroll.verticalScrollBar().setValue(max_val)

    def _prune_old_messages(self) -> None:
        while self.msgs.count() - 1 > self.MAX_MESSAGES:
            remove_idx: int | None = None
            for idx in range(1, self.msgs.count()):
                item = self.msgs.itemAt(idx)
                lay = item.layout() if item is not None else None
                widgets: list[QWidget] = []
                if lay is not None:
                    for j in range(lay.count()):
                        w = lay.itemAt(j).widget()
                        if w is not None:
                            widgets.append(w)
                elif item is not None and item.widget() is not None:
                    widgets.append(item.widget())
                if any(w is self._stream_lbl or w.property("_perm_resolved") is False for w in widgets):
                    continue
                remove_idx = idx
                break
            if remove_idx is None:
                break
            item = self.msgs.takeAt(remove_idx)
            removed_widgets: set[QWidget] = set()
            lay = item.layout()
            if lay is not None:
                while lay.count():
                    child = lay.takeAt(0)
                    w = child.widget()
                    if w is not None:
                        removed_widgets.add(w)
                        w.deleteLater()
                lay.deleteLater()
            elif item.widget() is not None:
                w = item.widget()
                removed_widgets.add(w)
                w.deleteLater()
            if removed_widgets:
                self._bubbles = [(v, k) for v, k in self._bubbles if v not in removed_widgets]
                self._cards = [(c, code) for c, code in self._cards if c not in removed_widgets]
                self._tool_widgets = {tid: v for tid, v in self._tool_widgets.items() if v not in removed_widgets}

    def _add_row(self, w: QWidget, align_right=False, compact=False):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if compact:
            if align_right:
                row.addStretch(1)
            row.addWidget(w)
            if not align_right:
                row.addStretch(1)
        else:
            row.addWidget(w)
        self.msgs.insertLayout(self.msgs.count(), row)
        self._prune_old_messages()

    def add_message(self, kind: str, text: str) -> MessageView:
        view = MessageView(kind, text)
        view.sync_size(self._max_w_for(kind, self._viewport_w()))
        self._bubbles.append((view, kind))
        self._add_row(view, align_right=(kind == "user"), compact=(kind in ("user", "assistant")))
        return view

    def _clear_messages(self) -> None:
        self._stream_timer.stop()
        self._stream_lbl = None
        self._stream_buf = ""
        self._stream_dirty = False
        self._stick_to_bottom = True
        self._on_permissions_cleared()
        self._tool_widgets.clear()
        self._bubbles.clear()
        self._cards.clear()
        while self.msgs.count() > 1:
            item = self.msgs.takeAt(1)
            lay = item.layout()
            if lay is not None:
                while lay.count():
                    child = lay.takeAt(0)
                    w = child.widget()
                    if w is not None:
                        w.deleteLater()
                lay.deleteLater()
            else:
                w = item.widget()
                if w is not None:
                    w.deleteLater()

    # --- ACP events ---
    def _refresh_model_btn(self) -> None:
        full = self._status_override or self._model_display(self._cur_model)
        mode_w = self.mode_btn.sizeHint().width()
        avail = max(48, self.width() - mode_w - 5 * 24 - 54)
        elided = self.model_btn.fontMetrics().elidedText(f"✦ {full}", Qt.TextElideMode.ElideRight, avail)
        self.model_btn.setText(elided)
        self.model_btn.setToolTip(f"{full} — click to switch model")

    def _on_ready(self, models: list, cur_model: str, modes: list, cur_mode: str) -> None:
        first_connect = not self._models and bool(models)
        self._models = models
        self._cur_model = cur_model
        self._modes = modes
        self._cur_mode = cur_mode
        if not self.client.running:
            self._status_override = ""
        self.mode_btn.setText(self._mode_display(cur_mode))
        self._refresh_model_btn()
        if first_connect:
            self.add_message("info", "Ready. Ask anything or give a task. 📷 — share screen.")

    def _on_provider_changed(self, _pid: str, pname: str) -> None:
        self._models = []
        self._modes = []
        self._cur_model = self.client.current_model_id
        self._cur_mode = self.client.current_mode_id
        self._status_override = f"{pname}…"
        self.mode_btn.setText(self._mode_display(self._cur_mode))
        self._refresh_model_btn()
        self._clear_messages()
        self.add_message("info", f"Switching agent to {pname}…")

    def _on_capabilities_changed(self, caps: dict) -> None:
        self._supports_images = bool(caps.get("images", True))
        self._supports_history = bool(caps.get("history", True))
        if not self._supports_images:
            self.shot_btn.setChecked(False)
            self.clear_attached_image()
        self.shot_btn.setEnabled(self._supports_images)
        self.shot_btn.setToolTip(
            "Attach screen screenshot"
            if self._supports_images
            else "Screenshots not supported by active agent"
        )
        self.hist_btn.setEnabled(self._supports_history and not self.client.running)
        self.hist_btn.setToolTip(
            "Chat history"
            if self._supports_history
            else "History not supported by active agent"
        )

    def apply_theme(self, accent: str) -> None:
        self.setStyleSheet(build_style(accent))
        self._sync_persona_ui()

    def _on_stream_delta(self, chunk: str) -> None:
        first_chunk = self._stream_lbl is None
        if first_chunk:
            self._stream_buf = ""
            self._stream_lbl = self.add_message("assistant", "")
        self._stream_buf += chunk
        self._stream_dirty = True
        if first_chunk or self.STREAM_RENDER_INTERVAL_MS <= 0:
            self._flush_stream()
        elif not self._stream_timer.isActive():
            self._stream_timer.start(self.STREAM_RENDER_INTERVAL_MS)

    def _flush_stream(self) -> None:
        if self._stream_lbl is not None and self._stream_dirty:
            self._stream_lbl.set_content(self._stream_buf)
            self._stream_dirty = False

    def _on_stream_end(self) -> None:
        self._stream_timer.stop()
        self._flush_stream()
        self._stream_lbl = None
        self._stream_buf = ""
        self._stream_dirty = False

    def _on_status_hint(self, hint: str) -> None:
        if self.client.running:
            self._status_override = hint
            self._refresh_model_btn()

    def _on_tool_event(self, tid: str, name: str, title: str, status: str, output: str) -> None:
        icon = {"pending": "⏳", "in_progress": "⏳", "completed": "✓", "failed": "✕"}.get(status, "•")
        header = f"{icon} {name}" + (f" · {title}" if title else "")
        text = f"{header}\n{output}" if output else header
        view = self._tool_widgets.get(tid)
        if view is None:
            view = self.add_message("tool", text)
            if tid:
                self._tool_widgets[tid] = view
        else:
            view.set_content(text)

    def _on_permission_request(self, raw_id, name: str, title: str, preview: str, options: list) -> None:
        vw = self._viewport_w()
        card_max = max(120, vw - 14)
        card = QFrame(objectName="card")
        card.setProperty("_perm_resolved", False)
        card.setMinimumWidth(0)
        card.setMaximumWidth(card_max)
        v = QVBoxLayout(card)
        v.setContentsMargins(8, 7, 8, 7)
        v.setSpacing(5)
        head = f"⚡ Permission request: {name}" + (f" — {title}" if title and title != preview else "")
        lbl = QLabel(head)
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        v.addWidget(lbl)
        code: MessageView | None = None
        if preview:
            code = MessageView("tool", preview, max_height=160)
            code.sync_size(max(80, card_max - 20))
            v.addWidget(code)
        self._cards.append((card, code))

        h = QHBoxLayout()
        h.addStretch()
        buttons: list[QPushButton] = []
        valid_options = [o for o in options if isinstance(o, dict)] if isinstance(options, list) else []

        resolved = False

        def mark_cancelled() -> None:
            nonlocal resolved
            if resolved:
                return
            resolved = True
            card.setProperty("_perm_resolved", True)
            for b in buttons:
                b.setEnabled(False)
            lbl.setText(f"{head} (cancelled)")

        def choose(clicked_btn: QPushButton, opt_id: str | None, chosen_text: str) -> None:
            nonlocal resolved
            if resolved:
                return
            resolved = True
            card.setProperty("_perm_resolved", True)
            for b in buttons:
                b.setEnabled(False)
            if self.client.reply_permission(raw_id, opt_id):
                clicked_btn.setText(f"✓ {chosen_text}")
            else:
                clicked_btn.setText(f"{chosen_text} (expired)")
            self.permission_answered.emit()

        if not valid_options:
            cancel_btn = QPushButton("Cancel")
            cancel_btn.setObjectName("danger")
            if self.PERMISSION_CLICK_GUARD_MS > 0:
                cancel_btn.setEnabled(False)
            cancel_btn.clicked.connect(lambda _=False, b=cancel_btn: choose(b, None, "Cancel"))
            buttons.append(cancel_btn)
            h.addWidget(cancel_btn)
        else:
            for opt in valid_options:
                oid = str(opt.get("optionId") or "")
                okind = str(opt.get("kind") or "")
                text = str(opt.get("name") or oid or "Option")
                obj_name = "send" if "allow" in okind else ("danger" if "reject" in okind else "")
                btn = QPushButton(text)
                if obj_name:
                    btn.setObjectName(obj_name)
                if self.PERMISSION_CLICK_GUARD_MS > 0:
                    btn.setEnabled(False)
                btn.clicked.connect(lambda _=False, b=btn, o=oid, lb=text: choose(b, o, lb))
                buttons.append(btn)
                h.addWidget(btn)
        v.addLayout(h)

        self._pending_permissions.append(mark_cancelled)

        if self.PERMISSION_CLICK_GUARD_MS > 0:
            guard_timer = QTimer(card)
            guard_timer.setSingleShot(True)

            def enable_buttons() -> None:
                if not resolved:
                    for b in buttons:
                        b.setEnabled(True)

            guard_timer.timeout.connect(enable_buttons)
            guard_timer.start(self.PERMISSION_CLICK_GUARD_MS)

        self._add_row(card)
        if self.isVisible():
            # Raise without stealing keyboard focus so in-flight Enter/Space cannot approve a tool.
            self.raise_()

    def _on_permissions_cleared(self) -> None:
        pending = self._pending_permissions[:]
        self._pending_permissions.clear()
        for cancel_cb in pending:
            cancel_cb()

    # --- menus & actions ---
    def _model_display(self, model_id: str) -> str:
        for m in self._models:
            if m.get("modelId") == model_id:
                return m.get("name") or model_id
        return model_id or "model"

    def _mode_display(self, mode_id: str) -> str:
        for m in self._modes:
            if m.get("id") == mode_id:
                return m.get("name") or mode_id
        return mode_id or "auto"

    def _open_model_menu(self) -> None:
        if self.client.running:
            return
        m = QMenu(self)
        agent_menu = m.addMenu("Switch agent")
        providers = load_providers(self.cfg.get("custom_agents"))
        for p in providers:
            is_cur = p.id == self.client.provider_id
            avail = is_provider_available(p)
            mark = "✓ " if is_cur else ("● " if avail else "○ ")
            act = QAction(f"{mark}{p.name}", agent_menu)
            act.setToolTip(p.hint)
            act.triggered.connect(lambda _=False, pid=p.id: self.agent_selected.emit(pid))
            agent_menu.addAction(act)

        m.addSeparator()
        if self._models:
            for item in self._models:
                mid = item.get("modelId", "")
                name = item.get("name") or mid
                mark = "✓ " if mid == self._cur_model else "   "
                act = QAction(f"{mark}{name}", m)
                act.triggered.connect(lambda _=False, i=mid, n=name: self.client.set_model(i, n))
                m.addAction(act)
        else:
            empty = QAction("No models reported", m)
            empty.setEnabled(False)
            m.addAction(empty)
        m.exec(self.model_btn.mapToGlobal(QPoint(0, self.model_btn.height() + 4)))

    def _open_mode_menu(self) -> None:
        if self.client.running or not self._modes:
            return
        m = QMenu(self)
        for item in self._modes:
            mid = item.get("id", "")
            name = item.get("name") or mid
            mark = "✓ " if mid == self._cur_mode else "   "
            act = QAction(f"{mark}{name}", m)
            if item.get("description"):
                act.setToolTip(item["description"])
            act.triggered.connect(lambda _=False, i=mid, n=name: self.client.set_mode(i, n))
            m.addAction(act)
        m.exec(self.mode_btn.mapToGlobal(QPoint(0, self.mode_btn.height() + 4)))

    def _refresh_mascot_combo(self) -> None:
        self._mascot_packs = discover_mascots()
        cur_mascot = str(self.cfg.get("mascot") or "agy")
        self._mascot_combo.blockSignals(True)
        try:
            self._mascot_combo.clear()
            selected_idx = 0
            for idx, pack in enumerate(self._mascot_packs):
                self._mascot_combo.addItem(pack.name, pack.id)
                if pack.id == cur_mascot:
                    selected_idx = idx
            if self._mascot_combo.count() > 0:
                self._mascot_combo.setCurrentIndex(selected_idx)
        finally:
            self._mascot_combo.blockSignals(False)

    def _confirm_custom_pack_persona(self, pack: MascotPack) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Apply custom mascot persona?")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            f"Custom mascot pack '{pack.name}' provides a prompt that will be prepended "
            f"to every message sent to your AI agent.\n\n"
            f"Only apply prompts you trust:\n\n{pack.default_persona.strip()}"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _on_mascot_combo_changed(self, _index: int) -> None:
        mid = str(self._mascot_combo.currentData() or self.cfg.get("mascot") or "agy")
        pack = get_mascot_pack(mid, self._mascot_packs or None)
        cur_text = self._persona_edit.toPlainText()
        if pack.builtin and is_default_persona_prompt(cur_text, self._mascot_packs or None):
            self._reset_persona_default()

    def _reset_persona_default(self) -> None:
        mid = str(self._mascot_combo.currentData() or self.cfg.get("mascot") or "agy")
        pack = get_mascot_pack(mid, self._mascot_packs or None)
        if not pack.builtin and pack.default_persona.strip():
            if not self._confirm_custom_pack_persona(pack):
                return
            self._persona_edit.setPlainText(pack.default_persona)
            return
        self._persona_edit.setPlainText(pack.default_persona or DEFAULT_PERSONA)

    def _refresh_cwd_btn(self) -> None:
        cwd = str(self.cfg.get("cwd") or Path.home())
        display = _format_cwd_label(cwd)
        avail = max(120, self.width() - 28)
        elided = self.cwd_btn.fontMetrics().elidedText(display, Qt.TextElideMode.ElideMiddle, avail)
        self.cwd_btn.setText(f"📁 {elided.replace('&', '&&')} ▾")
        self.cwd_btn.setToolTip(f"Project folder: {cwd} — click to switch")

    def _on_cwd_changed(self, _cwd: str) -> None:
        self._refresh_cwd_btn()

    def _pick_cwd_dialog(self, start_dir: str) -> str:
        return QFileDialog.getExistingDirectory(self, "Choose project folder", start_dir)

    def _choose_cwd_dialog(self) -> None:
        start_dir = str(self.cfg.get("cwd") or Path.home())
        chosen = self._pick_cwd_dialog(start_dir)
        if chosen:
            self._select_cwd(chosen)

    def _select_cwd(self, path: str) -> None:
        if self.client.running:
            return
        try:
            resolved = Path(path).expanduser().resolve()
        except OSError:
            return
        if not resolved.is_dir():
            return
        cur_cwd = str(self.cfg.get("cwd") or "")
        connected = (
            self.client.proc is not None
            and self.client.proc.poll() is None
            and bool(self.client.session_id)
        )
        if connected and str(resolved) != cur_cwd:
            self._clear_messages()
        self.client.set_cwd(str(resolved))

    def _open_cwd_menu(self) -> None:
        if self.client.running:
            return
        m = QMenu(self)
        choose_act = QAction("Choose folder…", m)
        choose_act.triggered.connect(self._choose_cwd_dialog)
        m.addAction(choose_act)

        home_str = str(Path.home())
        cur_cwd = str(self.cfg.get("cwd") or home_str)
        home_act = QAction("Home (~)", m)
        home_act.triggered.connect(lambda _=False, p=home_str: self._select_cwd(p))
        m.addAction(home_act)

        candidates: list[str] = []
        raw_recent = self.cfg.get("recent_cwds")
        if isinstance(raw_recent, list):
            for entry in raw_recent:
                if isinstance(entry, str) and entry and entry not in candidates:
                    try:
                        if Path(entry).is_dir():
                            candidates.append(entry)
                    except OSError:
                        continue
        if cur_cwd and cur_cwd not in candidates:
            candidates.insert(0, cur_cwd)

        if candidates:
            m.addSeparator()
            for entry in candidates[:6]:
                mark = "✓ " if entry == cur_cwd else "   "
                label = _format_cwd_label(entry).replace("&", "&&")
                act = QAction(f"{mark}{label}", m)
                act.setToolTip(entry)
                act.triggered.connect(lambda _=False, p=entry: self._select_cwd(p))
                m.addAction(act)
        m.exec(self.cwd_btn.mapToGlobal(QPoint(0, self.cwd_btn.height() + 2)))

    def _on_shot_toggled(self, checked: bool) -> None:
        if checked and self._attached_image_b64 is not None:
            self.clear_attached_image()

    def attach_image(self, image: QImage, *, label: str = "Clipboard image") -> bool:
        if self.client.running:
            return False
        if not self._supports_images:
            self.add_message("info", "Images not supported by active agent.")
            return False
        encoded = encode_image_for_prompt(image)
        if encoded is None:
            self.add_message("error", "Could not attach image (empty or too large).")
            return False
        b64, (w, h) = encoded
        self.shot_btn.setChecked(False)
        self._attached_image_b64 = b64
        self._attached_image_label = f"{label} ({w}×{h})"
        thumb = QPixmap.fromImage(image).scaled(
            24,
            24,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._attach_thumb.setPixmap(thumb)
        self._attach_label.setText(self._attached_image_label)
        self._attach_bar.setVisible(True)
        return True

    def attach_image_file(self, path_str: str) -> bool:
        p = Path(path_str)
        im = load_image_file_safely(p)
        if im is None:
            self.add_message("error", f"Unsupported or oversized image: {p.name}")
            return False
        return self.attach_image(im, label=p.name)

    def clear_attached_image(self) -> None:
        self._attached_image_b64 = None
        self._attached_image_label = ""
        self._attach_thumb.clear()
        self._attach_label.clear()
        self._attach_bar.setVisible(False)

    def dragEnterEvent(self, e) -> None:
        mime = e.mimeData()
        if mime is not None and (mime.hasImage() or first_image_url_path(mime) is not None):
            e.acceptProposedAction()
            return
        super().dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        mime = e.mimeData()
        if mime is not None:
            if mime.hasImage():
                data = mime.imageData()
                if isinstance(data, QPixmap):
                    data = data.toImage()
                if isinstance(data, QImage) and not data.isNull():
                    self.attach_image(data)
                    e.acceptProposedAction()
                    return
            img_path = first_image_url_path(mime)
            if img_path is not None:
                self.attach_image_file(img_path)
                e.acceptProposedAction()
                return
        super().dropEvent(e)

    def _sync_persona_ui(self) -> None:
        self._refresh_mascot_combo()
        self._sync_mascot_chk.setChecked(bool(self.cfg.get("sync_mascot_with_agent", True)))
        enabled = bool(self.cfg.get("persona_enabled", True))
        prompt = str(self.cfg.get("persona_prompt", DEFAULT_PERSONA))
        active = enabled and bool(prompt.strip())
        self.persona_btn.setProperty("active", "true" if active else "false")
        style = self.persona_btn.style()
        if style is not None:
            style.unpolish(self.persona_btn)
            style.polish(self.persona_btn)
        self.persona_btn.setToolTip("Mascot & Persona (ON)" if active else "Mascot & Persona (OFF)")
        self._persona_chk.setChecked(enabled)
        self._persona_edit.setPlainText(prompt)

    def _toggle_persona_panel(self) -> None:
        if self._persona_panel.isVisible():
            self._persona_panel.setVisible(False)
            return
        self._sync_persona_ui()
        self._persona_panel.setVisible(True)
        self._persona_edit.setFocus()

    def _save_persona(self) -> None:
        chosen_mascot = str(self._mascot_combo.currentData() or self.cfg.get("mascot") or "agy")
        prev_mascot = str(self.cfg.get("mascot") or "agy")
        enabled = self._persona_chk.isChecked()
        prompt = self._persona_edit.toPlainText().strip()
        sync_mascot = self._sync_mascot_chk.isChecked()
        self.cfg["sync_mascot_with_agent"] = sync_mascot
        update_config({"sync_mascot_with_agent": sync_mascot})
        self.client.set_persona(enabled, prompt)
        if chosen_mascot != prev_mascot:
            self.mascot_selected.emit(chosen_mascot)
        self._sync_persona_ui()
        self._persona_panel.setVisible(False)
        self.add_message("info", "Persona: ON" if (enabled and prompt) else "Persona: OFF")

    def _request_history(self) -> None:
        if self.client.running or not self._supports_history:
            return
        self.hist_btn.setEnabled(False)
        self.client.list_sessions()

    def _on_history_failed(self) -> None:
        self.hist_btn.setEnabled(self._supports_history and not self.client.running)

    def _show_history_menu(self, sessions: list) -> None:
        self.hist_btn.setEnabled(self._supports_history and not self.client.running)
        m = QMenu(self)
        if not sessions:
            empty = QAction("History is empty", m)
            empty.setEnabled(False)
            m.addAction(empty)
        else:
            for s in sessions:
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("sessionId") or "")
                title = str(s.get("title") or sid[:8] or "Chat").strip()
                if len(title) > 46:
                    title = title[:46] + "…"
                mark = "✓ " if sid == self.client.session_id else "   "
                cwd = str(s.get("cwd") or "")
                act = QAction(f"{mark}{title}", m)
                act.triggered.connect(lambda _=False, i=sid, c=cwd: self._open_session(i, c))
                m.addAction(act)
        m.exec(self.hist_btn.mapToGlobal(QPoint(0, self.hist_btn.height() + 4)))

    def _on_input_changed(self) -> None:
        if self.input.toPlainText().strip():
            self.peek_stage.on_user_typing()

    def _open_session(self, session_id: str, cwd: str) -> None:
        if self.client.running:
            return
        self.peek_stage.clear_done()
        self.call_acknowledged.emit()
        self._clear_messages()
        self.add_message("info", "Loading chat…")
        self.client.load_session(session_id, cwd)

    def send_or_stop(self):
        if self.client.running:
            self.client.cancel()
        else:
            self.send()

    def send(self):
        text = self.input.toPlainText().strip()
        if self.client.running or (not text and not self._attached_image_b64):
            return
        self.peek_stage.clear_done()
        self.call_acknowledged.emit()
        self._stick_to_bottom = True
        self.input.clear()
        if self._attached_image_b64 is not None:
            prompt_text = text or "Please inspect this image."
            img_b64 = self._attached_image_b64
            img_lbl = self._attached_image_label
            self.clear_attached_image()
            self.shot_btn.setChecked(False)
            self.add_message("user", f"{prompt_text}  🖼")
            self.add_message("info", f"🖼 {img_lbl}")
            self.client.send_prompt(prompt_text, img_b64)
            return
        shot = self.shot_btn.isChecked()
        self.shot_btn.setChecked(False)
        if shot:
            self.screenshot_send_requested.emit(text)
        else:
            self.add_message("user", text)
            self.client.send_prompt(text)

    def new_chat(self):
        if self.client.running:
            return
        self.peek_stage.clear_done()
        self.call_acknowledged.emit()
        self._clear_messages()
        self.client.new_session()

    def set_busy(self, busy: bool):
        self.peek_stage.set_busy(busy)
        self._status_override = "working…" if busy else ""
        self._refresh_model_btn()
        self.model_btn.setEnabled(not busy)
        self.mode_btn.setEnabled(not busy)
        self.cwd_btn.setEnabled(not busy)
        self.hist_btn.setEnabled(self._supports_history and not busy)
        self.shot_btn.setEnabled(self._supports_images and not busy)
        self.new_btn.setEnabled(not busy)
        self.send_btn.setText("■" if busy else "➤")
        self.send_btn.setToolTip("Stop" if busy else "Send")

    def _header_mouse_press(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            if IS_WINDOWS:
                self._win_drag_press = e.globalPosition().toPoint()
                self._win_drag_origin = self.pos()
            else:
                wh = self.windowHandle()
                if wh is not None:
                    wh.startSystemMove()

    def _header_mouse_move(self, e) -> None:
        if IS_WINDOWS and self._win_drag_press is not None and self._win_drag_origin is not None:
            self.move(self._win_drag_origin + (e.globalPosition().toPoint() - self._win_drag_press))

    def _header_mouse_release(self, e) -> None:
        if IS_WINDOWS and e.button() == Qt.MouseButton.LeftButton:
            self._win_drag_press = None
            self._win_drag_origin = None

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._size_grip is not None:
            self._size_grip.move(
                self._card_frame.width() - self._size_grip.width() - 2,
                self._card_frame.height() - self._size_grip.height() - 2,
            )
            self._size_grip.raise_()
        if not IS_WINDOWS and self.isVisible():
            self.peek_stage.attach_to_owner(force_reposition=True)
        self._refresh_model_btn()
        self._refresh_cwd_btn()

    def closeEvent(self, e) -> None:
        if not self._allow_close:
            e.ignore()
            self.hide()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self.peek_stage._timer.isActive():
            self.peek_stage._timer.start(33)
        if not IS_WINDOWS:
            self.peek_stage.attach_to_owner()
            QTimer.singleShot(260, self.peek_stage.recenter_if_slid)
            QTimer.singleShot(450, self.peek_stage.recenter_if_slid)
        self.visibility_changed.emit(True)

    def hideEvent(self, e) -> None:
        self.peek_stage._timer.stop()
        if not IS_WINDOWS:
            self.peek_stage.hide()
        super().hideEvent(e)
        self.visibility_changed.emit(False)

    def setVisible(self, visible: bool) -> None:
        if not visible and self.isVisible():
            self.about_to_hide.emit()
        super().setVisible(visible)

    def show_and_focus(self):
        if IS_WINDOWS:
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

