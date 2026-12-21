from __future__ import annotations

from glass_translator.version import USER_AGENT

from typing import Any
from html import unescape
import asyncio
import requests
from urllib.parse import urlparse
from glass_translator.translation.marian import MarianModelError, translate_en_to_fa
from glass_translator.translation.nllb import NLLBTranslationError
from glass_translator.translation.nllb_client import translate_nllb_isolated
from glass_translator.translation.knowledge import TranslationKnowledgeLayer


class TranslationError(RuntimeError):
    """A user-displayable translation error."""


def _normalize_openai_base_url(value: Any, default: str = "http://127.0.0.1:1234/v1") -> str:
    base_url = str(value or default).strip().rstrip("/")
    if not base_url:
        base_url = default
    if "://" not in base_url:
        base_url = "http://" + base_url
    for suffix in ("/chat/completions", "/models"):
        if base_url.endswith(suffix):
            base_url = base_url[: -len(suffix)].rstrip("/")
    if not base_url.endswith("/v1"):
        base_url += "/v1"
    return base_url


def translate_text(text: str, settings: dict[str, Any], context: str = "") -> str:
    """Translate EN→FA with the selected local engine."""
    text = str(text or "").strip()
    if not text:
        raise TranslationError("متن ورودی خالی است؛ محدوده OCR را بررسی کن.")

    mode = str(settings.get("mode", "local")).strip().lower()
    # Protect glossary phrases before provider-specific tokenization so the same
    # terminology policy applies to local, cloud, free-online and offline engines.
    protected = text
    replacements: dict[str, str] = {}
    for index, (source, target, case_sensitive, _priority) in enumerate(TranslationKnowledgeLayer.glossary_rules(settings.get("glossary", {}))):
        marker = f"ZXQTERM{index:04d}QXZ"
        import re
        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(r"(?<!\w)" + re.escape(source) + r"(?!\w)", flags)
        protected, count = pattern.subn(marker, protected)
        if count:
            replacements[marker] = target
    if mode == "free_online":
        result = _translate_free_online(protected, settings)
    elif mode == "google":
        result = _translate_google_cloud(protected, settings)
    elif mode == "offline":
        result = _translate_marian_offline(protected, settings)
    elif mode == "offline_nllb":
        result = _translate_nllb_offline(protected, settings, profile="fast")
    elif mode == "offline_nllb_quality":
        result = _translate_nllb_offline(protected, settings, profile="quality")
    else:
        result = _translate_local_ai(protected, settings, context)
    for marker, target in replacements.items():
        import re
        pattern = re.compile(re.escape(marker), re.IGNORECASE)
        result, restored = pattern.subn(lambda _match, value=target: value, result)
        if restored == 0:
            raise TranslationError(
                "موتور ترجمه یکی از نشانه‌های واژه‌نامه را حفظ نکرد؛ برای جلوگیری از خروجی ناقص، نتیجه پذیرفته نشد."
            )
    return result


def _translate_google_cloud(text: str, settings: dict[str, Any]) -> str:
    """Use Google's documented Cloud Translation Basic v2 REST API."""
    api_key = str(settings.get("google_api_key", "")).strip()
    if not api_key:
        raise TranslationError(
            "کلید Google Cloud Translation وارد نشده است. در تنظیمات، کلید API پروژه‌ای را وارد کن "
            "که Cloud Translation API در آن فعال باشد. این سرویس ممکن است هزینه داشته باشد."
        )
    try:
        response = requests.post(
            "https://translation.googleapis.com/language/translate/v2",
            params={"key": api_key},
            json={"q": text, "source": "en", "target": "fa", "format": "text", "model": "nmt"},
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            timeout=(5, 25),
        )
        response.raise_for_status()
        data = response.json()
    except requests.ConnectionError as exc:
        raise TranslationError("اتصال به Google Cloud Translation برقرار نشد؛ اینترنت را بررسی کن.") from exc
    except requests.Timeout as exc:
        raise TranslationError("Google Cloud Translation در زمان مجاز پاسخ نداد؛ دوباره تلاش کن.") from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "نامشخص"
        details = ""
        try:
            details = str(exc.response.json().get("error", {}).get("message", ""))
        except Exception:
            pass
        if status in (400, 403):
            hint = "کلید API، فعال بودن Cloud Translation API و محدودیت‌های کلید را بررسی کن."
        elif status == 429:
            hint = "سهمیه درخواست یا محدودیت مصرف سرویس به پایان رسیده است."
        else:
            hint = "وضعیت پروژه و دسترسی API را بررسی کن."
        raise TranslationError(f"Google Cloud Translation خطای HTTP {status} برگرداند. {hint} {details}") from exc
    except requests.RequestException as exc:
        raise TranslationError(f"درخواست Google Cloud Translation ناموفق بود: {exc}") from exc
    except ValueError as exc:
        raise TranslationError("پاسخ Google Cloud Translation قالب JSON معتبری ندارد.") from exc

    try:
        result = data["data"]["translations"][0]["translatedText"]
    except (KeyError, IndexError, TypeError) as exc:
        raise TranslationError("Google Cloud Translation پاسخ ترجمه معتبری برنگرداند.") from exc
    result = unescape(str(result or "")).strip()
    if not result:
        raise TranslationError("Google Cloud Translation ترجمه خالی برگرداند.")
    return result



