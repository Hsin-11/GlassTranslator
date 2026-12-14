# Glass Translator 0.3.6

- Fixed stale repeat-subtitle suppression: OCR now emits a subtitle-cleared event after the configured number of consecutive empty reads.
- Added translation request-generation IDs so late results from an earlier occurrence of identical text cannot overwrite a newer request.
- Manual retranslation always receives a fresh request ID and bypasses current-subtitle duplicate suppression.
- Kept translation-result caching disabled; only the loaded Marian ONNX model sessions and short-lived current-caption identity are retained.
- Reduced Marian greedy decoder output limits for common game subtitles and kept ONNX execution single-threaded, sequential, and non-spinning.
- Fixed Marian to ignore the legacy CPU-thread setting and consistently use one CPU thread.
- Kept no-key online translation as an unofficial Google Translate `googletrans` route followed by public Mozhi mirrors and MyMemory fallbacks.
- Removed the obsolete offline CPU-thread setting, unused direct imports and the unused QtNetwork PyInstaller hidden import; preserved dependencies required by PaddleOCR, ONNX Runtime, the GUI, capture, and online requests.
- Updated version metadata and documentation.

Automated tests are run in the source environment. Real ONNX inference, live online providers, PaddleOCR and Windows EXE packaging require verification on Windows.
