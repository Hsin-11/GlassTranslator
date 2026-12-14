from __future__ import annotations

from typing import Any


def calculate_replacement_geometry(
    region: dict[str, int],
    text_box: dict[str, int],
    preferred_width: int,
    preferred_height: int,
    minimum_width: int = 80,
    minimum_height: int = 28,
    margin: int = 4,
) -> dict[str, int] | None:
    """Return a screen-space overlay rectangle centered over an OCR box.

    The box may grow horizontally to fit Persian text, but remains inside the
    selected OCR region. The height is similarly bounded to that region.
    """
    try:
        rx, ry = int(region["left"]), int(region["top"])
        rw, rh = int(region["width"]), int(region["height"])
        bx, by = int(text_box["x"]), int(text_box["y"])
        bw, bh = int(text_box["width"]), int(text_box["height"])
    except (KeyError, TypeError, ValueError):
        return None
    if min(rw, rh, bw, bh) <= 0:
        return None

    # Clamp OCR geometry to the selected frame before mapping it to desktop space.
    bx1 = max(0, min(rw, bx))
    by1 = max(0, min(rh, by))
    bx2 = max(bx1, min(rw, bx + bw))
    by2 = max(by1, min(rh, by + bh))
    if bx2 - bx1 < 2 or by2 - by1 < 2:
        return None

    max_width = max(1, rw - margin * 2)
    max_height = max(1, rh - margin * 2)
    width = min(max_width, max(bx2 - bx1 + 12, int(preferred_width), minimum_width))
    height = min(max_height, max(by2 - by1 + 10, int(preferred_height), minimum_height))

    center_x = (bx1 + bx2) / 2.0
    center_y = (by1 + by2) / 2.0
    left = int(round(rx + center_x - width / 2.0))
    top = int(round(ry + center_y - height / 2.0))
    left = max(rx + margin, min(rx + rw - margin - width, left))
    top = max(ry + margin, min(ry + rh - margin - height, top))
    return {"left": left, "top": top, "width": width, "height": height}


def rects_close(first: dict[str, Any] | None, second: dict[str, Any] | None, threshold: int = 7) -> bool:
    if first is None or second is None:
        return first is second
    keys = ("x", "y", "width", "height")
    try:
        return all(abs(int(first[key]) - int(second[key])) <= threshold for key in keys)
    except (KeyError, TypeError, ValueError):
        return False
