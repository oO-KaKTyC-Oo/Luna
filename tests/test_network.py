import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import engine
import offline
import transport as t


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("model_store.installed", return_value=True))
        t._pause_until = 0
        self.stop = threading.Event()
        self.progress = Mock()
        self.providers = set()

    def call(self, local=False):
        return t.translate(
            "hello", "ru", self.stop, self.progress, local, self.providers
        )

    @patch("offline.run", return_value=("local", "en"))
    @patch("transport.request_once")
    def test_limit_then_recovery(self, request, run):
        request.side_effect = [
            HTTPError("", 429, "", {"Retry-After": "120"}, None),
            ("online", "en"),
        ]
        self.assertEqual(self.call()[0], "local")
        self.assertEqual(self.call()[0], "local")
        request.assert_called_once()
        self.assertGreater(t._pause_until - t.time.monotonic(), 118)
        with patch("time.monotonic", return_value=t._pause_until + 1):
            self.assertEqual(self.call()[0], "online")
        self.assertEqual(self.providers, {"NLLB", "Google"})

    @patch("offline.run", side_effect=[RuntimeError(), ("backup", "en")])
    @patch("transport.request_once", side_effect=TimeoutError())
    def test_second_backup(self, request, run):
        self.assertEqual(self.call()[0], "backup")
        self.assertEqual(self.providers, {"M2M100"})

    @patch("offline.run", return_value=("local", "en"))
    @patch("transport.request_once")
    def test_network_errors(self, request, run):
        for error in (
            URLError(ConnectionRefusedError()),
            ConnectionResetError(),
            HTTPError("", 503, "", {}, None),
            ValueError(),
        ):
            t._pause_until = 0
            request.side_effect = error
            self.assertEqual(self.call()[0], "local")
        self.assertEqual(run.call_count, 4)

    @patch("offline.run", side_effect=OSError())
    @patch("transport.request_once")
    def test_local_only_never_uses_network(self, request, run):
        with self.assertRaises(t.TranslationError):
            self.call(True)
        request.assert_not_called()
        self.assertEqual(run.call_count, 2)

    @patch("offline.run")
    @patch("transport.request_once")
    def test_cancel_before_request(self, request, run):
        self.stop.set()
        self.assertEqual(self.call(), ("", ""))
        request.assert_not_called()
        run.assert_not_called()

    @unittest.skipUnless(
        all((offline.ROOT / m / "model.bin").exists() for m in ["nllb", "m2m"]),
        "Both model packs required",
    )
    def test_all_target_tokens(self):
        self.assertEqual(set(engine.LANG), set(offline.CODES))
        for model in ["nllb", "m2m"]:
            tokens = set(
                (offline.ROOT / model / "shared_vocabulary.txt")
                .read_text(encoding="utf8")
                .splitlines()
            )
            for code in engine.LANG:
                self.assertTrue(offline.token(model, code) in tokens, (model, code))

    def test_retry_after(self):
        self.assertEqual(t.retry_seconds(None), 30)
        self.assertEqual(t.retry_seconds("invalid"), 30)
        with patch("time.time", return_value=0):
            self.assertEqual(t.retry_seconds("Thu, 01 Jan 1970 00:01:00 GMT"), 60)
