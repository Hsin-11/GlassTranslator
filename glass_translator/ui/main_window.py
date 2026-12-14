from __future__ import annotations

import json
import csv
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QRect, QRectF, QPoint, QSize, Signal, QByteArray, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPen, QFontMetrics, QPalette, QTextBlockFormat, QTextCursor
from PySide6.QtSvg import QSvgRenderer
from glass_translator.ocr.utils import ocr_profile_details

from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QCheckBox as _QtCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QAbstractItemView, QFormLayout, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel as _QtLabel,
    QLineEdit as _QtLineEdit, QMessageBox, QPushButton, QScrollArea, QSlider,
    QSpinBox, QToolButton, QVBoxLayout, QWidget, QListWidget, QListWidgetItem, QGroupBox,
    QPlainTextEdit, QProgressBar, QStackedWidget, QGridLayout, QSizePolicy, QRadioButton as _QtRadioButton,
)

from glass_translator.config import MODE_NAMES, THEMES
from glass_translator.core.text_direction import is_rtl_text
from glass_translator.translation.nllb_model import (
    MODEL_LICENSE, TOTAL_BYTES, QUALITY_TOTAL_BYTES, model_is_installed,
)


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
        self.setMinimumHeight(36)

    def hitButton(self, position: QPoint) -> bool:  # noqa: N802
        """Make the full custom-painted switch/label area clickable.

        QCheckBox's native hit-test only knows about the platform checkbox
        indicator. Since this widget paints its own iOS-like switch, the native
        indicator can be offset from the visible switch (especially in RTL).
        """
        return self.rect().contains(position)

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

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.contentsRect()
        track_width, track_height = 42.0, 24.0
        track_y = rect.center().y() - track_height / 2
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        track_x = rect.left() + 2 if is_rtl else rect.right() - track_width - 2
        track = QRectF(track_x, track_y, track_width, track_height)
        colors = self._switch_theme
        enabled = self.isEnabled()
        checked = self.isChecked()

        track_color = QColor(colors["accent"] if checked else colors["track"])
        border_color = QColor(colors["accent"] if checked else colors["border"])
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

        painter.setPen(QPen(border_color, 1))
        painter.setBrush(track_color)
        painter.drawRoundedRect(track, track_height / 2, track_height / 2)

        knob_diameter = 18.0
        knob_margin = (track_height - knob_diameter) / 2
        knob_x = (
            track.right() - knob_margin - knob_diameter
            if checked else track.left() + knob_margin
        )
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


