import asyncio
import logging
import re
import threading

from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import Buffer

from linguistic import chinese_candidate, incomplete, language, sentences
from transport import TranslationError, translate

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

    accepted = []
    for b in chinese:
        hits = [a for a in lines if overlaps(a, b)]
        if chinese_candidate(b[4], hits):
            accepted.append(b)
        else:
            log.info("ocr_rejected_ambiguous_chinese")
    return [a for a in lines if not any(overlaps(a, b) for b in accepted)] + accepted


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
                and language(b[4]) == language(t)
                and not re.search(r"""[.!?。！？…][»”’"')\]]*$""", b[4])
                and not re.match(r"^[-•●▪]|^\d+[.)]\s", t)
                and len(b[4]) + len(t) < 1000
            ):
                b[0], b[2], b[3] = min(x, b[0]), max(r, b[2]), d
                b[4] += " " + t
                break
        else:
            blocks.append([x, y, r, d, t, max(1, h)])
    return blocks


def process(
    pixels, target, stop, progress, local_only=False, providers=None, records=None
):
    blocks = asyncio.run(recognize(*pixels))
    if not blocks or stop.is_set():
        return [], ""
    progress("Перевожу…")
    results = []
    units = [(i, s) for i, b in enumerate(blocks) for s in sentences(b[4])]
    outputs = [[] for _ in blocks]
    sources = [set() for _ in blocks]

    def batch(group):
        if stop.is_set():
            return
        used = set()
        try:
            answer, lang = translate(
                "\n".join(s for _, s in group), target, stop, progress, local_only, used
            )
        except TranslationError:
            import model_store

            if not any(model_store.installed(m) for m in model_store.MODELS):
                if records is not None:
                    records.extend((src, None, "", "error") for _, src in group)
                raise
            answer, lang = "\n".join(" " for _ in group), ""
        if stop.is_set():
            return
        parts = answer.splitlines() if len(group) > 1 else [answer]
        if len(parts) != len(group):
            log.warning("segment_count expected=%d received=%d", len(group), len(parts))
            mid = len(group) // 2
            batch(group[:mid])
            batch(group[mid:])
            return
        for (i, src), out in zip(group, parts, strict=True):
            if stop.is_set():
                return
            out = out.strip()
            engines = used.copy()
            detected = language(src) if len(group) > 1 or not lang else lang
            if incomplete(src, out):
                log.warning("segment_retry block=%d", i)
                out = ""
                import offline

                with offline.LOCK:
                    for model, label in (("nllb", "NLLB"), ("m2m", "M2M100")):
                        if stop.is_set():
                            return
                        try:
                            candidate, code = offline.run(model, src, target, stop)
                            if not incomplete(src, candidate):
                                out, detected, engines = (
                                    candidate.strip(),
                                    code,
                                    {label},
                                )
                                break
                        except Exception as exc:
                            log.warning(
                                "segment_error engine=%s type=%s",
                                label,
                                type(exc).__name__,
                            )
                if not out:
                    out, engines = src, {"Оригинал"}
                    log.warning("segment_original block=%d", i)
            if providers is not None:
                providers.update(engines)
            outputs[i].append(out)
            sources[i].add(detected)
            if records is not None:
                records.append((src, out, detected, "+".join(sorted(engines))))

    groups = []
    for item in units:
        if not groups or sum(len(s) + 1 for _, s in groups[-1]) + len(item[1]) > 1100:
            groups.append([])
        groups[-1].append(item)
    for group in groups:
        batch(group)
        if stop.is_set():
            return [], ""
    if sum(map(len, outputs)) != len(units):
        raise TranslationError("Не все предложения обработаны. Повторите перевод.")
    log.info("segments input=%d output=%d", len(units), sum(map(len, outputs)))
    for b, parts, langs in zip(blocks, outputs, sources, strict=True):
        if parts:
            results.append(
                (b, " ".join(parts), next(iter(langs)) if len(langs) == 1 else "")
            )
    languages = {v[2] for v in results}
    return results, next(iter(languages)) if len(languages) == 1 else ""
