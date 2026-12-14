from __future__ import annotations

import unittest

from glass_translator.core.subtitle_stabilizer import SubtitlePatternTracker


class SubtitlePatternTrackerTests(unittest.TestCase):
    def test_short_static_caption_uses_short_debounce(self):
        tracker = SubtitlePatternTracker()
        tracker.observe("Stop!")
        self.assertEqual(tracker.timing_for("Stop!"), (180, 950))

    def test_progressive_caption_gets_more_time_to_finish(self):
        tracker = SubtitlePatternTracker()
        tracker.observe("I")
        self.assertTrue(tracker.observe("I will"))
        self.assertTrue(tracker.observe("I will find you"))
        self.assertEqual(tracker.timing_for("I will find you"), (620, 2200))

    def test_terminal_punctuation_reduces_progressive_debounce(self):
        tracker = SubtitlePatternTracker()
        tracker.observe("We need to go")
        tracker.observe("We need to go now")
        self.assertEqual(tracker.timing_for("We need to go now."), (280, 1800))

    def test_three_progressive_episodes_learn_typewriter_delivery(self):
        tracker = SubtitlePatternTracker()
        for start, growth in (("I", "I am ready"), ("You", "You are late"), ("We", "We should go")):
            tracker.observe(start)
            tracker.observe(growth)
            tracker.end_episode()
        self.assertTrue(tracker.incremental_mode)
        self.assertEqual(tracker.timing_for("Another line"), (620, 2200))


    def test_episode_id_changes_for_new_dialogue_and_clear(self):
        tracker = SubtitlePatternTracker()
        first_id = tracker.episode_id
        tracker.observe("Hello")
        tracker.observe("Hello there")
        self.assertEqual(tracker.episode_id, first_id)
        tracker.observe("Goodbye")
        self.assertGreater(tracker.episode_id, first_id)
        second_id = tracker.episode_id
        tracker.end_episode()
        self.assertGreater(tracker.episode_id, second_id)

    def test_reset_clears_learned_pattern(self):
        tracker = SubtitlePatternTracker()
        for start, growth in (("I", "I am ready"), ("You", "You are late"), ("We", "We should go")):
            tracker.observe(start)
            tracker.observe(growth)
            tracker.end_episode()
        tracker.reset()
        self.assertFalse(tracker.incremental_mode)
        self.assertEqual(tracker.timing_for("Fresh subtitle"), (180, 950))

    def test_unrelated_next_caption_starts_new_episode(self):
        tracker = SubtitlePatternTracker()
        tracker.observe("Hello")
        tracker.observe("Hello there")
        self.assertFalse(tracker.observe("Goodbye"))
        self.assertFalse(tracker.current_episode_grew)


if __name__ == "__main__":
    unittest.main()