_DEFAULT_MOZHI_ENDPOINTS = (
    "https://mozhi.adminforge.de",
    "https://mozhi.pussthecat.org",
)
_MOZHI_ENGINES = {"google", "deepl", "duckduckgo", "libretranslate", "mymemory", "reverso", "yandex"}
_MYMEMORY_URL = "https://api.mymemory.translated.net/get"


def _translate_googletrans(text: str) -> str:
    """Use the open-source, unofficial googletrans client without an API key.

    It calls Google's public translate web endpoint. Google can rate-limit or
    change this undocumented interface, so callers must keep fallbacks.
    """
    try:
        from googletrans import Translator
    except ImportError as exc:
        raise TranslationError(
            "کتابخانهٔ googletrans نصب نیست. setup_windows.bat را اجرا کن."
        ) from exc

    async def _request() -> str:
        # translate.googleapis.com selects googletrans' no-ticket GTX endpoint.
        async with Translator(
            service_urls=["translate.googleapis.com"],
            raise_exception=True,
            timeout=10.0,
        ) as client:
            result = await client.translate(text, src="en", dest="fa")
            return str(getattr(result, "text", "") or "").strip()

    try:
        translated = asyncio.run(_request())
    except Exception as exc:
        raise TranslationError(
            f"اتصال مستقیم به Google Translate (نسخهٔ غیررسمی) ناموفق بود: {exc}"
        ) from exc
    translated = unescape(translated).strip()
    if not translated or translated.casefold() == text.strip().casefold():
        raise TranslationError("Google Translate پاسخ ترجمهٔ معتبری برنگرداند.")
    return translated


def _validated_http_base_url(value: Any, default: str) -> str:
    base = str(value or default).strip().rstrip("/") or default
    parsed = urlparse(base)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc or parsed.username or parsed.password:
        raise TranslationError("نشانی سرویس آنلاین معتبر نیست؛ نشانی باید با https:// شروع شود.")
    return base