def apply_shadow(widget: QWidget, blur: int = 24, y: int = 5) -> None:
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(blur)
    shadow.setOffset(0, y)
    shadow.setColor(QColor(0, 0, 0, 48))
    widget.setGraphicsEffect(shadow)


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
    def __init__(self, icon_name: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.icon_name = icon_name
        self.setIcon(icon(icon_name))
        self.setIconSize(__import__("PySide6.QtCore", fromlist=["QSize"]).QSize(21, 21))
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(False)
        self.setFixedSize(39, 39)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_colors("rgba(128, 140, 160, 18)", "rgba(82, 100, 233, 24)", "rgba(82, 100, 233, 44)", "rgba(128, 140, 160, 55)")

    def set_colors(self, background: str, hover: str, pressed: str, border: str = "") -> None:
        border_rule = f"border: 1px solid {border};" if border else "border: 0;"
        self.setStyleSheet(f"""
            QToolButton {{ background: {background}; {border_rule} border-radius: 12px; padding: 5px; }}
            QToolButton:hover {{ background: {hover}; border: 1px solid {border or hover}; }}
            QToolButton:pressed {{ background: {pressed}; border: 1px solid {border or pressed}; }}
            QToolButton:focus {{ border: 1px solid {border or hover}; }}
        """)

    def set_named_icon(self, name: str, tooltip: str) -> None:
        self.icon_name = name
        self.setIcon(icon(name))
        self.setToolTip(tooltip)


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
        self.capture_active = False
        self.icon_color = "#171717"
        self._drag_position: QPoint | None = None
        self.buttons: dict[str, IconButton] = {}
        self._build()
        self.apply_settings(settings)
        self.move(int(settings.get("toolbar_x", 60)), int(settings.get("toolbar_y", 70)))

    def _build(self) -> None:
        self.root_layout = QHBoxLayout(self)
        self.root_layout.setContentsMargins(10, 9, 10, 9)
        self.root_layout.setSpacing(5)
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
                divider.setFixedSize(1, 23)
                self.root_layout.addWidget(divider)
            button = IconButton(icon_name, tooltip, self)
            button.setObjectName(f"toolbarButton_{key}")
            button.setFixedSize(39, 39)
            button.clicked.connect(signal.emit)
            self.buttons[key] = button
            self.root_layout.addWidget(button)
        apply_shadow(self, blur=32, y=7)

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        vertical = settings.get("toolbar_orientation") == "vertical"
        self.root_layout.setDirection(QBoxLayout.Direction.LeftToRight if not vertical else QBoxLayout.Direction.TopToBottom)
        for divider in self.findChildren(QFrame, "toolbarDivider"):
            divider.setFixedSize(23, 1) if vertical else divider.setFixedSize(1, 23)
        # One application-wide light/dark choice: the floating toolbar never diverges.
        theme = THEMES.get(settings.get("theme", "روشن"), THEMES["روشن"])
        color = theme["text"]
        bg = theme["toolbar"]
        panel_color = QColor(theme["panel"])
        button_alpha = 210 if settings.get("theme") != "تاریک" else 245
        button_bg = (
            f"rgba({panel_color.red()}, {panel_color.green()}, {panel_color.blue()}, {button_alpha})"
        )
        hover_bg = theme["accent_soft"]
        pressed_bg = theme["accent_pressed"]
        border = theme["border"]
        self.icon_color = color
        radius = max(4, min(10, int(settings.get("corner_radius", 6))))
        self.setWindowOpacity(max(0.55, min(1.0, int(settings.get("opacity", 88)) / 100.0)))
        self.setStyleSheet(f"""
            QWidget#floatingToolbar {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {bg}, stop:1 {theme['panel']});
                border: 1px solid {border};
                border-radius: {max(12, radius + 5)}px;
            }}
            QFrame#toolbarDivider {{ background: {border}; border: 0; border-radius: 1px; }}
            QToolButton {{ border-radius: 12px; border: 1px solid transparent; }}
            QToolButton:hover {{ border: 1px solid {theme['focus']}; background: {theme['accent_soft']}; }}
            QToolButton:pressed {{ background: {theme['accent_pressed']}; }}
        """)
        self.buttons["status"].setVisible(bool(settings.get("status_log_enabled", True)))
        for key, button in self.buttons.items():
            icon_color = theme["danger"] if key == "quit" else color
            button.setIcon(icon(button.icon_name, color=icon_color))
            if key == "quit":
                button.set_colors(theme["danger_soft"], theme["danger_soft"], theme["danger_soft"], theme["danger"])
            else:
                button.set_colors(button_bg, hover_bg, theme["accent_soft"], theme["border"])
        self._update_tooltips()
        self.adjustSize()

    def _update_tooltips(self) -> None:
        capture_name = "pause" if self.capture_active else "play"
        active_theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        capture_color = active_theme["on_accent"] if self.capture_active else active_theme["accent"]
        self.buttons["capture"].setIcon(icon(capture_name, color=capture_color))
        self.buttons["capture"].icon_name = capture_name
        if self.capture_active:
            self.buttons["capture"].set_colors(active_theme["success"], active_theme["success"], active_theme["accent_pressed"], active_theme["success"])
        else:
            self.buttons["capture"].set_colors(active_theme["accent_soft"], active_theme["panel"], active_theme["accent_soft"], active_theme["border"])
        self.buttons["capture"].setToolTip("توقف تشخیص متن" if self.capture_active else "شروع خواندن متن")
        inplace_visible = bool(getattr(self, "inplace_overlay_visible", True))
        inplace_name = "captions" if inplace_visible else "eye-off"
        inplace_color = active_theme["accent"] if inplace_visible else active_theme["muted"]
        self.buttons["inplace"].setIcon(icon(inplace_name, color=inplace_color))
        self.buttons["inplace"].icon_name = inplace_name
        if inplace_visible:
            self.buttons["inplace"].set_colors(active_theme["accent_soft"], active_theme["panel"], active_theme["accent_soft"], active_theme["focus"])
        else:
            self.buttons["inplace"].set_colors(active_theme["panel"], active_theme["accent_soft"], active_theme["accent_soft"], active_theme["border"])
        self.buttons["inplace"].setToolTip(
            "مخفی کردن ترجمه روی متن بازی" if getattr(self, "inplace_overlay_visible", True)
            else "نمایش ترجمه روی متن بازی"
        )
        mode = MODE_NAMES.get(self.settings.get("mode", "local"), "هوش مصنوعی محلی")
        self.buttons["mode"].setIcon(icon("languages", color=active_theme["accent"]))
        self.buttons["mode"].setToolTip(f"موتور فعلی: {mode} — برای تغییر کلیک کن")
        dark = self.settings.get("theme", "روشن") == "تاریک"
        theme_icon = "sun" if dark else "moon"
        theme_tip = "تغییر به حالت روشن" if dark else "تغییر به حالت تاریک"
        self.buttons["theme"].icon_name = theme_icon
        self.buttons["theme"].setIcon(icon(theme_icon, color=active_theme["warning"]))
        self.buttons["theme"].setToolTip(theme_tip)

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

    def __init__(self, screen_geometry: QRect, theme_name: str = "روشن", parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.theme = THEMES.get(theme_name, THEMES["روشن"])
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
    """On-demand, bounded status log. No polling timer or background work."""

    def __init__(self, settings: dict[str, Any] | None = None, entries=None, current_status: str = "آماده‌باش", parent=None):
        super().__init__(parent)
        self.settings = (settings or {}).copy()
        self.setWindowTitle("وضعیت و گزارش زنده")
        self.setObjectName("statusLogDialog")
        self.resize(690, 500)
        self.setMinimumSize(560, 390)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._build()
        self.apply_settings(self.settings)
        self.set_current_status(current_status)
        for timestamp, message in entries or []:
            self.append_entry(timestamp, message)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(12)

        title = QLabel("وضعیت Glass Translator")
        title.setStyleSheet("font-size: 17px; font-weight: 650;")
        layout.addWidget(title)

        self.current_status = QLabel("آماده‌باش")
        self.current_status.setObjectName("currentStatus")
        self.current_status.setWordWrap(True)
        layout.addWidget(self.current_status)

        self.log = QPlainTextEdit(self)
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(400)
        self.log.setPlaceholderText("رویدادهای تشخیص متن، دریافت تصویر و موتور ترجمه اینجا نمایش داده می‌شوند.")
        # Each appended block receives its own direction/alignment based on its
        # dominant language; RTL is the default for Persian status messages.
        self.log.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        # QPlainTextEdit's QWidget direction alone does not align its QTextDocument
        # paragraphs. Give the document an RTL default so the empty first block,
        # placeholder and newly-created paragraphs all start from the Persian edge.
        default_text_option = self.log.document().defaultTextOption()
        default_text_option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        default_text_option.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute
        )
        self.log.document().setDefaultTextOption(default_text_option)
        default_block = QTextBlockFormat()
        default_block.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        default_block.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        initial_cursor = self.log.textCursor()
        initial_cursor.setBlockFormat(default_block)
        self.log.setTextCursor(initial_cursor)
        self.log.setStyleSheet("font-family: 'Segoe UI', Consolas; font-size: 10pt;")
        layout.addWidget(self.log, 1)

        actions = QHBoxLayout()
        self.clear_button = QPushButton("پاک کردن گزارش")
        self.copy_button = QPushButton("کپی گزارش")
        self.close_button = QPushButton("بستن")
        self.clear_button.clicked.connect(self.log.clear)
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.log.toPlainText()))
        self.close_button.clicked.connect(self.hide)
        actions.addWidget(self.clear_button)
        actions.addWidget(self.copy_button)
        actions.addStretch(1)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)

    def set_current_status(self, message: str) -> None:
        self.current_status.setText(f"وضعیت فعلی: {message}")

    def append_entry(self, timestamp: str, message: str) -> None:
        line = f"[{timestamp}]  {message}"
        rtl = is_rtl_text(message)
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.log.document().isEmpty():
            cursor.insertBlock()
        block_format = QTextBlockFormat()
        block_format.setAlignment(
            (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
        )
        block_format.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
        cursor.setBlockFormat(block_format)
        cursor.insertText(line)
        # Keep the next empty paragraph RTL by default. Each completed paragraph
        # still overrides this when its message is English-dominant.
        cursor.setBlockFormat(block_format)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings.copy()
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.setStyleSheet(f"""
            QDialog#statusLogDialog {{ background: {theme['background']}; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; }}
            QLabel#currentStatus {{ background: {theme['panel']}; border: 1px solid {theme['border']};
                border-right: 3px solid {theme['accent']}; border-radius: 12px; padding: 12px 14px; font-weight: 750; }}
            QPlainTextEdit {{ background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 12px; padding: 11px; selection-background-color: {theme['accent']}; selection-color: {theme['on_accent']}; }}
            QPlainTextEdit:focus {{ border-color: {theme['accent']}; background: {theme['panel']}; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']};
                border-radius: 12px; padding: 10px 15px; font-weight: 750; }}
            QPushButton:hover {{ border-color: {theme['focus']}; background: {theme['accent_soft']}; color: {theme['accent']}; }}
            QPushButton:pressed {{ border-color: {theme['accent']}; background: {theme['accent_soft']}; }}
        """)


class SettingsDialog(QDialog):
    settings_saved = Signal(dict)
    glossary_changed = Signal(dict)
    test_connection_requested = Signal(dict)
    status_log_requested = Signal()
    nllb_download_requested = Signal()  # Fast model
    nllb_quality_download_requested = Signal()
    shortcut_requested = Signal(str)

    def __init__(
        self, settings: dict[str, Any], parent: QWidget | None = None,
        hotkey_status: dict[str, bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings.copy()
        self.hotkey_status = dict(hotkey_status or {})
        self.shortcut_buttons: dict[str, QPushButton] = {}
        self._nllb_status_refreshed = False
        self.setWindowTitle("تنظیمات Glass Translator")
        self.setObjectName("settingsDialog")
        self.setMinimumSize(900, 620)
        self.resize(1080, 710)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        # Avoid repeated paints while the control center widgets and styles are built.
        self.setUpdatesEnabled(False)
        self._build()
        self.setUpdatesEnabled(True)
        QTimer.singleShot(0, self._apply_control_center_rtl)
        self.update()
        self.mode_combo.currentIndexChanged.connect(self._clear_test_status)
        self.mode_combo.currentIndexChanged.connect(self._update_mode_fields)
        self.theme_combo.currentIndexChanged.connect(self._theme_preview_changed)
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
        page_layout.setContentsMargins(12, 14, 12, 12)
        page_layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("settingsPageTitle")
        page_layout.addWidget(heading)
        note = QLabel(description)
        note.setObjectName("secondaryInfo")
        note.setWordWrap(True)
        page_layout.addWidget(note)
        return page, page_layout

    def _add_scroll_tab(self, page: QWidget, icon_name: str, title: str) -> None:
        """Add a scrollable settings page and its matching sidebar entry."""
        scroll = QScrollArea(self.tabs)
        scroll.setObjectName("settingsScrollArea")
        scroll.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        page.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        scroll.setWidgetResizable(True)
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
        item.setSizeHint(QSize(0, 48))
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
        for scroll in self.findChildren(QScrollArea):
            scroll.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            scroll.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            page = scroll.widget()
            if page is not None:
                page.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        for group in self.findChildren(QGroupBox):
            group.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            group.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)

        # The two outer composition rows are intentionally physical LTR so GT
        # and the navigation rail remain on the left. All inner rows follow RTL.
        for row_layout in self.findChildren(QHBoxLayout):
            if row_layout.objectName() in {"settingsHeaderRow", "settingsContentRow"}:
                row_layout.setDirection(QBoxLayout.Direction.LeftToRight)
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

        # Keep visual chips and logo centered only when they contain no Persian.
        centered_non_text = {
            "settingsBrandMark", "settingsShortcutKey", "opacityValueBadge",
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
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(16)

        # Branded header: a compact control-center identity instead of a plain
        # dialog title. The accent comes from the same app-wide theme palette.
        header_card = QFrame(self)
        header_card.setObjectName("settingsHeader")
        # Keep the brand mark physically on the LEFT. The heading occupies the
        # remaining space and its Persian text is aligned to the RIGHT edge.
        header_card.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        header_layout = QHBoxLayout(header_card)
        header_layout.setObjectName("settingsHeaderRow")
        header_layout.setDirection(QBoxLayout.Direction.LeftToRight)
        header_layout.setContentsMargins(18, 14, 18, 14)
        header_layout.setSpacing(14)

        brand_mark = QLabel()
        brand_mark.setObjectName("settingsBrandMark")
        brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_mark.setFixedSize(46, 46)
        brand_mark.setAccessibleName("Glass Translator")
        brand_mark.setToolTip("Glass Translator")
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
        eyebrow = QLabel("گلس ترنسلیتر  ·  مرکز کنترل")
        eyebrow.setObjectName("settingsEyebrow")
        eyebrow.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        eyebrow.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        title = QLabel("مرکز کنترل برنامه")
        title.setObjectName("settingsTitle")
        title.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        title.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        subtitle = QLabel("تنظیم دقیق ظاهر، موتورهای ترجمه و رفتار برنامه")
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
        content_row.setObjectName("settingsContentRow")
        # Keep the navigation rail physically on the LEFT and the selected
        # page on its RIGHT. Persian text inside both areas remains RTL.
        content_row.setDirection(QBoxLayout.Direction.LeftToRight)
        content_row.setSpacing(14)

        # Navigation stays separate from the page stack. The lower shortcut
        # card makes the settings window feel like a dedicated control center.
        nav_panel = QFrame(self)
        nav_panel.setObjectName("settingsNavPanel")
        nav_column = QVBoxLayout(nav_panel)
        nav_column.setContentsMargins(10, 13, 10, 12)
        nav_column.setSpacing(9)
        nav_caption = QLabel("بخش‌های برنامه")
        nav_caption.setObjectName("settingsNavCaption")
        nav_column.addWidget(nav_caption)
        self.nav = QListWidget(nav_panel)
        self.nav.setObjectName("settingsNavigation")
        self.nav.setFixedWidth(188)
        self.nav.setIconSize(QSize(19, 19))
        self.nav.setSpacing(5)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        self.nav.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.nav.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.nav.verticalScrollBar().setSingleStep(22)
        self.nav.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        nav_column.addWidget(self.nav, 1)

        shortcut_card = QFrame(nav_panel)
        shortcut_card.setObjectName("settingsShortcutCard")
        shortcut_layout = QVBoxLayout(shortcut_card)
        shortcut_layout.setContentsMargins(11, 10, 11, 10)
        shortcut_layout.setSpacing(7)
        shortcut_title = QLabel("میانبرهای سریع")
        shortcut_title.setObjectName("settingsShortcutTitle")
        shortcut_layout.addWidget(shortcut_title)
        for shortcut, meaning in (("F10", "شروع یا توقف ترجمه"), ("F11", "توقف و نگه‌داشتن ترجمه"), ("F12", "انتخاب محدوده جدید")):
            shortcut_row = QHBoxLayout()
            shortcut_button = QPushButton(shortcut)
            shortcut_button.setObjectName("settingsShortcutKey")
            shortcut_button.setFixedWidth(48)
            shortcut_button.setFixedHeight(29)
            shortcut_button.setCursor(Qt.CursorShape.PointingHandCursor)
            registered = self.hotkey_status.get(shortcut)
            shortcut_button.setToolTip(
                "میانبر سیستمی فعال است؛ برای اجرای همین فرمان کلیک کن."
                if registered else
                "میانبر سیستمی در دسترس نیست؛ با کلیک روی این دکمه، فرمان از داخل برنامه اجرا می‌شود."
            )
            shortcut_button.clicked.connect(
                lambda _checked=False, key=shortcut: self.shortcut_requested.emit(key)
            )
            status_label = QLabel("میانبر فعال" if registered else "اجرای درون برنامه")
            status_label.setObjectName("settingsShortcutStatus")
            meaning_label = QLabel(meaning)
            meaning_label.setObjectName("settingsShortcutText")
            shortcut_row.addWidget(shortcut_button)
            shortcut_row.addWidget(meaning_label, 1)
            shortcut_row.addWidget(status_label)
            shortcut_layout.addLayout(shortcut_row)
            self.shortcut_buttons[shortcut] = shortcut_button
        nav_column.addWidget(shortcut_card)

        self.tabs = QStackedWidget(self)
        self.tabs.setObjectName("settingsPageStack")
        self.tabs.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        content_row.addWidget(nav_panel)
        content_row.addWidget(self.tabs, 1)
        outer.addLayout(content_row, 1)
        self.navigation_rows = {
            "overview": 0, "appearance": 1, "translation": 2,
            "library": 3, "advanced": 4,
        }
        self.nav.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.nav.currentRowChanged.connect(self._update_navigation_icons)
        self.nav.currentRowChanged.connect(self._on_navigation_changed)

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
        self.theme_combo.addItem("تیره", "تاریک")
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.settings.get("theme", "روشن"))))
        form.addRow("پوسته برنامه", self.theme_combo)

        self.orientation_combo = QComboBox()
        self.orientation_combo.addItem("افقی", "horizontal")
        self.orientation_combo.addItem("عمودی", "vertical")
        self.orientation_combo.setCurrentIndex(max(0, self.orientation_combo.findData(self.settings.get("toolbar_orientation", "horizontal"))))
        form.addRow("جهت نوار کنترل", self.orientation_combo)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(55, 100)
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
        opacity_layout.addWidget(self.opacity_slider, 1)
        opacity_layout.addWidget(self.opacity_value)
        form.addRow("شفافیت نوار و کادر ترجمه", opacity_wrap)

        self.radius_spin = QSpinBox()
        self.radius_spin.setRange(3, 10)
        self.radius_spin.setSuffix(" px")
        self.radius_spin.setValue(int(self.settings.get("corner_radius", 6)))
        form.addRow("گردی گوشه‌ها", self.radius_spin)

        self.font_spin = QSpinBox()
        self.font_spin.setRange(10, 30)
        self.font_spin.setSuffix(" pt")
        self.font_spin.setValue(int(self.settings.get("font_size", 16)))
        form.addRow("اندازه قلم ترجمه", self.font_spin)

        self.caption_style_combo = QComboBox()
        self.caption_style_combo.addItem("شیشه‌ای", "glass")
        self.caption_style_combo.addItem("سینمایی", "cinematic")
        self.caption_style_combo.addItem("مینیمال", "minimal")
        caption_index = self.caption_style_combo.findData(self.settings.get("caption_style", "glass"))
        self.caption_style_combo.setCurrentIndex(max(0, caption_index))
        form.addRow("سبک کادر زیرنویس", self.caption_style_combo)

        self.translation_display_seconds_spin = QSpinBox()
        self.translation_display_seconds_spin.setRange(1, 10)
        self.translation_display_seconds_spin.setSingleStep(1)
        self.translation_display_seconds_spin.setSuffix(" ثانیه")
        self.translation_display_seconds_spin.setValue(
            max(1, min(10, int(self.settings.get("translation_display_seconds", 2))))
        )
        form.addRow("حداقل زمان نمایش هر ترجمه", self.translation_display_seconds_spin)
        dwell_hint = QLabel("اگر ترجمه بعدی هنوز آماده نشده باشد، آخرین ترجمه پاک نمی‌شود و تا رسیدن ترجمه جدید روی صفحه می‌ماند.")
        dwell_hint.setObjectName("secondaryInfo")
        dwell_hint.setWordWrap(True)
        form.addRow("", dwell_hint)

        self.keep_last_translation_check = QCheckBox("با توقف (F11)، آخرین ترجمه را برای مطالعه نگه دار")
        self.keep_last_translation_check.setChecked(bool(self.settings.get("keep_last_translation_on_stop", True)))
        form.addRow("حالت مطالعه", self.keep_last_translation_check)
        hold_hint = QLabel("این گزینه به‌تنهایی برنامه را متوقف نمی‌کند؛ برای ورود به حالت مطالعه، توقف یا F11 را بزن. متن فعلی و زمان نمایش آن ثابت می‌شود. با شروع دوباره (F10)، متن تا آماده‌شدن ترجمه بعدی باقی می‌ماند؛ سپس صف ترجمه‌ها به ترتیب ادامه پیدا می‌کند.")
        hold_hint.setObjectName("secondaryInfo")
        hold_hint.setWordWrap(True)
        form.addRow("", hold_hint)

        self.replace_text_overlay_check = QCheckBox("جایگزینی زیرنویس")
        self.replace_text_overlay_check.setChecked(bool(self.settings.get("replace_text_overlay", True)))
        form.addRow("ترجمه روی زیرنویس", self.replace_text_overlay_check)
        overlay_hint = QLabel("زیرنویس اصلی پوشانده می‌شود و ترجمه جایش را می‌گیرد.")
        overlay_hint.setObjectName("secondaryInfo")
        overlay_hint.setWordWrap(True)
        form.addRow("", overlay_hint)
        appearance_layout.addWidget(appearance)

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
        preview_top.addWidget(preview_title)
        preview_top.addStretch(1)
        preview_top.addWidget(preview_tag)
        preview_layout.addLayout(preview_top)
        preview_stage = QFrame(preview_card)
        preview_stage.setObjectName("captionPreviewStage")
        stage_layout = QVBoxLayout(preview_stage)
        stage_layout.setContentsMargins(18, 15, 18, 15)
        stage_layout.setSpacing(8)
        stage_layout.addStretch(1)
        self.caption_preview_bubble = QFrame(preview_stage)
        self.caption_preview_bubble.setObjectName("captionPreviewBubble")
        bubble_layout = QVBoxLayout(self.caption_preview_bubble)
        bubble_layout.setContentsMargins(16, 11, 16, 11)
        bubble_layout.setSpacing(5)
        preview_english = QLabel("The path ahead is not always clear.")
        preview_english.setObjectName("captionPreviewEnglish")
        preview_english.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        preview_english.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_persian = QLabel("مسیر پیش رو همیشه روشن و مشخص نیست.")
        preview_persian.setObjectName("captionPreviewPersian")
        preview_persian.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bubble_layout.addWidget(preview_english)
        bubble_layout.addWidget(preview_persian)
        stage_layout.addWidget(self.caption_preview_bubble, 0, Qt.AlignmentFlag.AlignHCenter)
        stage_layout.addStretch(1)
        preview_layout.addWidget(preview_stage)
        preview_hint = QLabel("این پیش‌نمایش برای نمایش ظاهر پوسته و سبک انتخابی کادر است.")
        preview_hint.setObjectName("secondaryInfo")
        preview_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(preview_hint)
        appearance_layout.addWidget(preview_card)
        appearance_layout.addStretch(1)
        self.caption_style_combo.currentIndexChanged.connect(self._update_caption_preview)
        self._add_scroll_tab(appearance_page, "sun", "ظاهر")

        # 4. Translation engines — overview cards and one focused page per engine.
        self._build_translation_center()

        # 4. Local library / privacy
        library_page, library_layout = self._page(
            "واژه‌نامه و داده‌ها",
            "واژه‌نامه و نگهداری تاریخچه را مدیریت کن.",
        )
        library_section = QGroupBox("کتابخانه شخصی", library_page)
        library_form = self._new_form(library_section)
        glossary_button = QPushButton("مدیریت واژه‌نامه و اصطلاحات")
        glossary_button.clicked.connect(self._open_glossary)
        library_form.addRow("واژه‌نامه", glossary_button)
        self.persistent_history = QCheckBox("ذخیره تاریخچه برای اجرای بعدی برنامه")
        self.persistent_history.setChecked(bool(self.settings.get("history_persistent", False)))
        library_form.addRow("تاریخچه", self.persistent_history)
        library_layout.addWidget(library_section)
        library_layout.addStretch(1)
        self._add_scroll_tab(library_page, "history", "داده‌ها")

        # 3. Advanced capture scheduling and diagnostics are kept out of the
        # everyday performance page, but remain available without hiding options.
        advanced_page, advanced_layout = self._page(
            "عملکرد و عیب‌یابی",
            "پروفایل تشخیص، هماهنگی با پنجره بازی و تنظیم دقیق مصرف منابع را از این بخش مدیریت کن.",
        )

        ocr_section = QGroupBox("تشخیص زیرنویس و پنجره هدف", advanced_page)
        ocr_form = self._new_form(ocr_section)
        self.profile_combo = QComboBox()
        self.profile_combo.addItem("سریع · مناسب سیستم‌های قدیمی", "fast")
        self.profile_combo.addItem("متعادل · کیفیت و سرعت", "balanced")
        self.profile_combo.addItem("دقیق · پردازش سنگین‌تر", "accurate")
        profile_index = self.profile_combo.findData(self.settings.get("quality_profile", "fast"))
        self.profile_combo.setCurrentIndex(max(0, profile_index))
        ocr_form.addRow("پروفایل تشخیص متن", self.profile_combo)
        self.profile_info_label = QLabel()
        self.profile_info_label.setObjectName("secondaryInfo")
        self.profile_info_label.setWordWrap(True)
        ocr_form.addRow("جزئیات پروفایل", self.profile_info_label)
        self.follow_window_check = QCheckBox("همراهی با پنجره بازی")
        self.follow_window_check.setChecked(bool(self.settings.get("follow_target_window", True)))
        ocr_form.addRow("پنجره هدف", self.follow_window_check)
        follow_hint = QLabel("با حرکت یا تغییر اندازه بازی، محدوده انتخاب‌شده هم جابه‌جا می‌شود.")
        follow_hint.setObjectName("secondaryInfo")
        follow_hint.setWordWrap(True)
        ocr_form.addRow("نحوه ردیابی", follow_hint)
        advanced_layout.addWidget(ocr_section)

        advanced_capture = QGroupBox("زمان‌بندی و منابع پردازشی", advanced_page)
        advanced_form = self._new_form(advanced_capture)

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(200, 2000)
        self.interval_spin.setSingleStep(50)
        self.interval_spin.setSuffix(" میلی‌ثانیه")
        self.interval_spin.setValue(int(self.settings.get("scan_interval_ms", 400)))
        advanced_form.addRow("فاصله بررسی متن", self.interval_spin)

        self.stable_spin = QSpinBox()
        self.stable_spin.setRange(1, 3)
        self.stable_spin.setValue(int(self.settings.get("stable_reads", 1)))
        advanced_form.addRow("تأیید پایداری متن", self.stable_spin)

        self.ocr_cpu_threads_spin = QSpinBox()
        self.ocr_cpu_threads_spin.setRange(1, 8)
        self.ocr_cpu_threads_spin.setValue(int(self.settings.get("ocr_cpu_threads", 4)))
        advanced_form.addRow("رشته‌های پردازشی برای تشخیص متن", self.ocr_cpu_threads_spin)
        thread_hint = QLabel(
            "برای پردازنده‌های ۲ هسته‌ای و ۴ رشته‌ای، مقدار ۲ را به‌عنوان نقطه شروع امتحان کن. "
            "تعداد بیشتر همیشه سریع‌تر نیست."
        )
        thread_hint.setObjectName("secondaryInfo")
        thread_hint.setWordWrap(True)
        advanced_form.addRow("پیشنهاد سخت‌افزاری", thread_hint)

        self.ocr_cpu_note = QLabel(
            "دریافت تصویر مستقل است؛ صف فریم کوتاه می‌ماند و تصویرهای قدیمی با تصویر تازه جایگزین می‌شوند. "
            "ترتیب دیالوگ‌های شناسایی‌شده در صف ترجمه حفظ می‌شود."
        )
        self.ocr_cpu_note.setObjectName("secondaryInfo")
        self.ocr_cpu_note.setWordWrap(True)
        advanced_form.addRow("رفتار پردازش", self.ocr_cpu_note)
        advanced_layout.addWidget(advanced_capture)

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
        self.profile_combo.currentIndexChanged.connect(self._update_quality_profile_info)
        self.profile_combo.currentIndexChanged.connect(self._refresh_overview)
        self.interval_spin.valueChanged.connect(self._update_quality_profile_info)
        self.stable_spin.valueChanged.connect(self._update_quality_profile_info)
        self._update_quality_profile_info()
        self._add_scroll_tab(advanced_page, "settings", "عملکرد و عیب‌یابی")
        self.nav.setCurrentRow(0)

        footer = QFrame(self)
        footer.setObjectName("settingsFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 8, 14, 8)
        footer_layout.setSpacing(12)
        footer_note = QLabel("تغییرات پس از ذخیره در برنامه اعمال می‌شوند.")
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
        self._refresh_overview()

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
        glyph.setPixmap(icon(icon_name, color="#6677E8", size=19).pixmap(19, 19))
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
            self._create_overview_metric("میانبرهای اصلی", "F10 شروع · F11 توقف · F12 انتخاب", "zap", "overview_shortcuts_value"),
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
            ("داده‌ها و واژه‌نامه", 3, "database"),
            ("عملکرد و عیب‌یابی", 4, "settings"),
        )
        for index, (label, row, glyph_name) in enumerate(quick_actions):
            action = QPushButton(label)
            action.setObjectName("overviewQuickAction")
            action.setProperty("iconName", glyph_name)
            action.setIcon(icon(glyph_name, color="#6677E8", size=17))
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.clicked.connect(lambda _checked=False, target=row: self.nav.setCurrentRow(target))
            quick_row.addWidget(action, index // 2, index % 2)
        quick_layout.addLayout(quick_row)
        layout.addWidget(quick_frame)
        layout.addStretch(1)
        self._add_scroll_tab(page, "home", "نمای کلی")

    def _create_engine_detail_page(self, title: str, description: str) -> tuple[QWidget, QVBoxLayout]:
        page, layout = self._page(title, description)
        back = QPushButton("بازگشت به فهرست موتورهای ترجمه")
        back.setObjectName("secondaryActionButton")
        back.setIcon(icon("arrow-right", color="#6677E8", size=16))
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
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(15, 14, 15, 13)
        card_layout.setSpacing(8)
        top = QHBoxLayout()
        glyph = QLabel()
        glyph.setPixmap(icon(icon_name, color="#6677E8", size=22).pixmap(22, 22))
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
        selected_glyph.setPixmap(icon("languages", color="#6677E8", size=21).pixmap(21, 21))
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
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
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
        self.overview_theme_value.setText("تیره" if self.settings.get("theme") == "تاریک" else "روشن")
        self.overview_shortcuts_value.setText("F10 · F11 · F12")
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        for glyph, glyph_name, size in getattr(self, "overview_icon_labels", []):
            glyph.setPixmap(icon(glyph_name, color=theme["accent"], size=size).pixmap(size, size))
        if hasattr(self, "engine_overview_glyph"):
            self.engine_overview_glyph.setPixmap(icon("languages", color=theme["accent"], size=21).pixmap(21, 21))
        for button in self.findChildren(QPushButton):
            glyph_name = button.property("iconName")
            if glyph_name:
                button.setIcon(icon(str(glyph_name), color=theme["accent"], size=17))

    def _update_navigation_icons(self, current_row: int) -> None:
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        names = ("home", "sun", "languages", "history", "settings")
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

    def _update_caption_preview(self, *_args) -> None:
        if not hasattr(self, "caption_preview_bubble"):
            return
        style = str(self.caption_style_combo.currentData() or "glass")
        self.caption_preview_bubble.setProperty("captionStyle", style)
        self.caption_preview_bubble.style().unpolish(self.caption_preview_bubble)
        self.caption_preview_bubble.style().polish(self.caption_preview_bubble)
        self.caption_preview_bubble.update()

    def _theme_preview_changed(self, *_args) -> None:
        self.settings["theme"] = str(self.theme_combo.currentData() or "روشن")
        self._apply_theme_style()
        self._update_caption_preview()
        self._refresh_overview()

    def _apply_theme_style(self, *_args) -> None:
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.setStyleSheet(f"""
            QDialog#settingsDialog {{ background: {theme['background']}; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; background: transparent; }}
            QLabel#secondaryInfo {{ color: {theme['muted']}; font-weight: 400; padding: 2px 0; }}
            QFrame#settingsHeader {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {theme['panel']}, stop:0.72 {theme['panel']}, stop:1 {theme['separator']});
                border: 1px solid {theme['border']}; border-radius: 19px;
            }}
            QLabel#settingsBrandMark {{
                background: transparent; color: {theme['on_accent']};
                border: 0; border-radius: 0; padding: 0;
            }}
            QLabel#settingsEyebrow {{ color: {theme['accent']}; font-size: 8pt; font-weight: 800; letter-spacing: 1.4px; }}
            QLabel#settingsTitle {{ color: {theme['text']}; font-size: 20px; font-weight: 800; padding-top: 1px; }}
            QFrame#settingsNavPanel {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 17px; }}
            QLabel#settingsNavCaption {{ color: {theme['muted']}; font-size: 9pt; font-weight: 800; padding: 3px 7px 5px 7px; }}
            QListWidget#settingsNavigation {{ background: transparent; color: {theme['text']}; border: 0; padding: 3px; outline: 0; }}
            QListWidget#settingsNavigation QScrollBar:vertical {{ background: {theme['input']}; width: 8px; margin: 3px 1px; border-radius: 4px; }}
            QListWidget#settingsNavigation QScrollBar::handle:vertical {{ background: {theme['border']}; border: 1px solid {theme['separator']}; border-radius: 4px; min-height: 26px; margin: 1px; }}
            QListWidget#settingsNavigation QScrollBar::handle:vertical:hover {{ background: {theme['accent']}; border-color: {theme['accent']}; }}
            QListWidget#settingsNavigation QScrollBar::add-line:vertical, QListWidget#settingsNavigation QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
            QListWidget#settingsNavigation QScrollBar::add-page:vertical, QListWidget#settingsNavigation QScrollBar::sub-page:vertical {{ background: transparent; }}
            QListWidget#settingsNavigation::item {{ color: {theme['muted']}; background: transparent;
                border: 1px solid transparent; border-radius: 11px; padding: 12px 11px; margin: 3px 0; min-height: 24px; }}
            QListWidget#settingsNavigation::item:hover {{ background: {theme['separator']}; color: {theme['text']}; }}
            QListWidget#settingsNavigation::item:selected {{ background: {theme['accent_soft']}; color: {theme['accent']};
                border: 1px solid {theme['focus']}; border-right: 3px solid {theme['accent']}; font-weight: 850; }}
            QFrame#settingsShortcutCard {{ background: {theme['background']}; border: 1px solid {theme['border']}; border-radius: 13px; }}
            QLabel#settingsShortcutTitle {{ color: {theme['text']}; font-weight: 800; font-size: 9pt; }}
            QPushButton {{ text-align: right; }}
            QPushButton[controlCenterPersianText="false"] {{ text-align: left; }}
            QPushButton#settingsShortcutKey {{ text-align: center; color: {theme['accent']}; background: {theme['accent_soft']};
                border: 1px solid {theme['border']}; border-radius: 8px; font-family: 'Segoe UI'; font-size: 8pt; font-weight: 900; padding: 3px 6px; }}
            QPushButton#settingsShortcutKey:hover {{ color: {theme['on_accent']}; background: {theme['accent']}; border-color: {theme['accent']}; }}
            QPushButton#settingsShortcutKey:pressed {{ background: {theme['accent_pressed']}; border-color: {theme['accent_pressed']}; }}
            QLabel#settingsShortcutText {{ color: {theme['text']}; font-size: 8pt; }}
            QLabel#settingsShortcutStatus {{ color: {theme['muted']}; font-size: 7pt; }}
            QWidget#opacityControl {{ background: transparent; }}
            QLabel#opacityValueBadge {{ background: {theme['accent_soft']}; color: {theme['accent']};
                border: 1px solid {theme['border']}; border-radius: 9px; padding: 3px 8px; font-weight: 850; }}
            QStackedWidget#settingsPageStack {{ background: {theme['background']}; border: 0; }}
            QScrollArea#settingsScrollArea {{ background: {theme['background']}; border: 0; }}
            QScrollArea#settingsScrollArea QWidget#qt_scrollarea_viewport {{
                background: {theme['background']}; border: 0;
            }}
            QWidget#settingsPage {{ background: {theme['background']}; color: {theme['text']}; }}
            QWidget {{ outline: 0; }}
            QLabel#settingsPageTitle {{ color: {theme['text']}; font-size: 17px; font-weight: 800; }}
            QGroupBox {{ color: {theme['text']}; background: {theme['panel']}; border: 1px solid {theme['border']};
                border-radius: 15px; margin-top: 15px; padding: 20px 15px 14px 15px; font-weight: 750; }}
            QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top right; right: 17px;
                padding: 0 9px; background: {theme['background']}; }}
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
                stop:0 {theme['accent_soft']}, stop:1 {theme['panel']}); border: 1px solid {theme['border']}; border-radius: 18px; }}
            QLabel#overviewEyebrow {{ color: {theme['accent']}; font-size: 8pt; font-weight: 850; letter-spacing: 1.2px; }}
            QLabel#overviewHeroTitle {{ color: {theme['text']}; font-size: 19px; font-weight: 900; }}
            QLabel#overviewHeroSubtitle {{ color: {theme['muted']}; font-size: 9pt; }}
            QFrame#overviewMetricCard {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 15px; }}
            QLabel#overviewMetricTitle {{ color: {theme['muted']}; font-size: 9pt; font-weight: 750; }}
            QLabel#overviewMetricValue {{ color: {theme['text']}; font-size: 15px; font-weight: 900; }}
            QLabel#overviewMetricHint {{ color: {theme['muted']}; font-size: 8pt; }}
            QFrame#overviewQuickPanel, QFrame#engineTestPanel {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 15px; }}
            QLabel#overviewSectionTitle {{ color: {theme['text']}; font-weight: 850; font-size: 10pt; }}
            QPushButton#overviewQuickAction {{ text-align: right; background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 10px 12px; min-height: 24px; }}
            QPushButton#overviewQuickAction:hover {{ background: {theme['accent_soft']}; color: {theme['accent']}; border-color: {theme['focus']}; }}
            QFrame#activeEnginePanel {{ background: {theme['accent_soft']}; border: 1px solid {theme['focus']}; border-radius: 14px; }}
            QLabel#activeEngineTitle {{ color: {theme['muted']}; font-size: 8pt; font-weight: 750; }}
            QLabel#activeEngineValue {{ color: {theme['accent']}; font-size: 13px; font-weight: 900; }}
            QFrame#engineCard {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 15px; }}
            QFrame#engineCard:hover {{ border: 1px solid {theme['focus']}; }}
            QFrame#engineCard[active="true"] {{ background: {theme['accent_soft']}; border: 2px solid {theme['accent']}; }}
            QLabel#engineCardBadge {{ background: {theme['separator']}; color: {theme['muted']}; border: 1px solid {theme['border']}; border-radius: 8px; padding: 4px 8px; font-size: 8pt; font-weight: 800; }}
            QLabel#engineCardTitle {{ color: {theme['text']}; font-size: 12px; font-weight: 900; }}
            QLabel#engineCardDescription {{ color: {theme['muted']}; font-size: 8pt; }}
            QPushButton#engineCardAction {{ background: {theme['input']}; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 9px; padding: 7px 10px; min-height: 22px; font-weight: 850; }}
            QPushButton#engineCardAction:hover {{ background: {theme['accent']}; color: {theme['on_accent']}; border-color: {theme['accent']}; }}
            QPushButton#secondaryActionButton {{ background: transparent; color: {theme['accent']}; border: 1px solid {theme['border']}; border-radius: 10px; padding: 8px 12px; min-height: 21px; }}
            QPushButton#secondaryActionButton:hover {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; }}
            QLabel#engineDescriptionCard {{ background: {theme['accent_soft']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-right: 3px solid {theme['accent']}; border-radius: 11px; padding: 11px 13px; }}
            QStackedWidget#engineSettingsStack {{ background: transparent; border: 0; }}
            QFrame#settingsFooter {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 14px; }}
            QLabel#settingsFooterNote {{ color: {theme['muted']}; font-size: 9pt; }}
            QFrame#captionPreviewCard {{ background: {theme['panel']}; border: 1px solid {theme['border']}; border-radius: 15px; }}
            QLabel#captionPreviewTitle {{ font-weight: 800; font-size: 10pt; }}
            QLabel#captionPreviewTag {{ color: {theme['accent']}; font-weight: 850; font-size: 8pt; letter-spacing: 1px; }}
            QFrame#captionPreviewStage {{ background: {theme['background']}; border: 1px dashed {theme['border']}; border-radius: 12px; min-height: 118px; }}
            QFrame#captionPreviewBubble {{ background: {theme['toolbar']}; border: 1px solid {theme['focus']}; border-radius: 15px; }}
            QFrame#captionPreviewBubble[captionStyle="cinematic"] {{ background: #080B12; border: 1px solid #34435A; border-radius: 8px; }}
            QFrame#captionPreviewBubble[captionStyle="minimal"] {{ background: transparent; border: 0; border-radius: 0; }}
            QLabel#captionPreviewEnglish {{ color: {theme['muted']}; font-size: 9pt; }}
            QLabel#captionPreviewPersian {{ color: {theme['text']}; font-size: 12pt; font-weight: 800; }}
            QFrame#captionPreviewBubble[captionStyle="cinematic"] QLabel {{ color: #FFFFFF; }}
            QScrollBar:vertical {{ background: {theme['input']}; width: 10px; margin: 4px 1px; border-radius: 5px; }}
            QScrollBar::handle:vertical {{ background: {theme['border']}; border: 1px solid {theme['separator']};
                border-radius: 5px; min-height: 34px; margin: 1px; }}
            QScrollBar::handle:vertical:hover {{ background: {theme['accent']}; border-color: {theme['accent']}; }}
            QScrollBar::handle:vertical:pressed {{ background: {theme['accent_pressed']}; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: {theme['input']}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
            QSlider {{ min-height: 28px; background: transparent; }}
            QSlider::groove:horizontal {{ height: 5px; background: {theme['separator']}; border: 1px solid {theme['border']}; border-radius: 3px; }}
            QSlider::sub-page:horizontal {{ background: {theme['accent']}; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {theme['panel']}; width: 15px; height: 15px;
                margin: -5px 0; border: 2px solid {theme['accent']}; border-radius: 8px; }}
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
            QToolTip {{ background: {theme['text']}; color: {theme['background']}; border: 1px solid {theme['text']};
                padding: 8px 11px; border-radius: 8px; }}
            QLabel#connectionTestStatus {{ color: {theme['muted']}; padding: 8px 3px; }}
        """)

        # Qt's scroll-area viewport is a separate child widget. Styling the dialog
        # alone does not reliably recolor it, so update both its stylesheet and
        # palette on every live theme switch (including already-open pages).
        for scroll in self.tabs.findChildren(QScrollArea):
            viewport = scroll.viewport()
            viewport_palette = viewport.palette()
            viewport_palette.setColor(QPalette.ColorRole.Window, QColor(theme["background"]))
            viewport.setPalette(viewport_palette)
            viewport.setAutoFillBackground(True)
            page = scroll.widget()
            if page is not None:
                page_palette = page.palette()
                page_palette.setColor(QPalette.ColorRole.Window, QColor(theme["background"]))
                page.setPalette(page_palette)
                page.setAutoFillBackground(True)

        # Custom switches are painted rather than using platform-native checkboxes,
        # so they receive the same semantic colors during live theme preview.
        for switch in self.findChildren(QCheckBox):
            switch.apply_theme(theme)

        # Recolor navigation icons together with text so the selected item
        # follows the user's chosen light/dark palette immediately.
        nav_icons = ("home", "sun", "languages", "history", "settings")
        for row, name in enumerate(nav_icons):
            item = self.nav.item(row)
            if item is not None:
                item.setIcon(icon(name, color=theme["accent"] if row == self.nav.currentRow() else theme["muted"], size=18))
        self._refresh_engine_cards()
        self._refresh_overview()

    def _on_navigation_changed(self, row: int) -> None:
        # Checking local NLLB files is unnecessary while the user is on the home
        # page. Defer those filesystem checks until the translation section opens.
        if row == self.navigation_rows["translation"] and not self._nllb_status_refreshed:
            QTimer.singleShot(0, self._refresh_nllb_model_status_once)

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

    def _clear_test_status(self, *_args) -> None:
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.test_status_label.setText("تنظیمات موتور تغییر کرد؛ برای بررسی وضعیت جدید، آزمایش اتصال را اجرا کن.")
        self.test_status_label.setStyleSheet(f"color: {theme['muted']}; padding: 5px; background: transparent; border: 0;")
        self.test_connection_button.setEnabled(True)

    def _request_connection_test(self) -> None:
        settings = self.current_settings()
        self.test_status_label.setText("در حال آزمایش اتصال…")
        self.test_connection_button.setEnabled(False)
        self.test_connection_requested.emit(settings)

    def show_test_result(self, message: str, success: bool) -> None:
        self.test_status_label.setText(("✓  " if success else "✕  ") + message)
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        status_color = "#2E8B57" if success else ("#FF8D8D" if self.settings.get("theme") == "تاریک" else "#B42318")
        self.test_status_label.setStyleSheet(f"color: {status_color}; padding: 5px; background: transparent; border: 0;")
        self.test_connection_button.setEnabled(True)

    def current_settings(self) -> dict[str, Any]:
        settings = self.settings.copy()
        settings.update({
            "theme": self.theme_combo.currentData(),
            "mode": self.mode_combo.currentData(),
            "toolbar_orientation": self.orientation_combo.currentData(),
            "toolbar_style": "theme",
            "opacity": self.opacity_slider.value(),
            "corner_radius": self.radius_spin.value(),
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
        })
        return settings

    def _update_quality_profile_info(self, _index: int = -1) -> None:
        details = ocr_profile_details(self.profile_combo.currentData())
        tier_label = {"tiny": "Tiny", "small": "Small", "medium": "Medium"}[details["tier"]]
        self.profile_info_label.setText(
            f"مدل تشخیص: {tier_label} · حداکثر ضلع ورودی: {details['limit']} پیکسل · "
            f"فاصله بررسی فعلی: {self.interval_spin.value()} میلی‌ثانیه · "
            f"تأیید متن فعلی: {self.stable_spin.value()} بار. "
            "بار اول ممکن است فایل مدل انتخاب‌شده دریافت شود. پس از ذخیره، مدل OCR دوباره بارگذاری می‌شود."
        )

    def _apply_quality_profile(self, _index: int) -> None:
        details = ocr_profile_details(self.profile_combo.currentData())
        self.interval_spin.setValue(int(details["interval_ms"]))
        self.stable_spin.setValue(int(details["stable_reads"]))

    def _open_glossary(self) -> None:
        dialog = GlossaryDialog(self.settings.get("glossary", {}), self.settings.copy(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings["glossary"] = dialog.terms.copy()
            self.glossary_changed.emit(dialog.terms.copy())

    def _save(self) -> None:
        settings = self.current_settings()
        self.settings_saved.emit(settings)
        self.accept()


class HistoryDialog(QDialog):
    PAGE_SIZE = 25

    def __init__(self, history_manager, settings: dict[str, Any] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.history_manager = history_manager
        self.settings = (settings or {}).copy()
        self.offset = 0
        self.total = 0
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

    def apply_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings.copy()
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.setStyleSheet(f"""
            QDialog#historyDialog {{ background: {theme['background']}; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; }}
            QLineEdit {{ background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px; padding: 10px 13px; min-height: 25px; selection-background-color: {theme['accent']}; selection-color: {theme['on_accent']}; }}
            QLineEdit:hover {{ border-color: {theme['focus']}; }}
            QLineEdit:focus {{ background: {theme['panel']}; border: 1px solid {theme['accent']}; }}
            QScrollArea {{ background: transparent; border: 0; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px; padding: 10px 15px; font-weight: 750; }}
            QPushButton:hover {{ border-color: {theme['focus']}; background: {theme['accent_soft']}; color: {theme['accent']}; }}
            QPushButton:pressed {{ background: {theme['accent_soft']}; border-color: {theme['accent']}; }}
            QPushButton#loadMoreButton {{ background: {theme['accent']}; color: {theme['on_accent']}; border-color: {theme['accent']}; font-weight: 850; }}
            QPushButton#loadMoreButton:hover {{ background: {theme['accent_hover']}; color: {theme['on_accent']}; }}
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
        title.setStyleSheet("font-size: 19px; font-weight: 800;")
        top.addWidget(title)
        top.addStretch(1)
        self.count_label = QLabel("۰ مورد")
        self.count_label.setObjectName("secondaryInfo")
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

    def _clear_cards(self) -> None:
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
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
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

    def load_more(self) -> None:
        entries = self.history_manager.search_page(self.search.text().strip(), self.offset, self.PAGE_SIZE)
        for entry in entries:
            self._append_card(entry)
        self.offset += len(entries)
        self.load_more_button.setVisible(self.offset < self.total)
        if self.offset >= self.total:
            self.load_more_button.setText("همه موارد نمایش داده شد")
            self.load_more_button.setEnabled(False)

    def _append_card(self, entry: dict[str, Any]) -> None:
        self.cards_layout.insertWidget(max(0, self.cards_layout.count() - 1), self._make_card(entry))

    def _make_card(self, entry: dict[str, Any]) -> QWidget:
        card = QFrame()
        card.setObjectName("historyCard")
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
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
        stamp.setStyleSheet(f"color: {theme['muted']}; font-size: 9pt; background: transparent; border: 0;")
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
        layout.addLayout(top)

        content = QHBoxLayout()
        # Keep the English source column physically on the left and the Persian
        # translation column on the right regardless of the dialog's RTL shell.
        content.setDirection(QBoxLayout.Direction.LeftToRight)
        content.setSpacing(14)
        left_box = QVBoxLayout()
        original_header = QLabel("متن انگلیسی")
        original_header.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        original_header.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        original_header.setStyleSheet(f"color: {theme['muted']}; font-size: 8pt; font-weight: 650; background: transparent;")
        original = QLabel(entry["original"])
        original.setWordWrap(True)
        original.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        original.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        original.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        original.setStyleSheet(f"color: {theme['text']}; background: transparent;")
        left_box.addWidget(original_header)
        left_box.addWidget(original)

        right_box = QVBoxLayout()
        translated_header = QLabel("فارسی")
        translated_header.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        translated_header.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        translated_header.setStyleSheet(f"color: {theme['muted']}; font-size: 8pt; font-weight: 650; background: transparent;")
        translated = QLabel(entry["translated"])
        translated.setWordWrap(True)
        translated.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
        )
        translated.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        translated.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        translated.setStyleSheet(f"color: {theme['text']}; background: transparent;")
        right_box.addWidget(translated_header)
        right_box.addWidget(translated)
        content.addLayout(left_box, 1)
        content.addLayout(right_box, 1)
        layout.addLayout(content)
        return card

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


class GlossaryDialog(QDialog):
    """Small local glossary for character names, locations, items and recurring phrases."""

    def __init__(self, terms: dict[str, str] | None = None, settings: dict[str, Any] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.terms = dict(terms or {})
        self.settings = (settings or {}).copy()
        self.setObjectName("glossaryDialog")
        self.setWindowTitle("واژه‌نامه بازی")
        self.resize(540, 520)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._build()
        self._apply_theme_style()
        self._refresh()

    def _apply_theme_style(self) -> None:
        theme = THEMES.get(self.settings.get("theme", "روشن"), THEMES["روشن"])
        self.setStyleSheet(f"""
            QDialog#glossaryDialog {{ background: {theme['background']}; color: {theme['text']}; }}
            QLabel {{ color: {theme['text']}; }}
            QLineEdit, QListWidget {{ background: {theme['input']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px; padding: 10px 13px; selection-background-color: {theme['accent']}; selection-color: {theme['on_accent']}; }}
            QLineEdit:hover, QListWidget:hover {{ border-color: {theme['focus']}; }}
            QLineEdit:focus {{ background: {theme['panel']}; border: 1px solid {theme['accent']}; }}
            QListWidget::item {{ padding: 9px 10px; border-radius: 8px; margin: 2px; }}
            QListWidget::item:selected {{ background: {theme['accent_soft']}; color: {theme['accent']}; }}
            QPushButton {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']}; border-radius: 12px; padding: 10px 15px; font-weight: 750; }}
            QPushButton:hover {{ background: {theme['accent_soft']}; border-color: {theme['focus']}; color: {theme['accent']}; }}
            QPushButton:pressed {{ border-color: {theme['accent']}; background: {theme['accent_soft']}; }}
        """)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        intro = QLabel("برای یکدست‌ماندن ترجمه، معادل ثابت نام‌ها و اصطلاحات را وارد کن.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.english_input = QLineEdit()
        self.english_input.setPlaceholderText("عبارت انگلیسی، مثل: Sites of Grace")
        self.english_input.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.english_input.setAlignment(Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.english_input)

        self.persian_input = QLineEdit()
        self.persian_input.setPlaceholderText("معادل فارسی، مثل: مکان‌های لطف")
        layout.addWidget(self.persian_input)

        row = QHBoxLayout()
        add_button = QPushButton("افزودن یا به‌روزرسانی")
        add_button.clicked.connect(self._add_term)
        row.addWidget(add_button)
        remove_button = QPushButton("حذف مورد انتخاب‌شده")
        remove_button.clicked.connect(self._remove_selected)
        row.addWidget(remove_button)
        layout.addLayout(row)

        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._load_selected)
        layout.addWidget(self.list_widget, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("ذخیره واژه‌نامه")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("لغو")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _refresh(self) -> None:
        self.list_widget.clear()
        for english, persian in sorted(self.terms.items(), key=lambda item: item[0].casefold()):
            item = QListWidgetItem(f"{english}  →  {persian}")
            item.setData(Qt.ItemDataRole.UserRole, english)
            self.list_widget.addItem(item)

    def _add_term(self) -> None:
        english = self.english_input.text().strip()
        persian = self.persian_input.text().strip()
        if not english or not persian:
            QMessageBox.information(self, "واژه‌نامه", "هر دو فیلد انگلیسی و فارسی باید تکمیل شوند.")
            return
        self.terms[english] = persian
        self.english_input.clear()
        self.persian_input.clear()
        self._refresh()

    def _remove_selected(self) -> None:
        item = self.list_widget.currentItem()
        if item is not None:
            english = item.data(Qt.ItemDataRole.UserRole)
            self.terms.pop(english, None)
            self._refresh()

    def _load_selected(self, item: QListWidgetItem) -> None:
        english = item.data(Qt.ItemDataRole.UserRole)
        self.english_input.setText(english or "")
        self.persian_input.setText(self.terms.get(english, ""))
