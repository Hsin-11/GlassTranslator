from __future__ import annotations

import json
import copy
import math
import os
import sys
from pathlib import Path
from typing import Any

from glass_translator.ocr.utils import OCR_PROFILES, recommended_ocr_threads, normalize_ocr_profile

APP_NAME = "GlassTranslator"
DEFAULT_THEME = "تاریک"
CAPTION_STYLES = frozenset({"glass", "cinematic", "minimal", "classic"})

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
    "settings_version": 6,
    "mode": "free_online",
    "theme": DEFAULT_THEME,
    "toolbar_orientation": "horizontal",
    "toolbar_style": "theme",
    "toolbar_x": 60,
    "toolbar_y": 70,
    "opacity": 88,
    "caption_opacity": 88,
    "corner_radius": 6,
    "caption_corner_radius": 8,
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
    "ocr_profile_settings": {},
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

def _safe_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    """Coerce an untrusted setting to a bounded integer without raising."""
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = int(default)
    return max(int(minimum), min(int(maximum), parsed))


def _safe_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    """Coerce a finite numeric setting and clamp it to the supported range."""
    try:
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("non-finite number")
    except (TypeError, ValueError, OverflowError):
        parsed = float(default)
    return max(float(minimum), min(float(maximum), parsed))


def _safe_bool(value: Any, default: bool = False) -> bool:
    """Parse booleans from JSON-compatible values without treating 'false' as true."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and not math.isfinite(value):
        return bool(default)
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        token = value.strip().casefold()
        if token in {"1", "true", "yes", "on", "enabled"}:
            return True
        if token in {"0", "false", "no", "off", "disabled", ""}:
            return False
    return bool(default)


def normalize_glossary(value: Any) -> dict[str, Any]:
    """Normalize legacy and structured glossary entries at every input boundary."""
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {}
    for index, (raw_source, raw_target) in enumerate(value.items()):
        if index >= 5000:
            break
        source = str(raw_source or "").strip()[:200]
        if not source:
            continue
        if isinstance(raw_target, str):
            target = raw_target.strip()[:2000]
            if target:
                result[source] = target
            continue
        if not isinstance(raw_target, dict):
            continue
        target = str(raw_target.get("target", "") or "").strip()[:2000]
        if not target:
            continue
        category_value = raw_target.get("category", "عمومی")
        category = str(category_value or "عمومی").strip()[:80] or "عمومی"
        result[source] = {
            "target": target,
            "category": category,
            "enabled": _safe_bool(raw_target.get("enabled", True), True),
            "priority": _safe_int(raw_target.get("priority", 0), 0, -100, 100),
            "case_sensitive": _safe_bool(raw_target.get("case_sensitive", False), False),
        }
    return result


def _normalize_control_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Validate settings used by Qt controls and runtime workers before use."""
    bounded_integers = {
        "toolbar_x": (DEFAULT_SETTINGS["toolbar_x"], -100000, 100000),
        "toolbar_y": (DEFAULT_SETTINGS["toolbar_y"], -100000, 100000),
        "opacity": (DEFAULT_SETTINGS["opacity"], 35, 100),
        "caption_opacity": (DEFAULT_SETTINGS["caption_opacity"], 35, 100),
        "corner_radius": (DEFAULT_SETTINGS["corner_radius"], 3, 10),
        "caption_corner_radius": (DEFAULT_SETTINGS["caption_corner_radius"], 0, 20),
        "font_size": (DEFAULT_SETTINGS["font_size"], 10, 30),
        "scan_interval_ms": (DEFAULT_SETTINGS["scan_interval_ms"], 200, 2000),
        "stable_reads": (DEFAULT_SETTINGS["stable_reads"], 1, 3),
        "ocr_cpu_threads": (DEFAULT_SETTINGS["ocr_cpu_threads"], 1, 8),
        "nllb_cpu_threads": (DEFAULT_SETTINGS["nllb_cpu_threads"], 1, 4),
        "lmstudio_max_tokens": (DEFAULT_SETTINGS["lmstudio_max_tokens"], 64, 4096),
        "capture_queue_capacity": (DEFAULT_SETTINGS["capture_queue_capacity"], 1, 16),
        "ocr_idle_unload_seconds": (DEFAULT_SETTINGS["ocr_idle_unload_seconds"], 0, 3600),
        "translation_display_seconds": (DEFAULT_SETTINGS["translation_display_seconds"], 1, 10),
    }
    for key, (default, minimum, maximum) in bounded_integers.items():
        settings[key] = _safe_int(settings.get(key, default), default, minimum, maximum)

    settings["lmstudio_temperature"] = _safe_float(
        settings.get("lmstudio_temperature", DEFAULT_SETTINGS["lmstudio_temperature"]),
        DEFAULT_SETTINGS["lmstudio_temperature"], 0.0, 2.0,
    )
    for key in (
        "keep_last_translation_on_stop", "replace_text_overlay", "follow_target_window",
        "status_log_enabled", "history_persistent",
    ):
        settings[key] = _safe_bool(settings.get(key, DEFAULT_SETTINGS[key]), DEFAULT_SETTINGS[key])

    orientation = str(settings.get("toolbar_orientation", "horizontal") or "horizontal").strip().lower()
    settings["toolbar_orientation"] = orientation if orientation in {"horizontal", "vertical"} else "horizontal"
    engine = str(settings.get("free_online_engine", "google") or "google").strip().lower()
    settings["free_online_engine"] = engine if engine in {"google"} else "google"

    string_limits = {
        "google_api_key": ("", 512),
        "free_online_endpoint": (DEFAULT_SETTINGS["free_online_endpoint"], 2048),
        "lmstudio_base_url": (DEFAULT_SETTINGS["lmstudio_base_url"], 2048),
        "lmstudio_model": ("", 300),
        "lmstudio_system_prompt": (DEFAULT_SETTINGS["lmstudio_system_prompt"], 12000),
    }
    for key, (default, limit) in string_limits.items():
        raw = settings.get(key, default)
        settings[key] = (str(raw) if raw is not None else default)[:limit]

    settings["quality_profile"] = normalize_ocr_profile(settings.get("quality_profile", "fast"))
    raw_profiles = settings.get("ocr_profile_settings")
    profiles: dict[str, dict[str, int]] = {}
    fallback_threads = settings.get("ocr_cpu_threads", DEFAULT_SETTINGS["ocr_cpu_threads"])
    for profile_key, preset in OCR_PROFILES.items():
        raw = raw_profiles.get(profile_key, {}) if isinstance(raw_profiles, dict) else {}
        if not isinstance(raw, dict):
            raw = {}
        profiles[profile_key] = {
            "scan_interval_ms": _safe_int(
                raw.get("scan_interval_ms", preset["interval_ms"]), preset["interval_ms"], 200, 2000
            ),
            "stable_reads": _safe_int(
                raw.get("stable_reads", preset["stable_reads"]), preset["stable_reads"], 1, 3
            ),
            "ocr_cpu_threads": _safe_int(
                raw.get("ocr_cpu_threads", fallback_threads), fallback_threads, 1, 8
            ),
        }
    # Migrate legacy global controls into the currently selected profile only;
    # other profiles retain independent preset/custom values.
    active_profile = settings["quality_profile"]
    if not isinstance(raw_profiles, dict) or active_profile not in raw_profiles:
        # Migrate legacy global controls into the currently selected profile.
        active = profiles[active_profile]
        active["scan_interval_ms"] = settings["scan_interval_ms"]
        active["stable_reads"] = settings["stable_reads"]
        active["ocr_cpu_threads"] = settings["ocr_cpu_threads"]
    else:
        # Runtime workers still consume the global active controls. Keep them
        # synchronized with the selected profile whenever settings are loaded
        # or saved, while retaining independent values for the other profiles.
        active = profiles[active_profile]
        settings["scan_interval_ms"] = active["scan_interval_ms"]
        settings["stable_reads"] = active["stable_reads"]
        settings["ocr_cpu_threads"] = active["ocr_cpu_threads"]
    settings["ocr_profile_settings"] = profiles
    settings["glossary"] = normalize_glossary(settings.get("glossary", {}))
    return settings


