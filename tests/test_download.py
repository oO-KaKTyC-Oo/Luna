import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import model_store as store


class DownloadTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "ROOT", root))
        self.enterContext(
            patch.dict(
                store.MODELS,
                {
                    "test": {
                        "repo": "test",
                        "revision": "123",
                        "files": {
                            "model.bin": [4, hashlib.sha256(b"data").hexdigest()]
                        },
                    }
                },
            )
        )
        self.open = self.enterContext(
            patch("urllib.request.build_opener")
        ).return_value.open

    def test_install_once(self):
        self.open.return_value = io.BytesIO(b"data")
        for _ in range(2):
            store.install("test", lambda n: None)
        self.open.assert_called_once()
        self.assertTrue(store.installed("test"))

    def test_invalid_download(self):
        for data in [b"oops", b"bad", b"too long"]:
            self.open.return_value = io.BytesIO(data)
            with self.assertRaises(ValueError):
                store.install("test", lambda n: None)
            self.assertFalse(store.installed("test"))
