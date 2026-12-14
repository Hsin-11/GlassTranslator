from __future__ import annotations

"""Lightweight subtitle-arrival tracker for instant and typewriter-style captions.

This adapts the useful timing idea from LingoLay without importing its code or
its OCR/UI stack. It never rejects short text; it only adjusts when the latest
OCR snapshot is submitted to translation.
"""

import re
from collections import deque
from difflib import SequenceMatcher


class SubtitlePatternTracker:
    SENTENCE_END = (".", "!", "?", "…", "。", "！", "？")

    def __init__(self, history_size: int = 8) -> None:
        self._episodes: deque[bool] = deque(maxlen=max(3, int(history_size)))
        self._last_text = ""
        self._episode_grew = False
        self._incremental_mode = False
        self._episode_id = 1

    @property
    def episode_id(self) -> int:
        """Stable identifier for the subtitle currently being observed."""
        return self._episode_id

    @staticmethod
    def normalize(text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "")).strip().casefold()

    @classmethod
    def is_growth(cls, previous: str, current: str) -> bool:
        old = cls.normalize(previous)
        new = cls.normalize(current)
        if not old or len(new) <= len(old):
            return False
        if new.startswith(old):
            return True
        # Short initial fragments (e.g. "I" -> "I will") are common in
        # typewriter captions and should still share the same episode.
        if len(old) <= 3:
            return new.startswith(old + " ")
        old_compact = old.replace(" ", "")
        new_compact = new.replace(" ", "")
        if len(new_compact) <= len(old_compact):
            return False
        prefix = new_compact[: min(len(new_compact), len(old_compact) + max(4, len(old_compact) // 4))]
        return SequenceMatcher(None, old_compact, prefix, autojunk=False).ratio() >= 0.84

    @property
    def incremental_mode(self) -> bool:
        return self._incremental_mode

    @property
    def current_episode_grew(self) -> bool:
        return self._episode_grew

    def observe(self, text: str) -> bool:
        """Record an OCR snapshot; return whether this episode is progressive."""
        current = self.normalize(text)
        if not current:
            return self._incremental_mode or self._episode_grew
        if not self._last_text:
            self._last_text = current
            return self._incremental_mode
        if current == self._last_text:
            return self._incremental_mode or self._episode_grew
        if self.is_growth(self._last_text, current):
            self._episode_grew = True
            self._last_text = current
            return True

        self._finish_episode()
        self._episode_id += 1
        self._last_text = current
        self._episode_grew = False
        return self._incremental_mode

    def _finish_episode(self) -> None:
        if not self._last_text:
            return
        self._episodes.append(self._episode_grew)
        # Three real episodes are enough to learn the delivery style, while a
        # growing current episode immediately uses the safer incremental delay.
        if len(self._episodes) >= 3:
            self._incremental_mode = (sum(self._episodes) / len(self._episodes)) >= 0.35

    def end_episode(self) -> None:
        self._finish_episode()
        self._last_text = ""
        self._episode_grew = False
        self._episode_id += 1

    def timing_for(self, text: str) -> tuple[int, int]:
        """Return (quiet-period debounce, total max-wait) in milliseconds."""
        progressive = self._incremental_mode or self._episode_grew
        if not progressive:
            return 180, 950
        terminal = self.normalize(text).rstrip(" \"'").endswith(self.SENTENCE_END)
        return (280, 1800) if terminal else (620, 2200)

    def reset(self) -> None:
        self._episodes.clear()
        self._last_text = ""
        self._episode_grew = False
        self._incremental_mode = False
        self._episode_id += 1
