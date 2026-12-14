from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import glass_translator.translation.nllb_model as nllb_model
from glass_translator.translation.nllb_model import ModelFile, _file_is_valid, _sha256, model_is_installed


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
        self.assertIsNone(next(item.size for item in spec.files if item.name == "model.bin"))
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


if __name__ == "__main__":
    unittest.main()
