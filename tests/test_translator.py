from __future__ import annotations

import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

from glass_translator.translation.router import (
    TranslationError,
    _extract_chat_content,
    _game_translation_prompt,
    _normalize_openai_base_url,
    _translate_google_cloud,
    _translate_free_online,
    _translate_googletrans,
    _translate_mozhi,
    _translate_mymemory,
    _extract_mozhi_translation,
    _split_utf8_chunks,
    _translate_local_ai,
    _translate_marian_offline,
    _translate_nllb_offline,
    translate_text,
)


class TranslatorTests(unittest.TestCase):
    def test_empty_text_is_rejected(self):
        with self.assertRaisesRegex(TranslationError, "خالی"):
            translate_text("   ", {"mode": "local"})

    def test_openai_base_url_normalization(self):
        self.assertEqual(_normalize_openai_base_url("localhost:1234"), "http://localhost:1234/v1")
        self.assertEqual(_normalize_openai_base_url("http://127.0.0.1:1234/v1/"), "http://127.0.0.1:1234/v1")
        self.assertEqual(
            _normalize_openai_base_url("http://127.0.0.1:1234/v1/chat/completions"),
            "http://127.0.0.1:1234/v1",
        )

    def test_google_requires_api_key(self):
        with self.assertRaisesRegex(TranslationError, "کلید"):
            _translate_google_cloud("Hello", {})

    @patch("glass_translator.translation.router.requests.post")
    def test_google_cloud_uses_official_v2_contract(self, mock_post):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"data": {"translations": [{"translatedText": "سلام دوست من"}]}}
        mock_post.return_value = response

        result = _translate_google_cloud("Hello, my friend", {"google_api_key": "test-key"})
        self.assertEqual(result, "سلام دوست من")
        self.assertEqual(mock_post.call_args.args[0], "https://translation.googleapis.com/language/translate/v2")
        self.assertEqual(mock_post.call_args.kwargs["params"], {"key": "test-key"})
        self.assertEqual(mock_post.call_args.kwargs["json"], {
            "q": "Hello, my friend", "source": "en", "target": "fa", "format": "text", "model": "nmt"
        })

    def test_mozhi_parser_accepts_documented_field(self):
        self.assertEqual(_extract_mozhi_translation({"translated-text": "سلام"}), "سلام")
        self.assertEqual(_extract_mozhi_translation({"error": "blocked"}), "")

    @patch("glass_translator.translation.router.requests.get")
    def test_mozhi_request_uses_public_api_without_key(self, mock_get):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"translated-text": "سلام دوست من"}
        mock_get.return_value = response

        result = _translate_mozhi("Hello, my friend", "https://mozhi.test", "google")
        self.assertEqual(result, "سلام دوست من")
        self.assertEqual(mock_get.call_args.args[0], "https://mozhi.test/api/translate")
        self.assertEqual(mock_get.call_args.kwargs["params"], {
            "engine": "google", "from": "en", "to": "fa", "text": "Hello, my friend"
        })

    def test_googletrans_uses_public_no_key_translator(self):
        calls = {}
        class FakeTranslator:
            def __init__(self, **kwargs):
                calls["init"] = kwargs
            async def __aenter__(self):
                return self
            async def __aexit__(self, *_args):
                return None
            async def translate(self, text, src, dest):
                calls["translate"] = (text, src, dest)
                return SimpleNamespace(text="سلام")
        fake_module = types.ModuleType("googletrans")
        fake_module.Translator = FakeTranslator
        with patch.dict(sys.modules, {"googletrans": fake_module}):
            self.assertEqual(_translate_googletrans("Hello"), "سلام")
        self.assertEqual(calls["init"]["service_urls"], ["translate.googleapis.com"])
        self.assertEqual(calls["translate"], ("Hello", "en", "fa"))

    @patch("glass_translator.translation.router._translate_mymemory", return_value="سلام")
    @patch("glass_translator.translation.router._translate_mozhi", side_effect=[TranslationError("down"), TranslationError("down")])
    @patch("glass_translator.translation.router._translate_googletrans", side_effect=TranslationError("blocked"))
    def test_free_online_falls_back_from_googletrans_to_mozhi_and_mymemory(
        self, mock_googletrans, mock_mozhi, mock_memory
    ):
        self.assertEqual(_translate_free_online("Hello", {"free_online_endpoint": "https://primary.test"}), "سلام")
        mock_googletrans.assert_called_once_with("Hello")
        self.assertEqual(mock_mozhi.call_count, 2)
        mock_memory.assert_called_once_with("Hello")

    @patch("glass_translator.translation.router.requests.get")
    def test_mymemory_request_uses_en_fa_and_no_api_key(self, mock_get):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "responseStatus": 200, "responseData": {"translatedText": "سلام"}
        }
        mock_get.return_value = response
        self.assertEqual(_translate_mymemory("Hello"), "سلام")
        self.assertEqual(mock_get.call_args.args[0], "https://api.mymemory.translated.net/get")
        self.assertEqual(mock_get.call_args.kwargs["params"], {"q": "Hello", "langpair": "en|fa", "mt": "1"})

    def test_mymemory_chunks_respect_byte_limit_and_reconstruct_input(self):
        text = ("A subtitle line with several words. " * 40).strip()
        chunks = _split_utf8_chunks(text, 450)
        self.assertEqual("".join(chunks), text)
        self.assertTrue(all(len(chunk.encode("utf-8")) <= 450 for chunk in chunks))

    @patch("glass_translator.translation.router.requests.post")
    def test_google_cloud_connection_error(self, mock_post):
        mock_post.side_effect = requests.ConnectionError("offline")
        with self.assertRaisesRegex(TranslationError, "اتصال"):
            _translate_google_cloud("Hello", {"google_api_key": "test-key"})

    @patch("glass_translator.translation.router.translate_en_to_fa", return_value="سلام")
    def test_marian_offline_uses_embedded_onnx_engine(self, mock_translate):
        self.assertEqual(_translate_marian_offline("Hello", {"offline_cpu_threads": 3}), "سلام")
        mock_translate.assert_called_once_with("Hello", model_dir=None, cpu_threads=1)

    @patch("glass_translator.translation.router.requests.post")
    def test_local_ai_uses_lm_studio_configuration(self, mock_post):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"choices": [{"message": {"content": "سلام"}}]}
        mock_post.return_value = response

        self.assertEqual(_translate_local_ai("Hello", {
            "lmstudio_base_url": "http://127.0.0.1:1234/v1", "lmstudio_model": "qwen-local"
        }), "سلام")
        self.assertEqual(mock_post.call_args.args[0], "http://127.0.0.1:1234/v1/chat/completions")
        self.assertEqual(mock_post.call_args.kwargs["json"]["model"], "qwen-local")

    @patch("glass_translator.translation.router.requests.post")
    def test_local_ai_applies_user_prompt_temperature_and_token_limit(self, mock_post):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"choices": [{"message": {"content": "ترجمه"}}]}
        mock_post.return_value = response
        _translate_local_ai("Hello", {
            "lmstudio_base_url": "http://127.0.0.1:1234/v1",
            "lmstudio_model": "qwen-local",
            "lmstudio_system_prompt": "Use concise Persian.",
            "lmstudio_temperature": 0.4,
            "lmstudio_max_tokens": 512,
        })
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "Use concise Persian."})
        self.assertEqual(payload["temperature"], 0.4)
        self.assertEqual(payload["max_tokens"], 512)

    def test_translate_dispatches_to_selected_engines(self):
        with patch("glass_translator.translation.router._translate_free_online", return_value="Free online") as free_online:
            self.assertEqual(translate_text("Hello", {"mode": "free_online"}), "Free online")
            free_online.assert_called_once()
        with patch("glass_translator.translation.router._translate_google_cloud", return_value="Google") as google:
            self.assertEqual(translate_text("Hello", {"mode": "google", "google_api_key": "x"}), "Google")
            google.assert_called_once()
        with patch("glass_translator.translation.router._translate_marian_offline", return_value="Marian") as marian:
            self.assertEqual(translate_text("Hello", {"mode": "offline"}), "Marian")
            marian.assert_called_once()
        with patch("glass_translator.translation.router._translate_nllb_offline", return_value="NLLB") as nllb:
            self.assertEqual(translate_text("Hello", {"mode": "offline_nllb"}), "NLLB")
            nllb.assert_called_once_with("Hello", {"mode": "offline_nllb"}, profile="fast")
        with patch("glass_translator.translation.router._translate_nllb_offline", return_value="NLLB Quality") as nllb_quality:
            self.assertEqual(translate_text("Hello", {"mode": "offline_nllb_quality"}), "NLLB Quality")
            nllb_quality.assert_called_once_with("Hello", {"mode": "offline_nllb_quality"}, profile="quality")
        with patch("glass_translator.translation.router._translate_local_ai", return_value="Local") as local:
            self.assertEqual(translate_text("Hello", {"mode": "local"}), "Local")
            local.assert_called_once()

    @patch("glass_translator.translation.router.translate_nllb_isolated", return_value="سلام")
    def test_nllb_offline_uses_low_cpu_thread_default(self, mock_translate):
        self.assertEqual(_translate_nllb_offline("Hello", {}), "سلام")
        mock_translate.assert_called_once_with("Hello", model_dir=None, cpu_threads=1, profile="fast")

    @patch("glass_translator.translation.router.translate_nllb_isolated", return_value="کیفیت")
    def test_nllb_quality_profile_uses_its_own_model_directory(self, mock_translate):
        self.assertEqual(
            _translate_nllb_offline(
                "Hello", {"nllb_quality_model_dir": "D:/models/nllb-quality", "nllb_cpu_threads": 2},
                profile="quality",
            ),
            "کیفیت",
        )
        mock_translate.assert_called_once_with(
            "Hello", model_dir="D:/models/nllb-quality", cpu_threads=2, profile="quality"
        )

    def test_chat_content_accepts_text_blocks(self):
        self.assertEqual(
            _extract_chat_content({"choices": [{"message": {"content": [
                {"type": "text", "text": "سلام"}, {"type": "text", "text": " دنیا"}
            ]}}]}, "Test"),
            "سلام دنیا",
        )

    def test_game_prompt_preserves_game_terms_and_returns_only_translation(self):
        prompt = _game_translation_prompt("Talk to the Blacksmith.", "Blacksmith → آهنگر")
        self.assertIn("Do not translate proper names by their meaning", prompt)
        self.assertIn("Blacksmith → آهنگر", prompt)
        self.assertIn("Output only the Persian translation", prompt)


if __name__ == "__main__":
    unittest.main()
