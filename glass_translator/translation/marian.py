from __future__ import annotations

"""Lightweight English-to-Persian Marian NMT engine using ONNX Runtime CPU.

The model is downloaded once to the user's GlassTranslator data directory.
After the first successful download, translation is fully offline and does not
require an inference server or a chat/LLM runtime.
"""

import hashlib
import os
import threading
from pathlib import Path
from typing import Any

import requests

try:
    from glass_translator.config import BASE_DIR
except Exception:  # pragma: no cover - permits isolated use/tests
    BASE_DIR = Path.home() / ".config" / "GlassTranslator"

MODEL_REPO = "omid1989ahmadi/marian-en-fa"
MODEL_REVISION = "86ef87e8c5757266ad9a683630468a00e7fffb52"
MODEL_SUBDIR = "onnx-int8"
MODEL_DIR = Path(BASE_DIR) / "models" / "marian-en-fa-onnx-int8"
MODEL_BASE_URL = f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{MODEL_SUBDIR}"

# SHA-256 values published by the model repository for the three ONNX graphs.
EXPECTED_SHA256 = {
    "encoder_model_quantized.onnx": "62bc743a3db5b6d0e08e8ae3ad656ad6fa27b3937edec93fd0f723d1dd2681be",
    "decoder_model_quantized.onnx": "ad147b8729fcd3bcc144d4c2bea7f73bb71ac406eedc593a978aa40fa9e05fd8",
    "decoder_with_past_model_quantized.onnx": "c6737d83d924b6e808d0129976666e891a4ae6ccbd8473c59a592de404054363",
}

REQUIRED_FILES = (
    "encoder_model_quantized.onnx",
    "decoder_model_quantized.onnx",
    "decoder_with_past_model_quantized.onnx",
    "tokenizer_source.json",
    "tokenizer_target.json",
)
DOWNLOAD_LOCK = threading.Lock()
_ENGINE_LOCK = threading.Lock()
_ENGINE_CACHE: dict[str, "MarianOnnxEngine"] = {}


