from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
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
        self._processing = False
        self._phase = 0
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(75)
        self._pulse_timer.timeout.connect(self._advance_processing_pulse)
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

    def _advance_processing_pulse(self) -> None:
        self._phase = (self._phase + 1) % 24
        self.update()

    def stop_processing(self) -> None:
        self._processing = False
        self._pulse_timer.stop()
        if self.translation:
            self.update()
        else:
            self.hide()

    def show_processing(self, region: dict[str, int] | None, text_box: dict[str, int] | None) -> bool:
        """Show a tiny, low-motion activity pill beside the source subtitle."""
        if not region or not text_box:
            return False
        size = 24
        x = int(region.get("left", 0)) + int(text_box.get("x", 0)) + int(text_box.get("width", 0)) + 7
        y = int(region.get("top", 0)) + int(text_box.get("y", 0)) + max(0, (int(text_box.get("height", size)) - size) // 2)
        left = min(max(int(region.get("left", 0)), x), int(region.get("left", 0)) + int(region.get("width", size)) - size)
        self._processing = True
        self._pulse_timer.start()
        if self.translation:
            # Keep the last readable caption on screen; the animated indicator
            # is painted inside its edge rather than replacing the text.
            self.update()
            return True
        self.setGeometry(QRect(left, y, size, size))
        self.show()
        self.raise_()
        self._apply_windows_styles()
        self.update()
        return True

    def show_translation(
        self,
        region: dict[str, int] | None,
        text_box: dict[str, int] | None,
        translation: str,
    ) -> bool:
        translation = str(translation or "").strip()
        if not region or not text_box or not translation:
            self._pulse_timer.stop()
            self._processing = False
            self.hide()
            return False

        font_size = max(11, min(30, int(self.settings.get("font_size", 17))))
        font = QFont(self.font())
        font.setPointSize(font_size)
        font.setBold(True)
        metrics = QFontMetrics(font)
        style = str(self.settings.get("caption_style", "glass"))
        padding_x = 22 if style == "cinematic" else (12 if style == "minimal" else (20 if style == "classic" else 18))
        available_width = max(80, int(region.get("width", 0)) - 12)
        preferred_width = min(available_width, metrics.horizontalAdvance(translation) + padding_x)
        preferred_width = max(int(text_box.get("width", 0)) + 12, preferred_width)
        preferred_width = min(available_width, preferred_width)
        text_bounds = metrics.boundingRect(
            0, 0, max(40, preferred_width - padding_x), 2000,
            Qt.TextFlag.TextWordWrap, translation,
        )
        vertical_padding = 10 if style == "cinematic" else (4 if style == "minimal" else (12 if style == "classic" else 14))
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

        self._processing = False
        self._pulse_timer.stop()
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
        if not self.translation and not self._processing:
            return
        painter = QPainter(self)
        if self._processing and not self.translation:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            theme = self._theme
            rect = self.rect().adjusted(1, 1, -1, -1)
            painter.setPen(QPen(QColor(theme.get("border", "#29384A")), 1))
            painter.setBrush(QColor(theme.get("panel", "#111824")))
            painter.drawEllipse(rect)
            center = QPointF(self.width() / 2, self.height() / 2)
            accent = QColor(theme.get("accent", "#8CCBFF"))
            for index in range(3):
                angle = (self._phase * 15 + index * 120) * 3.141592653589793 / 180
                import math
                point = QPointF(center.x() + math.cos(angle) * 6, center.y() + math.sin(angle) * 6)
                color = QColor(accent)
                color.setAlpha(100 + int(155 * (0.5 + 0.5 * math.sin((self._phase + index * 5) * 3.141592653589793 / 12))) )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawEllipse(point, 2.2, 2.2)
            painter.end()
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        style = str(self.settings.get("caption_style", "glass"))
        opacity = max(35, min(100, int(self.settings.get("caption_opacity", self.settings.get("opacity", 88)))))
        radius = max(0, min(20, int(self.settings.get("caption_corner_radius", self.settings.get("corner_radius", 8)))))

        if style == "classic":
            # Classic subtitles use a fully opaque pure-black backing. The
            # global opacity slider intentionally does not make this style translucent.
            top = QColor("#000000")
            bottom = QColor("#000000")
            border = QColor("#000000")
            text_color = QColor("#FFFFFF")
            panel_alpha = 255
            border_alpha = 255
            horizontal_inset, vertical_inset = 16, 7
            radius = min(radius, 4)
        elif style == "cinematic":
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

        if style == "classic":
            outer_rect = self.rect().adjusted(0, 0, -1, -1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#000000"))
            painter.drawRoundedRect(outer_rect, radius, radius)
        elif style != "minimal":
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
        if style != "classic":
            painter.setPen(QColor(0, 0, 0, 190))
            painter.drawText(text_rect.translated(0.8, 1.2), self.translation, option)
        painter.setPen(text_color)
        painter.drawText(text_rect, self.translation, option)
        if self._processing:
            # Three restrained animated points communicate active work without
            # blinking or moving the translated sentence itself.
            import math
            dot_x = self.width() - 13
            dot_y = 9
            accent = QColor(self._theme.get("accent", "#8CCBFF"))
            painter.setPen(Qt.PenStyle.NoPen)
            for index in range(3):
                phase = (self._phase + index * 6) % 24
                alpha = 90 + int(145 * (0.5 + 0.5 * math.sin(phase * math.pi / 12)))
                dot = QColor(accent)
                dot.setAlpha(alpha)
                painter.setBrush(dot)
                painter.drawEllipse(QPointF(dot_x - index * 5, dot_y), 1.6, 1.6)
        painter.end()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.translation = ""
        self._processing = False
        self._pulse_timer.stop()
        super().hideEvent(event)
