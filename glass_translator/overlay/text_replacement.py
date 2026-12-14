from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen, QTextOption
from PySide6.QtWidgets import QWidget

from glass_translator.config import THEMES
from glass_translator.core.overlay_geometry import calculate_replacement_geometry
from glass_translator.platform.win32_window_utils import exclude_window_from_capture


class TextReplacementOverlay(QWidget):
    """Transparent, click-through window that covers the source subtitle with Persian text."""

    def __init__(self, settings: dict[str, Any]) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        super().__init__(None, flags)
        self.settings = settings.copy()
        self.translation = ""
        self._theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.capture_exclusion_applied = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.hide()

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings.copy()
        self._theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.update()

    def show_translation(
        self,
        region: dict[str, int] | None,
        text_box: dict[str, int] | None,
        translation: str,
    ) -> bool:
        translation = str(translation or "").strip()
        if not region or not text_box or not translation:
            self.hide()
            return False

        font_size = max(11, min(30, int(self.settings.get("font_size", 17))))
        font = QFont(self.font())
        font.setPointSize(font_size)
        font.setBold(True)
        metrics = QFontMetrics(font)
        style = str(self.settings.get("caption_style", "glass"))
        padding_x = 22 if style == "cinematic" else (12 if style == "minimal" else 18)
        available_width = max(80, int(region.get("width", 0)) - 12)
        preferred_width = min(available_width, metrics.horizontalAdvance(translation) + padding_x)
        preferred_width = max(int(text_box.get("width", 0)) + 12, preferred_width)
        preferred_width = min(available_width, preferred_width)
        text_bounds = metrics.boundingRect(
            0, 0, max(40, preferred_width - padding_x), 2000,
            Qt.TextFlag.TextWordWrap, translation,
        )
        vertical_padding = 10 if style == "cinematic" else (4 if style == "minimal" else 14)
        preferred_height = max(metrics.height() + vertical_padding, text_bounds.height() + vertical_padding)
        geometry = calculate_replacement_geometry(
            region,
            text_box,
            preferred_width,
            preferred_height,
            minimum_width=80,
            minimum_height=metrics.height() + 12,
            margin=4,
        )
        if geometry is None:
            self.hide()
            return False

        self.translation = translation
        self.setGeometry(QRect(geometry["left"], geometry["top"], geometry["width"], geometry["height"]))
        self.show()
        self.raise_()
        self._apply_windows_styles()
        self.update()
        return True

    def _apply_windows_styles(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            hwnd = int(self.winId())
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            get_long.restype = ctypes.c_ssize_t
            get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
            set_long.restype = ctypes.c_ssize_t
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            user32.SetWindowPos.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, ctypes.c_int, ctypes.c_uint,
            ]
            user32.SetWindowPos.restype = ctypes.c_bool
            gwl_exstyle = -20
            ws_ex_transparent = 0x00000020
            ws_ex_toolwindow = 0x00000080
            ws_ex_noactivate = 0x08000000
            current = int(get_long(hwnd, gwl_exstyle))
            set_long(hwnd, gwl_exstyle, current | ws_ex_transparent | ws_ex_toolwindow | ws_ex_noactivate)
            user32.SetWindowPos(
                ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0,
                0x0001 | 0x0002 | 0x0010 | 0x0020,
            )
            # WDA_EXCLUDEFROMCAPTURE keeps this overlay out of supported Windows capture APIs.
            self.capture_exclusion_applied = exclude_window_from_capture(hwnd)
        except Exception:
            self.capture_exclusion_applied = False

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self.translation:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        style = str(self.settings.get("caption_style", "glass"))
        opacity = max(55, min(100, int(self.settings.get("opacity", 88))))
        radius = max(5, min(16, int(self.settings.get("corner_radius", 8))))

        if style == "cinematic":
            top = QColor("#171923")
            bottom = QColor("#070A11")
            border = QColor("#C9A96E")
            text_color = QColor("#FFF8EA")
            panel_alpha = round(255 * opacity / 100)
            border_alpha = 220
            horizontal_inset, vertical_inset = 16, 7
            radius = min(radius, 6)
        elif style == "minimal":
            top = QColor(0, 0, 0, 0)
            bottom = QColor(0, 0, 0, 0)
            border = QColor(255, 255, 255, 0)
            text_color = QColor("#FFFFFF")
            panel_alpha = 0
            border_alpha = 0
            horizontal_inset, vertical_inset = 7, 3
        else:
            # Dark translucent glass with a subtle cool highlight and the app accent.
            top = QColor("#26364F")
            bottom = QColor("#111927")
            border = QColor(self._theme.get("accent", "#6E8BFF"))
            text_color = QColor("#F8FAFF")
            panel_alpha = round(242 * opacity / 100)
            border_alpha = 205
            horizontal_inset, vertical_inset = 12, 6

        if style != "minimal":
            top.setAlpha(panel_alpha)
            bottom.setAlpha(panel_alpha)
            border.setAlpha(border_alpha)
            gradient = QLinearGradient(QPointF(0, 0), QPointF(0, max(1, self.height())))
            gradient.setColorAt(0.0, top)
            gradient.setColorAt(1.0, bottom)
            painter.setBrush(gradient)
            painter.setPen(QPen(border, 1.15))
            outer_rect = self.rect().adjusted(0, 0, -1, -1)
            painter.drawRoundedRect(outer_rect, radius, radius)

            # A narrow upper reflection gives the glass panel a deliberate finish.
            reflection = QColor(255, 255, 255, 30 if style == "glass" else 18)
            painter.setPen(QPen(reflection, 1))
            painter.drawLine(
                QPointF(outer_rect.left() + radius, outer_rect.top() + 1),
                QPointF(outer_rect.right() - radius, outer_rect.top() + 1),
            )

        font = QFont(self.font())
        font.setPointSize(max(10, min(30, int(self.settings.get("font_size", 17)))))
        font.setBold(style != "minimal")
        painter.setFont(font)
        option = QTextOption()
        option.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        text_rect = QRectF(self.rect().adjusted(horizontal_inset, vertical_inset, -horizontal_inset, -vertical_inset))

        # A soft shadow keeps light glyphs readable over bright or moving game scenes.
        painter.setPen(QColor(0, 0, 0, 190))
        painter.drawText(text_rect.translated(0.8, 1.2), self.translation, option)
        painter.setPen(text_color)
        painter.drawText(text_rect, self.translation, option)
        painter.end()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.translation = ""
        super().hideEvent(event)
