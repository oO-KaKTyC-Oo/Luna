import json
import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler


def create_history(path):
    history = logging.getLogger("translation_history")
    history.propagate = False
    history.setLevel(logging.INFO)
    history.addHandler(
        RotatingFileHandler(
            path, maxBytes=1024 * 1024, backupCount=1, encoding="utf-8", delay=True
        )
    )
    return history


def record(history, job, target, records):
    now = datetime.now().astimezone().isoformat(timespec="milliseconds")
    for number, (text, answer, lang, provider) in enumerate(records, 1):
        history.info(
            json.dumps(
                dict(
                    time=now,
                    job=job,
                    block=number,
                    engine=provider,
                    source=lang or "auto",
                    target=target,
                    input=text,
                    output=answer,
                ),
                ensure_ascii=False,
            )
        )
