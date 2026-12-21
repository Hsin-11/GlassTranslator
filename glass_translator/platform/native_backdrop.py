"""Optional Windows Acrylic backdrop support for translucent Qt tool windows.

The native effect is deliberately isolated from the UI layer.  On platforms or
Windows builds that do not expose SetWindowCompositionAttribute, callers retain
normal Qt painting and can draw a translucent fallback material instead.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


# Windows 11's documented system-backdrop attribute is preferred.  The
# long-standing AccentPolicy path remains a guarded fallback for Windows 10.
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMSBT_TRANSIENTWINDOW = 3
_WCA_ACCENT_POLICY = 19
_ACCENT_ENABLE_ACRYLICBLURBEHIND = 4


class _AccentPolicy(ctypes.Structure):
    _fields_ = [
        ("AccentState", wintypes.DWORD),
        ("AccentFlags", wintypes.DWORD),
        ("GradientColor", wintypes.DWORD),
        ("AnimationId", wintypes.DWORD),
    ]


class _WindowCompositionAttributeData(ctypes.Structure):
    _fields_ = [
        ("Attribute", wintypes.DWORD),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


def set_acrylic_backdrop(
    hwnd: int,
    tint_rgb: tuple[int, int, int],
    alpha: int = 112,
) -> bool:
    """Enable a tinted Windows Acrylic blur behind ``hwnd``.

    ``alpha`` controls the tint strength, not the toolbar border opacity.
    Returns False on unsupported platforms or any native API failure.
    """
    if sys.platform != "win32" or not hwnd:
        return False

    try:
        native_hwnd = wintypes.HWND(int(hwnd))

        # Windows 11 22H2+ exposes the transient-window backdrop as Desktop
        # Acrylic through the documented DWM system-backdrop API.
        try:
            dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
            dwm_set = getattr(dwmapi, "DwmSetWindowAttribute", None)
            if dwm_set is not None:
                backdrop_type = wintypes.DWORD(_DWMSBT_TRANSIENTWINDOW)
                dwm_set.argtypes = [
                    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
                ]
                dwm_set.restype = ctypes.c_long
                result = dwm_set(
                    native_hwnd,
                    wintypes.DWORD(_DWMWA_SYSTEMBACKDROP_TYPE),
                    ctypes.byref(backdrop_type),
                    ctypes.sizeof(backdrop_type),
                )
                if result == 0:  # S_OK
                    return True
        except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
            pass

        # Windows 10 (and unsupported DWM builds) use the legacy AccentPolicy
        # path.  Microsoft marks this API as not recommended, so it is only a
        # best-effort compatibility fallback and is never required for startup.
        red, green, blue = (max(0, min(255, int(channel))) for channel in tint_rgb)
        tint_alpha = max(0, min(255, int(alpha)))
        gradient = (tint_alpha << 24) | (red << 16) | (green << 8) | blue
        policy = _AccentPolicy(
            _ACCENT_ENABLE_ACRYLICBLURBEHIND,
            2,
            gradient,
            0,
        )
        data = _WindowCompositionAttributeData(
            _WCA_ACCENT_POLICY,
            ctypes.cast(ctypes.pointer(policy), ctypes.c_void_p),
            ctypes.sizeof(policy),
        )
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        function = getattr(user32, "SetWindowCompositionAttribute", None)
        if function is None:
            return False
        function.argtypes = [wintypes.HWND, ctypes.POINTER(_WindowCompositionAttributeData)]
        function.restype = wintypes.BOOL
        return bool(function(native_hwnd, ctypes.byref(data)))
    except (AttributeError, OSError, TypeError, ValueError, OverflowError, ctypes.ArgumentError):
        return False
