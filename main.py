"""Glass Translator launcher and package validation entry point."""
from __future__ import annotations

import sys


if "--package-check" in sys.argv:
    try:
        check_index = sys.argv.index("--package-check")
        check_mode = sys.argv[check_index + 1]
    except (ValueError, IndexError):
        raise SystemExit(2)
    from glass_translator.build_checks import run_package_check

    raise SystemExit(run_package_check(check_mode))

from glass_translator.app import main

if __name__ == "__main__":
    raise SystemExit(main())
