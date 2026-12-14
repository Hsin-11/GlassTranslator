# Glass Translator 0.3.1

## Performance improvements

- Added low-cost frame-change detection. PaddleOCR is now called only after a meaningful visual change in the selected region, rather than at every capture interval.
- Reduced screenshot conversion overhead by passing the MSS BGR frame directly to PaddleOCR; full-size PIL/RGB/BGR copies and unnecessary image upscaling are avoided.
- Limited CPU inference to a configurable number of threads (default: 2) and enabled the Paddle inference MKL-DNN path where available.
- Switched text detection resizing from PaddleOCR’s short-side `min` behavior to a profile-based long-side `max` cap. This prevents wide, short subtitle strips from being enlarged to a very large image before detection.
- Separated lightweight frame polling (160 ms) from the minimum OCR inference interval (800 ms by default).
- Replaced repeated OCR-read confirmation with single inference on a changed frame to avoid duplicate model execution.
- Added unit tests for frame-change detection.

## Notes

- For the lowest CPU usage, keep the OCR profile on Fast, set CPU threads to 1, and select only the subtitle band rather than the whole game screen.
- Games with animated backgrounds inside the selected region can still cause periodic OCR runs; the minimum OCR interval limits their frequency.
- Actual CPU usage depends on CPU model, selected region size, profile, and game animation; benchmark on the target Windows PC is still required.
