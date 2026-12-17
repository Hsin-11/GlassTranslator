"""Import smoke tests for the OCR worker module without installing Qt/PaddleOCR."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class OCRWorkerImportTests(unittest.TestCase):

    def test_cpu_thread_setting_is_passed_to_paddleocr(self):
        qt_package = types.ModuleType("PySide6")
        qt_package.__path__ = []
        qt_core = types.ModuleType("PySide6.QtCore")

        class DummyQThread:
            pass

        class DummySignal:
            def __init__(self, *_args, **_kwargs):
                pass
            def emit(self, *_args, **_kwargs):
                pass

        qt_core.QThread = DummyQThread
        qt_core.Signal = DummySignal
        received = {}

        def fake_paddle_ocr(**kwargs):
            received.update(kwargs)
            return object()

        paddleocr_module = types.ModuleType("paddleocr")
        paddleocr_module.PaddleOCR = fake_paddle_ocr
        with patch.dict(sys.modules, {
            "PySide6": qt_package,
            "PySide6.QtCore": qt_core,
            "paddleocr": paddleocr_module,
        }):
            sys.modules.pop("glass_translator.ocr.worker", None)
            try:
                from glass_translator.ocr.worker import OCRWorker
                worker = object.__new__(OCRWorker)
                worker.settings = {"ocr_cpu_threads": 6}
                worker.status_changed = DummySignal()
                detector_dir = Path("test-models/tiny/det")
                recognizer_dir = Path("test-models/tiny/rec")
                with patch.object(OCRWorker, "_select_device", return_value="cpu"), \
                     patch("glass_translator.ocr.utils.os.cpu_count", return_value=8), \
                     patch("glass_translator.ocr.models.resolve_profile_models", return_value=(detector_dir, recognizer_dir)):
                    _reader, device = worker._create_ocr("fast")
                self.assertEqual(device, "cpu")
                self.assertEqual(received.get("cpu_threads"), 6)
                self.assertEqual(received.get("mkldnn_cache_capacity"), 10)
                self.assertEqual(received.get("text_det_limit_side_len"), 736)
                self.assertEqual(received.get("text_det_limit_type"), "max")
                self.assertEqual(received.get("text_detection_model_dir"), str(detector_dir))
                self.assertEqual(received.get("text_recognition_model_dir"), str(recognizer_dir))
            finally:
                sys.modules.pop("glass_translator.ocr.worker", None)

    def test_worker_module_imports_geometry_helper(self):
        # OCRWorker only needs QThread/Signal at import time. Stub those symbols so
        # this regression test also runs in minimal CI environments without Qt.
        qt_package = types.ModuleType("PySide6")
        qt_package.__path__ = []
        qt_core = types.ModuleType("PySide6.QtCore")

        class DummyQThread:
            pass

        class DummySignal:
            def __init__(self, *_args, **_kwargs):
                pass

        qt_core.QThread = DummyQThread
        qt_core.Signal = DummySignal
        with patch.dict(sys.modules, {"PySide6": qt_package, "PySide6.QtCore": qt_core}):
            sys.modules.pop("ocr_worker", None)
            try:
                from glass_translator.ocr.worker import OCRWorker
                from glass_translator.core.overlay_geometry import rects_close

                self.assertTrue(callable(getattr(OCRWorker, "run", None)))
                self.assertTrue(rects_close(
                    {"x": 1, "y": 1, "width": 20, "height": 10},
                    {"x": 2, "y": 2, "width": 21, "height": 11},
                ))
            finally:
                sys.modules.pop("ocr_worker", None)


if __name__ == "__main__":
    unittest.main()
