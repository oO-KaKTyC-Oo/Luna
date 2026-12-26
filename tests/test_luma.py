"""Offline tests. No real keyboard hooks, desktop capture or HTTP requests."""

import threading
import unittest
from unittest.mock import Mock, patch

import engine
from keys import Hook


class ParagraphTests(unittest.TestCase):
    def test_orders_lines_and_keeps_columns_separate(self):
        blocks = engine.paragraphs(
            [
                (10, 25, 100, 35, "world"),
                (250, 10, 310, 20, "Other"),
                (10, 10, 90, 20, "Hello"),
            ]
        )
        self.assertEqual(blocks[0][:5], [10, 10, 100, 35, "Hello world"])
        self.assertEqual(blocks[1][4], "Other")

    def test_separates_distant_lines(self):
        lines = [(0, 0, 50, 10, "A"), (0, 35, 50, 45, "B")]
        self.assertEqual(len(engine.paragraphs(lines)), 2)

    @patch("engine.translate")
    @patch("engine.recognize")
    def test_translates_separately_if_service_merges_lines(self, recognize, translate):
        recognize.return_value = [[0, 0, 50, 10, "One", 10], [0, 30, 50, 40, "Two", 10]]
        translate.side_effect = [("Один два", "en"), ("Один", "en"), ("Два", "en")]
        result, lang = engine.process((), "ru", threading.Event(), Mock())
        self.assertEqual([item[1] for item in result], ["Один", "Два"])
        self.assertEqual(lang, "en")

    @patch("engine.translate")
    @patch("engine.recognize")
    def test_cancelled_selection_is_not_sent(self, recognize, translate):
        recognize.return_value = [[0, 0, 50, 10, "One", 10]]
        stop = threading.Event()
        stop.set()
        self.assertEqual(engine.process((), "ru", stop, Mock()), ([], ""))
        translate.assert_not_called()


class HotkeyTests(unittest.TestCase):
    def setUp(self):
        with patch("keys.threading.Thread"):
            self.hook = Hook((163,))
        self.fired = Mock()
        self.hook.fired.connect(self.fired)

    def test_right_ctrl_on_release_only(self):
        self.hook.handle(163, True)
        self.fired.assert_not_called()
        self.hook.handle(163, False)
        self.fired.assert_called_once()

    def test_copy_does_not_activate_translation(self):
        for key, down in [(163, True), (67, True), (67, False), (163, False)]:
            self.assertFalse(self.hook.handle(key, down))
        self.fired.assert_not_called()

    def test_custom_combo_ignores_autorepeat(self):
        self.hook.keys = ("Ctrl", "Shift", 84)
        for key in [162, 160, 84, 84]:
            self.hook.handle(key, True)
        for key in [84, 160, 162]:
            self.hook.handle(key, False)
        self.fired.assert_called_once()
