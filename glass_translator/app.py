from __future__ import annotations

import sys
import re
import json
import hashlib
import time
import threading
import traceback
from datetime import datetime
from typing import Any
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QThread, Signal, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMessageBox

<<<<<<< HEAD
from glass_translator.config import (
    BASE_DIR, MODE_NAMES, THEMES, ensure_app_dir, load_settings, normalize_glossary, save_settings,
)
=======
from glass_translator.config import MODE_NAMES, THEMES, load_settings, save_settings, ensure_app_dir
>>>>>>> c80c0a6b09695db6e73a37ea0a28dca90a0e2289
from glass_translator.version import application_version
from glass_translator.core.history import HistoryManager
from glass_translator.core.caption_hold import CaptionHoldState
from glass_translator.ocr.worker import OCRWorker
from glass_translator.ocr.utils import ocr_profile_details
from glass_translator.translation.router import TranslationError, translate_text
from glass_translator.translation.knowledge import (
    MemoryEntry, TranslationKnowledgeLayer, glossary_fingerprint,
)
from glass_translator.core.translation_buffer import (
    FIFOTranslationBuffer,
    TranslationDisplayItem,
    TranslationDisplayQueue,
    TranslationJob,
)
from glass_translator.core.subtitle_stabilizer import SubtitlePatternTracker
from glass_translator.ui.main_window import FloatingToolbar, HistoryDialog, RegionSelector, SettingsDialog, StatusLogDialog
from glass_translator.overlay.text_replacement import TextReplacementOverlay
from glass_translator.core.window_tracking import WindowRegionAnchor
from glass_translator.platform.global_hotkey import WindowsGlobalHotkey
from glass_translator.platform.win32_window_utils import exclude_window_from_capture


def app_resource_path(relative_path: str) -> Path:
    """Resolve bundled resources in source and PyInstaller builds."""
    frozen_root = getattr(sys, "_MEIPASS", None)
    base = Path(frozen_root) if frozen_root else Path(__file__).resolve().parents[1]
    return base / relative_path


