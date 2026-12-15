# Glass Translator 0.4.30 — Release Packaging Standardization

- Replaced the scattered EXE build path with one authoritative Windows x64 release pipeline under `packaging/`.
- Added strict dependency import checks, `pip check`, compile/test gates, and separate frozen runtime smoke tests for the base runtime, Qt, PaddleOCR, and CTranslate2.
- Made CTranslate2 a required component of the full release package; model weights remain separate downloads.
- Kept WGCapture optional with an explicit MSS fallback recorded in the build manifest.
- Added release logging, dependency lock export, file SHA-256 manifest with full coverage verification, versioned ZIP, and archive checksum.
- Added a separate console-subsystem NLLB worker executable and a real CTranslate2/Tokenizers import plus JSONL protocol smoke test.
- Enforced the pinned PaddlePaddle CPU version during dependency resolution and verified it after installation.
- Made `VERSION` the single source for the application version displayed by Qt.
- Added a Windows release workflow and a standalone optional Inno Setup installer path.
- Kept application UI, OCR behavior, and translation logic unchanged apart from version metadata and the build-only validation entry point.

The actual Windows EXE is considered validated only after the Windows build pipeline passes all frozen runtime checks. Unit tests in a non-Windows environment do not substitute for this verification.
