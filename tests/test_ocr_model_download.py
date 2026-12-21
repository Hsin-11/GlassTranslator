from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "packaging" / "prepare_ocr_models.py"
SPEC = importlib.util.spec_from_file_location("prepare_ocr_models_under_test", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
prepare_ocr_models = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare_ocr_models)


class _FakeResponse:
    def __init__(self, payload: bytes):
        self.status_code = 200
        self.headers = {"Content-Length": str(len(payload))}
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size: int):
        for offset in range(0, len(self._payload), min(chunk_size, 257)):
            yield self._payload[offset : offset + min(chunk_size, 257)]


class _FakeSession:
    def __init__(self, payload: bytes):
        self.payload = payload

    def head(self, *args, **kwargs):
        return type("HeadResponse", (), {"status_code": 200, "raise_for_status": lambda self: None})()

    def get(self, *args, **kwargs):
        return _FakeResponse(self.payload)


class _InterruptingResponse(_FakeResponse):
    def __init__(self, payload: bytes, interrupt_after: int):
        super().__init__(payload)
        self.interrupt_after = interrupt_after

    def iter_content(self, chunk_size: int):
        yield self._payload[: self.interrupt_after]
        import requests

        raise requests.ConnectionError("simulated connection drop")


class _RangeResponse(_FakeResponse):
    def __init__(self, payload: bytes, offset: int):
        super().__init__(payload[offset:])
        self.status_code = 206
        self.headers = {
            "Content-Length": str(len(payload) - offset),
            "Content-Range": f"bytes {offset}-{len(payload) - 1}/{len(payload)}",
        }


class _HeadTimeoutSession(_FakeSession):
    def head(self, *args, **kwargs):
        import requests

        raise requests.ReadTimeout("simulated CDN HEAD timeout")


class _RedirectHeadSession:
    def __init__(self):
        self.kwargs = None

    def head(self, *args, **kwargs):
        self.kwargs = kwargs
        return type("HeadResponse", (), {"status_code": 302, "close": lambda self: None})()


class _ResumeSession:
    def __init__(self, payload: bytes, interrupt_after: int):
        self.payload = payload
        self.interrupt_after = interrupt_after
        self.calls = []

    def head(self, *args, **kwargs):
        return type("HeadResponse", (), {"status_code": 200, "raise_for_status": lambda self: None})()

    def get(self, *args, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) == 1:
            return _InterruptingResponse(self.payload, self.interrupt_after)
        offset = int(kwargs.get("headers", {}).get("Range", "bytes=0-").split("=", 1)[1].split("-", 1)[0])
        return _RangeResponse(self.payload, offset)


