from __future__ import annotations

import unittest

from glass_translator.core.overlay_geometry import calculate_replacement_geometry, rects_close


class OverlayGeometryTests(unittest.TestCase):
    def test_translation_box_centers_over_source_and_stays_inside_region(self):
        region = {"left": 100, "top": 200, "width": 800, "height": 180}
        text_box = {"x": 250, "y": 90, "width": 300, "height": 28}
        result = calculate_replacement_geometry(region, text_box, 520, 42)
        self.assertIsNotNone(result)
        self.assertLessEqual(result["left"], 100 + 250 + 150)
        self.assertGreaterEqual(result["left"] + result["width"], 100 + 250 + 150)
        self.assertGreaterEqual(result["left"], region["left"])
        self.assertGreaterEqual(result["top"], region["top"])
        self.assertLessEqual(result["left"] + result["width"], region["left"] + region["width"])
        self.assertLessEqual(result["top"] + result["height"], region["top"] + region["height"])

    def test_overlay_expansion_is_clamped_to_selected_region(self):
        region = {"left": 0, "top": 0, "width": 180, "height": 52}
        text_box = {"x": 65, "y": 15, "width": 40, "height": 20}
        result = calculate_replacement_geometry(region, text_box, 900, 200)
        self.assertEqual(result["width"], 172)
        self.assertEqual(result["height"], 44)

    def test_invalid_or_outside_ocr_box_is_rejected(self):
        region = {"left": 10, "top": 10, "width": 100, "height": 40}
        self.assertIsNone(calculate_replacement_geometry(region, {"x": 150, "y": 5, "width": 20, "height": 20}, 90, 30))
        self.assertIsNone(calculate_replacement_geometry(region, {"x": 1, "y": 1, "width": -5, "height": 4}, 90, 30))

    def test_rects_close_ignores_small_ocr_jitter(self):
        first = {"x": 10, "y": 10, "width": 100, "height": 20}
        second = {"x": 15, "y": 12, "width": 105, "height": 23}
        self.assertTrue(rects_close(first, second, threshold=7))
        self.assertFalse(rects_close(first, second, threshold=2))


if __name__ == "__main__":
    unittest.main()
