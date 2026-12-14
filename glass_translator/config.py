from __future__ import annotations

import json
import copy
import os
import sys
from pathlib import Path
from typing import Any

from glass_translator.ocr.utils import recommended_ocr_threads, normalize_ocr_profile

APP_NAME = "GlassTranslator"

if os.environ.get("GLASSTRANSLATOR_PORTABLE", "").strip() == "1":
    if getattr(sys, "frozen", False):
        _portable_root = Path(sys.executable).resolve().parent
    else:
        _portable_root = Path(__file__).resolve().parents[1]
    BASE_DIR = _portable_root / "data"
elif sys.platform == "win32":
    BASE_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
else:
    BASE_DIR = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / APP_NAME

SETTINGS_PATH = BASE_DIR / "settings.json"
HISTORY_DB_PATH = BASE_DIR / "history.sqlite3"

DEFAULT_SETTINGS: dict[str, Any] = {
    "settings_version": 5,
    "mode": "free_online",
    "theme": "روشن",
    "toolbar_orientation": "horizontal",
    "toolbar_style": "theme",
    "toolbar_x": 60,
    "toolbar_y": 70,
    "opacity": 88,
    "corner_radius": 6,
    "font_size": 16,
    "caption_style": "glass",
    # How long each translated dialogue remains visible before the next queued
    # translation replaces it. The timer starts when the item is actually shown.
    "translation_display_seconds": 2,
    "keep_last_translation_on_stop": True,
    "scan_interval_ms": 400,
    "stable_reads": 1,
    "ocr_cpu_threads": recommended_ocr_threads(),
    "capture_queue_capacity": 3,
    "ocr_idle_unload_seconds": 180,
    "follow_target_window": True,
    "replace_text_overlay": True,
    "status_log_enabled": True,
    "quality_profile": "fast",
    "glossary": {},
    "history_persistent": False,
    "google_api_key": "",
    "free_online_endpoint": "https://mozhi.adminforge.de",
    "free_online_engine": "google",
    "lmstudio_base_url": "http://127.0.0.1:1234/v1",
    "lmstudio_model": "",
    "lmstudio_system_prompt": "Translate English game dialogue into fluent, natural Persian. Preserve names, terminology, tone and meaning. Output only the Persian translation.",
    "lmstudio_temperature": 0.2,
    "lmstudio_max_tokens": 768,
    "nllb_cpu_threads": 1,
}

THEMES: dict[str, dict[str, str]] = {
    # Aurora Glass: high-contrast pearl surfaces in light mode and layered
    # blue graphite in dark mode. Semantic colors keep every control coherent.
    "روشن": {
        "background": "#F5F7FC",
        "panel": "#FFFFFF",
        "input": "#F8FAFE",
        "text": "#17243A",
        "muted": "#66758B",
        "border": "#D7E0ED",
        "separator": "#EAF0F8",
        "toolbar": "#FCFDFF",
        "accent": "#4456D9",
        "accent_hover": "#3547C2",
        "accent_pressed": "#2B3CA8",
        "accent_soft": "#E9EDFF",
        "on_accent": "#FFFFFF",
        "focus": "#AAB7FF",
        "success": "#11856B",
        "success_soft": "#E2F5EF",
        "warning": "#A86512",
        "warning_soft": "#FFF2DB",
        "danger": "#C23C52",
        "danger_soft": "#FCE9ED",
    },
    "تاریک": {
        "background": "#0B1220",
        "panel": "#121D2E",
        "input": "#0E1929",
        "text": "#F0F4FC",
        "muted": "#A2B0C4",
        "border": "#2A3A54",
        "separator": "#1B2A40",
        "toolbar": "#101B2D",
        "accent": "#9BAAFF",
        "accent_hover": "#B0BCFF",
        "accent_pressed": "#8093FA",
        "accent_soft": "#263354",
        "on_accent": "#111827",
        "focus": "#8498FF",
        "success": "#4AD6B0",
        "success_soft": "#173D3B",
        "warning": "#F2C078",
        "warning_soft": "#41321F",
        "danger": "#FF8796",
        "danger_soft": "#422530",
    },
}

_THEME_MIGRATIONS = {
    "light": "روشن", "dark": "تاریک", "ivory glass": "روشن", "arctic glass": "روشن",
    "amethyst glass": "روشن", "warm sand": "روشن", "obsidian": "تاریک", "forest glass": "تاریک",
}