class MarianModelError(RuntimeError):
    """An actionable offline model setup or inference error."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_file(name: str, folder: Path, session: requests.Session | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / name
    expected_hash = EXPECTED_SHA256.get(name)
    if destination.is_file() and destination.stat().st_size > 0:
        if not expected_hash or _sha256(destination) == expected_hash:
            return destination
        destination.unlink(missing_ok=True)

    url = f"{MODEL_BASE_URL}/{name}"
    temporary = destination.with_suffix(destination.suffix + ".download")
    client = session or requests.Session()
    try:
        with client.get(url, stream=True, timeout=(20, 300), allow_redirects=True) as response:
            response.raise_for_status()
            with temporary.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        handle.write(chunk)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise MarianModelError(f"فایل مدل {name} خالی دریافت شد.")
        if expected_hash:
            actual_hash = _sha256(temporary)
            if actual_hash != expected_hash:
                raise MarianModelError(
                    f"اعتبارسنجی فایل {name} ناموفق بود. فایل ناقص یا تغییرکرده دریافت شده است؛ دوباره تلاش کن."
                )
        os.replace(temporary, destination)
        return destination
    except MarianModelError:
        temporary.unlink(missing_ok=True)
        raise
    except requests.RequestException as exc:
        temporary.unlink(missing_ok=True)
        raise MarianModelError(
            "دانلود مدل آفلاین انجام نشد. برای دریافت اولیه اینترنت لازم است. "
            "اتصال به Hugging Face را بررسی کن یا فایل‌های مدل را دستی در پوشه مدل قرار بده. "
            f"فایل ناموفق: {name}. جزئیات: {exc}"
        ) from exc
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise MarianModelError(f"ذخیره فایل مدل {name} ناموفق بود: {exc}") from exc


def ensure_model_files(model_dir: str | Path | None = None) -> Path:
    """Return a complete model folder, downloading missing files once."""
    folder = Path(model_dir) if model_dir is not None else MODEL_DIR
    with DOWNLOAD_LOCK:
        with requests.Session() as session:
            for name in REQUIRED_FILES:
                _download_file(name, folder, session)
    return folder


def _np_dtype_for_input(input_meta: Any):
    import numpy as np

    ort_type = getattr(input_meta, "type", "")
    if "int64" in ort_type:
        return np.int64
    if "int32" in ort_type:
        return np.int32
    if "bool" in ort_type:
        return np.bool_
    return np.float32


def _pick_output(session: Any, values: list[Any], needle: str, fallback_index: int = 0) -> Any:
    outputs = session.get_outputs()
    for index, meta in enumerate(outputs):
        if needle.casefold() in meta.name.casefold():
            return values[index]
    return values[fallback_index]


def _cache_tensor_key(name: str) -> str | None:
    """Normalize ONNX cache input/output prefixes to a shared tensor identity."""
    normalized = str(name or "").casefold().replace("/", ".")
    for marker in ("past_key_values.", "present_key_values.", "present.", "past."):
        position = normalized.find(marker)
        if position >= 0:
            return normalized[position + len(marker):]
    return None


def _past_output_name(input_name: str) -> str:
    """Legacy helper kept for tests/tools that display the expected ONNX output name."""
    normalized = str(input_name)
    return normalized.replace("past_key_values", "present", 1)


def decoder_token_limit(source_token_count: int, requested: int | None = None) -> int:
    """Bound decoder work for short subtitles; never allow runaway generation."""
    if requested is not None:
        return max(10, min(int(requested), 32))
    source_count = max(1, int(source_token_count))
    return min(28, max(12, int(source_count * 1.35) + 5))


class MarianOnnxEngine:
    def __init__(self, model_dir: str | Path, cpu_threads: int = 1) -> None:
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            missing = getattr(exc, "name", "onnxruntime/tokenizers")
            raise MarianModelError(
                f"وابستگی موتور آفلاین نصب نیست ({missing}). فایل setup_windows.bat را دوباره اجرا کن."
            ) from exc

        self.np = np
        self.folder = ensure_model_files(model_dir)
        self.cpu_threads = 1  # fixed single-thread CPU profile to minimize game interference

        options = ort.SessionOptions()
        options.intra_op_num_threads = self.cpu_threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.enable_mem_pattern = True
        options.log_severity_level = 3
        # Avoid busy-spinning worker threads between short decoder steps.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.add_session_config_entry("session.inter_op.allow_spinning", "0")

        try:
            providers = ["CPUExecutionProvider"]
            self.encoder = ort.InferenceSession(
                str(self.folder / "encoder_model_quantized.onnx"),
                sess_options=options,
                providers=providers,
            )
            self.decoder = ort.InferenceSession(
                str(self.folder / "decoder_model_quantized.onnx"),
                sess_options=options,
                providers=providers,
            )
            self.decoder_with_past = ort.InferenceSession(
                str(self.folder / "decoder_with_past_model_quantized.onnx"),
                sess_options=options,
                providers=providers,
            )
            self.source_tokenizer = Tokenizer.from_file(str(self.folder / "tokenizer_source.json"))
            self.target_tokenizer = Tokenizer.from_file(str(self.folder / "tokenizer_target.json"))
        except Exception as exc:
            raise MarianModelError(
                "بارگذاری مدل Marian ONNX ناموفق بود. فایل‌های مدل را حذف کن تا دوباره دریافت شوند. "
                f"جزئیات: {exc}"
            ) from exc

        self._translate_lock = threading.Lock()
        self.encoder_inputs = {item.name: item for item in self.encoder.get_inputs()}
        self.first_decoder_inputs = {item.name: item for item in self.decoder.get_inputs()}
        self.past_decoder_inputs = {item.name: item for item in self.decoder_with_past.get_inputs()}
        self.cache_input_names = [
            name for name in self.past_decoder_inputs if _cache_tensor_key(name) is not None
        ]
        self.decoder_cache_output_keys = {
            key for item in self.decoder.get_outputs()
            if (key := _cache_tensor_key(item.name)) is not None
        }
        self.cache_missing_outputs = [
            name for name in self.cache_input_names
            if _cache_tensor_key(name) not in self.decoder_cache_output_keys
        ]
        self.cache_enabled = bool(self.cache_input_names)
        self._last_cache_error = ""

    def _encoder_feed(self, input_ids: Any, attention_mask: Any) -> dict[str, Any]:
        feed: dict[str, Any] = {}
        for name, meta in self.encoder_inputs.items():
            key = name.casefold()
            if "input_ids" in key:
                value = input_ids
            elif "attention_mask" in key:
                value = attention_mask
            else:
                raise MarianModelError(f"ورودی ناشناخته در مدل Encoder: {name}")
            feed[name] = value.astype(_np_dtype_for_input(meta), copy=False)
        return feed

    def _first_decoder_feed(self, decoder_ids: Any, hidden: Any, attention_mask: Any) -> dict[str, Any]:
        feed: dict[str, Any] = {}
        for name, meta in self.first_decoder_inputs.items():
            key = name.casefold()
            if "input_ids" in key:
                value = decoder_ids
            elif "encoder_hidden_states" in key:
                value = hidden
            elif "decoder_attention_mask" in key:
                value = self.np.ones((1, int(decoder_ids.shape[1])), dtype=self.np.int64)
            elif "encoder_attention_mask" in key or "attention_mask" in key:
                value = attention_mask
            else:
                raise MarianModelError(f"ورودی ناشناخته در مدل Decoder: {name}")
            feed[name] = value.astype(_np_dtype_for_input(meta), copy=False)
        return feed

    @staticmethod
    def _cache_sequence_length(cache_values: dict[str, Any], fallback: int = 0) -> int:
        for name, value in cache_values.items():
            if "decoder.key" in name and getattr(value, "ndim", 0) >= 3:
                try:
                    return int(value.shape[-2])
                except (TypeError, ValueError, IndexError):
                    break
        return max(0, int(fallback))

    def _cached_decoder_feed(
        self,
        token_id: int,
        attention_mask: Any,
        cache_values: dict[str, Any],
        hidden: Any = None,
        generated_count: int = 0,
    ) -> dict[str, Any] | None:
        feed: dict[str, Any] = {}
        token_ids = self.np.asarray([[token_id]], dtype=self.np.int64)
        past_length = self._cache_sequence_length(cache_values, generated_count)
        for name, meta in self.past_decoder_inputs.items():
            key = name.casefold()
            if "input_ids" in key:
                value = token_ids
            elif "decoder_attention_mask" in key:
                value = self.np.ones((1, past_length + 1), dtype=self.np.int64)
            elif "encoder_hidden_states" in key:
                if hidden is None:
                    self._last_cache_error = f"ورودی {name} به hidden states رمزگذار نیاز دارد."
                    return None
                value = hidden
            elif "encoder_attention_mask" in key or key.endswith("attention_mask"):
                value = attention_mask
            elif "cache_position" in key or "position_ids" in key:
                shape = getattr(meta, "shape", None)
                target_shape = tuple(1 if not isinstance(dim, int) or dim < 1 else dim for dim in shape) if shape else (1, 1)
                value = self.np.full(target_shape, past_length, dtype=self.np.int64)
            elif "use_cache_branch" in key:
                shape = getattr(meta, "shape", None)
                target_shape = tuple(1 if not isinstance(dim, int) or dim < 1 else dim for dim in shape) if shape else ()
                value = self.np.ones(target_shape, dtype=self.np.bool_)
            elif _cache_tensor_key(name) is not None:
                cache_key = _cache_tensor_key(name)
                if cache_key not in cache_values:
                    self._last_cache_error = (
                        f"تانسور KV موردنیاز {name} در خروجی Decoder اولیه پیدا نشد. "
                        f"تانسورهای موجود: {', '.join(sorted(cache_values)) or 'هیچ‌کدام'}"
                    )
                    return None
                value = cache_values[cache_key]
            else:
                self._last_cache_error = (
                    f"ورودی ONNX پشتیبانی‌نشده در DecoderWithPast: {name}. "
                    f"ورودی‌های مدل: {', '.join(self.past_decoder_inputs)}"
                )
                return None
            feed[name] = value.astype(_np_dtype_for_input(meta), copy=False)
        return feed

    def _cache_from_outputs(
        self,
        session: Any,
        values: list[Any],
        previous: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Some Marian exports return decoder self-attention KV every step but
        # omit the unchanged encoder cross-attention KV after the first step.
        # Preserve those tensors instead of replacing the whole cache dictionary.
        cache = dict(previous or {})
        for index, meta in enumerate(session.get_outputs()):
            key = _cache_tensor_key(meta.name)
            if key is not None:
                cache[key] = values[index]
        return cache

    def _greedy_cached(self, hidden: Any, attention_mask: Any, start_id: int, eos_id: int, max_tokens: int) -> list[int] | None:
        decoder_ids = self.np.asarray([[start_id]], dtype=self.np.int64)
        first_values = self.decoder.run(
            None, self._first_decoder_feed(decoder_ids, hidden, attention_mask)
        )
        logits = _pick_output(self.decoder, first_values, "logits")
        cache_values = self._cache_from_outputs(self.decoder, first_values)
        next_id = int(self.np.argmax(logits[0, -1, :]))
        generated: list[int] = []
        if next_id == eos_id:
            return generated
        generated.append(next_id)

        for _ in range(max_tokens - 1):
            feed = self._cached_decoder_feed(
                next_id, attention_mask, cache_values, hidden=hidden, generated_count=len(generated)
            )
            if feed is None:
                return None
            values = self.decoder_with_past.run(None, feed)
            logits = _pick_output(self.decoder_with_past, values, "logits")
            cache_values = self._cache_from_outputs(
                self.decoder_with_past, values, previous=cache_values
            )
            next_id = int(self.np.argmax(logits[0, -1, :]))
            if next_id == eos_id:
                break
            generated.append(next_id)
        return generated

    def translate(self, text: str, max_new_tokens: int | None = None) -> str:
        text = str(text or "").strip()
        if not text:
            raise MarianModelError("متن ورودی خالی است.")
        with self._translate_lock:
            # Refuse to run the expensive full-prefix decoder when the supplied
            # ONNX graph pair has no complete KV-cache mapping.
            if not self.cache_input_names:
                raise MarianModelError(
                    "مدل ONNX فاقد ورودی‌های KV-cache است؛ اجرای Decoder بدون cache برای مترجم زنده مناسب نیست."
                )
            if self.cache_missing_outputs:
                raise MarianModelError(
                    "فایل‌های ONNX از یک رابط KV-cache مشترک استفاده نمی‌کنند. "
                    "از اجرای مدل جلوگیری شد تا CPU در مسیر Decoder کند درگیر نشود. "
                    f"ورودی‌های بدون خروجی متناظر: {', '.join(self.cache_missing_outputs)}"
                )
            encoded = self.source_tokenizer.encode(text)
            source_ids = list(encoded.ids[:127])
            if not source_ids:
                raise MarianModelError("متن انگلیسی به توکن قابل ترجمه تبدیل نشد.")
            # This model export's fast tokenizer does not append EOS by itself.
            if source_ids[-1] != 2:
                source_ids.append(2)
            input_ids = self.np.asarray([source_ids], dtype=self.np.int64)
            attention_mask = self.np.ones_like(input_ids, dtype=self.np.int64)
            hidden = _pick_output(
                self.encoder,
                self.encoder.run(None, self._encoder_feed(input_ids, attention_mask)),
                "last_hidden_state",
            )
            # Subtitle output is usually short. A source-length-based cap avoids
            # wasting CPU on excessively long decoder loops while leaving room for Persian expansion.
            output_limit = decoder_token_limit(len(source_ids), max_new_tokens)
            generated = self._greedy_cached(
                hidden, attention_mask, start_id=0, eos_id=2, max_tokens=output_limit
            )
            if generated is None:
                # Do not fall back to repeated full-prefix decoding: without KV cache
                # that path can consume substantial CPU during subtitle translation.
                detail = self._last_cache_error or "نگاشت تانسورهای KV ناموفق بود."
                raise MarianModelError(
                    "رابط KV-cache بین دو گراف ONNX با هم سازگار نیست. "
                    "فایل‌ها الزاماً خراب نیستند و حذف/دانلود مجدد معمولاً این خطا را رفع نمی‌کند. "
                    f"جزئیات فنی: {detail}"
                )
            result = self.target_tokenizer.decode(generated, skip_special_tokens=True).strip()
            if not result:
                raise MarianModelError("مدل Marian ترجمه خالی برگرداند؛ ورودی را کوتاه‌تر یا واضح‌تر کن.")
            return result


def translate_en_to_fa(
    text: str,
    *,
    model_dir: str | Path | None = None,
    cpu_threads: int = 1,
) -> str:
    """Translate with one lazily loaded, reusable Marian ONNX engine."""
    folder = Path(model_dir) if model_dir is not None else MODEL_DIR
    # Keep only one loaded engine per model directory. The previous cache key
    # included the thread count and could retain duplicate three-session models
    # after the user changed CPU settings.
    thread_count = 1
    cache_key = str(folder.resolve())
    with _ENGINE_LOCK:
        engine = _ENGINE_CACHE.get(cache_key)
        if engine is None:
            engine = MarianOnnxEngine(folder, thread_count)
            _ENGINE_CACHE[cache_key] = engine
    try:
        return engine.translate(text)
    except MarianModelError:
        raise
    except Exception as exc:
        raise MarianModelError(f"خطا هنگام اجرای ترجمه آفلاین Marian: {exc}") from exc


def reset_engine_cache_for_tests() -> None:
    with _ENGINE_LOCK:
        _ENGINE_CACHE.clear()
