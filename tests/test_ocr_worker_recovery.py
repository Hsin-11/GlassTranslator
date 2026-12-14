from __future__ import annotations

import sys
import threading
import types
import unittest
from unittest.mock import patch


class DummySignal:
    def __init__(self):
        self.emissions = []
        self.callback = None

    def emit(self, *args):
        self.emissions.append(args)
        if self.callback is not None:
            self.callback(*args)


class DummyQThread:
    pass


class OCRWorkerRecoveryTests(unittest.TestCase):

    def test_capture_worker_uses_target_interval_instead_of_sleeping_after_mss_grab(self):
        from pathlib import Path
        source_path = Path(__file__).resolve().parents[1] / "glass_translator" / "ocr" / "worker.py"
        source = source_path.read_text(encoding="utf-8")
        self.assertIn("wait_for = max(0.0, mss_capture_interval - elapsed)", source)
        self.assertIn("logical_cpus=os.cpu_count() or 4", source)

    def test_dead_capture_producer_is_restarted_without_reactivating_ocr(self):
        import numpy as np

        qt_package = types.ModuleType("PySide6")
        qt_package.__path__ = []
        qt_core = types.ModuleType("PySide6.QtCore")
        qt_core.QThread = DummyQThread
        qt_core.Signal = lambda *_args, **_kwargs: DummySignal()

        frame_state = {"value": 12}

        class Shot:
            width = 200
            height = 60

            @property
            def rgb(self):
                return bytes([frame_state["value"]]) * self.width * self.height * 3

        class ScreenCapture:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def grab(self, _region):
                return Shot()

        class FakeMSS:
            def __init__(self):
                self.open_count = 0

            def mss(self):
                self.open_count += 1
                if self.open_count == 1:
                    raise RuntimeError("simulated first-start failure")
                return ScreenCapture()

        class Reader:
            def predict(self, image):
                text = "Hello" if int(image[0, 0, 0]) < 100 else "Welcome back"
                return [{
                    "rec_texts": [text],
                    "rec_scores": [0.99],
                    "rec_polys": [[[10, 10], [130, 10], [130, 30], [10, 30]]],
                }]

        with patch.dict(sys.modules, {"PySide6": qt_package, "PySide6.QtCore": qt_core}):
            sys.modules.pop("ocr_worker", None)
            try:
                from glass_translator.ocr.worker import OCRWorker

                worker = object.__new__(OCRWorker)
                worker.settings = {
                    "quality_profile": "fast",
                    "scan_interval_ms": 200,
                    "stable_reads": 1,
                }
                worker._active_event = __import__("threading").Event()
                worker._active_event.set()
                worker._shutdown_event = __import__("threading").Event()
                worker._state_lock = __import__("threading").Lock()
                worker._region = {"left": 0, "top": 0, "width": 200, "height": 60}
                worker._anchor = None
                worker._generation = 1
                worker._capture_state_event = __import__("threading").Event()
                worker._wake_event = __import__("threading").Event()
                worker.capture_backend = "mss"
                worker.text_detected = DummySignal()
                worker.subtitle_cleared = DummySignal()
                worker.status_changed = DummySignal()
                worker.capture_backend_changed = DummySignal()
                worker.fatal_error = DummySignal()
                worker._snapshot = lambda: (worker._region.copy(), None, worker._generation)

                detected = []
                second_subtitle_seen = threading.Event()
                switch_timer = None

                def on_text(text, box, region):
                    nonlocal switch_timer
                    detected.append((text, box, region))
                    if len(detected) == 1:
                        # Simulate the next game subtitle arriving without restarting OCR.
                        switch_timer = threading.Timer(0.45, lambda: frame_state.update(value=140))
                        switch_timer.start()
                    else:
                        second_subtitle_seen.set()
                        worker._active_event.clear()

                worker.text_detected.callback = on_text
                mss_module = FakeMSS()
                session = threading.Thread(
                    target=worker._run_capture_session, args=(Reader(), np, mss_module), daemon=True
                )
                session.start()
                completed = second_subtitle_seen.wait(6.0)
                worker._active_event.clear()
                session.join(timeout=2.0)
                if switch_timer is not None:
                    switch_timer.cancel()

                self.assertTrue(completed, "the second subtitle was not captured in the same OCR session")
                self.assertFalse(session.is_alive(), "OCR capture session did not shut down cleanly")
                self.assertGreaterEqual(mss_module.open_count, 2)
                self.assertEqual([item[0] for item in detected], ["Hello", "Welcome back"])
                status_texts = [str(item[0]) for item in worker.status_changed.emissions if item]
                self.assertTrue(any("بازیابی خودکار Capture" in item for item in status_texts))
            finally:
                sys.modules.pop("ocr_worker", None)

    def test_queued_frames_are_processed_before_restarting_a_failed_producer(self):
        import time
        import numpy as np

        qt_package = types.ModuleType("PySide6")
        qt_package.__path__ = []
        qt_core = types.ModuleType("PySide6.QtCore")
        qt_core.QThread = DummyQThread
        qt_core.Signal = lambda *_args, **_kwargs: DummySignal()

        frame_state = {"value": 10}
        capture_counter = {"calls": 0, "sessions": 0}

        class Shot:
            width = 200
            height = 60

            @property
            def rgb(self):
                return bytes([frame_state["value"]]) * self.width * self.height * 3

        class ScreenCapture:
            def __init__(self, fail_on_call=False):
                self.fail_on_call = fail_on_call
                self.calls = 0

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def grab(self, _region):
                self.calls += 1
                if self.fail_on_call and self.calls >= 8:
                    raise RuntimeError("simulated producer failure after enqueue")
                return Shot()

        class FakeMSS:
            def mss(self):
                capture_counter["sessions"] += 1
                return ScreenCapture(fail_on_call=capture_counter["sessions"] == 1)

        class Reader:
            def __init__(self):
                self.calls = 0

            def predict(self, image):
                self.calls += 1
                if self.calls == 1:
                    time.sleep(0.65)
                value = int(image[0, 0, 0])
                text = "First" if value < 50 else ("Second" if value < 120 else "Third")
                return [{
                    "rec_texts": [text],
                    "rec_scores": [0.99],
                    "rec_polys": [[[10, 10], [130, 10], [130, 30], [10, 30]]],
                }]

        with patch.dict(sys.modules, {"PySide6": qt_package, "PySide6.QtCore": qt_core}):
            sys.modules.pop("ocr_worker", None)
            try:
                from glass_translator.ocr.worker import OCRWorker

                worker = object.__new__(OCRWorker)
                worker.settings = {"quality_profile": "fast", "scan_interval_ms": 200, "stable_reads": 1}
                worker._active_event = threading.Event()
                worker._active_event.set()
                worker._shutdown_event = threading.Event()
                worker._state_lock = threading.Lock()
                worker._region = {"left": 0, "top": 0, "width": 200, "height": 60}
                worker._anchor = None
                worker._generation = 1
                worker._capture_state_event = threading.Event()
                worker._wake_event = threading.Event()
                worker.capture_backend = "mss"
                worker.text_detected = DummySignal()
                worker.subtitle_cleared = DummySignal()
                worker.status_changed = DummySignal()
                worker.capture_backend_changed = DummySignal()
                worker.fatal_error = DummySignal()
                worker._snapshot = lambda: (worker._region.copy(), None, worker._generation)

                detected = []
                completed = threading.Event()

                def on_text(text, box, region):
                    detected.append(text)
                    if len(detected) >= 3:
                        completed.set()
                        worker._active_event.clear()

                worker.text_detected.callback = on_text
                timers = [
                    threading.Timer(0.12, lambda: frame_state.update(value=80)),
                    threading.Timer(0.24, lambda: frame_state.update(value=150)),
                ]
                for timer in timers:
                    timer.start()

                session = threading.Thread(
                    target=worker._run_capture_session,
                    args=(Reader(), np, FakeMSS()),
                    daemon=True,
                )
                session.start()
                got_all = completed.wait(6.0)
                worker._active_event.clear()
                session.join(timeout=2.0)
                for timer in timers:
                    timer.cancel()

                self.assertTrue(got_all, f"only these subtitles reached OCR: {detected}")
                self.assertEqual(detected[:3], ["First", "Second", "Third"])
                self.assertGreaterEqual(capture_counter["sessions"], 1)
                self.assertFalse(session.is_alive())
            finally:
                sys.modules.pop("ocr_worker", None)


if __name__ == "__main__":
    unittest.main()
