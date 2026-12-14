# Glass Translator 0.3.0

- Removed all global keyboard hooks and the `pynput` dependency; controls remain available through the floating toolbar.
- Replaced EasyOCR with PaddleOCR 3.8 using PP-OCRv6 tiny/small/medium model profiles.
- Replaced the Google web translator with a local Mozilla Bergamot HTTP-service client.
- Replaced the Argos engine with Tencent Hy-MT3 through an OpenAI-compatible local inference API.
- Kept the general LM Studio local engine, translation queue, history, glossary, cache, and overlay workflow.
- Added settings migration from the retired Google mode to Mozilla Bergamot.
- Added PaddleOCR dependency setup, refreshed PyInstaller configuration and Persian setup documentation.
