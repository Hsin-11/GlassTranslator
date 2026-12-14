# Glass Translator 0.4.13

## Translation FIFO and independent caption presentation

- Added a separate bounded FIFO queue for completed translations.
- Completed results are no longer discarded merely because OCR has already detected a newer subtitle.
- Each translation job retains the OCR text box and desktop source region captured for that dialogue.
- New OCR snapshots and subtitle-clear events no longer hide a translation that is currently being displayed.
- Each completed translation is shown for its own dwell interval; the next completed result is shown after the interval expires.
- Added `translation_display_seconds` (1–10 seconds, default 2) to Appearance settings.
- Added tests for display FIFO order, duplicate result suppression, bounded capacity, and dwell-setting validation.
- Screen frames are not passed to translation engines; the translation queue contains only deduplicated OCR text.

## Validation

The release was validated with the automated unit-test suite and Python bytecode compilation. A live Windows/PySide6/game session is still required to validate overlay positioning and real-time caption timing on target hardware.
