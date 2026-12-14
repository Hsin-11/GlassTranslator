# Glass Translator 0.4.0 — Window-following capture and on-text overlay

## Added
- Separate Persian text-replacement overlay positioned from OCR bounding boxes; the large translation panel no longer opens automatically and remains optional.
- Click-through, no-activate, always-on-top overlay behavior.
- Best-effort Windows capture exclusion for the replacement overlay.
- Optional WGCapture backend targeting the selected game HWND.
- Region anchoring to target-window client coordinates, following movement and resizing.
- Background/minimized-window pause behavior.
- Virtual desktop region selection across multiple monitors.

## Improved
- OCR Worker waits on wake events when inactive or when no target region is available instead of periodic polling.
- OCR model idle-unload setting is now honored; model remains loaded during a short pause to avoid repeated model initialization.
- WGCapture install is optional and non-fatal; MSS is the fallback.
- When WGC reports no new frame, a due OCR stability check reuses the latest cached frame so a static subtitle can still be confirmed.
- Fixed foreground-window detection import order.
- Multi-monitor selection accepts negative desktop coordinates.

## Compatibility
- Existing floating translation panel, history, glossary, online engines, Marian NMT, and LM Studio remain available.
- Existing region coordinates remain valid for normal primary-monitor selections; selecting a new region updates the saved anchor.

## Verification
- Python compileall passed in the development environment.
- 69 unit tests passed.
- Windows runtime behavior, WGCapture, PaddleOCR, and click-through overlay have not been executed in this Linux environment and require Windows validation.
