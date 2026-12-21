from __future__ import annotations

"""Pinned, resumable downloads for optional NLLB-200 Fast and Quality models.

The model weights are not bundled with Glass Translator. Both model variants
are distributed under CC-BY-NC-4.0 and are therefore non-commercial only.
"""

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from glass_translator.config import BASE_DIR
from glass_translator.version import USER_AGENT

MODEL_LICENSE = "CC-BY-NC-4.0"
HF_ENDPOINT = os.environ.get("GLASS_TRANSLATOR_HF_ENDPOINT", "https://huggingface.co").rstrip("/")
INSTALLED_MARKER = ".installed.json"


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int | None
    sha256: str | None = None


@dataclass(frozen=True)
class NLLBModelSpec:
    profile: str
    label: str
    repo: str
    revision: str
    directory_name: str
    files: tuple[ModelFile, ...]
    estimated_total_bytes: int
    beam_size: int
    max_decoding_length: int


FAST_MODEL_REPO = "JustFrederik/nllb-200-distilled-600M-ct2-int8"
FAST_MODEL_REVISION = "302d78f00e6fdb50a1064059df7c392b735e9d05"
FAST_MODEL_FILES = (
    ModelFile("model.bin", 622_595_991, "ed1beaf75134de7505315a5223162f56acff397eff6b50638a500d3936fe707b"),
    ModelFile("config.json", 159),
    ModelFile("shared_vocabulary.txt", 2_568_098, "a132a83330f45514c2476eb81d1d69b3c41762264d16ce0a7ea982e5d6c728e5"),
    ModelFile("special_tokens_map.json", 3_548),
    ModelFile("tokenizer_config.json", 564),
    ModelFile("tokenizer.json", 17_331_176, "e316b82de11d0f951f370943b3c438311629547285129b0b81dadabd01bca665"),
    ModelFile("sentencepiece.bpe.model", 4_852_054, "14bb8dfb35c0ffdea7bc01e56cea38b9e3d5efcdcb9c251d6b40538e1aab555a"),
)

# This is the larger, non-distilled NLLB-200 1.3B model (the LingoLay
# "Quality" tier). Hugging Face reports about 1.41 GB for the full repository.
# The large model.bin size is intentionally read from the immutable Hub
# revision's Content-Length/Content-Range rather than guessed from a rounded GB
# display value; its actual size is recorded in the installation marker.
QUALITY_MODEL_REPO = "JustFrederik/nllb-200-1.3B-ct2-int8"
QUALITY_MODEL_REVISION = "130b0414988a40bcd8cbd88404c6dac72d6fcaef"
QUALITY_MODEL_FILES = (
    # SHA-256 values are taken from the pinned Hugging Face repository revision.
    # The model.bin size is recorded from the completed HTTP response, while the
    # digest pins its exact content independently of rounded Hub size labels.
    ModelFile(
        "model.bin",
        None,
        "45f1c00ec0c4ffc7f0342e0b49524424674f28b1acdb5d5ff098f9af10498e6e",
    ),
    ModelFile("config.json", 159),
    ModelFile("sentencepiece.bpe.model", 4_852_054),
    ModelFile("shared_vocabulary.txt", 2_568_098),
    ModelFile("special_tokens_map.json", 3_548),
    ModelFile(
        "tokenizer.json",
        17_331_176,
        "e316b82de11d0f951f370943b3c438311629547285129b0b81dadabd01bca665",
    ),
    ModelFile("tokenizer_config.json", 564),
)

MODEL_SPECS: dict[str, NLLBModelSpec] = {
    "fast": NLLBModelSpec(
        profile="fast",
        label="NLLB-200 Fast · Distilled 600M",
        repo=FAST_MODEL_REPO,
        revision=FAST_MODEL_REVISION,
        directory_name="nllb-200-fast-ct2-int8",
        files=FAST_MODEL_FILES,
        estimated_total_bytes=sum(item.size or 0 for item in FAST_MODEL_FILES),
        beam_size=2,
        max_decoding_length=80,
    ),
    "quality": NLLBModelSpec(
        profile="quality",
        label="NLLB-200 Quality · 1.3B",
        repo=QUALITY_MODEL_REPO,
        revision=QUALITY_MODEL_REVISION,
        directory_name="nllb-200-quality-1.3b-ct2-int8",
        files=QUALITY_MODEL_FILES,
        estimated_total_bytes=1_410_000_000,
        beam_size=3,
        max_decoding_length=96,
    ),
}

FAST_MODEL_DIR = Path(BASE_DIR) / "models" / MODEL_SPECS["fast"].directory_name
QUALITY_MODEL_DIR = Path(BASE_DIR) / "models" / MODEL_SPECS["quality"].directory_name

# Backward-compatible names used by existing code/tests for the Fast profile.
MODEL_REPO = FAST_MODEL_REPO
MODEL_REVISION = FAST_MODEL_REVISION
MODEL_HOME = "https://huggingface.co/facebook/nllb-200-distilled-600M"
MODEL_DIR = FAST_MODEL_DIR
MODEL_FILES = FAST_MODEL_FILES
TOTAL_BYTES = MODEL_SPECS["fast"].estimated_total_bytes
QUALITY_TOTAL_BYTES = MODEL_SPECS["quality"].estimated_total_bytes

