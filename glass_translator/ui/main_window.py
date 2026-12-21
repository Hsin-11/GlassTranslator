from __future__ import annotations

import json
import csv
import sys
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    Qt, QEvent, QRect, QRectF, QPoint, QPointF, QSize, Signal, QByteArray, QTimer,
    QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, QVariantAnimation,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPen, QFontMetrics, QPalette, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtSvg import QSvgRenderer
from glass_translator.ocr.utils import ocr_profile_details

from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QCheckBox as _QtCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QAbstractItemView, QButtonGroup, QFormLayout, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel as _QtLabel,
    QLineEdit as _QtLineEdit, QMessageBox, QPushButton, QScrollArea, QSlider,
    QSpinBox, QToolButton, QVBoxLayout, QWidget, QListWidget, QListWidgetItem, QGroupBox,
    QPlainTextEdit, QProgressBar, QStackedWidget, QGridLayout, QSizePolicy, QRadioButton as _QtRadioButton, QInputDialog,
)

from glass_translator.config import DEFAULT_THEME, MODE_NAMES, THEMES, normalize_glossary
from glass_translator.version import application_version
from glass_translator.ui.design_system.tokens import (
    CONTROL, LAYOUT, RADIUS, SIGNATURE_MOTION, SIGNATURE_SURFACES, SPACING, TYPOGRAPHY,
)
from glass_translator.ui.design_system.qt_styles import shared_widget_stylesheet
from glass_translator.ui.motion import AuroraBackdrop, SignatureNavigationList
from glass_translator.core.text_direction import is_rtl_text
from glass_translator.platform.native_backdrop import set_acrylic_backdrop
from glass_translator.translation.nllb_model import (
    MODEL_LICENSE, TOTAL_BYTES, QUALITY_TOTAL_BYTES, model_is_installed,
)


def _blend_color(first: QColor, second: QColor, amount: float) -> QColor:
    """Interpolate two Qt colors without relying on stylesheet transitions."""
    amount = max(0.0, min(1.0, float(amount)))
    return QColor.fromRgbF(
        first.redF() + (second.redF() - first.redF()) * amount,
        first.greenF() + (second.greenF() - first.greenF()) * amount,
        first.blueF() + (second.blueF() - first.blueF()) * amount,
        first.alphaF() + (second.alphaF() - first.alphaF()) * amount,
    )


def _qss_rgba(value: str, alpha: int) -> str:
    """Convert a theme color into a controlled translucent QSS color."""
    color = _style_color(value)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {max(0, min(255, int(alpha)))})"


def _style_color(value: str) -> QColor:
    """Accept Qt colors and the rgba(r, g, b, a) strings used by the theme."""
    raw = str(value or "").strip()
    if raw.lower().startswith("rgba(") and raw.endswith(")"):
        try:
            channels = [float(part.strip()) for part in raw[5:-1].split(",")]
            if len(channels) == 4:
                red, green, blue, alpha = channels
                alpha_value = round(alpha * 255) if 0.0 <= alpha <= 1.0 else round(alpha)
                return QColor.fromRgb(
                    max(0, min(255, round(red))), max(0, min(255, round(green))),
                    max(0, min(255, round(blue))), max(0, min(255, alpha_value)),
                )
        except (TypeError, ValueError):
            pass
    color = QColor(raw)
    return color if color.isValid() else QColor(0, 0, 0, 0)


def _animate_window_reveal(widget: QWidget, duration: int = 165) -> None:
    """Give transient windows a short fade-in without delaying their work."""
    previous = getattr(widget, "_reveal_animation", None)
    if previous is not None:
        previous.stop()
        previous.deleteLater()
    target_opacity = float(widget.windowOpacity())
    if target_opacity <= 0.0:
        target_opacity = 1.0
    target_geometry = widget.geometry()
    group = QParallelAnimationGroup(widget)

    opacity_animation = QPropertyAnimation(widget, b"windowOpacity", group)
    opacity_animation.setDuration(max(90, int(duration)))
    opacity_animation.setStartValue(max(0.72, target_opacity * 0.88))
    opacity_animation.setEndValue(target_opacity)
    opacity_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    geometry_animation = QPropertyAnimation(widget, b"geometry", group)
    geometry_animation.setDuration(max(90, int(duration)))
    geometry_animation.setStartValue(target_geometry.translated(0, 7))
    geometry_animation.setEndValue(target_geometry)
    geometry_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    group.addAnimation(opacity_animation)
    group.addAnimation(geometry_animation)

    widget._reveal_animation = group
    widget.setWindowOpacity(max(0.72, target_opacity * 0.88))
    group.start()


def _ui_resource_path(relative_path: str) -> Path:
    """Resolve UI assets in source runs and PyInstaller one-folder builds."""
    frozen_root = getattr(sys, "_MEIPASS", None)
    base = Path(frozen_root) if frozen_root else Path(__file__).resolve().parents[2]
    return base / relative_path


