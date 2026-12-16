"""Lazy platform backend loader (imports only the active OS backend)."""
from __future__ import annotations

from PyQt6.QtGui import QRegion
from PyQt6.QtWidgets import QWidget

from .. import IS_WINDOWS
from .base import PlatformBackend

_BACKEND: PlatformBackend | None = None


def get_backend() -> PlatformBackend:
    global _BACKEND
    if _BACKEND is None:
        if IS_WINDOWS:
            from .windows import WindowsBackend

            _BACKEND = WindowsBackend()
        else:
            from .hyprland import HyprlandBackend

            _BACKEND = HyprlandBackend()
    return _BACKEND


def set_input_mask(widget: QWidget, region: QRegion) -> None:
    """Set click mask via active platform backend."""
    get_backend().set_input_mask(widget, region)


__all__ = ["PlatformBackend", "get_backend", "set_input_mask"]
