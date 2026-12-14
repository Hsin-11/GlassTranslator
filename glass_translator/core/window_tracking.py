from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any


def clamp_region(region: dict[str, int], bounds: tuple[int, int, int, int]) -> dict[str, int] | None:
    """Intersect a screen-space region with (left, top, width, height)."""
    bx, by, bw, bh = bounds
    left = max(int(region["left"]), bx)
    top = max(int(region["top"]), by)
    right = min(int(region["left"]) + int(region["width"]), bx + bw)
    bottom = min(int(region["top"]) + int(region["height"]), by + bh)
    if right - left < 2 or bottom - top < 2:
        return None
    return {"left": left, "top": top, "width": right - left, "height": bottom - top}


def region_from_relative(
    client_bounds: tuple[int, int, int, int],
    relative: tuple[float, float, float, float],
) -> dict[str, int] | None:
    """Map normalized client coordinates to the current desktop coordinates."""
    left, top, width, height = client_bounds
    rx, ry, rw, rh = relative
    if width <= 0 or height <= 0 or rw <= 0 or rh <= 0:
        return None
    x = left + round(rx * width)
    y = top + round(ry * height)
    w = max(2, round(rw * width))
    h = max(2, round(rh * height))
    return clamp_region({"left": x, "top": y, "width": w, "height": h}, client_bounds)


