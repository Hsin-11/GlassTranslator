from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from glass_translator.translation.marian import (
    decoder_token_limit,
    MarianModelError,
    MarianOnnxEngine,
    _np_dtype_for_input,
    _past_output_name,
    _cache_tensor_key,
    translate_en_to_fa,
    reset_engine_cache_for_tests,
)


class OfflineMarianTests(unittest.TestCase):
    def test_past_key_names_map_to_present_outputs(self):
        self.assertEqual(
            _past_output_name("past_key_values.3.decoder.key"),
            "present.3.decoder.key",
        )

    def test_cache_names_match_even_when_prefixes_differ(self):
        self.assertEqual(_cache_tensor_key("past_key_values.2.encoder.value"), "2.encoder.value")
        self.assertEqual(_cache_tensor_key("present.2.encoder.value"), "2.encoder.value")

    def test_cached_feed_reports_missing_tensor_names(self):
        engine = object.__new__(MarianOnnxEngine)
        engine.np = np
        engine.past_decoder_inputs = {
            "input_ids": Mock(type="tensor(int64)"),
            "past_key_values.0.decoder.key": Mock(type="tensor(float)"),
        }
        engine._last_cache_error = ""
        feed = engine._cached_decoder_feed(7, np.ones((1, 3), dtype=np.int64), {}, generated_count=1)
        self.assertIsNone(feed)
        self.assertIn("past_key_values.0.decoder.key", engine._last_cache_error)

    def test_onnx_input_dtype_is_resolved(self):
        self.assertEqual(_np_dtype_for_input(Mock(type="tensor(int64)")), np.int64)
        self.assertEqual(_np_dtype_for_input(Mock(type="tensor(float)")), np.float32)

    def test_cached_decoder_feed_maps_ids_mask_and_all_kv_values(self):
        engine = object.__new__(MarianOnnxEngine)
        engine.np = np
        engine.past_decoder_inputs = {
            "input_ids": Mock(type="tensor(int64)"),
            "encoder_attention_mask": Mock(type="tensor(int64)"),
            "past_key_values.0.decoder.key": Mock(type="tensor(float)"),
        }
        cache = {"0.decoder.key": np.ones((1, 2, 1, 4), dtype=np.float32)}
        mask = np.ones((1, 3), dtype=np.int64)
        feed = engine._cached_decoder_feed(17, mask, cache)
        self.assertIsNotNone(feed)
        self.assertEqual(feed["input_ids"].tolist(), [[17]])
        self.assertEqual(feed["encoder_attention_mask"].shape, (1, 3))
        self.assertTrue(np.array_equal(feed["past_key_values.0.decoder.key"], cache["0.decoder.key"]))

    def test_cache_from_outputs_normalizes_present_prefix(self):
        engine = object.__new__(MarianOnnxEngine)
        session = Mock()
        from types import SimpleNamespace
        session.get_outputs.return_value = [
            SimpleNamespace(name="logits"),
            SimpleNamespace(name="present.0.decoder.key"),
            SimpleNamespace(name="present.0.encoder.key"),
        ]
        values = [np.zeros((1, 1, 10), dtype=np.float32),
                  np.ones((1, 2, 1, 4), dtype=np.float32),
                  np.ones((1, 2, 3, 4), dtype=np.float32)]
        cache = engine._cache_from_outputs(session, values)
        self.assertIn("0.decoder.key", cache)
        self.assertIn("0.encoder.key", cache)

    def test_cache_merge_preserves_encoder_values_not_reemitted_by_past_decoder(self):
        engine = object.__new__(MarianOnnxEngine)
        session = Mock()
        from types import SimpleNamespace
        session.get_outputs.return_value = [
            SimpleNamespace(name="logits"),
            SimpleNamespace(name="present.0.decoder.key"),
        ]
        old_encoder_cache = np.full((1, 2, 3, 4), 7.0, dtype=np.float32)
        new_decoder_cache = np.full((1, 2, 2, 4), 9.0, dtype=np.float32)
        values = [np.zeros((1, 1, 10), dtype=np.float32), new_decoder_cache]

        cache = engine._cache_from_outputs(
            session, values, previous={"0.encoder.key": old_encoder_cache}
        )

        self.assertTrue(np.array_equal(cache["0.encoder.key"], old_encoder_cache))
        self.assertTrue(np.array_equal(cache["0.decoder.key"], new_decoder_cache))

    def test_cached_decoder_returns_none_when_cache_tensor_is_missing(self):
        engine = object.__new__(MarianOnnxEngine)
        engine.np = np
        engine.past_decoder_inputs = {
            "input_ids": Mock(type="tensor(int64)"),
            "past_key_values.0.decoder.key": Mock(type="tensor(float)"),
        }
        self.assertIsNone(
            engine._cached_decoder_feed(17, np.ones((1, 3), dtype=np.int64), {})
        )

    def test_decoder_token_limit_scales_with_subtitle_length(self):
        self.assertEqual(decoder_token_limit(5), 12)
        self.assertEqual(decoder_token_limit(100), 28)
        self.assertEqual(decoder_token_limit(5, 96), 32)


    def test_model_engine_cache_is_single_per_directory_even_if_threads_change(self):
        reset_engine_cache_for_tests()
        try:
            with tempfile.TemporaryDirectory() as tmp, patch("glass_translator.translation.marian.MarianOnnxEngine") as engine_cls:
                engine = Mock()
                engine.translate.return_value = "سلام"
                engine.cpu_threads = 1
                engine_cls.return_value = engine
                first = translate_en_to_fa("Hello", model_dir=tmp, cpu_threads=1)
                second = translate_en_to_fa("Hello again", model_dir=tmp, cpu_threads=2)
                self.assertEqual(first, "سلام")
                self.assertEqual(second, "سلام")
                engine_cls.assert_called_once()
                self.assertEqual(engine_cls.call_args.args[1], 1)
        finally:
            reset_engine_cache_for_tests()

    def test_translate_rejects_empty_text_before_model_access(self):
        engine = object.__new__(MarianOnnxEngine)
        engine._translate_lock = __import__("threading").Lock()
        engine.source_tokenizer = Mock()
        with self.assertRaises(MarianModelError):
            engine.translate("   ")
        engine.source_tokenizer.encode.assert_not_called()

    def test_translate_fails_fast_when_kv_cache_interface_is_missing(self):
        engine = object.__new__(MarianOnnxEngine)
        engine._translate_lock = __import__("threading").Lock()
        engine.cache_input_names = []
        engine.source_tokenizer = Mock()
        with self.assertRaisesRegex(MarianModelError, "فاقد ورودی‌های KV-cache"):
            engine.translate("Hello")
        engine.source_tokenizer.encode.assert_not_called()


if __name__ == "__main__":
    unittest.main()
