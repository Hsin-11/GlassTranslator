from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP_SOURCE_PATH = ROOT / "glass_translator" / "app.py"


class CaptionDisplayContractsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = APP_SOURCE_PATH.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        controller = next(
            node for node in cls.tree.body
            if isinstance(node, ast.ClassDef) and node.name == "AppController"
        )
        cls.methods = {
            node.name: node for node in controller.body if isinstance(node, ast.FunctionDef)
        }

    def source_for(self, method_name: str) -> str:
        return ast.get_source_segment(self.source, self.methods[method_name]) or ""

    def test_stop_hold_uses_completed_caption_not_widget_visibility(self):
        source = self.source_for("stop_capture")
        self.assertIn("self.current_display_item.translated", source)
        self.assertNotIn("self.text_replacement_overlay.isVisible()", source)
        self.assertIn("self._show_inplace_translation()", source)

    def test_capture_safety_guard_does_not_hide_caption_after_capture_stops(self):
        source = self.source_for("_ensure_capture_safe_overlay")
        self.assertIn("not worker.is_active", source)

    def test_last_caption_is_preserved_when_display_queue_is_empty(self):
        source = self.source_for("_advance_translation_display")
        self.assertIn("if self.current_display_item is not None", source)
        self.assertIn("منتظر ترجمه بعدی", source)
        self.assertNotIn("self.current_display_item = None", source)

    def test_new_translation_advances_an_expired_last_caption(self):
        source = self.source_for("_on_translation_result")
        self.assertIn("not self.translation_display_timer.isActive()", source)


if __name__ == "__main__":
    unittest.main()
