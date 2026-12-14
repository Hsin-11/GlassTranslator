# Glass Translator 0.3.3

## Translation engine update

- Replaced the Hy-MT3 OpenAI-compatible server requirement with a small Marian NMT English→Persian engine using quantized ONNX INT8 and ONNX Runtime CPU.
- The Marian model is downloaded once to the user's application data folder; after download it runs without internet or a local inference server.
- Added model-file SHA-256 verification, cached model/session loading, configurable CPU threads (1–4), a standalone downloader and a connection-test path.
- Replaced the non-working Firefox browser-translation selection with the documented Google Cloud Translation Basic v2 REST API. It requires a Google Cloud API key and can incur usage charges.
- Kept LM Studio as an optional general-purpose local model integration.

## Idle and hotkey

- Registered the Windows F10 global hotkey to start/stop OCR and translation.
- OCR and screen capture stay stopped until the user presses F10 or uses the floating toolbar.
- Stop clears pending requests and suppresses late results from an already-running translation.

## Preserved behavior

- The known-good 0.3.0 OCR pipeline remains unchanged.
- Latest-only translation queue, subtitle stabilization, history, glossary and floating overlay are retained.

## Validation

- Unit tests cover engine dispatch, Google API request/response parsing, Marian adapter settings, ONNX cache-name mapping, config migrations, translation queue and supporting utilities.
- The actual ONNX model inference, PaddleOCR capture and Win32 global hotkey still require end-to-end testing on Windows. The source package does not include model weights.
