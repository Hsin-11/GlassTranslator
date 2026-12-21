from __future__ import annotations

"""Download and validate the official PaddlePaddle PP-OCRv6 model bundle.

The release build uses the official PaddlePaddle Hugging Face repositories.
Each repository revision is resolved once, pinned in model_manifest.json, and
all payloads are checked against Hugging Face LFS SHA-256 or Git blob IDs before
being accepted. The resulting local folders are consumed by PaddleOCR through
its *_model_dir parameters; runtime never downloads models.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from glass_translator.ocr.models import (  # noqa: E402
    MODEL_SCHEMA_VERSION,
    PINNED_MODEL_REPOSITORIES,
    REQUIRED_MODEL_FILES,
    verify_model_manifest,
)

API_BASE = "https://huggingface.co/api/models"
RESOLVE_BASE = "https://huggingface.co"
USER_AGENT = "GlassTranslator-OCRModelBuilder/1.0"
# Hugging Face model weights are large and may be served from a geographically
# distant Xet/CDN edge.  A short read timeout can reject a healthy download.
# Values are (connect timeout, per-read inactivity timeout), in seconds.
METADATA_TIMEOUT = (20, 90)
LINK_PROBE_TIMEOUT = (10, 15)
DOWNLOAD_TIMEOUT = (30, 600)
DOWNLOAD_MAX_ATTEMPTS = 5
DOWNLOAD_RETRY_BACKOFF_SECONDS = 2
CHUNK_SIZE = 1024 * 1024
MIN_WEIGHT_BYTES = 1024

# Immutable official Hugging Face model revisions shared with runtime validation.
MODEL_REPOSITORIES = {
    tier: {
        component: {
            "repo": source["repo"],
            "revision": source["revision"],
        }
        for component, source in components.items()
    }
    for tier, components in PINNED_MODEL_REPOSITORIES.items()
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_blob_hash(path: Path, algorithm: str = "sha1") -> str:
    """Return the Git blob object ID for SHA-1 or SHA-256 repositories."""
    if algorithm not in {"sha1", "sha256"}:
        raise ValueError(f"Unsupported Git object hash algorithm: {algorithm}")
    digest = hashlib.new(algorithm)
    size = path.stat().st_size
    digest.update(f"blob {size}\0".encode("ascii"))
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _remote_file_checksums(metadata: dict[str, Any]) -> tuple[str, str]:
    """Extract the Hub's content SHA-256 and Git blob OID from file metadata.

    Hub API versions expose the LFS content digest as ``lfs.sha256`` while
    older/raw responses may expose ``lfs.oid`` (often prefixed by ``sha256:``).
    ``blobId``/``blob_id`` is the Git object ID and is not the checksum of an
    LFS payload. Prefer the LFS content digest whenever the file is LFS-backed.
    """
    lfs = metadata.get("lfs") if isinstance(metadata.get("lfs"), dict) else {}
    raw_lfs_sha = lfs.get("sha256") or lfs.get("oid")
    expected_lfs_sha = ""
    if raw_lfs_sha:
        expected_lfs_sha = str(raw_lfs_sha).strip().casefold()
        for prefix in ("sha256:", "sha256="):
            if expected_lfs_sha.startswith(prefix):
                expected_lfs_sha = expected_lfs_sha[len(prefix):]
                break
        if len(expected_lfs_sha) != 64 or any(c not in "0123456789abcdef" for c in expected_lfs_sha):
            raise RuntimeError(
                f"Hugging Face returned an invalid LFS SHA-256 value: {raw_lfs_sha!r}"
            )

    raw_git_blob = metadata.get("blobId") or metadata.get("blob_id")
    expected_git_blob = str(raw_git_blob or "").strip().casefold()
    if expected_git_blob and (
        len(expected_git_blob) not in {40, 64}
        or any(c not in "0123456789abcdef" for c in expected_git_blob)
    ):
        raise RuntimeError(f"Hugging Face returned an invalid Git blob ID: {raw_git_blob!r}")
    return expected_lfs_sha, expected_git_blob


def _request_session():
    import requests

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def _repo_metadata(session, repo_id: str, requested_revision: str) -> dict[str, Any]:
    import requests

    url = f"{API_BASE}/{repo_id}/revision/{requested_revision}?blobs=true"
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            response = session.get(url, timeout=METADATA_TIMEOUT)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not payload.get("sha"):
                raise RuntimeError(f"Hugging Face returned invalid model metadata for {repo_id}.")
            if str(payload["sha"]) != requested_revision:
                raise RuntimeError(
                    f"Hugging Face resolved {repo_id} to {payload['sha']}, "
                    f"which does not exactly match the pinned commit {requested_revision}."
                )
            siblings = payload.get("siblings") or payload.get("files")
            if not isinstance(siblings, list):
                raise RuntimeError(f"Hugging Face did not return a file list for {repo_id}.")
            payload["_file_index"] = {
                item.get("rfilename") or item.get("path"): item
                for item in siblings
                if isinstance(item, dict) and (item.get("rfilename") or item.get("path"))
            }
            return payload
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"Could not verify the model repository link for {repo_id}: {last_error}") from last_error


def _verify_remote_file_link(session, repo_id: str, revision: str, filename: str) -> bool:
    """Best-effort HEAD probe; the streamed GET is the authoritative link test.

    Hugging Face resolve URLs redirect to signed regional CDN URLs. Do not
    follow that redirect for HEAD: some CDN edges do not answer HEAD reliably.
    A 3xx from the Hub confirms the resolve route; the streamed GET follows the
    redirect and is authoritative for CDN availability and file integrity.
    """
    import requests

    url = f"{RESOLVE_BASE}/{repo_id}/resolve/{revision}/{filename}"
    try:
        response = session.head(url, allow_redirects=False, timeout=LINK_PROBE_TIMEOUT)
        status = int(getattr(response, "status_code", 0) or 0)
        close = getattr(response, "close", None)
        if callable(close):
            close()
        # A redirect is expected for files served by a separate CDN. The GET
        # below follows it and checks the actual response body and checksum.
        if status in (200, 206, 301, 302, 303, 307, 308, 405):
            return True
        print(
            f"[OCR models] HEAD preflight returned HTTP {status} for {repo_id}/{filename}; "
            "the streamed GET will verify the actual download URL."
        )
    except requests.RequestException as exc:
        print(
            f"[OCR models] HEAD preflight was inconclusive for {repo_id}/{filename}: {exc}. "
            "Continuing with the streamed GET."
        )
    return False


class _RetryableDownloadError(RuntimeError):
    """A transient/incomplete transfer that may succeed on a later attempt."""


def _verify_payload_file(
    path: Path,
    *,
    repo_id: str,
    filename: str,
    expected_size: int | None,
    expected_lfs_sha: str,
    expected_git_blob: str,
) -> str:
    """Validate byte length and authoritative remote checksum; return SHA-256."""
    actual_size = path.stat().st_size
    if actual_size <= 0:
        raise RuntimeError(f"Downloaded model artifact is empty: {repo_id}/{filename}")
    if expected_size is not None and actual_size != expected_size:
        raise _RetryableDownloadError(
            f"Downloaded size mismatch for {repo_id}/{filename}: "
            f"expected {expected_size}, got {actual_size}."
        )

    digest = _sha256(path)
    if expected_lfs_sha and digest != expected_lfs_sha:
        raise RuntimeError(f"Hugging Face LFS SHA-256 mismatch for {repo_id}/{filename}.")
    if not expected_lfs_sha and expected_git_blob:
        algorithm = "sha1" if len(expected_git_blob) == 40 else "sha256"
        if _git_blob_hash(path, algorithm) != expected_git_blob:
            raise RuntimeError(f"Hugging Face Git blob hash mismatch for {repo_id}/{filename}.")
    return digest


def _download_file(
    session,
    repo_id: str,
    revision: str,
    filename: str,
    target: Path,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Download one pinned Hub artifact with retry, Range resume and integrity checks.

    A verified target is reused. An interrupted ``.part`` file is retained and
    resumed with HTTP Range on the next attempt (or next Build invocation).
    The file is atomically promoted to its final name only after the remote
    size and checksum have both passed.
    """
    import requests

    url = f"{RESOLVE_BASE}/{repo_id}/resolve/{revision}/{filename}?download=true"
    expected_size = metadata.get("size")
    expected_lfs_sha, expected_git_blob = _remote_file_checksums(metadata)
    if expected_size is not None and (not isinstance(expected_size, int) or expected_size <= 0):
        raise RuntimeError(f"Invalid remote file size for {repo_id}/{filename}: {expected_size!r}")

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")

    def make_record(path: Path, digest: str) -> dict[str, Any]:
        return {
            "size": path.stat().st_size,
            "sha256": digest,
            "remote_lfs_sha256": expected_lfs_sha or None,
            "remote_git_blob": expected_git_blob or None,
            "url": url.split("?", 1)[0],
        }

    # Reuse an already-complete artifact only after checking it against the
    # metadata for this exact pinned repository revision.
    if target.is_file():
        try:
            cached_digest = _verify_payload_file(
                target,
                repo_id=repo_id,
                filename=filename,
                expected_size=expected_size,
                expected_lfs_sha=expected_lfs_sha,
                expected_git_blob=expected_git_blob,
            )
            print(f"[OCR models] Reusing verified cached file: {repo_id}/{filename}")
            return make_record(target, cached_digest)
        except Exception as exc:
            print(f"[OCR models] Removing invalid cached file {target}: {exc}")
            target.unlink(missing_ok=True)

    _verify_remote_file_link(session, repo_id, revision, filename)

    for attempt in range(1, DOWNLOAD_MAX_ATTEMPTS + 1):
        offset = partial.stat().st_size if partial.is_file() else 0
        if expected_size is not None and offset > expected_size:
            partial.unlink(missing_ok=True)
            offset = 0

        # A previous attempt may have completed the byte transfer but failed
        # while handling the connection. Verify before requesting more bytes.
        if expected_size is not None and offset == expected_size and offset > 0:
            try:
                digest = _verify_payload_file(
                    partial,
                    repo_id=repo_id,
                    filename=filename,
                    expected_size=expected_size,
                    expected_lfs_sha=expected_lfs_sha,
                    expected_git_blob=expected_git_blob,
                )
                partial.replace(target)
                return make_record(target, digest)
            except RuntimeError as exc:
                partial.unlink(missing_ok=True)
                if attempt >= DOWNLOAD_MAX_ATTEMPTS:
                    raise
                print(f"[OCR models] Completed partial failed integrity check; restarting: {exc}")
                continue

        headers = {"Range": f"bytes={offset}-"} if offset else {}
        print(
            f"[OCR models] Download attempt {attempt}/{DOWNLOAD_MAX_ATTEMPTS}: "
            f"{repo_id}/{filename} (resume offset {offset:,} bytes; "
            f"connect/read timeout {DOWNLOAD_TIMEOUT[0]}/{DOWNLOAD_TIMEOUT[1]} s)"
        )

        try:
            with session.get(
                url,
                stream=True,
                allow_redirects=True,
                timeout=DOWNLOAD_TIMEOUT,
                headers=headers,
            ) as response:
                status = int(getattr(response, "status_code", 200))
                if status == 416 and offset:
                    # If the server considers the current offset beyond EOF,
                    # discard the partial and retry once from byte zero.
                    partial.unlink(missing_ok=True)
                    raise _RetryableDownloadError(
                        f"Server rejected resume range for {repo_id}/{filename}; restarting from zero."
                    )
                response.raise_for_status()

                write_mode = "wb"
                effective_offset = 0
                if offset and status == 206:
                    content_range = str(response.headers.get("Content-Range", ""))
                    # A valid partial response must begin exactly where our
                    # local .part file ends; otherwise never concatenate it.
                    prefix = f"bytes {offset}-"
                    if not content_range.startswith(prefix):
                        partial.unlink(missing_ok=True)
                        raise _RetryableDownloadError(
                            f"Invalid Content-Range while resuming {repo_id}/{filename}: {content_range!r}."
                        )
                    write_mode = "ab"
                    effective_offset = offset
                elif offset and status == 200:
                    # The CDN ignored Range; safely restart using this full body.
                    write_mode = "wb"
                    effective_offset = 0
                elif status == 206:
                    content_range = str(response.headers.get("Content-Range", ""))
                    if not content_range.startswith("bytes 0-"):
                        raise _RetryableDownloadError(
                            f"Unexpected partial response for fresh download {repo_id}/{filename}: "
                            f"{content_range!r}."
                        )

                content_length = response.headers.get("Content-Length")
                if expected_size is not None and content_length:
                    expected_response_bytes = expected_size - effective_offset
                    if int(content_length) != expected_response_bytes:
                        raise _RetryableDownloadError(
                            f"Remote Content-Length mismatch for {repo_id}/{filename}: "
                            f"expected response body {expected_response_bytes}, got {content_length}."
                        )

                with partial.open(write_mode) as handle:
                    for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                        if chunk:
                            handle.write(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())

            if not partial.is_file() or partial.stat().st_size == 0:
                raise _RetryableDownloadError(f"Empty response body for {repo_id}/{filename}.")

            try:
                digest = _verify_payload_file(
                    partial,
                    repo_id=repo_id,
                    filename=filename,
                    expected_size=expected_size,
                    expected_lfs_sha=expected_lfs_sha,
                    expected_git_blob=expected_git_blob,
                )
            except _RetryableDownloadError:
                # Incomplete streams remain on disk and are resumed next time.
                raise
            except RuntimeError:
                # A complete but checksum-invalid body cannot safely be resumed.
                # Fail closed immediately; do not repeatedly download a payload
                # that disagrees with the immutable Hub metadata.
                partial.unlink(missing_ok=True)
                raise

            if filename == "inference.pdiparams" and partial.stat().st_size < MIN_WEIGHT_BYTES:
                partial.unlink(missing_ok=True)
                raise RuntimeError(f"Downloaded model weights are unexpectedly small: {repo_id}/{filename}")

            partial.replace(target)
            return make_record(target, digest)

        except _RetryableDownloadError as exc:
            if attempt >= DOWNLOAD_MAX_ATTEMPTS:
                raise RuntimeError(
                    f"Download could not be completed after {DOWNLOAD_MAX_ATTEMPTS} attempts "
                    f"for {repo_id}/{filename}: {exc}"
                ) from exc
            delay = min(DOWNLOAD_RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1)), 30)
            print(f"[OCR models] {exc} Retrying in {delay}s; partial data is retained when safe.")
            time.sleep(delay)
        except requests.RequestException as exc:
            if attempt >= DOWNLOAD_MAX_ATTEMPTS:
                raise RuntimeError(
                    f"Download failed after {DOWNLOAD_MAX_ATTEMPTS} attempts for {repo_id}/{filename}: {exc}"
                ) from exc
            delay = min(DOWNLOAD_RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1)), 30)
            current_size = partial.stat().st_size if partial.is_file() else 0
            print(
                f"[OCR models] Network error on attempt {attempt}/{DOWNLOAD_MAX_ATTEMPTS}: {exc}. "
                f"Retained {current_size:,} bytes; retrying in {delay}s."
            )
            time.sleep(delay)

    raise RuntimeError(f"Unexpected download retry exhaustion for {repo_id}/{filename}.")


