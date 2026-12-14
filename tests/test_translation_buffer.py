from __future__ import annotations

import unittest

from glass_translator.core.translation_buffer import (
    FIFOTranslationBuffer,
    TranslationDisplayItem,
    TranslationDisplayQueue,
    TranslationJob,
)


def job(text: str, key: str, episode: int, request_id: int = 0) -> TranslationJob:
    return TranslationJob(
        text, {"mode": "local"}, "", ("profile", key), request_id, episode_id=episode, generation=1
    )


class FIFOTranslationBufferTests(unittest.TestCase):
    def test_independent_dialogues_are_kept_in_arrival_order(self):
        buffer = FIFOTranslationBuffer()
        buffer.offer(job("First", "1", 1), 10.0)
        buffer.offer(job("Second", "2", 2), 10.2)
        buffer.offer(job("Third", "3", 3), 10.4)

        self.assertEqual(buffer.pending_count, 3)
        self.assertEqual([buffer.take().text for _ in range(3)], ["First", "Second", "Third"])
        self.assertFalse(buffer.has_pending)

    def test_progressive_update_replaces_same_episode_without_extra_slot(self):
        buffer = FIFOTranslationBuffer()
        buffer.offer(job("Hello", "1", 1, 1), 10.0, debounce_ms=500, max_wait_ms=2000)
        buffer.offer(job("Hello there", "2", 1, 2), 10.5, debounce_ms=500, max_wait_ms=2000)
        buffer.offer(job("Goodbye", "3", 2, 3), 11.0)

        self.assertEqual(buffer.pending_count, 2)
        self.assertEqual(buffer.take().text, "Hello there")
        self.assertEqual(buffer.take().text, "Goodbye")

    def test_active_episode_revision_is_prioritized_before_later_dialogues(self):
        buffer = FIFOTranslationBuffer()
        buffer.offer(job("Second dialogue", "2", 2, 2), 10.0)
        buffer.offer(job("First dialogue revised", "1r", 1, 3), 10.1, active_episode_id=1)
        self.assertEqual(buffer.take().text, "First dialogue revised")
        self.assertEqual(buffer.take().text, "Second dialogue")

    def test_duplicate_snapshot_does_not_change_timestamp(self):
        buffer = FIFOTranslationBuffer()
        item = job("Hello", "1", 1, 1)
        buffer.offer(item, 10.0)
        self.assertFalse(buffer.offer(item, 12.0))
        self.assertEqual(buffer.since, 10.0)

    def test_quiet_period_and_maximum_wait_are_both_respected(self):
        buffer = FIFOTranslationBuffer()
        buffer.offer(job("Hello", "1", 1), 10.0, debounce_ms=900, max_wait_ms=2500)
        buffer.offer(job("Hello there", "2", 1), 11.0, debounce_ms=900, max_wait_ms=2500)
        self.assertIn(buffer.delay_ms(11.2), (700, 701))
        self.assertEqual(buffer.delay_ms(12.6), 0)

    def test_queue_is_bounded_and_does_not_evict_old_dialogues(self):
        buffer = FIFOTranslationBuffer(max_pending=2)
        self.assertTrue(buffer.offer(job("One", "1", 1), 1.0))
        self.assertTrue(buffer.offer(job("Two", "2", 2), 2.0))
        self.assertFalse(buffer.offer(job("Three", "3", 3), 3.0))
        self.assertTrue(buffer.overflowed)
        self.assertEqual([buffer.take().text, buffer.take().text], ["One", "Two"])

    def test_clear_discards_all_pending_items(self):
        buffer = FIFOTranslationBuffer()
        buffer.offer(job("Hello", "1", 1), 1.0)
        buffer.clear()
        self.assertFalse(buffer.has_pending)
        self.assertIsNone(buffer.since)
        self.assertIsNone(buffer.take())


class TranslationDisplayQueueTests(unittest.TestCase):
    @staticmethod
    def item(request_id: int, translated: str) -> TranslationDisplayItem:
        return TranslationDisplayItem(
            original=f"Source {request_id}",
            translated=translated,
            mode="offline_nllb",
            request_id=request_id,
            episode_id=request_id,
            text_box={"x": 10, "y": 20, "width": 100, "height": 30},
            source_region={"left": 0, "top": 0, "width": 800, "height": 600},
        )

    def test_completed_translations_wait_in_fifo_order(self):
        queue = TranslationDisplayQueue()
        self.assertTrue(queue.offer(self.item(1, "اول")))
        self.assertTrue(queue.offer(self.item(2, "دوم")))
        self.assertTrue(queue.offer(self.item(3, "سوم")))
        self.assertEqual(queue.pending_count, 3)
        self.assertEqual([queue.take().translated for _ in range(3)], ["اول", "دوم", "سوم"])
        self.assertFalse(queue.has_pending)

    def test_duplicate_result_is_not_added_again_even_after_taken(self):
        queue = TranslationDisplayQueue()
        first = self.item(7, "ترجمه")
        self.assertTrue(queue.offer(first))
        self.assertEqual(queue.take(), first)
        self.assertFalse(queue.offer(first))

    def test_display_queue_is_bounded_without_evicting_older_results(self):
        queue = TranslationDisplayQueue(max_pending=2)
        self.assertTrue(queue.offer(self.item(1, "اول")))
        self.assertTrue(queue.offer(self.item(2, "دوم")))
        self.assertFalse(queue.offer(self.item(3, "سوم")))
        self.assertEqual([queue.take().translated, queue.take().translated], ["اول", "دوم"])

    def test_clear_removes_waiting_display_items(self):
        queue = TranslationDisplayQueue()
        queue.offer(self.item(1, "اول"))
        queue.clear()
        self.assertFalse(queue.has_pending)
        self.assertIsNone(queue.take())


if __name__ == "__main__":
    unittest.main()
