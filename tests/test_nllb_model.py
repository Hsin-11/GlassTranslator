from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

import glass_translator.translation.nllb_model as nllb_model
from glass_translator.translation.nllb_model import (
    ModelFile,
    _download_one,
    _file_is_valid,
    _sha256,
    model_is_installed,
)


class _FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"", headers: dict[str, str] | None = None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 1024 * 1024):
        if self.content:
            yield self.content


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]):
        self.responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def get(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if not self.responses:
            raise AssertionError("Unexpected HTTP request")
        return self.responses.pop(0)


def _sha256_from_bytes(payload: bytes) -> str:
    import hashlib

    return hashlib.sha256(payload).hexdigest()


class NLLBModelTests(unittest.TestCase):
    def test_manifest_is_pinned_and_noncommercial(self):
        self.assertEqual(nllb_model.MODEL_LICENSE, "CC-BY-NC-4.0")
        self.assertEqual(len(nllb_model.MODEL_REVISION), 40)
        self.assertIn("model.bin", {item.name for item in nllb_model.MODEL_FILES})
        self.assertTrue(nllb_model.TOTAL_BYTES > 600_000_000)

    def test_quality_profile_is_pinned_and_matches_the_larger_model(self):
        spec = nllb_model.get_model_spec("quality")
        self.assertEqual(spec.repo, "JustFrederik/nllb-200-1.3B-ct2-int8")
        self.assertEqual(len(spec.revision), 40)
        self.assertEqual(spec.beam_size, 3)
        self.assertEqual(spec.max_decoding_length, 96)
        self.assertGreater(spec.estimated_total_bytes, 1_300_000_000)
        quality_files = {item.name: item for item in spec.files}
        self.assertIsNone(quality_files["model.bin"].size)
        self.assertEqual(
            quality_files["model.bin"].sha256,
            "45f1c00ec0c4ffc7f0342e0b49524424674f28b1acdb5d5ff098f9af10498e6e",
        )
        self.assertEqual(
            quality_files["tokenizer.json"].sha256,
            "e316b82de11d0f951f370943b3c438311629547285129b0b81dadabd01bca665",
        )
        self.assertNotEqual(nllb_model.get_model_dir("fast"), nllb_model.get_model_dir("quality"))

    def test_quality_install_marker_records_actual_model_bin_size(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            files = (ModelFile("model.bin", None), ModelFile("tokenizer.json", 2))
            (folder / "model.bin").write_bytes(b"model")
            (folder / "tokenizer.json").write_bytes(b"{}")
            marker = {
                "repo": "quality/repo",
                "revision": "1" * 40,
                "files": {"model.bin": {"size": 5}},
            }
            (folder / nllb_model.INSTALLED_MARKER).write_text(json.dumps(marker), encoding="utf-8")
            with patch.object(
                nllb_model, "_profile_manifest",
                return_value=("quality/repo", "1" * 40, files, folder, 7),
            ):
                self.assertTrue(model_is_installed(folder, profile="quality"))
                marker["files"]["model.bin"]["size"] = 6
                (folder / nllb_model.INSTALLED_MARKER).write_text(json.dumps(marker), encoding="utf-8")
                self.assertFalse(model_is_installed(folder, profile="quality"))


    def test_quality_install_rejects_weight_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            model_path = folder / "model.bin"
            tokenizer_path = folder / "tokenizer.json"
            model_path.write_bytes(b"model")
            tokenizer_path.write_bytes(b"{}")
            expected_model_hash = _sha256(model_path)
            files = (
                ModelFile("model.bin", None, expected_model_hash),
                ModelFile("tokenizer.json", 2),
            )
            marker = {
                "repo": "quality/repo",
                "revision": "1" * 40,
                "files": {"model.bin": {"size": 5}},
            }
            (folder / nllb_model.INSTALLED_MARKER).write_text(json.dumps(marker), encoding="utf-8")
            with patch.object(
                nllb_model, "_profile_manifest",
                return_value=("quality/repo", "1" * 40, files, folder, 7),
            ):
                self.assertTrue(model_is_installed(folder, profile="quality"))
                model_path.write_bytes(b"xxxxx")
                self.assertFalse(model_is_installed(folder, profile="quality"))

    def test_file_validation_checks_size_and_sha256(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            file_path = Path(temp_dir) / "sample.bin"
            file_path.write_bytes(b"abc")
            good = ModelFile("sample.bin", 3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
            bad_hash = ModelFile("sample.bin", 3, "0" * 64)
            self.assertEqual(_sha256(file_path), good.sha256)
            self.assertTrue(_file_is_valid(file_path, good, verify_hash=True))
            self.assertFalse(_file_is_valid(file_path, bad_hash, verify_hash=True))
            self.assertFalse(_file_is_valid(file_path, ModelFile("sample.bin", 4), verify_hash=False))

    def test_installed_marker_requires_matching_pinned_revision_and_sizes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            files = (ModelFile("model.bin", 4), ModelFile("tokenizer.json", 2))
            for item in files:
                (folder / item.name).write_bytes(b"x" * item.size)
            marker = {
                "repo": nllb_model.MODEL_REPO,
                "revision": nllb_model.MODEL_REVISION,
                "license": nllb_model.MODEL_LICENSE,
            }
            (folder / nllb_model.INSTALLED_MARKER).write_text(json.dumps(marker), encoding="utf-8")
            with patch.object(nllb_model, "MODEL_FILES", files):
                self.assertTrue(model_is_installed(folder))
                marker["revision"] = "0" * 40
                (folder / nllb_model.INSTALLED_MARKER).write_text(json.dumps(marker), encoding="utf-8")
                self.assertFalse(model_is_installed(folder))

    def test_downloader_promotes_complete_valid_partial_file_without_network(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            payload = b"complete-model-content"
            item = ModelFile("model.bin", None, _sha256_from_bytes(payload))
            partial = folder / "model.bin.part"
            partial.write_bytes(payload)
            session = _FakeSession([])

            result = _download_one(
                item, folder, session, 0, len(payload), None, None, "repo", "revision"
            )

            self.assertEqual(result, len(payload))
            self.assertEqual((folder / "model.bin").read_bytes(), payload)
            self.assertFalse(partial.exists())
            self.assertEqual(session.calls, [])

    def test_downloader_discards_rejected_range_and_restarts_from_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            payload = b"fresh-model-content"
            item = ModelFile("model.bin", len(payload), _sha256_from_bytes(payload))
            partial = folder / "model.bin.part"
            partial.write_bytes(b"old-partial")
            session = _FakeSession([
                _FakeResponse(416),
                _FakeResponse(200, payload, {"Content-Length": str(len(payload))}),
            ])

            result = _download_one(
                item, folder, session, 0, len(payload), None, None, "repo", "revision"
            )

            self.assertEqual(result, len(payload))
            self.assertEqual((folder / "model.bin").read_bytes(), payload)
            self.assertFalse(partial.exists())
            self.assertEqual(len(session.calls), 2)
            self.assertIn("Range", session.calls[0]["headers"])
            self.assertNotIn("Range", session.calls[1]["headers"])



if __name__ == "__main__":
    unittest.main()
