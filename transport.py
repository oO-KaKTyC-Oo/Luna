"""Translation requests use a new Windows proxy snapshot for each attempt."""

import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime

log = logging.getLogger("luma")
_lock = threading.Lock()
_pause_until = 0.0


class TranslationError(RuntimeError):
    pass


def retry_seconds(value):
    try:
        return max(1, int(value))
    except (ValueError, TypeError):
        try:
            return max(
                1, math.ceil(parsedate_to_datetime(value).timestamp() - time.time())
            )
        except (ValueError, TypeError, OverflowError, AttributeError, OSError):
            return 30


def request_once(text, target):
    query = urllib.parse.urlencode(
        dict(client="gtx", sl="auto", tl=target, dt="t", q=text)
    )
    req = urllib.request.Request(
        "https://translate.googleapis.com/translate_a/single?" + query,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    # urlopen caches its default opener, including the proxy from the first call.
    proxies = urllib.request.getproxies()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
    log.info("request proxy_enabled=%s", bool(proxies.get("https")))
    with opener.open(req, timeout=4) as response:
        obj = json.load(response)
    try:
        answer = "".join(part[0] or "" for part in obj[0] if part)
        if not answer.strip() or not isinstance(obj[2], str):
            raise ValueError()
        return answer, obj[2]
    except (IndexError, TypeError, KeyError, ValueError) as exc:
        raise TranslationError("Google вернул неполный перевод.") from exc


def translate(text, target, stop, progress, local_only=False, providers=None):
    global _pause_until
    import model_store
    import offline

    if not local_only and not stop.is_set():
        with _lock:
            if stop.is_set():
                return "", ""
            if time.monotonic() >= _pause_until:
                delay = 15
                try:
                    result = request_once(text, target)
                    if providers is not None:
                        providers.add("Google")
                    return result
                except urllib.error.HTTPError as exc:
                    exc.close()
                    if exc.code == 429:
                        delay = max(
                            90, retry_seconds((exc.headers or {}).get("Retry-After"))
                        )
                    log.warning(
                        "translate_http status=%d pause_seconds=%d", exc.code, delay
                    )
                except Exception as exc:
                    reason = getattr(exc, "reason", exc)
                    log.warning(
                        "transport_error cause=%s errno=%s",
                        type(reason).__name__,
                        getattr(reason, "errno", None),
                    )
                _pause_until = time.monotonic() + delay

    with offline.LOCK:
        for model, label in (("nllb", "NLLB"), ("m2m", "M2M100")):
            if stop.is_set():
                return "", ""
            if not model_store.installed(model):
                continue
            progress("Перевожу на компьютере · " + label)
            try:
                result = offline.run(model, text, target, stop)
                if stop.is_set():
                    return "", ""
                if not result[0].strip():
                    raise ValueError()
                if providers is not None:
                    providers.add(label)
                log.info("offline_success engine=%s", label)
                return result
            except Exception as exc:
                log.error("offline_error engine=%s cause=%s", label, type(exc).__name__)
    raise TranslationError("Скачайте модель в настройках или проверьте сеть.")
