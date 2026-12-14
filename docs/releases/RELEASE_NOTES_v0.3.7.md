# Glass Translator 0.3.7

## CPU and lifecycle corrections
- Selecting an OCR region no longer starts capture unless the user initiated region selection via the F10 start action. Selecting a region from the toolbar returns to Idle; F10 or the toolbar Start button starts OCR.
- PaddleOCR CPU inference is explicitly limited to one thread (PaddleOCR 3.x defaults to eight CPU threads). The OCR worker and offline translation run at low OS thread priority.
- During active capture, a small 128×32 sampled frame is checked every 250 ms. When no subtitle is visible, full OCR backs off to about 1.25–1.8 seconds; after text appears, it returns to about 0.5–0.9 seconds. OCR is invoked only after a meaningful image change or a scheduled stability confirmation.
- Subtitle lines are still confirmed across repeated reads, and disappearance is confirmed before the same line can be translated again.

## Offline Marian decoder corrections
- KV-cache tensor names are normalized by their tensor suffix, allowing `present.*` outputs to map to `past_key_values.*` inputs.
- Cache outputs are merged with prior state so encoder cross-attention tensors are retained when subsequent decoder steps do not re-emit them.
- `encoder_hidden_states`, decoder attention masks, position/cache indices, and cache branch flags are handled when present in ONNX graph signatures.
- Missing cache tensors now produce a diagnostic naming the unmatched graph inputs. The app no longer tells the user to delete/re-download valid model files.
- The legacy full-prefix decoder path was removed entirely. If KV-cache inputs do not match, translation fails fast instead of running a CPU-heavy fallback loop.
- The Marian model download is pinned to the verified repository commit so model files and their SHA-256 checks remain consistent.
- Default generation cap reduced to 28 tokens (user-requested cap max 32) for short game subtitles.

## Validation
- 50 automated unit tests pass, including frame-change gating, cache-name normalization, retained cross-attention tensors, and fail-fast behavior when KV-cache interfaces are missing.
- This source package has not been run on the user's Windows machine; actual CPU usage and live model inference must be measured there.