_DOWNLOAD_LOCK = threading.Lock()
# Avoid re-hashing the 1.3 GB Quality weights on every status refresh. A file is
# revalidated whenever its size, modification time, path, or expected digest changes.
_HASH_VALIDATION_CACHE: dict[tuple[str, int, int, str], bool] = {}


class NLLBModelError(RuntimeError):
    """Actionable model download or installation error."""


class NLLBDownloadCancelled(NLLBModelError):
    """Raised when a user cancels a model download."""


def get_model_spec(profile: str = "fast") -> NLLBModelSpec:
    key = str(profile or "fast").strip().lower()
    try:
        return MODEL_SPECS[key]
    except KeyError as exc:
        raise NLLBModelError(f"پروفایل مدل NLLB ناشناخته است: {profile}") from exc


def get_model_dir(profile: str = "fast") -> Path:
    return FAST_MODEL_DIR if str(profile).lower() == "fast" else QUALITY_MODEL_DIR


def _profile_manifest(profile: str = "fast") -> tuple[str, str, tuple[ModelFile, ...], Path, int]:
    """Return manifest values; preserve patchable legacy globals for Fast tests."""
    if str(profile).lower() == "fast":
        return MODEL_REPO, MODEL_REVISION, MODEL_FILES, MODEL_DIR, TOTAL_BYTES
    spec = get_model_spec(profile)
    return spec.repo, spec.revision, spec.files, QUALITY_MODEL_DIR, spec.estimated_total_bytes


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_is_valid(path: Path, item: ModelFile, verify_hash: bool = True) -> bool:
    try:
        if not path.is_file():
            return False
        stat = path.stat()
        size = stat.st_size
        if item.size is not None and size != item.size:
            return False
        if item.size is None and size <= 0:
            return False
        if not (verify_hash and item.sha256):
            return True

        cache_key = (str(path.resolve()), size, stat.st_mtime_ns, item.sha256)
        cached_result = _HASH_VALIDATION_CACHE.get(cache_key)
        if cached_result is not None:
            return cached_result
        is_valid = _sha256(path) == item.sha256
        _HASH_VALIDATION_CACHE[cache_key] = is_valid
        return is_valid
    except OSError:
        return False


def model_is_installed(model_dir: str | Path | None = None, profile: str = "fast") -> bool:
    repo, revision, files, default_dir, _ = _profile_manifest(profile)
    folder = Path(model_dir) if model_dir is not None else default_dir
    marker = folder / INSTALLED_MARKER
    if not marker.is_file():
        return False
    try:
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        if metadata.get("repo") != repo or metadata.get("revision") != revision:
            return False
        recorded_files = metadata.get("files", {})
        for item in files:
            path = folder / item.name
            # Verify every pinned digest on first check in this process. This is
            # especially important for Quality 1.3B: its weight file previously
            # had no pinned checksum and was accepted by size alone.
            if not _file_is_valid(
                path,
                item,
                verify_hash=(str(profile).lower() == "quality"),
            ):
                return False
            # Quality's large model.bin has no hard-coded rounded size. Match the
            # exact byte count captured when this pinned revision was downloaded.
            if item.size is None:
                recorded = recorded_files.get(item.name, {}) if isinstance(recorded_files, dict) else {}
                if int(recorded.get("size", 0) or 0) != path.stat().st_size:
                    return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def _response_total_size(response: requests.Response, offset: int) -> int | None:
    content_range = response.headers.get("Content-Range", "")
    if content_range and "/" in content_range:
        total_part = content_range.rsplit("/", 1)[-1].strip()
        if total_part.isdigit():
            return int(total_part)
    content_length = response.headers.get("Content-Length", "")
    if content_length.isdigit():
        return offset + int(content_length) if response.status_code == 206 else int(content_length)
    return None


