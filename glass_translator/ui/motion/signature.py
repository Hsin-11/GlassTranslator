"""Lightweight Qt motion primitives used by the control center only."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRect, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import QListWidget, QWidget

from glass_translator.ui.design_system.tokens import SIGNATURE_MOTION, SIGNATURE_SURFACES


class AuroraBackdrop(QWidget):
    """Low-cost animated ambient light layer; never intercepts user input."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("signatureAuroraBackdrop")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._phase = 0.0
        self._colors = [QColor("#55BFE8"), QColor("#6578D8"), QColor("#55D5C4")]
        self._ambient_alpha = SIGNATURE_SURFACES["ambient_alpha_dark"]
        self._theme_animation = QVariantAnimation(self)
        self._theme_animation.setStartValue(0.0)
        self._theme_animation.setEndValue(1.0)
        self._theme_animation.setDuration(SIGNATURE_MOTION["theme_transition"])
        self._theme_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._theme_animation.valueChanged.connect(self._blend_theme)
        self._from_colors = list(self._colors)
        self._target_colors = list(self._colors)
        self._from_alpha = self._ambient_alpha
        self._target_alpha = self._ambient_alpha
        self._ambient_timer = QTimer(self)
        # Ambient gradients are decorative, not a live meter. 12.5 FPS is
        # sufficient and substantially cheaper on integrated/low-power GPUs.
        self._ambient_timer.setInterval(80)
        self._ambient_timer.timeout.connect(self._advance_phase)
        self._motion_requested = False

    def set_theme(self, theme_name: str, theme: dict[str, str]) -> None:
        accent = QColor(theme.get("accent", "#55BFE8"))
        if theme_name == "اورورا":
            colors = [accent, QColor("#4F86D9"), QColor("#55D4C4")]
            alpha = SIGNATURE_SURFACES["ambient_alpha_aurora"]
        elif theme_name == "روشن":
            colors = [accent, QColor("#8CB8E8"), QColor("#8BD8D0")]
            alpha = SIGNATURE_SURFACES["ambient_alpha_light"]
        else:
            colors = [accent, QColor("#4E82A8"), QColor("#4A6D91")]
            alpha = SIGNATURE_SURFACES["ambient_alpha_dark"]
        self._from_colors = [QColor(color) for color in self._colors]
        self._target_colors = [QColor(color) for color in colors]
        self._from_alpha = self._ambient_alpha
        self._target_alpha = alpha
        self._theme_animation.stop()
        if not self.isVisible():
            self._colors = [QColor(color) for color in self._target_colors]
            self._ambient_alpha = self._target_alpha
            self.update()
            return
        self._theme_animation.start()

    def _blend_theme(self, value) -> None:
        progress = max(0.0, min(1.0, float(value)))
        blended = []
        for start, end in zip(self._from_colors, self._target_colors):
            color = QColor.fromRgbF(
                start.redF() + (end.redF() - start.redF()) * progress,
                start.greenF() + (end.greenF() - start.greenF()) * progress,
                start.blueF() + (end.blueF() - start.blueF()) * progress,
            )
            blended.append(color)
        self._colors = blended
        self._ambient_alpha = round(
            self._from_alpha + (self._target_alpha - self._from_alpha) * progress
        )
        self.update()

    def _advance_phase(self) -> None:
        self._phase = (self._phase + 0.00115) % 1.0
        self.update()

    def set_motion_enabled(self, enabled: bool) -> None:
        self._motion_requested = bool(enabled)
        if self._motion_requested and self.isVisible():
            if not self._ambient_timer.isActive():
                self._ambient_timer.start()
        else:
            self._ambient_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.set_motion_enabled(self._motion_requested)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.set_motion_enabled(False)
        self._theme_animation.stop()
        self._colors = [QColor(color) for color in self._target_colors]
        self._ambient_alpha = self._target_alpha
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._ambient_alpha <= 0 or self.width() <= 0 or self.height() <= 0:
            return
        painter = QPainter(self)
        # The backdrop only fills rectangles with radial gradients; antialiasing
        # adds no visual value here and costs extra work on large windows.
        width = float(self.width())
        height = float(self.height())
        phase = self._phase * math.tau
        centers = (
            QPointF(width * (0.18 + 0.10 * math.sin(phase)), height * (0.22 + 0.08 * math.cos(phase))),
            QPointF(width * (0.78 + 0.09 * math.cos(phase + 1.7)), height * (0.34 + 0.10 * math.sin(phase + 1.7))),
            QPointF(width * (0.52 + 0.08 * math.sin(phase + 3.1)), height * (0.88 + 0.05 * math.cos(phase + 3.1))),
        )
        radius = max(width, height) * 0.62
        for center, color, strength in zip(centers, self._colors, (1.0, 0.78, 0.62)):
            gradient = QRadialGradient(center, radius)
            core = QColor(color)
            core.setAlpha(round(self._ambient_alpha * strength))
            edge = QColor(color)
            edge.setAlpha(0)
            gradient.setColorAt(0.0, core)
            gradient.setColorAt(0.58, QColor(core.red(), core.green(), core.blue(), round(core.alpha() * 0.28)))
            gradient.setColorAt(1.0, edge)
            painter.fillRect(self.rect(), QBrush(gradient))
        painter.end()


class SignatureNavigationList(QListWidget):
    """Sidebar list with a smoothly travelling active-page light rail."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._accent = QColor("#8DE4F4")
        self._indicator_rect = QRect()
        self._indicator_animation = QVariantAnimation(self)
        self._indicator_animation.setDuration(SIGNATURE_MOTION["navigation"])
        self._indicator_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._indicator_animation.valueChanged.connect(self._on_indicator_value)
        self.currentRowChanged.connect(self._animate_indicator)
        self.verticalScrollBar().valueChanged.connect(self._sync_indicator)

    def set_accent(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.viewport().update()

    def _on_indicator_value(self, value) -> None:
        self._indicator_rect = QRect(value)
        self.viewport().update()

    def _animate_indicator(self, row: int) -> None:
        if row < 0 or self.item(row) is None:
            self._indicator_animation.stop()
            self._indicator_rect = QRect()
            self.viewport().update()
            return
        target = self._target_indicator_rect(row)
        if not target.isValid():
            return
        if not self.isVisible() or not self._indicator_rect.isValid():
            self._indicator_rect = target
            self.viewport().update()
            return
        self._indicator_animation.stop()
        self._indicator_animation.setStartValue(QRect(self._indicator_rect))
        self._indicator_animation.setEndValue(QRect(target))
        self._indicator_animation.start()

    def _target_indicator_rect(self, row: int) -> QRect:
        item = self.item(row)
        if item is None:
            return QRect()
        target = self.visualItemRect(item)
        if target.isEmpty():
            return QRect()
        target = target.adjusted(4, 7, -4, -7)
        target.setLeft(4)
        target.setWidth(3)
        return target

    def _sync_indicator(self, *_args) -> None:
        row = self.currentRow()
        target = self._target_indicator_rect(row)
        if target.isValid():
            self._indicator_animation.stop()
            self._indicator_rect = target
            self.viewport().update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_indicator()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_indicator()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self._indicator_rect.isValid() or self.currentRow() < 0:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        glow = QColor(self._accent)
        glow.setAlpha(42)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawRoundedRect(self._indicator_rect.adjusted(-2, -2, 2, 2), 3, 3)
        painter.setBrush(self._accent)
        painter.drawRoundedRect(self._indicator_rect, 2, 2)
        painter.end()