class QLabel(_QtLabel):
    """Language-aware label: Persian aligns right and Latin text aligns left."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # AlignAbsolute is essential here: in an RTL widget Qt otherwise mirrors
        # AlignRight to the physical LEFT edge. Persian must end at the physical
        # right edge of its available area.
        self.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        self._apply_content_direction(self.text())

    def _apply_content_direction(self, text: str) -> None:
        alignment = self.alignment()
        clean_text = str(text or "").strip()
        auto_control_center = bool(self.property("autoControlCenterDirection"))
        force_persian = bool(self.property("forcePersianDirection"))
        rtl = is_rtl_text(clean_text) if auto_control_center else (
            force_persian or (is_rtl_text(clean_text) if clean_text else True)
        )

        # A centered alignment is retained only for non-Persian tokens such as
        # GT, F10/F11/F12 and numeric badges. Persian text always wins over a
        # stale AlignHCenter set by the widget that created the label.
        if alignment & Qt.AlignmentFlag.AlignHCenter and not rtl:
            return
        if not clean_text and not force_persian:
            return  # Do not disturb image-only labels and icon placeholders.

        vertical = alignment & (
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignVCenter
        )
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
        # Force physical edges; without AlignAbsolute Qt mirrors AlignRight
        # to the left edge whenever the label has RTL layout direction.
        self.setAlignment(
            (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
            | (vertical or Qt.AlignmentFlag.AlignVCenter)
            | Qt.AlignmentFlag.AlignAbsolute
        )

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self._apply_content_direction(text)


class QLineEdit(_QtLineEdit):
    """Text input aligns to its content; explicitly configured IDs/URLs stay LTR."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._direction_locked = False
        self.textChanged.connect(self._apply_content_direction)
        self._apply_content_direction(self.text())

    def _apply_content_direction(self, text: str) -> None:
        if self._direction_locked:
            return
        rtl = is_rtl_text(text) if str(text or "").strip() else True
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
        self.setAlignment(
            (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignAbsolute
        )


class QCheckBox(_QtCheckBox):
    """A compact, modern toggle switch with a Persian-first label."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._switch_theme = {
            "accent": "#4456D9", "track": "#EAF0F8", "border": "#D7E0ED",
            "text": "#17243A", "muted": "#66758B", "knob": "#FFFFFF", "focus": "#AAB7FF",
        }
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMinimumHeight(36)
        self._toggle_progress = 1.0 if self.isChecked() else 0.0
        self._pressed = False
        self._toggle_animation = QVariantAnimation(self)
        self._toggle_animation.setDuration(SIGNATURE_MOTION["toggle"])
        self._toggle_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._toggle_animation.valueChanged.connect(self._set_toggle_progress)
        self.toggled.connect(self._animate_toggle)

    def hitButton(self, position: QPoint) -> bool:  # noqa: N802
        """Make the full custom-painted switch/label area clickable.

        QCheckBox's native hit-test only knows about the platform checkbox
        indicator. Since this widget paints its own iOS-like switch, the native
        indicator can be offset from the visible switch (especially in RTL).
        """
        return self.rect().contains(position)

    def _set_toggle_progress(self, value) -> None:
        self._toggle_progress = float(value)
        self.update()

    def _animate_toggle(self, checked: bool) -> None:
        self._toggle_animation.stop()
        self._toggle_animation.setStartValue(self._toggle_progress)
        self._toggle_animation.setEndValue(1.0 if checked else 0.0)
        self._toggle_animation.start()

    def apply_theme(self, theme: dict[str, str]) -> None:
        self._switch_theme = {
            "accent": theme["accent"], "track": theme["separator"],
            "border": theme["border"], "text": theme["text"],
            "muted": theme["muted"], "knob": theme["panel"],
            "focus": theme["focus"],
        }
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        metrics = QFontMetrics(self.font())
        return QSize(metrics.horizontalAdvance(self.text()) + 64, max(36, metrics.height() + 12))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.contentsRect()
        track_width, track_height = float(CONTROL["switch_width"]), float(CONTROL["switch_height"])
        track_y = rect.center().y() - track_height / 2
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        track_x = rect.left() + 2 if is_rtl else rect.right() - track_width - 2
        track = QRectF(track_x, track_y, track_width, track_height)
        colors = self._switch_theme
        enabled = self.isEnabled()

        progress = self._toggle_progress
        track_color = _blend_color(QColor(colors["track"]), QColor(colors["accent"]), progress)
        border_color = _blend_color(QColor(colors["border"]), QColor(colors["accent"]), progress)
        if self._pressed and enabled:
            track_color = _blend_color(track_color, QColor(colors["accent"]), 0.18)
            border_color = QColor(colors["accent"])
        knob_color = QColor(colors["knob"])
        text_color = QColor(
            colors["accent"] if self.underMouse() and enabled
            else (colors["text"] if enabled else colors["muted"])
        )
        if not enabled:
            track_color.setAlpha(110)
            border_color.setAlpha(100)
            knob_color.setAlpha(155)
            text_color.setAlpha(150)
        elif self._pressed:
            knob_color = _blend_color(knob_color, QColor(colors["accent"]), 0.08)

        painter.setPen(QPen(border_color, 1))
        painter.setBrush(track_color)
        painter.drawRoundedRect(track, track_height / 2, track_height / 2)

        knob_diameter = float(CONTROL["switch_thumb"])
        knob_margin = (track_height - knob_diameter) / 2
        knob_start = track.left() + knob_margin
        knob_end = track.right() - knob_margin - knob_diameter
        knob_x = knob_start + (knob_end - knob_start) * progress
        knob = QRectF(knob_x, track.top() + knob_margin, knob_diameter, knob_diameter)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knob_color)
        painter.drawEllipse(knob)

        if self.hasFocus() and enabled:
            focus_pen = QPen(QColor(colors["focus"]), 1.4, Qt.PenStyle.DashLine)
            painter.setPen(focus_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(-3, -3, 3, 3), 15, 15)

        gap = 12
        if is_rtl:
            label_rect = QRect(int(track.right()) + gap, rect.top(),
                               max(0, rect.right() - int(track.right()) - gap), rect.height())
            alignment = (
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                | Qt.AlignmentFlag.AlignAbsolute
            )
        else:
            label_rect = QRect(rect.left(), rect.top(),
                               max(0, int(track.left()) - gap - rect.left()), rect.height())
            alignment = (
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                | Qt.AlignmentFlag.AlignAbsolute
            )
        painter.setPen(text_color)
        painter.setFont(self.font())
        painter.drawText(label_rect, alignment, self.text())
        painter.end()


class EngineCardFrame(QFrame):
    """A themed engine card whose surface selects the engine on click."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        should_emit = (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        )
        super().mouseReleaseEvent(event)
        if should_emit:
            self.clicked.emit()


ICON_PATHS: dict[str, str] = {
    "scan": '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><path d="M7 9h10v6H7z"/>',
    "play": '<path d="m8 5 11 7-11 7z" fill="currentColor" stroke="none"/>',
    "pause": '<path d="M7 5h3v14H7zM14 5h3v14h-3z" fill="currentColor" stroke="none"/>',
    "eye": '<path d="M2.5 12s3.2-6 9.5-6 9.5 6 9.5 6-3.2 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.8"/>',
    "eye-off": '<path d="m3 3 18 18M10.6 6.2A10.7 10.7 0 0 1 12 6c6.3 0 9.5 6 9.5 6a16 16 0 0 1-3.1 3.7M6.2 6.7C3.8 8.3 2.5 12 2.5 12s3.2 6 9.5 6c1.3 0 2.5-.3 3.5-.7"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "captions": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 10h4M7 14h6M15 10h2M15 14h2"/>',
    "refresh": '<path d="M20 7v5h-5"/><path d="M20 12a8 8 0 1 1-2.3-5.7L20 9"/>',
    "activity": '<path d="M3 12h4l3-8 4 16 3-8h4"/><path d="M3 19h18"/> ',
    "history": '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
    "languages": '<path d="m5 8 4 9M1 17l4-9 4 9M2.5 14h5M13 5h8M17 3v2M14 10c1.2 3 3.1 5 6 6M20 10c-1.2 3-3.1 5-6 6M13 19l3-6 3 6M14.5 16h3"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.6a7.9 7.9 0 0 1-1.7 1l-.3 1.8h-2.8l-.3-1.8a7.9 7.9 0 0 1-1.7-1l-1.7.6-1.4-2.4 1.4-1.1a7.1 7.1 0 0 1 0-2l-1.4-1.1 1.4-2.4 1.7.6a7.9 7.9 0 0 1 1.7-1l.3-1.8h2.8l.3 1.8a7.9 7.9 0 0 1 1.7 1l1.7-.6 1.4 2.4-1.4 1.1a7.1 7.1 0 0 1 0 2Z" transform="translate(-1 -1) scale(.98)"/>',
    "x": '<path d="m6 6 12 12M18 6 6 18"/>',
    "chevron-up": '<path d="m5 15 7-7 7 7"/>',
    "chevron-down": '<path d="m5 9 7 7 7-7"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    "bookmark": '<path d="M6 4h12v17l-6-4-6 4z"/>',
    "bookmark-filled": '<path d="M6 4h12v17l-6-4-6 4z" fill="currentColor"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 14h10l1-14M9 7V4h6v3"/>',
    "download": '<path d="M12 3v12m-5-5 5 5 5-5M4 17v4h16v-4"/>',
    "upload": '<path d="M12 16V4m-5 5 5-5 5 5M4 17v4h16v-4"/>',
    "minus": '<path d="M5 12h14"/>',
    "check": '<path d="m5 12 4 4L19 6"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 13v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h6"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"/>',
    "moon": '<path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5 8.5 8.5 0 1 0 20.5 14.2Z"/>',
    "home": '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    "arrow-right": '<path d="M5 12h14m-6-6 6 6-6 6"/>',
    "cpu": '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 9h6v6H9zM9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/>',
    "database": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "cloud": '<path d="M7 18a5 5 0 1 1 .8-9.9A6 6 0 0 1 19 10a4 4 0 0 1 0 8z"/>',
    "brain": '<path d="M12 18V5a3 3 0 0 0-5.8-1A4 4 0 0 0 4 11a4 4 0 0 0 2 7 3.5 3.5 0 0 0 6-0ZM12 18V5a3 3 0 0 1 5.8-1A4 4 0 0 1 20 11a4 4 0 0 1-2 7 3.5 3.5 0 0 1-6-0Z"/><path d="M8 8c1 0 2 1 2 2m6-2c-1 0-2 1-2 2M7 14c1 0 2 0 3 1m7-1c-1 0-2 0-3 1"/>',
    "zap": '<path d="m13 2-3 8h7l-6 12 1-9H5l8-11Z"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
}


def icon(name: str, color: str = "#171717", size: int = 22) -> QIcon:
    paths = ICON_PATHS.get(name, ICON_PATHS["check"])
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24">
      <g fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{paths}</g>
    </svg>'''
    svg = svg.replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def apply_glass_icon_button(button: "IconButton", theme: dict[str, str]) -> None:
    """Apply a translucent, theme-aware treatment to icon-only controls."""
    panel = QColor(theme.get("panel", "#FFFFFF"))
    border = QColor(theme.get("border", "#777777"))

    def rgba(color: QColor, alpha: int) -> str:
        return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"

    accent = QColor(theme.get("accent", "#4456D9"))
    button.setIcon(icon(button.icon_name, color=theme.get("text", "#171717")))
    button.set_colors(
        rgba(panel, 46),
        rgba(accent, 30),
        rgba(accent, 58),
        rgba(border, 150),
    )


class IconButton(QToolButton):
    """An icon control with a restrained animated Fluent/Glass interaction."""

    def __init__(self, icon_name: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.icon_name = icon_name
        self.setIcon(icon(icon_name))
        self.setIconSize(QSize(21, 21))
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setAccessibleDescription(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(False)
        self.setFixedSize(CONTROL["icon_button"], CONTROL["icon_button"])
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._colors = {
            "background": _style_color("rgba(128, 140, 160, 18)"),
            "hover": _style_color("rgba(82, 100, 233, 24)"),
            "pressed": _style_color("rgba(82, 100, 233, 44)"),
            "border": _style_color("rgba(128, 140, 160, 55)"),
        }
        self._hover_progress = 0.0
        self._hover_animation = QVariantAnimation(self)
        self._hover_animation.setDuration(SIGNATURE_MOTION["hover"])
        self._hover_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_animation.valueChanged.connect(self._set_hover_progress)

    def _set_hover_progress(self, value) -> None:
        self._hover_progress = float(value)
        self.update()

    def _animate_hover(self, hovered: bool) -> None:
        if not self.isEnabled():
            return
        self._hover_animation.stop()
        self._hover_animation.setStartValue(self._hover_progress)
        self._hover_animation.setEndValue(1.0 if hovered else 0.0)
        self._hover_animation.start()

    def set_colors(self, background: str, hover: str, pressed: str, border: str = "") -> None:
        self._colors = {
            "background": _style_color(background),
            "hover": _style_color(hover),
            "pressed": _style_color(pressed),
            "border": _style_color(border or hover),
        }
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._animate_hover(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        super().mouseReleaseEvent(event)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = self._colors
        background = _blend_color(colors["background"], colors["hover"], self._hover_progress)
        border = _blend_color(colors["border"], colors["hover"], self._hover_progress * 0.7)
        if self.isDown():
            background = _blend_color(background, colors["pressed"], 0.78)
        if not self.isEnabled():
            background.setAlpha(round(background.alpha() * 0.55))
            border.setAlpha(round(border.alpha() * 0.55))
        panel = QRectF(self.rect()).adjusted(0.7, 0.7, -0.7, -0.7)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(background)
        painter.drawRoundedRect(panel, 12, 12)

        center = panel.center()
        scale = 1.0 + self._hover_progress * 0.025 - (0.045 if self.isDown() else 0.0)
        painter.save()
        painter.translate(center)
        painter.scale(scale, scale)
        painter.translate(-center)
        icon_rect = QRect(
            round(center.x() - self.iconSize().width() / 2),
            round(center.y() - self.iconSize().height() / 2),
            self.iconSize().width(), self.iconSize().height(),
        )
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self.icon().paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter, mode, QIcon.State.Off)
        painter.restore()

        if self.hasFocus():
            focus_pen = QPen(QColor(colors["hover"]), 1.4, Qt.PenStyle.DashLine)
            painter.setPen(focus_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(panel.adjusted(-2, -2, 2, 2), 14, 14)
        painter.end()

    def set_named_icon(self, name: str, tooltip: str) -> None:
        self.icon_name = name
        self.setIcon(icon(name))
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setAccessibleDescription(tooltip)


class FloatingToolbar(QWidget):
    region_requested = Signal()
    capture_toggled = Signal()
    status_log_requested = Signal()
    inplace_overlay_toggled = Signal()
    history_requested = Signal()
    mode_cycle_requested = Signal()
    theme_toggled = Signal()
    settings_requested = Signal()
    quit_requested = Signal()

    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.settings = settings
        self.setObjectName("floatingToolbar")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # The toolbar uses a translucent native Acrylic backdrop when available.
        # Its outline and top-edge highlight are still painted explicitly so
        # they remain crisp and theme-aware across Qt/Windows styles.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._toolbar_border_color = QColor(128, 140, 160, 170)
        self._toolbar_highlight_color = QColor(255, 255, 255, 60)
        self._toolbar_fill_color = QColor(28, 38, 52, 48)
        self._toolbar_button_palette: dict[str, str] = {}
        self._toolbar_acrylic_enabled = False
        self._toolbar_radius = max(18, min(RADIUS["panel"], int(settings.get("corner_radius", 6)) + 10))
        self.setWindowTitle("Glass Translator – نوار کنترل")
        self.setAccessibleName("نوار کنترل Glass Translator")
        self.capture_active = False
        self.icon_color = "#171717"
        self._drag_position: QPoint | None = None
        self.buttons: dict[str, IconButton] = {}
        self._build()
        self.apply_settings(settings)
        self.move(int(settings.get("toolbar_x", 60)), int(settings.get("toolbar_y", 70)))

    def _build(self) -> None:
        self.root_layout = QHBoxLayout(self)
        # Compact desktop capsule: the same radius, spacing and surface language
        # as the Liquid Glass control-center panels.
        self.root_layout.setContentsMargins(11, 9, 11, 9)
        self.root_layout.setSpacing(4)
        self.button_specs = [
            ("region", "scan", "انتخاب محدوده", self.region_requested),
            ("capture", "play", "شروع / توقف ترجمه", self.capture_toggled),
            ("inplace", "captions", "ترجمه روی زیرنویس", self.inplace_overlay_toggled),
            ("status", "activity", "وضعیت برنامه", self.status_log_requested),
            ("history", "history", "تاریخچه", self.history_requested),
            ("mode", "languages", "موتور ترجمه", self.mode_cycle_requested),
            ("theme", "moon", "تغییر به حالت تاریک", self.theme_toggled),
            ("settings", "settings", "تنظیمات", self.settings_requested),
            ("quit", "x", "خروج از برنامه", self.quit_requested),
        ]
        for key, icon_name, tooltip, signal in self.button_specs:
            if key in {"inplace", "mode", "quit"}:
                divider = QFrame(self)
                divider.setObjectName("toolbarDivider")
                divider.setFixedSize(1, 21)
                divider.setProperty("toolbarSeparator", True)
                self.root_layout.addWidget(divider)
            button = IconButton(icon_name, tooltip, self)
            button.setObjectName(f"toolbarButton_{key}")
            button.setFixedSize(38, 38)
            button.setProperty("toolbarAction", key)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.clicked.connect(signal.emit)
            self.buttons[key] = button
            self.root_layout.addWidget(button)

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        vertical = settings.get("toolbar_orientation") == "vertical"
        self.root_layout.setDirection(QBoxLayout.Direction.LeftToRight if not vertical else QBoxLayout.Direction.TopToBottom)
        for divider in self.findChildren(QFrame, "toolbarDivider"):
            divider.setFixedSize(23, 1) if vertical else divider.setFixedSize(1, 23)
        # One application-wide light/dark choice: the floating toolbar never diverges.
        theme = THEMES.get(settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        color = theme["text"]
        # Opacity controls the glass tint, border and button lenses together.
        # Keep the actual Windows backdrop visible instead of covering it with
        # nearly opaque button fills.
        glass_level = max(35, min(100, int(settings.get("opacity", 88))))
        border_color = _blend_color(
            _style_color(theme["border"]), _style_color(theme["focus"]), 0.22
        )
        border_color.setAlpha(max(142, min(210, 112 + round(glass_level * 0.98))))
        highlight_color = _style_color(theme["focus"])
        highlight_color.setAlpha(max(42, min(92, 26 + round(glass_level * 0.62))))
        self._toolbar_border_color = border_color
        self._toolbar_highlight_color = highlight_color
        def _rgba(color: QColor, alpha: int | None = None) -> str:
            effective_alpha = color.alpha() if alpha is None else max(0, min(255, int(alpha)))
            return f"rgba({color.red()}, {color.green()}, {color.blue()}, {effective_alpha})"

        # The controls are translucent glass lenses, not opaque tiles.  This
        # allows the same blurred material to remain visible continuously
        # between the capsule and its buttons.
        button_alpha = max(34, min(58, 24 + round(glass_level * 0.34)))
        hover_alpha = max(68, min(92, 54 + round(glass_level * 0.34)))
        pressed_alpha = max(104, min(132, 88 + round(glass_level * 0.42)))
        button_border_alpha = max(46, min(72, 36 + round(glass_level * 0.36)))
        button_panel = _style_color(theme["panel"])
        button_bg = _rgba(button_panel, button_alpha)
        hover_bg = _rgba(_style_color(theme["accent_soft"]), hover_alpha)
        pressed_bg = _rgba(_style_color(theme["accent_pressed"]), pressed_alpha)
        button_border = _rgba(_style_color(theme["border"]), button_border_alpha)
        self._toolbar_button_palette = {
            "background": button_bg,
            "hover": hover_bg,
            "pressed": pressed_bg,
            "border": button_border,
        }
        self.icon_color = color
        radius = max(4, min(RADIUS["control"], int(settings.get("corner_radius", 6))))
        self._toolbar_radius = max(18, min(RADIUS["panel"], radius + 10))
        self.setWindowOpacity(1.0)
        self.setStyleSheet(f"""
            QWidget#floatingToolbar {{
                background: transparent;
                border: 0;
                border-radius: {self._toolbar_radius}px;
            }}
            QFrame#toolbarDivider {{
                background: {_qss_rgba(theme['border'], 96)};
                border: 0;
                border-radius: 1px;
                margin: 8px 2px;
            }}
            QToolButton {{
                border-radius: 13px;
                border: 1px solid transparent;
                padding: 0px;
                background: transparent;
            }}
            QToolButton:hover {{
                border: 1px solid {_qss_rgba(theme['focus'], 126)};
                background: {hover_bg};
            }}
            QToolButton:pressed {{
                border: 1px solid {_qss_rgba(theme['accent'], 154)};
                background: {pressed_bg};
            }}
            QToolButton:focus {{
                border: 1px solid {theme['focus']};
            }}
            QToolButton:disabled {{ color: {theme['muted']}; background: transparent; }}
        """)
        # Windows Acrylic blurs the actual desktop behind this top-level tool
        # window.  The tint is intentionally subtle so it does not become a
        # separate opaque plate behind the buttons.
        self._apply_native_glass_backdrop(theme)
        self.buttons["status"].setVisible(bool(settings.get("status_log_enabled", True)))
        for key, button in self.buttons.items():
            icon_color = theme["danger"] if key == "quit" else color
            button.setIcon(icon(button.icon_name, color=icon_color))
            if key == "quit":
                button.set_colors(
                    _rgba(_style_color(theme["danger_soft"]), 92),
                    _rgba(_style_color(theme["danger_soft"]), 112),
                    _rgba(_style_color(theme["danger"]), 138),
                    _rgba(_style_color(theme["danger"]), 158),
                )
            else:
                button.set_colors(button_bg, hover_bg, pressed_bg, button_border)
        self._update_tooltips()
        self.adjustSize()
        self.update()

    def _apply_native_glass_backdrop(self, theme: dict[str, str]) -> None:
        """Enable native backdrop blur when Windows supports Acrylic accents."""
        panel = _style_color(theme["panel"])
        self._toolbar_fill_color = QColor(panel)
        glass_level = max(35, min(100, int(self.settings.get("opacity", 88))))
        fill_alpha = max(22, min(38, 18 + round(glass_level * 0.20)))
        if self.settings.get("theme") == "روشن":
            fill_alpha = max(18, fill_alpha - 5)
        self._toolbar_fill_color.setAlpha(fill_alpha)
        try:
            self._toolbar_acrylic_enabled = set_acrylic_backdrop(
                int(self.winId()),
                (panel.red(), panel.green(), panel.blue()),
                alpha=76 if self.settings.get("theme") != "روشن" else 86,
            )
        except (RuntimeError, TypeError, ValueError):
            self._toolbar_acrylic_enabled = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        """Paint a subtle tint and the crisp outline over native Acrylic."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bounds = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        radius = float(self._toolbar_radius)
        # The Windows compositor provides the live backdrop blur; this subtle
        # translucent tint unifies it with the selected theme.  On unsupported
        # systems the same tint is a soft transparent-glass fallback.
        fill_bounds = bounds.adjusted(1.0, 1.0, -1.0, -1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._toolbar_fill_color))
        painter.drawRoundedRect(fill_bounds, max(1.0, radius - 1.0), max(1.0, radius - 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(self._toolbar_border_color), 1.2))
        painter.drawRoundedRect(bounds, radius, radius)
        # A restrained upper-edge glint gives the border a glass finish without
        # painting any surface behind the floating buttons.
        top_line = QPen(QColor(self._toolbar_highlight_color), 0.75)
        painter.setPen(top_line)
        painter.drawLine(
            QPointF(bounds.left() + radius, bounds.top() + 0.55),
            QPointF(bounds.right() - radius, bounds.top() + 0.55),
        )
        painter.end()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        self._apply_native_glass_backdrop(theme)
        # Avoid flattening a translucent native-backdrop window for a fade.
        # Button-level hover animations remain active and independent.
        self.setWindowOpacity(1.0)
        self.update()

    def _update_tooltips(self) -> None:
        capture_name = "pause" if self.capture_active else "play"
        active_theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        palette = self._toolbar_button_palette

        def glass_color(value: str, alpha: int) -> str:
            color_value = _style_color(value)
            color_value.setAlpha(max(0, min(255, int(alpha))))
            return f"rgba({color_value.red()}, {color_value.green()}, {color_value.blue()}, {color_value.alpha()})"

        capture_color = active_theme["on_accent"] if self.capture_active else active_theme["accent"]
        self.buttons["capture"].setIcon(icon(capture_name, color=capture_color))
        self.buttons["capture"].icon_name = capture_name
        if self.capture_active:
            self.buttons["capture"].set_colors(
                glass_color(active_theme["success_soft"], 104),
                glass_color(active_theme["success"], 118),
                glass_color(active_theme["success"], 142),
                glass_color(active_theme["success"], 168),
            )
        else:
            self.buttons["capture"].set_colors(
                palette["background"], palette["hover"], palette["pressed"], palette["border"]
            )
        capture_tip = "توقف تشخیص متن" if self.capture_active else "شروع خواندن متن"
        self.buttons["capture"].setToolTip(capture_tip)
        self.buttons["capture"].setAccessibleName(capture_tip)
        self.buttons["capture"].setAccessibleDescription(capture_tip)
        inplace_visible = bool(getattr(self, "inplace_overlay_visible", True))
        inplace_name = "captions" if inplace_visible else "eye-off"
        inplace_color = active_theme["accent"] if inplace_visible else active_theme["muted"]
        self.buttons["inplace"].setIcon(icon(inplace_name, color=inplace_color))
        self.buttons["inplace"].icon_name = inplace_name
        if inplace_visible:
            self.buttons["inplace"].set_colors(
                glass_color(active_theme["accent_soft"], 62),
                palette["hover"],
                palette["pressed"],
                glass_color(active_theme["focus"], 112),
            )
        else:
            self.buttons["inplace"].set_colors(
                palette["background"], palette["hover"], palette["pressed"], palette["border"]
            )
        inplace_tip = (
            "مخفی کردن ترجمه روی متن بازی" if getattr(self, "inplace_overlay_visible", True)
            else "نمایش ترجمه روی متن بازی"
        )
        self.buttons["inplace"].setToolTip(inplace_tip)
        self.buttons["inplace"].setAccessibleName(inplace_tip)
        self.buttons["inplace"].setAccessibleDescription(inplace_tip)
        mode = MODE_NAMES.get(self.settings.get("mode", "local"), "هوش مصنوعی محلی")
        self.buttons["mode"].setIcon(icon("languages", color=active_theme["accent"]))
        mode_tip = f"موتور فعلی: {mode} — برای تغییر کلیک کن"
        self.buttons["mode"].setToolTip(mode_tip)
        self.buttons["mode"].setAccessibleName(mode_tip)
        self.buttons["mode"].setAccessibleDescription(mode_tip)
        dark = self.settings.get("theme", DEFAULT_THEME) != "روشن"
        theme_icon = "sun" if dark else "moon"
        theme_tip = "تغییر به حالت روشن" if dark else "تغییر به حالت تاریک"
        self.buttons["theme"].icon_name = theme_icon
        self.buttons["theme"].setIcon(icon(theme_icon, color=active_theme["warning"]))
        self.buttons["theme"].setToolTip(theme_tip)
        self.buttons["theme"].setAccessibleName(theme_tip)
        self.buttons["theme"].setAccessibleDescription(theme_tip)

    def set_capture_active(self, active: bool) -> None:
        self.capture_active = active
        self._update_tooltips()

    def set_inplace_overlay_visible(self, visible: bool) -> None:
        self.inplace_overlay_visible = bool(visible)
        self._update_tooltips()

    def apply_settings_and_place(self, settings: dict[str, Any]) -> None:
        self.apply_settings(settings)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.childAt(event.position().toPoint()) is None:
            self._drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_position is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_position)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_position = None
        super().mouseReleaseEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.settings["toolbar_x"] = self.x()
        self.settings["toolbar_y"] = self.y()
        super().closeEvent(event)


class RegionSelector(QWidget):
    region_selected = Signal(dict)
    cancelled = Signal()

    def __init__(self, screen_geometry: QRect, theme_name: str = DEFAULT_THEME, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.theme = THEMES.get(theme_name, THEMES[DEFAULT_THEME])
        self.setGeometry(screen_geometry)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setWindowOpacity(1.0)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        self._finished = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("با ماوس محدوده متن را بکش؛ برای لغو Esc را بزن.")

    def paintEvent(self, event) -> None:  # noqa: N802
        from PySide6.QtGui import QPen, QFont
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Subtle smoky-glass veil: the game remains visible under the selection layer.
        painter.fillRect(self.rect(), QColor(24, 31, 39, 72))
        painter.setFont(QFont("Segoe UI", 10))

        if self._origin is not None and self._current is not None:
            rect = QRect(self._origin, self._current).normalized()
            # Bright translucent highlight separates the selected area from the rest of the screen.
            accent_fill = QColor(self.theme["accent"])
            accent_fill.setAlpha(52)
            accent_line = QColor(self.theme["accent"])
            accent_line.setAlpha(245)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent_fill)
            painter.drawRoundedRect(rect, 7, 7)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent_line, 2, Qt.PenStyle.SolidLine))
            painter.drawRoundedRect(rect, 7, 7)
            painter.setPen(QPen(QColor(255, 255, 255, 210), 1, Qt.PenStyle.DashLine))
            inset = rect.adjusted(4, 4, -4, -4)
            if inset.width() > 0 and inset.height() > 0:
                painter.drawRoundedRect(inset, 4, 4)

            label = f"{rect.width()} × {rect.height()} px"
            label_rect = QRect(rect.left() + 8, rect.top() + 8, 132, 28)
            if rect.width() < 150:
                label_rect.moveLeft(rect.left())
                label_rect.moveTop(max(0, rect.top() - 34))
            label_bg = QColor(self.theme["panel"])
            label_bg.setAlpha(226)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(label_bg)
            painter.drawRoundedRect(label_rect, 7, 7)
            painter.setPen(QColor(self.theme["text"]))
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label)
        else:
            hint = QRect(20, 20, min(max(390, self.width() - 40), 500), 42)
            hint_bg = QColor(self.theme["panel"])
            hint_bg.setAlpha(218)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(hint_bg)
            painter.drawRoundedRect(hint, 10, 10)
            painter.setPen(QColor(self.theme["text"]))
            painter.drawText(hint.adjusted(12, 0, -12, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             "محدوده متن را با ماوس بکشید   •   Esc برای لغو")
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._current = self._origin
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        self._current = event.position().toPoint()
        rect = QRect(self._origin, self._current).normalized()
        if rect.width() >= 40 and rect.height() >= 18:
            # Selector-local coordinates are desktop coordinates on the primary display.
            rect.translate(self.geometry().topLeft())
            self._finished = True
            self.region_selected.emit({"left": rect.x(), "top": rect.y(), "width": rect.width(), "height": rect.height()})
            self.close()
        else:
            self._origin = None
            self._current = None
            self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._finished = True
            self.cancelled.emit()
            self.close()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.activateWindow()
        self.setFocus()


class StatusLogDialog(QDialog):
    """Theme-aware, searchable and bounded event console for the control center."""

    MAX_ENTRIES = 400

    def __init__(self, settings: dict[str, Any] | None = None, entries=None, current_status: str = "آماده‌باش", parent=None):
        super().__init__(parent)
        self.settings = (settings or {}).copy()
        self.entries: list[tuple[str, str]] = []
        self.setWindowTitle("وضعیت و گزارش زنده")
        self.setObjectName("statusLogDialog")
        self.resize(740, 540)
        self.setMinimumSize(0, 0)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._build()
        self.apply_settings(self.settings)
        self.set_current_status(current_status)
        for timestamp, message in entries or []:
            self.entries.append((str(timestamp), str(message)))
        self.entries = self.entries[-self.MAX_ENTRIES:]
        self._render_entries()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 15, 16, 14)
        layout.setSpacing(11)

        header = QHBoxLayout()
        title_stack = QVBoxLayout()
        title_stack.setSpacing(2)
        title = QLabel("گزارش فعالیت برنامه")
        title.setObjectName("statusLogTitle")
        subtitle = QLabel("رویدادهای OCR، موتور ترجمه و وضعیت اجرا")
        subtitle.setObjectName("statusLogSubtitle")
        title_stack.addWidget(title)
        title_stack.addWidget(subtitle)
        header.addLayout(title_stack, 1)
        self.entry_count = QLabel("۰ رویداد")
        self.entry_count.setObjectName("statusLogCount")
        header.addWidget(self.entry_count, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)

        self.current_status = QLabel("آماده‌باش")
        self.current_status.setObjectName("currentStatus")
        self.current_status.setWordWrap(True)
        layout.addWidget(self.current_status)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("statusLogSearch")
        self.search_input.setPlaceholderText("جست‌وجو در پیام‌های گزارش…")
        self.search_input.textChanged.connect(self._render_entries)
        filters.addWidget(self.search_input, 1)
        self.filter_combo = QComboBox()
        self.filter_combo.setObjectName("statusLogFilter")
        self.filter_combo.addItem("همه رویدادها", "all")
        self.filter_combo.addItem("فقط خطاها", "error")
        self.filter_combo.addItem("فقط هشدارها", "warning")
        self.filter_combo.currentIndexChanged.connect(self._render_entries)
        filters.addWidget(self.filter_combo)
        layout.addLayout(filters)

        self.log = QPlainTextEdit(self)
        self.log.setObjectName("statusEventConsole")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(self.MAX_ENTRIES)
        self.log.setPlaceholderText("رویدادها پس از شروع تشخیص متن و پردازش ترجمه اینجا نمایش داده می‌شوند.")
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.log.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        default_text_option = self.log.document().defaultTextOption()
        default_text_option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        default_text_option.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        self.log.document().setDefaultTextOption(default_text_option)
        layout.addWidget(self.log, 1)

        actions = QHBoxLayout()
        self.clear_button = QPushButton("پاک کردن گزارش")
        self.clear_button.setObjectName("statusClearButton")
        self.copy_button = QPushButton("کپی گزارش")
        self.copy_button.setObjectName("statusCopyButton")
        self.close_button = QPushButton("بستن")
        self.clear_button.clicked.connect(self.clear_entries)
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.log.toPlainText()))
        self.close_button.clicked.connect(self.hide)
        actions.addWidget(self.clear_button)
        actions.addWidget(self.copy_button)
        actions.addStretch(1)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)

    @staticmethod
    def _severity(message: str) -> str:
        value = str(message or "").casefold()
        if any(token in value for token in ("error", "exception", "failed", "خطا", "ناموفق", "شکست")):
            return "error"
        if any(token in value for token in ("warning", "warn", "هشدار", "توجه")):
            return "warning"
        if any(token in value for token in ("success", "ready", "موفق", "آماده")):
            return "success"
        return "info"

    def set_current_status(self, message: str) -> None:
        value = str(message or "آماده‌باش")
        self.current_status.setText(f"وضعیت فعلی: {value}")
        severity = self._severity(value)
        if severity == "error":
            self.current_status.setProperty("severity", "error")
        elif severity == "warning":
            self.current_status.setProperty("severity", "warning")
        elif severity == "success":
            self.current_status.setProperty("severity", "success")
        else:
            self.current_status.setProperty("severity", "info")
        self.current_status.style().unpolish(self.current_status)
        self.current_status.style().polish(self.current_status)

    def append_entry(self, timestamp: str, message: str) -> None:
        self.entries.append((str(timestamp), str(message)))
        if len(self.entries) > self.MAX_ENTRIES:
            self.entries = self.entries[-self.MAX_ENTRIES:]
        self._render_entries(scroll_to_end=True)

    def clear_entries(self) -> None:
        self.entries.clear()
        self._render_entries()

    def _render_entries(self, *_args, scroll_to_end: bool = False) -> None:
        if not hasattr(self, "log"):
            return
        bar = self.log.verticalScrollBar()
        was_at_bottom = bar.value() >= bar.maximum() - 2
        query = self.search_input.text().strip().casefold()
        selected_filter = str(self.filter_combo.currentData() or "all")
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        visible: list[tuple[str, str, str]] = []
        for timestamp, message in self.entries:
            severity = self._severity(message)
            if selected_filter != "all" and severity != selected_filter:
                continue
            if query and query not in f"{timestamp} {message}".casefold():
                continue
            visible.append((timestamp, message, severity))

        self.log.clear()
        cursor = self.log.textCursor()
        stamp_format = QTextCharFormat()
        stamp_format.setForeground(QColor(theme["muted"]))
        body_colors = {
            "error": theme["danger"], "warning": theme["warning"],
            "success": theme["success"], "info": theme["text"],
        }
        bullet_colors = {
            "error": theme["danger"], "warning": theme["warning"],
            "success": theme["success"], "info": theme["accent"],
        }
        for index, (timestamp, message, severity) in enumerate(visible):
            if index:
                cursor.insertBlock()
            rtl = is_rtl_text(message) if message.strip() else True
            block_format = QTextBlockFormat()
            block_format.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
            )
            block_format.setAlignment(
                (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
                | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
            )
            cursor.setBlockFormat(block_format)
            bullet_format = QTextCharFormat()
            bullet_format.setForeground(QColor(bullet_colors[severity]))
            bullet_format.setFontWeight(700)
            body_format = QTextCharFormat()
            body_format.setForeground(QColor(body_colors[severity]))
            cursor.insertText("●  ", bullet_format)
            cursor.insertText(f"[{timestamp}]  ", stamp_format)
            cursor.insertText(message, body_format)
        self.log.setTextCursor(cursor)
        self.entry_count.setText(f"{len(visible):,} از {len(self.entries):,} رویداد")
        if scroll_to_end or was_at_bottom:
            self.log.ensureCursorVisible()

    def reject(self) -> None:
        if self.property("embeddedWorkspace"):
            host = self.window()
            if hasattr(host, "set_workspace_page"):
                host.set_workspace_page("overview")
            return
        super().reject()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.isWindow():
            _animate_window_reveal(self, duration=SIGNATURE_MOTION["control_center_entrance"])

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings.copy()
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        self.setStyleSheet(shared_widget_stylesheet(theme) + f"""
            QDialog#statusLogDialog {{ background: {theme['background']}; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; background: transparent; }}
            QLabel#statusLogTitle {{ font-size: {TYPOGRAPHY['page_title']}pt; font-weight: 850; }}
            QLabel#statusLogSubtitle {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; }}
            QLabel#statusLogCount {{ color: {theme['accent']}; background: {theme['accent_soft']};
                border: 1px solid {theme['border']}; border-radius: 9px; padding: 6px 10px; font-weight: 800; }}
            QLabel#currentStatus {{ background: {theme['panel']}; border: 1px solid {theme['border']};
                border-right: 3px solid {theme['accent']}; border-radius: 12px; padding: 11px 14px; font-weight: 750; }}
            QLabel#currentStatus[severity="error"] {{ border-right-color: {theme['danger']}; color: {theme['danger']}; }}
            QLabel#currentStatus[severity="warning"] {{ border-right-color: {theme['warning']}; color: {theme['warning']}; }}
            QLabel#currentStatus[severity="success"] {{ border-right-color: {theme['success']}; color: {theme['success']}; }}
            QLineEdit, QComboBox {{ background: {theme['input']}; color: {theme['text']};
                border: 1px solid {theme['border']}; border-radius: 10px; padding: 8px 11px; min-height: 23px; }}
            QLineEdit:focus, QComboBox:focus {{ border-color: {theme['accent']}; background: {theme['panel']}; }}
            QPlainTextEdit#statusEventConsole {{ background: {theme['input']}; color: {theme['text']};
                border: 1px solid {theme['border']}; border-radius: 13px; padding: 11px;
                selection-background-color: {theme['accent']}; selection-color: {theme['on_accent']}; }}
            QPlainTextEdit#statusEventConsole:focus {{ border-color: {theme['accent']}; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 10px; padding: 9px 14px; font-weight: 750; }}
            QPushButton:hover {{ border-color: {theme['focus']}; background: {theme['accent_soft']}; color: {theme['accent']}; }}
            QPushButton:focus {{ border: 1px solid {theme['focus']}; }}
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{ outline: none; }}
            QListWidget:focus {{ border: 1px solid {theme['focus']}; }}
            QToolButton:focus {{ border: 1px solid {theme['focus']}; }}
            QPushButton#statusClearButton:hover {{ color: {theme['danger']}; background: {theme['danger_soft']}; border-color: {theme['danger']}; }}
            QPushButton#statusCopyButton {{ color: {theme['accent']}; }}
        """)
        self._render_entries()


class SettingsDialog(QDialog):
    settings_saved = Signal(dict)
    glossary_changed = Signal(dict)
    translation_correction_requested = Signal(str, str)
    test_connection_requested = Signal(dict)
    status_log_requested = Signal()
    nllb_download_requested = Signal()  # Fast model
    nllb_quality_download_requested = Signal()
    shortcut_requested = Signal(str)
    theme_preview_requested = Signal(str)

    def __init__(
        self, settings: dict[str, Any], parent: QWidget | None = None,
        hotkey_status: dict[str, bool] | None = None,
        history_manager=None,
        status_entries=None,
        current_status: str = "آماده‌باش",
    ) -> None:
        super().__init__(parent)
        self.settings = settings.copy()
        selected_theme = str(self.settings.get("theme", DEFAULT_THEME))
        if selected_theme not in THEMES:
            selected_theme = DEFAULT_THEME
        self.settings["theme"] = selected_theme
        self._initial_theme = selected_theme
        self.profile_icon_labels: list[tuple[QLabel, str, int]] = []
        self._connection_test_status_kind: str | None = None
        self.overview_icon_labels: list[tuple[QLabel, str, int]] = []
        self.hotkey_status = dict(hotkey_status or {})
        self.history_manager = history_manager
        self.status_entries = list(status_entries or [])
        self.current_status_text = str(current_status or "آماده‌باش")
        self.history_page = None
        self.glossary_page = None
        self.status_page = None
        self.shortcut_buttons: dict[str, QPushButton] = {}
        self._nllb_status_refreshed = False
        self.setWindowTitle("تنظیمات Glass Translator")
        self.setObjectName("settingsDialog")
        self.setMinimumSize(720, 520)
        self.resize(1000, 700)
        self._compact_layout = False
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._aurora_backdrop = AuroraBackdrop(self)
        self._aurora_backdrop.setGeometry(self.rect())
        self._aurora_backdrop.lower()
        # Avoid repeated paints while the control center widgets and styles are built.
        self.setUpdatesEnabled(False)
        self._build()
        self.setUpdatesEnabled(True)
        QTimer.singleShot(0, self._apply_control_center_rtl)
        self.update()
        self.mode_combo.currentIndexChanged.connect(self._clear_test_status)
        self.mode_combo.currentIndexChanged.connect(self._update_mode_fields)
        self.theme_combo.currentIndexChanged.connect(self._theme_preview_changed)
        self.theme_combo.currentIndexChanged.connect(self._sync_theme_preset_tiles)
        self._apply_theme_style()
        self._update_mode_fields()
        self._update_caption_preview()

    @staticmethod
    def _new_form(section: QGroupBox) -> QFormLayout:
        form = QFormLayout(section)
        form.setLabelAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        form.setFormAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignAbsolute
        )
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(20)
        form.setContentsMargins(16, 18, 16, 14)
        return form

    @staticmethod
    def _ltr_field(field: QLineEdit, placeholder: str | None = None) -> QLineEdit:
        field._direction_locked = True
        field.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        field.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        if placeholder:
            field.setPlaceholderText(placeholder)
        field.setMinimumHeight(36)
        return field

    @staticmethod
    def _update_plain_text_direction(editor: QPlainTextEdit) -> None:
        text = editor.toPlainText()
        rtl = is_rtl_text(text) if text.strip() else True
        direction = Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        alignment = (
            (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignAbsolute
        )
        editor.setLayoutDirection(direction)
        # QPlainTextEdit has no widget-level setAlignment(); its paragraphs are
        # formatted through QTextDocument/QTextCursor instead.
        option = editor.document().defaultTextOption()
        option.setTextDirection(direction)
        option.setAlignment(alignment)
        editor.document().setDefaultTextOption(option)
        block_format = QTextBlockFormat()
        block_format.setLayoutDirection(direction)
        block_format.setAlignment(alignment)
        cursor = QTextCursor(editor.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(block_format)

    @staticmethod
    def _page(title: str, description: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        page.setObjectName("settingsPage")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(SPACING["page_x"], SPACING["page_y"], SPACING["page_x"], 12)
        page_layout.setSpacing(SPACING["section_gap"])
        # A compact glass page header gives every workspace the same visual
        # hierarchy without changing the controls or the page's RTL contract.
        page_header = QFrame(page)
        page_header.setObjectName("settingsPageHeader")
        page_header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        header_layout = QVBoxLayout(page_header)
        header_layout.setContentsMargins(14, 11, 14, 11)
        header_layout.setSpacing(4)
        heading = QLabel(title, page_header)
        heading.setObjectName("settingsPageTitle")
        heading.setWordWrap(True)
        note = QLabel(description, page_header)
        note.setObjectName("settingsPageDescription")
        note.setWordWrap(True)
        header_layout.addWidget(heading)
        header_layout.addWidget(note)
        page_layout.addWidget(page_header)
        return page, page_layout

    def _add_scroll_tab(self, page: QWidget, icon_name: str, title: str) -> None:
        """Add a scrollable settings page and its matching sidebar entry."""
        scroll = QScrollArea(self.tabs)
        scroll.setObjectName("settingsScrollArea")
        # Keep the QScrollArea chrome LTR so its vertical scrollbar stays on
        # the physical RIGHT; the page and all Persian content remain RTL.
        scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        page.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(0)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.viewport().setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        scroll.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        scroll.viewport().setAutoFillBackground(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(page)
        self.tabs.addWidget(scroll)
        item = QListWidgetItem(icon(icon_name, size=18), title)
        item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        item.setSizeHint(QSize(0, 44))
        self.nav.addItem(item)

    def _apply_control_center_rtl(self) -> None:
        """Apply a consistent Persian RTL reading system to the Control Center.

        The navigation rail and GT brand keep their physical LEFT placement,
        while every Persian label/control is RTL and right-aligned. English-only
        values, URLs and technical identifiers remain LTR/left-aligned.
        """
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        if hasattr(self, "tabs"):
            self.tabs.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        if hasattr(self, "nav"):
            self.nav.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            self.nav.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        for scroll in self.findChildren(QScrollArea):
            scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            scroll.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            page = scroll.widget()
            if page is not None:
                page.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        for group in self.findChildren(QGroupBox):
            group.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            group.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)

        # The header, outer composition and bilingual history columns are
        # intentionally physical LTR; all other rows follow Persian RTL.
        for row_layout in self.findChildren(QHBoxLayout):
            # Some embedded views intentionally contain a fixed bilingual
            # English-left / Persian-right composition. Do not reverse those
            # rows when applying the global Persian reading direction.
            if row_layout.objectName() in {
                "settingsHeaderRow", "settingsContentRow", "historyLanguageColumns"
            }:
                row_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            elif row_layout.objectName() == "glossaryWorkspace":
                row_layout.setDirection(
                    QBoxLayout.Direction.TopToBottom if self.width() < 700
                    else QBoxLayout.Direction.LeftToRight
                )
            else:
                row_layout.setDirection(QBoxLayout.Direction.RightToLeft)

        for form in self.findChildren(QFormLayout):
            parent_widget = form.parentWidget()
            if parent_widget is not None:
                parent_widget.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            form.setLabelAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                | Qt.AlignmentFlag.AlignAbsolute
            )
            form.setFormAlignment(
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignAbsolute
            )

        # Keep visual chips centered; the subtitle preview is deliberately centered
        # to match the real in-game overlay, while ordinary Persian copy remains RTL.
        centered_non_text = {
            "settingsBrandMark", "settingsShortcutKey", "opacityValueBadge",
            "captionPreviewPersian", "captionPreviewEnglish",
        }
        english_centered = {"captionPreviewEnglish"}

        for label in self.findChildren(_QtLabel):
            text = label.text().strip()
            name = label.objectName()
            if not text:
                continue  # Pixmap-only labels keep their existing geometry/alignment.

            rtl = is_rtl_text(text)
            label.setProperty("autoControlCenterDirection", True)
            label.setProperty("forcePersianDirection", rtl)
            current_alignment = label.alignment()
            vertical = current_alignment & (
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignVCenter
            )
            if name in centered_non_text or (name in english_centered and not rtl):
                direction = Qt.LayoutDirection.LeftToRight
                alignment = Qt.AlignmentFlag.AlignHCenter
            elif rtl:
                direction = Qt.LayoutDirection.RightToLeft
                alignment = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute
            else:
                direction = Qt.LayoutDirection.LeftToRight
                alignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute

            label.setLayoutDirection(direction)
            label.setAlignment(alignment | (vertical or Qt.AlignmentFlag.AlignVCenter))

            # Expand text labels so AlignRight/AlignLeft anchors to the full
            # available content width, not to the natural width of the text.
            # Compact visual chips keep their size hint and do not stretch.
            compact_labels = centered_non_text | {"engineCardBadge"}
            if name not in compact_labels:
                current_policy = label.sizePolicy()
                label.setSizePolicy(
                    QSizePolicy.Policy.Expanding,
                    current_policy.verticalPolicy(),
                )

        # Persian action text reads right-to-left; English-only technical
        # buttons remain LTR. The shortcut-key chips are intentionally centered.
        for button in self.findChildren(QPushButton):
            text = button.text().strip()
            if not text:
                continue
            rtl = is_rtl_text(text)
            button.setProperty("controlCenterPersianText", rtl)
            button.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
            )
            button.setStyleSheet("text-align: right;" if rtl else "text-align: left;")

        for radio in self.findChildren(_QtRadioButton):
            text = radio.text().strip()
            radio.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if is_rtl_text(text)
                else Qt.LayoutDirection.LeftToRight
            )

        for combo in self.findChildren(QComboBox):
            combo.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            for index in range(combo.count()):
                item_rtl = is_rtl_text(combo.itemText(index))
                item_alignment = (
                    (Qt.AlignmentFlag.AlignRight if item_rtl else Qt.AlignmentFlag.AlignLeft)
                    | Qt.AlignmentFlag.AlignAbsolute
                ) | Qt.AlignmentFlag.AlignVCenter
                combo.setItemData(index, item_alignment, Qt.ItemDataRole.TextAlignmentRole)
            view = combo.view()
            if view is not None:
                view.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
                view.setTextElideMode(Qt.TextElideMode.ElideLeft)

        for spin in self.findChildren(QSpinBox):
            spin.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            spin.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                | Qt.AlignmentFlag.AlignAbsolute
            )

        for switch in self.findChildren(QCheckBox):
            switch.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if is_rtl_text(switch.text())
                else Qt.LayoutDirection.LeftToRight
            )

        for listing in self.findChildren(QListWidget):
            listing.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            for index in range(listing.count()):
                item = listing.item(index)
                item.setTextAlignment(
                    (Qt.AlignmentFlag.AlignRight if is_rtl_text(item.text())
                     else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
                    | Qt.AlignmentFlag.AlignAbsolute
                )

        # Explicitly-locked connection URLs / model identifiers remain LTR.
        for field in self.findChildren(QLineEdit):
            if getattr(field, "_direction_locked", False):
                field.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                field.setAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    | Qt.AlignmentFlag.AlignAbsolute
                )
            else:
                text = field.text().strip()
                rtl = is_rtl_text(text) if text else True
                field.setLayoutDirection(
                    Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
                )
                field.setAlignment(
                    (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
                    | Qt.AlignmentFlag.AlignAbsolute
                )

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        self._outer_layout = outer
        outer.setContentsMargins(16, 14, 16, 12)
        outer.setSpacing(SPACING["section_gap"])

        # Branded header: a compact control-center identity instead of a plain
        # dialog title. The accent comes from the same app-wide theme palette.
        header_card = QFrame(self)
        self.header_card = header_card
        header_card.setObjectName("settingsHeader")
        # Keep the brand mark physically on the LEFT. The heading occupies the
        # remaining space and its Persian text is aligned to the RIGHT edge.
        header_card.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        header_layout = QHBoxLayout(header_card)
        self.header_layout = header_layout
        header_layout.setObjectName("settingsHeaderRow")
        header_layout.setDirection(QBoxLayout.Direction.LeftToRight)
        header_layout.setContentsMargins(18, 14, 18, 14)
        header_layout.setSpacing(14)

        brand_mark = QLabel()
        self.brand_mark = brand_mark
        brand_mark.setObjectName("settingsBrandMark")
        brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_mark.setFixedSize(46, 46)
        brand_mark.setAccessibleName("Glass Translator")
        brand_mark.setToolTip(f"Glass Translator {application_version()}")
        brand_icon = QIcon(str(_ui_resource_path("assets/glass_translator.ico")))
        brand_pixmap = brand_icon.pixmap(QSize(42, 42))
        if brand_pixmap.isNull():
            # A PNG fallback keeps the brand visible if a custom source layout
            # omits the ICO, while packaged builds use the requested ICO asset.
            brand_icon = QIcon(str(_ui_resource_path("assets/glass_translator_icon.png")))
            brand_pixmap = brand_icon.pixmap(QSize(42, 42))
        if brand_pixmap.isNull():
            brand_mark.setText("GT")
        else:
            brand_mark.setPixmap(brand_pixmap)
        header_layout.addWidget(brand_mark)

        heading_box = QVBoxLayout()
        heading_box.setSpacing(3)
        # Do not set an alignment on the layout itself: that makes Qt shrink it
        # to sizeHint. The labels expand across the available header width and
        # align their Persian text to the physical right edge.
        eyebrow = QLabel(f"گلس ترنسلیتر  ·  نسخه {application_version()}")
        self.header_eyebrow = eyebrow
        eyebrow.setObjectName("settingsEyebrow")
        eyebrow.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        eyebrow.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        title = QLabel("مرکز کنترل برنامه")
        self.header_title = title
        title.setObjectName("settingsTitle")
        title.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        title.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        subtitle = QLabel("تنظیم دقیق ظاهر، موتورهای ترجمه و رفتار برنامه")
        self.header_subtitle = subtitle
        subtitle.setObjectName("secondaryInfo")
        subtitle.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        subtitle.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        for header_label in (eyebrow, title, subtitle):
            header_label.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            header_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                | Qt.AlignmentFlag.AlignAbsolute
            )
            header_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            header_label.setMinimumWidth(0)
        heading_box.addWidget(eyebrow)
        heading_box.addWidget(title)
        heading_box.addWidget(subtitle)
        header_layout.addLayout(heading_box, 1)
        outer.addWidget(header_card)

        content_row = QHBoxLayout()
        self.content_row = content_row
        content_row.setObjectName("settingsContentRow")
        # Keep the navigation rail physically on the LEFT and the selected
        # page on its RIGHT. Persian text inside both areas remains RTL.
        content_row.setDirection(QBoxLayout.Direction.LeftToRight)
        content_row.setSpacing(14)

        # Navigation stays separate from the page stack. The lower shortcut
        # card makes the settings window feel like a dedicated control center.
        nav_panel = QFrame(self)
        self.nav_panel = nav_panel
        nav_panel.setObjectName("settingsNavPanel")
        nav_column = QVBoxLayout(nav_panel)
        self.nav_column = nav_column
        nav_column.setContentsMargins(9, 11, 9, 10)
        nav_column.setSpacing(7)
        nav_caption = QLabel("بخش‌های برنامه")
        self.nav_caption = nav_caption
        nav_caption.setObjectName("settingsNavCaption")
        nav_column.addWidget(nav_caption)
        self.nav = SignatureNavigationList(nav_panel)
        self.nav.setObjectName("settingsNavigation")
        self.nav.setMinimumWidth(LAYOUT["navigation_compact"])
        self.nav.setMaximumWidth(LAYOUT["navigation_wide"])
        self.nav.setFixedWidth(LAYOUT["navigation_wide"])
        self.nav.setIconSize(QSize(19, 19))
        self.nav.setSpacing(5)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        # Keep the scroll-area chrome LTR so its vertical scrollbar is on the
        # physical RIGHT; the list viewport and Persian labels remain RTL.
        self.nav.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.nav.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.nav.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.nav.verticalScrollBar().setSingleStep(22)
        self.nav.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        nav_column.addWidget(self.nav, 1)

        # Keyboard shortcuts live in the overview dashboard, not in the
        # navigation rail, so the page list keeps its full vertical space.

        self.tabs = QStackedWidget(self)
        self.tabs.setObjectName("settingsPageStack")
        self.tabs.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        content_row.addWidget(nav_panel)
        content_row.addWidget(self.tabs, 1)
        outer.addLayout(content_row, 1)
        self.navigation_rows = {
            "overview": 0, "appearance": 1, "translation": 2,
            "library": 3, "advanced": 4, "history": 5,
            "glossary": 6, "status": 7,
        }
        self.nav.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.nav.currentRowChanged.connect(self._update_navigation_icons)
        self.nav.currentRowChanged.connect(self._on_navigation_changed)
        self.nav.currentRowChanged.connect(self._animate_current_page)

        # 0. Overview dashboard: a calm entry point with status at a glance.
        self._build_overview_page()

        # 1. Appearance
        appearance_page, appearance_layout = self._page(
            "نمایش و ظاهر",
            "نمایش ترجمه، خوانایی متن و نوار کنترل را تنظیم کن.",
        )
        appearance = QGroupBox("نمایش روی بازی و نوار کنترل", appearance_page)
        form = self._new_form(appearance)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("روشن", "روشن")
        self.theme_combo.addItem("تیره · Obsidian Glass", "تاریک")
        self.theme_combo.addItem("اورورا · Aurora", "اورورا")
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.settings.get("theme", DEFAULT_THEME))))
        self.theme_combo.setVisible(False)
        theme_picker = QFrame(appearance)
        theme_picker.setObjectName("appearanceThemePicker")
        theme_picker_layout = QVBoxLayout(theme_picker)
        theme_picker_layout.setContentsMargins(0, 0, 0, 0)
        theme_picker_layout.setSpacing(6)
        theme_picker_title = QLabel("قالب‌های ظاهری")
        theme_picker_title.setObjectName("appearanceThemeTitle")
        theme_picker_layout.addWidget(theme_picker_title)
        theme_row = QHBoxLayout()
        theme_row.setContentsMargins(0, 0, 0, 0)
        theme_row.setSpacing(7)
        self.theme_preset_buttons = []
        self.theme_preset_group = QButtonGroup(self)
        self.theme_preset_group.setExclusive(True)
        for label, key, description, glyph in (
            ("روشن", "روشن", "روشن و مینیمال", "sun"),
            ("Obsidian", "تاریک", "تیره و معماری‌شده", "moon"),
            ("Aurora", "اورورا", "تیره با تأکید رنگی", "sparkles"),
        ):
            tile = QPushButton(label)
            tile.setObjectName("appearanceThemeTile")
            tile.setProperty("themeKey", key)
            tile.setCheckable(True)
            tile.setMinimumHeight(42)
            tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tile.setProperty("themeIconName", glyph)
            tile.setProperty("themeIconSize", 17)
            tile.setProperty("themeIconTone", "selected")
            tile.setIcon(icon(glyph, size=17))
            tile.setIconSize(QSize(17, 17))
            tile.setToolTip(description)
            tile.setAccessibleName(f"پوسته {label}")
            tile.setAccessibleDescription(description)
            tile.setChecked(self.theme_combo.currentData() == key)
            tile.clicked.connect(lambda _checked=False, value=key: self._select_theme_preset(value))
            self.theme_preset_group.addButton(tile)
            self.theme_preset_buttons.append(tile)
            theme_row.addWidget(tile, 1)
        theme_picker_layout.addLayout(theme_row)
        form.addRow("پوسته برنامه", theme_picker)

        self.orientation_combo = QComboBox()
        self.orientation_combo.addItem("افقی", "horizontal")
        self.orientation_combo.addItem("عمودی", "vertical")
        self.orientation_combo.setCurrentIndex(max(0, self.orientation_combo.findData(self.settings.get("toolbar_orientation", "horizontal"))))
        self.orientation_combo.setVisible(False)
        orientation_picker = QFrame(appearance)
        orientation_picker.setObjectName("toolbarOrientationPicker")
        orientation_row = QHBoxLayout(orientation_picker)
        orientation_row.setContentsMargins(0, 0, 0, 0)
        orientation_row.setSpacing(7)
        self.orientation_buttons = []
        self.orientation_button_group = QButtonGroup(self)
        self.orientation_button_group.setExclusive(True)
        for label, value, glyph in (
            ("افقی", "horizontal", "rectangle-horizontal"),
            ("عمودی", "vertical", "rectangle-vertical"),
        ):
            button = QPushButton(label)
            button.setObjectName("appearanceSegmentButton")
            button.setCheckable(True)
            button.setMinimumHeight(36)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setProperty("themeIconName", glyph)
            button.setProperty("themeIconSize", 16)
            button.setProperty("themeIconTone", "selected")
            button.setIcon(icon(glyph, size=16))
            button.setIconSize(QSize(16, 16))
            button.setChecked(self.orientation_combo.currentData() == value)
            button.clicked.connect(lambda _checked=False, selected=value: self._select_toolbar_orientation(selected))
            self.orientation_button_group.addButton(button)
            self.orientation_buttons.append(button)
            orientation_row.addWidget(button, 1)
        form.addRow("جهت نوار کنترل", orientation_picker)

        self.toolbar_radius_spin = QSpinBox()
        self.toolbar_radius_spin.setRange(3, 10)
        self.toolbar_radius_spin.setSuffix(" px")
        self.toolbar_radius_spin.setValue(int(self.settings.get("corner_radius", 6)))
        form.addRow("گردی گوشه‌های نوار کنترل", self.toolbar_radius_spin)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(35, 100)
        self.opacity_slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.opacity_slider.setInvertedAppearance(False)
        self.opacity_slider.setAccessibleName("شفافیت نوار کنترل")
        self.opacity_slider.setAccessibleDescription("از شفاف‌تر در سمت چپ تا مات‌تر در سمت راست")
        self.opacity_slider.setValue(int(self.settings.get("opacity", 88)))
        self.opacity_value = QLabel(f"{self.opacity_slider.value()}٪")
        self.opacity_value.setObjectName("opacityValueBadge")
        self.opacity_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.opacity_value.setMinimumWidth(50)
        self.opacity_value.setFixedHeight(28)
        self.opacity_slider.setMinimumHeight(30)
        self.opacity_slider.valueChanged.connect(lambda value: self.opacity_value.setText(f"{value}٪"))
        opacity_wrap = QWidget()
        opacity_wrap.setObjectName("opacityControl")
        opacity_layout = QHBoxLayout(opacity_wrap)
        opacity_layout.setContentsMargins(0, 0, 0, 0)
        opacity_layout.setSpacing(10)
        opacity_scale = QVBoxLayout()
        opacity_scale.setContentsMargins(0, 0, 0, 0)
        opacity_scale.setSpacing(2)
        opacity_ends = QHBoxLayout()
        opacity_ends.setDirection(QBoxLayout.Direction.LeftToRight)
        opacity_clear = QLabel("شفاف‌تر")
        opacity_clear.setObjectName("glassSliderEndpoint")
        opacity_tinted = QLabel("مات‌تر")
        opacity_tinted.setObjectName("glassSliderEndpoint")
        opacity_ends.addWidget(opacity_clear)
        opacity_ends.addStretch(1)
        opacity_ends.addWidget(opacity_tinted)
        opacity_scale.addLayout(opacity_ends)
        opacity_scale.addWidget(self.opacity_slider)
        opacity_layout.addLayout(opacity_scale, 1)
        opacity_layout.addWidget(self.opacity_value)
        form.addRow("شفافیت نوار کنترل", opacity_wrap)
        appearance_layout.addWidget(appearance)

        # Compact live sample for the floating toolbar. This mirrors the iOS 27
        # clear-to-tinted interaction without applying opacity to foreground text.
        toolbar_preview_card = QFrame(appearance_page)
        toolbar_preview_card.setObjectName("toolbarGlassPreviewCard")
        toolbar_preview_layout = QVBoxLayout(toolbar_preview_card)
        toolbar_preview_layout.setContentsMargins(14, 10, 14, 12)
        toolbar_preview_layout.setSpacing(7)
        toolbar_preview_header = QHBoxLayout()
        toolbar_preview_title = QLabel("پیش‌نمایش زنده نوار کنترل")
        toolbar_preview_title.setObjectName("toolbarGlassPreviewTitle")
        self.toolbar_preview_tag = QLabel("شفاف تا مات")
        self.toolbar_preview_tag.setObjectName("toolbarGlassPreviewTag")
        toolbar_preview_header.addWidget(toolbar_preview_title)
        toolbar_preview_header.addStretch(1)
        toolbar_preview_header.addWidget(self.toolbar_preview_tag)
        toolbar_preview_layout.addLayout(toolbar_preview_header)
        self.toolbar_preview_stage = QFrame(toolbar_preview_card)
        self.toolbar_preview_stage.setObjectName("toolbarGlassPreviewStage")
        stage_preview_layout = QHBoxLayout(self.toolbar_preview_stage)
        stage_preview_layout.setContentsMargins(12, 9, 12, 9)
        stage_preview_layout.addStretch(1)
        self.toolbar_preview_surface = QFrame(self.toolbar_preview_stage)
        self.toolbar_preview_surface.setObjectName("toolbarGlassPreviewSurface")
        self.toolbar_preview_surface.setMinimumHeight(44)
        self.toolbar_preview_surface.setMaximumWidth(440)
        self.toolbar_preview_surface.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        toolbar_surface_layout = QHBoxLayout(self.toolbar_preview_surface)
        toolbar_surface_layout.setContentsMargins(12, 3, 12, 3)
        toolbar_surface_layout.setSpacing(12)
        self.toolbar_preview_items = []
        for item_label, glyph in (("شروع", "play"), ("توقف", "pause"), ("ترجمه", "languages"), ("تنظیمات", "settings")):
            tool = QToolButton(self.toolbar_preview_surface)
            tool.setObjectName("toolbarGlassPreviewItem")
            tool.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            tool.setText(item_label)
            tool.setIcon(icon(glyph, size=16))
            tool.setIconSize(QSize(16, 16))
            tool.setAutoRaise(True)
            tool.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tool.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            toolbar_surface_layout.addWidget(tool)
            self.toolbar_preview_items.append((tool, glyph))
        stage_preview_layout.addWidget(self.toolbar_preview_surface, 3)
        stage_preview_layout.addStretch(1)
        toolbar_preview_layout.addWidget(self.toolbar_preview_stage)
        appearance_layout.addWidget(toolbar_preview_card)
        self.opacity_slider.valueChanged.connect(self._update_toolbar_glass_preview)
        self.toolbar_radius_spin.valueChanged.connect(self._update_toolbar_glass_preview)

        # Dedicated subtitle customization workspace: four horizontal presets,
        # independent controls and an always-visible live preview.
        caption_group = QGroupBox("شخصی‌سازی زیرنویس و ترجمه", appearance_page)
        caption_layout = QVBoxLayout(caption_group)
        caption_layout.setContentsMargins(15, 14, 15, 14)
        caption_layout.setSpacing(11)
        caption_style_header = QLabel("سبک نمایش زیرنویس")
        caption_style_header.setObjectName("captionStyleHeading")
        caption_layout.addWidget(caption_style_header)

        self.caption_style_combo = QComboBox()
        for label, key in (
            ("شیشه‌ای", "glass"), ("سینمایی", "cinematic"),
            ("مینیمال", "minimal"), ("کلاسیک", "classic"),
        ):
            self.caption_style_combo.addItem(label, key)
        caption_index = self.caption_style_combo.findData(self.settings.get("caption_style", "glass"))
        self.caption_style_combo.setCurrentIndex(max(0, caption_index))
        self.caption_style_combo.setVisible(False)
        self.caption_style_combo.setToolTip(
            "سبک کلاسیک با پس‌زمینه کاملاً مشکی و متن سفید؛ مستقل از شفافیت سایر سبک‌ها."
        )
        self.caption_style_buttons = []
        self.caption_style_button_group = QButtonGroup(self)
        self.caption_style_button_group.setExclusive(True)
        caption_style_row = QHBoxLayout()
        caption_style_row.setContentsMargins(0, 0, 0, 0)
        caption_style_row.setSpacing(7)
        for label, key, glyph in (
            ("شیشه‌ای", "glass", "layers"),
            ("سینمایی", "cinematic", "clapperboard"),
            ("مینیمال", "minimal", "minus"),
            ("کلاسیک", "classic", "square"),
        ):
            button = QPushButton(label)
            button.setObjectName("captionStyleButton")
            button.setProperty("captionStyle", key)
            button.setCheckable(True)
            button.setMinimumHeight(43)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setProperty("themeIconName", glyph)
            button.setProperty("themeIconSize", 16)
            button.setProperty("themeIconTone", "selected")
            button.setIcon(icon(glyph, size=16))
            button.setIconSize(QSize(16, 16))
            button.setChecked(self.caption_style_combo.currentData() == key)
            button.clicked.connect(lambda _checked=False, selected=key: self._select_caption_style(selected))
            self.caption_style_button_group.addButton(button)
            self.caption_style_buttons.append(button)
            caption_style_row.addWidget(button, 1)
        caption_layout.addLayout(caption_style_row)

        caption_controls = QGroupBox(caption_group)
        caption_controls.setObjectName("captionControlsGroup")
        caption_form = self._new_form(caption_controls)

        self.font_spin = QSpinBox()
        self.font_spin.setRange(10, 30)
        self.font_spin.setSuffix(" pt")
        self.font_spin.setValue(int(self.settings.get("font_size", 16)))
        caption_form.addRow("اندازه قلم ترجمه", self.font_spin)

        self.radius_spin = QSpinBox()
        self.radius_spin.setRange(0, 20)
        self.radius_spin.setSuffix(" px")
        self.radius_spin.setValue(int(self.settings.get("caption_corner_radius", self.settings.get("corner_radius", 8))))
        caption_form.addRow("گردی گوشه‌های کادر", self.radius_spin)

        self.translation_display_seconds_spin = QSpinBox()
        self.translation_display_seconds_spin.setRange(1, 10)
        self.translation_display_seconds_spin.setSingleStep(1)
        self.translation_display_seconds_spin.setSuffix(" ثانیه")
        self.translation_display_seconds_spin.setValue(
            max(1, min(10, int(self.settings.get("translation_display_seconds", 2))))
        )
        caption_form.addRow("حداقل زمان نمایش هر ترجمه", self.translation_display_seconds_spin)

        self.caption_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.caption_opacity_slider.setRange(35, 100)
        self.caption_opacity_slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.caption_opacity_slider.setInvertedAppearance(False)
        self.caption_opacity_slider.setAccessibleName("شفافیت کادر زیرنویس")
        self.caption_opacity_slider.setAccessibleDescription("از شفاف‌تر در سمت چپ تا مات‌تر در سمت راست")
        self.caption_opacity_slider.setValue(int(self.settings.get("caption_opacity", self.settings.get("opacity", 88))))
        self.caption_opacity_value = QLabel(f"{self.caption_opacity_slider.value()}٪")
        self.caption_opacity_value.setObjectName("opacityValueBadge")
        self.caption_opacity_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption_opacity_value.setMinimumWidth(48)
        self.caption_opacity_value.setFixedHeight(28)
        caption_opacity_wrap = QWidget(caption_controls)
        caption_opacity_layout = QHBoxLayout(caption_opacity_wrap)
        caption_opacity_layout.setContentsMargins(0, 0, 0, 0)
        caption_opacity_layout.setSpacing(9)
        caption_opacity_scale = QVBoxLayout()
        caption_opacity_scale.setContentsMargins(0, 0, 0, 0)
        caption_opacity_scale.setSpacing(2)
        caption_opacity_ends = QHBoxLayout()
        caption_opacity_ends.setDirection(QBoxLayout.Direction.LeftToRight)
        caption_clear = QLabel("شفاف‌تر")
        caption_clear.setObjectName("glassSliderEndpoint")
        caption_tinted = QLabel("مات‌تر")
        caption_tinted.setObjectName("glassSliderEndpoint")
        caption_opacity_ends.addWidget(caption_clear)
        caption_opacity_ends.addStretch(1)
        caption_opacity_ends.addWidget(caption_tinted)
        caption_opacity_scale.addLayout(caption_opacity_ends)
        caption_opacity_scale.addWidget(self.caption_opacity_slider)
        caption_opacity_layout.addLayout(caption_opacity_scale, 1)
        caption_opacity_layout.addWidget(self.caption_opacity_value)
        self.caption_opacity_slider.valueChanged.connect(
            lambda value: self.caption_opacity_value.setText(f"{value}٪")
        )
        caption_form.addRow("شفافیت کادر زیرنویس", caption_opacity_wrap)

        self.keep_last_translation_check = QCheckBox("با توقف (F11)، آخرین ترجمه را برای مطالعه نگه دار")
        self.keep_last_translation_check.setChecked(bool(self.settings.get("keep_last_translation_on_stop", True)))
        caption_form.addRow("حالت مطالعه", self.keep_last_translation_check)
        hold_hint = QLabel(
            "با F11 آخرین ترجمه ثابت می‌ماند؛ با F10 پردازش از سر گرفته می‌شود و متن تا آماده‌شدن ترجمه بعدی حفظ خواهد شد."
        )
        hold_hint.setObjectName("secondaryInfo")
        hold_hint.setWordWrap(True)
        caption_form.addRow("راهنما", hold_hint)

        self.replace_text_overlay_check = QCheckBox("جایگزینی زیرنویس اصلی با ترجمه")
        self.replace_text_overlay_check.setChecked(bool(self.settings.get("replace_text_overlay", True)))
        caption_form.addRow("ترجمه روی زیرنویس", self.replace_text_overlay_check)
        caption_layout.addWidget(caption_controls)
        appearance_layout.addWidget(caption_group)

        preview_card = QFrame(appearance_page)
        preview_card.setObjectName("captionPreviewCard")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(16, 13, 16, 15)
        preview_layout.setSpacing(9)
        preview_top = QHBoxLayout()
        preview_title = QLabel("پیش‌نمایش زیرنویس")
        preview_title.setObjectName("captionPreviewTitle")
        preview_tag = QLabel("پیش‌نمایش زنده")
        preview_tag.setObjectName("captionPreviewTag")
        self.caption_preview_mode = QLabel("جایگزینی زیرنویس فعال")
        self.caption_preview_mode.setObjectName("captionPreviewMode")
        preview_top.addWidget(preview_title)
        preview_top.addStretch(1)
        preview_top.addWidget(self.caption_preview_mode)
        preview_top.addWidget(preview_tag)
        preview_layout.addLayout(preview_top)
        preview_stage = QFrame(preview_card)
        preview_stage.setObjectName("captionPreviewStage")
        self.caption_preview_source = QLabel(
            "متن اصلی نمونه (در بازی با ترجمه جایگزین می‌شود):  The path ahead is not always clear."
        )
        self.caption_preview_source.setObjectName("captionPreviewEnglish")
        self.caption_preview_source.setWordWrap(True)
        preview_layout.addWidget(self.caption_preview_source)

        stage_layout = QVBoxLayout(preview_stage)
        stage_layout.setContentsMargins(18, 15, 18, 15)
        stage_layout.setSpacing(8)
        stage_layout.addStretch(1)
        self.caption_preview_bubble = QFrame(preview_stage)
        self.caption_preview_bubble.setObjectName("captionPreviewBubble")
        bubble_layout = QVBoxLayout(self.caption_preview_bubble)
        bubble_layout.setContentsMargins(18, 14, 18, 14)
        bubble_layout.setSpacing(0)
        preview_persian = QLabel("مسیر پیش رو همیشه روشن و مشخص نیست.")
        preview_persian.setObjectName("captionPreviewPersian")
        preview_persian.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_persian.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        preview_persian.setWordWrap(True)
        preview_persian.setGraphicsEffect(QGraphicsDropShadowEffect(preview_persian))
        self.caption_preview_persian = preview_persian
        bubble_layout.addWidget(preview_persian)
        stage_layout.addWidget(self.caption_preview_bubble, 0, Qt.AlignmentFlag.AlignHCenter)
        stage_layout.addStretch(1)
        preview_layout.addWidget(preview_stage)
        preview_hint = QLabel("تغییرات ظاهر، اندازه قلم، شفافیت و گردی گوشه‌ها را زنده ببین.")
        self.caption_preview_hint = preview_hint
        preview_hint.setObjectName("secondaryInfo")
        preview_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(preview_hint)
        appearance_layout.addWidget(preview_card)
        appearance_layout.addStretch(1)
        self.caption_style_combo.currentIndexChanged.connect(self._sync_caption_style_buttons)
        self.caption_style_combo.currentIndexChanged.connect(self._update_caption_preview)
        self.keep_last_translation_check.toggled.connect(self._update_caption_preview)
        self.replace_text_overlay_check.toggled.connect(self._update_caption_preview)
        self.caption_opacity_slider.valueChanged.connect(self._update_caption_preview)
        self.radius_spin.valueChanged.connect(self._update_caption_preview)
        self.font_spin.valueChanged.connect(self._update_caption_preview)
        self._update_toolbar_glass_preview()
        self._add_scroll_tab(appearance_page, "sun", "ظاهر")

        # 4. Translation engines — overview cards and one focused page per engine.
        self._build_translation_center()

        # 4. Local library / privacy — action cards match the Appearance page.
        library_page, library_layout = self._page(
            "کتابخانه شخصی و داده‌ها",
            "واژه‌نامه، تاریخچه و شیوه نگهداری اطلاعات محلی برنامه را از این بخش مدیریت کن.",
        )
        self.library_glossary_summary = QLabel("—")
        self.library_glossary_summary.setObjectName("librarySummaryValue")
        self.library_history_summary = QLabel("—")
        self.library_history_summary.setObjectName("librarySummaryValue")

        self.library_action_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.library_action_row.setContentsMargins(0, 0, 0, 0)
        self.library_action_row.setSpacing(10)

        glossary_card = QFrame(library_page)
        glossary_card.setObjectName("libraryActionCard")
        glossary_card_layout = QVBoxLayout(glossary_card)
        glossary_card_layout.setContentsMargins(14, 13, 14, 13)
        glossary_card_layout.setSpacing(7)
        glossary_title = QLabel("کتابخانه واژه‌نامه")
        glossary_title.setObjectName("libraryActionTitle")
        glossary_desc = QLabel("معادل‌های تأییدشده برای نام‌ها، مکان‌ها و اصطلاحات بازی.")
        glossary_desc.setObjectName("libraryActionDescription")
        glossary_desc.setWordWrap(True)
        glossary_card_layout.addWidget(glossary_title)
        glossary_card_layout.addWidget(glossary_desc)
        glossary_card_layout.addWidget(self.library_glossary_summary)
        glossary_card_button = QPushButton("مدیریت واژه‌نامه")
        glossary_card_button.setObjectName("libraryActionButton")
        glossary_card_button.setProperty("themeIconName", "book-open")
        glossary_card_button.setProperty("themeIconSize", 16)
        glossary_card_button.setIcon(icon("book-open", size=16))
        glossary_card_button.clicked.connect(lambda: self.set_workspace_page("glossary"))
        glossary_card_layout.addWidget(glossary_card_button)
        self.library_action_row.addWidget(glossary_card, 1)

        history_card = QFrame(library_page)
        history_card.setObjectName("libraryActionCard")
        history_card_layout = QVBoxLayout(history_card)
        history_card_layout.setContentsMargins(14, 13, 14, 13)
        history_card_layout.setSpacing(7)
        history_title = QLabel("تاریخچه ترجمه")
        history_title.setObjectName("libraryActionTitle")
        history_desc = QLabel("ترجمه‌های اخیر و اصلاحات ثبت‌شده را مرور کن.")
        history_desc.setObjectName("libraryActionDescription")
        history_desc.setWordWrap(True)
        history_card_layout.addWidget(history_title)
        history_card_layout.addWidget(history_desc)
        history_card_layout.addWidget(self.library_history_summary)
        history_card_button = QPushButton("مشاهده تاریخچه")
        history_card_button.setObjectName("libraryActionButton")
        history_card_button.setProperty("themeIconName", "clock")
        history_card_button.setProperty("themeIconSize", 16)
        history_card_button.setIcon(icon("clock", size=16))
        history_card_button.clicked.connect(lambda: self.set_workspace_page("history"))
        history_card_layout.addWidget(history_card_button)
        self.library_action_row.addWidget(history_card, 1)
        library_layout.addLayout(self.library_action_row)

        retention_card = QFrame(library_page)
        retention_card.setObjectName("libraryActionCard")
        retention_layout = QVBoxLayout(retention_card)
        retention_layout.setContentsMargins(14, 12, 14, 12)
        retention_layout.setSpacing(6)
        retention_title = QLabel("نگهداری داده‌ها")
        retention_title.setObjectName("libraryActionTitle")
        retention_desc = QLabel("تعیین کن تاریخچه پس از بستن برنامه برای اجرای بعدی حفظ شود یا نه.")
        retention_desc.setObjectName("libraryActionDescription")
        retention_desc.setWordWrap(True)
        self.persistent_history = QCheckBox("ذخیره دائمی تاریخچه ترجمه")
        self.persistent_history.setChecked(bool(self.settings.get("history_persistent", False)))
        self.persistent_history.stateChanged.connect(self._refresh_library_summary)
        retention_layout.addWidget(retention_title)
        retention_layout.addWidget(retention_desc)
        retention_layout.addWidget(self.persistent_history)
        library_layout.addWidget(retention_card)

        privacy_card = QFrame(library_page)
        privacy_card.setObjectName("libraryPrivacyCard")
        privacy_layout = QVBoxLayout(privacy_card)
        privacy_layout.setContentsMargins(14, 12, 14, 12)
        privacy_layout.setSpacing(6)
        privacy_title = QLabel("حریم خصوصی")
        privacy_title.setObjectName("libraryActionTitle")
        privacy_note = QLabel(
            "اطلاعات برنامه به‌صورت محلی روی همین دستگاه نگهداری می‌شوند.\n"
            "با غیرفعال‌کردن ذخیره دائمی، تاریخچه برای اجرای بعدی حفظ نمی‌شود.\n"
            "واژه‌نامه و تنظیمات برنامه در فضای محلی برنامه باقی می‌مانند."
        )
        privacy_note.setObjectName("libraryPrivacyNote")
        privacy_note.setTextFormat(Qt.TextFormat.PlainText)
        privacy_note.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        privacy_note.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
            | Qt.AlignmentFlag.AlignAbsolute
        )
        privacy_note.setWordWrap(True)
        privacy_layout.addWidget(privacy_title)
        privacy_layout.addWidget(privacy_note)
        library_layout.addWidget(privacy_card)
        library_layout.addStretch(1)
        self._add_scroll_tab(library_page, "database", "داده‌ها")

        # 3. Advanced capture scheduling and diagnostics are kept out of the
        # everyday performance page, but remain available without hiding options.
        advanced_page, advanced_layout = self._page(
            "عملکرد و عیب‌یابی",
            "پروفایل تشخیص، هماهنگی با پنجره بازی و تنظیم دقیق مصرف منابع را از این بخش مدیریت کن.",
        )

        ocr_section = QGroupBox("پروفایل‌های تشخیص متن", advanced_page)
        ocr_section_layout = QVBoxLayout(ocr_section)
        ocr_section_layout.setContentsMargins(14, 14, 14, 14)
        ocr_section_layout.setSpacing(9)

        self.profile_combo = QComboBox(ocr_section)
        self.profile_combo.addItem("سریع · مناسب سیستم‌های قدیمی", "fast")
        self.profile_combo.addItem("متعادل · کیفیت و سرعت", "balanced")
        self.profile_combo.addItem("دقیق · پردازش سنگین‌تر", "accurate")
        selected_profile = str(self.settings.get("quality_profile", "fast"))
        if selected_profile not in {"fast", "balanced", "accurate"}:
            selected_profile = "fast"
        selected_index = max(0, self.profile_combo.findData(selected_profile))
        self.profile_combo.setCurrentIndex(selected_index)
        self.profile_combo.setVisible(False)

        # Keep independent scheduling and CPU allocations for each OCR preset.
        raw_profile_settings = self.settings.get("ocr_profile_settings", {})
        if not isinstance(raw_profile_settings, dict):
            raw_profile_settings = {}
        self._ocr_profile_settings: dict[str, dict[str, int]] = {}
        for profile_key in ("fast", "balanced", "accurate"):
            preset = ocr_profile_details(profile_key)
            raw = raw_profile_settings.get(profile_key, {})
            if not isinstance(raw, dict):
                raw = {}
            def _bounded_profile_value(name: str, fallback: int, minimum: int, maximum: int) -> int:
                try:
                    value = int(raw.get(name, fallback))
                except (TypeError, ValueError, OverflowError):
                    value = int(fallback)
                return max(minimum, min(maximum, value))
            self._ocr_profile_settings[profile_key] = {
                "scan_interval_ms": _bounded_profile_value("scan_interval_ms", int(preset["interval_ms"]), 200, 2000),
                "stable_reads": _bounded_profile_value("stable_reads", int(preset["stable_reads"]), 1, 3),
                "ocr_cpu_threads": _bounded_profile_value("ocr_cpu_threads", int(self.settings.get("ocr_cpu_threads", 2)), 1, 8),
            }
        if not raw_profile_settings or selected_profile not in raw_profile_settings:
            self._ocr_profile_settings[selected_profile] = {
                "scan_interval_ms": max(200, min(2000, int(self.settings.get("scan_interval_ms", 400)))),
                "stable_reads": max(1, min(3, int(self.settings.get("stable_reads", 1)))),
                "ocr_cpu_threads": max(1, min(8, int(self.settings.get("ocr_cpu_threads", 2)))),
            }
        self._active_ocr_profile = selected_profile

        self.profile_stack = QStackedWidget(ocr_section)
        self.profile_stack.setObjectName("ocrProfileStack")
        profile_picker_page = QWidget(self.profile_stack)
        profile_picker_layout = QVBoxLayout(profile_picker_page)
        profile_picker_layout.setContentsMargins(0, 0, 0, 0)
        profile_picker_layout.setSpacing(8)
        profile_hint = QLabel("برای انتخاب، روی هر ردیف بزن؛ تنظیمات زمان‌بندی و منابع هر پروفایل مستقل ذخیره می‌شود.")
        profile_hint.setObjectName("secondaryInfo")
        profile_hint.setWordWrap(True)
        profile_picker_layout.addWidget(profile_hint)
        self.profile_cards: dict[str, tuple[EngineCardFrame, QLabel, QLabel, QPushButton]] = {}
        self.profile_icon_labels = []
        profile_specs = (
            ("fast", "سریع", "Tiny · 736 px", "مناسب سیستم‌های کم‌مصرف و واکنش سریع.", "zap"),
            ("balanced", "متعادل", "Small · 960 px", "تعادل میان وضوح تشخیص و زمان پردازش.", "gauge"),
            ("accurate", "دقیق", "Medium · 1280 px", "برای متن ریزتر و صحنه‌های شلوغ با هزینه پردازشی بیشتر.", "scan-search"),
        )
        for profile_key, title_text, badge_text, description_text, glyph_name in profile_specs:
            card = EngineCardFrame(profile_picker_page)
            card.setObjectName("ocrProfileCard")
            card.setProperty("active", profile_key == selected_profile)
            card.setMinimumHeight(78)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(12, 9, 12, 9)
            card_layout.setSpacing(10)
            glyph_label = QLabel()
            profile_theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
            glyph_label.setPixmap(icon(glyph_name, color=profile_theme["accent"], size=21).pixmap(21, 21))
            self.profile_icon_labels.append((glyph_label, glyph_name, 21))
            glyph_label.setFixedSize(25, 25)
            glyph_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            card_layout.addWidget(glyph_label)
            texts = QVBoxLayout()
            texts.setSpacing(3)
            title_label = QLabel(title_text)
            title_label.setObjectName("ocrProfileTitle")
            title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            description_label = QLabel(description_text)
            description_label.setObjectName("ocrProfileDescription")
            description_label.setWordWrap(True)
            description_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            texts.addWidget(title_label)
            texts.addWidget(description_label)
            card_layout.addLayout(texts, 1)
            badge = QLabel(badge_text)
            badge.setObjectName("ocrProfileBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_layout.addWidget(badge)
            summary = QLabel()
            summary.setObjectName("ocrProfileStats")
            summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_layout.addWidget(summary)
            action = QPushButton("شخصی‌سازی")
            action.setObjectName("ocrProfileAction")
            action.setProperty("themeIconName", "sliders-horizontal")
            action.setProperty("themeIconSize", 15)
            action.setIcon(icon("sliders-horizontal", size=15))
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.clicked.connect(lambda _checked=False, key=profile_key: self._open_quality_profile_settings(key))
            card_layout.addWidget(action)
            card.clicked.connect(lambda key=profile_key: self._select_quality_profile(key))
            self.profile_cards[profile_key] = (card, badge, summary, action)
            profile_picker_layout.addWidget(card)
        profile_picker_layout.addStretch(1)
        self.profile_stack.addWidget(profile_picker_page)

        profile_settings_page = QWidget(self.profile_stack)
        profile_settings_layout = QVBoxLayout(profile_settings_page)
        profile_settings_layout.setContentsMargins(0, 0, 0, 0)
        profile_settings_layout.setSpacing(10)
        profile_detail_header = QHBoxLayout()
        self.profile_detail_title = QLabel("تنظیمات پروفایل")
        self.profile_detail_title.setObjectName("engineCardTitle")
        profile_back = QPushButton("بازگشت به پروفایل‌ها")
        profile_back.setObjectName("secondaryActionButton")
        profile_back.setProperty("themeIconName", "arrow-right")
        profile_back.setProperty("themeIconSize", 15)
        profile_back.setIcon(icon("arrow-right", size=15))
        profile_back.clicked.connect(self._show_quality_profile_overview)
        profile_detail_header.addWidget(self.profile_detail_title, 1)
        profile_detail_header.addWidget(profile_back)
        profile_settings_layout.addLayout(profile_detail_header)

        self.profile_info_label = QLabel()
        self.profile_info_label.setObjectName("secondaryInfo")
        self.profile_info_label.setWordWrap(True)
        profile_settings_layout.addWidget(self.profile_info_label)

        advanced_capture = QGroupBox("زمان‌بندی و منابع پردازشی همین پروفایل", profile_settings_page)
        advanced_form = self._new_form(advanced_capture)
        active_values = self._ocr_profile_settings[selected_profile]
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(200, 2000)
        self.interval_spin.setSingleStep(50)
        self.interval_spin.setSuffix(" میلی‌ثانیه")
        self.interval_spin.setValue(active_values["scan_interval_ms"])
        advanced_form.addRow("فاصله بررسی متن", self.interval_spin)

        self.stable_spin = QSpinBox()
        self.stable_spin.setRange(1, 3)
        self.stable_spin.setValue(active_values["stable_reads"])
        advanced_form.addRow("تأیید پایداری متن", self.stable_spin)

        self.ocr_cpu_threads_spin = QSpinBox()
        self.ocr_cpu_threads_spin.setRange(1, 8)
        self.ocr_cpu_threads_spin.setValue(active_values["ocr_cpu_threads"])
        advanced_form.addRow("رشته‌های پردازشی برای تشخیص متن", self.ocr_cpu_threads_spin)
        thread_hint = QLabel(
            "تعداد رشته بیشتر همیشه سریع‌تر نیست؛ برای CPUهای ۴ رشته‌ای معمولاً ۱ یا ۲ رشته نقطه شروع مناسبی است."
        )
        thread_hint.setObjectName("secondaryInfo")
        thread_hint.setWordWrap(True)
        advanced_form.addRow("پیشنهاد سخت‌افزاری", thread_hint)
        profile_settings_layout.addWidget(advanced_capture)
        self.profile_stack.addWidget(profile_settings_page)
        ocr_section_layout.addWidget(self.profile_stack)
        advanced_layout.addWidget(ocr_section)

        target_section = QGroupBox("پنجره هدف و هماهنگی", advanced_page)
        target_form = self._new_form(target_section)
        self.follow_window_check = QCheckBox("همراهی با پنجره بازی")
        self.follow_window_check.setChecked(bool(self.settings.get("follow_target_window", True)))
        target_form.addRow("ردیابی پنجره", self.follow_window_check)
        follow_hint = QLabel("با حرکت یا تغییر اندازه بازی، محدوده انتخاب‌شده هم جابه‌جا می‌شود.")
        follow_hint.setObjectName("secondaryInfo")
        follow_hint.setWordWrap(True)
        target_form.addRow("نحوه ردیابی", follow_hint)
        advanced_layout.addWidget(target_section)

        diagnostics = QGroupBox("گزارش و عیب‌یابی", advanced_page)
        diagnostics_form = self._new_form(diagnostics)
        self.status_log_enabled_check = QCheckBox("نمایش دکمه گزارش در نوار کنترل")
        self.status_log_enabled_check.setChecked(bool(self.settings.get("status_log_enabled", True)))
        diagnostics_form.addRow("گزارش زنده", self.status_log_enabled_check)
        self.status_log_button = QPushButton("باز کردن گزارش زنده")
        self.status_log_button.clicked.connect(self.status_log_requested.emit)
        diagnostics_form.addRow("ابزار عیب‌یابی", self.status_log_button)
        advanced_layout.addWidget(diagnostics)
        advanced_layout.addStretch(1)

        self.profile_combo.currentIndexChanged.connect(self._apply_quality_profile)
        self.interval_spin.valueChanged.connect(self._update_quality_profile_info)
        self.interval_spin.valueChanged.connect(self._refresh_overview)
        self.stable_spin.valueChanged.connect(self._update_quality_profile_info)
        self.ocr_cpu_threads_spin.valueChanged.connect(self._update_quality_profile_info)
        self._update_quality_profile_info()
        self._add_scroll_tab(advanced_page, "settings", "عملکرد و عیب‌یابی")

        # Shared workspace pages: history, glossary and diagnostics live inside
        # this same glass control center instead of opening detached dialogs.
        self._build_workspace_pages()
        self._refresh_library_summary()
        self.nav.setCurrentRow(0)

        footer = QFrame(self)
        self.footer_card = footer
        footer.setObjectName("settingsFooter")
        footer_layout = QHBoxLayout(footer)
        self.footer_layout = footer_layout
        footer_layout.setContentsMargins(14, 8, 14, 8)
        footer_layout.setSpacing(12)
        footer_note = QLabel("تغییرات پس از ذخیره در برنامه اعمال می‌شوند.")
        self.footer_note = footer_note
        footer_note.setObjectName("settingsFooterNote")
        footer_layout.addWidget(footer_note, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_button.setText("ذخیره تغییرات")
        save_button.setObjectName("primaryActionButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("انصراف")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        footer_layout.addWidget(buttons)
        outer.addWidget(footer)

        # Apply after all controls and QFormLayout-generated labels exist.
        self._apply_control_center_rtl()
        self._update_responsive_layout()
        self._refresh_overview()

    def _add_workspace_widget(self, widget: QWidget, icon_name: str, title: str) -> None:
        """Place an existing feature view inside the shared page stack."""
        widget.setProperty("embeddedWorkspace", True)
        widget.setParent(self.tabs)
        if isinstance(widget, QDialog):
            widget.setWindowFlags(Qt.WindowType.Widget)
        widget.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        widget.setMinimumSize(0, 0)
        self.tabs.addWidget(widget)
        item = QListWidgetItem(icon(icon_name, size=18), title)
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
        item.setSizeHint(QSize(0, 44))
        self.nav.addItem(item)

    def _build_workspace_pages(self) -> None:
        """Reserve workspace routes cheaply; construct heavy views on first use."""
        self._workspace_placeholders: dict[str, QWidget] = {}
        self._workspace_pages: dict[str, QWidget] = {}
        for name, icon_name, title, description in (
            ("history", "clock", "تاریخچه ترجمه", "تاریخچه هنگام ورود به این بخش بارگذاری می‌شود."),
            ("glossary", "book-open", "واژه‌نامه", "واژه‌نامه هنگام ورود به این بخش بارگذاری می‌شود."),
            ("status", "activity", "گزارش زنده", "گزارش‌ها هنگام ورود به این بخش بارگذاری می‌شوند."),
        ):
            placeholder = QWidget(self.tabs)
            placeholder.setObjectName("workspaceLazyPlaceholder")
            placeholder_layout = QVBoxLayout(placeholder)
            placeholder_layout.setContentsMargins(24, 24, 24, 24)
            placeholder_layout.addStretch(1)
            heading = QLabel(title)
            heading.setObjectName("settingsPageTitle")
            heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            note = QLabel(description)
            note.setObjectName("secondaryInfo")
            note.setAlignment(Qt.AlignmentFlag.AlignCenter)
            note.setWordWrap(True)
            placeholder_layout.addWidget(heading)
            placeholder_layout.addWidget(note)
            placeholder_layout.addStretch(1)
            self._workspace_placeholders[name] = placeholder
            self._add_workspace_widget(placeholder, icon_name, title)

    def _ensure_workspace_page(self, name: str) -> QWidget | None:
        """Create and install a workspace view only when the user requests it."""
        existing = self._workspace_pages.get(name)
        if existing is not None:
            return existing
        placeholder = self._workspace_placeholders.get(name)
        if placeholder is None:
            return None

        try:
            if name == "history":
                if self.history_manager is None:
                    return placeholder
                widget = HistoryDialog(self.history_manager, self.settings, self)
                widget.setWindowTitle("")
                widget.setMinimumSize(0, 0)
                widget.close_button.hide()
                self.history_page = widget
                widget.translation_corrected.connect(self.translation_correction_requested.emit)
            elif name == "glossary":
                widget = GlossaryDialog(
                    self.settings.get("glossary", {}), self.settings.copy(), self
                )
                widget.setWindowTitle("")
                widget.setMinimumSize(0, 0)
                widget.setMaximumSize(16777215, 16777215)
                widget.set_embedded(True)
                widget.terms_saved.connect(self._on_embedded_glossary_saved)
                self.glossary_page = widget
            elif name == "status":
                widget = StatusLogDialog(
                    self.settings, self.status_entries, self.current_status_text, self
                )
                widget.setWindowTitle("")
                widget.close_button.hide()
                self.status_page = widget
            else:
                return None
        except Exception as exc:
            logging.getLogger(__name__).exception("Unable to create control-center workspace: %s", name)
            labels = placeholder.findChildren(QLabel)
            if labels:
                labels[-1].setText(
                    f"بارگذاری بخش «{'واژه‌نامه' if name == 'glossary' else name}» ناموفق بود. "
                    f"برای تلاش دوباره، به بخش دیگری برو و دوباره این صفحه را باز کن.\n"
                    f"{type(exc).__name__}: {exc}"
                )
            return placeholder

        index = self.tabs.indexOf(placeholder)
        self.tabs.removeWidget(placeholder)
        widget.setParent(self.tabs)
        if isinstance(widget, QDialog):
            widget.setWindowFlags(Qt.WindowType.Widget)
        widget.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        widget.setMinimumSize(0, 0)
        resolved_index = max(0, index)
        self.tabs.insertWidget(resolved_index, widget)
        self._workspace_pages[name] = widget
        # Removing the selected placeholder can make QStackedWidget switch to
        # a neighbouring page. Restore the route explicitly after insertion.
        if self.nav.currentRow() == resolved_index:
            self.tabs.setCurrentIndex(resolved_index)
        placeholder.deleteLater()
        if name == "status":
            widget.set_current_status(self.current_status_text)
        if name == "glossary":
            self._refresh_library_summary()
        return widget

    def _on_embedded_glossary_saved(self, terms: dict) -> None:
        self.settings["glossary"] = dict(terms or {})
        self._refresh_library_summary()
        self.glossary_changed.emit(self.settings["glossary"].copy())

    def _refresh_library_summary(self, *_args) -> None:
        if not hasattr(self, "library_glossary_summary"):
            return
        terms = getattr(getattr(self, "glossary_page", None), "terms", self.settings.get("glossary", {}))
        self.library_glossary_summary.setText(f"{len(terms or {}):,} اصطلاح")
        persistent = bool(self.persistent_history.isChecked()) if hasattr(self, "persistent_history") else bool(self.settings.get("history_persistent", False))
        if self.history_manager is not None:
            try:
                count = int(self.history_manager.count(""))
            except Exception:
                count = 0
        else:
            count = 0
        mode_text = "ذخیره دائمی" if persistent else "حافظه موقت"
        self.library_history_summary.setText(f"{count:,} ترجمه · {mode_text}")

    def publish_translation_entry(self, entry: dict[str, Any]) -> None:
        """Synchronize live translation data with the active control-center page."""
        history_page = self.history_page
        if history_page is not None and history_page.isVisible():
            history_page.prepend_live_entry(entry)

        current_row = self.nav.currentRow()
        if current_row == self.navigation_rows["overview"]:
            self._refresh_overview_recent_activity()
        elif current_row == self.navigation_rows["library"]:
            self._refresh_library_summary()

    def append_status_entry(self, timestamp: str, message: str) -> None:
        if self.status_page is not None:
            self.status_page.set_current_status(self.current_status_text)
            self.status_page.append_entry(timestamp, message)

    def set_current_status(self, message: str) -> None:
        self.current_status_text = str(message or "آماده‌باش")
        if self.status_page is not None:
            self.status_page.set_current_status(self.current_status_text)
        if hasattr(self, "overview_status_value"):
            self.overview_status_value.setText(self.current_status_text)

    def set_workspace_page(self, name: str) -> None:
        row = self.navigation_rows.get(str(name), 0)
        self.nav.setCurrentRow(row)
        if name == "history" and self.history_page is not None:
            self.history_page.refresh()
        elif name == "overview":
            self._refresh_overview_recent_activity()

    def _create_overview_metric(self, title: str, detail: str, icon_name: str, value_attr: str) -> QFrame:
        if not hasattr(self, "overview_icon_labels"):
            self.overview_icon_labels = []
        card = QFrame()
        card.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        card.setObjectName("overviewMetricCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(15, 13, 15, 13)
        layout.setSpacing(7)
        top = QHBoxLayout()
        glyph = QLabel()
        glyph.setPixmap(icon(icon_name, color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=19).pixmap(19, 19))
        glyph.setProperty("iconName", icon_name)
        self.overview_icon_labels.append((glyph, icon_name, 19))
        glyph.setFixedSize(22, 22)
        heading = QLabel(title)
        heading.setObjectName("overviewMetricTitle")
        top.addWidget(glyph)
        top.addWidget(heading, 1)
        layout.addLayout(top)
        value = QLabel("—")
        value.setObjectName("overviewMetricValue")
        value.setWordWrap(True)
        setattr(self, value_attr, value)
        layout.addWidget(value)
        note = QLabel(detail)
        note.setObjectName("overviewMetricHint")
        note.setWordWrap(True)
        layout.addWidget(note)
        return card

    def _build_overview_page(self) -> None:
        page, layout = self._page(
            "نمای کلی",
            "وضعیت برنامه را یک‌جا ببین و از همین‌جا به بخش‌های مهم برو.",
        )
        hero = QFrame(page)
        hero.setObjectName("overviewHero")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(20, 18, 20, 18)
        hero_layout.setSpacing(7)
        eyebrow = QLabel("گلس ترنسلیتر  ·  فضای مدیریت")
        eyebrow.setObjectName("overviewEyebrow")
        eyebrow.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        eyebrow.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        title = QLabel("تنظیمات و وضعیت، یک‌جا")
        title.setObjectName("overviewHeroTitle")
        subtitle = QLabel("موتور ترجمه، ظاهر زیرنویس و عملکرد برنامه را از یک فضای منظم مدیریت کن.")
        subtitle.setObjectName("overviewHeroSubtitle")
        subtitle.setWordWrap(True)
        hero_layout.addWidget(eyebrow)
        hero_layout.addWidget(title)
        hero_layout.addWidget(subtitle)
        layout.addWidget(hero)

        status_panel = QFrame(page)
        status_panel.setObjectName("overviewStatusPanel")
        status_layout = QHBoxLayout(status_panel)
        status_layout.setContentsMargins(15, 11, 15, 11)
        status_layout.setSpacing(10)
        status_glyph = QLabel()
        status_glyph.setPixmap(icon("activity", color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=19).pixmap(19, 19))
        status_glyph.setFixedSize(24, 24)
        self.overview_icon_labels.append((status_glyph, "activity", 19))
        status_layout.addWidget(status_glyph)
        status_texts = QVBoxLayout()
        status_texts.setSpacing(2)
        status_caption = QLabel("وضعیت فعلی برنامه")
        status_caption.setObjectName("overviewStatusCaption")
        self.overview_status_value = QLabel(self.current_status_text)
        self.overview_status_value.setObjectName("overviewStatusValue")
        self.overview_status_value.setWordWrap(True)
        status_texts.addWidget(status_caption)
        status_texts.addWidget(self.overview_status_value)
        status_layout.addLayout(status_texts, 1)
        layout.addWidget(status_panel)

        metrics = QWidget(page)
        metrics.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        grid = QGridLayout(metrics)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(11)
        grid.setVerticalSpacing(11)
        cards = (
            self._create_overview_metric("موتور ترجمه", "موتور انتخاب‌شده در برنامه", "languages", "overview_engine_value"),
            self._create_overview_metric("پروفایل تشخیص", "تعادل سرعت و دقت تشخیص متن", "scan", "overview_profile_value"),
            self._create_overview_metric("پوسته برنامه", "ظاهر فعال Glass Translator", "sun", "overview_theme_value"),
            self._create_overview_metric("فاصله بررسی متن", "بازه فعلی دریافت و بررسی فریم", "timer", "overview_scan_interval_value"),
        )
        for index, card in enumerate(cards):
            grid.addWidget(card, index // 2, index % 2)
        layout.addWidget(metrics)

        quick_frame = QFrame(page)
        quick_frame.setObjectName("overviewQuickPanel")
        quick_layout = QVBoxLayout(quick_frame)
        quick_layout.setContentsMargins(15, 13, 15, 14)
        quick_layout.setSpacing(10)
        quick_title = QLabel("دسترسی سریع")
        quick_title.setObjectName("overviewSectionTitle")
        quick_layout.addWidget(quick_title)
        quick_row = QGridLayout()
        quick_row.setHorizontalSpacing(8)
        quick_row.setVerticalSpacing(8)
        quick_actions = (
            ("ظاهر و زیرنویس", 1, "sun"),
            ("موتورهای ترجمه", 2, "languages"),
            ("تاریخچه ترجمه", 5, "clock"),
            ("واژه‌نامه", 6, "book-open"),
            ("گزارش زنده", 7, "activity"),
            ("عملکرد و عیب‌یابی", 4, "settings"),
        )
        for index, (label, row, glyph_name) in enumerate(quick_actions):
            action = QPushButton(label)
            action.setObjectName("overviewQuickAction")
            action.setProperty("iconName", glyph_name)
            action.setIcon(icon(glyph_name, color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=17))
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.clicked.connect(lambda _checked=False, target=row: self.nav.setCurrentRow(target))
            quick_row.addWidget(action, index // 2, index % 2)
        quick_layout.addLayout(quick_row)
        layout.addWidget(quick_frame)

        shortcut_panel = QFrame(page)
        shortcut_panel.setObjectName("overviewShortcutPanel")
        shortcut_layout = QVBoxLayout(shortcut_panel)
        shortcut_layout.setContentsMargins(14, 10, 14, 10)
        shortcut_layout.setSpacing(7)
        shortcut_title = QLabel("میانبرهای سریع")
        shortcut_title.setObjectName("overviewSectionTitle")
        shortcut_layout.addWidget(shortcut_title)
        shortcut_row = QHBoxLayout()
        self.overview_shortcut_row = shortcut_row
        shortcut_row.setContentsMargins(0, 0, 0, 0)
        shortcut_row.setSpacing(7)
        shortcut_specs = (
            ("F10", "شروع / توقف", "play"),
            ("F11", "حالت مطالعه", "pause"),
            ("F12", "انتخاب محدوده", "scan"),
        )
        for key, meaning, glyph in shortcut_specs:
            shortcut_button = QPushButton(f"{key}  ·  {meaning}")
            shortcut_button.setObjectName("overviewShortcutAction")
            shortcut_button.setIcon(icon(glyph, color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=15))
            shortcut_button.setProperty("iconName", glyph)
            shortcut_button.setMinimumHeight(34)
            shortcut_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            shortcut_button.setToolTip(f"اجرای فرمان {key}: {meaning}")
            shortcut_button.clicked.connect(
                lambda _checked=False, selected=key: self.shortcut_requested.emit(selected)
            )
            self.shortcut_buttons[key] = shortcut_button
            shortcut_row.addWidget(shortcut_button, 1)
        shortcut_layout.addLayout(shortcut_row)
        layout.addWidget(shortcut_panel)

        recent_panel = QFrame(page)
        recent_panel.setObjectName("overviewRecentPanel")
        recent_layout = QVBoxLayout(recent_panel)
        recent_layout.setContentsMargins(15, 13, 15, 13)
        recent_layout.setSpacing(9)
        recent_header = QHBoxLayout()
        recent_title = QLabel("فعالیت اخیر")
        recent_title.setObjectName("overviewSectionTitle")
        recent_header.addWidget(recent_title)
        recent_header.addStretch(1)
        recent_history_button = QPushButton("مشاهده تاریخچه")
        recent_history_button.setObjectName("overviewRecentHistoryButton")
        recent_history_button.setProperty("themeIconName", "clock")
        recent_history_button.setProperty("themeIconSize", 15)
        recent_history_button.setIcon(icon("clock", size=15))
        recent_history_button.clicked.connect(lambda: self.set_workspace_page("history"))
        recent_header.addWidget(recent_history_button)
        recent_layout.addLayout(recent_header)
        self.overview_recent_items_layout = QVBoxLayout()
        self.overview_recent_items_layout.setSpacing(7)
        recent_layout.addLayout(self.overview_recent_items_layout)
        layout.addWidget(recent_panel)
        self._refresh_overview_recent_activity()
        layout.addStretch(1)
        self._add_scroll_tab(page, "home", "نمای کلی")

    def _create_engine_detail_page(self, title: str, description: str) -> tuple[QWidget, QVBoxLayout]:
        page, layout = self._page(title, description)
        back = QPushButton("بازگشت به فهرست موتورهای ترجمه")
        back.setObjectName("secondaryActionButton")
        back.setIcon(icon("arrow-right", color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=16))
        back.setProperty("iconName", "arrow-right")
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.clicked.connect(self._show_engine_overview)
        layout.addWidget(
            back, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute
        )
        return page, layout

    def _create_engine_card(
        self, mode: str, title: str, description: str, icon_name: str, badge_text: str
    ) -> QFrame:
        card = EngineCardFrame()
        card.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        card.setObjectName("engineCard")
        card.setProperty("active", False)
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card.setMinimumHeight(154)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(15, 14, 15, 13)
        card_layout.setSpacing(8)
        top = QHBoxLayout()
        glyph = QLabel()
        glyph.setPixmap(icon(icon_name, color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=22).pixmap(22, 22))
        glyph.setFixedSize(25, 25)
        glyph.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.engine_card_glyphs[mode] = (glyph, icon_name)
        badge = QLabel(badge_text)
        badge.setObjectName("engineCardBadge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        top.addWidget(glyph)
        top.addStretch(1)
        top.addWidget(badge)
        card_layout.addLayout(top)
        heading = QLabel(title)
        heading.setObjectName("engineCardTitle")
        heading.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        card_layout.addWidget(heading)
        note = QLabel(description)
        note.setObjectName("engineCardDescription")
        note.setWordWrap(True)
        note.setMinimumHeight(39)
        note.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        card_layout.addWidget(note)
        action = QPushButton("تنظیمات این موتور")
        action.setObjectName("engineCardAction")
        action.setCursor(Qt.CursorShape.PointingHandCursor)
        action.clicked.connect(lambda _checked=False, selected=mode: self._open_engine_settings(selected))
        card_layout.addWidget(action)
        card.clicked.connect(lambda selected=mode: self._select_engine(selected))
        self.engine_cards[mode] = (card, badge, action)
        return card

    def _build_translation_center(self) -> None:
        translation_page, translation_layout = self._page(
            "موتورهای ترجمه",
            "برای هر موتور صفحه اختصاصی دارد؛ فقط تنظیمات مربوط به انتخابت نمایش داده می‌شود.",
        )
        self.mode_combo = QComboBox(translation_page)
        self.mode_combo.setObjectName("engineModeCombo")
        self.mode_combo.addItem("آنلاین رایگان · بدون کلید API", "free_online")
        self.mode_combo.addItem("گوگل کلاد · نیازمند کلید API", "google")
        self.mode_combo.addItem("مدل محلی · LM Studio", "local")
        self.mode_combo.addItem("آفلاین سبک · Marian NMT", "offline")
        self.mode_combo.addItem("آفلاین سریع · NLLB-200 سریع 600M", "offline_nllb")
        self.mode_combo.addItem("آفلاین باکیفیت · NLLB-200 باکیفیت 1.3B", "offline_nllb_quality")
        selected_index = self.mode_combo.findData(self.settings.get("mode", "local"))
        self.mode_combo.setCurrentIndex(max(0, selected_index))
        self.mode_combo.hide()  # The engine cards are the visible selector.

        self.engine_cards: dict[str, tuple[QFrame, QLabel, QPushButton]] = {}
        self.engine_card_glyphs: dict[str, tuple[QLabel, str]] = {}
        self.engine_detail_indices: dict[str, int] = {}
        self.engine_stack = QStackedWidget(translation_page)
        self.engine_stack.setObjectName("engineSettingsStack")
        self.engine_stack.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        overview = QWidget(translation_page)
        overview_layout = QVBoxLayout(overview)
        overview_layout.setContentsMargins(2, 2, 2, 2)
        overview_layout.setSpacing(12)
        selected_panel = QFrame(overview)
        selected_panel.setObjectName("activeEnginePanel")
        selected_layout = QHBoxLayout(selected_panel)
        selected_layout.setContentsMargins(15, 12, 15, 12)
        selected_layout.setSpacing(10)
        selected_glyph = QLabel()
        selected_glyph.setPixmap(icon("languages", color=THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])["accent"], size=21).pixmap(21, 21))
        self.engine_overview_glyph = selected_glyph
        selected_layout.addWidget(selected_glyph)
        selected_texts = QVBoxLayout()
        selected_title = QLabel("موتور انتخاب‌شده")
        selected_title.setObjectName("activeEngineTitle")
        self.active_engine_value = QLabel("—")
        self.active_engine_value.setObjectName("activeEngineValue")
        selected_texts.addWidget(selected_title)
        selected_texts.addWidget(self.active_engine_value)
        selected_layout.addLayout(selected_texts, 1)
        overview_layout.addWidget(selected_panel)

        cards_grid_host = QWidget(overview)
        cards_grid = QGridLayout(cards_grid_host)
        self.engine_cards_grid = cards_grid
        cards_grid.setContentsMargins(0, 0, 0, 0)
        cards_grid.setHorizontalSpacing(11)
        cards_grid.setVerticalSpacing(11)
        engines = (
            ("free_online", "آنلاین رایگان", "بدون کلید API؛ مناسب شروع سریع با اتصال اینترنت.", "globe", "آنلاین"),
            ("google", "گوگل کلاد", "ترجمه رسمی گوگل با کلید API و امکان هزینه مصرف.", "cloud", "رسمی"),
            ("local", "LM Studio", "اتصال به مدل هوش مصنوعی محلی از طریق سرور سازگار.", "brain", "هوش مصنوعی"),
            ("offline", "Marian NMT", "مدل آفلاین سبک برای ترجمه انگلیسی به فارسی.", "cpu", "سبک"),
            ("offline_nllb", "NLLB سریع ۶۰۰ میلیون", "مدل آفلاین سریع‌تر برای ترجمه پیوسته.", "zap", "آفلاین سریع"),
            ("offline_nllb_quality", "NLLB باکیفیت ۱٫۳ میلیارد", "مدل بزرگ‌تر با تمرکز بیشتر بر کیفیت ترجمه.", "brain", "کیفیت بالاتر"),
        )
        for index, (mode, title, description, glyph, badge) in enumerate(engines):
            card = self._create_engine_card(mode, title, description, glyph, badge)
            cards_grid.addWidget(card, index // 2, index % 2)
        overview_layout.addWidget(cards_grid_host)
        overview_layout.addStretch(1)
        self.engine_stack.addWidget(overview)

        # Online free detail
        page, page_layout = self._create_engine_detail_page(
            "آنلاین رایگان",
            "بدون کلید API کار می‌کند؛ درگاه جایگزین در صورت نیاز از اینجا قابل تنظیم است.",
        )
        section = QGroupBox("اتصال آنلاین", page)
        form = self._new_form(section)
        self.free_online_endpoint = self._ltr_field(
            QLineEdit(str(self.settings.get("free_online_endpoint", "https://mozhi.adminforge.de"))),
            "درگاه جایگزین؛ مسیر اصلی از Googletrans استفاده می‌کند",
        )
        form.addRow("درگاه جایگزین", self.free_online_endpoint)
        online_note = QLabel("این روش به اینترنت نیاز دارد و از درگاه‌های عمومی استفاده می‌کند؛ ممکن است محدودیت یا ناپایداری داشته باشند.")
        online_note.setObjectName("secondaryInfo")
        online_note.setWordWrap(True)
        form.addRow("نکته", online_note)
        page_layout.addWidget(section)
        self._add_engine_detail("free_online", page)

        # Google Cloud detail
        page, page_layout = self._create_engine_detail_page(
            "ترجمه ابری گوگل",
            "اتصال رسمی گوگل؛ برای استفاده باید سرویس ترجمه در پروژه گوگل کلاد فعال باشد.",
        )
        section = QGroupBox("اعتبارسنجی سرویس", page)
        form = self._new_form(section)
        self.google_api_key = self._ltr_field(
            QLineEdit(str(self.settings.get("google_api_key", ""))),
            "کلید API از پروژه گوگل کلاد",
        )
        self.google_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("کلید API گوگل", self.google_api_key)
        google_note = QLabel("این سرویس ممکن است براساس میزان استفاده هزینه داشته باشد. کلید API در فایل تنظیمات محلی برنامه ذخیره می‌شود.")
        google_note.setObjectName("secondaryInfo")
        google_note.setWordWrap(True)
        form.addRow("نکته امنیتی", google_note)
        page_layout.addWidget(section)
        self._add_engine_detail("google", page)

        # LM Studio detail
        page, page_layout = self._create_engine_detail_page(
            "مدل محلی · LM Studio",
            "مدل زبانی دلخواه را در LM Studio بارگذاری کن و سرور محلی را فعال نگه دار.",
        )
        section = QGroupBox("اتصال مدل محلی", page)
        form = self._new_form(section)
        self.lmstudio_url = self._ltr_field(
            QLineEdit(str(self.settings.get("lmstudio_base_url", "http://127.0.0.1:1234/v1")))
        )
        form.addRow("نشانی سرور", self.lmstudio_url)
        self.lmstudio_model = self._ltr_field(
            QLineEdit(str(self.settings.get("lmstudio_model", ""))),
            "خالی بماند تا مدل بارگذاری‌شده خودکار انتخاب شود",
        )
        form.addRow("شناسه مدل", self.lmstudio_model)
        self.lmstudio_system_prompt = QPlainTextEdit(str(self.settings.get(
            "lmstudio_system_prompt",
            "Translate English game dialogue into fluent, natural Persian. Preserve names, terminology, tone and meaning. Output only the Persian translation.",
        )))
        self.lmstudio_system_prompt.setPlaceholderText("دستورالعمل ترجمه برای مدل محلی…")
        self._update_plain_text_direction(self.lmstudio_system_prompt)
        self.lmstudio_system_prompt.textChanged.connect(
            lambda editor=self.lmstudio_system_prompt: self._update_plain_text_direction(editor)
        )
        self.lmstudio_system_prompt.setMinimumHeight(88)
        self.lmstudio_system_prompt.setMaximumHeight(140)
        form.addRow("دستورالعمل مدل", self.lmstudio_system_prompt)
        self.lmstudio_temperature = QSpinBox()
        self.lmstudio_temperature.setRange(0, 20)
        self.lmstudio_temperature.setSuffix(" / 10")
        self.lmstudio_temperature.setValue(round(float(self.settings.get("lmstudio_temperature", 0.2)) * 10))
        form.addRow("تنوع پاسخ", self.lmstudio_temperature)
        self.lmstudio_max_tokens = QSpinBox()
        self.lmstudio_max_tokens.setRange(64, 4096)
        self.lmstudio_max_tokens.setSingleStep(64)
        self.lmstudio_max_tokens.setValue(max(64, min(4096, int(self.settings.get("lmstudio_max_tokens", 768)))))
        form.addRow("حداکثر طول پاسخ", self.lmstudio_max_tokens)
        page_layout.addWidget(section)
        self._add_engine_detail("local", page)

        # Marian detail
        page, page_layout = self._create_engine_detail_page(
            "Marian NMT · آفلاین سبک",
            "مدل ترجمه ماشینی ثابت با مصرف منابع کمتر؛ مناسب سیستم‌هایی که توان پردازشی محدودی دارند.",
        )
        section = QGroupBox("وضعیت موتور", page)
        form = self._new_form(section)
        self.offline_threads_note = QLabel(
            "Marian NMT · مدل ترجمه ثابت است و تنظیماتی مانند دستور متنی یا میزان تنوع پاسخ ندارد. "
            "رفتار ترجمه از طریق وزن‌های آموزش‌دیده مدل تعیین می‌شود."
        )
        self.offline_threads_note.setObjectName("secondaryInfo")
        self.offline_threads_note.setWordWrap(True)
        form.addRow("درباره مدل", self.offline_threads_note)
        page_layout.addWidget(section)
        self._add_engine_detail("offline", page)

        # NLLB shared controls live below the detail stack, visible only for NLLB modes.
        self.nllb_common_section = QGroupBox("تنظیمات مشترک NLLB", translation_page)
        nllb_common_form = self._new_form(self.nllb_common_section)
        self.nllb_cpu_threads = QSpinBox()
        self.nllb_cpu_threads.setRange(1, 4)
        self.nllb_cpu_threads.setValue(max(1, min(4, int(self.settings.get("nllb_cpu_threads", 1)))))
        nllb_common_form.addRow("رشته‌های پردازشی مدل NLLB", self.nllb_cpu_threads)
        self.nllb_license_note = QLabel(f"مجوز وزن‌های NLLB: {MODEL_LICENSE} · فقط استفاده غیرتجاری")
        self.nllb_license_note.setObjectName("secondaryInfo")
        self.nllb_license_note.setWordWrap(True)
        nllb_common_form.addRow("مجوز مدل", self.nllb_license_note)
        self.nllb_runtime_note = QLabel()
        self.nllb_runtime_note.setObjectName("secondaryInfo")
        self.nllb_runtime_note.setWordWrap(True)
        nllb_common_form.addRow("موتور اجرا", self.nllb_runtime_note)

        # NLLB Fast detail
        page, page_layout = self._create_engine_detail_page(
            "NLLB-200 سریع · 600M",
            "مدل Distilled با حجم کمتر و اجرای INT8؛ برای ترجمه پیوسته انتخاب سبک‌تری است.",
        )
        section = QGroupBox("مدیریت مدل سریع", page)
        form = self._new_form(section)
        self.nllb_download_button = QPushButton("دریافت NLLB سریع ۶۰۰ میلیون")
        self.nllb_download_button.setObjectName("primaryActionButton")
        self.nllb_download_button.clicked.connect(self.nllb_download_requested.emit)
        self.nllb_progress = QProgressBar()
        self.nllb_progress.setRange(0, 100)
        self.nllb_progress.setValue(0)
        self.nllb_progress.setTextVisible(True)
        self.nllb_progress.setFormat("%p٪")
        self.nllb_progress.setMinimumHeight(17)
        self.nllb_status_label = QLabel()
        self.nllb_status_label.setObjectName("secondaryInfo")
        self.nllb_status_label.setWordWrap(True)
        form.addRow("دریافت مدل", self.nllb_download_button)
        form.addRow("پیشرفت دریافت", self.nllb_progress)
        form.addRow("وضعیت", self.nllb_status_label)
        page_layout.addWidget(section)
        self._add_engine_detail("offline_nllb", page)

        # NLLB Quality detail
        page, page_layout = self._create_engine_detail_page(
            "NLLB-200 باکیفیت · 1.3B",
            "مدل بزرگ‌تر برای کیفیت ترجمه بالاتر؛ حافظه بیشتری نیاز دارد و زمان پردازش آن طولانی‌تر است.",
        )
        section = QGroupBox("مدیریت مدل باکیفیت", page)
        form = self._new_form(section)
        self.nllb_quality_download_button = QPushButton("دریافت NLLB باکیفیت ۱٫۳ میلیارد")
        self.nllb_quality_download_button.setObjectName("primaryActionButton")
        self.nllb_quality_download_button.clicked.connect(self.nllb_quality_download_requested.emit)
        self.nllb_quality_progress = QProgressBar()
        self.nllb_quality_progress.setRange(0, 100)
        self.nllb_quality_progress.setValue(0)
        self.nllb_quality_progress.setTextVisible(True)
        self.nllb_quality_progress.setFormat("%p٪")
        self.nllb_quality_progress.setMinimumHeight(17)
        self.nllb_quality_status_label = QLabel()
        self.nllb_quality_status_label.setObjectName("secondaryInfo")
        self.nllb_quality_status_label.setWordWrap(True)
        form.addRow("دریافت مدل", self.nllb_quality_download_button)
        form.addRow("پیشرفت دریافت", self.nllb_quality_progress)
        form.addRow("وضعیت", self.nllb_quality_status_label)
        page_layout.addWidget(section)
        self._add_engine_detail("offline_nllb_quality", page)

        self.engine_note = QLabel()
        self.engine_note.setObjectName("engineDescriptionCard")
        self.engine_note.setWordWrap(True)
        self.engine_note.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        translation_layout.addWidget(self.engine_stack, 1)
        translation_layout.addWidget(self.nllb_common_section)
        translation_layout.addWidget(self.engine_note)

        actions_card = QFrame(translation_page)
        actions_card.setObjectName("engineTestPanel")
        actions_layout = QVBoxLayout(actions_card)
        actions_layout.setContentsMargins(14, 12, 14, 13)
        actions_layout.setSpacing(8)
        self.test_connection_button = QPushButton("آزمایش موتور انتخاب‌شده")
        self.test_connection_button.setObjectName("primaryActionButton")
        self.test_connection_button.clicked.connect(self._request_connection_test)
        self.test_status_label = QLabel("پس از تنظیم موتور، آزمایش را اجرا کن تا اتصال و دسترسی آن بررسی شود.")
        self.test_status_label.setWordWrap(True)
        self.test_status_label.setObjectName("connectionTestStatus")
        actions_layout.addWidget(self.test_connection_button)
        actions_layout.addWidget(self.test_status_label)
        translation_layout.addWidget(actions_card)
        self._add_scroll_tab(translation_page, "languages", "موتورهای ترجمه")

    def _add_engine_detail(self, mode: str, page: QWidget) -> None:
        self.engine_detail_indices[mode] = self.engine_stack.addWidget(page)

    def _select_engine(self, mode: str) -> None:
        """Select an engine directly from its card without opening its settings."""
        self.engine_stack.setCurrentIndex(0)
        self.nllb_common_section.setVisible(False)
        index = self.mode_combo.findData(mode)
        if index >= 0 and self.mode_combo.currentIndex() != index:
            self.mode_combo.setCurrentIndex(index)
        else:
            self._update_mode_fields()
        self._refresh_engine_cards()
        self._refresh_selected_engine_summary()
        self._refresh_overview()

    def _open_engine_settings(self, mode: str) -> None:
        """Open the engine detail page only after the user requests its settings."""
        self._select_engine(mode)
        self.engine_stack.setCurrentIndex(self.engine_detail_indices.get(mode, 1))
        self._update_mode_fields()
        self.nav.setCurrentRow(self.navigation_rows["translation"])

    def _show_engine_overview(self) -> None:
        self.engine_stack.setCurrentIndex(0)
        self.nllb_common_section.setVisible(False)
        self._refresh_engine_cards()

    def _refresh_engine_cards(self) -> None:
        if not hasattr(self, "engine_cards"):
            return
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        active_mode = str(self.mode_combo.currentData() or "local")
        for mode, (card, badge, action) in self.engine_cards.items():
            active = mode == active_mode
            card.setProperty("active", active)
            card.style().unpolish(card)
            card.style().polish(card)
            card.setToolTip("این موتور فعال است" if active else "برای انتخاب این موتور، روی کارت کلیک کن")
            glyph_info = self.engine_card_glyphs.get(mode)
            if glyph_info:
                glyph, glyph_name = glyph_info
                glyph.setPixmap(icon(glyph_name, color=theme["accent"] if active else theme["muted"], size=22).pixmap(22, 22))
            badge.setText("انتخاب‌شده" if active else {
                "free_online": "آنلاین", "google": "رسمی", "local": "محلی",
                "offline": "سبک", "offline_nllb": "سریع", "offline_nllb_quality": "کیفیت بالاتر",
            }.get(mode, "موتور"))
            badge.setStyleSheet(
                f"background:{theme['accent_soft'] if active else theme['separator']};"
                f"color:{theme['accent'] if active else theme['muted']};"
                f"border:1px solid {theme['focus'] if active else theme['border']};"
                "border-radius:8px;padding:4px 8px;font-weight:800;"
            )
            action.setText("تنظیمات موتور")

    def _refresh_overview(self) -> None:
        if not hasattr(self, "overview_engine_value"):
            return
        mode_titles = {
            "free_online": "آنلاین رایگان", "google": "گوگل کلاد", "local": "LM Studio",
            "offline": "Marian NMT", "offline_nllb": "NLLB سریع ۶۰۰ میلیون",
            "offline_nllb_quality": "NLLB باکیفیت ۱٫۳ میلیارد",
        }
        self.overview_engine_value.setText(mode_titles.get(str(self.mode_combo.currentData()), "—"))
        profile_titles = {"fast": "سریع", "balanced": "متعادل", "accurate": "دقیق"}
        self.overview_profile_value.setText(profile_titles.get(str(self.profile_combo.currentData()), "—"))
        self.overview_theme_value.setText({"روشن": "روشن", "تاریک": "تیره · Obsidian", "اورورا": "Aurora"}.get(self.settings.get("theme", DEFAULT_THEME), DEFAULT_THEME))
        self.overview_scan_interval_value.setText(f"{self.interval_spin.value():,} میلی‌ثانیه")
        if hasattr(self, "overview_status_value"):
            self.overview_status_value.setText(self.current_status_text)
        self._refresh_overview_recent_activity()
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        for glyph, glyph_name, size in getattr(self, "overview_icon_labels", []):
            glyph.setPixmap(icon(glyph_name, color=theme["accent"], size=size).pixmap(size, size))
        for glyph, glyph_name, size in getattr(self, "profile_icon_labels", []):
            glyph.setPixmap(icon(glyph_name, color=theme["accent"], size=size).pixmap(size, size))
        if hasattr(self, "engine_overview_glyph"):
            self.engine_overview_glyph.setPixmap(icon("languages", color=theme["accent"], size=21).pixmap(21, 21))
        for button in self.findChildren(QPushButton):
            glyph_name = button.property("iconName")
            if glyph_name:
                button.setIcon(icon(str(glyph_name), color=theme["accent"], size=17))

    def _refresh_overview_recent_activity(self, *_args) -> None:
        """Show a small, privacy-local preview of the three most recent translations."""
        target_layout = getattr(self, "overview_recent_items_layout", None)
        if target_layout is None:
            return
        entries: list[dict[str, Any]] = []
        if self.history_manager is not None:
            try:
                entries = self.history_manager.search_page("", 0, 3)
            except Exception:
                entries = []
        fingerprint = tuple(
            (entry.get("id"), entry.get("timestamp"), entry.get("original"), entry.get("translated"))
            for entry in entries
        )
        if fingerprint == getattr(self, "_overview_recent_fingerprint", None) and target_layout.count():
            return
        self._overview_recent_fingerprint = fingerprint
        while target_layout.count():
            item = target_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not entries:
            empty = QLabel("هنوز ترجمه‌ای ثبت نشده است؛ پس از اولین ترجمه، فعالیت‌های اخیر اینجا نمایش داده می‌شوند.")
            empty.setObjectName("overviewRecentEmpty")
            empty.setWordWrap(True)
            target_layout.addWidget(empty)
            return

        mode_names = {
            "free_online": "آنلاین رایگان", "google": "Google Cloud", "local": "LM Studio",
            "offline": "Marian NMT", "offline_nllb": "NLLB Fast", "offline_nllb_quality": "NLLB Quality",
        }
        for entry in entries:
            card = QFrame()
            card.setObjectName("overviewRecentCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            card_layout.setSpacing(4)
            mode = str(entry.get("mode", ""))
            timestamp = str(entry.get("timestamp", "")).replace("T", " ")[:19]
            meta = QLabel(f"{timestamp}  ·  {mode_names.get(mode, mode or 'ترجمه')}")
            meta.setObjectName("overviewRecentMeta")
            meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            source_full = str(entry.get("original", ""))
            target_full = str(entry.get("translated", ""))
            source = QLabel(source_full if len(source_full) <= 180 else source_full[:177].rstrip() + "…")
            source.setObjectName("overviewRecentSource")
            source.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            source.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
            source.setWordWrap(True)
            source.setToolTip(source_full)
            source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            translated = QLabel(target_full if len(target_full) <= 220 else target_full[:217].rstrip() + "…")
            translated.setObjectName("overviewRecentTranslation")
            translated.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            translated.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
            translated.setWordWrap(True)
            translated.setToolTip(target_full)
            translated.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            card_layout.addWidget(meta)
            card_layout.addWidget(source)
            card_layout.addWidget(translated)
            target_layout.addWidget(card)

    def _update_navigation_icons(self, current_row: int) -> None:
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        names = ("home", "sun", "languages", "database", "settings", "clock", "book-open", "activity")
        for row, name in enumerate(names):
            item = self.nav.item(row)
            if item is not None:
                color = theme["accent"] if row == current_row else theme["muted"]
                item.setIcon(icon(name, color=color, size=18))

    def _update_mode_fields(self, *_args) -> None:
        mode = str(self.mode_combo.currentData() or "local")
        detail_index = self.engine_detail_indices.get(mode, 1)
        if self.engine_stack.currentIndex() > 0:
            self.engine_stack.setCurrentIndex(detail_index)
        self.nllb_common_section.setVisible(
            self.engine_stack.currentIndex() > 0
            and mode in {"offline_nllb", "offline_nllb_quality"}
        )

        mode_messages = {
            "free_online": (
                "بدون کلید API؛ از درگاه‌های عمومی و غیررسمی استفاده می‌شود. ممکن است محدود یا ناپایدار باشند؛ "
                "متن زیرنویس برای ترجمه به اینترنت ارسال می‌شود."
            ),
            "google": (
                "Google Cloud Translation رسمی است و به کلید API و فعال‌سازی سرویس در گوگل کلاد نیاز دارد؛ "
                "ممکن است هزینه داشته باشد."
            ),
            "local": "LM Studio را اجرا کن، مدل دلخواه را بارگذاری کن و سرور محلی را فعال نگه دار.",
            "offline": (
                "Marian NMT یک مترجم ماشینی سبک انگلیسی به فارسی است؛ برای لپ‌تاپ‌های قدیمی گزینه مناسب‌تری است. "
                "مدل یک‌بار دریافت می‌شود و تنظیمات دستورالعمل متنی یا میزان تنوع پاسخ ندارد."
            ),
            "offline_nllb": (
                "NLLB-200 سریع مدل Distilled 600M با CTranslate2 و INT8 است؛ حدود ۶۳۰ مگابایت دانلود دارد "
                "و برای ترجمه پیوسته سبک‌تر از مدل باکیفیت است."
            ),
            "offline_nllb_quality": (
                "NLLB-200 باکیفیت مدل کامل 1.3B با CTranslate2 و INT8 است؛ حدود ۱٫۴ گیگابایت دانلود دارد "
                "و معمولاً کیفیت ترجمه بالاتری دارد، اما حافظه رم بیشتری می‌خواهد و روی پردازنده کندتر است."
            ),
        }
        self.engine_note.setText(mode_messages.get(mode, mode_messages["local"]))
        self._refresh_selected_engine_summary()
        self._refresh_engine_cards()
        self._refresh_overview()

    def _refresh_selected_engine_summary(self) -> None:
        """Refresh the engine summary only on the Overview page.

        The duplicate engine/theme badges were removed from the header because
        the Overview dashboard already displays this information.
        """
        if not hasattr(self, "mode_combo") or not hasattr(self, "active_engine_value"):
            return
        short_names = {
            "free_online": "آنلاین رایگان", "google": "گوگل کلاد", "local": "LM Studio",
            "offline": "Marian NMT", "offline_nllb": "NLLB سریع ۶۰۰ میلیون",
            "offline_nllb_quality": "NLLB باکیفیت ۱٫۳ میلیارد",
        }
        self.active_engine_value.setText(short_names.get(str(self.mode_combo.currentData()), "—"))

    @staticmethod
    def _color_with_alpha(value: str, alpha: int) -> str:
        color = _style_color(value)
        color.setAlpha(max(0, min(255, int(alpha))))
        return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})"

    def _sync_theme_preset_tiles(self, *_args) -> None:
        selected = self.theme_combo.currentData()
        for tile in getattr(self, "theme_preset_buttons", []):
            tile.setChecked(tile.property("themeKey") == selected)

    def _refresh_theme_icons(self) -> None:
        """Re-tint every registered settings icon when the palette changes."""
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        for button in self.findChildren(QPushButton):
            glyph_name = button.property("themeIconName") or button.property("iconName")
            if not glyph_name:
                continue
            tone = str(button.property("themeIconTone") or "accent")
            if tone == "selected":
                color = theme["accent"] if button.isChecked() else theme["muted"]
            elif tone == "muted":
                color = theme["muted"]
            elif tone == "text":
                color = theme["text"]
            elif tone == "warning":
                color = theme["warning"]
            elif tone == "danger":
                color = theme["danger"]
            else:
                color = theme["accent"]
            size = int(button.property("themeIconSize") or 17)
            button.setIcon(icon(str(glyph_name), color=color, size=size))

    def _select_theme_preset(self, theme_key: str) -> None:
        index = self.theme_combo.findData(theme_key)
        if index >= 0 and self.theme_combo.currentIndex() != index:
            # currentIndexChanged owns the one live-preview pass.
            self.theme_combo.setCurrentIndex(index)
        else:
            self._theme_preview_changed()
        self._sync_theme_preset_tiles()
        self._refresh_theme_icons()

    def _select_toolbar_orientation(self, orientation: str) -> None:
        index = self.orientation_combo.findData(orientation)
        if index >= 0:
            self.orientation_combo.setCurrentIndex(index)
        for button in getattr(self, "orientation_buttons", []):
            button.setChecked(button.text() == ("افقی" if orientation == "horizontal" else "عمودی"))

    def _select_caption_style(self, style: str) -> None:
        index = self.caption_style_combo.findData(style)
        if index >= 0:
            self.caption_style_combo.setCurrentIndex(index)
        self._sync_caption_style_buttons()
        self._update_caption_preview()

    def _sync_caption_style_buttons(self, *_args) -> None:
        selected = self.caption_style_combo.currentData()
        for button in getattr(self, "caption_style_buttons", []):
            button.setChecked(button.property("captionStyle") == selected)

    def _update_caption_preview(self, *_args) -> None:
        """Render the same caption presets and live controls used by the game overlay."""
        if not hasattr(self, "caption_preview_bubble"):
            return
        style = str(self.caption_style_combo.currentData() or "glass")
        theme = THEMES.get(self.theme_combo.currentData(), THEMES[DEFAULT_THEME])
        opacity = max(35, min(100, int(self.caption_opacity_slider.value())))
        radius = max(0, min(20, int(self.radius_spin.value())))
        font_size = max(10, min(30, int(self.font_spin.value())))
        bubble_layout = self.caption_preview_bubble.layout()

        if style == "classic":
            background = "#000000"
            border = "#000000"
            border_width = 1
            text_color = "#FFFFFF"
            muted_color = "#D8D8D8"
            panel_radius = min(radius, 4)
            horizontal, vertical = 20, 12
            alpha_note = "سبک کلاسیک همیشه پس‌زمینه کاملاً مشکی و مات دارد."
        elif style == "cinematic":
            alpha = round(255 * opacity / 100)
            background = (
                f"qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                f"stop:0 {self._color_with_alpha('#171923', alpha)}, "
                f"stop:1 {self._color_with_alpha('#070A11', alpha)})"
            )
            border = self._color_with_alpha("#C9A96E", 220)
            border_width = 1
            text_color = "#FFF8EA"
            muted_color = "#D8CDB8"
            panel_radius = min(radius, 6)
            horizontal, vertical = 22, 10
            alpha_note = f"شفافیت {opacity}٪ · قاب سینمایی با حاشیه طلایی"
        elif style == "minimal":
            background = "transparent"
            border = "transparent"
            border_width = 0
            text_color = "#FFFFFF"
            muted_color = "#E6EAF1"
            panel_radius = 0
            horizontal, vertical = 12, 4
            alpha_note = "حالت مینیمال بدون پنل و حاشیه نمایش داده می‌شود."
        else:
            alpha = round(242 * opacity / 100)
            background = (
                f"qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                f"stop:0 {self._color_with_alpha('#26364F', alpha)}, "
                f"stop:1 {self._color_with_alpha('#111927', alpha)})"
            )
            border = self._color_with_alpha(theme["accent"], 205)
            border_width = 1
            text_color = "#F8FAFF"
            muted_color = "#C5D0E0"
            panel_radius = radius
            horizontal, vertical = 18, 14
            alpha_note = f"شفافیت {opacity}٪ · شیشه تیره با برجستگی رنگ پوسته"

        self.caption_preview_bubble.setProperty("captionStyle", style)
        self.caption_preview_bubble.setStyleSheet(
            "QFrame#captionPreviewBubble {"
            f"background: {background}; border: {border_width}px solid {border}; "
            f"border-radius: {panel_radius}px; }}"
        )
        if bubble_layout is not None:
            bubble_layout.setContentsMargins(horizontal, vertical, horizontal, vertical)
            bubble_layout.setSpacing(5)

        english = getattr(self, "caption_preview_source", None)
        persian = getattr(self, "caption_preview_persian", None)
        if english is not None:
            english.setStyleSheet(
                f"color: {muted_color}; background: transparent; border: 0; "
                f"font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 600;"
            )
            english.setWordWrap(True)
        if persian is not None:
            persian.setStyleSheet(
                f"color: {text_color}; background: transparent; border: 0; "
                f"font-size: {font_size}pt; font-weight: {'500' if style == 'minimal' else '800'};"
            )
            persian.setWordWrap(True)
            persian.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            persian.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            shadow = persian.graphicsEffect()
            if isinstance(shadow, QGraphicsDropShadowEffect):
                shadow.setBlurRadius(1.2)
                shadow.setOffset(0.8, 1.2)
                shadow.setColor(QColor(0, 0, 0, 190 if style != "classic" else 0))

        if hasattr(self, "caption_preview_hint"):
            self.caption_preview_hint.setText(alpha_note)
        if hasattr(self, "caption_preview_mode"):
            replacement = self.replace_text_overlay_check.isChecked()
            study_mode = self.keep_last_translation_check.isChecked()
            self.caption_preview_mode.setText(
                ("جایگزینی متن اصلی" if replacement else "نمایش ترجمه جداگانه")
                + (" · حالت مطالعه فعال" if study_mode else " · نمایش پیوسته")
            )
            self.caption_preview_source.setVisible(not replacement)
        self.caption_preview_bubble.style().unpolish(self.caption_preview_bubble)
        self.caption_preview_bubble.style().polish(self.caption_preview_bubble)
        self.caption_preview_bubble.updateGeometry()
        self.caption_preview_bubble.update()

    def _update_toolbar_glass_preview(self, *_args) -> None:
        """Update the floating-toolbar sample as the clear-to-tinted slider moves."""
        surface = getattr(self, "toolbar_preview_surface", None)
        if surface is None:
            return
        theme = THEMES.get(self.theme_combo.currentData(), THEMES[DEFAULT_THEME])
        base = _style_color(theme["toolbar"])
        opacity = max(35, min(100, int(self.opacity_slider.value())))
        # Match the real toolbar material: always visible, softly translucent.
        alpha = round(208 + (opacity - 35) * (37 / 65))
        border_alpha = min(225, round(125 + opacity * 0.9))
        radius = max(3, min(10, int(self.toolbar_radius_spin.value())))
        surface.setStyleSheet(
            "QFrame#toolbarGlassPreviewSurface {"
            f"background: rgba({base.red()}, {base.green()}, {base.blue()}, {alpha}); "
            f"border: 1px solid {self._color_with_alpha(theme['focus'], border_alpha)}; "
            f"border-radius: {radius}px; }}"
        )
        for tool, glyph in getattr(self, "toolbar_preview_items", []):
            tool.setIcon(icon(glyph, color=theme["text"], size=16))
            tool.setStyleSheet(
                f"QToolButton#toolbarGlassPreviewItem {{ color: {theme['text']}; "
                "background: transparent; border: 0; padding: 5px 4px; "
                f"font-size: {TYPOGRAPHY['caption']}pt; font-weight: 750; }}"
            )
        if hasattr(self, "toolbar_preview_tag"):
            self.toolbar_preview_tag.setText(f"شفافیت {opacity}٪")
        surface.update()

    def _theme_preview_changed(self, *_args) -> None:
        theme_name = str(self.theme_combo.currentData() or DEFAULT_THEME)
        if theme_name not in THEMES:
            theme_name = DEFAULT_THEME
        self.settings["theme"] = theme_name
        self._apply_theme_style()
        self._update_toolbar_glass_preview()
        self._update_caption_preview()
        self.theme_preview_requested.emit(theme_name)

    def _apply_theme_style(self, *_args) -> None:
        theme_name = self.settings.get("theme", DEFAULT_THEME)
        theme = THEMES.get(theme_name, THEMES[DEFAULT_THEME])
        glass_alpha = (
            SIGNATURE_SURFACES["glass_alpha_light"] if theme_name == "روشن" else
            SIGNATURE_SURFACES["glass_alpha_aurora"] if theme_name == "اورورا" else
            SIGNATURE_SURFACES["glass_alpha_dark"]
        )
        panel_glass = _qss_rgba(theme["panel"], glass_alpha)
        elevated_glass = _qss_rgba(theme["panel"], min(250, glass_alpha + 10))
        sidebar_glass = _qss_rgba(theme["panel"], max(205, glass_alpha - 10))
        canvas_glass = _qss_rgba(theme["background"], 244 if theme_name == "روشن" else 232)
        input_glass = _qss_rgba(theme["input"], min(245, glass_alpha + 12))
        accent_wash = _qss_rgba(theme["accent"], 24 if theme_name != "روشن" else 15)
        edge_highlight = _qss_rgba(theme["text"], 24 if theme_name != "روشن" else 42)
        if hasattr(self, "_aurora_backdrop"):
            self._aurora_backdrop.set_theme(theme_name, theme)
            self._aurora_backdrop.set_motion_enabled(
                theme_name == "اورورا" and self.isVisible()
            )
        if hasattr(self, "nav"):
            self.nav.set_accent(QColor(theme["accent"]))
        self.setStyleSheet(shared_widget_stylesheet(theme) + f"""
            QDialog#settingsDialog {{ background: {theme['background']}; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; background: transparent; }}
            QLabel#secondaryInfo {{ color: {theme['muted']}; font-weight: 400; padding: 2px 0; }}
            QFrame#settingsHeader {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {elevated_glass}, stop:0.68 {panel_glass}, stop:1 {accent_wash});
                border: 1px solid {theme['border']}; border-top: 1px solid {edge_highlight};
                border-radius: {RADIUS['window']}px;
            }}
            QLabel#settingsBrandMark {{
                background: transparent; color: {theme['on_accent']};
                border: 0; border-radius: 0; padding: 0;
            }}
            QLabel#settingsEyebrow {{ color: {theme['accent']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; letter-spacing: 1.4px; }}
            QLabel#settingsTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['page_title']}pt; font-weight: 800; padding-top: 1px; }}
            QFrame#settingsNavPanel {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {elevated_glass}, stop:1 {sidebar_glass});
                border: 1px solid {theme['border']}; border-top: 1px solid {edge_highlight};
                border-radius: {RADIUS['panel']}px;
            }}
            QPushButton#appearanceThemeTile {{ background: {theme['panel']}; color: {theme['text']};
                border: 1px solid {theme['border']}; border-radius: 11px; padding: 5px 8px;
                min-height: 38px; text-align: center; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 850; }}
            QPushButton#appearanceThemeTile:hover {{ border-color: {theme['focus']}; background: {theme['accent_soft']}; }}
            QPushButton#appearanceThemeTile:checked {{ border: 2px solid {theme['accent']};
                background: {theme['accent_soft']}; color: {theme['accent']}; }}
            QPushButton#appearanceSegmentButton, QPushButton#captionStyleButton {{
                background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 10px; padding: 6px 8px; min-height: 30px; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 800;
            }}
            QPushButton#appearanceSegmentButton:hover, QPushButton#captionStyleButton:hover {{
                background: {theme['accent_soft']}; border-color: {theme['focus']}; color: {theme['accent']};
            }}
            QPushButton#appearanceSegmentButton:checked, QPushButton#captionStyleButton:checked {{
                background: {theme['accent_soft']}; color: {theme['accent']}; border: 2px solid {theme['accent']};
            }}
            QFrame#ocrProfileCard {{ background: {panel_glass}; border: 1px solid {theme['border']}; border-radius: 13px; }}
            QFrame#ocrProfileCard:hover {{ border-color: {theme['focus']}; }}
            QFrame#ocrProfileCard[active="true"] {{ background: {theme['accent_soft']}; border: 2px solid {theme['accent']}; }}
            QLabel#ocrProfileTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['body']}pt; font-weight: 850; }}
            QLabel#ocrProfileDescription {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QLabel#ocrProfileBadge {{ background: {theme['separator']}; color: {theme['muted']}; border: 1px solid {theme['border']}; border-radius: 8px; padding: 4px 7px; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; }}
            QLabel#ocrProfileStats {{ color: {theme['accent']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; }}
            QPushButton#ocrProfileAction {{ background: {theme['input']}; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 9px; padding: 6px 9px; min-height: 25px; font-weight: 800; }}
            QPushButton#ocrProfileAction:hover {{ background: {theme['accent']}; color: {theme['on_accent']}; border-color: {theme['accent']}; }}
            QGroupBox#captionControlsGroup {{ background: {theme['input']}; border: 1px solid {theme['border']}; border-radius: 12px; margin-top: 8px; padding-top: 5px; }}
            QLabel#captionStyleHeading {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 850; }}
            QLabel#settingsNavCaption {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 850; padding: 4px 8px 7px 8px; }}
            QListWidget#settingsNavigation {{ background: transparent; color: {theme['text']}; border: 0; padding: 3px; outline: 0; }}
            QListWidget#settingsNavigation:focus {{ border: 1px solid {theme['focus']}; border-radius: 12px; }}
            QListWidget#settingsNavigation QScrollBar:vertical {{ background: {theme['input']}; width: 8px; margin: 3px 1px; border-radius: 4px; }}
            QListWidget#settingsNavigation QScrollBar::handle:vertical {{ background: {theme['border']}; border: 1px solid {theme['separator']}; border-radius: 4px; min-height: 26px; margin: 1px; }}
            QListWidget#settingsNavigation QScrollBar::handle:vertical:hover {{ background: {theme['accent']}; border-color: {theme['accent']}; }}
            QListWidget#settingsNavigation QScrollBar::add-line:vertical, QListWidget#settingsNavigation QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
            QListWidget#settingsNavigation QScrollBar::add-page:vertical, QListWidget#settingsNavigation QScrollBar::sub-page:vertical {{ background: transparent; }}
            QListWidget#settingsNavigation::item {{ color: {theme['muted']}; background: transparent;
                border: 1px solid transparent; border-radius: 13px; padding: 11px 12px; margin: 3px 1px; min-height: 25px; }}
            QListWidget#settingsNavigation::item:hover {{ background: {accent_wash}; color: {theme['text']};
                border: 1px solid {theme['border']}; }}
            QListWidget#settingsNavigation::item:selected {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {accent_wash}, stop:1 {panel_glass});
                color: {theme['accent']}; border: 1px solid {theme['focus']}; font-weight: 900;
            }}
            QListWidget#settingsNavigation::item:disabled {{ color: {theme['muted']}; background: transparent; }}
            QPushButton {{ text-align: right; min-height: {CONTROL['button_min_height']}px; }}
            QPushButton[controlCenterPersianText="false"] {{ text-align: left; }}
            QPushButton:pressed {{ background: {theme['accent_pressed']}; color: {theme['on_accent']}; border-color: {theme['accent_pressed']}; }}
            QPushButton:disabled {{ color: {theme['muted']}; background: {theme['input']}; border-color: {theme['separator']}; }}
            QPushButton:focus {{ border: 1px solid {theme['focus']}; }}
            QWidget#opacityControl {{ background: transparent; }}
            QLabel#opacityValueBadge {{ background: {theme['accent_soft']}; color: {theme['accent']};
                border: 1px solid {theme['border']}; border-radius: 9px; padding: 3px 8px; font-weight: 850; }}
            QStackedWidget#settingsPageStack {{ background: transparent; border: 0; }}
            QScrollArea#settingsScrollArea {{ background: transparent; border: 0; }}
            QScrollArea#settingsScrollArea QWidget#qt_scrollarea_viewport {{
                background: transparent; border: 0;
            }}
            QWidget#settingsPage {{ background: {canvas_glass}; color: {theme['text']}; }}
            QWidget {{ outline: 0; }}
            QFrame#settingsPageHeader {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {elevated_glass}, stop:1 {panel_glass});
                border: 1px solid {theme['border']}; border-top: 1px solid {edge_highlight};
                border-right: 3px solid {theme['accent']}; border-radius: {RADIUS['card']}px;
            }}
            QLabel#settingsPageTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['page_title']}pt; font-weight: 900; }}
            QLabel#settingsPageDescription {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; padding: 1px 0; }}
            QGroupBox {{ color: {theme['text']};
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {elevated_glass}, stop:1 {panel_glass});
                border: 1px solid {theme['border']}; border-top: 1px solid {edge_highlight};
                border-radius: {RADIUS['card']}px; margin-top: 15px; padding: 20px 15px 14px 15px; font-weight: 800; }}
            QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top right; right: 17px;
                padding: 0 9px; background: {canvas_glass}; }}
            QLineEdit, QComboBox, QSpinBox, QAbstractSpinBox, QPlainTextEdit {{ background: {theme['input']};
                color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px;
                padding: 10px 13px; min-height: 26px; selection-background-color: {theme['accent']};
                selection-color: {theme['on_accent']}; }}
            QPlainTextEdit {{ padding: 11px 13px; }}
            QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QAbstractSpinBox:hover, QPlainTextEdit:hover {{ border-color: {theme['focus']}; }}
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus {{
                border: 1px solid {theme['accent']}; background: {theme['panel']}; }}
            QComboBox::drop-down {{ border: 0; width: 32px; border-top-right-radius: 11px; border-bottom-right-radius: 11px; }}
            QComboBox::drop-down:hover {{ background: {theme['accent_soft']}; }}
            QComboBox#engineModeCombo {{ background: {theme['accent_soft']}; color: {theme['accent']};
                border: 1.5px solid {theme['accent']}; font-weight: 850; padding: 10px 14px; }}
            QComboBox#engineModeCombo:hover {{ background: {theme['panel']}; border: 2px solid {theme['focus']}; }}
            QComboBox#engineModeCombo:focus {{ background: {theme['panel']}; border: 2px solid {theme['accent']}; }}
            QComboBox QAbstractItemView::item {{ min-height: 34px; padding: 8px 11px; border-radius: 8px;
                color: {theme['text']}; background: transparent; text-align: right; }}
            QComboBox QAbstractItemView::item:hover {{ background: {theme['accent_soft']};
                color: {theme['accent']}; border: 1px solid {theme['focus']}; font-weight: 800; }}
            QComboBox QAbstractItemView::item:selected {{ background: {theme['accent']};
                color: {theme['on_accent']}; font-weight: 850; }}
            QSpinBox::up-button, QSpinBox::down-button {{ width: 22px; background: transparent; border: 0; }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {theme['accent_soft']}; }}
            QComboBox QAbstractItemView {{ background: {theme['panel']}; color: {theme['text']};
                border: 1px solid {theme['border']}; border-radius: 8px; selection-background-color: {theme['accent']};
                selection-color: {theme['on_accent']}; outline: 0; padding: 5px; }}
            QCheckBox {{ color: {theme['text']}; spacing: 12px; padding: 5px 1px; }}
            QCheckBox:hover {{ color: {theme['accent']}; }}
            QCheckBox:disabled {{ color: {theme['muted']}; }}
            QCheckBox:focus {{ color: {theme['accent']}; }}
            QRadioButton {{ color: {theme['text']}; spacing: 10px; padding: 4px 1px; }}
            QRadioButton::indicator {{ width: 19px; height: 19px; border-radius: 10px;
                border: 1px solid {theme['border']}; background: {theme['input']}; }}
            QRadioButton::indicator:hover {{ border-color: {theme['accent']}; }}
            QRadioButton::indicator:checked {{ border: 5px solid {theme['accent']}; background: {theme['panel']}; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 12px; padding: 10px 17px; min-height: 25px; font-weight: 750; }}
            QPushButton:hover {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; color: {theme['accent']}; }}
            QPushButton:pressed {{ background: {theme['accent_soft']}; border-color: {theme['accent']}; }}
            QPushButton:focus {{ border: 1px solid {theme['focus']}; }}
            QPushButton:disabled {{ color: {theme['muted']}; background: {theme['separator']}; border-color: {theme['border']}; }}
            QPushButton#primaryActionButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme['accent']}, stop:1 {theme['accent_hover']});
                color: {theme['on_accent']}; border: 1px solid {theme['accent']}; font-weight: 850; padding-left: 22px; padding-right: 22px;
            }}
            QPushButton#primaryActionButton:hover {{ background: {theme['accent_hover']}; border-color: {theme['accent_hover']}; color: {theme['on_accent']}; }}
            QPushButton#primaryActionButton:pressed {{ background: {theme['accent_pressed']}; border-color: {theme['accent_pressed']}; color: {theme['on_accent']}; }}
            QFrame#overviewHero {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 {elevated_glass}, stop:0.42 {accent_wash}, stop:1 {panel_glass});
                border: 1px solid {theme['border']}; border-top: 1px solid {edge_highlight}; border-radius: {RADIUS['window']}px; }}
            QFrame#overviewStatusPanel {{ background: {panel_glass}; border: 1px solid {theme['border']};
                border-right: 3px solid {theme['accent']}; border-radius: {RADIUS['card']}px; }}
            QLabel#overviewStatusCaption {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 750; }}
            QLabel#overviewStatusValue {{ color: {theme['text']}; font-size: {TYPOGRAPHY['body']}pt; font-weight: 850; }}
            QFrame#librarySummaryPanel {{ background: {panel_glass}; border: 1px solid {theme['border']}; border-radius: 14px; }}
            QLabel#librarySummaryCaption {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 750; }}
            QLabel#librarySummaryValue {{ color: {theme['accent']}; font-size: 13pt; font-weight: 900; }}
            QFrame#libraryActionCard {{ background: {panel_glass}; border: 1px solid {theme['border']}; border-radius: 15px; }}
            QFrame#libraryActionCard:hover {{ border-color: {theme['focus']}; }}
            QFrame#libraryPrivacyCard {{ background: {theme['accent_soft']}; border: 1px solid {theme['border']}; border-right: 3px solid {theme['accent']}; border-radius: 14px; }}
            QLabel#libraryActionTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['section_title']}pt; font-weight: 850; }}
            QLabel#libraryActionDescription, QLabel#libraryPrivacyNote {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; }}
            QLabel#libraryPrivacyNote {{ padding: 2px 0; }}
            QPushButton#libraryActionButton {{ background: {theme['input']}; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 7px 11px; min-height: 23px; font-weight: 800; }}
            QPushButton#libraryActionButton:hover {{ background: {theme['accent']}; color: {theme['on_accent']}; border-color: {theme['accent']}; }}
            QLabel#glassSliderEndpoint {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; padding: 0 2px; }}
            QLabel#overviewEyebrow {{ color: {theme['accent']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 850; letter-spacing: 1.2px; }}
            QLabel#overviewHeroTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['hero']}pt; font-weight: 900; }}
            QLabel#overviewHeroSubtitle {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; }}
            QFrame#overviewMetricCard {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 {elevated_glass}, stop:1 {panel_glass}); border: 1px solid {theme['border']};
                border-top: 1px solid {edge_highlight}; border-radius: {RADIUS['panel']}px; }}
            QLabel#overviewMetricTitle {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 750; }}
            QLabel#overviewMetricValue {{ color: {theme['text']}; font-size: {TYPOGRAPHY['body']}pt; font-weight: 900; }}
            QLabel#overviewMetricHint {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QFrame#overviewQuickPanel, QFrame#overviewRecentPanel, QFrame#engineTestPanel {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {elevated_glass}, stop:1 {panel_glass});
                border: 1px solid {theme['border']}; border-top: 1px solid {edge_highlight};
                border-radius: {RADIUS['panel']}px;
            }}
            QFrame#overviewRecentCard {{ background: {theme['input']}; border: 1px solid {theme['border']}; border-radius: 11px; }}
            QLabel#overviewRecentMeta {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 750; }}
            QLabel#overviewRecentSource {{ color: {theme['text']}; font-size: {TYPOGRAPHY['caption']}pt; }}
            QLabel#overviewRecentTranslation {{ color: {theme['accent']}; font-size: {TYPOGRAPHY['body']}pt; font-weight: 750; }}
            QLabel#overviewRecentEmpty {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; padding: 8px 3px; }}
            QPushButton#overviewRecentHistoryButton {{ background: transparent; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 9px; padding: 6px 10px; min-height: 20px; font-size: {TYPOGRAPHY['caption']}pt; }}
            QPushButton#overviewRecentHistoryButton:hover {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; }}
            QLabel#overviewSectionTitle {{ color: {theme['text']}; font-weight: 850; font-size: {TYPOGRAPHY['body']}pt; }}
            QPushButton#overviewQuickAction {{ text-align: right; background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 10px 12px; min-height: 24px; }}
            QPushButton#overviewQuickAction:hover {{ background: {theme['accent_soft']}; color: {theme['accent']}; border-color: {theme['focus']}; }}
            QPushButton#overviewShortcutAction {{ text-align: center; background: {theme['input']}; color: {theme['text']};
                border: 1px solid {theme['border']}; border-radius: 10px; padding: 6px 8px; min-height: 26px; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 850; }}
            QPushButton#overviewShortcutAction:hover {{ background: {theme['accent_soft']}; color: {theme['accent']}; border-color: {theme['focus']}; }}
            QFrame#activeEnginePanel {{ background: {theme['accent_soft']}; border: 1px solid {theme['focus']}; border-radius: 14px; }}
            QLabel#activeEngineTitle {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 750; }}
            QLabel#activeEngineValue {{ color: {theme['accent']}; font-size: {TYPOGRAPHY['body']}pt; font-weight: 900; }}
            QFrame#engineCard {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 {elevated_glass}, stop:1 {panel_glass}); border: 1px solid {theme['border']};
                border-top: 1px solid {edge_highlight}; border-radius: 17px; }}
            QFrame#engineCard:hover {{ border: 1px solid {theme['focus']}; border-top: 1px solid {edge_highlight}; }}
            QFrame#engineCard[active="true"] {{ background: {theme['accent_soft']}; border: 2px solid {theme['accent']}; }}
            QLabel#engineCardBadge {{ background: {theme['separator']}; color: {theme['muted']}; border: 1px solid {theme['border']}; border-radius: 8px; padding: 4px 8px; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; }}
            QLabel#engineCardTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['section_title']}pt; font-weight: 900; }}
            QLabel#engineCardDescription {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QPushButton#engineCardAction {{ background: {theme['input']}; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 9px; padding: 7px 10px; min-height: 22px; font-weight: 850; }}
            QPushButton#engineCardAction:hover {{ background: {theme['accent']}; color: {theme['on_accent']}; border-color: {theme['accent']}; }}
            QPushButton#secondaryActionButton {{ background: transparent; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 8px 12px; min-height: 21px; }}
            QPushButton#secondaryActionButton:hover {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; }}
            QLabel#engineDescriptionCard {{ background: {theme['accent_soft']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-right: 3px solid {theme['accent']}; border-radius: 11px; padding: 11px 13px; }}
            QStackedWidget#engineSettingsStack {{ background: transparent; border: 0; }}
            QFrame#settingsFooter {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 14px; }}
            QLabel#settingsFooterNote {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; }}
            QFrame#toolbarGlassPreviewCard {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 13px; }}
            QLabel#toolbarGlassPreviewTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 850; }}
            QLabel#toolbarGlassPreviewTag {{ color: {theme['accent']}; background: {theme['accent_soft']}; border: 1px solid {theme['border']}; border-radius: 8px; padding: 3px 8px; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; }}
            QFrame#toolbarGlassPreviewStage {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #202A39, stop:0.5 #38485A, stop:1 #141B27); border: 1px solid {theme['border']}; border-radius: 10px; min-height: 65px; }}
            QFrame#toolbarGlassPreviewSurface {{ background: {theme['toolbar']}; border: 1px solid {theme['focus']}; border-radius: 8px; }}
            QToolButton#toolbarGlassPreviewItem {{ color: {theme['text']}; background: transparent; border: 0; padding: 5px 4px; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 750; }}
            QFrame#captionPreviewCard {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 15px; }}
            QLabel#captionPreviewTitle {{ font-weight: 800; font-size: {TYPOGRAPHY['body']}pt; }}
            QLabel#captionPreviewTag {{ color: {theme['accent']}; font-weight: 850; font-size: {TYPOGRAPHY['minimum_metadata']}pt; letter-spacing: 1px; }}
            QLabel#captionPreviewMode {{ color: {theme['accent']}; background: {theme['accent_soft']};
                border: 1px solid {theme['border']}; border-radius: 8px; padding: 4px 8px;
                font-weight: 750; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QFrame#captionPreviewStage {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 #151D2B, stop:0.55 #202A39, stop:1 #0B111B);
                border: 1px solid {theme['border']}; border-radius: 12px; min-height: 142px; }}
            QFrame#captionPreviewBubble {{ background: {theme['toolbar']}; border: 1px solid {theme['focus']}; border-radius: 15px; }}
            QFrame#captionPreviewBubble[captionStyle="cinematic"] {{ background: #080B12; border: 1px solid #34435A; border-radius: 8px; }}
            QFrame#captionPreviewBubble[captionStyle="minimal"] {{ background: transparent; border: 0; border-radius: 0; }}
            QFrame#captionPreviewBubble[captionStyle="classic"] {{ background: #000000; border: 1px solid #000000; border-radius: 4px; }}
            QLabel#captionPreviewEnglish {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; padding: 2px 3px; }}
            QLabel#captionPreviewPersian {{ color: {theme['text']}; font-size: {TYPOGRAPHY['section_title']}pt; font-weight: 800; }}
            QFrame#captionPreviewBubble[captionStyle="cinematic"] QLabel {{ color: #FFFFFF; }}
            QFrame#captionPreviewBubble[captionStyle="classic"] QLabel {{ color: #FFFFFF; }}
            QScrollBar:vertical {{ background: {theme['input']}; width: 10px; margin: 4px 1px; border-radius: 5px; }}
            QScrollBar::handle:vertical {{ background: {theme['border']}; border: 1px solid {theme['separator']};
                border-radius: 5px; min-height: 34px; margin: 1px; }}
            QScrollBar::handle:vertical:hover {{ background: {theme['accent']}; border-color: {theme['accent']}; }}
            QScrollBar::handle:vertical:pressed {{ background: {theme['accent_pressed']}; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: {theme['input']}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
            QSlider {{ min-height: 28px; background: transparent; }}
            QSlider::groove:horizontal {{ height: {CONTROL['slider_track']}px; background: {theme['separator']}; border: 1px solid {theme['border']}; border-radius: 4px; }}
            QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme['accent']}, stop:1 {theme['accent_hover']}); border-radius: 4px; }}
            QSlider::handle:horizontal {{ background: {theme['panel']}; width: {CONTROL['slider_thumb']}px; height: {CONTROL['slider_thumb']}px;
                margin: -6px 0; border: 2px solid {theme['accent']}; border-radius: 8px; }}
            QSlider::handle:horizontal:hover {{ background: {theme['accent_soft']}; border-color: {theme['accent_hover']}; }}
            QSlider::handle:horizontal:pressed {{ background: {theme['accent']}; border-color: {theme['accent_pressed']}; }}
            QProgressBar {{ background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 9px; text-align: center; min-height: 16px; padding: 1px; font-weight: 750; }}
            QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme['accent']}, stop:1 {theme['accent_hover']}); border-radius: 7px; }}
            QScrollBar:horizontal {{ background: {theme['input']}; height: 10px; margin: 1px 4px; border-radius: 5px; }}
            QScrollBar::handle:horizontal {{ background: {theme['border']}; border: 1px solid {theme['separator']};
                border-radius: 5px; min-width: 34px; margin: 1px; }}
            QScrollBar::handle:horizontal:hover {{ background: {theme['accent']}; border-color: {theme['accent']}; }}
            QScrollBar::handle:horizontal:pressed {{ background: {theme['accent_pressed']}; }}
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: {theme['input']}; }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: transparent; }}
            QDialog#settingsDialog[compactDensity="true"] QFrame#settingsHeader {{ border-radius: 13px; }}
            QDialog#settingsDialog[compactDensity="true"] QLineEdit,
            QDialog#settingsDialog[compactDensity="true"] QComboBox,
            QDialog#settingsDialog[compactDensity="true"] QSpinBox,
            QDialog#settingsDialog[compactDensity="true"] QAbstractSpinBox {{
                padding: 5px 8px; min-height: 19px; border-radius: 9px; font-size: {TYPOGRAPHY['caption']}pt;
            }}
            QDialog#settingsDialog[compactDensity="true"] QGroupBox {{
                margin-top: 12px; padding: 14px 10px 10px 10px; border-radius: 12px;
            }}
            QDialog#settingsDialog[denseDensity="true"] QLineEdit,
            QDialog#settingsDialog[denseDensity="true"] QComboBox,
            QDialog#settingsDialog[denseDensity="true"] QSpinBox,
            QDialog#settingsDialog[denseDensity="true"] QAbstractSpinBox {{
                padding: 3px 6px; min-height: 16px; border-radius: 8px; font-size: {TYPOGRAPHY['minimum_metadata']}pt;
            }}
            QDialog#settingsDialog[denseDensity="true"] QGroupBox {{
                margin-top: 10px; padding: 10px 8px 8px 8px; border-radius: 10px;
            }}
            QDialog#settingsDialog[denseDensity="true"] QPushButton {{ padding: 4px 6px; min-height: 17px; }}
            QDialog#settingsDialog[denseDensity="true"] QSlider {{ min-height: 21px; }}
            QDialog#settingsDialog[denseDensity="true"] QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; }}
            QDialog#settingsDialog[compactDensity="true"] QPushButton#appearanceThemeTile {{ min-height: 27px; padding: 2px 3px; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QDialog#settingsDialog[compactDensity="true"] QPushButton#captionStyleButton {{ min-height: 27px; padding: 2px 3px; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QDialog#settingsDialog[compactDensity="true"] QFrame#ocrProfileCard {{ border-radius: 10px; }}
            QDialog#settingsDialog[compactDensity="true"] QListWidget#settingsNavigation::item {{ padding: 8px 7px; margin: 2px 0; min-height: 19px; }}
            QToolTip {{ background: {theme['text']}; color: {theme['background']}; border: 1px solid {theme['text']};
                padding: 8px 11px; border-radius: 8px; }}
            QLabel#connectionTestStatus {{ color: {theme['muted']}; padding: 8px 3px; }}
        """)
        # Keep the native Qt palette in lockstep with the custom stylesheet.
        # This covers popup views and platform-painted subcontrols in all themes.
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(theme["background"]))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(theme["text"]))
        palette.setColor(QPalette.ColorRole.Base, QColor(theme["input"]))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(theme["background"]))
        palette.setColor(QPalette.ColorRole.Text, QColor(theme["text"]))
        palette.setColor(QPalette.ColorRole.Button, QColor(theme["panel"]))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(theme["text"]))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(theme["accent"]))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(theme["on_accent"]))
        palette.setColor(QPalette.ColorRole.Mid, QColor(theme["border"]))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme["muted"]))
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(theme["muted"]))
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(theme["muted"]))
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(theme["muted"]))
        self.setPalette(palette)

        if self.isVisible() and hasattr(self, "tabs"):
            self._animate_theme_transition()

        # Qt's scroll-area viewport is a separate child widget. Styling the dialog
        # alone does not reliably recolor it, so update both its stylesheet and
        # palette on every live theme switch (including already-open pages).
        for scroll in self.tabs.findChildren(QScrollArea):
            viewport = scroll.viewport()
            viewport_palette = viewport.palette()
            viewport_color = QColor(theme["background"])
            viewport_color.setAlpha(244 if theme_name == "روشن" else 232)
            viewport_palette.setColor(QPalette.ColorRole.Window, viewport_color)
            viewport.setPalette(viewport_palette)
            viewport.setAutoFillBackground(True)
            page = scroll.widget()
            if page is not None:
                page_palette = page.palette()
                page_color = QColor(theme["background"])
                page_color.setAlpha(244 if theme_name == "روشن" else 232)
                page_palette.setColor(QPalette.ColorRole.Window, page_color)
                page.setPalette(page_palette)
                page.setAutoFillBackground(True)

        # Custom switches are painted rather than using platform-native checkboxes,
        # so they receive the same semantic colors during live theme preview.
        for switch in self.findChildren(QCheckBox):
            switch.apply_theme(theme)

        # Recolor navigation icons together with text so the selected item
        # follows the user's chosen light/dark palette immediately.
        nav_icons = ("home", "sun", "languages", "database", "settings", "clock", "book-open", "activity")
        for row, name in enumerate(nav_icons):
            item = self.nav.item(row)
            if item is not None:
                item.setIcon(icon(name, color=theme["accent"] if row == self.nav.currentRow() else theme["muted"], size=18))
        self._refresh_engine_cards()
        self._refresh_overview()
        self._sync_theme_preset_tiles()
        self._refresh_theme_icons()
        if hasattr(self, "test_status_label"):
            self._apply_connection_test_status_theme()
        self._repolish_widget_tree()
        embedded_settings = self.settings.copy()
        for page in (getattr(self, "history_page", None), getattr(self, "status_page", None)):
            if page is not None:
                page.apply_settings(embedded_settings)
        glossary_page = getattr(self, "glossary_page", None)
        if glossary_page is not None:
            glossary_page.settings = embedded_settings
            glossary_page._apply_theme_style()

    def _animate_theme_transition(self) -> None:
        """Refresh the workspace without opacity layers that can stale on restore.

        Qt graphics opacity effects render widget subtrees through an off-screen
        layer.  On some Windows compositor/driver combinations this layer can
        remain stale after a compact resize or restore until a hover repaint.
        Theme colors are already applied atomically by the stylesheet/palette;
        an explicit refresh is more reliable than cross-fading that layer.
        """
        self._schedule_surface_refresh()

    def _animate_current_page(self, _row: int) -> None:
        """Refresh the selected page while keeping every control directly painted."""
        self._schedule_surface_refresh()

    def _animate_page_cards(self) -> None:
        """Keep card surfaces directly painted to avoid stale opacity caches."""
        self._schedule_surface_refresh()

    def _schedule_surface_refresh(self) -> None:
        """Coalesce layout/paint invalidations triggered by theme or page changes."""
        if getattr(self, "_surface_refresh_pending", False):
            return
        self._surface_refresh_pending = True
        QTimer.singleShot(0, self._refresh_surface_tree)

    def _refresh_surface_tree(self) -> None:
        """Invalidate visible widgets and scroll viewports after size/state changes."""
        self._surface_refresh_pending = False
        if not hasattr(self, "tabs") or self.width() <= 0 or self.height() <= 0:
            return
        current = self.tabs.currentWidget()
        targets: list[QWidget] = [self.tabs, self.nav, self.nav.viewport()]
        if current is not None:
            targets.append(current)
            if isinstance(current, QScrollArea):
                targets.append(current.viewport())
                page = current.widget()
                if page is not None:
                    targets.extend((page, *page.findChildren(QWidget)))
            else:
                targets.extend(current.findChildren(QWidget))
        seen: set[int] = set()
        for widget in targets:
            identity = id(widget)
            if identity in seen or not widget.isVisibleTo(self):
                continue
            seen.add(identity)
            widget.updateGeometry()
            widget.update()
            if isinstance(widget, QScrollArea):
                widget.viewport().update()
        self.nav.viewport().update()
        self.tabs.repaint()

    def changeEvent(self, event) -> None:  # noqa: N802
        """Force a full widget refresh when Windows restores the settings window."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self.isMinimized():
            self._schedule_surface_refresh()
            # A second pass after the native compositor has restored the HWND
            # avoids relying on pointer-hover events to reveal child controls.
            QTimer.singleShot(90, self._schedule_surface_refresh)

    def _repolish_widget_tree(self) -> None:
        """Re-evaluate parent-property QSS selectors for every descendant."""
        widgets = [self, *self.findChildren(QWidget)]
        for widget in widgets:
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
            widget.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        backdrop = getattr(self, "_aurora_backdrop", None)
        if backdrop is not None:
            backdrop.setGeometry(self.rect())
            backdrop.lower()
        self._update_responsive_layout()
        self._schedule_surface_refresh()

    def _update_responsive_layout(self) -> None:
        """Scale density and navigation geometry to the actual dialog size."""
        if not hasattr(self, "nav") or self.width() <= 0:
            return
        width, height = self.width(), self.height()
        compact = width < 900 or height < 640
        dense = width < 760 or height < 555
        self._compact_layout = compact
        self._dense_layout = dense
        density_changed = (
            self.property("compactDensity") != compact
            or self.property("denseDensity") != dense
        )
        self.setProperty("compactDensity", compact)
        self.setProperty("denseDensity", dense)
        if density_changed:
            self._repolish_widget_tree()
            self.updateGeometry()

        nav_width = 126 if dense else (142 if compact else 166)
        self.nav.setFixedWidth(nav_width)
        self.nav.setIconSize(QSize(16, 16) if dense else QSize(18, 18))
        self.nav.setSpacing(2 if dense else 4)
        for index in range(self.nav.count()):
            item = self.nav.item(index)
            if item is not None:
                item.setSizeHint(QSize(0, 35 if dense else (39 if compact else 42)))

        if hasattr(self, "_outer_layout"):
            self._outer_layout.setContentsMargins(
                10 if dense else (12 if compact else 16),
                9 if dense else (11 if compact else 14),
                10 if dense else (12 if compact else 16),
                8 if dense else (10 if compact else 12),
            )
            self._outer_layout.setSpacing(8 if dense else (10 if compact else SPACING["section_gap"]))
        if hasattr(self, "content_row"):
            self.content_row.setSpacing(8 if compact else 12)
        if hasattr(self, "header_layout"):
            margin = 8 if dense else (11 if compact else 18)
            self.header_layout.setContentsMargins(margin, 6 if dense else (8 if compact else 12), margin, 6 if dense else (8 if compact else 12))
            self.header_layout.setSpacing(6 if dense else (10 if compact else 14))
        if hasattr(self, "brand_mark"):
            self.brand_mark.setFixedSize(32 if dense else (38 if compact else 46), 32 if dense else (38 if compact else 46))
        if hasattr(self, "header_eyebrow"):
            self.header_eyebrow.setVisible(not dense)
        if hasattr(self, "header_subtitle"):
            self.header_subtitle.setVisible(not dense)
        if hasattr(self, "nav_caption"):
            self.nav_caption.setVisible(not dense)
        if hasattr(self, "nav_column"):
            self.nav_column.setContentsMargins(6 if dense else 9, 7 if dense else 11, 6 if dense else 9, 6 if dense else 10)
            self.nav_column.setSpacing(4 if dense else (5 if compact else 7))
        if hasattr(self, "footer_layout"):
            self.footer_layout.setContentsMargins(8 if dense else 14, 5 if dense else 8, 8 if dense else 14, 5 if dense else 8)
            self.footer_layout.setSpacing(6 if dense else 12)
        if hasattr(self, "footer_note"):
            self.footer_note.setVisible(not dense)

        control_height = 27 if dense else (30 if compact else 34)
        for control_type in (QSpinBox, QComboBox, QLineEdit):
            for control in self.findChildren(control_type):
                if control.isVisibleTo(self):
                    control.setMinimumHeight(control_height)
        for button in getattr(self, "theme_preset_buttons", []):
            button.setMinimumHeight(29 if dense else (35 if compact else 42))
            button.setIconSize(QSize(13, 13) if dense else (QSize(14, 14) if compact else QSize(16, 16)))
        for button in getattr(self, "caption_style_buttons", []):
            button.setMinimumHeight(28 if dense else (33 if compact else 39))
            button.setIconSize(QSize(12, 12) if dense else (QSize(14, 14) if compact else QSize(16, 16)))
        for button in getattr(self, "orientation_buttons", []):
            button.setMinimumHeight(27 if dense else (31 if compact else 36))
        for card, _badge, summary, action in getattr(self, "profile_cards", {}).values():
            card.setMinimumHeight(64 if dense else (70 if compact else 78))
            card_layout = card.layout()
            if card_layout is not None:
                margin = 7 if dense else (9 if compact else 12)
                card_layout.setContentsMargins(margin, 6 if dense else 8, margin, 6 if dense else 8)
                card_layout.setSpacing(6 if dense else 9)
            for description in card.findChildren(QLabel, "ocrProfileDescription"):
                description.setVisible(not dense)
            action.setText("تنظیم" if dense else "شخصی‌سازی")
            action.setMinimumHeight(26 if dense else 30)
            summary.setMinimumWidth(76 if dense else 90)
        for form in self.findChildren(QFormLayout):
            # The embedded glossary has its own viewport-based breakpoint and
            # must not be overwritten by the control center's outer width.
            if form.objectName() == "glossaryEditorForm":
                continue
            form.setRowWrapPolicy(
                QFormLayout.RowWrapPolicy.WrapLongRows if compact
                else QFormLayout.RowWrapPolicy.DontWrapRows
            )
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
            form.setVerticalSpacing(6 if dense else (8 if compact else 12))
            form.setHorizontalSpacing(8 if compact else 20)
            form.setContentsMargins(
                8 if dense else (11 if compact else 16),
                9 if dense else (12 if compact else 18),
                8 if dense else (11 if compact else 16),
                8 if dense else (10 if compact else 14),
            )

        # Standard workspace pages have fixed large-screen gutters. Reduce them
        # when the dialog is compact so the content itself keeps useful width.
        for scroll in self.tabs.findChildren(QScrollArea):
            page = scroll.widget()
            page_layout = page.layout() if page is not None else None
            if page_layout is not None:
                page_margin_x = 9 if dense else (12 if compact else SPACING["page_x"])
                page_margin_top = 9 if dense else (12 if compact else SPACING["page_y"])
                page_layout.setContentsMargins(page_margin_x, page_margin_top, page_margin_x, 8 if compact else 12)
                page_layout.setSpacing(8 if dense else (11 if compact else SPACING["section_gap"]))
            header = page.findChild(QFrame, "settingsPageHeader") if page is not None else None
            header_layout = header.layout() if header is not None else None
            if header_layout is not None:
                inner = 8 if dense else (10 if compact else 14)
                header_layout.setContentsMargins(inner, 7 if compact else 11, inner, 7 if compact else 11)
                header_layout.setSpacing(3 if compact else 4)

        grid = getattr(self, "engine_cards_grid", None)
        if grid is not None and hasattr(self, "engine_cards"):
            columns = 1 if width < LAYOUT["single_column_width"] else 2
            if columns != getattr(self, "_engine_grid_columns", None):
                while grid.count():
                    grid.takeAt(0)
                for index, (card, _badge, _action) in enumerate(self.engine_cards.values()):
                    grid.addWidget(card, index // columns, index % columns)
                self._engine_grid_columns = columns

        shortcut_row = getattr(self, "overview_shortcut_row", None)
        if shortcut_row is not None:
            shortcut_row.setDirection(
                QBoxLayout.Direction.TopToBottom if dense
                else QBoxLayout.Direction.LeftToRight
            )
        library_action_row = getattr(self, "library_action_row", None)
        if library_action_row is not None:
            library_action_row.setDirection(
                QBoxLayout.Direction.TopToBottom if dense
                else QBoxLayout.Direction.LeftToRight
            )
        # Allow history's bilingual columns to stack before their text becomes cramped.
        history = getattr(self, "history_page", None)
        if history is not None and hasattr(history, "_update_card_responsive_layout"):
            history._update_card_responsive_layout()
        glossary = getattr(self, "glossary_page", None)
        if glossary is not None and hasattr(glossary, "_update_responsive_layout"):
            # The glossary owns its breakpoint and reads its actual scroll
            # viewport, so the parent never overwrites it with stale geometry.
            glossary._update_responsive_layout()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if hasattr(self, "_aurora_backdrop"):
            self._aurora_backdrop.setGeometry(self.rect())
            self._aurora_backdrop.lower()
            self._aurora_backdrop.set_motion_enabled(
                self.settings.get("theme") == "اورورا"
            )
        _animate_window_reveal(self, duration=SIGNATURE_MOTION["control_center_entrance"])
        self._schedule_surface_refresh()

    def _on_navigation_changed(self, row: int) -> None:
        # Heavy history/glossary/log views are instantiated only when first opened.
        workspace_name = next(
            (name for name, index in self.navigation_rows.items() if index == row), None
        )
        if workspace_name in {"history", "glossary", "status"}:
            self._ensure_workspace_page(workspace_name)

        # Checking local NLLB files is unnecessary while the user is on the home
        # page. Defer those filesystem checks until the translation section opens.
        if row == self.navigation_rows["translation"] and not self._nllb_status_refreshed:
            QTimer.singleShot(0, self._refresh_nllb_model_status_once)
        elif row == self.navigation_rows["library"]:
            self._refresh_library_summary()

    def _refresh_nllb_model_status_once(self) -> None:
        if self._nllb_status_refreshed:
            return
        self._nllb_status_refreshed = True
        self._refresh_nllb_model_status()

    def _refresh_nllb_model_status(self) -> None:
        try:
            import importlib.util
            runtime_available = importlib.util.find_spec("ctranslate2") is not None
        except (ImportError, ValueError):
            runtime_available = False
        self.nllb_runtime_note.setText(
            "CTranslate2 آماده است." if runtime_available else
            "برای فعال‌کردن موتور، scripts\\install_nllb_engine.bat را اجرا و برنامه را دوباره باز کن."
        )

        fast_installed = model_is_installed(profile="fast")
        if fast_installed:
            self.nllb_status_label.setText("مدل سریع دریافت و اعتبارسنجی شده است.")
            self.nllb_download_button.setText("مدل سریع نصب شده · بررسی دوباره")
            self.nllb_progress.setValue(100)
        else:
            size_mb = round(TOTAL_BYTES / (1024 * 1024))
            self.nllb_status_label.setText(f"مدل سریع دریافت نشده است · حدود {size_mb} مگابایت")
            self.nllb_download_button.setText(f"دریافت NLLB سریع ۶۰۰ میلیون · {size_mb} مگابایت")

        quality_installed = model_is_installed(profile="quality")
        if quality_installed:
            self.nllb_quality_status_label.setText("مدل باکیفیت دریافت و اعتبارسنجی شده است.")
            self.nllb_quality_download_button.setText("مدل باکیفیت نصب شده · بررسی دوباره")
            self.nllb_quality_progress.setValue(100)
        else:
            size_mb = round(QUALITY_TOTAL_BYTES / (1024 * 1024))
            self.nllb_quality_status_label.setText(
                f"مدل باکیفیت دریافت نشده است · حدود {size_mb:,} مگابایت"
            )
            self.nllb_quality_download_button.setText(
                f"دریافت NLLB باکیفیت ۱٫۳ میلیارد · حدود {size_mb:,} مگابایت"
            )

    def update_nllb_progress(
        self, done: int, total: int, filename: str = "", profile: str = "fast"
    ) -> None:
        total = max(1, int(total))
        done = max(0, min(int(done), total))
        is_quality = str(profile).lower() == "quality"
        progress = self.nllb_quality_progress if is_quality else self.nllb_progress
        status = self.nllb_quality_status_label if is_quality else self.nllb_status_label
        button = self.nllb_quality_download_button if is_quality else self.nllb_download_button
        progress.setValue(int(done * 100 / total))
        downloaded_mb = done / (1024 * 1024)
        total_mb = total / (1024 * 1024)
        status.setText(
            f"در حال دریافت {filename} · {downloaded_mb:.0f} از {total_mb:.0f} مگابایت" if filename
            else f"در حال دریافت · {downloaded_mb:.0f} از {total_mb:.0f} مگابایت"
        )
        button.setEnabled(False)

    def show_nllb_download_result(
        self, message: str, success: bool, profile: str = "fast"
    ) -> None:
        is_quality = str(profile).lower() == "quality"
        progress = self.nllb_quality_progress if is_quality else self.nllb_progress
        status = self.nllb_quality_status_label if is_quality else self.nllb_status_label
        button = self.nllb_quality_download_button if is_quality else self.nllb_download_button
        button.setEnabled(True)
        status.setText(message)
        if success:
            progress.setValue(100)
            button.setText("مدل نصب شد · بررسی دوباره")
        else:
            progress.setValue(0)

    def _apply_connection_test_status_theme(self) -> None:
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        kind = self._connection_test_status_kind
        color = theme["success"] if kind == "success" else theme["danger"] if kind == "error" else theme["muted"]
        self.test_status_label.setStyleSheet(
            f"color: {color}; padding: 5px; background: transparent; border: 0;"
        )

    def _clear_test_status(self, *_args) -> None:
        self._connection_test_status_kind = None
        self.test_status_label.setText("تنظیمات موتور تغییر کرد؛ برای بررسی وضعیت جدید، آزمایش اتصال را اجرا کن.")
        self._apply_connection_test_status_theme()
        self.test_connection_button.setEnabled(True)

    def _request_connection_test(self) -> None:
        settings = self.current_settings()
        self.test_status_label.setText("در حال آزمایش اتصال…")
        self.test_connection_button.setEnabled(False)
        self.test_connection_requested.emit(settings)

    def show_test_result(self, message: str, success: bool) -> None:
        self.test_status_label.setText(("✓  " if success else "✕  ") + message)
        self._connection_test_status_kind = "success" if success else "error"
        self._apply_connection_test_status_theme()
        self.test_connection_button.setEnabled(True)

    def current_settings(self) -> dict[str, Any]:
        self._capture_active_ocr_profile_settings()
        settings = self.settings.copy()
        profile_settings = {
            key: dict(values) for key, values in self._ocr_profile_settings.items()
        }
        settings.update({
            "theme": self.theme_combo.currentData(),
            "mode": self.mode_combo.currentData(),
            "toolbar_orientation": self.orientation_combo.currentData(),
            "toolbar_style": "theme",
            "opacity": self.opacity_slider.value(),
            "corner_radius": self.toolbar_radius_spin.value(),
            "caption_opacity": self.caption_opacity_slider.value(),
            "caption_corner_radius": self.radius_spin.value(),
            "font_size": self.font_spin.value(),
            "caption_style": self.caption_style_combo.currentData(),
            "translation_display_seconds": self.translation_display_seconds_spin.value(),
            "keep_last_translation_on_stop": self.keep_last_translation_check.isChecked(),
            "replace_text_overlay": self.replace_text_overlay_check.isChecked(),
            "follow_target_window": self.follow_window_check.isChecked(),
            "scan_interval_ms": self.interval_spin.value(),
            "stable_reads": self.stable_spin.value(),
            "ocr_cpu_threads": self.ocr_cpu_threads_spin.value(),
            "quality_profile": self.profile_combo.currentData(),
            "ocr_profile_settings": profile_settings,
            "status_log_enabled": self.status_log_enabled_check.isChecked(),
            "history_persistent": self.persistent_history.isChecked(),
            "google_api_key": self.google_api_key.text().strip(),
            "free_online_endpoint": self.free_online_endpoint.text().strip(),
            "free_online_engine": "google",
            "lmstudio_base_url": self.lmstudio_url.text().strip().rstrip("/"),
            "lmstudio_model": self.lmstudio_model.text().strip(),
            "lmstudio_system_prompt": self.lmstudio_system_prompt.toPlainText().strip(),
            "lmstudio_temperature": self.lmstudio_temperature.value() / 10.0,
            "lmstudio_max_tokens": self.lmstudio_max_tokens.value(),
            "nllb_cpu_threads": self.nllb_cpu_threads.value(),
            "glossary": dict(self.glossary_page.terms) if self.glossary_page is not None else dict(self.settings.get("glossary", {})),
        })
        return settings

    def _capture_active_ocr_profile_settings(self) -> None:
        profile = getattr(self, "_active_ocr_profile", None)
        if not profile or not hasattr(self, "interval_spin"):
            return
        self._ocr_profile_settings[profile] = {
            "scan_interval_ms": max(200, min(2000, int(self.interval_spin.value()))),
            "stable_reads": max(1, min(3, int(self.stable_spin.value()))),
            "ocr_cpu_threads": max(1, min(8, int(self.ocr_cpu_threads_spin.value()))),
        }

    def _select_quality_profile(self, profile: str) -> None:
        index = self.profile_combo.findData(profile)
        if index >= 0 and index != self.profile_combo.currentIndex():
            self.profile_combo.setCurrentIndex(index)
        else:
            self._update_quality_profile_info()

    def _open_quality_profile_settings(self, profile: str) -> None:
        self._select_quality_profile(profile)
        self.profile_stack.setCurrentIndex(1)
        self.profile_detail_title.setText(
            f"شخصی‌سازی پروفایل {ocr_profile_details(profile)['title']}"
        )
        self._update_quality_profile_info()

    def _show_quality_profile_overview(self) -> None:
        self._capture_active_ocr_profile_settings()
        self.profile_stack.setCurrentIndex(0)
        self._update_quality_profile_info()

    def _update_quality_profile_info(self, _index: int = -1) -> None:
        if not hasattr(self, "profile_combo"):
            return
        self._capture_active_ocr_profile_settings()
        profile = str(self.profile_combo.currentData() or "fast")
        details = ocr_profile_details(profile)
        values = self._ocr_profile_settings.get(profile, {})
        interval = int(self.interval_spin.value()) if profile == getattr(self, "_active_ocr_profile", None) else int(values.get("scan_interval_ms", details["interval_ms"]))
        stable = int(self.stable_spin.value()) if profile == getattr(self, "_active_ocr_profile", None) else int(values.get("stable_reads", details["stable_reads"]))
        threads = int(self.ocr_cpu_threads_spin.value()) if profile == getattr(self, "_active_ocr_profile", None) else int(values.get("ocr_cpu_threads", 2))
        tier_label = {"tiny": "Tiny", "small": "Small", "medium": "Medium"}[details["tier"]]
        if hasattr(self, "profile_info_label"):
            self.profile_info_label.setText(
                f"مدل تشخیص: {tier_label} · حداکثر ضلع ورودی: {details['limit']} پیکسل · "
                f"فاصله بررسی: {interval} میلی‌ثانیه · پایداری: {stable} بار · "
                f"رشته پردازشی CPU: {threads}. تغییرات این صفحه فقط برای همین پروفایل ذخیره می‌شود."
            )
        for key, (card, badge, summary, _action) in getattr(self, "profile_cards", {}).items():
            selected = key == profile
            card.setProperty("active", selected)
            card.style().unpolish(card)
            card.style().polish(card)
            profile_values = self._ocr_profile_settings.get(key, {})
            summary.setText(
                f"{int(profile_values.get('scan_interval_ms', ocr_profile_details(key)['interval_ms']))} ms  ·  "
                f"{int(profile_values.get('stable_reads', ocr_profile_details(key)['stable_reads']))} بار  ·  "
                f"{int(profile_values.get('ocr_cpu_threads', 2))} رشته"
            )
        self._refresh_overview()

    def _apply_quality_profile(self, _index: int) -> None:
        previous = getattr(self, "_active_ocr_profile", None)
        self._capture_active_ocr_profile_settings()
        profile = str(self.profile_combo.currentData() or "fast")
        self._active_ocr_profile = profile
        values = self._ocr_profile_settings.get(profile) or ocr_profile_details(profile)
        controls = (
            (self.interval_spin, int(values.get("scan_interval_ms", 400))),
            (self.stable_spin, int(values.get("stable_reads", 1))),
            (self.ocr_cpu_threads_spin, int(values.get("ocr_cpu_threads", 2))),
        )
        for control, value in controls:
            control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(False)
        self._update_quality_profile_info()
        if previous != profile:
            self._refresh_overview()

    def _open_glossary(self) -> None:
        self.set_workspace_page("glossary")

    def reject(self) -> None:
        """Discard an unsaved theme preview and restore the app's original theme."""
        original_theme = self._initial_theme
        if self.settings.get("theme") != original_theme:
            self.settings["theme"] = original_theme
            index = self.theme_combo.findData(original_theme)
            was_blocked = self.theme_combo.blockSignals(True)
            if index >= 0:
                self.theme_combo.setCurrentIndex(index)
            self.theme_combo.blockSignals(was_blocked)
            self._apply_theme_style()
            self._update_toolbar_glass_preview()
            self._update_caption_preview()
            self.theme_preview_requested.emit(original_theme)
        super().reject()

    def _save(self) -> None:
        settings = self.current_settings()
        self.settings_saved.emit(settings)
        self.accept()


class HistoryDialog(QDialog):
    PAGE_SIZE = 25
    translation_corrected = Signal(str, str)

    def __init__(self, history_manager, settings: dict[str, Any] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.history_manager = history_manager
        self.settings = (settings or {}).copy()
        self.offset = 0
        self.total = 0
        self._history_column_layouts: list[QHBoxLayout] = []
        self.setObjectName("historyDialog")
        self.setWindowTitle("تاریخچه ترجمه‌ها")
        self.resize(760, 700)
        self.setMinimumSize(600, 520)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(260)
        self.search_timer.timeout.connect(self.refresh)
        self._build()
        self.apply_settings(self.settings)

    def reject(self) -> None:
        if self.property("embeddedWorkspace"):
            host = self.window()
            if hasattr(host, "set_workspace_page"):
                host.set_workspace_page("overview")
            return
        super().reject()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.isWindow():
            _animate_window_reveal(self, duration=SIGNATURE_MOTION["control_center_entrance"])

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings.copy()
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        self.setStyleSheet(shared_widget_stylesheet(theme) + f"""
            QDialog#historyDialog {{ background: transparent; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; background: transparent; }}
            QLabel#historyDialogTitle {{ font-size: {TYPOGRAPHY['page_title']}pt; font-weight: 850; }}
            QLabel#historyCountBadge {{ color: {theme['accent']}; background: {theme['accent_soft']};
                border: 1px solid {theme['border']}; border-radius: 9px; padding: 5px 9px; font-weight: 850; }}
            QLineEdit {{ background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px; padding: 10px 13px; min-height: 25px; selection-background-color: {theme['accent']}; selection-color: {theme['on_accent']}; }}
            QLineEdit:hover {{ border-color: {theme['focus']}; }}
            QLineEdit:focus {{ background: {theme['panel']}; border: 1px solid {theme['accent']}; }}
            QScrollArea {{ background: transparent; border: 0; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px; padding: 10px 15px; font-weight: 750; }}
            QPushButton:hover {{ border-color: {theme['focus']}; background: {theme['accent_soft']}; color: {theme['accent']}; }}
            QPushButton:pressed {{ background: {theme['accent_soft']}; border-color: {theme['accent']}; }}
            QPushButton#loadMoreButton {{ background: {theme['accent']}; color: {theme['on_accent']}; border-color: {theme['accent']}; font-weight: 850; }}
            QPushButton#loadMoreButton:hover {{ background: {theme['accent_hover']}; color: {theme['on_accent']}; }}
            QFrame#historyCard {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 14px; }}
            QFrame#historySourcePanel {{ background: {theme['input']}; border: 1px solid {theme['border']}; border-radius: 10px; }}
            QFrame#historyTranslationPanel {{ background: {theme['accent_soft']}; border: 1px solid {theme['border']}; border-radius: 10px; }}
            QLabel#historyColumnTitle {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; }}
            QLabel#historyColumnText {{ color: {theme['text']}; }}
        """)
        if hasattr(self, "cards_container"):
            self.cards_container.setStyleSheet("background: transparent;")
            for button in (self.export_button, self.clear_button, self.close_button):
                apply_glass_icon_button(button, theme)
            self.search_action.setIcon(icon("search", theme["text"]))
            self.refresh()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("تاریخچه ترجمه‌ها")
        title.setObjectName("historyDialogTitle")
        title.setStyleSheet(f"font-size: {TYPOGRAPHY['page_title']}pt; font-weight: 800;")
        top.addWidget(title)
        top.addStretch(1)
        self.count_label = QLabel("۰ مورد")
        self.count_label.setObjectName("historyCountBadge")
        top.addWidget(self.count_label)
        self.export_button = IconButton("download", "خروجی گرفتن", self)
        self.export_button.clicked.connect(self.export_history)
        top.addWidget(self.export_button)
        self.clear_button = IconButton("trash", "پاک‌کردن تاریخچه", self)
        self.clear_button.clicked.connect(self.clear_history)
        top.addWidget(self.clear_button)
        self.close_button = IconButton("x", "بستن تاریخچه", self)
        self.close_button.clicked.connect(self.close)
        top.addWidget(self.close_button)
        layout.addLayout(top)

        self.search = QLineEdit()
        self.search.setPlaceholderText("جست‌وجو در متن انگلیسی و ترجمه فارسی…")
        self.search_action = self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.clear_search_action = self.search.addAction(icon("x"), QLineEdit.ActionPosition.TrailingPosition)
        self.clear_search_action.triggered.connect(self.search.clear)
        self.search.textChanged.connect(lambda _text: self.search_timer.start())
        layout.addWidget(self.search)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(2, 2, 4, 2)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.cards_container)
        layout.addWidget(self.scroll, 1)

        self.load_more_button = QPushButton("نمایش موارد بیشتر")
        self.load_more_button.setObjectName("loadMoreButton")
        self.load_more_button.clicked.connect(self.load_more)
        layout.addWidget(self.load_more_button)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_card_responsive_layout()

    def _update_card_responsive_layout(self) -> None:
        if not hasattr(self, "_history_column_layouts"):
            return
        direction = (
            QBoxLayout.Direction.TopToBottom if self.width() < LAYOUT["history_stacked_width"]
            else QBoxLayout.Direction.LeftToRight
        )
        for layout in self._history_column_layouts:
            try:
                layout.setDirection(direction)
            except RuntimeError:
                continue

    def _clear_cards(self) -> None:
        self._history_column_layouts.clear()
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def refresh(self) -> None:
        self.offset = 0
        self._clear_cards()
        query = self.search.text().strip()
        self.total = self.history_manager.count(query)
        entries = self.history_manager.search_page(query, 0, self.PAGE_SIZE)
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        if not entries:
            empty = QLabel("هنوز ترجمه‌ای ثبت نشده است." if not query else "نتیجه‌ای پیدا نشد.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {theme['muted']}; padding: 32px; background: transparent; border: 0;")
            self.cards_layout.insertWidget(0, empty)
        else:
            for entry in entries:
                self._append_card(entry)
            self.offset = len(entries)
        self.count_label.setText(f"{self.total:,} مورد")
        self.load_more_button.setVisible(self.offset < self.total)
        self._update_card_responsive_layout()
        if self.offset >= self.total and self.total > 0:
            self.load_more_button.setText("همه موارد نمایش داده شد")
            self.load_more_button.setEnabled(False)
        else:
            self.load_more_button.setText("نمایش موارد بیشتر")
            self.load_more_button.setEnabled(True)

    def prepend_live_entry(self, entry: dict[str, Any]) -> None:
        """Insert a new translation into an open history view without rebuilding it."""
        query = self.search.text().strip().casefold()
        original = str(entry.get("original", "")).casefold()
        translated = str(entry.get("translated", "")).casefold()
        if query and query not in original and query not in translated:
            return

        # Remove the empty-state label when the first matching item arrives.
        first = self.cards_layout.itemAt(0)
        if first is not None and isinstance(first.widget(), QLabel):
            label = first.widget()
            if label is not None and label.objectName() != "historyCard":
                self.cards_layout.takeAt(0)
                label.deleteLater()

        self.cards_layout.insertWidget(0, self._make_card(entry))
        self.total += 1
        current_cards = max(0, self.cards_layout.count() - 1)  # exclude the trailing stretch
        if current_cards > self.PAGE_SIZE:
            item = self.cards_layout.takeAt(self.PAGE_SIZE)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()
        else:
            self.offset += 1
        self.count_label.setText(f"{self.total:,} مورد")
        self.load_more_button.setVisible(self.offset < self.total)
        self.load_more_button.setEnabled(self.offset < self.total)
        self.load_more_button.setText("نمایش موارد بیشتر" if self.offset < self.total else "همه موارد نمایش داده شد")
        self._update_card_responsive_layout()

    def load_more(self) -> None:
        entries = self.history_manager.search_page(self.search.text().strip(), self.offset, self.PAGE_SIZE)
        for entry in entries:
            self._append_card(entry)
        self.offset += len(entries)
        self._update_card_responsive_layout()
        self.load_more_button.setVisible(self.offset < self.total)
        if self.offset >= self.total:
            self.load_more_button.setText("همه موارد نمایش داده شد")
            self.load_more_button.setEnabled(False)

    def _append_card(self, entry: dict[str, Any]) -> None:
        self.cards_layout.insertWidget(max(0, self.cards_layout.count() - 1), self._make_card(entry))

    def _make_card(self, entry: dict[str, Any]) -> QWidget:
        card = QFrame()
        card.setObjectName("historyCard")
        theme = THEMES.get(self.settings.get("theme", DEFAULT_THEME), THEMES[DEFAULT_THEME])
        card.setStyleSheet(
            f"QFrame#historyCard {{ border: 1px solid {theme['border']}; border-radius: 13px; "
            f"background: {theme['panel']}; color: {theme['text']}; }}"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(5)

        top = QHBoxLayout()
        stamp = QLabel(str(entry.get("timestamp", "")).replace("T", " "))
        stamp.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        stamp.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        stamp.setStyleSheet(f"color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; background: transparent; border: 0;")
        top.addWidget(stamp)
        top.addStretch(1)
        favorite = IconButton(
            "bookmark-filled" if entry.get("favorite") else "bookmark",
            "برداشتن نشان" if entry.get("favorite") else "نشان‌کردن",
            card,
        )
        favorite.setFixedSize(28, 28)
        apply_glass_icon_button(favorite, theme)
        favorite.clicked.connect(
            lambda _checked=False, item_id=entry["id"], val=not entry.get("favorite", False): self._toggle_favorite(item_id, val)
        )
        top.addWidget(favorite)
        correct_button = QPushButton("اصلاح ترجمه")
        correct_button.setToolTip("ثبت معادل اصلاح‌شده در حافظه ترجمه پس از تأیید شما")
        correct_button.clicked.connect(
            lambda _checked=False, source=str(entry.get("original", "")), target=str(entry.get("translated", "")):
                self._correct_translation(source, target)
        )
        top.addWidget(correct_button)
        layout.addLayout(top)

        content = QHBoxLayout()
        content.setObjectName("historyLanguageColumns")
        # English remains on the physical left and Persian on the right on wide
        # pages; the same columns stack vertically when the workspace is narrow.
        content.setDirection(QBoxLayout.Direction.LeftToRight)
        content.setSpacing(10)
        self._history_column_layouts.append(content)

        source_panel = QFrame(card)
        source_panel.setObjectName("historySourcePanel")
        left_box = QVBoxLayout(source_panel)
        left_box.setContentsMargins(11, 9, 11, 9)
        left_box.setSpacing(5)
        original_header = QLabel("متن انگلیسی")
        original_header.setObjectName("historyColumnTitle")
        original_header.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        original_header.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        original = QLabel(entry["original"])
        original.setObjectName("historyColumnText")
        original.setWordWrap(True)
        original.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        original.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
        original.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        left_box.addWidget(original_header)
        left_box.addWidget(original)

        translation_panel = QFrame(card)
        translation_panel.setObjectName("historyTranslationPanel")
        right_box = QVBoxLayout(translation_panel)
        right_box.setContentsMargins(11, 9, 11, 9)
        right_box.setSpacing(5)
        translated_header = QLabel("ترجمه فارسی")
        translated_header.setObjectName("historyColumnTitle")
        translated_header.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        translated_header.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
        translated = QLabel(entry["translated"])
        translated.setObjectName("historyColumnText")
        translated.setWordWrap(True)
        translated.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
        translated.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        translated.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right_box.addWidget(translated_header)
        right_box.addWidget(translated)
        content.addWidget(source_panel, 1)
        content.addWidget(translation_panel, 1)
        layout.addLayout(content)
        self._update_card_responsive_layout()
        return card

    def _correct_translation(self, original: str, current_translation: str) -> None:
        corrected, accepted = QInputDialog.getMultiLineText(
            self, "اصلاح ترجمه", "معادل صحیح فارسی را وارد کن:", current_translation
        )
        corrected = str(corrected or "").strip()
        if accepted and corrected and corrected != current_translation.strip():
            self.translation_corrected.emit(original, corrected)
            QMessageBox.information(
                self, "حافظه ترجمه", "اصلاح تأییدشده ذخیره شد و در تکرارهای بعدی همین متن قابل استفاده است."
            )

    def _toggle_favorite(self, item_id: str, value: bool) -> None:
        self.history_manager.set_favorite(item_id, value)
        self.refresh()

    def clear_history(self) -> None:
        answer = QMessageBox.question(self, "پاک‌کردن تاریخچه", "تمام ترجمه‌های ثبت‌شده در تاریخچه پاک شوند؟")
        if answer == QMessageBox.StandardButton.Yes:
            self.history_manager.clear()
            self.refresh()

    def export_history(self) -> None:
        path, _selected_filter = QFileDialog.getSaveFileName(
            self, "ذخیره تاریخچه", "glass_translator_history.json", "JSON (*.json);;CSV (*.csv);;Text (*.txt)"
        )
        if not path:
            return
        entries = self.history_manager.all_items()
        try:
            suffix = Path(path).suffix.lower()
            if suffix == ".csv":
                with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=["timestamp", "mode", "original", "translated", "favorite"])
                    writer.writeheader()
                    for entry in entries:
                        writer.writerow({key: entry.get(key) for key in writer.fieldnames})
            elif suffix == ".txt":
                with open(path, "w", encoding="utf-8") as handle:
                    for entry in entries:
                        handle.write(f"[{entry['timestamp']}]\nEN: {entry['original']}\nFA: {entry['translated']}\n\n")
            else:
                if not suffix:
                    path += ".json"
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(entries, handle, ensure_ascii=False, indent=2)
            QMessageBox.information(self, "خروجی تاریخچه", "تاریخچه ذخیره شد.")
        except OSError as exc:
            QMessageBox.warning(self, "خطا", f"ذخیره فایل ناموفق بود: {exc}")


class GlossaryDialog(QWidget):
    """Two-panel glossary workspace implemented as a native child widget."""

    terms_saved = Signal(dict)

    def __init__(self, terms: dict[str, str] | None = None, settings: dict[str, Any] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.terms = normalize_glossary(terms or {})
        self.settings = (settings or {}).copy()
        self._selected_term_widget: QWidget | None = None
        self._embedded_workspace = False
        self.setObjectName("glossaryDialog")
        self.setWindowTitle("واژه‌نامه بازی")
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._build()
        self._apply_theme_style()
        self._refresh()

    def _apply_theme_style(self) -> None:
        theme_name = self.settings.get("theme", DEFAULT_THEME)
        theme = THEMES.get(theme_name, THEMES[DEFAULT_THEME])
        glass_alpha = (
            SIGNATURE_SURFACES["glass_alpha_light"] if theme_name == "روشن" else
            SIGNATURE_SURFACES["glass_alpha_aurora"] if theme_name == "اورورا" else
            SIGNATURE_SURFACES["glass_alpha_dark"]
        )
        panel_glass = _qss_rgba(theme["panel"], glass_alpha)
        self.setStyleSheet(shared_widget_stylesheet(theme) + f"""
            QWidget#glossaryDialog {{ background: transparent; color: {theme['text']}; }}
            QWidget#glossaryWorkspaceContainer {{ background: transparent; }}
            QScrollArea#glossaryWorkspaceScroll {{ background: transparent; border: 0; }}
            QScrollArea#glossaryWorkspaceScroll QWidget#qt_scrollarea_viewport {{ background: transparent; }}
            QLabel {{ color: {theme['text']}; background: transparent; }}
            QLabel#glossaryTitle {{ font-size: {TYPOGRAPHY['page_title']}pt; font-weight: 850; }}
            QLabel#glossarySubtitle {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['caption']}pt; }}
            QLabel#glossaryCount {{ color: {theme['accent']}; background: {theme['accent_soft']};
                border: 1px solid {theme['border']}; border-radius: 9px; padding: 6px 10px; font-weight: 850; }}
            QFrame#glossaryPanel {{ background: {panel_glass}; border: 1px solid {theme['border']}; border-radius: 14px; }}
            QLabel#glossaryPanelTitle {{ color: {theme['text']}; font-size: {TYPOGRAPHY['section_title']}pt; font-weight: 850; }}
            QLabel#glossaryPanelHint {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QLineEdit, QSpinBox {{ background: {theme['input']}; color: {theme['text']};
                border: 1px solid {theme['border']}; border-radius: 10px; padding: 9px 11px; min-height: 24px; }}
            QLineEdit:hover, QSpinBox:hover {{ border-color: {theme['focus']}; }}
            QLineEdit:focus, QSpinBox:focus {{ background: {theme['panel']}; border-color: {theme['accent']}; }}
            QListWidget#glossaryList {{ background: transparent; color: {theme['text']}; border: 0; outline: 0; padding: 2px; }}
            QListWidget#glossaryList::item {{ border: 1px solid transparent; border-radius: 10px; padding: 3px; margin: 3px 1px; }}
            QListWidget#glossaryList::item:selected {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; }}
            QFrame#glossaryTermCard {{ background: {theme['input']}; border: 1px solid {theme['border']}; border-radius: 10px; }}
            QFrame#glossaryTermCard[selected="true"] {{ background: {theme['accent_soft']}; border-color: {theme['accent']}; }}
            QLabel#glossaryTermSource {{ color: {theme['text']}; font-size: {TYPOGRAPHY['caption']}pt; font-weight: 850; }}
            QLabel#glossaryTermTarget {{ color: {theme['accent']}; font-size: {TYPOGRAPHY['body']}pt; font-weight: 750; }}
            QLabel#glossaryTermMeta {{ color: {theme['muted']}; font-size: {TYPOGRAPHY['minimum_metadata']}pt; }}
            QLabel#glossaryTermState {{ color: {theme['success']}; background: {theme['success_soft']};
                border: 1px solid {theme['border']}; border-radius: 7px; padding: 3px 7px; font-size: {TYPOGRAPHY['minimum_metadata']}pt; font-weight: 800; }}
            QLabel#glossaryTermState[enabled="false"] {{ color: {theme['muted']}; background: {theme['separator']}; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 10px; padding: 9px 13px; min-height: 23px; font-weight: 750; }}
            QPushButton:hover {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; color: {theme['accent']}; }}
            QPushButton:focus {{ border-color: {theme['focus']}; }}
            QPushButton#glossaryImportButton, QPushButton#glossaryExportButton {{
                background: {theme['input']}; color: {theme['accent']};
                border: 1px solid {theme['border']}; border-radius: 9px;
                padding: 6px 9px; min-height: 28px; font-size: {TYPOGRAPHY['minimum_metadata']}pt;
                font-weight: 800;
            }}
            QPushButton#glossaryImportButton:hover, QPushButton#glossaryExportButton:hover {{
                background: {theme['accent_soft']}; border-color: {theme['focus']};
            }}
            QPushButton#glossaryPrimaryButton {{ background: {theme['accent']}; color: {theme['on_accent']};
                border-color: {theme['accent']}; font-weight: 850; }}
            QPushButton#glossaryPrimaryButton:hover {{ background: {theme['accent_hover']}; color: {theme['on_accent']}; }}
            QPushButton#glossaryDeleteButton:hover {{ color: {theme['danger']}; background: {theme['danger_soft']}; border-color: {theme['danger']}; }}
            QLabel#glossaryEmptyState {{ color: {theme['muted']}; padding: 18px; }}
        """)
        if hasattr(self, "import_button"):
            self.import_button.setIcon(icon("upload", color=theme["accent"], size=16))
            self.export_button.setIcon(icon("download", color=theme["accent"], size=16))

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(11)

        header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.header_layout = header
        header.setSpacing(10)
        title_stack = QVBoxLayout()
        title_stack.setSpacing(2)
        title = QLabel("مدیریت واژه‌نامه")
        title.setObjectName("glossaryTitle")
        subtitle = QLabel("معادل‌های ثابت برای نام شخصیت‌ها، مکان‌ها و اصطلاحات بازی")
        subtitle.setObjectName("glossarySubtitle")
        subtitle.setWordWrap(True)
        title_stack.addWidget(title)
        title_stack.addWidget(subtitle)
        header.addLayout(title_stack, 1)

        # Keep JSON actions grouped so the title and action strip can reflow
        # independently when the embedded workspace becomes narrow.
        header_actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.header_actions_layout = header_actions
        header_actions.setSpacing(6)
        self.import_button = QPushButton("درون‌ریزی JSON")
        self.import_button.setObjectName("glossaryImportButton")
        self.import_button.setIcon(icon("upload", size=16))
        self.import_button.setToolTip("افزودن اصطلاحات از فایل JSON")
        self.import_button.clicked.connect(self._import_terms)
        self.export_button = QPushButton("برون‌بری JSON")
        self.export_button.setObjectName("glossaryExportButton")
        self.export_button.setIcon(icon("download", size=16))
        self.export_button.setToolTip("ذخیره نسخه پشتیبان واژه‌نامه در قالب JSON")
        self.export_button.clicked.connect(self._export_terms)
        self.term_count_label = QLabel("۰ اصطلاح")
        self.term_count_label.setObjectName("glossaryCount")
        header_actions.addWidget(self.import_button)
        header_actions.addWidget(self.export_button)
        header_actions.addWidget(self.term_count_label)
        header.addLayout(header_actions, 0)
        root.addLayout(header)

        workspace = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.workspace_layout = workspace
        workspace.setObjectName("glossaryWorkspace")
        workspace.setSpacing(12)

        # List on the physical left; editor on the physical right.
        list_panel = QFrame(self)
        self.list_panel = list_panel
        list_panel.setObjectName("glossaryPanel")
        list_panel.setMinimumWidth(0)
        list_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        list_panel.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        list_layout = QVBoxLayout(list_panel)
        self.list_panel_layout = list_layout
        list_layout.setContentsMargins(13, 13, 13, 13)
        list_layout.setSpacing(9)
        list_title_row = QHBoxLayout()
        list_title = QLabel("اصطلاحات ثبت‌شده")
        list_title.setObjectName("glossaryPanelTitle")
        self.visible_count_label = QLabel("۰ نمایش")
        self.visible_count_label.setObjectName("glossaryPanelHint")
        list_title_row.addWidget(list_title)
        list_title_row.addStretch(1)
        list_title_row.addWidget(self.visible_count_label)
        list_layout.addLayout(list_title_row)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("glossarySearch")
        self.search_input.setPlaceholderText("جست‌وجوی انگلیسی، فارسی یا دسته‌بندی…")
        # Debounce: filtering touches every row, so wait until typing pauses.
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(120)
        self._filter_timer.timeout.connect(lambda: self._filter_terms(self.search_input.text()))
        self.search_input.textChanged.connect(lambda _text: self._filter_timer.start())
        list_layout.addWidget(self.search_input)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("glossaryList")
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list_widget.itemClicked.connect(self._load_selected)
        self.list_widget.itemDoubleClicked.connect(self._load_selected)
        list_layout.addWidget(self.list_widget, 1)
        self.empty_state = QLabel("هنوز اصطلاحی ثبت نشده است.\nاز پنل ویرایش، اولین اصطلاح را اضافه کن.")
        self.empty_state.setObjectName("glossaryEmptyState")
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_state.setWordWrap(True)
        list_layout.addWidget(self.empty_state)

        workspace.addWidget(list_panel, 5)

        editor_panel = QFrame(self)
        self.editor_panel = editor_panel
        editor_panel.setObjectName("glossaryPanel")
        editor_panel.setMinimumWidth(0)
        editor_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        editor_panel.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        editor_layout = QVBoxLayout(editor_panel)
        self.editor_panel_layout = editor_layout
        editor_layout.setContentsMargins(14, 13, 14, 13)
        editor_layout.setSpacing(9)
        editor_title = QLabel("افزودن یا ویرایش اصطلاح")
        editor_title.setObjectName("glossaryPanelTitle")
        editor_hint = QLabel("یک عبارت انگلیسی و معادل دقیق فارسی تعریف کن.")
        editor_hint.setObjectName("glossaryPanelHint")
        editor_layout.addWidget(editor_title)
        editor_layout.addWidget(editor_hint)

        form = QFormLayout()
        form.setObjectName("glossaryEditorForm")
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)
        self.english_input = QLineEdit()
        self.english_input.setObjectName("glossaryEnglishInput")
        self.english_input.setPlaceholderText("مثلاً: Sites of Grace")
        self.english_input.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.english_input.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute)
        self.persian_input = QLineEdit()
        self.persian_input.setObjectName("glossaryPersianInput")
        self.persian_input.setPlaceholderText("مثلاً: مکان‌های لطف")
        self.category_input = QLineEdit()
        self.category_input.setObjectName("glossaryCategoryInput")
        self.category_input.setPlaceholderText("شخصیت، مکان، آیتم...")
        self.priority_input = QSpinBox()
        self.priority_input.setObjectName("glossaryPriorityInput")
        self.priority_input.setRange(-100, 100)
        self.priority_input.setPrefix("اولویت: ")
        self.priority_input.setToolTip("در صورت هم‌پوشانی اصطلاحات، اولویت بالاتر زودتر اعمال می‌شود.")
        form.addRow("عبارت انگلیسی", self.english_input)
        form.addRow("معادل فارسی", self.persian_input)
        form.addRow("دسته‌بندی", self.category_input)
        form.addRow("اولویت", self.priority_input)
        editor_layout.addLayout(form)

        flags = QVBoxLayout()
        flags.setSpacing(4)
        self.enabled_input = QCheckBox("این اصطلاح در ترجمه فعال باشد")
        self.enabled_input.setChecked(True)
        self.case_sensitive_input = QCheckBox("حساس به بزرگی و کوچکی حروف باشد")
        flags.addWidget(self.enabled_input)
        flags.addWidget(self.case_sensitive_input)
        editor_layout.addLayout(flags)
        editor_layout.addStretch(1)

        editor_actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.editor_actions_layout = editor_actions
        self.add_button = QPushButton("افزودن / به‌روزرسانی")
        self.add_button.setObjectName("glossaryPrimaryButton")
        self.add_button.clicked.connect(self._add_term)
        self.clear_editor_button = QPushButton("پاک‌کردن فرم")
        self.clear_editor_button.clicked.connect(self._clear_editor)
        self.remove_button = QPushButton("حذف انتخاب‌شده")
        self.remove_button.setObjectName("glossaryDeleteButton")
        self.remove_button.clicked.connect(self._remove_selected)
        editor_actions.addWidget(self.add_button, 1)
        editor_actions.addWidget(self.clear_editor_button)
        editor_actions.addWidget(self.remove_button)
        editor_layout.addLayout(editor_actions)
        workspace.addWidget(editor_panel, 4)

        self.workspace_container = QWidget(self)
        self.workspace_container.setObjectName("glossaryWorkspaceContainer")
        self.workspace_container.setMinimumWidth(0)
        self.workspace_container.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.workspace_container.setLayout(workspace)
        self.workspace_scroll = QScrollArea(self)
        self.workspace_scroll.setObjectName("glossaryWorkspaceScroll")
        self.workspace_scroll.setWidgetResizable(True)
        self.workspace_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.workspace_scroll.setMinimumWidth(0)
        self.workspace_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.workspace_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.workspace_scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.workspace_scroll.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.workspace_scroll.viewport().setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.workspace_scroll.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.workspace_scroll.setWidget(self.workspace_container)
        root.addWidget(self.workspace_scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("اعمال تغییرات واژه‌نامه")
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("glossaryPrimaryButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("لغو")
        self.dialog_buttons = buttons
        buttons.accepted.connect(self._commit_terms)
        buttons.rejected.connect(self.reject)
        self.save_terms_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.back_terms_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        root.addWidget(buttons)
        self.root_layout = root
        self.form_layout = form
        self._update_responsive_layout()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self) -> None:
        """Reflow the embedded glossary using its real viewport geometry."""
        if not hasattr(self, "workspace_layout"):
            return
        width = (
            self.workspace_scroll.viewport().width()
            if hasattr(self, "workspace_scroll") else self.width()
        )
        if width <= 0:
            width = self.width()
        if width <= 0:
            return

        stacked = width < LAYOUT["single_column_width"]
        compact = width < 720
        very_compact = width < 560
        self.workspace_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if stacked
            else QBoxLayout.Direction.LeftToRight
        )
        self.header_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if width < 820
            else QBoxLayout.Direction.LeftToRight
        )
        self.header_actions_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )
        self.editor_actions_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )
        self.form_layout.setRowWrapPolicy(
            QFormLayout.RowWrapPolicy.WrapLongRows if compact
            else QFormLayout.RowWrapPolicy.DontWrapRows
        )
        self.form_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.form_layout.setHorizontalSpacing(8 if compact else 10)
        self.form_layout.setVerticalSpacing(7 if compact else 9)
        self.root_layout.setContentsMargins(10 if compact else 14, 10 if compact else 14,
                                            10 if compact else 14, 9 if compact else 12)
        self.root_layout.setSpacing(8 if compact else 11)
        self.list_panel_layout.setContentsMargins(10 if compact else 13, 10 if compact else 13,
                                                  10 if compact else 13, 10 if compact else 13)
        self.list_panel_layout.setSpacing(7 if compact else 9)
        self.editor_panel_layout.setContentsMargins(11 if compact else 14, 10 if compact else 13,
                                                    11 if compact else 14, 10 if compact else 13)
        self.editor_panel_layout.setSpacing(7 if compact else 9)

    def set_embedded(self, embedded: bool) -> None:
        """Configure navigation labels for this native QWidget workspace."""
        self._embedded_workspace = bool(embedded)
        if getattr(self, "back_terms_button", None) is not None:
            self.back_terms_button.setText(
                "بازگشت به نمای کلی" if self._embedded_workspace else "بستن"
            )

    def _commit_terms(self) -> None:
        """Normalize and publish the edited glossary to the application."""
        self.terms = normalize_glossary(self.terms)
        self.terms_saved.emit(self.terms.copy())

    def _leave_embedded_page(self) -> None:
        host = self.window()
        if hasattr(host, "set_workspace_page"):
            host.set_workspace_page("overview")

    def reject(self) -> None:
        """Cancel the glossary page without hiding its stacked-widget child."""
        if self._embedded_workspace:
            self._leave_embedded_page()
        else:
            self.hide()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def _make_term_item(self, english: str, value: Any) -> tuple[QListWidgetItem, QWidget]:
        target = value.get("target", "") if isinstance(value, dict) else value
        enabled = bool(value.get("enabled", True)) if isinstance(value, dict) else True
        category = str(value.get("category", "عمومی")) if isinstance(value, dict) else "عمومی"
        priority = int(value.get("priority", 0) or 0) if isinstance(value, dict) else 0
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, english)
        item.setText(f"{english} {target} {category} {'فعال' if enabled else 'غیرفعال'}")
        item.setSizeHint(QSize(0, 70))

        card = QFrame()
        card.setObjectName("glossaryTermCard")
        card.setProperty("selected", False)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 7, 10, 7)
        card_layout.setSpacing(3)
        top = QHBoxLayout()
        source = QLabel(english)
        source.setObjectName("glossaryTermSource")
        source.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        source.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute)
        state = QLabel("فعال" if enabled else "غیرفعال")
        state.setObjectName("glossaryTermState")
        state.setProperty("enabled", enabled)
        top.addWidget(source, 1)
        top.addWidget(state)
        target_label = QLabel(str(target))
        target_label.setObjectName("glossaryTermTarget")
        target_label.setWordWrap(True)
        meta = QLabel(f"{category}  ·  اولویت {priority}")
        meta.setObjectName("glossaryTermMeta")
        card_layout.addLayout(top)
        card_layout.addWidget(target_label)
        card_layout.addWidget(meta)
        return item, card

    def _refresh(self) -> None:
        self.list_widget.setUpdatesEnabled(False)
        try:
            self.list_widget.clear()
            self._selected_term_widget = None
            for english, value in sorted(self.terms.items(), key=lambda item: item[0].casefold()):
                item, card = self._make_term_item(english, value)
                self.list_widget.addItem(item)
                self.list_widget.setItemWidget(item, card)
        finally:
            self.list_widget.setUpdatesEnabled(True)
        count = len(self.terms)
        self.term_count_label.setText(f"{count:,} اصطلاح")
        self._filter_terms(self.search_input.text())

    def _filter_terms(self, query: str) -> None:
        needle = str(query or "").strip().casefold()
        visible = 0
        self.list_widget.setUpdatesEnabled(False)
        try:
            for index in range(self.list_widget.count()):
                item = self.list_widget.item(index)
                matched = not needle or needle in item.text().casefold()
                if item.isHidden() == matched:
                    item.setHidden(not matched)
                if matched:
                    visible += 1
        finally:
            self.list_widget.setUpdatesEnabled(True)
        self.visible_count_label.setText(f"{visible:,} نمایش")
        self.list_widget.setVisible(visible > 0)
        self.empty_state.setVisible(visible == 0)
        if self.terms and needle and visible == 0:
            self.empty_state.setText("نتیجه‌ای پیدا نشد.\nعبارت جست‌وجو را تغییر بده.")
        else:
            self.empty_state.setText("هنوز اصطلاحی ثبت نشده است.\nاز پنل ویرایش، اولین اصطلاح را اضافه کن.")

    def _clear_editor(self) -> None:
        self.english_input.clear()
        self.persian_input.clear()
        self.category_input.clear()
        self.priority_input.setValue(0)
        self.enabled_input.setChecked(True)
        self.case_sensitive_input.setChecked(False)
        self.list_widget.clearSelection()
        if self._selected_term_widget is not None:
            self._selected_term_widget.setProperty("selected", False)
            self._selected_term_widget.style().unpolish(self._selected_term_widget)
            self._selected_term_widget.style().polish(self._selected_term_widget)
            self._selected_term_widget = None

    def _import_terms(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "درون‌ریزی واژه‌نامه", "", "JSON (*.json)")
        if not path:
            return
        try:
            source_path = Path(path)
            if source_path.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("حجم فایل واژه‌نامه نباید بیشتر از ۵ مگابایت باشد.")
            payload = json.loads(source_path.read_text(encoding="utf-8-sig"))
            if not isinstance(payload, dict):
                raise ValueError("ساختار فایل باید یک شیء JSON باشد.")
            imported = normalize_glossary(payload)
            if not imported:
                raise ValueError("هیچ اصطلاح معتبر و قابل استفاده‌ای در فایل پیدا نشد.")
            # Merge by case-insensitive source key while retaining structured
            # metadata (category, enabled, priority and case sensitivity).
            for source, target in imported.items():
                old_key = next((key for key in self.terms if key.casefold() == source.casefold()), None)
                if old_key is not None:
                    self.terms.pop(old_key, None)
                self.terms[source] = target
            self._refresh()
            self._commit_terms()
            dropped = max(0, len(payload) - len(imported))
            message = f"{len(imported)} اصطلاح وارد و با واژه‌نامه فعلی ادغام شد."
            if dropped:
                message += f" {dropped} مورد نامعتبر نادیده گرفته شد."
            QMessageBox.information(self, "درون‌ریزی واژه‌نامه", message)
        except (OSError, ValueError, UnicodeError) as exc:
            QMessageBox.warning(self, "درون‌ریزی ناموفق", f"فایل واژه‌نامه معتبر نیست: {exc}")

    def _export_terms(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "برون‌بری واژه‌نامه", "glasstranslator-glossary.json", "JSON (*.json)")
        if not path:
            return
        try:
            destination = Path(path)
            if not destination.suffix:
                destination = destination.with_suffix(".json")
            payload = normalize_glossary(self.terms)
            destination.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            QMessageBox.information(
                self, "برون‌بری واژه‌نامه",
                f"{len(payload):,} اصطلاح با موفقیت در فایل JSON ذخیره شد."
            )
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.warning(self, "برون‌بری ناموفق", f"ذخیره واژه‌نامه انجام نشد: {exc}")

    def _add_term(self) -> None:
        english = self.english_input.text().strip()
        persian = self.persian_input.text().strip()
        if not english or not persian:
            QMessageBox.information(self, "واژه‌نامه", "هر دو فیلد انگلیسی و فارسی باید تکمیل شوند.")
            return
        old_key = next((key for key in self.terms if key.casefold() == english.casefold()), None)
        metadata = self.terms.pop(old_key, None) if old_key is not None else None
        category = self.category_input.text().strip()
        enabled = self.enabled_input.isChecked()
        priority = self.priority_input.value()
        case_sensitive = self.case_sensitive_input.isChecked()
        if category or not enabled or priority or case_sensitive or isinstance(metadata, dict):
            record = dict(metadata) if isinstance(metadata, dict) else {}
            record.update({
                "target": persian,
                "category": category or record.get("category", "عمومی"),
                "enabled": enabled,
                "priority": priority,
                "case_sensitive": case_sensitive,
            })
            self.terms[english] = record
        else:
            self.terms[english] = persian
        self._clear_editor()
        self._refresh()
        self._commit_terms()

    def _remove_selected(self) -> None:
        item = self.list_widget.currentItem()
        if item is not None:
            english = item.data(Qt.ItemDataRole.UserRole)
            self.terms.pop(english, None)
            self._clear_editor()
            self._refresh()
            self._commit_terms()

    def _load_selected(self, item: QListWidgetItem) -> None:
        english = item.data(Qt.ItemDataRole.UserRole)
        self.english_input.setText(english or "")
        value = self.terms.get(english, "")
        if isinstance(value, dict):
            self.persian_input.setText(value.get("target", ""))
            self.category_input.setText(value.get("category", ""))
            self.priority_input.setValue(int(value.get("priority", 0) or 0))
            self.enabled_input.setChecked(bool(value.get("enabled", True)))
            self.case_sensitive_input.setChecked(bool(value.get("case_sensitive", False)))
        else:
            self.persian_input.setText(value)
            self.category_input.clear()
            self.priority_input.setValue(0)
            self.enabled_input.setChecked(True)
            self.case_sensitive_input.setChecked(False)

        selected = self.list_widget.itemWidget(item)
        if self._selected_term_widget is not None and self._selected_term_widget is not selected:
            self._selected_term_widget.setProperty("selected", False)
            self._selected_term_widget.style().unpolish(self._selected_term_widget)
            self._selected_term_widget.style().polish(self._selected_term_widget)
        self._selected_term_widget = selected
        if selected is not None:
            selected.setProperty("selected", True)
            selected.style().unpolish(selected)
            selected.style().polish(selected)

