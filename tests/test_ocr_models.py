from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from glass_translator.ocr.models import (
    PINNED_MODEL_REPOSITORIES,
    PROFILE_TIERS,
    profile_model_dirs,
    resolve_profile_models,
    verify_model_manifest,
)


class OCRModelBundleTests(unittest.TestCase):
    @staticmethod
    def _create_model_dir(path: Path, model_name: str) -> dict[str, dict[str, object]]:
        path.mkdir(parents=True, exist_ok=True)
        contents = {
            "inference.json": json.dumps({"model_name": model_name}).encode("utf-8"),
            "inference.pdiparams": b"P" * 2048,
            "inference.yml": f"Global:\n  model_name: {model_name}\n".encode("utf-8"),
        }
        records: dict[str, dict[str, object]] = {}
        for filename, payload in contents.items():
            target = path / filename
            target.write_bytes(payload)
            records[filename] = {
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        return records

    def _create_bundle(self, root: Path) -> None:
        manifest = {
            "schema_version": 1,
            "family": "PP-OCRv6",
            "package": "paddleocr==3.8.0",
            "profiles": {},
        }
        for tier in ("tiny", "small", "medium"):
            manifest["profiles"][tier] = {}
            for component in ("det", "rec"):
                model_name = f"PP-OCRv6_{tier}_{component}"
                files = self._create_model_dir(root / tier / component, model_name)
                source = PINNED_MODEL_REPOSITORIES[tier][component]
                manifest["profiles"][tier][component] = {
                    "repo": source["repo"],
                    "revision": source["revision"],
                    "files": files,
                }
        (root / "model_manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

    def test_profile_mapping_uses_three_expected_tiers(self):
        self.assertEqual(PROFILE_TIERS, {"fast": "tiny", "balanced": "small", "accurate": "medium"})
        # Use a native temporary path instead of a POSIX-only absolute path.
        # On Windows, Path("/tmp/ocr") is rooted on the current drive (for
        # example D:\tmp\ocr), not the POSIX path /tmp/ocr.
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "ocr"
            det, rec = profile_model_dirs("accurate", root)
            self.assertEqual(det, (root / "medium" / "det").resolve())
            self.assertEqual(rec, (root / "medium" / "rec").resolve())

    def test_manifest_verifies_all_six_model_components_and_hashes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._create_bundle(root)
            result = verify_model_manifest(root, verify_hashes=True)
            self.assertEqual(set(result["profiles"]), {"tiny", "small", "medium"})
            for tier in ("tiny", "small", "medium"):
                for component in ("det", "rec"):
                    resolve_profile_models(
                        {"tiny": "fast", "small": "balanced", "medium": "accurate"}[tier],
                        root,
                    )
                    self.assertTrue((root / tier / component / "inference.pdiparams").is_file())

    def test_manifest_rejects_model_config_with_wrong_model_name(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._create_bundle(root)
            config_path = root / "small" / "det" / "inference.yml"
            config_path.write_text("Global:\n  model_name: unrelated_model\n", encoding="utf-8")
            manifest_path = root / "model_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["profiles"]["small"]["det"]["files"]["inference.yml"]["size"] = config_path.stat().st_size
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "does not identify PP-OCRv6_small_det"):
                verify_model_manifest(root, verify_hashes=False)

    def test_manifest_rejects_modified_model_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._create_bundle(root)
            (root / "medium" / "rec" / "inference.pdiparams").write_bytes(b"corrupt" * 300)
            with self.assertRaisesRegex(RuntimeError, "(SHA-256 mismatch|File size mismatch)"):
                verify_model_manifest(root, verify_hashes=True)

    def test_manifest_rejects_unpinned_model_revision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._create_bundle(root)
            manifest_path = root / "model_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["profiles"]["tiny"]["det"]["revision"] = "deadbee" + ("0" * 33)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "unexpected source revision"):
                verify_model_manifest(root, verify_hashes=True)

    def test_missing_local_model_fails_without_network_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "مدل‌های محلی PaddleOCR"):
                resolve_profile_models("fast", Path(temp_dir))


if __name__ == "__main__":
    unittest.main()
