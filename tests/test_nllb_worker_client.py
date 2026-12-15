from __future__ import annotations

import io
import json
import queue
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from glass_translator.translation.nllb_client import _NLLBWorkerClient
from glass_translator.translation.nllb_worker import _force_utf8
import glass_translator.translation.nllb_client as nllb_client_module


class NLLBWorkerClientTests(unittest.TestCase):

    def test_worker_streams_are_forced_to_utf8(self):
        class FakeStream:
            def __init__(self):
                self.options = None

            def reconfigure(self, **kwargs):
                self.options = kwargs

        stream = FakeStream()
        self.assertIs(_force_utf8(stream), stream)
        self.assertEqual(stream.options["encoding"], "utf-8")
        self.assertEqual(stream.options["errors"], "replace")

    def test_source_command_uses_isolated_python_module(self):
        client = _NLLBWorkerClient()
        with patch("glass_translator.translation.nllb_client.sys.frozen", False, create=True):
            self.assertEqual(
                client._command(),
                [__import__("sys").executable, "-m", "glass_translator.translation.nllb_worker"],
            )

    def test_frozen_command_uses_the_dedicated_sibling_worker_executable(self):
        client = _NLLBWorkerClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            app_exe = Path(temp_dir) / "GlassTranslator.exe"
            worker_exe = Path(temp_dir) / "GlassTranslatorNLLBWorker.exe"
            app_exe.touch()
            worker_exe.touch()
            with (
                patch("glass_translator.translation.nllb_client.sys.frozen", True, create=True),
                patch("glass_translator.translation.nllb_client.sys.executable", str(app_exe)),
            ):
                self.assertEqual(client._command(), [str(worker_exe)])

    def test_frozen_command_fails_clearly_when_worker_executable_is_missing(self):
        client = _NLLBWorkerClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            app_exe = Path(temp_dir) / "GlassTranslator.exe"
            app_exe.touch()
            with (
                patch("glass_translator.translation.nllb_client.sys.frozen", True, create=True),
                patch("glass_translator.translation.nllb_client.sys.executable", str(app_exe)),
            ):
                with self.assertRaisesRegex(Exception, "فایل اجرای مستقل موتور NLLB پیدا نشد"):
                    client._command()

    def test_request_uses_json_lines_and_validates_response_id(self):
        client = _NLLBWorkerClient()
        stdin = io.StringIO()
        process = SimpleNamespace(stdin=stdin, poll=lambda: None)
        client._process = process
        client._responses = queue.Queue()
        client._responses.put(json.dumps({"id": 1, "ok": True, "translation": "سلام"}))
        with patch.object(client, "_start"):
            response = client._send({"command": "translate", "text": "Hello"})
        self.assertEqual(response["translation"], "سلام")
        payload = json.loads(stdin.getvalue().strip())
        self.assertEqual(payload["id"], 1)
        self.assertEqual(payload["text"], "Hello")
        client._process = None


    def test_worker_starts_and_shuts_down_as_a_separate_process(self):
        client = _NLLBWorkerClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(nllb_client_module, "BASE_DIR", Path(temp_dir)):
                response = client._send({"command": "unload"})
                self.assertTrue(response.get("unloaded"))
                self.assertIsNotNone(client._process)
                client.shutdown()
                self.assertIsNone(client._process)

    def test_invalid_response_id_is_rejected(self):
        client = _NLLBWorkerClient()
        process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
        client._process = process
        client._responses = queue.Queue()
        client._responses.put(json.dumps({"id": 99, "ok": True}))
        with patch.object(client, "_start"):
            with self.assertRaisesRegex(Exception, "شناسه پاسخ"):
                client._send({"command": "unload"})
        client._process = None


    def test_shutdown_does_not_wait_forever_for_an_inflight_request_lock(self):
        import threading
        import time

        client = _NLLBWorkerClient()
        client.SHUTDOWN_LOCK_TIMEOUT_SECONDS = 0.05
        killed = threading.Event()
        waited = threading.Event()

        class FakeProcess:
            stdin = None
            stdout = None

            def poll(self):
                return None

            def kill(self):
                killed.set()

            def wait(self, timeout=None):
                waited.set()
                return -9

        client._process = FakeProcess()
        client._lock.acquire()
        finished = threading.Event()
        shutdown_thread = threading.Thread(target=lambda: (client.shutdown(), finished.set()))
        try:
            shutdown_thread.start()
            self.assertTrue(finished.wait(1.0), "shutdown waited on the busy model lock")
            self.assertTrue(killed.is_set())
            self.assertTrue(waited.is_set())
        finally:
            client._lock.release()
            shutdown_thread.join(timeout=1.0)
            client._process = None



if __name__ == "__main__":
    unittest.main()
