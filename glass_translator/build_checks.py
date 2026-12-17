from __future__ import annotations

"""Frozen-package smoke checks used by the Windows release pipeline."""

import importlib
import json
import os
import sys
import traceback
from pathlib import Path


def _check_base() -> None:
    import cv2  # noqa: F401
    import googletrans  # noqa: F401
    import mss  # noqa: F401
    import numpy  # noqa: F401
    import onnxruntime  # noqa: F401
    import requests  # noqa: F401
    import tokenizers  # noqa: F401
    from PySide6 import QtCore, QtGui, QtSvg, QtWidgets  # noqa: F401

    from glass_translator.app import app_resource_path, application_version
    from glass_translator.config import BASE_DIR
    from glass_translator.ocr.worker import OCRWorker  # noqa: F401
    from glass_translator.translation.router import translate_text  # noqa: F401
    from glass_translator.ui.main_window import FloatingToolbar  # noqa: F401

    icon = app_resource_path("assets/glass_translator.ico")
    version_file = app_resource_path("VERSION")
    if not icon.is_file():
        raise FileNotFoundError(f"Bundled application icon is missing: {icon}")
    if not version_file.is_file():
        raise FileNotFoundError(f"Bundled VERSION file is missing: {version_file}")
    if application_version() != version_file.read_text(encoding="utf-8-sig").strip():
        raise RuntimeError("The application version does not match the bundled VERSION file.")
    if not isinstance(BASE_DIR, Path) or not BASE_DIR.is_absolute():
        raise RuntimeError("Application data directory did not initialize as an absolute path.")


def _check_qt() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from glass_translator.app import configure_application_appearance
    from glass_translator.config import DEFAULT_SETTINGS
    from glass_translator.ui.main_window import FloatingToolbar

    app = QApplication(["GlassTranslatorPackageCheck"])
    app.setApplicationName("Glass Translator Package Check")
    configure_application_appearance(app, DEFAULT_SETTINGS)
    toolbar = FloatingToolbar(dict(DEFAULT_SETTINGS))
    toolbar.show()
    app.processEvents()
    if not toolbar.isVisible():
        raise RuntimeError("The packaged Qt toolbar could not be shown.")
    toolbar.close()
    app.processEvents()
    app.quit()


def _check_ocr() -> None:
    """Check native OCR imports, then run all three real models with networking blocked."""
    import socket

    import cv2
    import numpy as np
    import paddle
    import paddlex  # noqa: F401
    from paddleocr import PaddleOCR
    from paddlex.utils.deps import EXTRAS, is_dep_available

    from glass_translator.ocr.models import (
        PROFILE_TIERS,
        resolve_profile_models,
        verify_model_manifest,
    )
    from glass_translator.ocr.utils import detection_limit_for_profile

    if not hasattr(paddle, "__version__"):
        raise RuntimeError("PaddlePaddle imported but did not expose its version.")

    ocr_core = EXTRAS.get("ocr-core")
    if not ocr_core:
        raise RuntimeError(
            "PaddleX metadata does not expose the required 'ocr-core' dependency group."
        )
    missing = sorted(name for name in ocr_core if not is_dep_available(name))
    if missing:
        raise RuntimeError(
            "Frozen PaddleX OCR-core distribution metadata is missing: " + ", ".join(missing)
        )

    # Verify Python packages and native extension modules, not just .dist-info.
    for module_name in ("imagesize", "cv2", "pyclipper", "pypdfium2", "bidi", "shapely"):
        importlib.import_module(module_name)

    manifest = verify_model_manifest(verify_hashes=True)
    if set(manifest.get("profiles", {})) != {"tiny", "small", "medium"}:
        raise RuntimeError("The frozen package does not contain all three PP-OCRv6 profiles.")

    # Socket-level blocking makes this a meaningful offline test: if PaddleOCR
    # silently falls back to its model downloader, the check fails immediately.
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_create_connection = socket.create_connection

    def reject_network(*_args, **_kwargs):
        raise RuntimeError("Network access was attempted during the offline OCR package check.")

    socket.socket.connect = reject_network
    socket.socket.connect_ex = reject_network
    socket.create_connection = reject_network
    try:
        sample = np.full((240, 720, 3), 255, dtype=np.uint8)
        cv2.putText(
            sample,
            "GLASS TRANSLATOR 123",
            (24, 132),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.25,
            (0, 0, 0),
            3,
            cv2.LINE_AA,
        )

        for profile, tier in PROFILE_TIERS.items():
            detector_dir, recognizer_dir = resolve_profile_models(profile)
            options = {
                "lang": "en",
                "ocr_version": "PP-OCRv6",
                "text_detection_model_name": f"PP-OCRv6_{tier}_det",
                "text_detection_model_dir": str(detector_dir),
                "text_recognition_model_name": f"PP-OCRv6_{tier}_rec",
                "text_recognition_model_dir": str(recognizer_dir),
                "use_doc_orientation_classify": False,
                "use_doc_unwarping": False,
                "use_textline_orientation": False,
                "device": "cpu",
                "cpu_threads": 2,
                "enable_mkldnn": True,
                "text_det_limit_side_len": detection_limit_for_profile(profile),
                "text_det_limit_type": "max",
            }
            pipeline = PaddleOCR(**options)
            results = list(pipeline.predict(input=sample))
            if not results:
                raise RuntimeError(f"PP-OCRv6 {tier} returned no prediction result for the smoke image.")
            print(f"[OCR offline smoke] PP-OCRv6 {tier}: local model load and inference passed.")
            del pipeline, results
    finally:
        socket.socket.connect = original_connect
        socket.socket.connect_ex = original_connect_ex
        socket.create_connection = original_create_connection


def _check_nllb() -> None:
    import ctranslate2

    if not hasattr(ctranslate2, "Translator"):
        raise RuntimeError("CTranslate2 imported but Translator is missing.")


def _check_capture() -> None:
    from wgcapture import Capturer  # noqa: F401


CHECKS = {
    "base": _check_base,
    "qt": _check_qt,
    "ocr": _check_ocr,
    "nllb": _check_nllb,
    "capture": _check_capture,
}


def run_package_check(mode: str) -> int:
    result_path = os.environ.get("GLASSTRANSLATOR_PACKAGE_CHECK_FILE", "").strip()
    record: dict[str, object] = {
        "mode": mode,
        "status": "failed",
        "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version.split()[0],
    }
    code = 1
    try:
        if not getattr(sys, "frozen", False):
            raise RuntimeError("Package checks must run from the frozen executable.")
        check = CHECKS.get(mode)
        if check is None:
            raise ValueError(f"Unknown package check: {mode}")
        check()
        record["status"] = "passed"
        code = 0
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["traceback"] = traceback.format_exc()
    finally:
        if result_path:
            try:
                Path(result_path).write_text(
                    json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            except OSError:
                code = 1
    return code
