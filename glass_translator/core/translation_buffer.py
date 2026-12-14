from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TranslationJob:
    text: str
    settings: dict[str, Any]
    context: str
    key: tuple[str, str]
    request_id: int = 0
    episode_id: int = 0
    generation: int = 0
    # Keep the source geometry with the job. A subtitle may disappear or a new
    # one may arrive while translation is running; the result must still be
    # rendered at the location where this particular dialogue was recognized.
    text_box: dict[str, int] | None = None
    source_region: dict[str, int] | None = None


@dataclass(frozen=True)
class TranslationDisplayItem:
    original: str
    translated: str
    mode: str
    request_id: int
    episode_id: int
    text_box: dict[str, int] | None
    source_region: dict[str, int] | None


@dataclass
class _QueuedJob:
    job: TranslationJob
    first_seen: float
    last_updated: float
    debounce_ms: int
    max_wait_ms: int


class FIFOTranslationBuffer:
    """Bounded FIFO of subtitle episodes with in-place progressive updates.

    A subtitle that is still being typed updates its existing queue slot instead of
    creating one entry per OCR fragment. Independent subtitle episodes keep their
    arrival order. If the currently translating episode grows, its revision is put
    at the head so it is completed before later, independent dialogues.
    """

    def __init__(self, max_pending: int = 128) -> None:
        self.max_pending = max(1, int(max_pending))
        self._jobs: deque[_QueuedJob] = deque()
        self._overflowed = False

    @staticmethod
    def _episode_id(job: TranslationJob) -> int:
        # episode_id=0 remains usable by small integrations that do not track episodes.
        return int(job.episode_id)

    @property
    def has_pending(self) -> bool:
        return bool(self._jobs)

    @property
    def pending_count(self) -> int:
        return len(self._jobs)

    @property
    def is_full(self) -> bool:
        return len(self._jobs) >= self.max_pending

    @property
    def overflowed(self) -> bool:
        return self._overflowed

    @property
    def job(self) -> TranslationJob | None:
        return self._jobs[0].job if self._jobs else None

    @property
    def since(self) -> float | None:
        return self._jobs[0].first_seen if self._jobs else None

    def find_episode(self, episode_id: int) -> TranslationJob | None:
        target = int(episode_id)
        for entry in self._jobs:
            if self._episode_id(entry.job) == target:
                return entry.job
        return None

    def contains_episode(self, episode_id: int) -> bool:
        return self.find_episode(episode_id) is not None

    def offer(
        self,
        job: TranslationJob,
        now: float,
        debounce_ms: int = 180,
        max_wait_ms: int = 950,
        active_episode_id: int | None = None,
    ) -> bool:
        """Add or update one episode. Return False for duplicates or a full queue."""
        episode_id = self._episode_id(job)
        for index, entry in enumerate(self._jobs):
            if self._episode_id(entry.job) != episode_id:
                continue
            if entry.job.key == job.key and entry.job.request_id == job.request_id:
                return False
            entry.job = job
            entry.last_updated = float(now)
            entry.debounce_ms = max(0, int(debounce_ms))
            entry.max_wait_ms = max(0, int(max_wait_ms))
            # Keep the current active episode's corrected final text ahead of
            # independent episodes that arrived while its previous fragment ran.
            if active_episode_id is not None and episode_id == int(active_episode_id) and index > 0:
                del self._jobs[index]
                self._jobs.appendleft(entry)
            return True

        if len(self._jobs) >= self.max_pending:
            self._overflowed = True
            return False

        entry = _QueuedJob(
            job=job,
            first_seen=float(now),
            last_updated=float(now),
            debounce_ms=max(0, int(debounce_ms)),
            max_wait_ms=max(0, int(max_wait_ms)),
        )
        if active_episode_id is not None and episode_id == int(active_episode_id):
            self._jobs.appendleft(entry)
        else:
            self._jobs.append(entry)
        return True

    def delay_ms(self, now: float) -> int:
        """Return the head item's remaining quiet-period delay, bounded by max wait."""
        if not self._jobs:
            return 0
        entry = self._jobs[0]
        elapsed_total = max(0, int((float(now) - entry.first_seen) * 1000))
        elapsed_quiet = max(0, int((float(now) - entry.last_updated) * 1000))
        quiet_remaining = max(0, entry.debounce_ms - elapsed_quiet)
        max_wait_remaining = max(0, entry.max_wait_ms - elapsed_total)
        return min(quiet_remaining, max_wait_remaining)

    def take(self) -> TranslationJob | None:
        if not self._jobs:
            return None
        return self._jobs.popleft().job

    def clear(self) -> None:
        self._jobs.clear()
        self._overflowed = False


class TranslationDisplayQueue:
    """FIFO of completed translations waiting for their on-screen dwell time.

    Translation completion and caption presentation are deliberately separate:
    a newer OCR snapshot cannot erase a completed older dialogue. Items are
    removed only when the UI starts displaying them, never when a new subtitle
    is detected.
    """

    def __init__(self, max_pending: int = 128) -> None:
        self.max_pending = max(1, int(max_pending))
        self._items: deque[TranslationDisplayItem] = deque()
        self._request_ids: set[int] = set()
        self._recent_request_ids: deque[int] = deque(maxlen=512)

    @property
    def has_pending(self) -> bool:
        return bool(self._items)

    @property
    def pending_count(self) -> int:
        return len(self._items)

    @property
    def is_full(self) -> bool:
        return len(self._items) >= self.max_pending

    def offer(self, item: TranslationDisplayItem) -> bool:
        """Append one completed result, rejecting duplicate or overflow items."""
        request_id = int(item.request_id)
        if request_id in self._request_ids or request_id in self._recent_request_ids:
            return False
        if len(self._items) >= self.max_pending:
            return False
        self._items.append(item)
        self._request_ids.add(request_id)
        if len(self._recent_request_ids) == self._recent_request_ids.maxlen:
            expired = self._recent_request_ids[0]
            self._request_ids.discard(expired)
        self._recent_request_ids.append(request_id)
        return True

    def take(self) -> TranslationDisplayItem | None:
        if not self._items:
            return None
        item = self._items.popleft()
        return item

    def clear(self) -> None:
        self._items.clear()
        self._request_ids.clear()
        self._recent_request_ids.clear()
