from __future__ import annotations

"""Build and validate the official Glass Translator Windows x64 release.

This is the single authoritative release pipeline. It deliberately refuses to
publish a partial package: all mandatory runtimes must install and import, the
unit tests must pass, PyInstaller must create an onedir bundle, and the frozen
bundle must pass independent runtime checks before a ZIP is created.
"""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Sequence, TextIO

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "VERSION"
SPEC_FILE = ROOT / "packaging" / "GlassTranslator.spec"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build" / "pyinstaller"
RELEASE_DIR = ROOT / "release"
LOG_PATH = RELEASE_DIR / "build.log"
PACKAGE_DIR = DIST_DIR / "GlassTranslator"
EXE_PATH = PACKAGE_DIR / "GlassTranslator.exe"
WORKER_EXE_PATH = PACKAGE_DIR / "GlassTranslatorNLLBWorker.exe"
STAGING_ROOT = RELEASE_DIR / "staging"
METADATA_DIR = RELEASE_DIR / "metadata"
MAIN_VERSION_INFO = METADATA_DIR / "glass_translator_version_info.txt"
WORKER_VERSION_INFO = METADATA_DIR / "nllb_worker_version_info.txt"
OCR_MODEL_DIR = ROOT / "build" / "ocr-models"
DEPENDENCY_LOCK_SOURCE = ROOT / "packaging" / "requirements-windows.lock.txt"
PADDLE_INDEX = "https://www.paddlepaddle.org.cn/packages/stable/cpu/"

REQUIRED_IMPORTS = {
    "PySide6": "PySide6",
    "PySide6.QtCore": "PySide6",
    "PySide6.QtGui": "PySide6",
    "PySide6.QtWidgets": "PySide6",
    "PySide6.QtSvg": "PySide6",
    "numpy": "numpy",
    "requests": "requests",
    "mss": "mss",
    "paddle": "paddlepaddle",
    "paddleocr": "paddleocr",
    "paddlex": "paddlex",
    "cv2": "opencv-contrib-python",
    "imagesize": "imagesize",
    "pyclipper": "pyclipper",
    "pypdfium2": "pypdfium2",
    "bidi": "python-bidi",
    "shapely": "shapely",
    "PIL": "Pillow",
    "onnxruntime": "onnxruntime",
    "tokenizers": "tokenizers",
    "googletrans": "googletrans",
    "httpx": "httpx",
    "ctranslate2": "ctranslate2",
}

