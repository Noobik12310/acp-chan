"""Chat QSS stylesheet and reusable chat widgets (MessageView, ChatScrollArea, Input)."""
from __future__ import annotations

import base64
import logging
import math
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QMimeData, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QImage, QImageReader, QPainter, QPixmap, QTextOption
from PyQt6.QtWidgets import QFrame, QPlainTextEdit, QScrollArea, QSizePolicy, QTextBrowser, QTextEdit

log = logging.getLogger(__name__)

_SAFE_LINK_SCHEMES = frozenset({"http", "https"})
IMAGE_FILE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"})
_MAX_ATTACH_DIM = 8192
_MAX_ATTACH_FILE_BYTES = 25 * 1024 * 1024
_MAX_ENCODED_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_SEND_DIM = 1920


def is_safe_external_url(url: QUrl) -> bool:
    """Allow opening only valid http(s) links from rendered chat messages."""
    return url.isValid() and url.scheme().lower() in _SAFE_LINK_SCHEMES and bool(url.host())


def first_image_url_path(mime: QMimeData) -> str | None:
    """Return the first local image file path in mime data, if any."""
    if not mime.hasUrls():
        return None
    for url in mime.urls():
        if not url.isLocalFile():
            continue
        local = url.toLocalFile()
        if local and Path(local).suffix.lower() in IMAGE_FILE_EXTS:
            return local
    return None


def load_image_file_safely(path: Path) -> QImage | None:
    """Load an attached local image file while bounding file size and dimensions."""
    try:
        if not path.is_file() or path.suffix.lower() not in IMAGE_FILE_EXTS:
            return None
        if path.stat().st_size > _MAX_ATTACH_FILE_BYTES:
            return None
    except OSError:
        return None
    reader = QImageReader(str(path))
    sz = reader.size()
    if sz.isValid() and (sz.width() > _MAX_ATTACH_DIM or sz.height() > _MAX_ATTACH_DIM):
        log.warning("Rejected oversized attached image %s (%dx%d)", path.name, sz.width(), sz.height())
        return None
    im = reader.read()
    if im.isNull() or im.width() > _MAX_ATTACH_DIM or im.height() > _MAX_ATTACH_DIM:
        return None
    return im


