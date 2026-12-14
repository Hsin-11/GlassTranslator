from __future__ import annotations

import sys


def exclude_window_from_capture(hwnd: int) -> bool:
    """Ask DWM to omit one top-level Glass window from supported screen captures.

    This is best-effort: Windows 10 2004+ and DWM support are required. It does
    not change what the user sees or how the window receives input.
    """
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        function = getattr(user32, "SetWindowDisplayAffinity", None)
        if function is None:
            return False
        function.argtypes = [wintypes.HWND, wintypes.DWORD]
        function.restype = wintypes.BOOL
        return bool(function(wintypes.HWND(int(hwnd)), 0x00000011))  # WDA_EXCLUDEFROMCAPTURE
    except Exception:
        return False