def choose_capture_bounds(
    frame_width: int,
    frame_height: int,
    client_bounds: tuple[int, int, int, int],
    window_bounds: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Choose client/window screen bounds that best match a WGC frame aspect ratio."""
    frame_ratio = max(0.001, frame_width / max(1, frame_height))

    def score(bounds: tuple[int, int, int, int]) -> float:
        _, _, width, height = bounds
        if width <= 0 or height <= 0:
            return float("inf")
        ratio = width / height
        return abs((ratio / frame_ratio) - 1.0)

    client_score = score(client_bounds)
    window_score = score(window_bounds)
    return client_bounds if client_score <= window_score else window_bounds



def should_confirm_wgc_after_timeout(confirmation_due: float | None, now: float) -> bool:
    """Whether a static WGC frame should be reused for a due OCR stability check."""
    return confirmation_due is not None and now >= confirmation_due

def crop_rect_for_region(
    region: dict[str, int],
    frame_size: tuple[int, int],
    capture_bounds: tuple[int, int, int, int],
) -> tuple[int, int, int, int] | None:
    """Map a desktop-space rectangle to pixel coordinates inside a WGC frame."""
    frame_width, frame_height = frame_size
    origin_x, origin_y, bounds_width, bounds_height = capture_bounds
    if min(frame_width, frame_height, bounds_width, bounds_height) <= 0:
        return None
    scale_x = frame_width / bounds_width
    scale_y = frame_height / bounds_height
    x1 = round((region["left"] - origin_x) * scale_x)
    y1 = round((region["top"] - origin_y) * scale_y)
    x2 = round((region["left"] + region["width"] - origin_x) * scale_x)
    y2 = round((region["top"] + region["height"] - origin_y) * scale_y)
    x1 = max(0, min(frame_width, x1))
    y1 = max(0, min(frame_height, y1))
    x2 = max(0, min(frame_width, x2))
    y2 = max(0, min(frame_height, y2))
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    return x1, y1, x2 - x1, y2 - y1


@dataclass
class WindowRegionAnchor:
    """Track a selected subtitle region relative to a target top-level window."""

    hwnd: int
    relative: tuple[float, float, float, float]

    @classmethod
    def from_selection(cls, region: dict[str, int]) -> "WindowRegionAnchor | None":
        if sys.platform != "win32":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)

            class POINT(ctypes.Structure):
                _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

            user32.WindowFromPoint.argtypes = [POINT]
            user32.WindowFromPoint.restype = wintypes.HWND
            user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user32.GetAncestor.restype = wintypes.HWND
            user32.IsWindow.argtypes = [wintypes.HWND]
            user32.IsWindow.restype = wintypes.BOOL
            user32.IsWindowVisible.argtypes = [wintypes.HWND]
            user32.IsWindowVisible.restype = wintypes.BOOL
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD

            point = POINT(
                int(region["left"] + region["width"] // 2),
                int(region["top"] + region["height"] // 2),
            )
            hwnd = user32.WindowFromPoint(point)
            if not hwnd:
                return None
            hwnd = user32.GetAncestor(hwnd, 2)  # GA_ROOT
            if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
                return None

            target_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(target_pid))
            if int(target_pid.value) == os.getpid():
                return None

            client = cls._client_geometry(hwnd)
            if client is None:
                return None
            client_left, client_top, client_width, client_height = client
            selected = clamp_region(region, client)
            if selected is None:
                return None
            relative = (
                (selected["left"] - client_left) / client_width,
                (selected["top"] - client_top) / client_height,
                selected["width"] / client_width,
                selected["height"] / client_height,
            )
            # Reject accidental associations with desktop/shell surfaces.
            if relative[2] <= 0 or relative[3] <= 0:
                return None
            return cls(int(hwnd), relative)
        except Exception:
            return None

    @staticmethod
    def _client_geometry(hwnd: int) -> tuple[int, int, int, int] | None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetClientRect.restype = wintypes.BOOL
        user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        user32.ClientToScreen.restype = wintypes.BOOL
        rect = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        origin = wintypes.POINT(0, 0)
        if not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
            return None
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width <= 0 or height <= 0:
            return None
        return int(origin.x), int(origin.y), width, height

    def current_region(self) -> dict[str, int] | None:
        if sys.platform != "win32":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.IsWindow.argtypes = [wintypes.HWND]
            user32.IsWindow.restype = wintypes.BOOL
            user32.IsWindowVisible.argtypes = [wintypes.HWND]
            user32.IsWindowVisible.restype = wintypes.BOOL
            user32.IsIconic.argtypes = [wintypes.HWND]
            user32.IsIconic.restype = wintypes.BOOL
            if not user32.IsWindow(self.hwnd) or not user32.IsWindowVisible(self.hwnd) or user32.IsIconic(self.hwnd):
                return None
            geometry = self._client_geometry(self.hwnd)
            if geometry is None:
                return None
            return region_from_relative(geometry, self.relative)
        except Exception:
            return None

    def is_foreground(self) -> bool:
        if sys.platform != "win32":
            return True
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.argtypes = []
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user32.GetAncestor.restype = wintypes.HWND
            foreground = user32.GetForegroundWindow()
            if not foreground:
                return False
            # Clicking Glass's own toolbar must not pause capture; the overlay is
            # non-activating, but the draggable toolbar may become foreground.
            foreground_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            user32.GetWindowThreadProcessId(foreground, ctypes.byref(foreground_pid))
            if int(foreground_pid.value) == os.getpid():
                return True
            root = user32.GetAncestor(foreground, 2) or foreground
            target_root = user32.GetAncestor(self.hwnd, 2) or self.hwnd
            return int(root) == int(target_root)
        except Exception:
            # Fail closed: if foreground state cannot be verified, pause capture
            # rather than continuing an unnecessary background OCR loop.
            return False

    def capture_crop(
        self,
        frame_width: int,
        frame_height: int,
        region: dict[str, int],
    ) -> tuple[int, int, int, int] | None:
        if sys.platform != "win32":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            user32.GetWindowRect.restype = wintypes.BOOL
            window_rect = wintypes.RECT()
            if not user32.GetWindowRect(self.hwnd, ctypes.byref(window_rect)):
                return None
            client = self._client_geometry(self.hwnd)
            if client is None:
                return None
            client_bounds = client
            window_bounds = (
                int(window_rect.left), int(window_rect.top),
                int(window_rect.right - window_rect.left), int(window_rect.bottom - window_rect.top),
            )
            chosen = choose_capture_bounds(frame_width, frame_height, client_bounds, window_bounds)
            return crop_rect_for_region(region, (frame_width, frame_height), chosen)
        except Exception:
            return None
