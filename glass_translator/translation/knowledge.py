from __future__ import annotations

"""Bounded translation knowledge primitives.

Exact cache entries are engine/context scoped. Translation-memory entries are
separate and are only usable after explicit approval by the caller.
"""

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import math
import json
import re
import threading
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any


def normalize_source(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_DIGIT_RUNS = re.compile(r"\d+")

# Near-duplicate OCR matching is deliberately conservative: a wrong reuse is
# worse than a repeated translation, so short lines and number changes never match.
SIMILAR_MIN_COMPACT_CHARS = 12
SIMILAR_THRESHOLD = 0.93


def canonical_source(text: str) -> str:
    """Normalize OCR noise that does not change meaning (punctuation, quotes, spacing)."""
    return " ".join(_PUNCTUATION.sub(" ", normalize_source(text)).split())


def context_fingerprint(context: str) -> str:
    value = str(context or "").strip()
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:20] if value else ""


def _safe_priority(value: Any) -> int:
    try:
        return max(-100, min(100, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _enabled(value: Any) -> bool:
    if isinstance(value, float) and not math.isfinite(value):
        return False
    if isinstance(value, str):
        token = value.strip().casefold()
        if token in {"false", "0", "no", "off", "disabled", ""}:
            return False
        if token in {"true", "1", "yes", "on", "enabled"}:
            return True
    return bool(value)


def glossary_fingerprint(glossary: Any) -> str:
    """Stable, normalized fingerprint shared by cache and request invalidation."""
    rules = TranslationKnowledgeLayer.glossary_rules(glossary)
    payload = json.dumps(rules, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def engine_fingerprint(settings: dict[str, Any]) -> str:
    """Return a non-secret engine identity suitable for cache partitioning."""
    mode = str(settings.get("mode", "local")).strip().lower()
    data: dict[str, Any] = {"mode": mode, "source": "en", "target": "fa"}
    if mode == "free_online":
        data.update(endpoint=str(settings.get("free_online_endpoint", "")).strip().rstrip("/"),
                    engine=str(settings.get("free_online_engine", "google")).strip().lower())
    elif mode == "google":
        key = str(settings.get("google_api_key", "")).strip()
        data.update(provider="google-cloud-nmt-v2", credential=hashlib.sha256(key.encode()).hexdigest()[:16])
    elif mode == "offline":
        data["model"] = "marian-en-fa-onnx-int8-v1"
    elif mode in {"offline_nllb", "offline_nllb_quality"}:
        try:
            threads = int(settings.get("nllb_cpu_threads", 1))
        except (TypeError, ValueError, OverflowError):
            threads = 1
        data.update(model="nllb-200-1.3b" if mode == "offline_nllb_quality" else "nllb-200-600m",
                    threads=max(1, min(4, threads)))
    else:
        data.update(endpoint=str(settings.get("lmstudio_base_url", "")).strip().rstrip("/"),
                    model=str(settings.get("lmstudio_model", "")).strip())
    data["glossary"] = glossary_fingerprint(settings.get("glossary", {}))
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True)
class MemoryEntry:
    source: str
    target: str
    source_language: str = "en"
    target_language: str = "fa"
    context: str = ""
    approved: bool = False
    provenance: str = "user_correction"


class TranslationKnowledgeLayer:
    """Thread-safe exact cache plus separately governed translation memory."""

    def __init__(self, cache_limit: int = 500, memory_limit: int = 2000,
                 storage_path: str | Path | None = None) -> None:
        self.cache_limit = max(1, int(cache_limit))
        self.memory_limit = max(1, int(memory_limit))
        self._cache: OrderedDict[tuple[str, str, str], str] = OrderedDict()
        # Canonical form of each cached source, kept in step with _cache so a
        # near-duplicate lookup never recomputes it for every entry.
        self._canonical: dict[tuple[str, str, str], str] = {}
        self._memory: OrderedDict[tuple[str, str, str, str], MemoryEntry] = OrderedDict()
        self._lock = threading.RLock()
        self.storage_path = Path(storage_path) if storage_path else None
        if self.storage_path is not None:
            try:
                self.storage_path.parent.mkdir(parents=True, exist_ok=True)
                with self._connection() as connection:
                    connection.execute("""CREATE TABLE IF NOT EXISTS translation_memory (
                        source_language TEXT NOT NULL, target_language TEXT NOT NULL,
                        source_normalized TEXT NOT NULL, source_text TEXT NOT NULL,
                        target_text TEXT NOT NULL, context_hash TEXT NOT NULL DEFAULT '',
                        approved INTEGER NOT NULL, provenance TEXT NOT NULL,
                        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY(source_language, target_language, source_normalized, context_hash)
                    )""")
            except (OSError, sqlite3.Error):
                # Translation must remain available if the optional memory DB
                # cannot be created (read-only profile, damaged file, etc.).
                self.storage_path = None

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.storage_path, timeout=2.0)
        try:
            connection.execute("PRAGMA busy_timeout=2000")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def cache_get(self, settings: dict[str, Any], source: str, context: str = "") -> str | None:
        mode = str(settings.get("mode", "local")).strip().lower()
        # Context affects the prompt only for the local OpenAI-compatible engine.
        context_key = context_fingerprint(context) if mode not in {
            "free_online", "google", "offline", "offline_nllb", "offline_nllb_quality"
        } else ""
        key = (engine_fingerprint(settings), context_key, normalize_source(source))
        with self._lock:
            value = self._cache.get(key)
            if value is not None:
                self._cache.move_to_end(key)
            return value

    def cache_put(self, settings: dict[str, Any], source: str, target: str, context: str = "") -> None:
        source, target = str(source or "").strip(), str(target or "").strip()
        if not source or not target:
            return
        mode = str(settings.get("mode", "local")).strip().lower()
        context_key = context_fingerprint(context) if mode not in {
            "free_online", "google", "offline", "offline_nllb", "offline_nllb_quality"
        } else ""
        key = (engine_fingerprint(settings), context_key, normalize_source(source))
        with self._lock:
            self._cache[key] = target
            self._canonical[key] = canonical_source(source)
            self._cache.move_to_end(key)
            while len(self._cache) > self.cache_limit:
                evicted, _value = self._cache.popitem(last=False)
                self._canonical.pop(evicted, None)

    def cache_get_similar(self, settings: dict[str, Any], source: str, context: str = "",
                          threshold: float = SIMILAR_THRESHOLD) -> str | None:
        """Reuse a translation of an almost identical subtitle (OCR noise only).

        Only entries of the same engine/context partition are considered, so the
        result is always what this engine already produced for this subtitle.
        """
        canonical = canonical_source(source)
        compact = canonical.replace(" ", "")
        if len(compact) < SIMILAR_MIN_COMPACT_CHARS:
            return None
        mode = str(settings.get("mode", "local")).strip().lower()
        context_key = context_fingerprint(context) if mode not in {
            "free_online", "google", "offline", "offline_nllb", "offline_nllb_quality"
        } else ""
        engine_key = engine_fingerprint(settings)
        digits = _DIGIT_RUNS.findall(canonical)
        max_gap = max(2, int(len(canonical) * 0.08))
        best_key = None
        best_ratio = 0.0
        with self._lock:
            for key in reversed(self._cache):  # newest first: recent subtitles repeat most
                if key[0] != engine_key or key[1] != context_key:
                    continue
                other = self._canonical.get(key, "")
                if not other or abs(len(other) - len(canonical)) > max_gap:
                    continue
                if other == canonical:
                    best_key, best_ratio = key, 1.0
                    break
                if _DIGIT_RUNS.findall(other) != digits:
                    continue
                matcher = SequenceMatcher(None, canonical, other, autojunk=False)
                if matcher.real_quick_ratio() < threshold or matcher.quick_ratio() < threshold:
                    continue
                ratio = matcher.ratio()
                if ratio >= threshold and ratio > best_ratio:
                    best_key, best_ratio = key, ratio
            if best_key is None:
                return None
            self._cache.move_to_end(best_key)
            return self._cache[best_key]

    def invalidate_source(self, source: str) -> None:
        normalized = normalize_source(source)
        with self._lock:
            for key in list(self._cache):
                if key[2] == normalized:
                    self._cache.pop(key, None)
                    self._canonical.pop(key, None)

    def remember(self, entry: MemoryEntry) -> bool:
        """Store only approved, non-empty corrections; never auto-learn model output."""
        if not entry.approved or not entry.source.strip() or not entry.target.strip():
            return False
        key = (entry.source_language, entry.target_language,
               normalize_source(entry.source), context_fingerprint(entry.context))
        with self._lock:
            self._memory[key] = entry
            self._memory.move_to_end(key)
            while len(self._memory) > self.memory_limit:
                self._memory.popitem(last=False)
            if self.storage_path is not None:
                try:
                    with self._connection() as connection:
                        connection.execute("""INSERT INTO translation_memory
                        (source_language, target_language, source_normalized, source_text,
                         target_text, context_hash, approved, provenance)
                        VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                        ON CONFLICT(source_language, target_language, source_normalized, context_hash)
                        DO UPDATE SET source_text=excluded.source_text, target_text=excluded.target_text,
                                      approved=1, provenance=excluded.provenance,
                                      updated_at=CURRENT_TIMESTAMP""",
                            (entry.source_language, entry.target_language, normalize_source(entry.source),
                             entry.source, entry.target, context_fingerprint(entry.context), entry.provenance))
                except (OSError, sqlite3.Error):
                    self.storage_path = None
        return True

    def recall(self, source: str, *, source_language: str = "en", target_language: str = "fa",
               context: str = "") -> MemoryEntry | None:
        normalized = normalize_source(source)
        context_key = context_fingerprint(context)
        keys = [(source_language, target_language, normalized, context_key)]
        if context_key:
            keys.append((source_language, target_language, normalized, ""))
        with self._lock:
            for key in keys:
                entry = self._memory.get(key)
                if entry is not None:
                    return entry
            if self.storage_path is not None:
                try:
                    with self._connection() as connection:
                        for key in keys:
                            row = connection.execute("""SELECT source_text, target_text, context_hash, provenance
                                FROM translation_memory WHERE source_language=? AND target_language=?
                                AND source_normalized=? AND context_hash=? AND approved=1""", key).fetchone()
                            if row:
                                entry = MemoryEntry(row[0], row[1], source_language, target_language,
                                                    context if row[2] else "", True, row[3])
                                self._memory[key] = entry
                                return entry
                except (OSError, sqlite3.Error):
                    self.storage_path = None
        return None

    @staticmethod
    def glossary_rules(glossary: Any) -> list[tuple[str, str, bool, int]]:
        """Return safe, enabled terms with case policy and priority, longest phrase first."""
        entries: list[tuple[str, str, bool, int]] = []

        def add(source: Any, target: Any, case_sensitive: Any = False, priority: Any = 0) -> None:
            source_text = str(source or "").strip()[:200]
            target_text = str(target or "").strip()[:2000]
            if source_text and target_text:
                entries.append((source_text, target_text, _enabled(case_sensitive), _safe_priority(priority)))

        if isinstance(glossary, dict):
            source_items = glossary.items()
            for index, (source, target) in enumerate(source_items):
                if index >= 5000:
                    break
                if isinstance(target, str):
                    add(source, target)
                elif isinstance(target, dict) and _enabled(target.get("enabled", True)):
                    add(source, target.get("target", ""), target.get("case_sensitive", False),
                        target.get("priority", 0))
        elif isinstance(glossary, list):
            for index, item in enumerate(glossary):
                if index >= 5000:
                    break
                if isinstance(item, dict) and _enabled(item.get("enabled", True)):
                    add(item.get("source", ""), item.get("target", ""),
                        item.get("case_sensitive", False), item.get("priority", 0))
        return sorted(entries, key=lambda row: (-row[3], -len(row[0]), row[0].casefold()))

    @classmethod
    def glossary_entries(cls, glossary: Any) -> list[tuple[str, str]]:
        return [(source, target) for source, target, _case_sensitive, _priority
                in cls.glossary_rules(glossary)]

    @classmethod
    def apply_glossary(cls, text: str, glossary: Any) -> str:
        """Apply enabled terms to translated output using conservative word boundaries."""
        result = str(text or "")
        for source, target, case_sensitive, _priority in cls.glossary_rules(glossary):
            flags = 0 if case_sensitive else re.IGNORECASE
            pattern = re.compile(r"(?<!\w)" + re.escape(source) + r"(?!\w)", flags)
            result = pattern.sub(lambda _match, replacement=target: replacement, result)
        return result
