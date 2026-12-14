# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build for Glass Translator on Windows x64.

PaddleOCR model weights are downloaded/cached on first OCR use and are not
bundled in this source package.
"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = Path(SPECPATH).resolve()
ICON = ROOT / "assets" / "glass_translator.ico"

datas = [(str(ROOT / "assets"), "assets")]
binaries = []
hiddenimports = [
    "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg",
    "paddleocr", "paddlex", "paddle", "paddle.base", "paddle.inference",
    "cv2", "numpy", "PIL", "mss", "mss.windows", "requests",
    "onnxruntime", "tokenizers", "googletrans", "httpx",
    "glass_translator", "glass_translator.app", "glass_translator.config",
    "glass_translator.core.history", "glass_translator.core.translation_buffer",
    "glass_translator.core.subtitle_stabilizer", "glass_translator.core.overlay_geometry",
    "glass_translator.core.window_tracking", "glass_translator.ocr.worker",
    "glass_translator.ocr.utils", "glass_translator.translation.router",
    "glass_translator.translation.marian", "glass_translator.translation.nllb",
    "glass_translator.translation.nllb_model", "glass_translator.translation.nllb_client",
    "glass_translator.translation.nllb_worker", "glass_translator.ui.main_window",
    "glass_translator.overlay.text_replacement", "glass_translator.platform.global_hotkey",
    "glass_translator.platform.win32_window_utils",
]

# PaddleOCR/PaddleX load parts of their runtime dynamically. Include data and
# extension modules; if a platform-specific package hook is unavailable, the
# build log will retain the notice for diagnosis.
for package_name in (
    # Heavy/dynamic packages needed by PaddleOCR and ONNX require explicit collection.
    "paddleocr", "paddlex", "paddle", "numpy", "PIL", "cv2",
    "onnxruntime", "tokenizers", "googletrans", "httpx", "wgcapture", "ctranslate2",
):
    try:
        package_datas, package_binaries, package_hiddenimports = collect_all(package_name)
        datas.extend(package_datas)
        binaries.extend(package_binaries)
        hiddenimports.extend(package_hiddenimports)
        try:
            datas.extend(copy_metadata(package_name))
        except Exception:
            pass
    except Exception as exc:
        print(f"PyInstaller notice: skipping collection for {package_name}: {exc}")


def dedupe_pairs(items):
    unique = []
    seen = set()
    for source, destination in items:
        key = (str(source), str(destination))
        if key not in seen:
            seen.add(key)
            unique.append((str(source), str(destination)))
    return unique


datas = dedupe_pairs(datas)
binaries = dedupe_pairs(binaries)
hiddenimports = sorted(set(hiddenimports))

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib.tests", "pytest", "IPython", "notebook", "torch", "torchvision", "easyocr", "argostranslate", "pynput"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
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
    icon=str(ICON) if ICON.exists() else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GlassTranslator",
)