THEMES: dict[str, dict[str, str]] = {
    # Aurora Glass: high-contrast pearl surfaces in light mode and layered
    # blue graphite in dark mode. Semantic colors keep every control coherent.
    "روشن": {
        "background": "#F5F7FC",
        "panel": "#FFFFFF",
        "input": "#F8FAFE",
        "text": "#17243A",
        "muted": "#58677A",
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
        # Graphite surfaces with an icy-blue accent: the dark-first desktop
        # expression of the Liquid Glass system (not a literal mobile port).
        "background": "#0B1119",
        "panel": "#151F2B",
        "input": "#101A27",
        "text": "#F2F6FC",
        "muted": "#B2BECE",
        "border": "#324252",
        "separator": "#222F3E",
        "toolbar": "#121D29",
        "accent": "#9BD6FF",
        "accent_hover": "#B7E4FF",
        "accent_pressed": "#7BC6F6",
        "accent_soft": "#20394C",
        "on_accent": "#0A1926",
        "focus": "#A9DFFF",
        "success": "#56D5AD",
        "success_soft": "#173C35",
        "warning": "#F0C27A",
        "warning_soft": "#40341F",
        "danger": "#FF97A4",
        "danger_soft": "#422A35",
    },
    "اورورا": {
        "background": "#10101C",
        "panel": "#191A2B",
        "input": "#141625",
        "text": "#F4F2FF",
        "muted": "#B0AEC8",
        "border": "#37314F",
        "separator": "#29243D",
        "toolbar": "#17182A",
        "accent": "#B49AFF",
        "accent_hover": "#C9B8FF",
        "accent_pressed": "#9879F0",
        "accent_soft": "#30264B",
        "on_accent": "#171226",
        "focus": "#B49AFF",
        "success": "#67DCC0",
        "success_soft": "#1B3B3B",
        "warning": "#F4C982",
        "warning_soft": "#44351F",
        "danger": "#FF8FA7",
        "danger_soft": "#452535",
    },
}

