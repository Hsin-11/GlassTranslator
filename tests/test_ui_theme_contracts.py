"""Source-level regression checks for the custom Qt settings controls.

These checks intentionally do not import PySide6, so the UI contract is also
validated in lightweight CI environments where the GUI dependency is absent.
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI_SOURCE = ROOT / "glass_translator" / "ui" / "main_window.py"


class SettingsUiThemeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = UI_SOURCE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_custom_switch_has_full_widget_hit_area(self):
        checkbox = next(
            node for node in self.tree.body
            if isinstance(node, ast.ClassDef) and node.name == "QCheckBox"
        )
        methods = {node.name: node for node in checkbox.body if isinstance(node, ast.FunctionDef)}
        self.assertIn("hitButton", methods)
        hit_button_source = ast.get_source_segment(self.source, methods["hitButton"])
        self.assertIsNotNone(hit_button_source)
        self.assertIn("self.rect().contains(position)", hit_button_source)

    def test_settings_pages_have_explicit_theme_background(self):
        self.assertIn('page.setObjectName("settingsPage")', self.source)
        self.assertIn('QWidget#settingsPage {{ background: {theme[\'background\']}; color: {theme[\'text\']}; }}', self.source)
        self.assertIn('QScrollArea#settingsScrollArea QWidget#qt_scrollarea_viewport', self.source)
        self.assertIn('QPalette.ColorRole.Window', self.source)

    def test_opacity_slider_uses_compact_visible_handle_and_theme_badge(self):
        self.assertIn('self.opacity_value.setObjectName("opacityValueBadge")', self.source)
        self.assertIn("QLabel#opacityValueBadge {{ background: {theme['accent_soft']};", self.source)
        self.assertIn("QSlider::handle:horizontal {{ background: {theme['panel']}; width: 15px; height: 15px;", self.source)

    def test_scrollbars_use_palette_aware_track_and_hover_states(self):
        self.assertIn("QScrollBar:vertical {{ background: {theme['input']};", self.source)
        self.assertIn("QScrollBar::handle:vertical:hover {{ background: {theme['accent']};", self.source)
        self.assertIn("QScrollBar:horizontal {{ background: {theme['input']};", self.source)
        self.assertIn("QScrollBar::handle:horizontal:hover {{ background: {theme['accent']};", self.source)


if __name__ == "__main__":
    unittest.main()
