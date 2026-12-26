"""Install optional model data from fixed revisions, verifying each file before use."""

import hashlib
import json
import os
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(os.environ["LOCALAPPDATA"]) / "LumaTranslate" / "models"
MODELS = json.loads(Path(__file__).with_name("models.json").read_text(encoding="utf-8"))


def installed(model):
    try:
        return all(
            (ROOT / model / name).stat().st_size == size
            for name, (size, _) in MODELS[model]["files"].items()
        )
    except OSError:
        return False


def install(model, progress):
    spec = MODELS[model]
    folder = ROOT / model
    folder.mkdir(parents=True, exist_ok=True)
    total = sum(size for size, _ in spec["files"].values())
    done = 0
    for name, (size, digest) in spec["files"].items():
        target = folder / name
        if target.is_file() and target.stat().st_size == size:
            with target.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                    done += size
                    continue
        url = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{name}"
        checksum = hashlib.sha256()
        received = 0
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            temp = Path(f.name)
        try:
            with (
                urllib.request.build_opener().open(url, timeout=45) as response,
                temp.open("wb") as out,
            ):
                previous = -1
                while data := response.read(1024 * 1024):
                    received += len(data)
                    if received > size:
                        raise ValueError("File too large")
                    checksum.update(data)
                    out.write(data)
                    percent = (done + received) * 100 // total
                    if percent != previous:
                        progress(percent)
                        previous = percent
            if received != size or checksum.hexdigest() != digest:
                raise ValueError("Invalid model file")
            temp.replace(target)
            done += size
        finally:
            temp.unlink(missing_ok=True)
    progress(100)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=MODELS)
    install(parser.parse_args().model, lambda n: print(f"{n}%"))