DISTRIBUTION_DOCS = (
    ("docs/README_FA.md", "README_FA.md"),
    ("docs/README_BUILD_EXE_FA.md", "README_BUILD_EXE_FA.md"),
    ("docs/TRANSLATION_ENGINES_FA.md", "TRANSLATION_ENGINES_FA.md"),
    ("docs/THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
    ("docs/PACKAGE_CONTENTS_FA.txt", "PACKAGE_CONTENTS_FA.txt"),
)

_LOG_HANDLE: TextIO | None = None


def _write(message: str) -> None:
    sys.stdout.write(message)
    sys.stdout.flush()
    if _LOG_HANDLE is not None:
        _LOG_HANDLE.write(message)
        _LOG_HANDLE.flush()


def log(message: str) -> None:
    _write(f"\n[Glass Translator Build] {message}\n")


def run(
    command: Sequence[str | Path],
    *,
    cwd: Path = ROOT,
    description: str | None = None,
    env: dict[str, str] | None = None,
) -> None:
    if description:
        log(description)
    command_args = [str(part) for part in command]
    _write("  > " + subprocess.list2cmdline(command_args) + "\n")

    process_env = os.environ.copy()
    process_env.update(
        {
            "CI": "1",
            "PIP_NO_INPUT": "1",
            "PIP_PROGRESS_BAR": "off",
            "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1",
        }
    )
    if env:
        process_env.update(env)

    try:
        process = subprocess.Popen(
            command_args,
            cwd=str(cwd),
            env=process_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise RuntimeError(f"Could not start command: {exc}") from exc

    assert process.stdout is not None
    for line in process.stdout:
        _write(line)
    return_code = process.wait()
    if return_code != 0:
        raise subprocess.CalledProcessError(return_code, command_args)


def read_version() -> str:
    try:
        version = VERSION_FILE.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise RuntimeError(f"VERSION file could not be read: {exc}") from exc
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise RuntimeError(f"Invalid VERSION value: {version!r}. Expected MAJOR.MINOR.PATCH.")
    return version


def validate_host() -> None:
    if sys.platform != "win32" or os.name != "nt":
        raise RuntimeError(
            "A Windows x64 host is required. PyInstaller cannot cross-compile this Windows executable from Linux/macOS."
        )
    if platform.python_implementation() != "CPython" or sys.version_info[:2] != (3, 11):
        raise RuntimeError(f"CPython 3.11 is required; found {platform.python_implementation()} {platform.python_version()}.")
    if struct.calcsize("P") != 8 or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("A 64-bit x86 Windows host and 64-bit Python interpreter are required.")
    if Path(sys.prefix).resolve() == Path(sys.base_prefix).resolve():
        raise RuntimeError("The build must run in .venv-build. Start it with packaging\\build_windows.bat.")
    if not (ROOT / "main.py").is_file() or not SPEC_FILE.is_file():
        raise RuntimeError("The complete source tree is required; main.py or packaging/GlassTranslator.spec is missing.")
    if len(str(ROOT)) > 100:
        log(
            "WARNING: The project path is long. For fewer native-wheel and PyInstaller path issues, "
            "extract the source to a short path such as C:\\GT\\GlassTranslator."
        )


def reset_previous_outputs() -> None:
    """Remove stale outputs so a failed run cannot be mistaken for a new release."""
    for path in (BUILD_DIR, DIST_DIR, STAGING_ROOT, RELEASE_DIR / "installer", METADATA_DIR):
        if path.exists():
            shutil.rmtree(path)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    for pattern in (
        "GlassTranslator-Windows-x64-v*.zip",
        "GlassTranslator-Windows-x64-v*.zip.sha256",
        "GlassTranslator_Setup_x64_v*.exe",
        "BUILD_ENVIRONMENT.lock.txt",
    ):
        for path in RELEASE_DIR.glob(pattern):
            if path.is_file():
                path.unlink()
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)


def _write_source_dependency_lock() -> None:
    """Create a target-specific, exact lock after the first clean resolution.

    The lock is committed with the source after the initial Windows build and
    replayed on subsequent builds. It intentionally excludes optional WGCapture
    so the fallback path does not change the required runtime lock.
    """
    result = subprocess.run(
        [sys.executable, "-m", "pip", "freeze"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    lock_text = (
        "# Generated on Windows x64 for CPython 3.11. Commit this file to replay the same resolved environment.\n"
        "# Refresh only intentionally with packaging\\build_windows.bat --refresh-dependency-lock\n"
        + result.stdout.strip()
        + "\n"
    )
    DEPENDENCY_LOCK_SOURCE.write_text(lock_text, encoding="utf-8", newline="\n")
    log(f"Created exact dependency lock: {DEPENDENCY_LOCK_SOURCE.relative_to(ROOT)}")


def install_dependencies(require_wgcapture: bool, refresh_dependency_lock: bool = False) -> bool:
    python = sys.executable
    use_locked_environment = DEPENDENCY_LOCK_SOURCE.is_file() and not refresh_dependency_lock
    if use_locked_environment:
        run(
            [python, "-m", "pip", "install", "--no-input", "--index-url", PADDLE_INDEX, "--extra-index-url", "https://pypi.org/simple", "-r", DEPENDENCY_LOCK_SOURCE],
            description="Replaying the checked-in exact Windows dependency lock",
        )
    else:
        run(
            [python, "-m", "pip", "install", "--no-input", "-i", PADDLE_INDEX, "-r", ROOT / "requirements-paddle-cpu.txt"],
            description="Installing the pinned PaddlePaddle CPU runtime from the official CPU wheel index",
        )
        run(
            [
                python,
                "-m",
                "pip",
                "install",
                "--no-input",
                "-r",
                ROOT / "requirements.txt",
                "-c",
                ROOT / "requirements-paddle-cpu.txt",
            ],
            description="Installing the application runtime dependencies",
        )
        run(
            [python, "-m", "pip", "install", "--no-input", "-r", ROOT / "requirements-nllb.txt"],
            description="Installing CTranslate2; it is mandatory in the full release package",
        )
        run(
            [python, "-m", "pip", "install", "--no-input", "-r", ROOT / "requirements-build-windows.txt"],
            description="Installing the pinned PyInstaller toolchain",
        )
        _write_source_dependency_lock()

    try:
        run(
            [python, "-m", "pip", "install", "--no-input", "-r", ROOT / "requirements-wgcapture.txt"],
            description="Installing the optional Windows Graphics Capture backend",
        )
        return True
    except subprocess.CalledProcessError:
        if require_wgcapture:
            raise RuntimeError("WGCapture installation failed and --require-wgcapture was selected.")
        # Do not let a previous successful build leave an old optional install
        # behind and accidentally bundle it after this build reports fallback.
        subprocess.run(
            [python, "-m", "pip", "uninstall", "-y", "wgcapture"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        _write(
            "\n[WARNING] WGCapture is unavailable. The package will use the supported MSS capture fallback.\n"
        )
        return False


def _probe_import(module_name: str, distribution_name: str) -> None:
    command = [
        sys.executable,
        "-c",
        "import importlib; importlib.import_module(%r)" % module_name,
    ]
    result = subprocess.run(
        command,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if result.stdout:
        _write(result.stdout)
    if result.stderr:
        _write(result.stderr)
    if result.returncode != 0:
        raise RuntimeError(
            f"Required dependency import failed: {distribution_name} ({module_name}). "
            f"Exit code: {result.returncode}. See release\\build.log."
        )


def verify_imports(wgcapture_available: bool, require_wgcapture: bool = False) -> bool:
    log("Verifying required runtime imports in isolated processes")
    for module_name, distribution_name in REQUIRED_IMPORTS.items():
        _write(f"\n[Import check] {distribution_name} / {module_name}\n")
        _probe_import(module_name, distribution_name)

    if wgcapture_available:
        _write("\n[Import check] WGCapture / wgcapture.Capturer\n")
        result = subprocess.run(
            [sys.executable, "-c", "from wgcapture import Capturer; print(Capturer)"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        _write(result.stdout or "")
        _write(result.stderr or "")
        if result.returncode != 0:
            if require_wgcapture:
                raise RuntimeError("WGCapture installed but its required Capturer API cannot be imported.")
            log("WGCapture import failed; removing the optional backend and keeping the MSS fallback")
            uninstall = subprocess.run(
                [sys.executable, "-m", "pip", "uninstall", "-y", "wgcapture"],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            _write(uninstall.stdout or "")
            _write(uninstall.stderr or "")
            if uninstall.returncode != 0:
                raise RuntimeError("Could not remove the broken optional WGCapture installation.")
            wgcapture_available = False

    paddle_version = importlib.metadata.version("paddlepaddle")
    if paddle_version != "3.2.0":
        raise RuntimeError(
            f"The release requires paddlepaddle==3.2.0, but {paddle_version} is installed. "
            "The CPU runtime version must remain pinned throughout dependency resolution."
        )
    _write(f"[OK] Pinned PaddlePaddle CPU runtime: {paddle_version}\n")
    run([sys.executable, "-m", "pip", "check"], description="Checking installed dependency consistency")
    return wgcapture_available


def uninstall_optional_wgcapture() -> None:
    """Remove an optional capture backend that cannot be used in the frozen app."""
    result = subprocess.run(
        [sys.executable, "-m", "pip", "uninstall", "-y", "wgcapture"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    _write(result.stdout or "")
    _write(result.stderr or "")
    if result.returncode != 0:
        raise RuntimeError("Could not remove the optional WGCapture package after its frozen test failed.")
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('wgcapture') is None else 1)",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if probe.returncode != 0:
        raise RuntimeError("WGCapture remains importable after uninstall; refusing to build an ambiguous fallback package.")
    run([sys.executable, "-m", "pip", "check"], description="Rechecking dependency consistency after optional backend removal")


def rebuild_without_wgcapture() -> None:
    """Rebuild the onedir package without the failed optional backend."""
    log("Rebuilding release without optional WGCapture; MSS will be the capture backend")
    uninstall_optional_wgcapture()
    for path in (BUILD_DIR, DIST_DIR):
        if path.exists():
            shutil.rmtree(path)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    run_pyinstaller()
    check_nllb_worker_executable()
    for mode in ("base", "qt", "ocr", "nllb"):
        check_frozen_runtime(mode)


def prepare_ocr_model_bundle(refresh: bool = False) -> dict[str, object]:
    """Download/cache and SHA-256 validate Tiny, Small and Medium model pairs."""
    command: list[str | Path] = [
        sys.executable,
        ROOT / "packaging" / "prepare_ocr_models.py",
        "--output-dir",
        OCR_MODEL_DIR,
    ]
    if refresh:
        command.append("--refresh")
    run(command, description="Preparing the official local PP-OCRv6 Tiny/Small/Medium model bundle")
    sys.path.insert(0, str(ROOT))
    from glass_translator.ocr.models import verify_model_manifest

    manifest = verify_model_manifest(OCR_MODEL_DIR, verify_hashes=True)
    if set(manifest.get("profiles", {})) != {"tiny", "small", "medium"}:
        raise RuntimeError("The OCR model preparation step did not produce all three profiles.")
    log("All six detector/recognizer model assets passed local SHA-256 and structure validation")
    return manifest


def run_quality_gates(skip_tests: bool) -> None:
    run(
        [sys.executable, "-m", "compileall", "-q", "glass_translator", "main.py", "packaging"],
        description="Compiling all application and packaging Python sources",
    )
    if skip_tests:
        _write("\n[WARNING] Unit tests were skipped by explicit request.\n")
        return
    run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        description="Running the complete unit-test suite",
    )



def _version_info_text(version: str, original_filename: str) -> str:
    parts = tuple(int(part) for part in version.split(".")) + (0,)
    version_tuple = ", ".join(str(part) for part in parts)
    strings = {
        "CompanyName": "Glass Translator Project",
        "FileDescription": "Glass Translator - Real-time OCR and Translation Overlay",
        "FileVersion": version,
        "InternalName": "GlassTranslatorNLLBWorker" if "Worker" in original_filename else "GlassTranslator",
        "LegalCopyright": "Copyright (c) Glass Translator Project",
        "OriginalFilename": original_filename,
        "ProductName": "Glass Translator",
        "ProductVersion": version,
    }
    rows = ",\n".join(f"                StringStruct(u'{key}', u'{value}')" for key, value in strings.items())
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({version_tuple}),
    prodvers=({version_tuple}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
    ),
  kids=[
    StringFileInfo([
      StringTable(
        u'040904B0',
        [
{rows}
        ])
      ]),
    VarFileInfo([VarStruct(u'Translation', [1033, 1200])])
  ]
)
"""


def write_windows_version_resources(version: str) -> None:
    METADATA_DIR.mkdir(parents=True, exist_ok=True)
    MAIN_VERSION_INFO.write_text(
        _version_info_text(version, "GlassTranslator.exe"), encoding="utf-8", newline="\n"
    )
    WORKER_VERSION_INFO.write_text(
        _version_info_text(version, "GlassTranslatorNLLBWorker.exe"), encoding="utf-8", newline="\n"
    )
    log("Generated matching Windows FileVersion/ProductVersion resources for both executables")


def run_pyinstaller() -> None:
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--log-level",
            "INFO",
            "--distpath",
            DIST_DIR,
            "--workpath",
            BUILD_DIR,
            SPEC_FILE,
        ],
        description="Building the Windows x64 PyInstaller onedir application",
    )
    if not EXE_PATH.is_file():
        raise RuntimeError(f"PyInstaller finished without the expected executable: {EXE_PATH}")
    if not WORKER_EXE_PATH.is_file():
        raise RuntimeError(f"PyInstaller finished without the NLLB worker executable: {WORKER_EXE_PATH}")
    if not (PACKAGE_DIR / "_internal").is_dir():
        raise RuntimeError("The PyInstaller onedir _internal directory is missing.")


def check_frozen_runtime(mode: str) -> None:
    log(f"Running frozen-package runtime test: {mode}")
    marker = BUILD_DIR / f"package-check-{mode}.json"
    marker.unlink(missing_ok=True)
    env = os.environ.copy()
    env["GLASSTRANSLATOR_PACKAGE_CHECK_FILE"] = str(marker)
    if mode == "qt":
        env["QT_QPA_PLATFORM"] = "offscreen"
    try:
        result = subprocess.run(
            [str(EXE_PATH), "--package-check", mode],
            cwd=PACKAGE_DIR,
            env=env,
            check=False,
            timeout=1200 if mode == "ocr" else 240,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        limit = 1200 if mode == "ocr" else 240
        raise RuntimeError(f"Frozen runtime check '{mode}' timed out after {limit} seconds.") from exc

    if result.stdout:
        _write(result.stdout)
    if result.stderr:
        _write(result.stderr)

    report: dict[str, object] = {}
    if marker.is_file():
        try:
            report = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {}

    if result.returncode != 0 or report.get("status") != "passed":
        details = report.get("traceback") or report.get("error") or "No diagnostic report was produced."
        raise RuntimeError(
            f"Frozen runtime check '{mode}' failed (exit code {result.returncode}).\n{details}\n"
            "The release package will not be published."
        )
    _write(f"[OK] Frozen runtime check passed: {mode}\n")



def check_nllb_worker_executable() -> None:
    """Verify native imports and the real stdin/stdout JSONL protocol."""
    log("Running the standalone NLLB worker native-import and protocol smoke test")
    if not WORKER_EXE_PATH.is_file():
        raise RuntimeError(f"NLLB worker executable is missing: {WORKER_EXE_PATH}")

    payload = "".join(
        json.dumps(item, ensure_ascii=True) + "\n"
        for item in (
            {"command": "self_check", "id": 7319},
            {"command": "shutdown", "id": 7320},
        )
    )
    startupinfo = None
    creationflags = 0
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        process = subprocess.Popen(
            [str(WORKER_EXE_PATH)],
            cwd=PACKAGE_DIR,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=startupinfo,
            creationflags=creationflags,
        )
        stdout, stderr = process.communicate(payload, timeout=120)
    except subprocess.TimeoutExpired as exc:
        process.kill()
        stdout, stderr = process.communicate()
        _write(stdout or "")
        _write(stderr or "")
        raise RuntimeError("NLLB worker native-import/protocol smoke test timed out after 120 seconds.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not start NLLB worker executable: {exc}") from exc

    _write(stdout or "")
    _write(stderr or "")
    if process.returncode != 0:
        raise RuntimeError(
            "NLLB worker failed during its native-import/protocol smoke test.\n"
            f"Exit code: {process.returncode}\n"
            f"Stdout:\n{stdout or '<empty>'}\n"
            f"Stderr:\n{stderr or '<empty>'}"
        )

    responses: list[dict[str, object]] = []
    for line in (stdout or "").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RuntimeError("NLLB worker returned invalid JSON on stdout.") from exc
        if not isinstance(item, dict):
            raise RuntimeError("NLLB worker protocol response is not a JSON object.")
        responses.append(item)

    if len(responses) != 2:
        raise RuntimeError(
            f"NLLB worker returned {len(responses)} protocol lines; expected exactly two.\n"
            f"Received responses: {responses!r}\n"
            f"Stderr: {stderr or '<empty>'}"
        )
    native_check, shutdown = responses
    if (
        native_check.get("id") != 7319
        or native_check.get("ok") is not True
        or not native_check.get("ctranslate2")
        or not native_check.get("tokenizers")
    ):
        raise RuntimeError(f"NLLB worker native import check failed: {native_check!r}")
    if shutdown.get("id") != 7320 or shutdown.get("ok") is not True or shutdown.get("shutdown") is not True:
        raise RuntimeError(f"NLLB worker shutdown protocol response is invalid: {shutdown!r}")
    _write(
        "[OK] Worker loaded CTranslate2 "
        f"{native_check['ctranslate2']} and Tokenizers {native_check['tokenizers']}; JSONL protocol passed.\n"
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_dependency_lock(destination: Path) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "pip", "freeze", "--all"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    lock_text = "# Exact Python distributions resolved for this Glass Translator build.\n" + result.stdout.strip() + "\n"
    destination.write_text(lock_text, encoding="utf-8", newline="\n")
    return lock_text


def _installed_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for distribution in importlib.metadata.distributions():
        name = distribution.metadata.get("Name")
        version = distribution.version
        if name and version:
            versions[name] = version
    return dict(sorted(versions.items(), key=lambda item: item[0].casefold()))


def _copy_release_docs(destination: Path) -> None:
    for source_relative, target_name in DISTRIBUTION_DOCS:
        source = ROOT / source_relative
        if not source.is_file():
            raise RuntimeError(f"Required release document is missing: {source_relative}")
        shutil.copy2(source, destination / target_name)


def _write_file_manifest(package_root: Path) -> None:
    manifest_path = package_root / "RELEASE_MANIFEST.sha256"
    rows: list[str] = []
    for path in sorted(package_root.rglob("*")):
        if path.is_file() and path != manifest_path:
            rows.append(f"{sha256_file(path)}  {path.relative_to(package_root).as_posix()}")
    manifest_path.write_text("\n".join(rows) + "\n", encoding="ascii", newline="\n")


def validate_file_manifest(package_root: Path) -> None:
    """Verify every manifest entry and require complete, traversal-safe coverage."""
    manifest_path = package_root / "RELEASE_MANIFEST.sha256"
    if not manifest_path.is_file():
        raise RuntimeError("The staged release is missing RELEASE_MANIFEST.sha256.")

    listed: dict[str, str] = {}
    for line_number, raw_line in enumerate(manifest_path.read_text(encoding="ascii").splitlines(), start=1):
        if not raw_line.strip():
            continue
        try:
            digest, relative_name = raw_line.split("  ", 1)
        except ValueError as exc:
            raise RuntimeError(f"Malformed release manifest line {line_number}.") from exc
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise RuntimeError(f"Invalid SHA-256 digest on manifest line {line_number}.")
        relative_path = PurePosixPath(relative_name)
        if (
            relative_path.is_absolute()
            or not relative_path.parts
            or ".." in relative_path.parts
            or "\\" in relative_name
            or ":" in relative_name
        ):
            raise RuntimeError(f"Unsafe path in release manifest line {line_number}: {relative_name!r}")
        normalized_name = relative_path.as_posix()
        if normalized_name in listed:
            raise RuntimeError(f"Duplicate release manifest path: {normalized_name}")
        target = package_root.joinpath(*relative_path.parts)
        if not target.is_file():
            raise RuntimeError(f"Manifest entry points to a missing file: {normalized_name}")
        actual_digest = sha256_file(target)
        if actual_digest != digest:
            raise RuntimeError(f"SHA-256 mismatch for staged file: {normalized_name}")
        listed[normalized_name] = digest

    expected = {
        path.relative_to(package_root).as_posix()
        for path in package_root.rglob("*")
        if path.is_file() and path != manifest_path
    }
    actual = set(listed)
    if expected != actual:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        details = []
        if missing:
            details.append("unlisted files: " + ", ".join(missing[:10]))
        if extra:
            details.append("unexpected entries: " + ", ".join(extra[:10]))
        raise RuntimeError("Release manifest coverage is incomplete (" + "; ".join(details) + ").")


def stage_package(version: str, wgcapture_available: bool) -> Path:
    stage_dir = STAGING_ROOT / "GlassTranslator"
    STAGING_ROOT.mkdir(parents=True, exist_ok=True)
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    shutil.copytree(PACKAGE_DIR, stage_dir)

    _copy_release_docs(stage_dir)
    shutil.copy2(ROOT / "scripts" / "run_portable_windows.bat", stage_dir / "Run_Portable.bat")
    shutil.copy2(VERSION_FILE, stage_dir / "VERSION")

    lock_path = RELEASE_DIR / "BUILD_ENVIRONMENT.lock.txt"
    write_dependency_lock(lock_path)
    shutil.copy2(lock_path, stage_dir / lock_path.name)

    build_info = {
        "application": "Glass Translator",
        "version": version,
        "target": "windows-x64",
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "architecture": platform.machine(),
        "package_type": "PyInstaller onedir",
        "capture_backend": "WGCapture with MSS fallback" if wgcapture_available else "MSS fallback",
        "offline_translation_runtime": "CTranslate2 bundled",
        "ocr_runtime": "PaddlePaddle CPU + PaddleOCR bundled",
        "model_weights_included": {"ocr": True, "marian": False, "nllb": False},
        "ocr_model_bundle": "PP-OCRv6 Tiny/Small/Medium detector + recognizer; local SHA-256 manifest verified",
        "ocr_model_manifest_sha256": sha256_file(OCR_MODEL_DIR / "model_manifest.json"),
        "model_weights_policy": "All six PP-OCRv6 assets are bundled. Marian and NLLB translation weights remain user-managed.",
        "project_license": "No project-level LICENSE file was present in the source package; public redistribution terms remain to be selected by the project owner.",
        "code_signed": False,
        "code_signing_note": "Unsigned Windows executable; signing requires a trusted code-signing certificate.",
        "dependency_lock": lock_path.name,
        "dependency_versions": _installed_versions(),
        "built_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (stage_dir / "BUILD_INFO.json").write_text(
        json.dumps(build_info, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    _write_file_manifest(stage_dir)
    validate_staged_package(stage_dir)
    return stage_dir


def validate_staged_package(stage_dir: Path) -> None:
    required_files = (
        "GlassTranslator.exe",
        "GlassTranslatorNLLBWorker.exe",
        "Run_Portable.bat",
        "VERSION",
        "BUILD_INFO.json",
        "BUILD_ENVIRONMENT.lock.txt",
        "RELEASE_MANIFEST.sha256",
        "THIRD_PARTY_NOTICES.md",
        "README_FA.md",
    )
    missing = [name for name in required_files if not (stage_dir / name).is_file()]
    if missing:
        raise RuntimeError("The staged release is incomplete; missing: " + ", ".join(missing))
    internal_dir = stage_dir / "_internal"
    if not internal_dir.is_dir():
        raise RuntimeError("The staged release is missing the PyInstaller _internal runtime directory.")
    from glass_translator.ocr.models import verify_model_manifest
    verify_model_manifest(internal_dir / "models" / "ocr", verify_hashes=True)
    for exe_name in ("GlassTranslator.exe", "GlassTranslatorNLLBWorker.exe"):
        exe_size = (stage_dir / exe_name).stat().st_size
        if exe_size < 100_000:
            raise RuntimeError(f"The executable {exe_name} is unexpectedly small ({exe_size} bytes).")
    for path in stage_dir.rglob("*"):
        if path.is_file() and path.suffix.casefold() in {".log", ".pyc", ".pyo"}:
            raise RuntimeError(f"A build cache or diagnostic file leaked into the release package: {path}")
    validate_file_manifest(stage_dir)


def create_release_archive(version: str, stage_dir: Path) -> tuple[Path, Path]:
    """Create and validate a ZIP privately, then atomically publish it."""
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    archive_path = RELEASE_DIR / f"GlassTranslator-Windows-x64-v{version}.zip"
    checksum_path = archive_path.with_suffix(archive_path.suffix + ".sha256")
    temporary_archive = archive_path.with_suffix(archive_path.suffix + ".tmp")
    temporary_checksum = checksum_path.with_suffix(checksum_path.suffix + ".tmp")
    for path in (archive_path, checksum_path, temporary_archive, temporary_checksum):
        path.unlink(missing_ok=True)

    try:
        with zipfile.ZipFile(
            temporary_archive,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=1,
            allowZip64=True,
        ) as archive:
            for path in sorted(stage_dir.rglob("*")):
                if path.is_file():
                    archive.write(path, Path("GlassTranslator") / path.relative_to(stage_dir))

        # Verify the archive can be read, every member is intact, and no staged
        # file was omitted or introduced before publishing the versioned ZIP.
        with zipfile.ZipFile(temporary_archive, "r") as archive:
            bad_member = archive.testzip()
            if bad_member is not None:
                raise RuntimeError(f"Release ZIP integrity check failed at: {bad_member}")
            names = set(archive.namelist())
            expected_names = {
                "GlassTranslator/" + path.relative_to(stage_dir).as_posix()
                for path in stage_dir.rglob("*")
                if path.is_file()
            }
            if names != expected_names:
                missing = sorted(expected_names - names)
                extra = sorted(names - expected_names)
                raise RuntimeError(
                    "Release ZIP contents differ from the validated staging directory. "
                    f"Missing: {missing[:10]}; extra: {extra[:10]}"
                )
            for required_name in (
                "GlassTranslator/GlassTranslator.exe",
                "GlassTranslator/GlassTranslatorNLLBWorker.exe",
                "GlassTranslator/RELEASE_MANIFEST.sha256",
                "GlassTranslator/BUILD_INFO.json",
                "GlassTranslator/_internal/models/ocr/model_manifest.json",
            ):
                if required_name not in names:
                    raise RuntimeError(f"Release ZIP is missing required file: {required_name}")

        digest = sha256_file(temporary_archive)
        temporary_checksum.write_text(
            f"{digest}  {archive_path.name}\n", encoding="ascii", newline="\n"
        )
        temporary_archive.replace(archive_path)
        temporary_checksum.replace(checksum_path)
        return archive_path, checksum_path
    except Exception:
        for path in (archive_path, checksum_path, temporary_archive, temporary_checksum):
            path.unlink(missing_ok=True)
        raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and validate the Glass Translator Windows x64 release.")
    parser.add_argument("--skip-tests", action="store_true", help="Skip unit tests (not recommended for release builds).")
    parser.add_argument(
        "--require-wgcapture",
        action="store_true",
        help="Fail if WGCapture cannot be installed; otherwise the MSS fallback is used.",
    )
    parser.add_argument(
        "--refresh-dependency-lock",
        action="store_true",
        help="Resolve the declared requirements again and replace the checked-in Windows lock.",
    )
    parser.add_argument(
        "--refresh-ocr-models",
        action="store_true",
        help="Discard the verified PP-OCRv6 cache and download all six model assets again.",
    )
    args = parser.parse_args(argv)

    global _LOG_HANDLE
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        with LOG_PATH.open("w", encoding="utf-8", errors="replace", newline="\n") as log_handle:
            _LOG_HANDLE = log_handle
            log("Starting the authoritative Windows release pipeline")
            validate_host()
            version = read_version()
            log(f"Preparing Glass Translator {version} for Windows x64")
            reset_previous_outputs()
            write_windows_version_resources(version)

            wgcapture_available = install_dependencies(
                args.require_wgcapture,
                refresh_dependency_lock=args.refresh_dependency_lock,
            )
            wgcapture_available = verify_imports(wgcapture_available, args.require_wgcapture)
            run_quality_gates(args.skip_tests)
            prepare_ocr_model_bundle(refresh=args.refresh_ocr_models)
            run_pyinstaller()
            check_nllb_worker_executable()

            # Each native runtime is tested in a separate frozen process. This
            # avoids conflating Paddle and CTranslate2 DLL initialization.
            for mode in ("base", "qt", "ocr", "nllb"):
                check_frozen_runtime(mode)
            if wgcapture_available:
                try:
                    check_frozen_runtime("capture")
                except RuntimeError:
                    if args.require_wgcapture:
                        raise
                    rebuild_without_wgcapture()
                    wgcapture_available = False

            stage_dir = stage_package(version, wgcapture_available)
            archive_path, checksum_path = create_release_archive(version, stage_dir)
            elapsed = time.monotonic() - started

            log("RELEASE BUILD SUCCEEDED")
            _write(f"Version : {version}\n")
            _write(f"EXE     : {EXE_PATH}\n")
            _write(f"Worker  : {WORKER_EXE_PATH}\n")
            _write(f"Folder  : {stage_dir}\n")
            _write(f"ZIP     : {archive_path}\n")
            _write(f"SHA256  : {checksum_path}\n")
            _write(f"Capture : {'WGCapture + MSS fallback' if wgcapture_available else 'MSS fallback'}\n")
            _write(f"Elapsed : {elapsed:.1f} seconds\n")
            _write(f"Log     : {LOG_PATH}\n")
            return 0
    except subprocess.CalledProcessError as exc:
        _LOG_HANDLE = None
        _append_failure_log(f"\n[ERROR] Command failed with exit code {exc.returncode}: {exc.cmd}\n")
    except Exception as exc:
        _LOG_HANDLE = None
        _append_failure_log(f"\n[ERROR] {type(exc).__name__}: {exc}\n")
    finally:
        _LOG_HANDLE = None

    _append_failure_log("\nBUILD FAILED. No new release ZIP has been published by this run.\n")
    _append_failure_log(f"Diagnostic log: {LOG_PATH}\n")
    return 1


def _append_failure_log(message: str) -> None:
    sys.stdout.write(message)
    sys.stdout.flush()
    try:
        with LOG_PATH.open("a", encoding="utf-8", errors="replace", newline="\n") as handle:
            handle.write(message)
    except OSError:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
