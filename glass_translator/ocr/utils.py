from __future__ import annotations

import json
import os
from typing import Any, MutableMapping


OCR_PROFILES = {
    "fast": {"title": "سریع", "tier": "tiny", "limit": 736, "interval_ms": 300, "stable_reads": 1},
    "balanced": {"title": "متعادل", "tier": "small", "limit": 960, "interval_ms": 450, "stable_reads": 1},
    "accurate": {"title": "دقیق", "tier": "medium", "limit": 1280, "interval_ms": 700, "stable_reads": 2},
}


def normalize_ocr_profile(profile: Any) -> str:
    """Return a supported OCR profile; invalid persisted values fall back to fast."""
    value = str(profile or "fast").strip().casefold()
    return value if value in OCR_PROFILES else "fast"


def ocr_profile_details(profile: Any) -> dict[str, Any]:
    """Return a copy of the active preset, safe for UI summaries and tests."""
    return dict(OCR_PROFILES[normalize_ocr_profile(profile)])


def recommended_ocr_threads(logical_cpus: int | None = None) -> int:
    """Conservative default for low-power CPUs while allowing larger PCs to scale."""
    count = (os.cpu_count() or 4) if logical_cpus is None else logical_cpus
    try:
        count = max(1, int(count))
    except (TypeError, ValueError):
        count = 4
    if count <= 4:
        return min(2, count)
    return min(4, max(2, count // 2))


def resolve_ocr_threads(requested: Any, logical_cpus: int | None = None) -> int:
    """Resolve a safe OCR thread count without oversubscribing small CPUs."""
    try:
        requested_count = max(1, min(8, int(requested)))
    except (TypeError, ValueError):
        requested_count = 4
    if logical_cpus is None:
        logical_cpus = os.cpu_count() or requested_count
    try:
        available_count = max(1, int(logical_cpus))
    except (TypeError, ValueError):
        available_count = requested_count
    return max(1, min(requested_count, available_count, 8))


def configure_ocr_thread_environment(
    requested: Any,
    environ: MutableMapping[str, str] | None = None,
    logical_cpus: int | None = None,
) -> int:
    """Align native CPU thread pools with the OCR setting before Paddle imports.

    The previous worker forced these variables to one even when the UI selected
    multiple threads, silently defeating the user's CPU-thread setting.
    """
    target = os.environ if environ is None else environ
    thread_count = resolve_ocr_threads(requested, logical_cpus)
    value = str(thread_count)
    for variable in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "FLAGS_cpu_num_threads",
    ):
        target[variable] = value
    return thread_count


def detection_limit_for_profile(profile: str) -> int:
    """Maximum detector input side per quality profile (no upscaling).

    736 is a practical fast preset for subtitle-sized content; larger profiles
    retain more pixels for small or dense text at a higher CPU cost.
    """
    return int(ocr_profile_details(profile)["limit"])


def enqueue_fresh_frame(
    queue: Any,
    queued_bytes: list[int],
    packet: Any,
    frame_bytes: int,
    capacity: int,
    memory_limit: int,
) -> tuple[bool, int]:
    """Append a fresh frame without blocking, evicting the oldest queued frames.

    Frame queues are latency-sensitive: processing an old game frame after the
    subtitle has changed is worse than skipping an obsolete intermediate frame.
    Subtitle episodes are preserved later by the OCR/text and translation queues.
    Return (accepted, number_of_evicted_or_rejected_frames).
    """
    size = int(frame_bytes)
    max_items = max(1, int(capacity))
    max_bytes = max(1, int(memory_limit))
    if size <= 0 or size > max_bytes:
        return False, 1

    dropped = 0
    while queue and (len(queue) >= max_items or queued_bytes[0] + size > max_bytes):
        stale = queue.popleft()
        stale_frame = stale[0] if isinstance(stale, (tuple, list)) and stale else stale
        queued_bytes[0] = max(0, queued_bytes[0] - int(getattr(stale_frame, "nbytes", 0)))
        dropped += 1

    if len(queue) >= max_items or queued_bytes[0] + size > max_bytes:
        return False, dropped + 1

    queue.append(packet)
    queued_bytes[0] += size
    return True, dropped


def result_payload(item: Any) -> dict[str, Any]:
    """Normalize PaddleOCR's result wrapper and its plain-dict representation."""
    payload: Any = item
    if not isinstance(payload, dict):
        payload = getattr(item, "json", None)
        if callable(payload):
            payload = payload()
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return {}
    if not isinstance(payload, dict):
        return {}
    nested = payload.get("res")
    return nested if isinstance(nested, dict) else payload


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if hasattr(value, "tolist"):
        try:
            value = value.tolist()
        except Exception:
            return []
    return value if isinstance(value, list) else []


def _collect_text_entries(results: Any, confidence_threshold: float = 0.18) -> list[dict[str, Any]]:
    """Extract OCR text and geometry from PP-OCR result objects."""
    entries: list[dict[str, Any]] = []
    result_items = results if isinstance(results, (list, tuple)) else [results]

    for result in result_items:
        payload = result_payload(result)
        texts = as_list(payload.get("rec_texts"))
        scores = as_list(payload.get("rec_scores"))
        boxes = as_list(payload.get("rec_polys"))
        if not boxes:
            boxes = as_list(payload.get("dt_polys"))
        if not boxes:
            boxes = as_list(payload.get("rec_boxes"))

        for index, raw_text in enumerate(texts):
            text = str(raw_text or "").strip()
            if not text:
                continue
            try:
                score = float(scores[index]) if index < len(scores) else 1.0
            except (TypeError, ValueError):
                score = 0.0
            if score < confidence_threshold or index >= len(boxes):
                continue

            raw_box = as_list(boxes[index])
            points: list[tuple[float, float]] = []
            if len(raw_box) == 4 and all(isinstance(point, (list, tuple)) for point in raw_box):
                try:
                    points = [(float(point[0]), float(point[1])) for point in raw_box]
                except (TypeError, ValueError, IndexError):
                    points = []
            elif len(raw_box) >= 4:
                try:
                    x1, y1, x2, y2 = (float(value) for value in raw_box[:4])
                    points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                except (TypeError, ValueError):
                    points = []
            if not points:
                continue

            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            left, right = min(xs), max(xs)
            top, bottom = min(ys), max(ys)
            entries.append({
                "x": left,
                "y": top,
                "w": max(1.0, right - left),
                "h": max(1.0, bottom - top),
                "cy": (top + bottom) / 2.0,
                "text": text,
            })
    return entries


def _join_entries(entries: list[dict[str, Any]]) -> str:
    if not entries:
        return ""
    entries.sort(key=lambda item: (item["cy"], item["x"]))
    lines: list[list[dict[str, Any]]] = []
    for entry in entries:
        tolerance = max(8.0, entry["h"] * 0.65)
        placed = False
        for line in reversed(lines[-3:]):
            line_cy = sum(item["cy"] for item in line) / len(line)
            if abs(entry["cy"] - line_cy) <= tolerance:
                line.append(entry)
                placed = True
                break
        if not placed:
            lines.append([entry])

    lines.sort(key=lambda line: min(item["y"] for item in line))
    output: list[str] = []
    for line in lines:
        line.sort(key=lambda item: item["x"])
        line_text = " ".join(item["text"] for item in line).strip()
        if line_text:
            output.append(line_text)
    return "\n".join(output).strip()


def sort_and_join(results: Any, confidence_threshold: float = 0.18) -> str:
    """Convert PP-OCRv6 results into visually ordered subtitle lines."""
    return _join_entries(_collect_text_entries(results, confidence_threshold))


def extract_text_layout(
    results: Any,
    confidence_threshold: float = 0.18,
    coordinate_scale: float = 1.0,
) -> tuple[str, dict[str, int] | None]:
    """Return the ordered OCR text and the union rectangle in input-image pixels.

    `coordinate_scale` is the image enlargement factor applied before OCR. The
    returned box is mapped back to the original captured frame coordinates.
    """
    entries = _collect_text_entries(results, confidence_threshold)
    text = _join_entries([dict(entry) for entry in entries])
    if not entries:
        return text, None
    scale = max(0.01, float(coordinate_scale or 1.0))
    left = min(item["x"] for item in entries) / scale
    top = min(item["y"] for item in entries) / scale
    right = max(item["x"] + item["w"] for item in entries) / scale
    bottom = max(item["y"] + item["h"] for item in entries) / scale
    box = {
        "x": max(0, int(round(left))),
        "y": max(0, int(round(top))),
        "width": max(1, int(round(right - left))),
        "height": max(1, int(round(bottom - top))),
    }
    return text, box



def capture_timing_profile(
    profile: str,
    interval_ms: int,
    logical_cpus: int | None = None,
) -> tuple[float, float, float]:
    """Return OCR gaps and an adaptive capture sampling interval in seconds.

    The capture producer only needs enough samples to notice subtitle changes;
    sampling at 18+ FPS wastes CPU on low-power machines while OCR may process
    less than one frame per second. Cap the producer at ~10 FPS on <=4 logical
    CPUs and ~13 FPS on <=8 logical CPUs. OCR inference itself remains unchanged.
    """
    name = normalize_ocr_profile(profile)
    active_gap = {"fast": 0.10, "balanced": 0.16, "accurate": 0.22}[name]
    interval = max(200, int(interval_ms)) / 1000.0
    idle_gap = min(0.45, max(0.12, interval * 0.50))
    capture_gap = {"fast": 0.055, "balanced": 0.070, "accurate": 0.085}.get(name, 0.070)
    if logical_cpus is None:
        logical_cpus = os.cpu_count() or 4
    try:
        cpu_count = max(1, int(logical_cpus))
    except (TypeError, ValueError):
        cpu_count = 4
    if cpu_count <= 4:
        capture_gap = max(capture_gap, 0.100)
    elif cpu_count <= 8:
        capture_gap = max(capture_gap, 0.075)
    return active_gap, idle_gap, capture_gap


def settled_ocr_interval(profile: str, interval_ms: int) -> float:
    """Throttle OCR while the same subtitle remains visible and the scene animates."""
    name = normalize_ocr_profile(profile)
    base = {"fast": 0.34, "balanced": 0.48, "accurate": 0.62}[name]
    return min(0.75, max(base, max(200, int(interval_ms)) / 1000.0))


def frame_change_detected(
    previous: Any,
    reference: Any,
    current: Any,
    np_module: Any,
    recent_threshold: float = 0.0008,
    cumulative_threshold: float = 0.0020,
) -> bool:
    """Detect abrupt changes and gradual subtitle fades.

    `previous` is the immediately preceding thumbnail; `reference` is the last
    thumbnail delivered to OCR. Comparing against both prevents slow subtitle
    fades from being lost when each individual frame changes only a little.
    """
    if previous is None or reference is None:
        return True
    recent = frame_change_score(previous, current, np_module)
    if recent >= max(0.0, float(recent_threshold)):
        return True
    cumulative = frame_change_score(reference, current, np_module)
    return cumulative >= max(0.0, float(cumulative_threshold))


def capture_restart_backoff(restart_count: int) -> float:
    """Bounded delay between unexpected capture-producer restarts."""
    attempt = max(1, int(restart_count))
    return min(3.0, 0.25 * (2 ** min(attempt - 1, 4)))


def model_tier(profile: str) -> str:
    return str(ocr_profile_details(profile)["tier"])


def make_frame_thumbnail(shot: Any, np_module: Any, max_width: int = 128, max_height: int = 32):
    """Create a tiny BGRA-derived thumbnail without converting the full frame."""
    if isinstance(shot, np_module.ndarray):
        pixels = shot
        if pixels.ndim != 3 or pixels.shape[2] < 3:
            return None
        height, width = int(pixels.shape[0]), int(pixels.shape[1])
        pixels = pixels[:, :, :3]
    else:
        width = int(getattr(shot, "width"))
        height = int(getattr(shot, "height"))
        if width <= 0 or height <= 0:
            return None
        pixels = np_module.frombuffer(shot.bgra, dtype=np_module.uint8).reshape(height, width, 4)[:, :, :3]
    if width <= 0 or height <= 0:
        return None
    xs = np_module.linspace(0, width - 1, num=min(max_width, width), dtype=np_module.intp)
    ys = np_module.linspace(0, height - 1, num=min(max_height, height), dtype=np_module.intp)
    return pixels[ys[:, None], xs[None, :], :3].copy()


def frame_change_score(previous: Any, current: Any, np_module: Any) -> float:
    """Return the fraction (0..1) of sampled pixels that changed visibly."""
    if previous is None or current is None:
        return 1.0
    if getattr(previous, "shape", None) != getattr(current, "shape", None):
        return 1.0
    delta = np_module.abs(current.astype(np_module.int16) - previous.astype(np_module.int16))
    # A threshold of 18 also catches subtle anti-aliased glyph updates in game subtitles.
    visible_change = np_module.max(delta, axis=2) >= 18
    return float(np_module.mean(visible_change))
