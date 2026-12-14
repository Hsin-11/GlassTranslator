"""Source-level contract for Windows global shortcut registration."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOTKEY_SOURCE = ROOT / "glass_translator" / "platform" / "global_hotkey.py"
APP_SOURCE = ROOT / "glass_translator" / "app.py"


class GlobalHotkeyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hotkey_text = HOTKEY_SOURCE.read_text(encoding="utf-8")
        cls.hotkey_tree = ast.parse(cls.hotkey_text)
        cls.app_text = APP_SOURCE.read_text(encoding="utf-8")
        cls.app_tree = ast.parse(cls.app_text)

    def test_f10_and_f11_use_register_hotkey_but_reserved_f12_does_not(self):
        self.assertIn('"F10": (0x4754, 0x79)', self.hotkey_text)
        self.assertIn('"F11": (0x4755, 0x7A)', self.hotkey_text)
        self.assertNotIn('"F12": (0x4756, 0x7B)', self.hotkey_text)
        self.assertIn("RegisterHotKey", self.hotkey_text)
        self.assertIn("UnregisterHotKey", self.hotkey_text)

    def test_f12_uses_low_level_keyboard_hook_and_has_release_cleanup(self):
        self.assertIn("WH_KEYBOARD_LL = 13", self.hotkey_text)
        self.assertIn("def _register_f12_hook(self)", self.hotkey_text)
        self.assertIn("SetWindowsHookExW", self.hotkey_text)
        self.assertIn("def _low_level_keyboard_proc", self.hotkey_text)
        self.assertIn("UnhookWindowsHookEx", self.hotkey_text)
        self.assertIn('self._registered_keys["F12"] = self.VK_F12', self.hotkey_text)

    def test_f12_is_debounced_until_key_release(self):
        self.assertIn("self._f12_is_down", self.hotkey_text)
        self.assertIn("self.WM_KEYUP", self.hotkey_text)
        self.assertIn("self.WM_SYSKEYUP", self.hotkey_text)

    def test_registration_status_is_reported_per_key(self):
        self.assertIn("def registered_keys", self.hotkey_text)
        self.assertIn("def status(self)", self.hotkey_text)
        self.assertIn('STATUS_KEYS = ("F10", "F11", "F12")', self.hotkey_text)

    def test_app_routes_each_shortcut_to_the_correct_action_and_has_f12_fallback(self):
        app_class = next(
            node for node in self.app_tree.body
            if isinstance(node, ast.ClassDef) and node.name == "AppController"
        )
        methods = {
            node.name: node for node in app_class.body
            if isinstance(node, ast.FunctionDef)
        }
        init_source = ast.get_source_segment(self.app_text, methods["__init__"]) or ""
        handler_source = ast.get_source_segment(self.app_text, methods["_handle_shortcut_action"]) or ""
        self.assertIn('"F10": self.toggle_capture', init_source)
        self.assertIn('"F11": self.stop_capture', init_source)
        self.assertIn('_handle_shortcut_action("F12")', init_source)
        self.assertIn("QShortcut(QKeySequence(Qt.Key.Key_F12)", init_source)
        self.assertIn("Qt.ShortcutContext.ApplicationShortcut", init_source)
        self.assertIn('normalized == "F10"', handler_source)
        self.assertIn('normalized == "F11"', handler_source)
        self.assertIn('normalized == "F12"', handler_source)
        self.assertIn("self.select_region()", handler_source)

    def test_control_center_shortcut_buttons_are_connected_to_app_actions(self):
        self.assertIn("dialog.shortcut_requested.connect(self._handle_shortcut_action)", self.app_text)
        self.assertIn("hotkey_status=self.global_hotkey.status()", self.app_text)


if __name__ == "__main__":
    unittest.main()
