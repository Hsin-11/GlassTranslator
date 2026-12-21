# -*- mode: python ; coding: utf-8 -*-
"""Authoritative PyInstaller onedir definition for Glass Translator (Windows x64)."""

from importlib.util import find_spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, copy_metadata

# This spec lives in <project>/packaging/, not beside main.py.
ROOT = Path(SPECPATH).resolve().parent
ENTRY = ROOT / "main.py"
ASSETS = ROOT / "assets"
ICON = ASSETS / "glass_translator.ico"
VERSION_FILE = ROOT / "VERSION"
MAIN_VERSION_INFO = ROOT / "release" / "metadata" / "glass_translator_version_info.txt"
WORKER_VERSION_INFO = ROOT / "release" / "metadata" / "nllb_worker_version_info.txt"
OCR_MODEL_DIR = ROOT / "build" / "ocr-models"
OCR_MODEL_MANIFEST = OCR_MODEL_DIR / "model_manifest.json"

for required_path in (ENTRY, ICON, VERSION_FILE, MAIN_VERSION_INFO, WORKER_VERSION_INFO, OCR_MODEL_MANIFEST):
    if not required_path.is_file():
        raise FileNotFoundError(f"Required release input is missing: {required_path}")

# PyInstaller 6 onedir layout places collected resources under _internal;
# sys._MEIPASS therefore resolves this assets/ and VERSION/ data correctly.
datas = [
    (str(ASSETS), "assets"),
    (str(VERSION_FILE), "."),
    # All three PP-OCRv6 profiles and their signed-by-hash manifest live inside
    # the frozen resource tree. OCR runtime resolves only these local paths.
    (str(OCR_MODEL_DIR), "models/ocr"),
]
binaries = []
hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    "paddleocr",
    "paddlex",
    "paddle",
    "paddle.base",
    "paddle.inference",
    "cv2",
    "numpy",
    "PIL",
    "mss",
    "mss.windows",
    "requests",
    "yaml",
    "onnxruntime",
    "tokenizers",
    "googletrans",
    "httpx",
    "ctranslate2",
    "glass_translator",
    "glass_translator.app",
    "glass_translator.build_checks",
    "glass_translator.config",
    "glass_translator.version",
    "glass_translator.core.history",
    "glass_translator.core.translation_buffer",
    "glass_translator.core.subtitle_stabilizer",
    "glass_translator.core.caption_hold",
    "glass_translator.core.overlay_geometry",
    "glass_translator.core.window_tracking",
    "glass_translator.ocr.worker",
    "glass_translator.ocr.models",
    "glass_translator.ocr.utils",
    "glass_translator.translation.router",
    "glass_translator.translation.marian",
    "glass_translator.translation.nllb",
    "glass_translator.translation.nllb_model",
    "glass_translator.translation.nllb_client",
    "glass_translator.ui.main_window",
    "glass_translator.overlay.text_replacement",
    "glass_translator.platform.global_hotkey",
    "glass_translator.platform.win32_window_utils",
]

# These libraries use dynamic imports, runtime plugins, native extensions or
# package data that static analysis cannot reliably discover. They are required
# for a full-featured release, so collection failure must fail the build.
required_collections = (
    "PySide6",
    "paddleocr",
    "paddlex",
    "paddle",
    "numpy",
    "PIL",
    "cv2",
    "onnxruntime",
    "tokenizers",
    "googletrans",
    "yaml",
    "httpx",
    "ctranslate2",
    # PaddleX 3.8 OCR-core packages are runtime dependencies of PaddleOCR 3.8.
    # cv2 is already collected above; the remaining import packages are added here.
    "imagesize",
    "pyclipper",
    "pypdfium2",
    "bidi",
    "shapely",
)

# Distribution names used by importlib.metadata differ from import names for
# several packages. PaddleX's require_extra("ocr-core") checks distribution
# metadata, not merely whether Python modules can be imported.
METADATA_DISTRIBUTION_NAMES = {
    "paddle": "paddlepaddle",
    "cv2": "opencv-contrib-python",
    "bidi": "python-bidi",
    "yaml": "PyYAML",
}
OCR_CORE_DISTRIBUTIONS = (
    "imagesize",
    "opencv-contrib-python",
    "pyclipper",
    "pypdfium2",
    "python-bidi",
    "shapely",
)

for package_name in required_collections:
    try:
        package_datas, package_binaries, package_hiddenimports = collect_all(package_name)
    except Exception as exc:
        raise RuntimeError(
            f"Required PyInstaller collection failed for package: {package_name}"
        ) from exc
    # Paddle ships C/C++ development headers under paddle/include. They are
    # build-time SDK files, not Python runtime assets; bundling them bloats the
    # onedir package and creates Windows MAX_PATH failures during staging.
    if package_name == "paddle":
        package_datas = [
            (source, destination)
            for source, destination in package_datas
            if not ("paddle" in Path(source).parts and "include" in Path(source).parts)
            and "\\paddle\\include\\" not in str(source).lower()
            and not str(destination).lower().startswith("paddle\\include")
        ]
    datas.extend(package_datas)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_hiddenimports)
    try:
        # PaddleX evaluates optional OCR dependencies through
        # importlib.metadata.requires()/metadata() at runtime. Collecting only
        # paddlex.dist-info is insufficient in a frozen app: its transitive
        # dependency metadata (opencv-contrib-python, shapely, pyclipper, etc.)
        # must also be present or PaddleX raises a generic DependencyError.
        metadata_name = METADATA_DISTRIBUTION_NAMES.get(package_name, package_name)
        if package_name == "paddlex":
            datas.extend(copy_metadata(metadata_name, recursive=True))
        else:
            datas.extend(copy_metadata(metadata_name))
    except Exception as exc:
        # Non-critical metadata for optional imports may be absent. OCR-core
        # metadata is collected strictly below and may not be skipped.
        if package_name in {"paddleocr", "paddlex", "paddle"}:
            raise RuntimeError(
                f"Required distribution metadata collection failed for: {metadata_name}"
            ) from exc
        print(
            f"[WARNING] Optional distribution metadata collection failed "
            f"for {metadata_name}: {exc}"
        )