def _download_one(
    item: ModelFile,
    folder: Path,
    session: requests.Session,
    overall_before: int,
    total_bytes: int,
    progress: Callable[[int, int, str], None] | None,
    cancel_event: threading.Event | None,
    repo: str,
    revision: str,
) -> int:
    destination = folder / item.name
    if _file_is_valid(destination, item, verify_hash=True):
        if progress:
            progress(overall_before + destination.stat().st_size, total_bytes, item.name)
        return destination.stat().st_size

    partial = destination.with_name(destination.name + ".part")
    if partial.exists() and item.size is not None and partial.stat().st_size > item.size:
        partial.unlink(missing_ok=True)

    # A process can be interrupted after the final response bytes are flushed
    # but before the temporary file is atomically promoted. Recover that fully
    # downloaded file locally instead of issuing a Range request that may get
    # HTTP 416 from the Hub.
    if _file_is_valid(partial, item, verify_hash=True):
        recovered_size = partial.stat().st_size
        os.replace(partial, destination)
        if progress:
            progress(overall_before + recovered_size, total_bytes, item.name)
        return recovered_size

    url = f"{HF_ENDPOINT}/{repo}/resolve/{revision}/{item.name}"
    last_error: Exception | None = None
    for attempt in range(3):
        if cancel_event is not None and cancel_event.is_set():
            raise NLLBDownloadCancelled("دانلود مدل توسط کاربر لغو شد؛ بخش دریافت‌شده برای ادامه نگه داشته شد.")

        offset = partial.stat().st_size if partial.exists() else 0
        headers = {"User-Agent": USER_AGENT}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            with session.get(url, headers=headers, stream=True, timeout=(10, 30), allow_redirects=True) as response:
                if offset and response.status_code == 416:
                    # The partial offset is no longer accepted by the server.
                    # Discard it before retrying so the next attempt starts at
                    # byte zero instead of repeating the same invalid Range.
                    partial.unlink(missing_ok=True)
                    if attempt < 2:
                        continue
                    raise NLLBModelError(
                        f"سرور ادامه دانلود {item.name} را نپذیرفت؛ فایل موقت حذف شد. دوباره تلاش کن."
                    )
                if offset and response.status_code == 206:
                    content_range = response.headers.get("Content-Range", "")
                    if content_range and not content_range.startswith(f"bytes {offset}-"):
                        partial.unlink(missing_ok=True)
                        raise NLLBModelError(f"پاسخ ادامه دانلود برای {item.name} معتبر نیست.")
                    write_mode = "ab"
                else:
                    response.raise_for_status()
                    offset = 0
                    write_mode = "wb"

                expected_size = item.size or _response_total_size(response, offset)
                with partial.open(write_mode) as handle:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if cancel_event is not None and cancel_event.is_set():
                            raise NLLBDownloadCancelled("دانلود لغو شد؛ فایل موقت برای ادامه نگه داشته شد.")
                        if not chunk:
                            continue
                        handle.write(chunk)
                        current_size = partial.stat().st_size
                        if progress:
                            progress(overall_before + current_size, total_bytes, item.name)

            actual_size = partial.stat().st_size if partial.exists() else 0
            if item.size is not None and actual_size != item.size:
                raise NLLBModelError(
                    f"حجم فایل {item.name} کامل نیست ({actual_size:,} از {item.size:,} بایت). "
                    "دانلود را دوباره اجرا کن تا از ادامه فایل استفاده شود."
                )
            if expected_size is not None and actual_size != expected_size:
                raise NLLBModelError(
                    f"حجم دریافتی {item.name} ناقص است ({actual_size:,} از {expected_size:,} بایت). "
                    "دانلود را دوباره اجرا کن تا ادامه پیدا کند."
                )
            if actual_size <= 0:
                raise NLLBModelError(f"فایل {item.name} خالی دریافت شده است.")
            if item.sha256:
                actual_hash = _sha256(partial)
                if actual_hash != item.sha256:
                    partial.unlink(missing_ok=True)
                    raise NLLBModelError(f"اعتبارسنجی SHA-256 فایل {item.name} ناموفق بود؛ فایل خراب حذف شد.")
            os.replace(partial, destination)
            if progress:
                progress(overall_before + actual_size, total_bytes, item.name)
            return actual_size
        except NLLBDownloadCancelled:
            raise
        except NLLBModelError:
            raise
        except (requests.RequestException, OSError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.0 + attempt)
                continue

    raise NLLBModelError(
        f"دریافت {item.name} از Hugging Face ناموفق بود. اتصال را بررسی کن یا آدرس آینه را با متغیر "
        f"GLASS_TRANSLATOR_HF_ENDPOINT تنظیم کن. جزئیات: {last_error}"
    ) from last_error


def download_nllb_model(
    progress: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    model_dir: str | Path | None = None,
    profile: str = "fast",
) -> Path:
    """Download and validate one pinned NLLB profile in a worker thread."""
    repo, revision, files, default_dir, total_bytes = _profile_manifest(profile)
    folder = Path(model_dir) if model_dir is not None else default_dir
    folder.mkdir(parents=True, exist_ok=True)
    with _DOWNLOAD_LOCK, requests.Session() as session:
        if model_is_installed(folder, profile=profile):
            if progress:
                progress(total_bytes, total_bytes, "مدل از قبل نصب شده است")
            return folder

        (folder / INSTALLED_MARKER).unlink(missing_ok=True)
        completed = 0
        installed_file_sizes: dict[str, dict[str, int | str | None]] = {}
        for item in files:
            actual_size = _download_one(
                item, folder, session, completed, total_bytes, progress, cancel_event, repo, revision
            )
            installed_file_sizes[item.name] = {"size": actual_size, "sha256": item.sha256}
            completed += actual_size

        metadata = {
            "profile": str(profile).lower(),
            "repo": repo,
            "revision": revision,
            "license": MODEL_LICENSE,
            "files": installed_file_sizes,
        }
        temp_marker = folder / (INSTALLED_MARKER + ".tmp")
        temp_marker.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp_marker, folder / INSTALLED_MARKER)
        if progress:
            progress(total_bytes, total_bytes, "اعتبارسنجی و نصب کامل شد")
    return folder


def get_nllb_model_dir() -> Path:
    """Backward-compatible accessor for the Fast model directory."""
    return MODEL_DIR
