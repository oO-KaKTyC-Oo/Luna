import asyncio
import json
import logging
import re
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import Buffer

LANG = dict(
    ru="Русский",
    en="Английский",
    de="Немецкий",
    fr="Французский",
    es="Испанский",
    it="Итальянский",
    pt="Португальский",
    uk="Украинский",
    pl="Польский",
    tr="Турецкий",
    kk="Казахский",
    be="Белорусский",
    cs="Чешский",
    nl="Нидерландский",
    sv="Шведский",
    fi="Финский",
    ja="Японский",
    ko="Корейский",
    ar="Арабский",
    hi="Хинди",
    **{"zh-CN": "Китайский", "zh-TW": "Китайский (традиц.)"},
)


log = logging.getLogger("luma")
_ocr_lock = threading.Lock()
_ocr = None


def chinese_lines(data, width, height, scale):
    global _ocr
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR

    with _ocr_lock:
        if _ocr is None:
            _ocr = RapidOCR(
                det_limit_type="max",
                det_limit_side_len=1600,
                intra_op_num_threads=3,
                inter_op_num_threads=1,
            )
        image = np.frombuffer(data, dtype=np.uint8).reshape(height, width)
        rows, _ = _ocr(image, use_cls=False)
    lines = []
    for points, text, score in rows or []:
        if score < 0.65 or not re.search(r"[\u3400-\u9fff\uf900-\ufaff]", text):
            continue
        xs, ys = zip(*points)
        lines.append(
            (min(xs) / scale, min(ys) / scale, max(xs) / scale, max(ys) / scale, text)
        )
    return lines


def merge_chinese(lines, chinese):
    def overlaps(a, b):
        for i in (0, 1):
            extent = min(a[i + 2], b[i + 2]) - max(a[i], b[i])
            if extent <= 0.40 * min(a[i + 2] - a[i], b[i + 2] - b[i]):
                return False
        return True

    return [a for a in lines if not any(overlaps(a, b) for b in chinese)] + chinese


async def recognize(data, width, height, scale):
    buf = Buffer(len(data))
    buf.length = len(data)
    memoryview(buf)[:] = data
    bmp = SoftwareBitmap.create_copy_from_buffer(
        buf, BitmapPixelFormat.GRAY8, width, height
    )
    variants = {}
    for lang in OcrEngine.available_recognizer_languages:
        key = lang.language_tag.split("-")[0]
        if key in variants or (key not in ("en", "ru") and variants):
            continue
        engine = OcrEngine.try_create_from_language(lang)
        if not engine:
            continue
        result = await engine.recognize_async(bmp)
        lines = []
        for line in result.lines:
            boxes = [w.bounding_rect for w in line.words]
            if not boxes:
                continue
            x, y = min(b.x for b in boxes), min(b.y for b in boxes)
            r, d = max(b.x + b.width for b in boxes), max(b.y + b.height for b in boxes)
            lines.append((x / scale, y / scale, r / scale, d / scale, line.text))
        variants[key] = lines
    lines = variants.get("en") or next(iter(variants.values()), [])
    if "en" in variants and "ru" in variants:
        lines = list(variants["en"])
        for x, y, r, d, t in variants["ru"]:
            hits = [
                a
                for a in lines
                if min(a[3], d) - max(a[1], y) > 0.5 * min(d - y, a[3] - a[1])
                and min(a[2], r) > max(a[0], x)
            ]
            if not hits or len(re.findall("[а-яёА-ЯЁ]", t)) > 0.45 * sum(
                c.isalpha() for c in t
            ):
                lines = [a for a in lines if a not in hits] + [(x, y, r, d, t)]
    try:
        chinese = chinese_lines(data, width, height, scale)
    except Exception as exc:
        log.error("chinese_ocr_error type=%s", type(exc).__name__)
        if not lines:
            raise RuntimeError("Ошибка распознавания китайского текста") from exc
        chinese = []
    if not variants and not chinese:
        raise RuntimeError("Установите компонент распознавания текста Windows")
    merged = merge_chinese(lines, chinese)
    log.info(
        "ocr windows_lines=%d chinese_lines=%d result_lines=%d",
        len(lines),
        len(chinese),
        len(merged),
    )
    return paragraphs(merged)


def paragraphs(lines):
    blocks = []
    for x, y, r, d, t in sorted(lines, key=lambda a: (a[1], a[0])):
        h = d - y
        for b in reversed(blocks):
            if (
                -0.2 * h <= y - b[3] < 1.05 * h
                and abs(x - b[0]) < 1.6 * h
                and 0.70 < h / b[5] < 1.45
                and len(b[4]) + len(t) < 1000
            ):
                b[0], b[2], b[3] = min(x, b[0]), max(r, b[2]), d
                b[4] += " " + t
                break
        else:
            blocks.append([x, y, r, d, t, max(1, h)])
    return blocks


def translate(text, target):
    query = urllib.parse.urlencode(
        dict(client="gtx", sl="auto", tl=target, dt="t", q=text)
    )
    req = urllib.request.Request(
        "https://translate.googleapis.com/translate_a/single?" + query,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=9) as response:
        obj = json.load(response)
    return "".join(part[0] or "" for part in obj[0] if part), obj[2]


def process(pixels, target, stop, progress):
    blocks = asyncio.run(recognize(*pixels))
    if not blocks or stop.is_set():
        return [], ""
    progress()
    groups = []
    for block in blocks:
        if not groups or sum(len(i[4]) + 1 for i in groups[-1]) + len(block[4]) > 1100:
            groups.append([])
        groups[-1].append(block)

    def batch(group):
        if stop.is_set():
            return []
        answer, lang = translate("\n".join(i[4] for i in group), target)
        parts = answer.strip().splitlines()
        if len(parts) != len(group) and len(group) > 1:
            mid = len(group) // 2
            return batch(group[:mid]) + batch(group[mid:])
        return [
            (b, s.strip(), lang)
            for b, s in zip(group, parts if len(group) > 1 else [answer])
        ]

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = [v for chunk in pool.map(batch, groups) for v in chunk]
    languages = {v[2] for v in results}
    return results, next(iter(languages)) if len(languages) == 1 else ""
