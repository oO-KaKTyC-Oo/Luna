import functools
import logging
import threading

from linguistic import language
from model_store import ROOT

log = logging.getLogger("luma")
CODES = dict(
    en="eng_Latn",
    ru="rus_Cyrl",
    de="deu_Latn",
    fr="fra_Latn",
    es="spa_Latn",
    it="ita_Latn",
    pt="por_Latn",
    uk="ukr_Cyrl",
    pl="pol_Latn",
    tr="tur_Latn",
    kk="kaz_Cyrl",
    be="bel_Cyrl",
    cs="ces_Latn",
    nl="nld_Latn",
    sv="swe_Latn",
    fi="fin_Latn",
    ja="jpn_Jpan",
    ko="kor_Hang",
    ar="arb_Arab",
    hi="hin_Deva",
    **{"zh-CN": "zho_Hans", "zh-TW": "zho_Hant"},
)
LOCK = threading.Lock()


def token(model, code):
    if model == "nllb":
        return CODES[code]
    return "__" + code.split("-")[0] + "__"


@functools.lru_cache(maxsize=1)
def load(model):
    import ctranslate2
    import sentencepiece

    path = ROOT / model
    vocab = "sentencepiece.bpe.model" if model == "nllb" else "spm.128k.model"
    sp = sentencepiece.SentencePieceProcessor(model_file=str(path / vocab))
    tr = ctranslate2.Translator(
        str(path), device="cpu", compute_type="int8", inter_threads=1, intra_threads=4
    )
    return sp, tr


def chinese(text, target):
    import ctypes

    dest = ctypes.create_unicode_buffer(2 * len(text) + 2)
    flag = 0x04000000 if target == "zh-TW" else 0x02000000
    if ctypes.windll.kernel32.LCMapStringEx(
        "zh-CN", flag, text, -1, dest, len(dest), None, None, 0
    ):
        return dest.value
    return text


def run(model, text, target, stop):
    lines = text.split("\n")
    sources = [language(line) for line in lines]
    labels = set(sources)
    out = [[] for _ in lines]
    jobs = []
    dest = token(model, target)
    for i, (line, src) in enumerate(zip(lines, sources)):
        if stop.is_set():
            return "", ""
        if (
            src == target
            or not any(c.isalpha() for c in line)
            or (src == "zh-CN" and target == "zh-TW")
        ):
            out[i].append(line)
            continue
        sp, tr = load(model)
        model_input = line.translate(str.maketrans({ch: '"' for ch in "«»“”„"}))
        pieces = sp.encode(model_input, out_type=str)
        for start in range(0, len(pieces), 180):
            seq = [token(model, src)] + pieces[start : start + 180]
            if model == "nllb":
                seq.append("</s>")
            jobs.append((i, seq))
    for start in range(0, len(jobs), 6):
        if stop.is_set():
            return "", ""
        chunk = jobs[start : start + 6]
        predictions = tr.translate_batch(
            [seq for i, seq in chunk],
            target_prefix=[[dest] for _ in chunk],
            beam_size=2,
            max_decoding_length=384,
            no_repeat_ngram_size=4,
        )
        for (i, _), prediction in zip(chunk, predictions, strict=True):
            tokens = prediction.hypotheses[0]
            answer = sp.decode(tokens[1:] if tokens[:1] == [dest] else tokens).strip()
            if not answer:
                raise ValueError("Empty translation")
            out[i].append(answer)
    answer = "\n".join(" ".join(parts) for parts in out)
    if target.startswith("zh-"):
        answer = chinese(answer, target)
    return answer, sources[0] if len(labels) == 1 else ""
