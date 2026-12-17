from __future__ import annotations

"""Optional NLLB-200 Fast/Quality English→Persian engines using CTranslate2 INT8."""

import gc
import re
import threading
from pathlib import Path

from glass_translator.translation.nllb_model import (
    MODEL_DIR,
    NLLBModelError,
    get_model_dir,
    get_model_spec,
    model_is_installed,
)


class NLLBTranslationError(NLLBModelError):
    pass


_ENGINE_LOCK = threading.RLock()
_ENGINE = None
_ENGINE_KEY: tuple[str, int, str] | None = None
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+(?=\S)|(?<=[。！？])")
_PERSIAN_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"})


class NLLBEngine:
    def __init__(
        self,
        model_dir: str | Path,
        cpu_threads: int = 1,
        profile: str = "fast",
    ) -> None:
        try:
            import ctranslate2
        except Exception as exc:
            missing = getattr(exc, "name", None)
            detail = str(exc).strip() or repr(exc)
            raise NLLBTranslationError(
                "[NLLB_CT2_IMPORT] بارگذاری کتابخانه CTranslate2 ناموفق بود "
                f"({missing + ': ' if missing else ''}{type(exc).__name__}: {detail}). "
                "این خطا مربوط به Import کتابخانه یا DLLهای Native است؛ هنوز فایل مدل بررسی نشده است."
            ) from exc

        try:
            from tokenizers import Tokenizer
        except Exception as exc:
            missing = getattr(exc, "name", None)
            detail = str(exc).strip() or repr(exc)
            raise NLLBTranslationError(
                "[NLLB_TOKENIZERS_IMPORT] بارگذاری کتابخانه Tokenizers ناموفق بود "
                f"({missing + ': ' if missing else ''}{type(exc).__name__}: {detail})."
            ) from exc

        self.profile = str(profile or "fast").strip().lower()
        try:
            self.model_spec = get_model_spec(self.profile)
        except NLLBModelError as exc:
            raise NLLBTranslationError(str(exc)) from exc

        folder = Path(model_dir)
        if not model_is_installed(folder, profile=self.profile):
            tier = "Quality 1.3B" if self.profile == "quality" else "Fast 600M"
            size = "حدود ۱٫۴ گیگابایت" if self.profile == "quality" else "حدود ۶۳۰ مگابایت"
            raise NLLBTranslationError(
                f"مدل آفلاین NLLB {tier} هنوز نصب نشده است. در تنظیمات ← ترجمه، "
                f"«دریافت NLLB {tier}» را اجرا کن. دانلود اولیه {size} است؛ "
                "پس از آن ترجمه بدون اینترنت انجام می‌شود."
            )
        if not (folder / "model.bin").is_file() or not (folder / "tokenizer.json").is_file():
            raise NLLBTranslationError("فایل‌های اصلی مدل NLLB ناقص‌اند؛ مدل را از تنظیمات دوباره دریافت کن.")

        self.folder = folder
        self.cpu_threads = max(1, min(4, int(cpu_threads)))
        tokenizer_path = folder / "tokenizer.json"

        # Keep Tokenizer and CTranslate2 initialization separate. The previous
        # shared try/except made a tokenizer parse error indistinguishable from a
        # model-format, native-DLL, or memory failure in Translator construction.
        try:
            self.tokenizer = Tokenizer.from_file(str(tokenizer_path))
        except Exception as exc:
            raise NLLBTranslationError(
                "[NLLB_TOKENIZER_LOAD] بارگذاری فایل Tokenizer ناموفق بود "
                f"({type(exc).__name__}: {exc}). مسیر: {tokenizer_path}"
            ) from exc

        try:
            self.translator = ctranslate2.Translator(
                str(folder),
                device="cpu",
                compute_type="int8",
                inter_threads=1,
                intra_threads=self.cpu_threads,
            )
        except Exception as exc:
            detail = str(exc).strip() or repr(exc)
            memory_hint = ""
            if any(term in detail.lower() for term in ("memory", "bad_alloc", "allocate", "out of memory")):
                memory_hint = " احتمال کمبود حافظه RAM یا حافظه مجازی وجود دارد."
            raise NLLBTranslationError(
                "[NLLB_CT2_MODEL_LOAD] بارگذاری وزن‌ها و ساخت Translator در CTranslate2 ناموفق بود "
                f"({type(exc).__name__}: {detail}). پروفایل: {self.profile}؛ مسیر مدل: {folder}."
                f"{memory_hint}"
            ) from exc
        self._lock = threading.Lock()

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        text = re.sub(r"\[[^\]]+\]\s*", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        parts = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part and part.strip()]
        return parts or ([text] if text else [])

    def _tokenize(self, text: str) -> list[str]:
        pieces = self.tokenizer.encode(text, add_special_tokens=False).tokens
        return ["eng_Latn", *pieces, "</s>"]

    def _detokenize(self, tokens: list[str]) -> str:
        token_ids = [self.tokenizer.token_to_id(token) for token in tokens]
        token_ids = [token_id for token_id in token_ids if token_id is not None]
        text = self.tokenizer.decode(token_ids, skip_special_tokens=True)
        text = re.sub(r"\s+", " ", text).strip()
        return text.translate(_PERSIAN_LETTERS)

    def _translate_sentences(self, sentences: list[str]) -> list[str]:
        if not sentences:
            return []
        source = [self._tokenize(sentence) for sentence in sentences]
        results = self.translator.translate_batch(
            source,
            target_prefix=[["pes_Arab"] for _ in source],
            beam_size=self.model_spec.beam_size,
            length_penalty=1.2,
            max_decoding_length=self.model_spec.max_decoding_length,
            max_input_length=120,
            replace_unknowns=True,
        )
        translated: list[str] = []
        for sentence, result in zip(sentences, results):
            tokens = list(result.hypotheses[0]) if result.hypotheses else []
            if tokens and tokens[0] == "pes_Arab":
                tokens = tokens[1:]
            output = self._detokenize(tokens)
            if output.startswith(("- ", "– ", "— ")) and not sentence.startswith(("-", "–", "—")):
                output = output[2:].strip()
            translated.append(output)
        return translated

    def translate(self, text: str) -> str:
        clean = self._clean(text)
        if not clean:
            raise NLLBTranslationError("متن ورودی ترجمه خالی است.")
        if len(clean) > 600:
            clean = clean[:600].rsplit(" ", 1)[0]
        sentences = self._split_sentences(clean)
        with self._lock:
            try:
                outputs = self._translate_sentences(sentences)
            except Exception as exc:
                raise NLLBTranslationError(
                    "[NLLB_INFERENCE] اجرای ترجمه با مدل بارگذاری‌شده ناموفق بود "
                    f"({type(exc).__name__}: {exc}). پروفایل: {self.profile}؛ مسیر مدل: {self.folder}"
                ) from exc
        result = " ".join(part for part in outputs if part).strip()
        if not result:
            raise NLLBTranslationError("NLLB ترجمه خالی برگرداند؛ دوباره تلاش کن.")
        return result.translate(_PERSIAN_LETTERS)


def translate_en_to_fa(
    text: str,
    model_dir: str | Path | None = None,
    cpu_threads: int = 1,
    profile: str = "fast",
) -> str:
    global _ENGINE, _ENGINE_KEY
    selected_profile = str(profile or "fast").strip().lower()
    folder = Path(model_dir) if model_dir is not None else get_model_dir(selected_profile)
    threads = max(1, min(4, int(cpu_threads)))
    key = (str(folder.resolve()), threads, selected_profile)
    with _ENGINE_LOCK:
        if _ENGINE is None or _ENGINE_KEY != key:
            _ENGINE = NLLBEngine(folder, threads, profile=selected_profile)
            _ENGINE_KEY = key
        engine = _ENGINE
    return engine.translate(text)


def unload_nllb_engine() -> None:
    """Release the large model from RAM; does not delete downloaded model files."""
    global _ENGINE, _ENGINE_KEY
    with _ENGINE_LOCK:
        _ENGINE = None
        _ENGINE_KEY = None
    gc.collect()


def reset_engine_cache_for_tests() -> None:
    """Clear the singleton so tests do not retain native CTranslate2 instances."""
    unload_nllb_engine()
