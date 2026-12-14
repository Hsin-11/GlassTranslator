# Release Notes — Glass Translator 0.4.5

## Source organization

- Grouped application code in the `glass_translator` package.
- Separated `core`, `ocr`, `translation`, `ui`, `overlay` and `platform` modules.
- Moved Windows setup, run, test, model-download and EXE-build scripts into `scripts/`.
- Moved Persian guides and release history into `docs/`.
- Kept `main.py` as a small, stable launcher.

## Translation engines

- Added selectable NLLB-200 Quality 1.3B CTranslate2 INT8 profile alongside existing Fast Distilled 600M.
- Added separate Quality model download progress, installation validation and model directory.
- Pinned the Quality checkpoint to an immutable Hugging Face revision.
- Retained separate Fast/Quality model profiles and lazy engine loading.
- Both NLLB model weights are licensed CC-BY-NC-4.0; non-commercial use only.

## Queue behavior

- Preserved the existing one-active plus one-pending-request policy.
- Progressive OCR snapshots for the same subtitle replace the pending partial snapshot with the latest text.
- This is intentionally not an unbounded FIFO of every subtitle; a true bounded FIFO of completed dialogue episodes remains a future improvement.

## Validation

- The automated unit-test suite passes.
- Python modules compile successfully.
- Runtime download and translation performance for Quality must still be checked on the target Windows PC after downloading the model.
