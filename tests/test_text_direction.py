from __future__ import annotations

import unittest

from glass_translator.core.text_direction import is_rtl_text


class TextDirectionTests(unittest.TestCase):
    def test_persian_text_is_right_to_left(self):
        self.assertTrue(is_rtl_text("تاریخچه ترجمه‌ها"))

    def test_english_text_is_left_to_right(self):
        self.assertFalse(is_rtl_text("NLLB worker started successfully"))

    def test_persian_diagnostic_with_technical_tokens_remains_rtl(self):
        self.assertTrue(is_rtl_text("کارایی زنده · Capture 12.6 FPS · صف فریم 3"))

    def test_empty_and_numeric_text_default_to_ltr(self):
        self.assertFalse(is_rtl_text(""))
        self.assertFalse(is_rtl_text("[10:45:22]  1280 x 720"))


if __name__ == "__main__":
    unittest.main()
