from __future__ import annotations

"""Resolve the immutable, bundled PP-OCRv6 model assets.

The release package ships all three English OCR profiles. This module never
falls back to PaddleOCR's network model resolver: a missing/corrupt bundle is a
startup error with an actionable diagnostic, not a silent download attempt.
"""

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

MODEL_SCHEMA_VERSION = 1
PROFILE_TIERS = {
    "fast": "tiny",
    "balanced": "small",
    "accurate": "medium",
}
REQUIRED_MODEL_FILES = ("inference.json", "inference.pdiparams", "inference.yml")
PINNED_MODEL_REPOSITORIES = {
    "tiny": {
        "det": {"repo": "PaddlePaddle/PP-OCRv6_tiny_det", "revision": "d3177d4e5551463292a61e27cfca2b53e7c3fe9d"},
        "rec": {"repo": "PaddlePaddle/PP-OCRv6_tiny_rec", "revision": "0736086f72f666350ebcdc0c3a504eeac89cdfad"},
    },
    "small": {
        "det": {"repo": "PaddlePaddle/PP-OCRv6_small_det", "revision": "106c97591b235f607453300d9fc8c1cad1b25488"},
        "rec": {"repo": "PaddlePaddle/PP-OCRv6_small_rec", "revision": "bd619643acac4b9650c040234da8d944476ee3f1"},
    },
    "medium": {
        "det": {"repo": "PaddlePaddle/PP-OCRv6_medium_det", "revision": "8e0f56fb2ef86b461d99cfc7ac5c137738985f61"},
        "rec": {"repo": "PaddlePaddle/PP-OCRv6_medium_rec", "revision": "e5a92bcbc5cc1b494628e458d267778f0704fd7c"},
    },
}


def model_root() -> Path:
    """Return the model directory in source, frozen, or explicit test layouts."""
    override = os.environ.get("GLASSTRANSLATOR_OCR_MODELS_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        return Path(frozen_root).resolve() / "models" / "ocr"

    project_root = Path(__file__).resolve().parents[2]
    return project_root / "build" / "ocr-models"


def profile_model_dirs(profile: Any, root: Path | None = None) -> tuple[Path, Path]:
    """Return local detector and recognizer model directories for a UI profile."""
    key = str(profile or "fast").strip().casefold()
    tier = PROFILE_TIERS.get(key, PROFILE_TIERS["fast"])
    base = (root or model_root()).resolve()
    return base / tier / "det", base / tier / "rec"


def validate_model_directory(path: Path, expected_model_name: str | None = None) -> None:
    missing = [name for name in REQUIRED_MODEL_FILES if not (path / name).is_file()]
    if missing:
        raise FileNotFoundError(
            f"OCR model directory is incomplete: {path}. Missing: {', '.join(missing)}"
        )
    config_path = path / "inference.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"OCR model configuration is unreadable: {config_path}: {exc}") from exc
    if not isinstance(config, dict):
        raise RuntimeError(f"OCR model configuration must be a JSON object: {config_path}")
    yaml_path = path / "inference.yml"
    yaml_text = yaml_path.read_text(encoding="utf-8", errors="replace")
    if expected_model_name and expected_model_name not in yaml_text:
        raise RuntimeError(
            f"OCR model configuration does not identify {expected_model_name}: {yaml_path}"
        )
    weights = path / "inference.pdiparams"
    if weights.stat().st_size < 1024:
        raise RuntimeError(f"OCR model weights are unexpectedly small: {weights}")


def resolve_profile_models(profile: Any, root: Path | None = None) -> tuple[Path, Path]:
    """Return validated local model paths; never contact the network."""
    detector_dir, recognizer_dir = profile_model_dirs(profile, root)
    try:
        tier = PROFILE_TIERS.get(str(profile or "fast").strip().casefold(), "tiny")
        validate_model_directory(detector_dir, f"PP-OCRv6_{tier}_det")
        validate_model_directory(recognizer_dir, f"PP-OCRv6_{tier}_rec")
    except (OSError, RuntimeError) as exc:
        tier = PROFILE_TIERS.get(str(profile or "fast").strip().casefold(), "tiny")
        raise RuntimeError(
            f"مدل‌های محلی PaddleOCR برای پروفایل {tier} ناقص یا خراب هستند. "
            f"مسیر مدل‌ها: {detector_dir.parent.parent}. بسته انتشار باید هر شش مدل OCR را همراه داشته باشد. "
            f"جزئیات: {exc}"
        ) from exc
    return detector_dir, recognizer_dir


def verify_model_manifest(root: Path | None = None, *, verify_hashes: bool = True) -> dict[str, Any]:
    """Verify all bundled profiles against their generated SHA-256 manifest."""
    base = (root or model_root()).resolve()
    manifest_path = base / "model_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"OCR model manifest is missing or invalid: {manifest_path}: {exc}") from exc

    if manifest.get("schema_version") != MODEL_SCHEMA_VERSION:
        raise RuntimeError(
            f"Unsupported OCR model manifest schema: {manifest.get('schema_version')!r}"
        )
    if manifest.get("family") != "PP-OCRv6":
        raise RuntimeError("OCR model manifest does not describe the PP-OCRv6 model family.")
    if manifest.get("package") != "paddleocr==3.8.0":
        raise RuntimeError("OCR model manifest targets an unsupported PaddleOCR package version.")

    profiles = manifest.get("profiles")
    if not isinstance(profiles, dict):
        raise RuntimeError("OCR model manifest has no profiles object.")

    for tier in ("tiny", "small", "medium"):
        profile = profiles.get(tier)
        if not isinstance(profile, dict):
            raise RuntimeError(f"OCR model manifest is missing profile: {tier}")
        for component in ("det", "rec"):
            component_info = profile.get(component)
            if not isinstance(component_info, dict):
                raise RuntimeError(f"OCR model manifest is missing {tier}/{component}.")
            source = PINNED_MODEL_REPOSITORIES[tier][component]
            if component_info.get("repo") != source["repo"]:
                raise RuntimeError(f"Unexpected source repository for {tier}/{component}.")
            revision = component_info.get("revision")
            if revision != source["revision"]:
                raise RuntimeError(f"Unpinned or unexpected source revision for {tier}/{component}.")
            directory = base / tier / component
            validate_model_directory(directory, f"PP-OCRv6_{tier}_{component}")
            files = component_info.get("files")
            if not isinstance(files, dict):
                raise RuntimeError(f"OCR model manifest has no file hashes for {tier}/{component}.")
            for filename in REQUIRED_MODEL_FILES:
                file_record = files.get(filename)
                target = directory / filename
                expected = file_record.get("sha256") if isinstance(file_record, dict) else file_record
                if not isinstance(expected, str) or len(expected) != 64:
                    raise RuntimeError(f"Invalid SHA-256 record for {tier}/{component}/{filename}.")
                if isinstance(file_record, dict):
                    expected_size = file_record.get("size")
                    if expected_size is not None and expected_size != target.stat().st_size:
                        raise RuntimeError(f"File size mismatch for OCR asset: {tier}/{component}/{filename}")
                if verify_hashes:
                    digest = hashlib.sha256()
                    with target.open("rb") as handle:
                        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                            digest.update(chunk)
                    if digest.hexdigest() != expected:
                        raise RuntimeError(f"SHA-256 mismatch for OCR asset: {tier}/{component}/{filename}")
    return manifest
