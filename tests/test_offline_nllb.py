from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import glass_translator.translation.nllb as offline_nllb
from glass_translator.translation.nllb import NLLBEngine, reset_engine_cache_for_tests, translate_en_to_fa


class FakeTokenizer:
    @classmethod
    def from_file(cls, _path):
        return cls()

    def encode(self, text, add_special_tokens=False):
        return SimpleNamespace(tokens=["▁" + text.replace(" ", "▁")])

    def token_to_id(self, token):
        return 1 if token == "سلام" else None

    def decode(self, ids, skip_special_tokens=True):
        return "سلام" if ids else ""


class FakeTranslator:
    last_args = None

    def __init__(self, model_dir, **kwargs):
        FakeTranslator.last_args = (model_dir, kwargs)

    def translate_batch(self, source, **kwargs):
        FakeTranslator.last_args = (FakeTranslator.last_args, source, kwargs)
        return [SimpleNamespace(hypotheses=[["pes_Arab", "سلام"]]) for _ in source]


class OfflineNLLBTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name)
        (self.folder / "model.bin").write_bytes(b"model")
        (self.folder / "tokenizer.json").write_text("{}", encoding="utf-8")
        self.ct2_module = types.ModuleType("ctranslate2")
        self.ct2_module.Translator = FakeTranslator
        self.tokenizers_module = types.ModuleType("tokenizers")
        self.tokenizers_module.Tokenizer = FakeTokenizer
        self.modules_patch = patch.dict(sys.modules, {
            "ctranslate2": self.ct2_module,
            "tokenizers": self.tokenizers_module,
        })
        self.modules_patch.start()
        patcher = patch("glass_translator.translation.nllb.model_is_installed", return_value=True)
        self.installed_patch = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.modules_patch.stop)
        reset_engine_cache_for_tests()
        self.addCleanup(reset_engine_cache_for_tests)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_engine_uses_expected_languages_and_low_thread_count(self):
        engine = NLLBEngine(self.folder, cpu_threads=1)
        result = engine.translate("Hello there")
        self.assertEqual(result, "سلام")
        initial_args, source, options = FakeTranslator.last_args
        self.assertEqual(initial_args[1]["intra_threads"], 1)
        self.assertEqual(source[0][0], "eng_Latn")
        self.assertEqual(options["target_prefix"], [["pes_Arab"]])
        self.assertEqual(options["beam_size"], 2)

    def test_quality_profile_uses_higher_decoding_settings(self):
        engine = NLLBEngine(self.folder, cpu_threads=2, profile="quality")
        self.assertEqual(engine.model_spec.profile, "quality")
        engine.translate("This is a longer test sentence.")
        _initial_args, _source, options = FakeTranslator.last_args
        self.assertEqual(options["beam_size"], 3)
        self.assertEqual(options["max_decoding_length"], 96)


    def test_tokenizer_load_failure_is_reported_separately(self):
        class BrokenTokenizer:
            @classmethod
            def from_file(cls, _path):
                raise ValueError("invalid tokenizer JSON")

        self.tokenizers_module.Tokenizer = BrokenTokenizer
        with self.assertRaisesRegex(offline_nllb.NLLBTranslationError, r"NLLB_TOKENIZER_LOAD.*invalid tokenizer JSON"):
            NLLBEngine(self.folder, cpu_threads=1)

    def test_ctranslate2_model_load_failure_is_reported_separately(self):
        class BrokenTranslator:
            def __init__(self, _model_dir, **_kwargs):
                raise RuntimeError("not enough memory to allocate model weights")

        self.ct2_module.Translator = BrokenTranslator
        with self.assertRaisesRegex(offline_nllb.NLLBTranslationError, r"NLLB_CT2_MODEL_LOAD.*not enough memory") as caught:
            NLLBEngine(self.folder, cpu_threads=1, profile="quality")
        self.assertIn("کمبود حافظه RAM", str(caught.exception))

    def test_inference_failure_is_reported_separately(self):
        class BrokenInferenceTranslator(FakeTranslator):
            def translate_batch(self, _source, **_kwargs):
                raise RuntimeError("inference kernel failed")

        self.ct2_module.Translator = BrokenInferenceTranslator
        engine = NLLBEngine(self.folder, cpu_threads=1, profile="quality")
        with self.assertRaisesRegex(offline_nllb.NLLBTranslationError, r"NLLB_INFERENCE.*inference kernel failed"):
            engine.translate("This should fail during inference")

    def test_engine_normalizes_arabic_yah_and_kaf(self):
        engine = NLLBEngine(self.folder, cpu_threads=1)

        class ArabicOutputTokenizer:
            def token_to_id(self, _token):
                return 1

            def decode(self, _ids, skip_special_tokens=True):
                return "عليكم كتاب"

        engine.tokenizer = ArabicOutputTokenizer()
        self.assertEqual(engine._detokenize(["raw"]), "علیکم کتاب")

    def test_invalid_thread_count_is_clamped(self):
        engine = NLLBEngine(self.folder, cpu_threads=99)
        self.assertEqual(engine.cpu_threads, 4)

    def test_missing_model_fails_before_loading_ct2(self):
        with patch("glass_translator.translation.nllb.model_is_installed", return_value=False):
            with self.assertRaisesRegex(offline_nllb.NLLBTranslationError, "مدل آفلاین"):
                NLLBEngine(self.folder, cpu_threads=1)

    def test_singleton_reuses_same_model_path_and_thread_count(self):
        with patch("glass_translator.translation.nllb.NLLBEngine", wraps=NLLBEngine) as engine_class:
            one = translate_en_to_fa("Hello", self.folder, cpu_threads=1)
            two = translate_en_to_fa("Hello again", self.folder, cpu_threads=1)
            self.assertEqual(one, "سلام")
            self.assertEqual(two, "سلام")
            engine_class.assert_called_once()

    def test_unload_resets_singleton(self):
        translate_en_to_fa("Hello", self.folder, cpu_threads=1)
        offline_nllb.unload_nllb_engine()
        self.assertIsNone(offline_nllb._ENGINE)
        self.assertIsNone(offline_nllb._ENGINE_KEY)


if __name__ == "__main__":
    unittest.main()
