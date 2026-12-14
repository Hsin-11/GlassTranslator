# Glass Translator 0.3.4

- Removed the 2,000-entry translated-result cache. Only the current completed subtitle is tracked to suppress repeated OCR snapshots.
- Added a one-click retranslate control to request a fresh result for the visible English line.
- Added free no-key online translation through public Mozhi gateways (Google engine), with a second gateway and MyMemory fallback.
- Added visible warnings about public endpoint availability, quota, and privacy.
- Reduced Marian ONNX default CPU threads to one and disabled ONNX Runtime busy spinning.
- Added source-length-based decoder token limits; the non-cache decoder fallback is capped more tightly.
- Converted MSS RGB screenshots directly to NumPy BGR arrays, eliminating the app's direct Pillow image conversion.
- Removed the unused JSON import from history.py.

Automated unit tests use mocked HTTP responses and do not prove that public gateways are reachable from every network. Live service testing must be performed from the target Windows PC.
