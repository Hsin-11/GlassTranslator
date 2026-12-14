# Glass Translator 0.3.5

- Added open-source `googletrans==4.0.2` as the first no-API-key online provider, using `translate.googleapis.com`.
- Kept two public Mozhi instances and MyMemory as fallbacks; added explicit warnings for unofficial endpoints and anonymous quota limits.
- Removed translated-result caching; only the currently displayed subtitle identity is tracked to suppress duplicate OCR snapshots.
- Kept a manual retranslate action so the displayed line can be sent to the selected engine again.
- Fixed MyMemory response-status parsing for malformed responses.
- Restricted Marian ONNX Runtime to a single CPU thread and low-priority translation thread scheduling.
- Reduced subtitle decoder token limits and capped legacy non-KV decoding to 24 tokens.
- Prevented silent fallback to the expensive full-prefix decoder if a KV-cache graph exists but its cache tensors do not match.
- Reused only one Marian ONNX engine per model directory, avoiding duplicate model session sets after thread-setting changes.
- Removed the user-facing CPU thread selector; Marian now consistently uses one thread.
- Removed unnecessary `requests` and `mss` full-collection from the PyInstaller spec; retained explicit collection for dynamic/heavy PaddleOCR, ONNX and tokenizer packages.
- Updated version metadata, docs and setup notes.

Automated unit tests cover provider contracts, mocked HTTP fallback, cache policy and offline engine selection. Live network, real ONNX inference, OCR and Windows EXE builds still require target-PC testing.
