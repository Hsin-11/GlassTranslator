# Glass Translator 0.4.1 — Startup import fix

## Fixed
- Fixed the startup `ImportError` reported by users: `rects_close` is defined in `overlay_geometry.py`, so `ocr_worker.py` now imports it from that module instead of `ocr_utils.py`.
- Added a regression smoke test that imports `OCRWorker` with minimal Qt stubs. The test does not initialize PaddleOCR or download model weights.

## In-place translation
- The in-place overlay feature was already implemented in 0.4.0. It covers the OCR-detected subtitle rectangle with a translucent, click-through Persian overlay. Its geometry can expand to fit the translation while staying within the user-selected subtitle region.
- The `captions` toolbar button toggles this behavior. The regular translation panel remains optional.
- With MSS fallback, the overlay is hidden if Windows capture-exclusion cannot be enabled; this avoids feeding the Persian translation back into OCR. WGC captures the game window directly when available.

## UI and CPU clarification
- `ui.py` is event-driven and contains no periodic capture/OCR loop. Its source file size is not a likely cause of high CPU use.
- The main UI has a 250 ms target-window tracking timer, active only while capture is running. The heavier workload is image acquisition and PaddleOCR inference in `ocr_worker.py`.
- No UI features or engines were removed in this patch.

## Verification
- Python compile check passed.
- 70 unit tests passed in the development environment.
- Actual Windows startup, PaddleOCR inference, WGCapture, and overlay click-through still require verification on Windows.
