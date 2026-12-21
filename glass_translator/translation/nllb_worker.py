from __future__ import annotations

"""Isolated process entry point for CTranslate2/NLLB.

PaddleOCR and CTranslate2 both load native OpenMP/runtime DLLs. Keeping NLLB in a
separate process prevents Windows DLL search state from the OCR runtime leaking
into CTranslate2 (including the kmpc_end_masked entry-point failure).
"""

import json
import os
import sys
import traceback
from contextlib import redirect_stdout
from typing import TextIO


def _get_stdin() -> TextIO:
    stream = sys.stdin
    if stream is None:
        stream = os.fdopen(0, "r", encoding="utf-8", errors="replace", buffering=1)
    return stream


def _get_stdout() -> TextIO:
    stream = sys.stdout
    if stream is None:
        stream = os.fdopen(1, "w", encoding="utf-8", errors="replace", buffering=1)
    return stream


def _get_stderr() -> TextIO:
    stream = sys.stderr
    if stream is None:
        try:
            stream = os.fdopen(2, "w", encoding="utf-8", errors="replace", buffering=1)
        except OSError:
            stream = open(os.devnull, "w", encoding="utf-8")
        sys.stderr = stream
    return stream


def _force_utf8(stream: TextIO) -> TextIO:
    """Make worker protocol and diagnostics Unicode-safe on Windows."""
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (OSError, ValueError):
            pass
    return stream


def main() -> int:
    stdin = _get_stdin()
    stdout = _get_stdout()
    stderr = _get_stderr()

    # Windows may initialize console streams with cp1252. NLLB responses and
    # diagnostics can contain Persian, so never let the worker die while
    # serializing a perfectly valid translation.
    stdin = _force_utf8(stdin)
    stdout = _force_utf8(stdout)
    stderr = _force_utf8(stderr)

    # The worker protocol owns stdout. Import-time and inference messages from
    # native libraries are redirected to stderr so they cannot corrupt JSONL.
    with redirect_stdout(stderr):
        from glass_translator.translation.nllb import (
            NLLBTranslationError,
            translate_en_to_fa,
            unload_nllb_engine,
        )

    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        request_id = None
        try:
            request = json.loads(line)
            request_id = request.get("id")
            command = str(request.get("command", "translate"))
            if command == "shutdown":
                with redirect_stdout(stderr):
                    unload_nllb_engine()
                response = {"id": request_id, "ok": True, "shutdown": True}
                stdout.write(json.dumps(response, ensure_ascii=True) + "\n")
                stdout.flush()
                return 0
            if command == "self_check":
                with redirect_stdout(stderr):
                    import ctranslate2
                    import tokenizers
                    from tokenizers import Tokenizer

                if not hasattr(ctranslate2, "Translator") or not hasattr(Tokenizer, "from_file"):
                    raise NLLBTranslationError("CTranslate2/Tokenizers runtime API is incomplete.")
                response = {
                    "id": request_id,
                    "ok": True,
                    "ctranslate2": str(getattr(ctranslate2, "__version__", "unknown")),
                    "tokenizers": str(getattr(tokenizers, "__version__", "unknown")),
                }
            elif command == "unload":
                with redirect_stdout(stderr):
                    unload_nllb_engine()
                response = {"id": request_id, "ok": True, "unloaded": True}
            elif command == "translate":
                with redirect_stdout(stderr):
                    result = translate_en_to_fa(
                        str(request.get("text", "")),
                        model_dir=request.get("model_dir") or None,
                        cpu_threads=int(request.get("cpu_threads", 1)),
                        profile=str(request.get("profile", "fast")),
                    )
                response = {"id": request_id, "ok": True, "translation": result}
            else:
                raise NLLBTranslationError(f"فرمان ناشناختهٔ NLLB worker: {command}")
        except Exception as exc:
            # Keep protocol stdout strictly JSONL; detailed native/DLL failures go
            # to the worker stderr file configured by the parent process.
            traceback.print_exc(file=stderr)
            response = {"id": request_id, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        try:
            stdout.write(json.dumps(response, ensure_ascii=True) + "\n")
            stdout.flush()
        except (BrokenPipeError, OSError):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
