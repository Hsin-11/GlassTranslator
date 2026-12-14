"""Glass Translator launcher and isolated NLLB worker entry point."""
from __future__ import annotations

import sys

if "--nllb-worker" in sys.argv:
    from glass_translator.translation.nllb_worker import main as worker_main

    raise SystemExit(worker_main())

from glass_translator.app import main

if __name__ == "__main__":
    raise SystemExit(main())
