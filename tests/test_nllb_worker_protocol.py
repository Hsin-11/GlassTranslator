from __future__ import annotations

import io
import json
import sys
import types
import unittest
from unittest import mock

from glass_translator.translation import nllb_worker


class NLLBWorkerProtocolTests(unittest.TestCase):
    def test_worker_errors_write_traceback_to_stderr_without_corrupting_jsonl(self) -> None:
        incoming = "\n".join((json.dumps({"command": "unknown", "id": 201}), ""))
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(incoming)), mock.patch("sys.stdout", stdout), mock.patch(
            "sys.stderr", stderr
        ):
            result = nllb_worker.main()

        self.assertEqual(result, 0)
        responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(responses), 1)
        self.assertFalse(responses[0]["ok"])
        self.assertIn("Traceback", stderr.getvalue())
        self.assertIn("فرمان ناشناخته", stderr.getvalue())

    def test_native_self_check_and_shutdown_are_jsonl_only(self) -> None:
        fake_ct2 = types.ModuleType("ctranslate2")
        fake_ct2.Translator = type("Translator", (), {})
        fake_ct2.__version__ = "test-ctranslate2"

        class FakeTokenizer:
            @classmethod
            def from_file(cls, _path: str) -> "FakeTokenizer":
                return cls()

        fake_tokenizers = types.ModuleType("tokenizers")
        fake_tokenizers.Tokenizer = FakeTokenizer
        fake_tokenizers.__version__ = "test-tokenizers"

        incoming = "\n".join(
            (
                json.dumps({"command": "self_check", "id": 101}),
                json.dumps({"command": "shutdown", "id": 102}),
                "",
            )
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.dict(sys.modules, {"ctranslate2": fake_ct2, "tokenizers": fake_tokenizers}):
            with mock.patch("sys.stdin", io.StringIO(incoming)), mock.patch("sys.stdout", stdout), mock.patch(
                "sys.stderr", stderr
            ):
                result = nllb_worker.main()

        self.assertEqual(result, 0)
        responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(responses), 2)
        self.assertEqual(
            responses[0],
            {
                "id": 101,
                "ok": True,
                "ctranslate2": "test-ctranslate2",
                "tokenizers": "test-tokenizers",
            },
        )
        self.assertEqual(responses[1], {"id": 102, "ok": True, "shutdown": True})


if __name__ == "__main__":
    unittest.main()