MODE_NAMES = {
    "free_online": "ترجمه آنلاین رایگان · بدون کلید API",
    "google": "Google Cloud Translation · Online",
    "local": "Local AI · LM Studio",
    "offline": "Marian NMT · آفلاین سبک",
    "offline_nllb": "NLLB-200 Fast · آفلاین سریع",
    "offline_nllb_quality": "NLLB-200 Quality 1.3B · آفلاین باکیفیت",
}

_RETIRED_SETTINGS = (
    "online_provider", "online_proxy", "libretranslate_url", "libretranslate_api_key",
    "microsoft_translator_endpoint", "microsoft_translator_key", "microsoft_translator_region",
    "offline_source", "offline_target", "offline_cpu_threads", "mozilla_endpoint", "hy_mt3_base_url", "hy_mt3_model",
    "overlay_x", "overlay_y", "overlay_width", "overlay_height",
)


def _migrate_mode(value: Any) -> str:
    mode = str(value or "local").strip().lower()
    if mode in {"online", "mozilla"}:
        # Previous generic/Firefox online modes now use the free no-key gateway.
        return "free_online"
    if mode in {"offline_nllb_1_3b", "nllb_quality", "offline_nllb_2b"}:
        mode = "offline_nllb_quality"
    if mode not in MODE_NAMES:
        return "local"
    return mode


def load_settings() -> dict[str, Any]:
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    try:
        if SETTINGS_PATH.exists():
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                settings.update(loaded)
                # Older releases hard-coded OCR to one CPU thread and exposed no
                # control in the UI. Migrate only that legacy default to the
                # hardware-aware recommendation; newer saved user choices remain intact.
                try:
                    previous_settings_version = int(loaded.get("settings_version", 1))
                    if previous_settings_version < 2 and int(loaded.get("ocr_cpu_threads", 1)) == 1:
                        settings["ocr_cpu_threads"] = recommended_ocr_threads()
                except (TypeError, ValueError):
                    settings["ocr_cpu_threads"] = DEFAULT_SETTINGS["ocr_cpu_threads"]
                settings["settings_version"] = 5
    except (OSError, json.JSONDecodeError):
        pass

    try:
        settings["ocr_cpu_threads"] = max(1, min(8, int(settings.get("ocr_cpu_threads", DEFAULT_SETTINGS["ocr_cpu_threads"]))))
    except (TypeError, ValueError):
        settings["ocr_cpu_threads"] = DEFAULT_SETTINGS["ocr_cpu_threads"]
    settings["quality_profile"] = normalize_ocr_profile(settings.get("quality_profile", "fast"))
    settings["keep_last_translation_on_stop"] = bool(settings.get("keep_last_translation_on_stop", True))
    try:
        settings["translation_display_seconds"] = max(
            1, min(10, int(settings.get("translation_display_seconds", 2)))
        )
    except (TypeError, ValueError):
        settings["translation_display_seconds"] = 2

    theme = str(settings.get("theme", DEFAULT_SETTINGS["theme"])).strip()
    if theme not in THEMES:
        settings["theme"] = _THEME_MIGRATIONS.get(theme.casefold(), DEFAULT_SETTINGS["theme"])
    settings["toolbar_style"] = "theme"
    settings["mode"] = _migrate_mode(settings.get("mode"))
    if settings["mode"] == "google" and not str(settings.get("google_api_key", "")).strip():
        settings["mode"] = "free_online"
    for key in _RETIRED_SETTINGS:
        settings.pop(key, None)
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    normalized = dict(settings)
    normalized["settings_version"] = 5
    try:
        normalized["translation_display_seconds"] = max(
            1, min(10, int(normalized.get("translation_display_seconds", 2)))
        )
    except (TypeError, ValueError):
        normalized["translation_display_seconds"] = 2
    normalized["keep_last_translation_on_stop"] = bool(normalized.get("keep_last_translation_on_stop", True))
    theme = str(normalized.get("theme", DEFAULT_SETTINGS["theme"])).strip()
    if theme not in THEMES:
        normalized["theme"] = _THEME_MIGRATIONS.get(theme.casefold(), DEFAULT_SETTINGS["theme"])
    normalized["toolbar_style"] = "theme"
    normalized["mode"] = _migrate_mode(normalized.get("mode"))
    if normalized["mode"] == "google" and not str(normalized.get("google_api_key", "")).strip():
        normalized["mode"] = "free_online"
    for key in _RETIRED_SETTINGS:
        normalized.pop(key, None)
    temp_path = SETTINGS_PATH.with_suffix(".tmp")
    temp_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(SETTINGS_PATH)


def ensure_app_dir() -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)
