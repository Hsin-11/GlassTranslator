from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from glass_translator.translation.marian import MODEL_DIR, MarianModelError, ensure_model_files


def main() -> int:
    print("Glass Translator · Marian English→Persian model downloader")
    print(f"Destination: {MODEL_DIR}")
    print("The one-time model download is about 128 MB. Internet is required only for this step.")
    try:
        ensure_model_files()
    except MarianModelError as exc:
        print(f"\nDownload failed: {exc}")
        return 1
    print("\nModel files are ready. Offline translation can now run without internet or a local server.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