def apply_application_palette(app: QApplication, settings: dict[str, Any] | None = None) -> None:
    """Apply one consistent light/dark palette to native Qt controls and menus."""
    from PySide6.QtGui import QPalette, QColor

    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    selected_theme = (settings or {}).get("theme", "روشن")
    theme = THEMES.get(selected_theme, THEMES["روشن"])
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(theme["background"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(theme["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(theme.get("input", theme["panel"])))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(theme["background"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(theme["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(theme["panel"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(theme["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(theme["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(theme.get("on_accent", "#FFFFFF")))
    palette.setColor(QPalette.ColorRole.Mid, QColor(theme["border"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme["muted"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(theme["muted"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(theme["muted"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(theme["muted"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(theme["panel"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(theme["text"]))
    app.setPalette(palette)
    # Native controls and message boxes inherit the same theme as custom windows.
    app.setStyleSheet(f"""
        QMessageBox {{ background: {theme['background']}; color: {theme['text']}; }}
        QMessageBox QLabel {{ color: {theme['text']}; qproperty-alignment: AlignRight | AlignVCenter; }}
        QMenu {{ background: {theme['panel']}; color: {theme['text']}; border: 1px solid {theme['border']};
            border-radius: 10px; padding: 6px; }}
        QMenu::item {{ padding: 8px 26px; border-radius: 6px; margin: 2px 3px; }}
        QMenu::item:selected {{ background: {theme['accent_soft']}; color: {theme['accent']}; }}
        QMenu::separator {{ height: 1px; background: {theme['border']}; margin: 5px 10px; }}
        QMessageBox QPushButton {{ background: {theme['panel']}; color: {theme['text']};
            border: 1px solid {theme['border']}; border-radius: 10px; padding: 8px 15px; font-weight: 700; }}
        QMessageBox QPushButton:hover {{ background: {theme['accent_soft']}; color: {theme['accent']}; border-color: {theme['focus']}; }}
    """)


def configure_application_appearance(app: QApplication, settings: dict[str, Any] | None = None) -> str:
    """Configure Persian-first RTL appearance using fonts installed on the system."""
    apply_application_palette(app, settings)
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    # Fonts are intentionally not bundled with the application.  Qt exposes
    # fonts installed for the current Windows user or system, so a separately
    # installed Persian family is picked up on the next application launch.
    font_database = QFontDatabase()
    available_families = list(font_database.families())
    preferred_tokens = ("iransansx", "iransansweb", "iransans", "vazirmatn", "vazir")

    def normalized(name: str) -> str:
        return "".join(ch for ch in name.casefold() if ch.isalnum())

    font_family = ""
    for token in preferred_tokens:
        match = next((family for family in available_families if token in normalized(family)), None)
        if match:
            font_family = match
            break
    if not font_family:
        font_family = next((family for family in available_families if normalized(family) == "tahoma"), "")
    if not font_family:
        font_family = next((family for family in available_families if normalized(family) == "segoeui"), "Segoe UI")

    app.setFont(QFont(font_family, 10))
    return font_family


def enable_windows_dpi_awareness() -> None:
    """Keep mouse-selected region coordinates aligned with physical screenshots on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        # PER_MONITOR_AWARE_V2. Older Windows versions may not support this call.
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


class TranslationThread(QThread):
    result_ready = Signal(str, str, str, str, int)
    # original, translated-or-error, mode, error flag, request id

    def __init__(
        self,
        original: str,
        settings: dict[str, Any],
        context: str = "",
        request_id: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.original = original
        self.settings = settings.copy()
        self.context = context
        self.request_id = int(request_id)

    def run(self) -> None:
        mode = str(self.settings.get("mode", "local"))
        try:
            result = translate_text(self.original, self.settings, self.context)
            self.result_ready.emit(self.original, result, mode, "", self.request_id)
        except TranslationError as exc:
            self.result_ready.emit(self.original, str(exc), mode, "error", self.request_id)
        except Exception as exc:
            self.result_ready.emit(self.original, f"خطای پیش‌بینی‌نشده هنگام ترجمه: {exc}", mode, "error", self.request_id)


class NLLBDownloadThread(QThread):
    progress = Signal(int, int, str)
    result_ready = Signal(str, bool)

    def __init__(self, profile: str = "fast", parent=None) -> None:
        super().__init__(parent)
        self.profile = str(profile or "fast").strip().lower()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            from glass_translator.translation.nllb_model import download_nllb_model

            path = download_nllb_model(
                progress=lambda done, total, name: self.progress.emit(done, total, name),
                cancel_event=self.cancel_event,
                profile=self.profile,
            )
            tier = "Quality 1.3B" if self.profile == "quality" else "Fast 600M"
            self.result_ready.emit(f"مدل NLLB {tier} با موفقیت نصب شد: {path}", True)
        except Exception as exc:
            self.result_ready.emit(f"دریافت مدل NLLB ناموفق بود: {exc}", False)


class ConnectionTestThread(QThread):
    result_ready = Signal(str, bool)

    def __init__(self, settings: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.settings = settings.copy()

    def run(self) -> None:
        mode = str(self.settings.get("mode", "local"))
        try:
            sample = translate_text("Hello. This is a short connection test.", self.settings)
            self.result_ready.emit(
                f"اتصال {MODE_NAMES.get(mode, mode)} برقرار است. نمونه ترجمه: {sample}", True
            )
        except TranslationError as exc:
            self.result_ready.emit(str(exc), False)
        except Exception as exc:
            self.result_ready.emit(f"آزمایش اتصال ناموفق بود: {exc}", False)


class AppController(QObject):
    # Coalesce rapidly changing OCR snapshots before submitting work to a model.
    TRANSLATION_DEBOUNCE_MS = 320
    TRANSLATION_MAX_WAIT_MS = 1350

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.settings = load_settings()
        ensure_app_dir()
        self.history = HistoryManager(bool(self.settings.get("history_persistent", False)))
        self.toolbar = FloatingToolbar(self.settings)
        self.text_replacement_overlay = TextReplacementOverlay(self.settings)
        self.status_log_entries: list[tuple[str, str]] = []
        self.status_log_dialog: StatusLogDialog | None = None
        self.current_status = "آماده‌باش"
        self.region_selector: RegionSelector | None = None
        self.region: dict[str, int] | None = self._valid_region(self.settings.get("region"))
        self.active_region: dict[str, int] | None = self.region.copy() if self.region else None
        self.window_anchor: WindowRegionAnchor | None = None
        self._pending_region_selection: dict[str, int] | None = None
        self._start_after_region_selection = False
        self.follow_target_window = bool(self.settings.get("follow_target_window", True))
        self.replace_overlay_enabled = bool(self.settings.get("replace_text_overlay", True))
        self.current_subtitle_text = ""
        self.current_subtitle_box: dict[str, int] | None = None
        self.current_subtitle_region: dict[str, int] | None = None
        self.current_translation_text = ""
        self._capture_overlay_warning_shown = False
        self.target_window_timer = QTimer(self)
        self.target_window_timer.setInterval(250)
        self.target_window_timer.timeout.connect(self._refresh_target_window_region)
        self.ocr_worker: OCRWorker | None = None
        self.ocr_workers: list[OCRWorker] = []
        self.translation_threads: list[TranslationThread] = []
        self.connection_test_threads: list[ConnectionTestThread] = []
        self.nllb_download_threads: list[NLLBDownloadThread] = []
        self.translation_busy = False
        # Bounded FIFO: one slot per independent subtitle episode, not per OCR fragment.
        self.pending_translation = FIFOTranslationBuffer(max_pending=128)
        # Completed translations have their own presentation queue. OCR may
        # already be reading the next subtitle while an earlier translation
        # remains visible for its configured dwell time.
        self.pending_translation_display = TranslationDisplayQueue(max_pending=128)
        self.current_display_item: TranslationDisplayItem | None = None
        self.caption_hold_state = CaptionHoldState()
        self.subtitle_clear_timer = QTimer(self)
        self.subtitle_clear_timer.setSingleShot(True)
        self.subtitle_clear_timer.setInterval(520)
        self.subtitle_clear_timer.timeout.connect(self._commit_subtitle_cleared)
        self.translation_display_timer = QTimer(self)
        self.translation_display_timer.setSingleShot(True)
        self.translation_display_timer.timeout.connect(self._advance_translation_display)
        self._translation_generation = 0
        self.subtitle_pattern_tracker = SubtitlePatternTracker()
        self.translation_debounce_timer = QTimer(self)
        self.translation_debounce_timer.setSingleShot(True)
        self.translation_debounce_timer.timeout.connect(self._process_pending_translation)
        self.subtitle_visible = False
        self.active_translation: tuple[str, dict[str, Any], str] | None = None
        self.active_translation_identity: tuple[str, str] | None = None
        self.latest_requested_identity: tuple[str, str] | None = None
        # Only remember the currently displayed completed subtitle for OCR deduplication.
        # Translated results are never cached, so a corrected/retried translation is not stale.
        self.last_completed_identity: tuple[str, str] | None = None
        self.translation_knowledge = TranslationKnowledgeLayer(cache_limit=500, storage_path=BASE_DIR / "translation_memory.sqlite3")
        # Request ids prevent a late result from an earlier occurrence of the same
        # subtitle from being displayed after the subtitle disappeared and reappeared.
        self._translation_request_counter = 0
        self.latest_translation_request_id = 0
        self.active_translation_request_id: int | None = None
        self.active_translation_episode_id: int | None = None
        self.active_translation_generation: int | None = None
        self.active_translation_location: tuple[dict[str, int] | None, dict[str, int] | None] | None = None
        self._last_completed_episode_id: int | None = None
        self.toolbar.set_inplace_overlay_visible(self.replace_overlay_enabled)
        self.history_dialog: HistoryDialog | None = None
        self.settings_dialog: SettingsDialog | None = None
        self._connect_ui()
        self.global_hotkey = WindowsGlobalHotkey(
            self.app,
            {
                "F10": self.toggle_capture,
                "F11": self.stop_capture,
                "F12": lambda: self._handle_shortcut_action("F12"),
            },
        )
        self.hotkey_registered = self.global_hotkey.register()
        self.hotkey_status = self.global_hotkey.status()
        # F12 is reserved by Windows for debuggers and may not be registerable
        # through RegisterHotKey. The global low-level hook handles it normally;
        # this application-scoped shortcut is a safe fallback when the hook is unavailable.
        self.f12_fallback_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F12), self.toolbar)
        self.f12_fallback_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self.f12_fallback_shortcut.activated.connect(lambda: self._handle_shortcut_action("F12"))
        self.toolbar.show()
        exclude_window_from_capture(int(self.toolbar.winId()))
        self._refresh_mode_tooltip()
        self._set_status("آماده‌باش · F10 شروع/توقف، F11 توقف و F12 انتخاب محدوده")
        if all(self.hotkey_status.values()):
            self.toolbar.setToolTip("گلس ترنسلیتر · میانبرهای F10، F11 و F12 فعال‌اند")
        elif any(self.hotkey_status.values()):
            missing = "، ".join(key for key, ready in self.hotkey_status.items() if not ready)
            self.toolbar.setToolTip(f"بعضی میانبرها در دسترس نیستند: {missing} · دکمه‌های نوار کنترل همچنان فعال‌اند.")
        elif sys.platform == "win32":
            self.toolbar.setToolTip("میانبرهای سیستمی در دسترس نیستند؛ از دکمه‌های نوار شناور استفاده کن.")

    @staticmethod
    def _valid_region(value: Any) -> dict[str, int] | None:
        if not isinstance(value, dict):
            return None
        try:
            region = {key: int(value[key]) for key in ("left", "top", "width", "height")}
            if (
                region["width"] >= 40 and region["height"] >= 18
                and abs(region["left"]) <= 100000 and abs(region["top"]) <= 100000
            ):
                return region
        except (KeyError, TypeError, ValueError):
            pass
        return None

    def _connect_ui(self) -> None:
        self.toolbar.region_requested.connect(self.select_region)
        self.toolbar.capture_toggled.connect(self.toggle_capture)
        self.toolbar.inplace_overlay_toggled.connect(self.toggle_inplace_overlay)
        self.toolbar.status_log_requested.connect(self.show_status_log)
        self.toolbar.history_requested.connect(self.show_history)
        self.toolbar.mode_cycle_requested.connect(self.cycle_mode)
        self.toolbar.theme_toggled.connect(self.toggle_theme)
        self.toolbar.settings_requested.connect(self.show_settings)
        self.toolbar.quit_requested.connect(self.quit_app)
        self.app.aboutToQuit.connect(self.shutdown)

    def _refresh_mode_tooltip(self) -> None:
        self.toolbar.apply_settings(self.settings)

    def _set_status(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        self.current_status = text
        self.toolbar.setToolTip(text)
        timestamp = datetime.now().astimezone().strftime("%H:%M:%S")
        if self.status_log_entries and self.status_log_entries[-1][1] == text:
            # Avoid filling the log with identical periodic status notifications.
            return
        self.status_log_entries.append((timestamp, text))
        if len(self.status_log_entries) > 400:
            del self.status_log_entries[:-400]
        if self.status_log_dialog is not None:
            self.status_log_dialog.set_current_status(text)
            if self.status_log_dialog.isVisible():
                self.status_log_dialog.append_entry(timestamp, text)
        if self.settings_dialog is not None and self.settings_dialog.isVisible():
            self.settings_dialog.set_current_status(text)
            self.settings_dialog.append_status_entry(timestamp, text)

    def show_status_log(self) -> None:
        if self.settings_dialog is not None and self.settings_dialog.isVisible():
            self.settings_dialog.set_workspace_page("status")
            return
        self.show_settings("status")

    def select_region(self, start_when_selected: bool = False) -> None:
        if self.region_selector is not None and self.region_selector.isVisible():
            self._start_after_region_selection = self._start_after_region_selection or start_when_selected
            return
        self._start_after_region_selection = bool(start_when_selected)
        screens = self.app.screens()
        if not screens:
            QMessageBox.warning(None, "انتخاب محدوده", "صفحه‌نمایش قابل دسترسی نیست.")
            return
        geometries = [screen.geometry() for screen in screens]
        left = min(geometry.left() for geometry in geometries)
        top = min(geometry.top() for geometry in geometries)
        right = max(geometry.right() for geometry in geometries)
        bottom = max(geometry.bottom() for geometry in geometries)
        virtual_geometry = QRect(left, top, right - left + 1, bottom - top + 1)
        self.toolbar.hide()
        self.text_replacement_overlay.hide()
        selector = RegionSelector(virtual_geometry, str(self.settings.get("theme", "روشن")))
        selector.region_selected.connect(self._region_selected)
        selector.cancelled.connect(self._region_cancelled)
        self.region_selector = selector
        selector.show()

    def _region_selected(self, region: dict[str, int]) -> None:
        self.region = self._valid_region(region)
        self.active_region = self.region.copy() if self.region else None
        self.settings["region"] = self.region
        save_settings(self.settings)
        self.region_selector = None
        self._pending_region_selection = self.region.copy() if self.region else None
        # RegionSelector closes immediately after emitting this signal. Defer
        # WindowFromPoint until its transparent selection surface is gone.
        QTimer.singleShot(0, self._finish_region_selection)

    def _finish_region_selection(self) -> None:
        self.window_anchor = None
        if self.region and self.follow_target_window:
            self.window_anchor = WindowRegionAnchor.from_selection(self.region)
        if self.window_anchor is not None:
            current = self.window_anchor.current_region()
            if current:
                self.active_region = current
                self._set_status("پنجره بازی شناسایی شد · محدوده همراه پنجره حرکت می‌کند")
            else:
                self.window_anchor = None
        if self._pending_region_selection is not None:
            self.toolbar.show()
            self.toolbar.raise_()
        self._pending_region_selection = None
        should_start = self._start_after_region_selection
        self._start_after_region_selection = False
        if self.region and should_start:
            self.start_capture()
        elif self.region and self.window_anchor is None:
            self._set_status("محدوده ذخیره شد · آماده‌باش تا فشردن F10 یا دکمه شروع")

    def _region_cancelled(self) -> None:
        self._start_after_region_selection = False
        self.toolbar.show()
        self.toolbar.raise_()
        self.region_selector = None

    def _handle_shortcut_action(self, key: str) -> None:
        """Run the action represented by a global key or a control-center key button."""
        normalized = str(key).upper()
        if normalized == "F10":
            self.toggle_capture()
        elif normalized == "F11":
            self.stop_capture()
        elif normalized == "F12":
            if self.ocr_worker is not None and self.ocr_worker.isRunning() and self.ocr_worker.is_active:
                self.stop_capture()
            self.select_region()

    def toggle_capture(self) -> None:
        if self.ocr_worker is not None and self.ocr_worker.isRunning() and self.ocr_worker.is_active:
            self.stop_capture()
        else:
            self.start_capture()

    def start_capture(self) -> None:
        if not self.region:
            self.select_region(start_when_selected=True)
            return

        if self.window_anchor is None and self.follow_target_window and self.region:
            # Re-associate a saved region with the window currently beneath it.
            self.window_anchor = WindowRegionAnchor.from_selection(self.region)
        current_region = self.window_anchor.current_region() if self.window_anchor is not None else self.region
        if self.window_anchor is not None and current_region is None:
            self._set_status("پنجره بازی در دسترس نیست یا کوچک شده است")
            return
        self.active_region = current_region.copy() if current_region else self.region.copy()

        worker = self.ocr_worker
        if worker is not None and worker.isRunning() and worker.is_shutting_down:
            self._set_status("در حال آزادسازی Worker قبلی…")
            QTimer.singleShot(150, self._restart_capture_when_ready)
            return
        if worker is None or not worker.isRunning():
            worker = OCRWorker(self.active_region, self.settings, self)
            worker.text_detected.connect(self._on_text_detected)
            worker.subtitle_cleared.connect(self._on_subtitle_cleared)
            worker.status_changed.connect(self._set_status)
            worker.capture_backend_changed.connect(self._on_capture_backend_changed)
            worker.fatal_error.connect(self._on_ocr_error)
            worker.finished.connect(lambda current=worker: self._cleanup_ocr_worker(current))
            self.ocr_workers.append(worker)
            self.ocr_worker = worker
            worker.activate(self.active_region, self.window_anchor)
            worker.start(QThread.Priority.LowPriority)
        else:
            worker.activate(self.active_region, self.window_anchor)

        if self.window_anchor is not None:
            self.target_window_timer.start()
        else:
            self.target_window_timer.stop()

        self._capture_overlay_warning_shown = False
        self.toolbar.set_capture_active(True)
        self.toolbar.set_inplace_overlay_visible(self.replace_overlay_enabled)
        self._set_status("ترجمه فعال شد · ردیابی پنجره و متن زیرنویس")

    def stop_capture(self) -> None:
        worker = self.ocr_worker
        if worker is not None and worker.isRunning():
            # Deactivate capture but keep the OCR service thread alive. It waits
            # without polling and releases the loaded model after an idle timeout.
            worker.deactivate()
        self.target_window_timer.stop()
        # A valid caption may be temporarily hidden by the capture-safety guard.
        # Its visibility is not a reliable test for whether there is a translation
        # to keep. Hold the last completed item itself, then redraw it after capture
        # is inactive so it cannot be sampled by the OCR worker.
        has_current_caption = bool(
            self.current_display_item is not None
            and str(self.current_display_item.translated or "").strip()
        )
        keep_caption = self.caption_hold_state.pause_on_stop(
            bool(self.settings.get("keep_last_translation_on_stop", True)),
            has_current_caption,
        )
        if keep_caption:
            # Freeze the visible result for reading. Completed items already in
            # the presentation queue are preserved and will continue in FIFO
            # order after the first fresh translation arrives after resume.
            self.translation_display_timer.stop()
        else:
            self._clear_translation_display()
        self.subtitle_visible = False
        self.current_subtitle_text = ""
        self.current_subtitle_box = None
        self.current_subtitle_region = None
        self.subtitle_pattern_tracker.reset()
        self._last_completed_episode_id = None
        self.active_region = self.region.copy() if self.region else None
        self._invalidate_translation_requests()
        self.toolbar.set_capture_active(False)
        if keep_caption:
            # The overlay can be drawn safely now: capture is stopped, so an MSS
            # fallback cannot read the translation back as a new subtitle.
            self._show_inplace_translation()
            self._set_status("حالت مطالعه فعال · آخرین ترجمه ثابت است؛ با شروع مجدد و آماده‌شدن ترجمه بعدی، صف ادامه پیدا می‌کند")
        else:
            self._set_status("آماده‌باش · Capture و OCR متوقف شدند")

    def _cleanup_ocr_worker(self, worker: OCRWorker) -> None:
        if worker in self.ocr_workers:
            self.ocr_workers.remove(worker)
        if self.ocr_worker is worker:
            self.ocr_worker = None
            self.toolbar.set_capture_active(False)
        worker.deleteLater()

    def _refresh_target_window_region(self) -> None:
        anchor = self.window_anchor
        worker = self.ocr_worker
        if anchor is None or worker is None or not worker.isRunning() or not worker.is_active:
            self.target_window_timer.stop()
            return
        current = anchor.current_region()
        if current is None or not anchor.is_foreground():
            if self.active_region is not None:
                self.active_region = None
                worker.set_region(None)
            self.text_replacement_overlay.hide()
            return
        if current != self.active_region:
            self.active_region = current.copy()
            worker.set_region(current)
            if self.current_display_item is not None:
                self._show_inplace_translation(region_override=current.copy())

    def toggle_inplace_overlay(self) -> None:
        self.replace_overlay_enabled = not self.replace_overlay_enabled
        self.settings["replace_text_overlay"] = self.replace_overlay_enabled
        save_settings(self.settings)
        self.toolbar.set_inplace_overlay_visible(self.replace_overlay_enabled)
        if self.replace_overlay_enabled:
            self._show_inplace_translation()
        else:
            self.text_replacement_overlay.hide()

    def _show_inplace_translation(self, region_override: dict[str, int] | None = None) -> None:
        item = self.current_display_item
        if item is None or not self.replace_overlay_enabled:
            self.text_replacement_overlay.hide()
            return
        region = region_override or item.source_region
        # The saved display item carries its own source region. Requiring the
        # current capture region here made a frozen caption disappear after Stop.
        if item.text_box is None or region is None:
            self.text_replacement_overlay.hide()
            return
        worker_active = bool(
            self.ocr_worker is not None
            and self.ocr_worker.isRunning()
            and self.ocr_worker.is_active
        )
        if not worker_active and not self.caption_hold_state.held:
            self.text_replacement_overlay.hide()
            return
        self.text_replacement_overlay.apply_settings(self.settings)
        shown = self.text_replacement_overlay.show_translation(
            region, item.text_box, item.translated
        )
        if shown:
            self._ensure_capture_safe_overlay()

    def _advance_translation_display(self) -> None:
        """Advance FIFO after the dwell time, keeping the final caption visible.

        The configured duration is the minimum dwell time before moving to an
        already-ready next item. When the queue is empty, the last translation
        remains visible until another completed translation arrives.
        """
        self.translation_display_timer.stop()
        next_item = self.pending_translation_display.take()
        if next_item is None:
            if self.current_display_item is not None:
                self.current_translation_text = self.current_display_item.translated
                self._show_inplace_translation()
                self._set_status("آخرین ترجمه روی صفحه ثابت است · منتظر ترجمه بعدی")
                return
            self.current_translation_text = ""
            self.text_replacement_overlay.hide()
            return

        self.current_display_item = next_item
        self.current_translation_text = self.current_display_item.translated
        self._show_inplace_translation()
        self._start_translation_display_timer()
        if self.pending_translation_display.pending_count:
            self._set_status(
                f"ترجمه روی صفحه · {self.pending_translation_display.pending_count} ترجمه در صف نمایش"
            )
        else:
            self._set_status("ترجمه روی صفحه")

    def _start_translation_display_timer(self) -> None:
        try:
            dwell_seconds = max(1, min(10, int(self.settings.get("translation_display_seconds", 2))))
        except (TypeError, ValueError):
            dwell_seconds = 2
        # The dwell clock starts only when this item is actually shown.
        self.translation_display_timer.start(dwell_seconds * 1000)

    def _clear_translation_display(self) -> None:
        self.caption_hold_state.reset()
        self.translation_display_timer.stop()
        self.pending_translation_display.clear()
        self.current_display_item = None
        self.current_translation_text = ""
        self.text_replacement_overlay.hide()

    def _ensure_capture_safe_overlay(self) -> None:
        worker = self.ocr_worker
        if (
            worker is None or not worker.is_active or worker.capture_backend != "mss"
            or sys.platform != "win32"
            or not self.text_replacement_overlay.isVisible()
            or self.text_replacement_overlay.capture_exclusion_applied
        ):
            return
        # If full-desktop capture cannot exclude the translated window, hide it
        # immediately. Otherwise the next OCR pass could read its own translation.
        self.text_replacement_overlay.hide()
        if not self._capture_overlay_warning_shown:
            self._capture_overlay_warning_shown = True
            self._set_status(
                "نمایش روی متن برای جلوگیری از OCR مجدد موقتاً غیرفعال شد؛ "
                "Windows Graphics Capture یا Capture Exclusion روی این سیستم در دسترس نیست."
            )

    def _on_capture_backend_changed(self, backend: str) -> None:
        if backend == "mss":
            self._ensure_capture_safe_overlay()

    def preview_theme(self, theme_name: str) -> None:
        """Preview a settings-dialog theme across every application window."""
        selected = str(theme_name or "")
        if selected not in THEMES:
            return
        preview_settings = self.settings.copy()
        preview_settings["theme"] = selected
        apply_application_palette(self.app, preview_settings)
        self.toolbar.apply_settings(preview_settings)
        self.text_replacement_overlay.apply_settings(preview_settings)
        if self.region_selector is not None:
            self.region_selector.theme = THEMES[selected]
            self.region_selector.update()
        if self.history_dialog is not None:
            self.history_dialog.apply_settings(preview_settings)
        if self.status_log_dialog is not None:
            self.status_log_dialog.apply_settings(preview_settings)

    def toggle_theme(self) -> None:
        """Switch the entire app between light and dark without restarting OCR."""
        self.settings["theme"] = {"روشن": "تاریک", "تاریک": "اورورا", "اورورا": "روشن"}.get(self.settings.get("theme", "روشن"), "تاریک")
        apply_application_palette(self.app, self.settings)
        save_settings(self.settings)
        self.toolbar.apply_settings(self.settings)
        self.text_replacement_overlay.apply_settings(self.settings)
        if self.region_selector is not None:
            self.region_selector.theme = THEMES[self.settings["theme"]]
            self.region_selector.update()
        if self.history_dialog is not None:
            self.history_dialog.apply_settings(self.settings)
        if self.status_log_dialog is not None:
            self.status_log_dialog.apply_settings(self.settings)
        if self.settings_dialog is not None and self.settings_dialog.isVisible():
            dialog = self.settings_dialog
            selected_theme = self.settings["theme"]
            dialog.settings["theme"] = selected_theme
            dialog._initial_theme = selected_theme
            theme_index = dialog.theme_combo.findData(selected_theme)
            was_blocked = dialog.theme_combo.blockSignals(True)
            if theme_index >= 0:
                dialog.theme_combo.setCurrentIndex(theme_index)
            dialog.theme_combo.blockSignals(was_blocked)
            dialog._apply_theme_style()
            theme_index = dialog.theme_combo.findData(self.settings["theme"])
            was_blocked = dialog.theme_combo.blockSignals(True)
            dialog.theme_combo.setCurrentIndex(theme_index)
            dialog.theme_combo.blockSignals(was_blocked)
            dialog._apply_theme_style()

    def cycle_mode(self) -> None:
        modes = ["free_online", "google", "local", "offline", "offline_nllb", "offline_nllb_quality"]
        current = self.settings.get("mode", "local")
        index = modes.index(current) if current in modes else 0
        previous_mode = current
        self.settings["mode"] = modes[(index + 1) % len(modes)]
        self._invalidate_translation_requests()
        if previous_mode in {"offline_nllb", "offline_nllb_quality"} and self.settings["mode"] not in {"offline_nllb", "offline_nllb_quality"}:
            QTimer.singleShot(0, self._release_nllb_when_idle)
        save_settings(self.settings)
        self.toolbar.apply_settings(self.settings)
        self._set_status(f"موتور ترجمه تغییر کرد · {MODE_NAMES.get(self.settings.get('mode', 'local'), self.settings.get('mode', 'local'))}")
        self._refresh_mode_tooltip()

    def show_settings(self, initial_page: str = "overview") -> None:
        """Open the control center as an independent application-modal window.

        The floating toolbar is a top-most Qt.Tool window.  Parenting a regular
        QDialog to it can make the dialog inherit awkward transient/stacking
        behavior on some Windows window managers, leaving the control center
        behind the game or apparently unopened.  Keep the dialog top-level and
        manage its lifetime explicitly instead.
        """
        existing = self.settings_dialog
        if existing is not None:
            if initial_page != "overview":
                existing.set_workspace_page(initial_page)
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return

        dialog: SettingsDialog | None = None
        try:
            dialog = SettingsDialog(
                self.settings, parent=None, hotkey_status=self.global_hotkey.status(),
                history_manager=self.history, status_entries=self.status_log_entries,
                current_status=self.current_status,
            )
            # Use normal top-level dialog flags; never inherit the toolbar's
            # Tool / Frameless / WindowStaysOnTop flags.
            dialog.setWindowFlags(
                Qt.WindowType.Dialog
                | Qt.WindowType.WindowTitleHint
                | Qt.WindowType.WindowSystemMenuHint
                | Qt.WindowType.WindowMinMaxButtonsHint
                | Qt.WindowType.WindowCloseButtonHint
                | Qt.WindowType.WindowStaysOnTopHint
            )
            dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            if self.app.windowIcon().isNull() is False:
                dialog.setWindowIcon(self.app.windowIcon())
            self.settings_dialog = dialog
            dialog.shortcut_requested.connect(self._handle_shortcut_action)
            dialog.theme_preview_requested.connect(self.preview_theme)
            dialog.settings_saved.connect(self._apply_settings)
            dialog.glossary_changed.connect(self._apply_glossary)
            dialog.translation_correction_requested.connect(self._remember_translation_correction)
            dialog.test_connection_requested.connect(
                lambda settings, target=dialog: self._test_connection(settings, target)
            )
            dialog.status_log_requested.connect(
                lambda target=dialog: target.set_workspace_page("status")
            )
            dialog.nllb_download_requested.connect(
                lambda target=dialog: self._start_nllb_download(target, "fast")
            )
            dialog.nllb_quality_download_requested.connect(
                lambda target=dialog: self._start_nllb_download(target, "quality")
            )
            if initial_page != "overview":
                dialog.set_workspace_page(initial_page)
            # History is lazy-created on first visit. Its correction signal is
            # forwarded by SettingsDialog regardless of when the page is built.

            # Open on the monitor containing the floating toolbar, with a safe
            # fallback to the primary screen.
            screen = self.app.screenAt(self.toolbar.frameGeometry().center())
            if screen is None:
                screen = self.app.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                target_width = min(dialog.width(), max(720, area.width() - 32))
                target_height = min(dialog.height(), max(520, area.height() - 48))
                if (target_width, target_height) != (dialog.width(), dialog.height()):
                    dialog.resize(target_width, target_height)
                x = area.x() + max(0, (area.width() - dialog.width()) // 2)
                y = area.y() + max(0, (area.height() - dialog.height()) // 2)
                dialog.move(x, y)

            dialog.exec()
        except Exception as exc:
            details = traceback.format_exc()
            try:
                log_dir = BASE_DIR / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                (log_dir / "control_center_startup.log").write_text(
                    details, encoding="utf-8"
                )
            except Exception:
                pass
            self._set_status(f"باز کردن مرکز کنترل ناموفق بود: {type(exc).__name__}: {exc}")
            try:
                log_path = BASE_DIR / "logs" / "control_center_startup.log"
            except Exception:
                log_path = Path("control_center_startup.log")
            message = (
                f"{type(exc).__name__}: {exc}\n\n"
                "مرکز کنترل باز نشد. گزارش کامل خطا در این مسیر ذخیره شده است:\n"
                f"{log_path}"
            )
            error_box = QMessageBox(
                QMessageBox.Icon.Critical, "خطا در باز کردن مرکز کنترل",
                message, QMessageBox.StandardButton.Ok, None,
            )
            error_box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            error_box.exec()
        finally:
            if self.settings_dialog is dialog:
                self.settings_dialog = None
            if dialog is not None:
                dialog.deleteLater()

    def _start_nllb_download(self, dialog: SettingsDialog, profile: str = "fast") -> None:
        active = next((thread for thread in self.nllb_download_threads if thread.isRunning()), None)
        if active is not None:
            dialog.show_nllb_download_result("یک دریافت مدل در حال انجام است؛ پس از پایان آن دوباره تلاش کن.", False, profile)
            return
        thread = NLLBDownloadThread(profile=profile, parent=self)
        thread.progress.connect(
            lambda done, total, name, selected=profile:
                dialog.update_nllb_progress(done, total, name, selected)
        )
        thread.result_ready.connect(
            lambda message, success, selected=profile:
                dialog.show_nllb_download_result(message, success, selected)
        )
        thread.result_ready.connect(
            lambda message, success: self._set_status(
                f"مدل NLLB {profile} نصب شد · آماده استفاده آفلاین" if success else "خطای دریافت مدل NLLB"
            )
        )
        thread.finished.connect(lambda current=thread: self._cleanup_nllb_download_thread(current))
        self.nllb_download_threads.append(thread)
        dialog.update_nllb_progress(0, 1, "شروع دریافت مدل", profile)
        thread.start(QThread.Priority.LowPriority)

    def _cleanup_nllb_download_thread(self, thread: NLLBDownloadThread) -> None:
        if thread in self.nllb_download_threads:
            self.nllb_download_threads.remove(thread)
        thread.deleteLater()

    def _test_connection(self, settings: dict[str, Any], dialog: SettingsDialog) -> None:
        thread = ConnectionTestThread(settings, self)
        thread.result_ready.connect(dialog.show_test_result)
        thread.finished.connect(lambda current=thread: self._cleanup_connection_test_thread(current))
        self.connection_test_threads.append(thread)
        priority = (
            QThread.Priority.LowPriority
            if str(settings.get("mode", "local")) in {"offline", "offline_nllb", "offline_nllb_quality"}
            else QThread.Priority.InheritPriority
        )
        thread.start(priority)

    def _cleanup_connection_test_thread(self, thread: ConnectionTestThread) -> None:
        if thread in self.connection_test_threads:
            self.connection_test_threads.remove(thread)
        thread.deleteLater()

    def _apply_settings(self, settings: dict[str, Any]) -> None:
        previous_mode = self.settings.get("mode", "local")
        previous_follow = bool(self.settings.get("follow_target_window", True))
        was_persistent = bool(self.settings.get("history_persistent", False))
        worker = self.ocr_worker
        worker_running = worker is not None and worker.isRunning()
        was_capturing = bool(worker_running and worker.is_active)
        old_ocr_config = tuple(
            self.settings.get(key)
            for key in ("quality_profile", "scan_interval_ms", "stable_reads", "ocr_cpu_threads", "follow_target_window")
        )
        # Preserve geometry that the user may have changed since the last settings save.
        settings["toolbar_x"] = self.toolbar.x()
        settings["toolbar_y"] = self.toolbar.y()
        old_translation_profile = self._translation_profile(self.settings)
        self.settings.update(settings)
        new_ocr_config = tuple(
            self.settings.get(key)
            for key in ("quality_profile", "scan_interval_ms", "stable_reads", "ocr_cpu_threads", "follow_target_window")
        )
        ocr_configuration_changed = old_ocr_config != new_ocr_config
        profile_changed = old_ocr_config[0] != new_ocr_config[0]

        if "theme" in settings:
            apply_application_palette(self.app, self.settings)
        if old_translation_profile != self._translation_profile(self.settings):
            self._invalidate_translation_requests()
        save_settings(self.settings)
        if was_persistent != bool(self.settings.get("history_persistent", False)):
            self.history.set_persistent(bool(self.settings.get("history_persistent", False)))
        self.toolbar.apply_settings(self.settings)
        self.text_replacement_overlay.apply_settings(self.settings)
        self.follow_target_window = bool(self.settings.get("follow_target_window", True))
        if self.follow_target_window and not previous_follow and self.region:
            self.window_anchor = WindowRegionAnchor.from_selection(self.region)
        elif not self.follow_target_window:
            self.window_anchor = None
        self.replace_overlay_enabled = bool(self.settings.get("replace_text_overlay", self.replace_overlay_enabled))
        self.toolbar.set_inplace_overlay_visible(self.replace_overlay_enabled)
        if previous_mode != self.settings.get("mode", "local"):
            self._set_status(f"موتور ترجمه تغییر کرد · {MODE_NAMES.get(self.settings.get('mode', 'local'), self.settings.get('mode', 'local'))}")
            if previous_mode in {"offline_nllb", "offline_nllb_quality"} and self.settings.get("mode") not in {"offline_nllb", "offline_nllb_quality"}:
                QTimer.singleShot(0, self._release_nllb_when_idle)
        if self.history_dialog is not None:
            self.history_dialog.apply_settings(self.settings)
        if self.status_log_dialog is not None:
            self.status_log_dialog.apply_settings(self.settings)

        if profile_changed:
            details = ocr_profile_details(self.settings.get("quality_profile", "fast"))
            message = (
                f"پروفایل OCR انتخاب شد · {details['title']} / مدل {details['tier'].title()} · "
                f"حداکثر ضلع {details['limit']}px"
            )
            if was_capturing:
                self._set_status(message + " · در حال راه‌اندازی مجدد موتور تشخیص")
            else:
                self._set_status(message + " · در شروع بعدی OCR اعمال می‌شود")

        if worker_running and worker is not None:
            if ocr_configuration_changed:
                # Restart the heavy OCR worker only when OCR-related settings changed.
                # Theme, font size, opacity, history and translation-engine changes do
                # not require unloading/reloading PaddleOCR.
                self.target_window_timer.stop()
                worker.shutdown()
                self._invalidate_translation_requests()
                self.toolbar.set_capture_active(False)
                self.text_replacement_overlay.hide()
                if was_capturing:
                    QTimer.singleShot(250, self._restart_capture_when_ready)
            else:
                # Keep the live capture/model session intact for visual-only changes.
                worker.settings = self.settings.copy()

    def _restart_capture_when_ready(self) -> None:
        if any(worker.isRunning() for worker in self.ocr_workers):
            QTimer.singleShot(250, self._restart_capture_when_ready)
            return
        if self.region:
            self.start_capture()

    def _release_nllb_when_idle(self) -> None:
        """Free the optional large NLLB model after all NLLB jobs have finished."""
        active_threads = self.translation_threads + self.connection_test_threads
        if any(
            thread.isRunning()
            and str(getattr(thread, "settings", {}).get("mode", ""))
            in {"offline_nllb", "offline_nllb_quality"}
            for thread in active_threads
        ):
            QTimer.singleShot(300, self._release_nllb_when_idle)
            return
        try:
            from glass_translator.translation.nllb_client import unload_nllb_worker_model
            unload_nllb_worker_model()
            self._set_status("مدل NLLB از حافظه آزاد شد")
        except Exception:
            pass

    def _apply_glossary(self, glossary: dict[str, str]) -> None:
        old_profile = self._translation_profile(self.settings)
        self.settings["glossary"] = normalize_glossary(glossary)
        if old_profile != self._translation_profile(self.settings):
            self._invalidate_translation_requests()
        save_settings(self.settings)

    def _publish_history_entry(self, entry: Any) -> None:
        """Push a completed translation into whichever history view is visible."""
        settings_dialog = self.settings_dialog
        history_page = getattr(settings_dialog, "history_page", None) if settings_dialog else None
        if settings_dialog is not None and settings_dialog.isVisible():
            publish = getattr(settings_dialog, "publish_translation_entry", None)
            if callable(publish):
                publish(entry)
            elif history_page is not None and history_page.isVisible():
                history_page.prepend_live_entry(entry)

        # Keep compatibility with the legacy standalone dialog if a downstream
        # integration still constructs it.
        legacy_dialog = self.history_dialog
        if (
            legacy_dialog is not None
            and legacy_dialog is not history_page
            and legacy_dialog.isVisible()
        ):
            legacy_dialog.prepend_live_entry(entry)

    def _remember_translation_correction(self, original: str, corrected: str) -> None:
        original = str(original or "").strip()
        corrected = str(corrected or "").strip()
        if not original or not corrected:
            return
        self.translation_knowledge.remember(MemoryEntry(
            source=original, target=corrected, approved=True, provenance="history_dialog_correction"
        ))
        self._translation_cache_invalidate_for_correction(original)
        self._set_status("اصلاح ترجمه با تأیید کاربر در حافظه ترجمه ثبت شد")

    def _translation_cache_invalidate_for_correction(self, original: str) -> None:
        # The correction is recalled before the exact cache on the next occurrence.
        # Remove matching source entries to prevent an older cached result winning.
        self.translation_knowledge.invalidate_source(original)

    def show_history(self) -> None:
        if self.settings_dialog is not None and self.settings_dialog.isVisible():
            self.settings_dialog.set_workspace_page("history")
            return
        self.show_settings("history")

    def _context_for_translation(self) -> str:
        parts: list[str] = []
        glossary = self.settings.get("glossary", {})
        if isinstance(glossary, dict) and glossary:
            parts.append("PREFERRED GLOSSARY TERMS (English → Persian):")
            parts.extend(f"{english} → {persian}" for english, persian in TranslationKnowledgeLayer.glossary_entries(glossary))
        recent = list(reversed(self.history.items[:3]))
        if recent:
            parts.append("RECENT DIALOGUE CONTEXT:")
            parts.extend(f"EN: {entry['original']}\nFA: {entry['translated']}" for entry in recent)
        return "\n".join(parts)

    @staticmethod
    def _translation_profile(settings: dict[str, Any]) -> str:
        """Stable engine fingerprint used for current-subtitle duplicate detection."""
        mode = str(settings.get("mode", "local"))
        profile: dict[str, Any] = {"mode": mode}
        if mode == "free_online":
            profile["endpoint"] = str(settings.get("free_online_endpoint", "")).strip().rstrip("/")
            profile["engine"] = str(settings.get("free_online_engine", "google")).strip().lower()
            profile["source"] = "en"
            profile["target"] = "fa"
        elif mode == "google":
            key = str(settings.get("google_api_key", "")).strip()
            profile["api_key_hash"] = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
            profile["model"] = "google-cloud-nmt-v2"
            profile["source"] = "en"
            profile["target"] = "fa"
        elif mode == "offline":
            profile["model"] = "marian-en-fa-onnx-int8-v1"
            profile["cpu_threads"] = 1
            profile["source"] = "en"
            profile["target"] = "fa"
        elif mode in {"offline_nllb", "offline_nllb_quality"}:
            profile["model"] = (
                "nllb-200-1.3b-ct2-int8-pinned" if mode == "offline_nllb_quality"
                else "nllb-200-distilled-600m-ct2-int8-pinned"
            )
            try:
                cpu_threads = int(settings.get("nllb_cpu_threads", 1))
            except (TypeError, ValueError, OverflowError):
                cpu_threads = 1
            profile["cpu_threads"] = max(1, min(4, cpu_threads))
            profile["source"] = "eng_Latn"
            profile["target"] = "pes_Arab"
        else:
            profile["endpoint"] = str(settings.get("lmstudio_base_url", "")).strip().rstrip("/")
            profile["model"] = str(settings.get("lmstudio_model", "")).strip()

        # Glossary substitutions are applied by the shared translation router,
        # so the fingerprint must be engine-independent. Otherwise a glossary
        # edit could let a stale request overwrite a newer translation.
        profile["glossary_hash"] = glossary_fingerprint(settings.get("glossary", {}))
        return json.dumps(profile, ensure_ascii=False, sort_keys=True)

    @classmethod
    def _translation_identity(
        cls, text: str, settings: dict[str, Any], context: str = ""
    ) -> tuple[str, str]:
        profile_data = json.loads(cls._translation_profile(settings))
        if context and str(settings.get("mode", "local")) == "local":
            profile_data["context_hash"] = hashlib.sha256(context.encode("utf-8")).hexdigest()[:16]
        profile = json.dumps(profile_data, ensure_ascii=False, sort_keys=True)
        return profile, normalize(text)

    def _clear_pending_translation(self) -> None:
        self.translation_debounce_timer.stop()
        self.subtitle_clear_timer.stop()
        self.pending_translation.clear()

    def _invalidate_translation_requests(self) -> None:
        """Invalidate pending and active results without trying to kill a running native inference."""
        self._translation_request_counter += 1
        self.latest_translation_request_id = self._translation_request_counter
        self.latest_requested_identity = None
        self.last_completed_identity = None
        self._last_completed_episode_id = None
        self.active_translation_identity = None
        self._clear_pending_translation()
        self._translation_generation += 1

    def _clear_subtitle_snapshot(self) -> None:
        self.subtitle_visible = False
        self.current_subtitle_text = ""
        self.current_subtitle_box = None
        self.current_subtitle_region = None

    def _on_subtitle_cleared(self) -> None:
        # OCR can miss one or two frames during motion, fades or subtitle transitions.
        # Debounce the clear signal so the caption/status does not blink off and on.
        self.subtitle_clear_timer.start()

    def _commit_subtitle_cleared(self) -> None:
        self.subtitle_pattern_tracker.end_episode()
        self.last_completed_identity = None
        self._last_completed_episode_id = None
        self._clear_subtitle_snapshot()
        if self.pending_translation.has_pending:
            self._schedule_pending_translation()
            self._set_status("زیرنویس تمام شد · دیالوگ‌های ثبت‌شده در صف باقی ماندند")
        elif self.current_display_item is not None or self.pending_translation_display.has_pending:
            self._set_status("زیرنویس تمام شد · نمایش ترجمه‌های قبلی ادامه دارد")
        else:
            self._set_status("زیرنویس تمام شد")

    def _on_text_detected(
        self,
        text: str,
        text_box: dict[str, int] | None = None,
        source_region: dict[str, int] | None = None,
    ) -> None:
        text = text.strip()
        if not text:
            return
        self.subtitle_clear_timer.stop()
        self.subtitle_pattern_tracker.observe(text)
        episode_id = self.subtitle_pattern_tracker.episode_id
        self.subtitle_visible = True
        self.current_subtitle_text = text
        if isinstance(text_box, dict) and all(key in text_box for key in ("x", "y", "width", "height")):
            self.current_subtitle_box = {key: int(text_box[key]) for key in ("x", "y", "width", "height")}
        else:
            self.current_subtitle_box = None
        if source_region:
            self.current_subtitle_region = {key: int(source_region[key]) for key in ("left", "top", "width", "height")}
        elif self.active_region:
            self.current_subtitle_region = self.active_region.copy()
        else:
            self.current_subtitle_region = None
        settings = self.settings.copy()
        context = self._context_for_translation()
        key = self._translation_identity(text, settings, context)

        # A duplicate OCR snapshot for the active episode must not erase unrelated
        # dialogue items already waiting in the FIFO.
        if (
            key == self.active_translation_identity
            and self.active_translation_episode_id == episode_id
            and self.active_translation_generation == self._translation_generation
        ):
            return
        if key == self.last_completed_identity and self._last_completed_episode_id == episode_id:
            self._show_inplace_translation()
            return

        pending = self.pending_translation.find_episode(episode_id)
        if pending is not None and pending.key == key:
            return

        memory_entry = self.translation_knowledge.recall(text, context=context)
        cached_translation = memory_entry.target if memory_entry is not None else None
        if cached_translation is None:
            cached_translation = self.translation_knowledge.cache_get(settings, text, context)
        similar_hit = False
        if cached_translation is None:
            # OCR often reads the same subtitle with a different quote, dot or
            # letter. Reusing the earlier translation keeps wording consistent.
            cached_translation = self.translation_knowledge.cache_get_similar(settings, text, context)
            if cached_translation:
                similar_hit = True
                self.translation_knowledge.cache_put(settings, text, cached_translation, context)
        if cached_translation:
            self._translation_request_counter += 1
            request_id = self._translation_request_counter
            self.latest_translation_request_id = request_id
            self.latest_requested_identity = key
            self.last_completed_identity = key
            self._last_completed_episode_id = episode_id
            history_item = self.history.add(text, cached_translation, str(settings.get("mode", "local")))
            self._publish_history_entry(history_item)
            cached_item = TranslationDisplayItem(
                original=text, translated=cached_translation, mode=str(settings.get("mode", "local")),
                request_id=request_id, episode_id=episode_id,
                text_box=self.current_subtitle_box.copy() if self.current_subtitle_box else None,
                source_region=self.current_subtitle_region.copy() if self.current_subtitle_region else None,
            )
            if self.pending_translation_display.offer(cached_item):
                if self.current_display_item is None or not self.translation_display_timer.isActive():
                    self._advance_translation_display()
            if memory_entry is not None:
                source_label = "حافظه ترجمه تأییدشده"
            elif similar_hit:
                source_label = "Cache متن مشابه"
            else:
                source_label = "Cache قطعی"
            self._set_status(f"ترجمه از {source_label} · بدون فراخوانی موتور")
            return

        self._translation_request_counter += 1
        request_id = self._translation_request_counter
        self.latest_translation_request_id = request_id
        self.latest_requested_identity = key

        adaptive_debounce, adaptive_max_wait = self.subtitle_pattern_tracker.timing_for(text)
        job = TranslationJob(
            text=text,
            settings=settings,
            context=context,
            key=key,
            request_id=request_id,
            episode_id=episode_id,
            generation=self._translation_generation,
            text_box=self.current_subtitle_box.copy() if self.current_subtitle_box else None,
            source_region=self.current_subtitle_region.copy() if self.current_subtitle_region else None,
        )
        accepted = self.pending_translation.offer(
            job,
            time.monotonic(),
            debounce_ms=adaptive_debounce,
            max_wait_ms=adaptive_max_wait,
            active_episode_id=self.active_translation_episode_id,
        )
        if not accepted:
            if self.pending_translation.is_full:
                self._set_status(
                    "صف ترجمه پر است · دیالوگ جدید ثبت نشد؛ برای جلوگیری از مصرف بی‌نهایت حافظه، صف محدود شده است"
                )
            return

        if self.translation_busy:
            self._set_status(
                f"مترجم مشغول است · {self.pending_translation.pending_count} دیالوگ در صف نوبتی"
            )
        else:
            self._set_status("دیالوگ ثبت شد · در صف ترجمه به ترتیب ورود")
        self._schedule_pending_translation()

    def _schedule_pending_translation(self) -> None:
        if self.translation_busy or not self.pending_translation.has_pending:
            return
        delay_ms = self.pending_translation.delay_ms(time.monotonic())
        self.translation_debounce_timer.start(max(0, delay_ms))

    def _process_pending_translation(self) -> None:
        if self.translation_busy or not self.pending_translation.has_pending:
            return
        delay_ms = self.pending_translation.delay_ms(time.monotonic())
        if delay_ms > 0:
            self.translation_debounce_timer.start(delay_ms)
            return
        task = self.pending_translation.take()
        if task is None:
            return
        if task.generation != self._translation_generation:
            self._schedule_pending_translation()
            return
        self._start_translation(
            task.text, task.settings, task.context, task.request_id,
            episode_id=task.episode_id, generation=task.generation,
            text_box=task.text_box, source_region=task.source_region,
        )

    def _start_translation(
        self, text: str, settings: dict[str, Any], context: str, request_id: int,
        episode_id: int = 0, generation: int = 0,
        text_box: dict[str, int] | None = None,
        source_region: dict[str, int] | None = None,
    ) -> None:
        self.translation_busy = True
        self.active_translation = (text, settings.copy(), context)
        self.active_translation_identity = self._translation_identity(text, settings, context)
        self.active_translation_request_id = request_id
        self.active_translation_episode_id = episode_id
        self.active_translation_generation = generation
        self.active_translation_location = (
            text_box.copy() if text_box else None,
            source_region.copy() if source_region else None,
        )
        mode = str(settings.get("mode", "local"))
        if self.replace_overlay_enabled and text_box and source_region:
            self.text_replacement_overlay.apply_settings(settings)
            if self.text_replacement_overlay.show_processing(source_region, text_box):
                self._ensure_capture_safe_overlay()
        self._set_status(f"در حال ترجمه · {MODE_NAMES.get(mode, mode)}")
        thread = TranslationThread(text, settings, context, request_id, self)
        thread.result_ready.connect(self._on_translation_result)
        thread.finished.connect(lambda current=thread: self._cleanup_translation_thread(current))
        self.translation_threads.append(thread)
        # Native CPU inference should not starve the game or the UI thread.
        priority = (
            QThread.Priority.LowPriority
            if mode in {"offline", "offline_nllb", "offline_nllb_quality"}
            else QThread.Priority.InheritPriority
        )
        thread.start(priority)

    def _on_translation_result(
        self,
        original: str,
        translated: str,
        mode: str,
        error_flag: str,
        request_id: int,
    ) -> None:
        task = self.active_translation
        task_settings = task[1] if task is not None else self.settings.copy()
        task_context = task[2] if task is not None else ""
        key = self._translation_identity(original, task_settings, task_context)
        episode_id = self.active_translation_episode_id
        generation_is_valid = (
            self.active_translation_generation == self._translation_generation
            and request_id == self.active_translation_request_id
        )
        if generation_is_valid:
            self.text_replacement_overlay.stop_processing()
        has_newer_revision = (
            episode_id is not None and self.pending_translation.contains_episode(episode_id)
        )
        location = self.active_translation_location or (None, None)
        text_box = location[0].copy() if location[0] else None
        source_region = location[1].copy() if location[1] else None

        # Completion is independent from the newest OCR snapshot. Previously,
        # only the globally latest request was rendered; a later subtitle could
        # therefore suppress a perfectly valid earlier translation. Every
        # finalized episode is now appended to a separate FIFO presentation queue.
        if generation_is_valid and not error_flag and not has_newer_revision:
            cached = self.translation_knowledge.cache_get(task_settings, original, task_context)
            if cached:
                translated = cached
            else:
                self.translation_knowledge.cache_put(task_settings, original, translated, task_context)
            history_item = self.history.add(original, translated, mode)
            self._publish_history_entry(history_item)
            self.last_completed_identity = key
            self._last_completed_episode_id = episode_id
            display_item = TranslationDisplayItem(
                original=original,
                translated=translated,
                mode=mode,
                request_id=int(request_id),
                episode_id=int(episode_id or 0),
                text_box=text_box,
                source_region=source_region,
            )
            if self.caption_hold_state.held:
                # Keep the frozen caption until a fresh result really arrives.
                # Append the new result to the existing FIFO first, then resume
                # from its oldest item so no completed dialogue is skipped.
                next_item = None
                if self.pending_translation_display.is_full:
                    # At capacity, release the oldest completed item to make room
                    # for this fresh result; queue order is still preserved.
                    next_item = self.pending_translation_display.take()
                accepted = self.pending_translation_display.offer(display_item)
                if accepted:
                    self.caption_hold_state.consume_for_new_translation()
                    self.translation_display_timer.stop()
                    if next_item is None:
                        next_item = self.pending_translation_display.take()
                    if next_item is not None:
                        self.current_display_item = next_item
                        self.current_translation_text = next_item.translated
                        self._show_inplace_translation()
                        self._start_translation_display_timer()
                    self._set_status("ترجمه جدید رسید · نمایش صف از سر گرفته شد")
                else:
                    self._set_status("صف نمایش پر است · آخرین ترجمه ثابت می‌ماند تا فضای صف آزاد شود")
            elif self.pending_translation_display.offer(display_item):
                if self.current_display_item is None or not self.translation_display_timer.isActive():
                    # If the previous caption has completed its dwell time and
                    # was kept as the final visible item, advance as soon as the
                    # next completed translation arrives.
                    self._advance_translation_display()
                else:
                    self._set_status(
                        f"ترجمه آماده شد · {self.pending_translation_display.pending_count} ترجمه در صف نمایش"
                    )
            else:
                self._set_status("صف نمایش ترجمه پر است · ترجمه در تاریخچه ذخیره شد")
        elif generation_is_valid and error_flag and request_id == self.active_translation_request_id:
            if self.current_display_item is not None:
                self.current_translation_text = self.current_display_item.translated
                self._show_inplace_translation()
            else:
                self.text_replacement_overlay.hide()
            self._set_status(f"خطای ترجمه · {MODE_NAMES.get(mode, mode)}")

        self.translation_busy = False
        if self.text_replacement_overlay.isVisible() and not self.current_translation_text:
            self.text_replacement_overlay.hide()
        self.active_translation = None
        self.active_translation_identity = None
        self.active_translation_request_id = None
        self.active_translation_episode_id = None
        self.active_translation_generation = None
        self.active_translation_location = None

        self._schedule_pending_translation()

    def _cleanup_translation_thread(self, thread: TranslationThread) -> None:
        if thread in self.translation_threads:
            self.translation_threads.remove(thread)
        thread.deleteLater()

    def retranslate_current_text(self) -> None:
        """Queue a forced translation for the current episode without clearing FIFO items."""
        text = str(self.current_subtitle_text or "").strip()
        if not text:
            self._set_status("هنوز متنی برای ترجمه وجود ندارد")
            return
        settings = self.settings.copy()
        context = self._context_for_translation()
        key = self._translation_identity(text, settings, context)
        self._translation_request_counter += 1
        request_id = self._translation_request_counter
        self.latest_translation_request_id = request_id
        self.latest_requested_identity = key
        episode_id = self.subtitle_pattern_tracker.episode_id
        debounce_ms, max_wait_ms = self.subtitle_pattern_tracker.timing_for(text)
        job = TranslationJob(
            text, settings, context, key, request_id,
            episode_id=episode_id, generation=self._translation_generation,
            text_box=self.current_subtitle_box.copy() if self.current_subtitle_box else None,
            source_region=self.current_subtitle_region.copy() if self.current_subtitle_region else None,
        )
        accepted = self.pending_translation.offer(
            job, time.monotonic(), debounce_ms=debounce_ms, max_wait_ms=max_wait_ms,
            active_episode_id=self.active_translation_episode_id,
        )
        if accepted:
            self._schedule_pending_translation()
            self._set_status("ترجمه مجدد به صف نوبتی اضافه شد")
        elif self.pending_translation.is_full:
            self._set_status("صف ترجمه پر است؛ درخواست جدید ثبت نشد")

    def _on_ocr_error(self, error: str) -> None:
        self.stop_capture()
        self._set_status("خطای OCR")
        QMessageBox.warning(self.toolbar, "خطای OCR", error)

    def quit_app(self) -> None:
        self.app.quit()

    def shutdown(self) -> None:
        self._invalidate_translation_requests()
        self._clear_translation_display()
        if getattr(self, "global_hotkey", None) is not None:
            self.global_hotkey.unregister()
        self.target_window_timer.stop()
        self.text_replacement_overlay.hide()
        for worker in list(self.ocr_workers):
            worker.shutdown()
        for worker in list(self.ocr_workers):
            worker.wait(5000)
        for thread in list(self.translation_threads):
            thread.wait(2500)
        for thread in list(self.connection_test_threads):
            thread.wait(2500)
        for thread in list(self.nllb_download_threads):
            thread.cancel()
        for thread in list(self.nllb_download_threads):
            thread.wait(32000)
        try:
            from glass_translator.translation.nllb_client import shutdown_nllb_worker
            shutdown_nllb_worker()
        except Exception:
            pass
        try:
            self.settings["toolbar_x"] = self.toolbar.x()
            self.settings["toolbar_y"] = self.toolbar.y()
            save_settings(self.settings)
        except Exception:
            pass


def main() -> int:
    enable_windows_dpi_awareness()
    app = QApplication(sys.argv)
    app.setApplicationName("Glass Translator")
    app.setOrganizationName("GlassTranslator")
    icon_path = app_resource_path("assets/glass_translator.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    app.setQuitOnLastWindowClosed(False)
    initial_settings = load_settings()
    configure_application_appearance(app, initial_settings)
    app.setApplicationVersion(application_version())
    controller = AppController(app)
    # Keep a strong reference while the tool-style windows are active.
    app._glass_translator_controller = controller  # type: ignore[attr-defined]
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
