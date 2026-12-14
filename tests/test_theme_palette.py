from __future__ import annotations

import unittest

from glass_translator.config import THEMES


class ThemePaletteTests(unittest.TestCase):
    REQUIRED_COLORS = {
        "background", "panel", "input", "text", "muted", "border", "separator",
        "toolbar", "accent", "accent_hover", "accent_pressed", "accent_soft",
        "on_accent", "focus", "success", "success_soft", "warning", "warning_soft",
        "danger", "danger_soft",
    }

    @staticmethod
    def _luminance(color: str) -> float:
        channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    @classmethod
    def _contrast(cls, first: str, second: str) -> float:
        a, b = cls._luminance(first), cls._luminance(second)
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)

    def test_both_themes_define_the_complete_semantic_palette(self):
        self.assertEqual(set(THEMES), {"روشن", "تاریک"})
        for name, theme in THEMES.items():
            with self.subTest(theme=name):
                self.assertTrue(self.REQUIRED_COLORS.issubset(theme))

    def test_accent_foreground_and_soft_accent_have_readable_contrast(self):
        for name, theme in THEMES.items():
            with self.subTest(theme=name):
                self.assertGreaterEqual(self._contrast(theme["accent"], theme["on_accent"]), 4.5)
                self.assertGreaterEqual(self._contrast(theme["accent"], theme["accent_soft"]), 4.5)


if __name__ == "__main__":
    unittest.main()
