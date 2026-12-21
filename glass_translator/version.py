from __future__ import annotations

"""Single runtime source for the Glass Translator product version."""

import re
import sys
from pathlib import Path


def application_version() -> str:
    frozen_root = getattr(sys, "_MEIPASS", None)
    base = Path(frozen_root) if frozen_root else Path(__file__).resolve().parents[1]
    try:
        version = (base / "VERSION").read_text(encoding="utf-8-sig").strip()
    except OSError:
        return "0.0.0"
    return version if re.fullmatch(r"\d+\.\d+\.\d+", version) else "0.0.0"


USER_AGENT = f"GlassTranslator/{application_version()}"