def _extract_mozhi_translation(data: Any) -> str:
    if isinstance(data, str):
        return data.strip()
    if not isinstance(data, dict):
        return ""
    if data.get("error") or data.get("errorMsg"):
        return ""
    for key in ("translated-text", "translation", "translatedText"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return unescape(value).strip()
    return ""


def _translate_mozhi(text: str, endpoint: str, engine: str = "google") -> str:
    url = endpoint.rstrip("/") + "/api/translate"
    try:
        response = requests.get(
            url,
            params={"engine": engine, "from": "en", "to": "fa", "text": text},
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            timeout=(2, 5),
        )
        response.raise_for_status()
        result = _extract_mozhi_translation(response.json())
    except requests.Timeout as exc:
        raise TranslationError("درگاه رایگان ترجمه پاسخ نداد (timeout).") from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "نامشخص"
        raise TranslationError(f"درگاه رایگان ترجمه خطای HTTP {status} برگرداند.") from exc
    except (requests.RequestException, ValueError) as exc:
        raise TranslationError(f"پاسخ درگاه رایگان ترجمه قابل دریافت یا خواندن نبود: {exc}") from exc
    if not result:
        raise TranslationError("درگاه Mozhi ترجمه معتبری برنگرداند.")
    return result


def _split_utf8_chunks(text: str, max_bytes: int = 450) -> list[str]:
    """Split at word boundaries without exceeding MyMemory's 500-byte limit."""
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start
        used = 0
        last_space = -1
        while end < len(text):
            char_size = len(text[end].encode("utf-8"))
            if used + char_size > max_bytes:
                break
            used += char_size
            if text[end].isspace():
                last_space = end
            end += 1
        if end < len(text) and last_space > start:
            end = last_space + 1
        if end == start:
            end = start + 1
        chunks.append(text[start:end])
        start = end
    return chunks


def _translate_mymemory(text: str) -> str:
    translated_parts: list[str] = []
    for chunk in _split_utf8_chunks(text):
        try:
            response = requests.get(
                _MYMEMORY_URL,
                params={"q": chunk, "langpair": "en|fa", "mt": "1"},
                headers={"Accept": "application/json", "User-Agent": USER_AGENT},
                timeout=(2, 7),
            )
            response.raise_for_status()
            data = response.json()
        except requests.Timeout as exc:
            raise TranslationError("MyMemory در زمان مجاز پاسخ نداد.") from exc
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "نامشخص"
            raise TranslationError(f"MyMemory خطای HTTP {status} برگرداند.") from exc
        except (requests.RequestException, ValueError) as exc:
            raise TranslationError(f"پاسخ MyMemory قابل دریافت یا خواندن نبود: {exc}") from exc

        if not isinstance(data, dict):
            raise TranslationError("پاسخ MyMemory ساختار معتبری ندارد.")
        if data.get("quotaFinished"):
            raise TranslationError("سهمیه رایگان روزانه MyMemory به پایان رسیده است.")
        try:
            response_status = int(data.get("responseStatus", 0) or 0)
        except (TypeError, ValueError):
            response_status = 0
        if response_status != 200:
            raise TranslationError("MyMemory نتوانست این بخش را ترجمه کند.")
        payload = data.get("responseData", {})
        result = payload.get("translatedText", "") if isinstance(payload, dict) else ""
        result = unescape(str(result or "")).strip()
        if not result:
            raise TranslationError("MyMemory ترجمه خالی برگرداند.")
        translated_parts.append(result)
    return " ".join(part.strip() for part in translated_parts if part.strip()).strip()


def _translate_free_online(text: str, settings: dict[str, Any]) -> str:
    """Try no-key Googletrans, public Mozhi mirrors, then MyMemory.

    All providers are unofficial/community or quota-limited free endpoints.
    Subtitle text leaves the device when this mode is selected.
    """
    errors: list[str] = []
    try:
        return _translate_googletrans(text)
    except TranslationError as exc:
        errors.append(f"Google Translate بدون API: {exc}")

    engine = str(settings.get("free_online_engine", "google")).strip().lower()
    if engine not in _MOZHI_ENGINES:
        engine = "google"
    try:
        primary = _validated_http_base_url(
            settings.get("free_online_endpoint"), _DEFAULT_MOZHI_ENDPOINTS[0]
        )
    except TranslationError as exc:
        errors.append(f"نشانی Mozhi: {exc}")
        primary = _DEFAULT_MOZHI_ENDPOINTS[0]
    endpoints = [primary]
    for fallback in _DEFAULT_MOZHI_ENDPOINTS:
        if fallback not in endpoints:
            endpoints.append(fallback)

    for endpoint in endpoints[:2]:
        try:
            return _translate_mozhi(text, endpoint, engine)
        except TranslationError as exc:
            errors.append(f"{endpoint}: {exc}")

    try:
        return _translate_mymemory(text)
    except TranslationError as exc:
        errors.append(f"MyMemory: {exc}")

    raise TranslationError(
        "سرویس‌های ترجمهٔ رایگان فعلاً پاسخ‌گو نیستند. اتصال اینترنت یا محدودیت دسترسی را بررسی کن.\n"
        + "\n".join(errors)
    )


def _discover_openai_model(base_url: str, label: str) -> str:
    try:
        response = requests.get(f"{base_url}/models", timeout=(2, 5))
        response.raise_for_status()
        data = response.json()
        models = data.get("data", []) if isinstance(data, dict) else []
        if models and isinstance(models[0], dict) and models[0].get("id"):
            return str(models[0]["id"])
    except requests.RequestException as exc:
        raise TranslationError(
            f"به سرور محلی {label} وصل نشدم ({base_url}). مدل را بارگذاری و سرور API سازگار با OpenAI را اجرا کن. "
            f"جزئیات: {exc}"
        ) from exc
    except ValueError as exc:
        raise TranslationError(f"پاسخ فهرست مدل‌های {label} JSON معتبر نیست.") from exc
    raise TranslationError(
        f"به سرور {label} وصل شدم، اما مدل بارگذاری‌شده‌ای پیدا نکردم. مدل موردنظر را Load کن و سرور را Start کن."
    )


def _extract_chat_content(data: Any, label: str) -> str:
    try:
        message = data["choices"][0]["message"]["content"]
        if isinstance(message, list):
            result = "".join(
                str(part.get("text", "")) for part in message if isinstance(part, dict)
            )
        else:
            result = str(message)
    except (KeyError, IndexError, TypeError) as exc:
        raise TranslationError(f"{label} پاسخ ترجمه معتبری برنگرداند؛ قالب API مدل را بررسی کن.") from exc
    result = result.strip()
    if not result:
        raise TranslationError(f"{label} پاسخ خالی برگرداند.")
    return result


def _game_translation_prompt(text: str, context: str = "") -> str:
    context_block = (
        "\n\nUse the following glossary and previous dialogue only when relevant:\n" + context.strip()
        if context.strip() else ""
    )
    return (
        "Translate the following video-game dialogue/subtitle from English into Persian (Farsi). "
        "Write natural, fluent Persian suitable for a game. Preserve the meaning, emotional tone, "
        "speaker intent, character and place names, item/quest names, numbers, placeholders, and line breaks. "
        "Do not translate proper names by their meaning. Do not add notes, explanations, or quotation marks. "
        "Output only the Persian translation."
        f"{context_block}\n\nEnglish text:\n{text}"
    )


def _translate_openai_compatible(
    text: str,
    *,
    base_url_value: Any,
    model_value: Any,
    label: str,
    context: str = "",
    timeout: tuple[int, int] = (5, 120),
    temperature: float = 0.2,
    max_tokens: int = 768,
    system_prompt: str = "",
) -> str:
    base_url = _normalize_openai_base_url(base_url_value)
    model = str(model_value or "").strip() or _discover_openai_model(base_url, label)
    prompt = _game_translation_prompt(text, context)
    try:
        response = requests.post(
            f"{base_url}/chat/completions",
            json={
                "model": model,
                "messages": ([{"role": "system", "content": system_prompt}] if system_prompt.strip() else []) + [{"role": "user", "content": prompt}],
                "temperature": max(0.0, min(2.0, float(temperature))),
                "max_tokens": max(64, min(4096, int(max_tokens))),
                "stream": False,
            },
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
    except requests.ConnectionError as exc:
        raise TranslationError(
            f"اتصال به سرور {label} برقرار نشد ({base_url}). سرور محلی را اجرا و نشانی آن را بررسی کن. "
            f"جزئیات: {exc}"
        ) from exc
    except requests.Timeout as exc:
        raise TranslationError(
            f"ترجمه با {label} بیش از زمان مجاز طول کشید. مدل را بررسی کن یا مدل کوانتایزشده/سبک‌تری اجرا کن."
        ) from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "نامشخص"
        raise TranslationError(
            f"سرور {label} خطای HTTP {status} برگرداند. بارگذاری مدل و تنظیمات API را بررسی کن."
        ) from exc
    except requests.RequestException as exc:
        raise TranslationError(f"درخواست ترجمه به {label} ناموفق بود: {exc}") from exc
    except ValueError as exc:
        raise TranslationError(f"پاسخ {label} JSON معتبر نیست.") from exc
    return _extract_chat_content(data, label)


def _translate_marian_offline(text: str, settings: dict[str, Any]) -> str:
    """Run the small subtitle-trained Marian NMT model directly through ONNX Runtime."""
    try:
        return translate_en_to_fa(
            text,
            model_dir=settings.get("offline_model_dir") or None,
            cpu_threads=1,
        )
    except MarianModelError as exc:
        raise TranslationError(str(exc)) from exc


def _translate_nllb_offline(
    text: str, settings: dict[str, Any], profile: str = "fast"
) -> str:
    """Run the selected NLLB-200 profile through CTranslate2 INT8 on CPU."""
    try:
        return translate_nllb_isolated(
            text,
            model_dir=(settings.get("nllb_quality_model_dir") if profile == "quality" else settings.get("nllb_model_dir")) or None,
            cpu_threads=int(settings.get("nllb_cpu_threads", 1)),
            profile=profile,
        )
    except NLLBTranslationError as exc:
        raise TranslationError(str(exc)) from exc


def _translate_local_ai(text: str, settings: dict[str, Any], context: str = "") -> str:
    """Keep the user's general-purpose LM Studio engine as a separate option."""
    return _translate_openai_compatible(
        text,
        base_url_value=settings.get("lmstudio_base_url", "http://127.0.0.1:1234/v1"),
        model_value=settings.get("lmstudio_model", ""),
        label="LM Studio",
        context=context,
        timeout=(5, 120),
        temperature=float(settings.get("lmstudio_temperature", 0.2)),
        max_tokens=int(settings.get("lmstudio_max_tokens", 768)),
        system_prompt=str(settings.get("lmstudio_system_prompt", "")),
    )


# Backward-compatible names for code/tests that used the earlier helper.
_normalize_lmstudio_url = _normalize_openai_base_url
