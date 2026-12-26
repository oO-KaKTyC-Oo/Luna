import asyncio
import unittest

from PIL import Image, ImageDraw, ImageFont

from engine import recognize


class ChineseOCRTests(unittest.TestCase):
    def test_ui_labels(self):
        for text in ["请选择语言", "开始游戏", "设置"]:
            with self.subTest(text=text):
                im = Image.new("L", (450, 85), 30)
                ImageDraw.Draw(im).text(
                    (10, 5), text, font=ImageFont.truetype("msyh.ttc", 42), fill=240
                )
                result = asyncio.run(recognize(im.tobytes(), *im.size, 1))
                self.assertEqual([b[4] for b in result], [text])
