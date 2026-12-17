"""UI components for Agy-chan (sprites, animations, mascot, peek stage, chat)."""
from __future__ import annotations

from .chat import ChatWindow
from .mascot import MascotCanvas, MascotWindow
from .peek_stage import PeekStage
from .sprites import SpriteSet, build_app_icon, build_sprite_region
from .widgets import ACCENT, STYLE, ChatScrollArea, Input, MessageView, build_style, is_safe_external_url

__all__ = [
    "ACCENT",
    "STYLE",
    "ChatScrollArea",
    "ChatWindow",
    "Input",
    "MascotCanvas",
    "MascotWindow",
    "MessageView",
    "PeekStage",
    "SpriteSet",
    "build_app_icon",
    "build_sprite_region",
    "build_style",
    "is_safe_external_url",
]
