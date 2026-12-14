from __future__ import annotations

import unittest

from glass_translator.core.caption_hold import CaptionHoldState


class CaptionHoldStateTests(unittest.TestCase):
    def test_enabled_hold_keeps_last_caption_until_next_successful_translation(self):
        state = CaptionHoldState()
        self.assertTrue(state.pause_on_stop(enabled=True, has_current_caption=True))
        self.assertTrue(state.held)
        self.assertTrue(state.consume_for_new_translation())
        self.assertFalse(state.held)

    def test_disabled_setting_does_not_hold_caption(self):
        state = CaptionHoldState()
        self.assertFalse(state.pause_on_stop(enabled=False, has_current_caption=True))
        self.assertFalse(state.consume_for_new_translation())

    def test_missing_current_caption_does_not_enter_hold_state(self):
        state = CaptionHoldState()
        self.assertFalse(state.pause_on_stop(enabled=True, has_current_caption=False))
        self.assertFalse(state.held)

    def test_reset_clears_hold_state(self):
        state = CaptionHoldState()
        state.pause_on_stop(enabled=True, has_current_caption=True)
        state.reset()
        self.assertFalse(state.held)


if __name__ == "__main__":
    unittest.main()
