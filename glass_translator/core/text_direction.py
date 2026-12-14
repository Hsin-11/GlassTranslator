from __future__ import annotations


_RTL_RANGES = (
    (0x0590, 0x08FF),   # Hebrew, Arabic, Persian and related scripts
    (0xFB1D, 0xFDFF),   # Hebrew/Arabic presentation forms
    (0xFE70, 0xFEFF),   # Arabic presentation forms
)


def is_rtl_text(text: str, *, rtl_ratio: float = 0.60) -> bool:
    """Return True when the text is predominantly right-to-left.

    Persian log lines often contain Latin technical terms (OCR, Capture, FPS,
    NLLB). Counting strong letters instead of looking only at the first visible
    character keeps those mixed Persian lines right-aligned while fully English
    diagnostics remain left-aligned.
    """
    rtl_count = 0
    ltr_count = 0
    for character in str(text or ""):
        codepoint = ord(character)
        is_rtl = any(start <= codepoint <= end for start, end in _RTL_RANGES)
        if is_rtl and character.isalpha():
            rtl_count += 1
        elif character.isalpha():
            ltr_count += 1
    if rtl_count == 0:
        return False
    if ltr_count == 0:
        return True
    return rtl_count >= ltr_count * max(0.0, float(rtl_ratio))
