"""Script evidence and sentence boundaries for the three OCR languages."""

import re
from collections import Counter

HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
CYR = re.compile(r"[А-Яа-яЁё]")
LAT = re.compile(r"[A-Za-z]")


def language(text):
    han, cyr, lat = (len(p.findall(text)) for p in (HAN, CYR, LAT))
    # A single false glyph should not change the language of a line.
    if han and (not (cyr or lat) or (han >= 2 and 2 * han >= max(cyr, lat))):
        return "zh-CN"
    return "ru" if cyr and cyr >= lat else "en"


def chinese_candidate(text, windows):
    han = len(HAN.findall(text))
    if language(text) != "zh-CN":
        return False
    if not windows:
        return True
    # Prefer strong Cyrillic evidence over an ambiguous mixed-script result.
    if any(
        len(CYR.findall(line[4])) >= 4 and language(line[4]) == "ru" for line in windows
    ):
        if han < 2 or han < len(LAT.findall(text)):
            return False
    if han == 1 and any(len(LAT.findall(line[4])) >= 3 for line in windows):
        return False
    return True


END = re.compile(r"""[.!?。！？…]+[»”’"')\]]*""")
ABBREV = re.compile(
    r"(?i)(?:^|\s)(?:г|ул|стр|рис|им|руб|напр|т|т\.е|т\.д|mr|mrs|ms|dr|prof|e\.g|i\.e)\.$"
)


def sentences(text):
    start = 0
    for m in END.finditer(text):
        end = m.end()
        if (
            end < len(text)
            and not text[end].isspace()
            and not any(c in m[0] for c in "。！？")
        ):
            continue
        chunk = text[start:end].strip()
        if m[0] == "." and (
            ABBREV.search(chunk)
            or re.search(r"(?:^|\s)[А-ЯA-Z]\.$", chunk)
            or chunk[:-1].isdigit()
        ):
            continue
        if chunk:
            yield chunk
        start = end
    rest = text[start:].strip()
    if rest:
        yield rest


def incomplete(source, output):
    if (
        ("⁇" in output and "⁇" not in source)
        or not output.strip()
        or (any(c.isalpha() for c in source) and not any(c.isalpha() for c in output))
    ):
        return True
    # Ignore formatting changes such as 1000 -> 1,000.
    if Counter(re.findall(r"[0-9]", source)) - Counter(re.findall(r"[0-9]", output)):
        return True
    return len(source) >= 60 and len(output.strip()) < len(source) * 0.14