# A second explicit native-library pass protects packages whose DLLs are loaded
# dynamically rather than through ordinary Python imports. The dedupe pass below
# removes entries also returned by collect_all().
for package_name in ("PySide6", "paddle", "cv2", "onnxruntime", "ctranslate2", "shapely"):
    try:
        binaries.extend(collect_dynamic_libs(package_name))
    except Exception as exc:
        raise RuntimeError(
            f"Required native DLL collection failed for package: {package_name}"
        ) from exc

# PyInstaller's recursive metadata resolver does not reliably include
# dependencies activated only by an optional extra marker (extra == ocr-core).
# PaddleX 3.8's require_extra() uses importlib.metadata.version() for each of
# these distributions, so include every one explicitly and fail the build if
# any metadata is missing.
for distribution_name in OCR_CORE_DISTRIBUTIONS:
    try:
        datas.extend(copy_metadata(distribution_name))
    except Exception as exc:
        raise RuntimeError(
            f"Required PaddleX OCR-core metadata collection failed for: {distribution_name}"
        ) from exc

wgcapture_available = find_spec("wgcapture") is not None
if wgcapture_available:
    try:
        package_datas, package_binaries, package_hiddenimports = collect_all("wgcapture")
        datas.extend(package_datas)
        binaries.extend(package_binaries)
        hiddenimports.extend(package_hiddenimports)

        try:
            datas.extend(copy_metadata("wgcapture"))
        except Exception as exc:
            print(f"[WARNING] Optional WGCapture metadata collection failed: {exc}")

        print("[OK] Optional WGCapture package collection completed.")
    except Exception as exc:
        # WGCapture is optional. Keep the build alive so the frozen capture
        # smoke test can trigger the existing clean MSS-only rebuild path.
        print(
            "[WARNING] Optional WGCapture collection failed; "
            f"the frozen capture check will decide whether to rebuild with MSS: {exc}"
        )


def dedupe_pairs(items):
    unique = []
    seen = set()
    for source, destination in items:
        key = (str(source), str(destination))
        if key not in seen:
            seen.add(key)
            unique.append((str(source), str(destination)))
    return unique


def dedupe_strings(items):
    return sorted(set(items))


datas = dedupe_pairs(datas)
binaries = dedupe_pairs(binaries)
hiddenimports = dedupe_strings(hiddenimports)

analysis = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib.tests",
        "pytest",
        "IPython",
        "notebook",
        "torch",
        "torchvision",
        "easyocr",
        "argostranslate",
        "pynput",
        # Optional development / accelerator / quantization modules not used
        # by this CPU inference application. Their absence is expected.
        "paddle.tensorrt",
        "numpy.f2py.tests",
        "onnxruntime.quantization",
        "pycparser.lextab",
        "pycparser.yacctab",
        "_format__mypyc",
        "ascii__mypyc",
        "confusion__mypyc",
        "escape__mypyc",
        "language__mypyc",
        "magic__mypyc",
        "markup__mypyc",
        "orchestrator__mypyc",
        "postprocess__mypyc",
        "statistical__mypyc",
        "structural__mypyc",
        "utf1632__mypyc",
        "utf8__mypyc",
        "validity__mypyc",
    ],
    noarchive=False,
    optimize=0,
)


worker_entry = ROOT / "packaging" / "nllb_worker_entry.py"
worker_analysis = Analysis(
    [str(worker_entry)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "glass_translator.config",
        "glass_translator.version",
        "glass_translator.translation.nllb_worker",
        "glass_translator.translation.nllb",
        "glass_translator.translation.nllb_model",
        "ctranslate2",
        "tokenizers",
        "requests",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PySide6", "paddle", "paddleocr", "paddlex", "cv2", "onnxruntime"],
    noarchive=False,
    optimize=0,
)

# Merge common pure modules and DLL dependencies into one onedir distribution.
# The main app is listed first so common libraries live beside the primary EXE.
MERGE(
    (analysis, "main", "GlassTranslator"),
    (worker_analysis, "nllb_worker_entry", "GlassTranslatorNLLBWorker"),
)

pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.dependencies,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="GlassTranslator",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
    version=str(MAIN_VERSION_INFO),
)

worker_pyz = PYZ(worker_analysis.pure)
worker_exe = EXE(
    worker_pyz,
    worker_analysis.dependencies,
    worker_analysis.scripts,
    [],
    exclude_binaries=True,
    name="GlassTranslatorNLLBWorker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
    version=str(WORKER_VERSION_INFO),
)

collection = COLLECT(
    exe,
    worker_exe,
    analysis.binaries,
    analysis.datas,
    worker_analysis.binaries,
    worker_analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GlassTranslator",
)