_THEME_MIGRATIONS = {
    "light": "روشن", "dark": "تاریک", "ivory glass": "روشن", "arctic glass": "روشن",
    "amethyst glass": "روشن", "warm sand": "روشن", "obsidian": "تاریک", "forest glass": "تاریک", "aurora": "اورورا", "aurora glass": "اورورا",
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
                # The caption opacity used to share the toolbar opacity value.
                # Preserve the user's previous appearance when migrating.
                if "caption_opacity" not in loaded:
                    settings["caption_opacity"] = loaded.get("opacity", DEFAULT_SETTINGS["caption_opacity"])
                # Caption panel geometry is now independent from the floating toolbar.
                if "caption_corner_radius" not in loaded:
                    settings["caption_corner_radius"] = loaded.get("corner_radius", DEFAULT_SETTINGS["caption_corner_radius"])
                # Older releases hard-coded OCR to one CPU thread and exposed no
                # control in the UI. Migrate only that legacy default to the
                # hardware-aware recommendation; newer saved user choices remain intact.
                try:
                    previous_settings_version = int(loaded.get("settings_version", 1))
                    if previous_settings_version < 2 and int(loaded.get("ocr_cpu_threads", 1)) == 1:
                        settings["ocr_cpu_threads"] = recommended_ocr_threads()
                except (TypeError, ValueError):
                    settings["ocr_cpu_threads"] = DEFAULT_SETTINGS["ocr_cpu_threads"]
                settings["settings_version"] = 6
    except (OSError, UnicodeError, json.JSONDecodeError):
        # A truncated or invalidly encoded settings file must never prevent
        # startup; use defaults and let the next successful save repair it.
        pass

    try:
        settings["ocr_cpu_threads"] = max(1, min(8, int(settings.get("ocr_cpu_threads", DEFAULT_SETTINGS["ocr_cpu_threads"]))))
    except (TypeError, ValueError):
        settings["ocr_cpu_threads"] = DEFAULT_SETTINGS["ocr_cpu_threads"]
    settings["quality_profile"] = normalize_ocr_profile(settings.get("quality_profile", "fast"))
    caption_style = str(settings.get("caption_style", "glass")).strip().lower()
    settings["caption_style"] = caption_style if caption_style in CAPTION_STYLES else "glass"
    settings["keep_last_translation_on_stop"] = _safe_bool(settings.get("keep_last_translation_on_stop", True), True)
    try:
        settings["translation_display_seconds"] = max(
            1, min(10, int(settings.get("translation_display_seconds", 2)))
        )
    except (TypeError, ValueError):
        settings["translation_display_seconds"] = 2

    theme = str(settings.get("theme", DEFAULT_SETTINGS["theme"])).strip()
    if theme not in THEMES:
        settings["theme"] = _THEME_MIGRATIONS.get(theme.casefold(), DEFAULT_SETTINGS["theme"])
    settings["glossary"] = normalize_glossary(settings.get("glossary", {}))
    settings["toolbar_style"] = "theme"
    settings["mode"] = _migrate_mode(settings.get("mode"))
    if settings["mode"] == "google" and not str(settings.get("google_api_key", "")).strip():
        settings["mode"] = "free_online"
    for key in _RETIRED_SETTINGS:
        settings.pop(key, None)
    return _normalize_control_settings(settings)


def save_settings(settings: dict[str, Any]) -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    normalized = dict(settings)
    normalized["settings_version"] = 6
    try:
        normalized["translation_display_seconds"] = max(
            1, min(10, int(normalized.get("translation_display_seconds", 2)))
        )
    except (TypeError, ValueError):
        normalized["translation_display_seconds"] = 2
    normalized["keep_last_translation_on_stop"] = _safe_bool(normalized.get("keep_last_translation_on_stop", True), True)
    caption_style = str(normalized.get("caption_style", "glass")).strip().lower()
    normalized["caption_style"] = caption_style if caption_style in CAPTION_STYLES else "glass"
    theme = str(normalized.get("theme", DEFAULT_SETTINGS["theme"])).strip()
    if theme not in THEMES:
        normalized["theme"] = _THEME_MIGRATIONS.get(theme.casefold(), DEFAULT_SETTINGS["theme"])
    normalized["glossary"] = normalize_glossary(normalized.get("glossary", {}))
    normalized["toolbar_style"] = "theme"
    normalized["mode"] = _migrate_mode(normalized.get("mode"))
    if normalized["mode"] == "google" and not str(normalized.get("google_api_key", "")).strip():
        normalized["mode"] = "free_online"
    for key in _RETIRED_SETTINGS:
        normalized.pop(key, None)
    normalized = _normalize_control_settings(normalized)
    temp_path = SETTINGS_PATH.with_suffix(".tmp")
    temp_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(SETTINGS_PATH)


def ensure_app_dir() -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)
