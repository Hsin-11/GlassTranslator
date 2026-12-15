from __future__ import annotations

"""Persistent isolated-process client for the optional NLLB/CTranslate2 engine."""

import atexit
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from glass_translator.config import BASE_DIR
from glass_translator.translation.nllb import NLLBTranslationError


class _NLLBWorkerClient:
    RESPONSE_TIMEOUT_SECONDS = 240.0
    SHUTDOWN_LOCK_TIMEOUT_SECONDS = 3.0

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._process: subprocess.Popen[str] | None = None
        self._responses: queue.Queue[str | None] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._request_id = 0
        self._log_handle = None

    def _command(self) -> list[str]:
        if getattr(sys, "frozen", False):
            # The GUI executable uses the Windows GUI subsystem and may not
            # expose stdin/stdout to a child process. The release therefore
            # ships a small console-subsystem worker next to the main EXE.
            worker_exe = Path(sys.executable).with_name("GlassTranslatorNLLBWorker.exe")
            if not worker_exe.is_file():
                raise NLLBTranslationError(
                    "فایل اجرای مستقل موتور NLLB پیدا نشد. بسته نصب ناقص است؛ "
                    "کل پوشه Glass Translator را دوباره استخراج یا نصب کن."
                )
            return [str(worker_exe)]
        return [sys.executable, "-m", "glass_translator.translation.nllb_worker"]

    def _start(self) -> None:
        if self._process is not None and self._process.poll() is None:
            return
        self._stop_process(force=True)
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        log_path = BASE_DIR / "logs" / "nllb_worker.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_handle = log_path.open("a", encoding="utf-8", errors="replace")

        env = os.environ.copy()
        env["GLASS_NLLB_WORKER"] = "1"
        # Paddle may register native DLL directories in the parent process. Those
        # registrations are process-local and are intentionally not copied here.
        if getattr(sys, "frozen", False):
            project_root = Path(sys.executable).resolve().parent
        else:
            project_root = Path(__file__).resolve().parents[2]
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(project_root) + (os.pathsep + existing if existing else "")

        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            process = subprocess.Popen(
                self._command(),
                cwd=str(project_root),
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._log_handle,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                startupinfo=startupinfo,
                creationflags=creationflags,
            )
        except OSError as exc:
            self._close_log()
            raise NLLBTranslationError(f"راه‌اندازی پردازش مستقل NLLB ناموفق بود: {exc}") from exc

        self._process = process
        self._responses = queue.Queue()
        self._reader = threading.Thread(
            target=self._read_responses,
            args=(process, self._responses),
            name="NLLBWorkerResponseReader",
            daemon=True,
        )
        self._reader.start()

    @staticmethod
    def _read_responses(
        process: subprocess.Popen[str], response_queue: queue.Queue[str | None]
    ) -> None:
        try:
            if process.stdout is None:
                response_queue.put(None)
                return
            for line in process.stdout:
                response_queue.put(line)
        finally:
            response_queue.put(None)

    def _send(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._start()
            process = self._process
            if process is None or process.stdin is None:
                raise NLLBTranslationError("پردازش مستقل NLLB آماده نیست.")
            self._request_id += 1
            request_id = self._request_id
            request = dict(payload)
            request["id"] = request_id
            try:
                process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
                process.stdin.flush()
                raw_response = self._responses.get(timeout=self.RESPONSE_TIMEOUT_SECONDS)
            except queue.Empty as exc:
                self._stop_process(force=True)
                raise NLLBTranslationError(
                    "پردازش NLLB بیش از زمان مجاز پاسخ نداد؛ گزارش در پوشه logs\\nllb_worker.log ذخیره شد."
                ) from exc
            except (BrokenPipeError, OSError) as exc:
                self._stop_process(force=True)
                raise NLLBTranslationError(
                    "ارتباط با پردازش NLLB قطع شد؛ برنامه را ببند و دوباره اجرا کن."
                ) from exc

            if raw_response is None:
                # EOF may arrive just before the OS updates poll(); wait briefly
                # so the diagnostic reports the real exit code rather than None.
                try:
                    return_code = process.wait(timeout=2.0)
                except Exception:
                    return_code = process.poll()
                log_path = BASE_DIR / "logs" / "nllb_worker.log"
                log_tail = ""
                try:
                    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                    log_tail = "\n".join(lines[-18:]).strip()
                except OSError:
                    pass
                self._stop_process(force=True)
                details = f"\nجزئیات آخر گزارش: {log_tail}" if log_tail else "\nفایل گزارش خالی یا در دسترس نیست."
                raise NLLBTranslationError(
                    "پردازش مستقل NLLB متوقف شد "
                    f"(کد خروج {return_code}). گزارش فنی: logs\\nllb_worker.log{details}"
                )
            try:
                response = json.loads(raw_response)
            except json.JSONDecodeError as exc:
                raise NLLBTranslationError("پاسخ پردازش NLLB قابل خواندن نبود؛ گزارش worker را بررسی کن.") from exc
            if response.get("id") != request_id:
                raise NLLBTranslationError("شناسه پاسخ NLLB با درخواست جاری مطابقت ندارد.")
            if not response.get("ok"):
                raise NLLBTranslationError(str(response.get("error") or "ترجمه NLLB ناموفق بود."))
            return response

    def translate(
        self,
        text: str,
        model_dir: str | None = None,
        cpu_threads: int = 1,
        profile: str = "fast",
    ) -> str:
        response = self._send({
            "command": "translate",
            "text": str(text or ""),
            "model_dir": model_dir,
            "cpu_threads": max(1, min(4, int(cpu_threads))),
            "profile": str(profile or "fast"),
        })
        translated = str(response.get("translation", "")).strip()
        if not translated:
            raise NLLBTranslationError("پردازش NLLB ترجمه خالی برگرداند.")
        return translated

    def unload(self) -> None:
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self._stop_process(force=True)
                return
            try:
                self._send({"command": "unload"})
            except NLLBTranslationError:
                self._stop_process(force=True)
                raise

    def shutdown(self) -> None:
        # Do not freeze application exit while another thread is waiting for a
        # long-running model inference. In that case terminate the isolated worker;
        # its pending request will fail cleanly and the OS reclaims native memory.
        acquired = self._lock.acquire(timeout=self.SHUTDOWN_LOCK_TIMEOUT_SECONDS)
        if not acquired:
            # This path intentionally does not wait for the inference lock.
            self._stop_process(force=True)
            return
        try:
            if self._process is None or self._process.poll() is not None:
                self._stop_process(force=True)
                return
            try:
                self._send({"command": "shutdown"})
                if self._process is not None:
                    self._process.wait(timeout=4.0)
            except Exception:
                self._stop_process(force=True)
                return
            self._stop_process(force=False)
        finally:
            self._lock.release()

    def _stop_process(self, force: bool) -> None:
        process = self._process
        self._process = None
        if process is not None:
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except OSError:
                pass
            if process.poll() is None:
                try:
                    if force:
                        process.kill()
                    process.wait(timeout=3.0)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass
            try:
                if process.stdout is not None:
                    process.stdout.close()
            except OSError:
                pass
        self._close_log()

    def _close_log(self) -> None:
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            except OSError:
                pass
            self._log_handle = None


_CLIENT = _NLLBWorkerClient()
atexit.register(_CLIENT.shutdown)


def translate_nllb_isolated(
    text: str,
    model_dir: str | None = None,
    cpu_threads: int = 1,
    profile: str = "fast",
) -> str:
    return _CLIENT.translate(text, model_dir, cpu_threads, profile)


def unload_nllb_worker_model() -> None:
    _CLIENT.unload()


def shutdown_nllb_worker() -> None:
    _CLIENT.shutdown()


def reset_nllb_worker_for_tests() -> None:
    _CLIENT.shutdown()