def encode_image_for_prompt(image: QImage) -> tuple[str, tuple[int, int]] | None:
    """Resize/flatten an image to JPEG base64 suitable for ACP image prompts."""
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        return None
    img = image
    if img.width() > _MAX_SEND_DIM or img.height() > _MAX_SEND_DIM:
        img = img.scaled(
            _MAX_SEND_DIM,
            _MAX_SEND_DIM,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    if img.hasAlphaChannel():
        canvas = QImage(img.width(), img.height(), QImage.Format.Format_RGB32)
        canvas.fill(QColor(255, 255, 255))
        painter = QPainter(canvas)
        painter.drawImage(0, 0, img)
        painter.end()
        img = canvas
    for quality in (82, 65):
        buf = QBuffer()
        if not buf.open(QIODevice.OpenModeFlag.WriteOnly):
            return None
        if not img.save(buf, "JPG", quality):
            return None
        raw = bytes(buf.data())
        if len(raw) <= _MAX_ENCODED_IMAGE_BYTES:
            return base64.b64encode(raw).decode("ascii"), (img.width(), img.height())
    return None


ACCENT = "#7c6cff"


def build_style(accent: str = ACCENT) -> str:
    """Build chat stylesheet themed around the active mascot accent color."""
    base = QColor(accent)
    if not base.isValid():
        base = QColor(ACCENT)
    acc = base.name()
    acc_dark = base.darker(118).name()
    acc_light = base.lighter(114).name()
    return f"""
QWidget#chat {{ background: transparent; }}
QFrame#chatcard {{ background: #16171f; border: 1px solid #323446; border-radius: 14px; }}
QWidget#header {{ background: #1e202b; border-top-left-radius: 13px; border-top-right-radius: 13px; border-bottom: 1px solid #2b2d3c; }}
QPushButton#status {{ background: transparent; color: #d7dcf0; font-size: 12px; font-weight: 600; padding: 0; border: none; text-align: left; }}
QPushButton#status:hover {{ color: #ffffff; }}
QPushButton#status:disabled {{ color: #9cd4ff; }}
QPushButton#modebtn {{ background: #272938; color: #9cd4ff; font-size: 10px; padding: 1px 6px; border-radius: 5px; border: 1px solid #383b50; }}
QPushButton#modebtn:hover {{ background: #33364a; color: #ffffff; }}
QPushButton#modebtn:disabled {{ color: #757682; }}
QPushButton#personabtn[active="true"] {{ background: #3b2748; color: #f29bd4; border: 1px solid #6b437f; }}
QPushButton#personabtn[active="true"]:hover {{ background: #4c315d; color: #ffffff; }}
QWidget#cwdbar {{ background: #191b25; border-bottom: 1px solid #262837; }}
QPushButton#cwdbtn {{ background: transparent; color: #9ea4bd; font-size: 10px; padding: 1px 4px; border-radius: 4px; text-align: left; }}
QPushButton#cwdbtn:hover {{ background: #242636; color: #eef0f8; }}
QPushButton#cwdbtn:disabled {{ color: #5f6375; }}
QFrame#personapanel {{ background: #1b1d28; border-bottom: 1px solid #2b2d3c; }}
QFrame#personapanel QLabel {{ color: #e8eaf2; font-size: 11px; }}
QFrame#personapanel QCheckBox {{ color: #e8eaf2; font-size: 11px; spacing: 6px; }}
QFrame#personapanel QComboBox {{ background: #252736; color: #eef0f8; border: 1px solid #35384b; border-radius: 6px; padding: 2px 6px; font-size: 11px; }}
QFrame#personapanel QComboBox QAbstractItemView {{ background: #20222d; color: #e8eaf2; selection-background-color: {acc}; }}
QFrame#personapanel QPushButton {{ padding: 3px 8px; font-size: 11px; }}
QScrollArea, QWidget#messages {{ background: #16171f; border: none; }}
QTextBrowser {{ padding: 0px; border: none; selection-background-color: {acc}; }}
QTextBrowser[kind="user"] {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {acc_dark}, stop:1 {acc}); color: white; border-radius: 11px; font-size: 12px; }}
QTextBrowser[kind="assistant"] {{ background: #222430; color: #e8eaf2; border-radius: 11px; border: 1px solid #2d3040; font-size: 12px; }}
QTextBrowser[kind="tool"] {{ background: #101218; color: #9fe3a8; border: 1px solid #292c38; border-radius: 7px; font-family: "Cascadia Code", "Consolas", monospace; font-size: 11px; }}
QTextBrowser[kind="error"] {{ background: #3a1d26; color: #ffb4c2; border-radius: 9px; font-size: 12px; }}
QTextBrowser[kind="info"] {{ background: transparent; color: #8b90a6; font-size: 11px; }}
QFrame#card {{ background: #262038; border: 1px solid #53447a; border-radius: 10px; }}
QFrame#card QLabel {{ color: #ececf5; font-size: 12px; }}
QFrame#attachbar {{ background: #1a1c27; border-top: 1px solid #2b2d3c; }}
QFrame#attachbar QLabel {{ color: #cdd2e8; font-size: 11px; }}
QFrame#attachbar QPushButton#attachclear {{ background: #2b2d3c; color: #d7dcf0; border-radius: 5px; font-size: 10px; padding: 0px; }}
QFrame#attachbar QPushButton#attachclear:hover {{ background: #4a2a35; color: #ffffff; }}
QWidget#inputbar {{ background: #1e202b; border-bottom-left-radius: 13px; border-bottom-right-radius: 13px; border-top: 1px solid #2b2d3c; }}
QPlainTextEdit {{ background: #252736; color: #eef0f8; border: 1px solid #35384b; border-radius: 9px;
                  padding: 4px 7px; font-size: 12px; selection-background-color: {acc}; }}
QPlainTextEdit:focus {{ border-color: #69c7ff; }}
QPushButton {{ background: #2b2d3c; color: #e6e8f2; border: none; border-radius: 7px; padding: 0px; font-size: 12px; }}
QPushButton:hover {{ background: #383b4e; }}
QPushButton:disabled {{ color: #66697a; }}
QPushButton#send {{ background: {acc}; color: white; font-weight: 600; }}
QPushButton#send:hover {{ background: {acc_light}; }}
QPushButton#danger {{ background: #4a2a35; }}
QPushButton:checked {{ background: #5a9cf5; color: white; }}
QFrame#card QPushButton {{ padding: 4px 10px; }}
QMenu {{ background: #20222d; color: #e8eaf2; border: 1px solid #36394c; padding: 4px; }}
QMenu::item {{ padding: 5px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {acc}; color: white; }}
QScrollBar:vertical {{ background: transparent; width: 7px; }}
QScrollBar::handle:vertical {{ background: #3a3d4e; border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""


STYLE = build_style(ACCENT)


class MessageView(QTextBrowser):
    """Message bubble with accurate word wrapping and width-aware sizing."""

    def __init__(self, kind: str, text: str = "", *, max_height: int | None = None):
        super().__init__()
        self.kind = kind
        self._raw_text = ""
        self._last_max_w = 280
        self._max_height = max_height
        self.setProperty("kind", kind)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._on_anchor_clicked)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

        doc = self.document()
        opt = doc.defaultTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        doc.setDefaultTextOption(opt)
        doc.setDocumentMargin(0)
        doc.setDefaultStyleSheet(
            "a { color: #7fd8ff; } "
            "code { background: rgba(255,255,255,0.08); } "
            "pre { white-space: pre-wrap; margin: 4px 0; } "
            "p { margin: 0 0 4px 0; }"
        )

        if kind in ("user", "assistant"):
            self._pad_x, self._pad_y = 9, 6
        elif kind in ("tool", "error"):
            self._pad_x, self._pad_y = 7, 5
        else:
            self._pad_x, self._pad_y = 3, 2
        self.setViewportMargins(self._pad_x, self._pad_y, self._pad_x, self._pad_y)
        self.set_content(text)

    def _on_anchor_clicked(self, url: QUrl) -> None:
        if is_safe_external_url(url):
            QDesktopServices.openUrl(url)
        else:
            log.warning("Blocked unsafe link scheme: %s", url.scheme() or "<empty>")

    def set_content(self, text: str) -> None:
        self._raw_text = text
        if self.kind == "assistant":
            self.setMarkdown(text)
        else:
            self.setPlainText(text)
        self.sync_size(self._last_max_w)

    def sync_size(self, max_w: int) -> None:
        max_w = max(80, max_w)
        self._last_max_w = max_w
        h_pad = self._pad_x * 2 + 4
        v_pad = self._pad_y * 2 + 4
        avail = max(40, max_w - h_pad)

        doc = self.document()
        doc.setTextWidth(-1)
        ideal = math.ceil(doc.idealWidth())

        if self.kind in ("user", "assistant"):
            inner_w = min(max(36, ideal + 2), avail)
        else:
            inner_w = avail

        doc.setTextWidth(inner_w)
        inner_h = math.ceil(doc.size().height())
        total_h = max(16, inner_h) + v_pad
        if self._max_height is not None and total_h > self._max_height:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setFixedSize(inner_w + h_pad, self._max_height)
        else:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setFixedSize(inner_w + h_pad, total_h)


class ChatScrollArea(QScrollArea):
    viewport_resized = pyqtSignal(int)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        vw = max(120, self.viewport().width())
        if self.widget() is not None:
            self.widget().setFixedWidth(vw)
        self.viewport_resized.emit(vw)


class Input(QPlainTextEdit):
    submitted = pyqtSignal()
    image_pasted = pyqtSignal(object)
    image_file_dropped = pyqtSignal(str)
    MIN_H = 30
    MAX_H = 92

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self._adjust_height)
        self._adjust_height()

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        if source.hasImage() or first_image_url_path(source) is not None:
            return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData) -> None:
        if source.hasImage():
            data = source.imageData()
            if isinstance(data, QPixmap):
                data = data.toImage()
            if isinstance(data, QImage) and not data.isNull():
                self.image_pasted.emit(data)
                return
        img_path = first_image_url_path(source)
        if img_path is not None:
            self.image_file_dropped.emit(img_path)
            return
        super().insertFromMimeData(source)

    def _adjust_height(self) -> None:
        lines = max(1.0, self.document().size().height())
        needed = int(math.ceil(lines * self.fontMetrics().lineSpacing() + 12))
        h = max(self.MIN_H, min(self.MAX_H, needed))
        self.setFixedHeight(h)
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if needed > self.MAX_H else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._adjust_height()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            return
        if e.key() == Qt.Key.Key_Escape:
            self.window().hide()
            return
        super().keyPressEvent(e)

