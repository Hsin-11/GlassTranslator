"""Reusable Qt stylesheet fragments for consistent desktop controls."""

from __future__ import annotations

from glass_translator.ui.design_system.tokens import CONTROL, RADIUS, TYPOGRAPHY


def shared_widget_stylesheet(theme: dict[str, str]) -> str:
    """Return shared interaction styling for standalone and embedded views.

    Page-specific QSS is appended after this fragment so specialised controls
    can keep their existing object-name treatments while inheriting the same
    base states, focus rules, spacing and semantic colors.
    """
    return f"""
        QWidget {{
            color: {theme['text']};
            selection-background-color: {theme['accent']};
            selection-color: {theme['on_accent']};
        }}
        QPushButton {{
            background: {theme['panel']}; color: {theme['text']};
            border: 1px solid {theme['border']};
            border-radius: {RADIUS['control']}px;
            padding: 8px 13px; min-height: {CONTROL['button_min_height']}px;
            font-size: {TYPOGRAPHY['body_compact']}pt; font-weight: 650;
        }}
        QPushButton:hover {{
            background: {theme['accent_soft']}; color: {theme['accent']};
            border-color: {theme['focus']};
        }}
        QPushButton:pressed {{
            background: {theme['accent_pressed']};
            color: {theme['on_accent']}; border-color: {theme['accent_pressed']};
        }}
        QPushButton:disabled {{
            background: {theme['input']}; color: {theme['muted']};
            border-color: {theme['separator']};
        }}
        QPushButton:focus {{ border: 1px solid {theme['focus']}; }}
        QLineEdit, QComboBox, QSpinBox, QAbstractSpinBox, QPlainTextEdit {{
            background: {theme['input']}; color: {theme['text']};
            border: 1px solid {theme['border']};
            border-radius: {RADIUS['control']}px;
            padding: 8px 11px; min-height: {CONTROL['input_min_height']}px;
            selection-background-color: {theme['accent']};
            selection-color: {theme['on_accent']};
        }}
        QLineEdit:hover, QComboBox:hover, QSpinBox:hover,
        QAbstractSpinBox:hover, QPlainTextEdit:hover {{
            border-color: {theme['focus']};
        }}
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
        QAbstractSpinBox:focus, QPlainTextEdit:focus {{
            background: {theme['panel']}; border: 1px solid {theme['accent']};
        }}
        QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
        QAbstractSpinBox:disabled, QPlainTextEdit:disabled {{
            color: {theme['muted']}; background: {theme['separator']};
        }}
        QComboBox QAbstractItemView {{
            background: {theme['panel']}; color: {theme['text']};
            border: 1px solid {theme['border']}; outline: 0;
            selection-background-color: {theme['accent_soft']};
            selection-color: {theme['accent']}; padding: 5px;
        }}
        QProgressBar {{
            background: {theme['input']}; color: {theme['text']};
            border: 1px solid {theme['border']}; border-radius: 8px;
            text-align: center; min-height: 14px; padding: 1px;
        }}
        QProgressBar::chunk {{
            background: {theme['accent']}; border-radius: 7px;
        }}
        QSlider {{ min-height: 28px; background: transparent; }}
        QSlider::groove:horizontal {{
            height: {CONTROL['slider_track']}px; background: {theme['separator']};
            border: 1px solid {theme['border']}; border-radius: 3px;
        }}
        QSlider::sub-page:horizontal {{
            background: {theme['accent']}; border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            background: {theme['panel']};
            width: {CONTROL['slider_thumb']}px; height: {CONTROL['slider_thumb']}px;
            margin: -6px 0; border: 2px solid {theme['accent']}; border-radius: 8px;
        }}
        QSlider::handle:horizontal:hover {{
            background: {theme['accent_soft']}; border-color: {theme['accent_hover']};
        }}
        QSlider::handle:horizontal:pressed {{
            background: {theme['accent']}; border-color: {theme['accent_pressed']};
        }}
        QSlider::handle:horizontal:disabled {{
            background: {theme['separator']}; border-color: {theme['muted']};
        }}
        QScrollBar:vertical {{
            background: {theme['input']}; width: 8px; margin: 3px 1px; border-radius: 4px;
        }}
        QScrollBar::handle:vertical {{
            background: {theme['border']}; border-radius: 4px; min-height: 28px; margin: 1px;
        }}
        QScrollBar::handle:vertical:hover {{ background: {theme['accent']}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0; border: 0; background: transparent;
        }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QScrollBar:horizontal {{
            background: {theme['input']}; height: 8px; margin: 1px 3px; border-radius: 4px;
        }}
        QScrollBar::handle:horizontal {{
            background: {theme['border']}; border-radius: 4px; min-width: 28px; margin: 1px;
        }}
        QScrollBar::handle:horizontal:hover {{ background: {theme['accent']}; }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
            width: 0; border: 0; background: transparent;
        }}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
        QMenu {{
            background: {theme['panel']}; color: {theme['text']};
            border: 1px solid {theme['border']}; border-radius: {RADIUS['control']}px;
            padding: 5px;
        }}
        QMenu::item {{ padding: 7px 22px; border-radius: 7px; }}
        QMenu::item:selected {{ background: {theme['accent_soft']}; color: {theme['accent']}; }}
        QMenu::item:disabled {{ color: {theme['muted']}; }}
        QToolTip {{
            background: {theme['text']}; color: {theme['background']};
            border: 1px solid {theme['text']}; padding: 7px 10px;
            border-radius: {RADIUS['chip']}px;
        }}
    """
