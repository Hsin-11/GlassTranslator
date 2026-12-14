from __future__ import annotations

import unittest
from glass_translator.ocr.utils import (
    capture_timing_profile, extract_text_layout, frame_change_score, frame_change_detected,
    make_frame_thumbnail, model_tier, sort_and_join, settled_ocr_interval,
    capture_restart_backoff, enqueue_fresh_frame,
    resolve_ocr_threads, configure_ocr_thread_environment, detection_limit_for_profile,
    normalize_ocr_profile, ocr_profile_details, recommended_ocr_threads,
)


class OCRHelperTests(unittest.TestCase):

    def test_ocr_threads_are_clamped_to_requested_and_available_cpus(self):
        self.assertEqual(resolve_ocr_threads(6, logical_cpus=2), 2)
        self.assertEqual(resolve_ocr_threads(3, logical_cpus=8), 3)
        self.assertEqual(resolve_ocr_threads(99, logical_cpus=32), 8)
        self.assertEqual(resolve_ocr_threads(0, logical_cpus=4), 1)

    def test_ocr_thread_environment_matches_ui_setting(self):
        environment = {}
        resolved = configure_ocr_thread_environment(6, environment, logical_cpus=4)
        self.assertEqual(resolved, 4)
        self.assertEqual(
            {environment[key] for key in (
                "OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "FLAGS_cpu_num_threads",
            )},
            {"4"},
        )

    def test_detection_limit_is_profiled_and_never_uses_unknown_profile_as_fast(self):
        self.assertEqual(detection_limit_for_profile("fast"), 736)
        self.assertEqual(detection_limit_for_profile("balanced"), 960)
        self.assertEqual(detection_limit_for_profile("accurate"), 1280)
        self.assertEqual(detection_limit_for_profile("unexpected"), 736)

    def test_bounded_frame_queue_evicts_oldest_without_blocking_capture(self):
        from collections import deque
        import numpy as np

        queue = deque()
        queued_bytes = [0]
        frames = [np.zeros((10, 10, 3), dtype=np.uint8) + value for value in (1, 2, 3, 4)]
        dropped_total = 0
        for index, frame in enumerate(frames):
            accepted, dropped = enqueue_fresh_frame(
                queue, queued_bytes, (frame, index), frame.nbytes, capacity=2, memory_limit=4096
            )
            self.assertTrue(accepted)
            dropped_total += dropped

        self.assertEqual(len(queue), 2)
        self.assertEqual([packet[1] for packet in queue], [2, 3])
        self.assertEqual(queued_bytes[0], frames[2].nbytes + frames[3].nbytes)
        self.assertEqual(dropped_total, 2)

    def test_bounded_frame_queue_rejects_single_oversized_frame(self):
        from collections import deque
        import numpy as np

        queue = deque()
        queued_bytes = [0]
        frame = np.zeros((50, 50, 3), dtype=np.uint8)
        accepted, dropped = enqueue_fresh_frame(
            queue, queued_bytes, (frame, 1), frame.nbytes, capacity=2, memory_limit=100
        )
        self.assertFalse(accepted)
        self.assertEqual(dropped, 1)
        self.assertEqual(len(queue), 0)
        self.assertEqual(queued_bytes[0], 0)

    def test_frame_change_score_detects_changed_pixels(self):
        import numpy as np
        previous = np.zeros((8, 16, 3), dtype=np.uint8)
        current = previous.copy()
        current[2:5, 4:12] = 255
        self.assertGreater(frame_change_score(previous, current, np), 0.0)
        self.assertEqual(frame_change_score(previous, previous.copy(), np), 0.0)

    def test_frame_change_detected_catches_gradual_subtitle_fades(self):
        import numpy as np
        baseline = np.zeros((10, 10, 3), dtype=np.uint8)
        previous = baseline.copy()
        current = baseline.copy()
        current[2:6, 2:6] = 24
        # A single fade step is below the per-frame luminance threshold, but the
        # accumulated change from the last OCR frame should still be detected.
        previous[2:6, 2:6] = 3
        self.assertTrue(frame_change_detected(previous, baseline, current, np))

    def test_frame_change_detected_catches_small_glyph_updates(self):
        import numpy as np
        baseline = np.zeros((48, 192, 3), dtype=np.uint8)
        current = baseline.copy()
        current[10:13, 30:33] = 120
        self.assertTrue(frame_change_detected(baseline, baseline, current, np))

    def test_capture_restart_backoff_is_bounded(self):
        self.assertEqual(capture_restart_backoff(1), 0.25)
        self.assertEqual(capture_restart_backoff(2), 0.5)
        self.assertEqual(capture_restart_backoff(3), 1.0)
        self.assertEqual(capture_restart_backoff(20), 3.0)

    def test_frame_change_detected_ignores_identical_frames(self):
        import numpy as np
        frame = np.zeros((10, 10, 3), dtype=np.uint8)
        self.assertFalse(frame_change_detected(frame, frame, frame.copy(), np))

    def test_frame_thumbnail_is_small_and_keeps_dimensions(self):
        import numpy as np
        class Shot:
            width = 640
            height = 120
            bgra = bytes([10, 20, 30, 255]) * width * height
        thumbnail = make_frame_thumbnail(Shot(), np)
        self.assertEqual(thumbnail.shape, (32, 128, 3))

    def test_capture_timing_keeps_fast_subtitle_checks_responsive(self):
        active, idle, capture = capture_timing_profile("fast", 350, logical_cpus=16)
        self.assertLessEqual(active, 0.12)
        self.assertLessEqual(idle, 0.45)
        self.assertLessEqual(capture, 0.06)

    def test_fast_capture_sampling_can_observe_short_subtitle_transitions(self):
        _, _, capture = capture_timing_profile("fast", 350, logical_cpus=16)
        self.assertLessEqual(capture, 0.055)
        self.assertGreaterEqual(1.0 / capture, 18.0)


    def test_capture_sampling_adapts_to_low_power_four_thread_cpus(self):
        _, _, capture = capture_timing_profile("fast", 350, logical_cpus=4)
        self.assertEqual(capture, 0.10)
        self.assertAlmostEqual(1.0 / capture, 10.0)

    def test_capture_sampling_adapts_to_midrange_cpus(self):
        _, _, capture = capture_timing_profile("fast", 350, logical_cpus=8)
        self.assertEqual(capture, 0.075)

    def test_capture_sampling_preserves_fast_rate_on_high_core_cpus(self):
        _, _, capture = capture_timing_profile("fast", 350, logical_cpus=16)
        self.assertEqual(capture, 0.055)

    def test_capture_timing_has_safe_bounds_for_custom_interval(self):
        active, idle, capture = capture_timing_profile("balanced", 5000)
        self.assertGreater(active, 0)
        self.assertLessEqual(idle, 0.45)
        self.assertGreater(capture, 0)


    def test_idle_ocr_interval_respects_user_setting_with_safe_cap(self):
        _, short_idle, _ = capture_timing_profile("fast", 350)
        _, long_idle, _ = capture_timing_profile("fast", 900)
        self.assertLess(short_idle, long_idle)
        self.assertLessEqual(long_idle, 0.45)

    def test_stable_subtitle_ocr_is_throttled_by_quality_profile(self):
        self.assertLess(settled_ocr_interval("fast", 350), settled_ocr_interval("accurate", 750))
        self.assertGreaterEqual(settled_ocr_interval("fast", 350), 0.34)
        self.assertLessEqual(settled_ocr_interval("accurate", 750), 0.75)

    def test_model_tier_uses_quality_profile(self):
        self.assertEqual(model_tier("fast"), "tiny")
        self.assertEqual(model_tier("balanced"), "small")
        self.assertEqual(model_tier("accurate"), "medium")
        self.assertEqual(model_tier("unknown"), "tiny")

    def test_profile_normalization_keeps_all_runtime_settings_consistent(self):
        self.assertEqual(normalize_ocr_profile(" BALANCED "), "balanced")
        self.assertEqual(normalize_ocr_profile("not-a-profile"), "fast")
        self.assertEqual(ocr_profile_details("fast"), {
            "title": "سریع", "tier": "tiny", "limit": 736,
            "interval_ms": 300, "stable_reads": 1,
        })
        self.assertEqual(ocr_profile_details("accurate")["tier"], "medium")
        self.assertEqual(detection_limit_for_profile("not-a-profile"), 736)

    def test_recommended_threads_are_conservative_for_old_four_thread_cpus(self):
        self.assertEqual(recommended_ocr_threads(logical_cpus=4), 2)
        self.assertEqual(recommended_ocr_threads(logical_cpus=2), 2)
        self.assertEqual(recommended_ocr_threads(logical_cpus=8), 4)

    def test_paddle_result_is_sorted_into_lines(self):
        result = {
            "res": {
                "rec_texts": ["world", "Hello", "How are you?"],
                "rec_scores": [0.98, 0.99, 0.97],
                "rec_polys": [
                    [[80, 10], [140, 10], [140, 30], [80, 30]],
                    [[5, 10], [70, 10], [70, 30], [5, 30]],
                    [[5, 45], [145, 45], [145, 65], [5, 65]],
                ],
            }
        }
        self.assertEqual(sort_and_join([result]), "Hello world\nHow are you?")

    def test_low_confidence_and_empty_detections_are_ignored(self):
        result = {
            "res": {
                "rec_texts": ["noise", ""],
                "rec_scores": [0.01, 0.99],
                "rec_polys": [
                    [[0, 0], [20, 0], [20, 10], [0, 10]],
                    [[0, 20], [20, 20], [20, 30], [0, 30]],
                ],
            }
        }
        self.assertEqual(sort_and_join([result]), "")

    def test_rec_boxes_rectangle_format_is_supported(self):
        result = {
            "rec_texts": ["Subtitle"],
            "rec_scores": [0.9],
            "rec_boxes": [[10, 20, 100, 45]],
        }
        self.assertEqual(sort_and_join([result]), "Subtitle")

    def test_extract_text_layout_returns_union_box_for_multiline_subtitle(self):
        result = {
            "res": {
                "rec_texts": ["world", "Hello", "second line"],
                "rec_scores": [0.98, 0.99, 0.95],
                "rec_polys": [
                    [[80, 10], [140, 10], [140, 30], [80, 30]],
                    [[5, 10], [70, 10], [70, 30], [5, 30]],
                    [[5, 45], [145, 45], [145, 65], [5, 65]],
                ],
            }
        }
        text, box = extract_text_layout([result])
        self.assertEqual(text, "Hello world\nsecond line")
        self.assertEqual(box, {"x": 5, "y": 10, "width": 140, "height": 55})

    def test_extract_text_layout_maps_scaled_coordinates_to_original_frame(self):
        result = {
            "rec_texts": ["Subtitle"],
            "rec_scores": [0.9],
            "rec_boxes": [[20, 40, 220, 90]],
        }
        text, box = extract_text_layout([result], coordinate_scale=2.0)
        self.assertEqual(text, "Subtitle")
        self.assertEqual(box, {"x": 10, "y": 20, "width": 100, "height": 25})

    def test_make_frame_thumbnail_accepts_wgc_numpy_frame(self):
        import numpy as np
        frame = np.zeros((240, 640, 3), dtype=np.uint8)
        frame[:, :, 1] = 120
        thumbnail = make_frame_thumbnail(frame, np)
        self.assertEqual(thumbnail.shape, (32, 128, 3))


if __name__ == "__main__":
    unittest.main()