class OCRModelDownloadIntegrityTests(unittest.TestCase):
    def test_lfs_sha256_field_is_used_before_git_blob_id(self):
        payload = b"valid-paddle-model-weights" * 256
        expected_sha256 = hashlib.sha256(payload).hexdigest()
        metadata = {
            "size": len(payload),
            "lfs": {"sha256": expected_sha256},
            # Git blob ID describes the Git object (for LFS, not the payload).
            # It is deliberately different to prove that lfs.sha256 wins.
            "blobId": "0" * 40,
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "inference.pdiparams"
            result = prepare_ocr_models._download_file(
                _FakeSession(payload),
                "PaddlePaddle/PP-OCRv6_tiny_det",
                "a" * 40,
                "inference.pdiparams",
                target,
                metadata,
            )
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(result["sha256"], expected_sha256)
            self.assertEqual(result["remote_lfs_sha256"], expected_sha256)

    def test_legacy_lfs_oid_prefix_is_normalized_and_verified(self):
        payload = b"valid-model-config" * 256
        expected_sha256 = hashlib.sha256(payload).hexdigest()
        self.assertEqual(
            prepare_ocr_models._remote_file_checksums(
                {"lfs": {"oid": f"sha256:{expected_sha256}"}, "blobId": "1" * 40}
            ),
            (expected_sha256, "1" * 40),
        )

    def test_lfs_hash_mismatch_fails_even_when_git_blob_id_exists(self):
        payload = b"valid-paddle-model-weights" * 256
        metadata = {
            "size": len(payload),
            "lfs": {"sha256": "0" * 64},
            "blobId": "0" * 40,
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "inference.pdiparams"
            with self.assertRaisesRegex(RuntimeError, "LFS SHA-256 mismatch"):
                prepare_ocr_models._download_file(
                    _FakeSession(payload),
                    "PaddlePaddle/PP-OCRv6_tiny_det",
                    "a" * 40,
                    "inference.pdiparams",
                    target,
                    metadata,
                )
            self.assertFalse(target.exists())

    def test_official_size_small_inference_yaml_is_accepted(self):
        # The official PP-OCRv6 tiny detector inference.yml is 883 bytes.
        yaml_payload = (
            b"Global:\n  model_name: PP-OCRv6_tiny_det\n"
            + b"#" * (883 - len(b"Global:\n  model_name: PP-OCRv6_tiny_det\n"))
        )
        expected_sha256 = hashlib.sha256(yaml_payload).hexdigest()
        metadata = {"size": len(yaml_payload), "lfs": {"sha256": expected_sha256}}
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "inference.yml"
            result = prepare_ocr_models._download_file(
                _FakeSession(yaml_payload),
                "PaddlePaddle/PP-OCRv6_tiny_det",
                "a" * 40,
                "inference.yml",
                target,
                metadata,
            )
            self.assertEqual(target.stat().st_size, 883)
            self.assertEqual(result["sha256"], expected_sha256)

    def test_model_validation_accepts_small_yaml_but_keeps_weight_floor(self):
        yaml_payload = (
            b"Global:\n  model_name: PP-OCRv6_tiny_det\n"
            + b"#" * 850
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            model_dir = Path(temp_dir)
            (model_dir / "inference.json").write_text('{"Global": {}}', encoding="utf-8")
            (model_dir / "inference.pdiparams").write_bytes(b"W" * 1024)
            (model_dir / "inference.yml").write_bytes(yaml_payload)
            self.assertLess((model_dir / "inference.yml").stat().st_size, 1024)
            prepare_ocr_models._validate_downloaded_model(model_dir, "PP-OCRv6_tiny_det")

    def test_model_validation_rejects_empty_config_and_small_weights(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model_dir = Path(temp_dir)
            (model_dir / "inference.json").write_text('{"Global": {}}', encoding="utf-8")
            (model_dir / "inference.pdiparams").write_bytes(b"W" * 1023)
            (model_dir / "inference.yml").write_text(
                "Global:\n  model_name: PP-OCRv6_tiny_det\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(RuntimeError, "weights are unexpectedly small"):
                prepare_ocr_models._validate_downloaded_model(model_dir, "PP-OCRv6_tiny_det")

    def test_model_validation_requires_exact_yaml_model_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            model_dir = Path(temp_dir)
            (model_dir / "inference.json").write_text('{"Global": {}}', encoding="utf-8")
            (model_dir / "inference.pdiparams").write_bytes(b"W" * 1024)
            (model_dir / "inference.yml").write_text(
                "Global:\n  model_name: PP-OCRv6_small_det\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(RuntimeError, "model_name mismatch"):
                prepare_ocr_models._validate_downloaded_model(model_dir, "PP-OCRv6_tiny_det")

    def test_head_timeout_does_not_prevent_authoritative_get(self):
        import requests

        payload = b"valid-paddle-model-weights" * 256
        expected_sha256 = hashlib.sha256(payload).hexdigest()
        metadata = {"size": len(payload), "lfs": {"sha256": expected_sha256}}
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "inference.pdiparams"
            # The HEAD probe times out, but the actual GET works.
            result = prepare_ocr_models._download_file(
                _HeadTimeoutSession(payload),
                "PaddlePaddle/PP-OCRv6_tiny_det",
                "a" * 40,
                "inference.pdiparams",
                target,
                metadata,
            )
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(result["sha256"], expected_sha256)

    def test_head_probe_stops_at_hugging_face_redirect_instead_of_waiting_on_cdn(self):
        session = _RedirectHeadSession()
        self.assertTrue(
            prepare_ocr_models._verify_remote_file_link(
                session,
                "PaddlePaddle/PP-OCRv6_tiny_det",
                "a" * 40,
                "inference.pdiparams",
            )
        )
        self.assertIsNotNone(session.kwargs)
        self.assertFalse(session.kwargs["allow_redirects"])

    def test_interrupted_download_resumes_with_http_range(self):
        payload = (bytes(range(256)) * 64) + (b"paddle-model-tail" * 256)
        expected_sha256 = hashlib.sha256(payload).hexdigest()
        metadata = {"size": len(payload), "lfs": {"sha256": expected_sha256}}
        session = _ResumeSession(payload, interrupt_after=4096)
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "inference.pdiparams"
            result = prepare_ocr_models._download_file(
                session,
                "PaddlePaddle/PP-OCRv6_tiny_det",
                "a" * 40,
                "inference.pdiparams",
                target,
                metadata,
            )
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(result["sha256"], expected_sha256)
            self.assertEqual(len(session.calls), 2)
            self.assertEqual(session.calls[0].get("headers"), {})
            self.assertEqual(session.calls[1]["headers"], {"Range": "bytes=4096-"})
            self.assertFalse(target.with_name(target.name + ".part").exists())

    def test_verified_local_artifact_is_reused_without_network_get(self):
        payload = b"already-downloaded-model" * 256
        expected_sha256 = hashlib.sha256(payload).hexdigest()
        metadata = {"size": len(payload), "lfs": {"sha256": expected_sha256}}

        class NoGetSession:
            def head(self, *args, **kwargs):
                raise AssertionError("HEAD must not be needed for a verified local artifact")

            def get(self, *args, **kwargs):
                raise AssertionError("verified local artifact must be reused")

        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "inference.pdiparams"
            target.write_bytes(payload)
            result = prepare_ocr_models._download_file(
                NoGetSession(),
                "PaddlePaddle/PP-OCRv6_tiny_det",
                "a" * 40,
                "inference.pdiparams",
                target,
                metadata,
            )
            self.assertEqual(result["sha256"], expected_sha256)


if __name__ == "__main__":
    unittest.main()
