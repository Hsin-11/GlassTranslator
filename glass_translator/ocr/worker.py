from __future__ import annotations

import gc
import os
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal

from glass_translator.core.overlay_geometry import rects_close
from glass_translator.config import BASE_DIR
from glass_translator.ocr.utils import (
    extract_text_layout,
    frame_change_detected,
    make_frame_thumbnail,
    model_tier,
    sort_and_join,
    capture_timing_profile,
    settled_ocr_interval,
    capture_restart_backoff,
    enqueue_fresh_frame,
    resolve_ocr_threads,
    configure_ocr_thread_environment,
    detection_limit_for_profile,
    normalize_ocr_profile,
    ocr_profile_details,
)


class OCRWorker(QThread):
    # text, OCR box in the captured region, desktop-space region used for this frame
    text_detected = Signal(str, object, object)
    subtitle_cleared = Signal()
    status_changed = Signal(str)
    capture_backend_changed = Signal(str)
    fatal_error = Signal(str)

    MODEL_IDLE_UNLOAD_SECONDS = 180.0

    def __init__(self, region: dict[str, int], settings: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.settings = settings.copy()
        self._region = region.copy() if region else None
        self._anchor = None
        self._state_lock = threading.Lock()
        self._wake_event = threading.Event()
        self._capture_state_event = threading.Event()
        self._active_event = threading.Event()
        self._shutdown_event = threading.Event()
        self._generation = 0
        self.capture_backend = "mss"

    @property
    def is_active(self) -> bool:
        return self._active_event.is_set() and not self._shutdown_event.is_set()

    @property
    def is_shutting_down(self) -> bool:
        return self._shutdown_event.is_set()

    def activate(self, region: dict[str, int], anchor=None) -> None:
        with self._state_lock:
            self._region = region.copy() if region else None
            self._anchor = anchor
            self._generation += 1
        self._active_event.set()
        self._wake_event.set()
        self._capture_state_event.set()

    def deactivate(self) -> None:
        with self._state_lock:
            self._region = None
            self._anchor = None
            self._generation += 1
        self._active_event.clear()
        self._wake_event.set()
        self._capture_state_event.set()

    def set_region(self, region: dict[str, int] | None) -> None:
        with self._state_lock:
            self._region = region.copy() if region else None
        self._wake_event.set()
        self._capture_state_event.set()

    def shutdown(self) -> None:
        self._shutdown_event.set()
        self._active_event.set()
        self._wake_event.set()
        # Wake the capture producer if it is waiting for a target-window event.
        self._capture_state_event.set()

    def stop(self) -> None:
        """Compatibility alias for callers that expect a terminating stop()."""
        self.shutdown()

    def _snapshot(self) -> tuple[dict[str, int] | None, Any, int]:
        with self._state_lock:
            region = self._region.copy() if self._region else None
            anchor = self._anchor
            generation = self._generation
        return region, anchor, generation

    @staticmethod
    def _sort_and_join(results: Any, confidence_threshold: float = 0.18) -> str:
        return sort_and_join(results, confidence_threshold)

    @staticmethod
    def _normalize(text: str) -> str:
        return " ".join(text.lower().split()).strip()

    @staticmethod
    def _model_tier(profile: str) -> str:
        return model_tier(profile)

    @staticmethod
    def _select_device() -> str:
        try:
            import paddle
            if paddle.is_compiled_with_cuda():
                try:
                    if paddle.device.cuda.device_count() > 0:
                        return "gpu:0"
                except Exception:
                    return "gpu:0"
        except Exception:
            pass
        return "cpu"

    def _create_ocr(self, profile: str):
        from paddleocr import PaddleOCR
        from glass_translator.ocr.models import resolve_profile_models

        tier = self._model_tier(profile)
        detector_dir, recognizer_dir = resolve_profile_models(profile)
        options = {
            "lang": "en",
            "ocr_version": "PP-OCRv6",
            "text_detection_model_name": f"PP-OCRv6_{tier}_det",
            "text_detection_model_dir": str(detector_dir),
            "text_recognition_model_name": f"PP-OCRv6_{tier}_rec",
            "text_recognition_model_dir": str(recognizer_dir),
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
            # Keep the inference runtime, OpenMP and BLAS thread pools aligned.
            "cpu_threads": resolve_ocr_threads(self.settings.get("ocr_cpu_threads", 4)),
            "enable_mkldnn": True,
            # Retain more optimized primitives for recurring game-frame shapes.
            "mkldnn_cache_capacity": 10,
            # Avoid processing oversized screen captures at full detector scale.
            # `max` caps the long edge without enlarging small subtitle regions.
            "text_det_limit_side_len": detection_limit_for_profile(profile),
            "text_det_limit_type": "max",
        }
        device = self._select_device()
        self.status_changed.emit(
            f"بارگذاری PaddleOCR · PP-OCRv6 {tier} · {'GPU' if device.startswith('gpu') else 'CPU'}"
        )
        try:
            return PaddleOCR(device=device, **options), device
        except Exception as exc:
            if not device.startswith("gpu"):
                raise
            self.status_changed.emit(f"راه‌اندازی GPU ناموفق بود؛ تلاش مجدد روی CPU: {exc}")
            return PaddleOCR(device="cpu", **options), "cpu"

    @staticmethod
    def _image_for_ocr(shot: Any, np: Any):
        if isinstance(shot, np.ndarray):
            # WGCapture returns RGB; PaddleOCR expects BGR.
            return np.ascontiguousarray(shot[:, :, :3][:, :, ::-1])
        image = np.frombuffer(shot.rgb, dtype=np.uint8).reshape((shot.height, shot.width, 3))
        return image[:, :, ::-1].copy()

    def _open_window_capture(self, anchor):
        if anchor is None:
            return None
        try:
            from wgcapture import Capturer
            capture = Capturer(int(anchor.hwnd), cursor=False, border=False)
            return capture
        except Exception as exc:
            self.status_changed.emit(f"Windows Graphics Capture در دسترس نیست؛ استفاده از MSS: {exc}")
            return None

    def _run_capture_session(self, reader: Any, np: Any, mss_module: Any) -> None:
        """Capture on a lightweight producer thread; run PaddleOCR on this worker thread.

        Capture and OCR are independent. Recent changed frames enter a short FIFO.
        If inference falls behind, stale queued frames are evicted so the worker stays
        near real time; recognized dialogue order is preserved by the translation FIFO.
        """
        from collections import deque

        # Keep a short FIFO of recent frames. If OCR falls behind, discard the
        # oldest pending frame instead of blocking Capture and building latency.
        # Dialogue order is preserved later by the independent translation FIFO.
        queue_capacity = max(2, min(6, int(self.settings.get("capture_queue_capacity", 3))))
        queue_memory_limit = 32 * 1024 * 1024
        frames = deque()
        queued_bytes = [0]
        frame_condition = threading.Condition()
        producer_stop = threading.Event()
        producer_state = {
            "error": "", "dropped": 0, "subtitle_active": False, "consecutive_errors": 0,
            "captured": 0, "capture_stats_at": time.monotonic(),
            "ocr_ms_total": 0.0, "ocr_count": 0, "last_input_size": "نامشخص",
        }

        profile = normalize_ocr_profile(self.settings.get("quality_profile", "fast"))
        interval_ms = max(200, int(self.settings.get("scan_interval_ms", 400)))
        active_ocr_gap, idle_ocr_gap, mss_capture_interval = capture_timing_profile(
            profile, interval_ms, logical_cpus=os.cpu_count() or 4
        )
        stable_ocr_gap = settled_ocr_interval(profile, interval_ms)
        # A small change threshold catches short subtitle transitions without
        # running OCR on every captured frame. The producer samples independently.
        change_threshold = 0.0010
        needed_stable_reads = max(1, min(3, int(self.settings.get("stable_reads", 1))))
        empty_reads_to_clear = max(2, needed_stable_reads)

        def enqueue_frame(frame: Any, region: dict[str, int], generation: int, captured_at: float) -> None:
            frame_bytes = int(getattr(frame, "nbytes", 0))
            packet = (frame, region.copy(), generation, captured_at)
            if frame_bytes <= 0 or frame_bytes > queue_memory_limit:
                producer_state["dropped"] += 1
                return
            with frame_condition:
                if producer_stop.is_set() or not self._active_event.is_set() or self._shutdown_event.is_set():
                    return
                if self._snapshot()[2] != generation:
                    return
                accepted, dropped = enqueue_fresh_frame(
                    frames, queued_bytes, packet, frame_bytes,
                    queue_capacity, queue_memory_limit,
                )
                producer_state["dropped"] += dropped
                if accepted:
                    frame_condition.notify_all()

        def capture_producer() -> None:
            """Owns MSS/WGC objects and continuously collects changed frames."""
            window_capture = None
            current_anchor = None
            current_generation = -1
            current_region = None
            previous_thumbnail = None
            reference_thumbnail = None
            first_wgc_frame = True
            last_backend = None
            wgc_attempted_generation = -1
            last_enqueued_at = 0.0
            try:
                with mss_module.mss() as screen_capture:
                    while not producer_stop.is_set() and self._active_event.is_set() and not self._shutdown_event.is_set():
                        loop_started_at = time.monotonic()
                        region, anchor, generation = self._snapshot()

                        if generation != current_generation or anchor is not current_anchor:
                            if window_capture is not None:
                                try:
                                    window_capture.close()
                                except Exception:
                                    pass
                                window_capture = None
                            current_generation = generation
                            current_anchor = anchor
                            current_region = None
                            previous_thumbnail = None
                            reference_thumbnail = None
                            first_wgc_frame = True
                            wgc_attempted_generation = -1
                            last_enqueued_at = 0.0
                            with frame_condition:
                                frames.clear()
                                queued_bytes[0] = 0

                        if not region:
                            if window_capture is not None:
                                try:
                                    window_capture.close()
                                except Exception:
                                    pass
                                window_capture = None
                            # Recreate WGC on resume; a closed capture session cannot be reused.
                            wgc_attempted_generation = -1
                            if last_backend != "paused":
                                last_backend = "paused"
                                self.capture_backend = "paused"
                                self.capture_backend_changed.emit("paused")
                                self.status_changed.emit("پنجره بازی غیرفعال است · دریافت فریم متوقف شد")
                            self._capture_state_event.clear()
                            # Avoid a lost wake-up if the target region changed just before clear().
                            latest_region, _latest_anchor, _latest_generation = self._snapshot()
                            if not latest_region and self._active_event.is_set() and not producer_stop.is_set():
                                self._capture_state_event.wait()
                            continue

                        if anchor is not None and window_capture is None and wgc_attempted_generation != generation:
                            window_capture = self._open_window_capture(anchor)
                            wgc_attempted_generation = generation
                            first_wgc_frame = True

                        if current_region != region:
                            current_region = region.copy()
                            previous_thumbnail = None
                            reference_thumbnail = None
                            last_enqueued_at = 0.0
                            with frame_condition:
                                frames.clear()
                                queued_bytes[0] = 0

                        frame_acquired = False
                        try:
                            if window_capture is not None and anchor is not None:
                                try:
                                    shot = window_capture.grab(
                                        timeout=1.2 if first_wgc_frame else 0.22,
                                        new_frame=not first_wgc_frame,
                                        format="rgb",
                                    )
                                except Exception as capture_exc:
                                    if "timeout" in type(capture_exc).__name__.casefold():
                                        first_wgc_frame = False
                                        continue
                                    raise
                                first_wgc_frame = False
                                if shot is None or getattr(shot, "size", 0) == 0:
                                    continue
                                frame_h, frame_w = int(shot.shape[0]), int(shot.shape[1])
                                crop = anchor.capture_crop(frame_w, frame_h, region)
                                if crop is None:
                                    raise RuntimeError("مختصات محدوده در فریم WGC قابل تطبیق نیست")
                                crop_x, crop_y, crop_w, crop_h = crop
                                cropped = shot[crop_y:crop_y + crop_h, crop_x:crop_x + crop_w, :3]
                                if cropped.size == 0:
                                    raise RuntimeError("فریم WGC پس از برش خالی است")
                                # Use a view for change detection; allocate a full frame
                                # copy only when OCR actually needs this snapshot.
                                frame_view = cropped
                                frame_acquired = True
                                backend = "wgc"
                            else:
                                shot = screen_capture.grab(region)
                                frame_view = np.frombuffer(shot.rgb, dtype=np.uint8).reshape(
                                    (shot.height, shot.width, 3)
                                )
                                frame_acquired = True
                                backend = "mss"

                            producer_state["consecutive_errors"] = 0
                            producer_state["captured"] += 1
                            if backend != last_backend:
                                last_backend = backend
                                self.capture_backend = backend
                                self.capture_backend_changed.emit(backend)
                                self.status_changed.emit(
                                    "دریافت تصویر مستقیم از پنجره بازی فعال است" if backend == "wgc"
                                    else "دریافت تصویر با MSS فعال است"
                                )

                            thumbnail = make_frame_thumbnail(frame_view, np, max_width=192, max_height=48)
                            changed = frame_change_detected(
                                previous_thumbnail, reference_thumbnail, thumbnail, np,
                                recent_threshold=change_threshold, cumulative_threshold=0.0020,
                            )
                            # `previous_thumbnail` catches sudden changes; the reference
                            # thumbnail accumulates slow fades until they are OCR-visible.
                            previous_thumbnail = thumbnail
                            captured_at = time.monotonic()
                            # When a subtitle is on screen, periodically submit the newest
                            # frame even if the tiny thumbnail missed a subtle glyph update.
                            # OCR's own stable-text throttle keeps this bounded.
                            force_subtitle_refresh = (
                                producer_state["subtitle_active"]
                                and captured_at - last_enqueued_at >= max(0.65, stable_ocr_gap)
                            )
                            if changed or force_subtitle_refresh:
                                reference_thumbnail = thumbnail
                                frame = np.ascontiguousarray(frame_view).copy()
                                enqueue_frame(frame, region, generation, captured_at)
                                last_enqueued_at = captured_at

                            # Cap both backends to the selected sampling rate. WGC otherwise
                            # returns every compositor frame (often 60+ FPS) even though OCR
                            # cannot consume that rate; MSS waits a full interval after grab.
                            elapsed = time.monotonic() - loop_started_at
                            # Use a target loop interval for both backends. MSS used
                            # to sleep the full interval *after* grab(), unintentionally
                            # reducing its actual sampling rate below the configured cap.
                            wait_for = max(0.0, mss_capture_interval - elapsed)
                            if wait_for > 0:
                                producer_stop.wait(wait_for)
                        except Exception as exc:
                            if window_capture is not None and not frame_acquired:
                                try:
                                    window_capture.close()
                                except Exception:
                                    pass
                                window_capture = None
                                first_wgc_frame = True
                                wgc_attempted_generation = generation
                                last_backend = None
                                self.capture_backend = "mss"
                                self.capture_backend_changed.emit("mss")
                                self.status_changed.emit(f"WGC ناموفق بود؛ بازگشت به MSS: {exc}")
                            else:
                                consecutive_errors = int(producer_state.get("consecutive_errors", 0)) + 1
                                producer_state["consecutive_errors"] = consecutive_errors
                                producer_state["error"] = str(exc)
                                if consecutive_errors == 1 or consecutive_errors % 5 == 0:
                                    self.status_changed.emit(f"خطای دریافت تصویر ({consecutive_errors}): {exc}")
                                if consecutive_errors >= 8:
                                    raise RuntimeError(
                                        f"دریافت تصویر پس از {consecutive_errors} تلاش ناموفق متوقف شد: {exc}"
                                    ) from exc
                                producer_stop.wait(0.18)
            except Exception as exc:
                producer_state["error"] = str(exc)
                self.status_changed.emit(f"خطای سرویس Capture: {exc}")
            finally:
                if window_capture is not None:
                    try:
                        window_capture.close()
                    except Exception:
                        pass
                with frame_condition:
                    frame_condition.notify_all()

        producer: threading.Thread | None = None
        producer_restart_count = 0

        def start_capture_producer(restarting: bool = False) -> None:
            nonlocal producer
            producer_state["error"] = ""
            producer = threading.Thread(
                target=capture_producer,
                name="GlassCaptureProducer",
                daemon=True,
            )
            producer.start()
            if restarting:
                self.status_changed.emit("سرویس دریافت تصویر خودکار بازیابی شد · OCR بدون توقف ادامه دارد")

        start_capture_producer()

        last_candidate = ""
        stable_count = 0
        last_emitted = ""
        last_emitted_box = None
        last_emitted_region = None
        empty_count = 0
        last_ocr_at = 0.0
        last_frame_packet = None
        confirmation_due: float | None = None
        active_generation = -1
        last_lag_warning_at = 0.0

        try:
            self.status_changed.emit("OCR فعال · دریافت فریم مستقل از پردازش مدل")
            while self._active_event.is_set() and not self._shutdown_event.is_set():
                packet = None
                with frame_condition:
                    while self._active_event.is_set() and not self._shutdown_event.is_set():
                        now = time.monotonic()
                        if frames:
                            if last_candidate and last_candidate != last_emitted:
                                gap = active_ocr_gap
                            elif last_emitted:
                                gap = stable_ocr_gap
                            else:
                                gap = idle_ocr_gap
                            remaining = max(0.0, gap - (now - last_ocr_at)) if last_ocr_at else 0.0
                            if remaining <= 0:
                                packet = frames.popleft()
                                queued_bytes[0] = max(0, queued_bytes[0] - int(getattr(packet[0], "nbytes", 0)))
                                frame_condition.notify_all()
                                break
                            frame_condition.wait(min(remaining, 0.20))
                            continue
                        if producer is None or not producer.is_alive():
                            break
                        if confirmation_due is not None and now >= confirmation_due and last_frame_packet is not None:
                            packet = last_frame_packet
                            break
                        timeout = 0.25
                        if confirmation_due is not None:
                            timeout = max(0.01, min(timeout, confirmation_due - now))
                        frame_condition.wait(timeout)
                    if not self._active_event.is_set() or self._shutdown_event.is_set():
                        break

                # The producer owns MSS/WGC resources. If it exits unexpectedly,
                # the OCR consumer used to wait forever on an empty queue. Restart
                # it here with bounded backoff; never require F10/F11 to recover.
                if (producer is None or not producer.is_alive()) and packet is None:
                    producer_restart_count += 1
                    error = str(producer_state.get("error") or "پایان غیرمنتظره رشته دریافت تصویر (Capture)")
                    # Any frames accepted before the producer exited are consumed
                    # before reaching this branch; preserve OCR state across restart.
                    last_frame_packet = None
                    confirmation_due = None
                    last_ocr_at = 0.0
                    delay = capture_restart_backoff(producer_restart_count)
                    self.status_changed.emit(
                        f"بازیابی خودکار Capture · تلاش {producer_restart_count} · {error}"
                    )
                    self._wake_event.wait(delay)
                    if not self._active_event.is_set() or self._shutdown_event.is_set() or producer_stop.is_set():
                        break
                    self._wake_event.clear()
                    start_capture_producer(restarting=True)
                    continue

                if packet is None:
                    continue

                frame, region, generation, captured_at = packet
                queue_age = max(0.0, time.monotonic() - captured_at)
                now = time.monotonic()
                if queue_age >= 0.85 and now - last_lag_warning_at >= 3.0:
                    last_lag_warning_at = now
                    self.status_changed.emit(
                        f"OCR از تصویر عقب افتاده است · تأخیر {queue_age:.1f} ثانیه؛ "
                        "فریم‌های قدیمی برای حفظ زمان واقعی جایگزین می‌شوند"
                    )
                if generation != active_generation:
                    active_generation = generation
                    producer_state["subtitle_active"] = False
                    last_candidate = ""
                    stable_count = 0
                    last_emitted = ""
                    last_emitted_box = None
                    last_emitted_region = None
                    empty_count = 0
                    last_ocr_at = 0.0
                    confirmation_due = None
                    last_frame_packet = None
                    self.subtitle_cleared.emit()

                last_frame_packet = packet
                confirmation_due = None
                last_ocr_at = time.monotonic()

                image_array = self._image_for_ocr(frame, np)
                producer_state["last_input_size"] = f"{image_array.shape[1]}×{image_array.shape[0]}"
                scale = 1.0
                if profile == "accurate" and min(image_array.shape[:2]) < 260:
                    scale = min(1.4, 2400 / max(image_array.shape[:2]))
                    if scale > 1.05:
                        import cv2
                        image_array = cv2.resize(
                            image_array, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
                        )

                try:
                    ocr_started_at = time.monotonic()
                    results = reader.predict(image_array)
                    ocr_elapsed_ms = (time.monotonic() - ocr_started_at) * 1000.0
                    producer_state["ocr_ms_total"] += ocr_elapsed_ms
                    producer_state["ocr_count"] += 1
                    text, text_box = extract_text_layout(results, coordinate_scale=scale)
                    normalized = self._normalize(text)
                    stats_now = time.monotonic()
                    stats_elapsed = stats_now - float(producer_state["capture_stats_at"])
                    if stats_elapsed >= 5.0:
                        capture_fps = float(producer_state["captured"]) / max(0.1, stats_elapsed)
                        average_ocr_ms = float(producer_state["ocr_ms_total"]) / max(
                            1, int(producer_state["ocr_count"])
                        )
                        ocr_fps = float(producer_state["ocr_count"]) / max(0.1, stats_elapsed)
                        with frame_condition:
                            pending_frames = len(frames)
                        self.status_changed.emit(
                            f"کارایی زنده · Capture {capture_fps:.1f} FPS · "
                            f"OCR {ocr_fps:.1f} FPS / {average_ocr_ms:.0f} ms · "
                            f"ورودی {producer_state['last_input_size']} · صف فریم {pending_frames} · "
                            f"فریم حذف‌شده از صف {producer_state['dropped']}"
                        )
                        producer_state["dropped"] = 0
                        producer_state["captured"] = 0
                        producer_state["capture_stats_at"] = stats_now
                        producer_state["ocr_ms_total"] = 0.0
                        producer_state["ocr_count"] = 0
                except Exception as exc:
                    self.status_changed.emit(f"خطا هنگام اجرای OCR: {type(exc).__name__}: {exc}")
                    continue

                if not normalized:
                    last_candidate = ""
                    stable_count = 0
                    empty_count += 1
                    if last_emitted and empty_count < empty_reads_to_clear:
                        confirmation_due = time.monotonic() + active_ocr_gap
                    elif last_emitted and empty_count >= empty_reads_to_clear:
                        last_emitted = ""
                        producer_state["subtitle_active"] = False
                        last_emitted_box = None
                        last_emitted_region = None
                        empty_count = 0
                        self.subtitle_cleared.emit()
                    continue

                empty_count = 0
                producer_state["subtitle_active"] = True
                if normalized == last_candidate:
                    stable_count += 1
                else:
                    last_candidate = normalized
                    stable_count = 1

                if stable_count < needed_stable_reads:
                    confirmation_due = time.monotonic() + active_ocr_gap
                    continue

                box_changed = not rects_close(last_emitted_box, text_box, threshold=7)
                region_changed = last_emitted_region != region
                if normalized != last_emitted or box_changed or region_changed:
                    last_emitted = normalized
                    last_emitted_box = dict(text_box) if text_box else None
                    last_emitted_region = region.copy()
                    self.text_detected.emit(text, text_box or {}, region.copy())

            
        finally:
            producer_stop.set()
            self._capture_state_event.set()
            with frame_condition:
                frame_condition.notify_all()
            if producer is not None:
                producer.join(timeout=2.0)
            if producer_state["dropped"]:
                self.status_changed.emit(
                    f"{producer_state['dropped']} فریم به‌دلیل عبور از سقف حافظه پذیرفته نشد"
                )

    def run(self) -> None:
        # Do this before importing Paddle/PaddleOCR: the old code forced every
        # native thread pool to one, even when the user selected 2–8 CPU threads.
        ocr_threads = configure_ocr_thread_environment(
            self.settings.get("ocr_cpu_threads", 4)
        )

        try:
            import numpy as np
            import mss
            from paddleocr import PaddleOCR  # noqa: F401 - explicit dependency check
        except ImportError as exc:
            self.fatal_error.emit(
                "وابستگی OCR نصب نیست. فایل setup_windows.bat را اجرا کن. "
                f"جزئیات: {exc}"
            )
            return

        profile = normalize_ocr_profile(self.settings.get("quality_profile", "fast"))
        reader = None
        last_inactive_at = time.monotonic()
        try:
            idle_unload_seconds = max(15.0, float(
                self.settings.get("ocr_idle_unload_seconds", self.MODEL_IDLE_UNLOAD_SECONDS)
            ))
            while not self._shutdown_event.is_set():
                if not self._active_event.is_set():
                    # Wait on an event, not a polling timer. With a loaded model,
                    # the timeout is only the remaining idle-retention period.
                    self._wake_event.clear()
                    if self._active_event.is_set() or self._shutdown_event.is_set():
                        continue
                    timeout = None if reader is None else max(0.0, idle_unload_seconds - (time.monotonic() - last_inactive_at))
                    signalled = self._wake_event.wait(timeout)
                    if self._shutdown_event.is_set():
                        break
                    if self._active_event.is_set():
                        continue
                    if reader is not None and not signalled and time.monotonic() - last_inactive_at >= idle_unload_seconds:
                        reader = None
                        gc.collect()
                        self.status_changed.emit("مدل OCR پس از بی‌کاری آزاد شد · آماده‌باش")
                    continue

                self._wake_event.clear()
                if self._shutdown_event.is_set():
                    break
                if reader is None:
                    details = ocr_profile_details(profile)
                    tier_label = {"tiny": "Tiny", "small": "Small", "medium": "Medium"}[details["tier"]]
                    self.status_changed.emit(
                        f"بارگذاری OCR · پروفایل {details['title']} · مدل {tier_label} · "
                        f"حداکثر ضلع {details['limit']}px · {ocr_threads} رشته پردازشی"
                    )
                    try:
                        reader, _device = self._create_ocr(profile)
                    except Exception as exc:
                        # Keep the full chained PaddleX/PaddleOCR traceback. The
                        # top-level RuntimeError intentionally hides the original
                        # DependencyError unless its __cause__ is preserved.
                        log_path = Path(BASE_DIR) / "logs" / "ocr_startup.log"
                        try:
                            log_path.parent.mkdir(parents=True, exist_ok=True)
                            with log_path.open("a", encoding="utf-8") as handle:
                                handle.write(
                                    f"\n[{datetime.now(timezone.utc).isoformat()}] "
                                    "PaddleOCR pipeline initialization failed\n"
                                )
                                handle.write(traceback.format_exc())
                                handle.write("\n")
                        except OSError:
                            log_path = Path("logs") / "ocr_startup.log"
                        self.fatal_error.emit(
                            "راه‌اندازی PaddleOCR/PP-OCRv6 ناموفق بود. بسته باید مدل‌های محلی Tiny، Small و Medium را داشته باشد؛ "
                            "هیچ دانلود خودکاری هنگام اجرای برنامه انجام نمی‌شود. علت دقیق در گزارش فنی ثبت شده است. "
                            f"جزئیات: {type(exc).__name__}: {exc}\nگزارش: {log_path}"
                        )
                        self._shutdown_event.set()
                        break
                    self.status_changed.emit(
                        f"OCR آماده است · پروفایل {details['title']} · مدل {tier_label} · "
                        f"{ocr_threads} رشته پردازشی · حداکثر ضلع ورودی {details['limit']}px"
                    )
                if not self._active_event.is_set():
                    last_inactive_at = time.monotonic()
                    continue
                self._run_capture_session(reader, np, mss)
                if not self._active_event.is_set():
                    last_inactive_at = time.monotonic()
        finally:
            reader = None
            gc.collect()
            self.status_changed.emit("سرویس OCR بسته شد")
