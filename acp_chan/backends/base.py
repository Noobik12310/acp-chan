"""Base interface for platform backends (Windows vs Linux/Hyprland)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QIcon, QRegion
from PyQt6.QtWidgets import QWidget

if TYPE_CHECKING:
    from ..app import App


class PlatformBackend:
    """Platform-specific window management, hotkeys, tray, and screen capture."""

    is_windows: bool = False

    def set_input_mask(self, widget: QWidget, region: QRegion) -> None:
        raise NotImplementedError

    def create_popup_drag(self, owner: QWidget) -> Any:
        return None

    def setup_app(self, app: App) -> None:
        pass

    def cleanup_app(self, app: App) -> None:
        pass

    def on_chat_visibility(self, app: App, visible: bool) -> None:
        pass

    def clamp_chat_pos(self, app: App, x: int, y: int) -> tuple[int, int]:
        return x, y

    def clamp_mascot_pos(self, app: App, x: int, y: int) -> tuple[int, int]:
        return x, y

    def restore_window_pos(self, title: str, pos: tuple[int, int] | None) -> None:
        pass

    def on_chat_about_to_hide(self, app: App) -> None:
        pass

    def prepare_show_chat(self, app: App) -> None:
        pass

    def after_show_chat(self, app: App) -> None:
        pass

    def show_mascot_at_saved_pos(self, app: App) -> None:
        app.mascot.show()

    def reset_positions(self, app: App) -> None:
        pass

    def capture_screenshot(self, ref_point: QPoint) -> str:
        raise NotImplementedError

    def capture_screenshot_async(
        self,
        ref_point: QPoint,
        on_done: Callable[[str | None, str | None], None],
    ) -> None:
        """Capture screenshot and invoke on_done(b64_data, error_msg) on the GUI thread."""
        try:
            data = self.capture_screenshot(ref_point)
        except Exception as e:
            on_done(None, str(e))
            return
        on_done(data, None)

    def show_notification(self, title: str, message: str) -> None:
        pass

    def on_update_status(self, app: App, result: Any, *, manual: bool = False) -> None:
        pass

    def on_update_error(self, app: App, message: str, *, manual: bool = False) -> None:
        pass

    def on_mascot_changed(self, app: App, icon: QIcon) -> None:
        pass
