from __future__ import annotations

import json
import tempfile
import unittest
from glass_translator.ocr.utils import recommended_ocr_threads
from pathlib import Path
from unittest.mock import patch

import glass_translator.config as config


class ConfigTests(unittest.TestCase):
    def test_hardware_aware_default_is_two_threads_on_four_logical_cpus(self):
        self.assertEqual(recommended_ocr_threads(logical_cpus=4), 2)

    def test_loaded_settings_do_not_share_mutable_defaults(self):
        first = config.load_settings()
        first["glossary"]["example"] = "value"
        second = config.load_settings()
        self.assertNotIn("example", second["glossary"])
        self.assertNotIn("example", config.DEFAULT_SETTINGS["glossary"])


    def test_legacy_ocr_single_thread_default_migrates_to_hardware_recommendation(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"ocr_cpu_threads": 1}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path), \
                 patch("glass_translator.config.recommended_ocr_threads", return_value=2):
                settings = config.load_settings()
        self.assertEqual(settings["ocr_cpu_threads"], 2)


    def test_explicit_single_ocr_thread_setting_is_preserved_in_new_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({
                "settings_version": 2,
                "ocr_cpu_threads": 1,
            }), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["ocr_cpu_threads"], 1)

    def test_ocr_cpu_thread_setting_is_clamped(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"ocr_cpu_threads": 99}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["ocr_cpu_threads"], 8)

    def test_nllb_mode_is_available_but_defaults_to_one_cpu_thread(self):
        self.assertIn("offline_nllb", config.MODE_NAMES)
        self.assertEqual(config.DEFAULT_SETTINGS["nllb_cpu_threads"], 1)

    def test_translation_display_duration_defaults_to_two_seconds(self):
        self.assertEqual(config.DEFAULT_SETTINGS["translation_display_seconds"], 2)

    def test_translation_display_duration_is_clamped_to_supported_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"translation_display_seconds": 99}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["translation_display_seconds"], 10)

    def test_translation_display_duration_is_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings_path = root / "settings.json"
            with patch("glass_translator.config.BASE_DIR", root), patch("glass_translator.config.SETTINGS_PATH", settings_path):
                config.save_settings({"translation_display_seconds": 3, "mode": "free_online"})
                saved = json.loads(settings_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["translation_display_seconds"], 3)
        self.assertEqual(saved["settings_version"], 5)


    def test_keep_last_translation_on_stop_defaults_to_enabled(self):
        self.assertTrue(config.DEFAULT_SETTINGS["keep_last_translation_on_stop"])

    def test_keep_last_translation_on_stop_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings_path = root / "settings.json"
            with patch("glass_translator.config.BASE_DIR", root), patch("glass_translator.config.SETTINGS_PATH", settings_path):
                config.save_settings({"keep_last_translation_on_stop": False, "mode": "free_online"})
                saved = json.loads(settings_path.read_text(encoding="utf-8"))
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                loaded = config.load_settings()
        self.assertFalse(saved["keep_last_translation_on_stop"])
        self.assertFalse(loaded["keep_last_translation_on_stop"])

    def test_nllb_quality_mode_is_available_and_legacy_aliases_migrate(self):
        self.assertIn("offline_nllb_quality", config.MODE_NAMES)
        for alias in ("offline_nllb_1_3b", "nllb_quality", "offline_nllb_2b"):
            self.assertEqual(config._migrate_mode(alias), "offline_nllb_quality")

    def test_only_two_themes_are_exposed(self):
        self.assertEqual(set(config.THEMES), {"روشن", "تاریک"})

    def test_old_light_theme_is_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"theme": "Ivory Glass"}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["theme"], "روشن")
        self.assertEqual(settings["toolbar_style"], "theme")

    def test_old_dark_theme_is_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"theme": "Obsidian"}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["theme"], "تاریک")

    def test_old_online_mode_is_migrated_to_free_no_key_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({
                "mode": "online",
                "online_provider": "google",
                "online_proxy": "http://127.0.0.1:7890",
            }), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["mode"], "free_online")
        self.assertNotIn("online_provider", settings)
        self.assertNotIn("online_proxy", settings)

    def test_old_mozilla_mode_is_migrated_to_free_no_key_gateway(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"mode": "mozilla", "mozilla_endpoint": "http://127.0.0.1:8080/v1/translate"}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["mode"], "free_online")
        self.assertNotIn("mozilla_endpoint", settings)

    def test_google_without_api_key_migrates_to_free_online_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"mode": "google", "google_api_key": ""}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["mode"], "free_online")

    def test_google_with_api_key_keeps_official_cloud_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"mode": "google", "google_api_key": "configured"}), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["mode"], "google")

    def test_old_offline_mode_migrates_to_embedded_marian_without_old_server_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({
                "mode": "offline",
                "hy_mt3_model": "tencent/Hy-MT3-1.8B-GGUF",
                "offline_source": "en",
                "offline_target": "fa",
            }), encoding="utf-8")
            with patch("glass_translator.config.SETTINGS_PATH", settings_path):
                settings = config.load_settings()
        self.assertEqual(settings["mode"], "offline")
        self.assertNotIn("offline_cpu_threads", settings)
        self.assertNotIn("hy_mt3_model", settings)
        self.assertNotIn("offline_source", settings)

    def test_save_settings_removes_retired_google_and_argos_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings_path = root / "settings.json"
            with patch("glass_translator.config.BASE_DIR", root), patch("glass_translator.config.SETTINGS_PATH", settings_path):
                config.save_settings({
                    "theme": "تاریک",
                    "mode": "online",
                    "online_provider": "google",
                    "online_proxy": "127.0.0.1:7890",
                    "offline_source": "en",
                    "offline_target": "fa",
                })
            saved = json.loads(settings_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["mode"], "free_online")
        for retired_key in ("online_provider", "online_proxy", "offline_source", "offline_target", "mozilla_endpoint", "hy_mt3_base_url", "hy_mt3_model"):
            self.assertNotIn(retired_key, saved)


if __name__ == "__main__":
    unittest.main()
