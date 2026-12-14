from __future__ import annotations

import unittest
from unittest.mock import patch

from glass_translator.core.window_tracking import (
    WindowRegionAnchor,
    choose_capture_bounds,
    clamp_region,
    crop_rect_for_region,
    region_from_relative,
    should_confirm_wgc_after_timeout,
)


class WindowTrackingTests(unittest.TestCase):
    def test_region_follows_normalized_client_coordinates(self):
        relative = (0.2, 0.7, 0.6, 0.1)
        first = region_from_relative((100, 100, 800, 600), relative)
        second = region_from_relative((300, 250, 1200, 900), relative)
        self.assertEqual(first, {"left": 260, "top": 520, "width": 480, "height": 60})
        self.assertEqual(second, {"left": 540, "top": 880, "width": 720, "height": 90})

    def test_clamp_region_intersects_bounds(self):
        result = clamp_region(
            {"left": 90, "top": 90, "width": 50, "height": 40},
            (100, 100, 300, 200),
        )
        self.assertEqual(result, {"left": 100, "top": 100, "width": 40, "height": 30})

    def test_choose_capture_bounds_matches_frame_aspect(self):
        client = (110, 130, 1000, 700)
        window = (100, 100, 1020, 760)
        self.assertEqual(choose_capture_bounds(1000, 700, client, window), client)
        self.assertEqual(choose_capture_bounds(1020, 760, client, window), window)

    def test_crop_maps_desktop_rectangle_into_wgc_frame(self):
        crop = crop_rect_for_region(
            {"left": 300, "top": 250, "width": 400, "height": 100},
            (1920, 1080),
            (100, 50, 1600, 900),
        )
        self.assertEqual(crop, (240, 240, 480, 120))


    def test_region_mapping_supports_negative_virtual_desktop_origin(self):
        result = region_from_relative((-1920, 0, 1920, 1080), (0.5, 0.8, 0.4, 0.1))
        self.assertEqual(result, {"left": -960, "top": 864, "width": 768, "height": 108})

    def test_foreground_window_detection_matches_target_root(self):
        import ctypes

        class FakeFunction:
            def __init__(self, callback):
                self.callback = callback
                self.argtypes = None
                self.restype = None

            def __call__(self, *args):
                return self.callback(*args)

        class FakeUser32:
            def __init__(self, foreground_hwnd=100, foreground_pid=200):
                self.GetForegroundWindow = FakeFunction(lambda: foreground_hwnd)
                self.GetAncestor = FakeFunction(lambda hwnd, _flag: hwnd)

                def get_pid(hwnd, output):
                    output._obj.value = foreground_pid
                    return 1

                self.GetWindowThreadProcessId = FakeFunction(get_pid)

        target = WindowRegionAnchor(hwnd=100, relative=(0.1, 0.8, 0.8, 0.1))
        same_window_api = FakeUser32(foreground_hwnd=100, foreground_pid=200)
        with patch("glass_translator.core.window_tracking.sys.platform", "win32"), patch.object(
            ctypes, "WinDLL", return_value=same_window_api, create=True
        ), patch("glass_translator.core.window_tracking.os.getpid", return_value=999):
            self.assertTrue(target.is_foreground())

        background_api = FakeUser32(foreground_hwnd=300, foreground_pid=400)
        with patch("glass_translator.core.window_tracking.sys.platform", "win32"), patch.object(
            ctypes, "WinDLL", return_value=background_api, create=True
        ), patch("glass_translator.core.window_tracking.os.getpid", return_value=999):
            self.assertFalse(target.is_foreground())

    def test_own_toolbar_process_does_not_pause_target_capture(self):
        import ctypes
        import os

        class FakeFunction:
            def __init__(self, callback):
                self.callback = callback
                self.argtypes = None
                self.restype = None

            def __call__(self, *args):
                return self.callback(*args)

        class FakeUser32:
            GetForegroundWindow = FakeFunction(lambda: 500)
            GetAncestor = FakeFunction(lambda hwnd, _flag: hwnd)

            @staticmethod
            def _pid(hwnd, output):
                output._obj.value = os.getpid()
                return 1

            GetWindowThreadProcessId = FakeFunction(_pid)

        target = WindowRegionAnchor(hwnd=100, relative=(0.1, 0.8, 0.8, 0.1))
        with patch("glass_translator.core.window_tracking.sys.platform", "win32"), patch.object(
            ctypes, "WinDLL", return_value=FakeUser32(), create=True
        ):
            self.assertTrue(target.is_foreground())


    def test_static_wgc_frame_can_be_reused_for_due_stability_check(self):
        self.assertFalse(should_confirm_wgc_after_timeout(None, 5.0))
        self.assertFalse(should_confirm_wgc_after_timeout(6.0, 5.9))
        self.assertTrue(should_confirm_wgc_after_timeout(6.0, 6.0))
        self.assertTrue(should_confirm_wgc_after_timeout(6.0, 6.1))


    def test_foreground_detection_fails_closed_on_win32_api_error(self):
        import ctypes

        target = WindowRegionAnchor(hwnd=100, relative=(0.1, 0.8, 0.8, 0.1))
        with patch("glass_translator.core.window_tracking.sys.platform", "win32"), patch.object(
            ctypes, "WinDLL", side_effect=OSError("user32 unavailable"), create=True
        ):
            self.assertFalse(target.is_foreground())

    def test_crop_rejects_regions_outside_frame(self):
        self.assertIsNone(
            crop_rect_for_region(
                {"left": 500, "top": 500, "width": 20, "height": 20},
                (100, 100),
                (0, 0, 1000, 1000),
            )
        )


if __name__ == "__main__":
    unittest.main()
