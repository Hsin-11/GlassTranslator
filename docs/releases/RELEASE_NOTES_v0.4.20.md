# Glass Translator 0.4.20 — Control Center Redesign

## Highlights

- Added a dedicated overview dashboard as the first page of Control Center.
- Added live summary cards for the active translation engine, OCR profile, current theme, and primary hotkeys.
- Replaced the single long translation settings form with a six-card engine selector and one focused settings page per engine.
- Kept existing controls for Free Online, Google Cloud, LM Studio, Marian NMT, NLLB Fast, and NLLB Quality, including model download progress, API credentials, LM Studio prompt/settings, NLLB runtime state, and translation testing.
- Moved advanced OCR scheduling, CPU thread count, and diagnostics to a separate Advanced page.
- Added quick navigation from the overview dashboard.
- Added theme-aware styling for dashboard cards, engine cards, active engine markers, and navigation icons.

## Compatibility

- Existing settings keys and settings persistence are preserved.
- The existing `mode_combo` remains as an internal selection source; its visible replacement is the engine-card selector.
- Engine test and NLLB download signals remain connected to their existing application handlers.
- Core Capture, OCR, translation routing, queueing, caption display, history, and storage modules were not changed.

## Validation

- Automated tests: 172 passed.
- Python compile check: passed.
- GUI runtime validation was not possible in the build environment because PySide6 is not installed. Please perform a Windows visual and interaction check before publishing a binary release.
