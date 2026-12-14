from __future__ import annotations

import unittest
from unittest.mock import patch

from glass_translator.platform.win32_window_utils import exclude_window_from_capture


class Win32WindowUtilsTests(unittest.TestCase):
    def test_capture_exclusion_is_a_noop_off_windows(self):
        with patch("glass_translator.platform.win32_window_utils.sys.platform", "linux"):
            self.assertFalse(exclude_window_from_capture(1234))

    def test_capture_exclusion_rejects_empty_handle(self):
        with patch("glass_translator.platform.win32_window_utils.sys.platform", "win32"):
            self.assertFalse(exclude_window_from_capture(0))


if __name__ == "__main__":
    unittest.main()
