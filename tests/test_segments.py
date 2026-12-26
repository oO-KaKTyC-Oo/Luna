import threading
import unittest
from unittest.mock import Mock, patch

import engine
import model_store
from linguistic import incomplete, language, sentences


class SegmentTests(unittest.TestCase):
    def test_false_chinese(self):
        bad = "OTKpoNTeHaCTpoN中Ku"
        rus = "В каталоге 22 книги."
        box = (0, 0, 500, 20)
        self.assertEqual(
            engine.merge_chinese([(*box, rus)], [(*box, bad)]), [(*box, rus)]
        )
        self.assertEqual(language(rus + "中"), "ru")
        self.assertEqual(language("Please select a 中 language."), "en")
        self.assertEqual(language("设置"), "zh-CN")
        self.assertEqual(language("中"), "zh-CN")

    def test_mixed(self):
        lines = [
            (0, 0, 200, 20, "Open settings"),
            (0, 24, 200, 44, "请选择语言"),
            (0, 48, 200, 68, "Настройки"),
        ]
        self.assertEqual(len(engine.paragraphs(lines)), 3)

    def test_split(self):
        self.assertEqual(
            list(sentences("Цена 3.14 руб. за штуку. Готово! 设置。开始游戏！")),
            ["Цена 3.14 руб. за штуку.", "Готово!", "设置。", "开始游戏！"],
        )
        self.assertTrue(incomplete("Все 15 тестов прошли.", "All tests passed."))

    @patch("engine.recognize")
    @unittest.skipUnless(model_store.installed("nllb"), "NLLB pack required")
    def test_real_paragraph(self, ocr):
        text = "В каталоге 22 книги. Выберите раздел. Осталось 15 минут. Включите локальный режим."
        ocr.return_value = [[0, 0, 100, 20, text, 20]]
        records = []
        results, lang = engine.process(
            (), "en", threading.Event(), Mock(), True, records=records
        )
        self.assertEqual(lang, "ru")
        self.assertEqual(len(records), 4)
        self.assertEqual(len(results), 1)
        self.assertIn("22", results[0][1])
        self.assertIn("15", results[0][1])
        self.assertIn("local", records[-1][1].lower())
        self.assertNotIn("⁇", results[0][1])

    @patch("engine.recognize")
    @patch("engine.translate", return_value=("First.\n\nThird.", "ru"))
    @patch("offline.run", return_value=("Second.", "ru"))
    def test_middle_blank(self, run, tr, ocr):
        ocr.return_value = [[0, 0, 100, 20, "Первое. Второе. Третье.", 20]]
        res, _ = engine.process((), "en", threading.Event(), Mock())
        self.assertEqual(res[0][1], "First. Second. Third.")
        self.assertEqual(run.call_args.args[1], "Второе.")

    @patch("engine.recognize")
    @patch("engine.translate", return_value=("All tests passed.", "ru"))
    @patch("offline.run", return_value=("All 15 tests passed.", "ru"))
    def test_missing_digit(self, run, tr, ocr):
        ocr.return_value = [[0, 0, 100, 20, "Все 15 тестов прошли.", 20]]
        res, _ = engine.process((), "en", threading.Event(), Mock())
        self.assertIn("15", res[0][1])
        run.assert_called_once()

    @patch("engine.recognize")
    @patch("engine.translate", return_value=("", "ru"))
    @patch("offline.run", side_effect=RuntimeError())
    def test_unrecoverable(self, run, tr, ocr):
        ocr.return_value = [[0, 0, 100, 20, "Проверка.", 20]]
        used = set()
        res, _ = engine.process((), "en", threading.Event(), Mock(), providers=used)
        self.assertEqual(res[0][1], "Проверка.")
        self.assertIn("Оригинал", used)
