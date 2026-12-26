import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import engine
import textlog


class TestTextLog(unittest.TestCase):
    @patch("engine.recognize")
    def test_split_group(self, ocr):
        ocr.return_value = [[0, 0, 10, 10, "选择"], [0, 30, 10, 45, 'Hello "world"']]

        def fake(text, target, stop, progress, local, used):
            if text == "选择":
                used.add("NLLB")
                return "Выбор", "zh-CN"
            used.add("Google")
            return "Привет\nмир", "en"

        records = []
        with patch("engine.translate", side_effect=fake):
            ocr.return_value.append([0, 60, 10, 80, "测试"])
            engine.process((), "ru", threading.Event(), Mock(), records=records)
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0], ("选择", "Выбор", "zh-CN", "NLLB"))
        with TemporaryDirectory() as d:
            path = Path(d) / "translations.log"
            log = textlog.create_history(path)
            textlog.record(log, 1, "ru", records)
            handler = log.handlers[-1]
            handler.close()
            log.removeHandler(handler)
            rows = [
                json.loads(line)
                for line in path.read_text(encoding="utf8").splitlines()
            ]
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[1]["input"], 'Hello "world"')
            self.assertEqual(rows[1]["engine"], "Google")

    @patch("engine.recognize")
    def test_cancel(self, ocr):
        ocr.return_value = [[0, 0, 10, 10, "test"]]
        stop = threading.Event()
        stop.set()
        records = []
        engine.process((), "ru", stop, Mock(), records=records)
        self.assertFalse(records)