def _validate_downloaded_model(directory: Path, expected_name: str) -> None:
    # Config files may legitimately be smaller than 1 KiB. Require all files
    # to be non-empty, then apply the 1 KiB floor only to the binary weights.
    for filename in REQUIRED_MODEL_FILES:
        path = directory / filename
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Model artifact is missing or empty: {path}")

    weights_path = directory / "inference.pdiparams"
    if weights_path.stat().st_size < MIN_WEIGHT_BYTES:
        raise RuntimeError(f"Model weights are unexpectedly small: {weights_path}")

    try:
        inference_config = json.loads((directory / "inference.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid inference.json for {expected_name}: {exc}") from exc
    if not isinstance(inference_config, dict):
        raise RuntimeError(f"inference.json must contain a JSON object for {expected_name}.")

    yaml_path = directory / "inference.yml"
    try:
        import yaml

        yaml_config = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Invalid inference.yml for {expected_name}: {exc}") from exc
    if not isinstance(yaml_config, dict):
        raise RuntimeError(f"inference.yml must contain a YAML mapping for {expected_name}.")
    global_config = yaml_config.get("Global")
    actual_name = global_config.get("model_name") if isinstance(global_config, dict) else None
    if actual_name != expected_name:
        raise RuntimeError(
            f"inference.yml model_name mismatch for {expected_name}: got {actual_name!r}."
        )


def prepare_models(output_dir: Path, *, refresh: bool = False) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    manifest_path = output_dir / "model_manifest.json"
    if refresh and output_dir.exists():
        shutil.rmtree(output_dir)
    elif not refresh and manifest_path.is_file():
        try:
            manifest = verify_model_manifest(output_dir, verify_hashes=True)
            print("[OCR models] Existing Tiny/Small/Medium bundle passed SHA-256 verification; reusing it.")
            return manifest
        except Exception as exc:
            print(f"[OCR models] Existing completed manifest is invalid; discarding that cache: {exc}")
            shutil.rmtree(output_dir, ignore_errors=True)

    # When no completed manifest exists, keep verified artifacts and .part
    # files from an interrupted run. Each file is rechecked against the pinned
    # Hub metadata before reuse/resume, so retaining this cache is safe.
    output_dir.mkdir(parents=True, exist_ok=True)

    session = _request_session()
    manifest: dict[str, Any] = {
        "schema_version": MODEL_SCHEMA_VERSION,
        "family": "PP-OCRv6",
        "language": "en",
        "package": "paddleocr==3.8.0",
        "source": "https://huggingface.co/PaddlePaddle",
        "license": "Apache-2.0",
        "profiles": {},
    }

    try:
        for tier, components in MODEL_REPOSITORIES.items():
            print(f"[OCR models] Preparing {tier.upper()} detector and recognizer")
            manifest["profiles"][tier] = {}
            for component, repository in components.items():
                repo_id = str(repository["repo"])
                requested_revision = str(repository["revision"])
                metadata = _repo_metadata(session, repo_id, requested_revision)
                revision = str(metadata["sha"])
                file_index = metadata["_file_index"]
                model_name = repo_id.rsplit("/", 1)[-1]
                component_dir = output_dir / tier / component
                component_dir.mkdir(parents=True, exist_ok=True)
                file_records: dict[str, Any] = {}
                for filename in REQUIRED_MODEL_FILES:
                    remote_file = file_index.get(filename)
                    if not isinstance(remote_file, dict):
                        raise RuntimeError(f"Official repository {repo_id} is missing {filename}.")
                    print(f"  - {repo_id}/{filename}")
                    file_records[filename] = _download_file(
                        session, repo_id, revision, filename, component_dir / filename, remote_file
                    )
                _validate_downloaded_model(component_dir, model_name)
                manifest["profiles"][tier][component] = {
                    "repo": repo_id,
                    "revision": revision,
                    "license": (metadata.get("cardData") or {}).get("license", "apache-2.0"),
                    "files": file_records,
                }

        temporary_manifest = manifest_path.with_suffix(".json.tmp")
        temporary_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        temporary_manifest.replace(manifest_path)
        verified = verify_model_manifest(output_dir, verify_hashes=True)
        total_bytes = sum(
            file_info["size"]
            for tier_data in verified["profiles"].values()
            for component_data in tier_data.values()
            for file_info in component_data["files"].values()
        )
        print(f"[OCR models] All six models validated. Total assets: {total_bytes:,} bytes.")
        return verified
    except Exception:
        # No model_manifest.json is written until all six models pass. Keeping
        # verified files and resumable .part data makes the next Build efficient;
        # the release pipeline still refuses to proceed without a valid manifest.
        print(
            "[OCR models] Preparation did not complete. Verified files and resumable "
            f"partial downloads were retained in: {output_dir}"
        )
        raise
    finally:
        session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare and verify the PP-OCRv6 release model bundle.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build" / "ocr-models")
    parser.add_argument("--refresh", action="store_true", help="Discard the local cache and re-download all six models.")
    args = parser.parse_args(argv)
    try:
        prepare_models(args.output_dir, refresh=args.refresh)
    except Exception as exc:
        print(f"[OCR models] ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
