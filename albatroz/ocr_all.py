"""Reads the text in every panorama once (Apple Vision, on this Mac) and caches it in work/ocr/<file>.json.

    python ocr_all.py            # all panoramas
    python ocr_all.py 1 2        # only these stages
"""
import json
import sys
import time
from pathlib import Path

from views import load, read_all

HERE = Path(__file__).parent
OUT = HERE / "work" / "ocr"


def ocr(file):
    path = OUT / f"{Path(file).stem}.json"
    if path.exists():
        return json.loads(path.read_text())
    started = time.time()
    texts = read_all(load(HERE / "data" / "panoramas" / file))
    result = {"file": file, "seconds": round(time.time() - started, 1),
              "texts": [{"text": t, "conf": round(c, 2), "yaw": y, "pitch": p} for t, c, y, p in texts]}
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == "__main__":
    stages = {int(a) for a in sys.argv[1:]} or {1, 2, 3}
    key = [k for k in json.loads((HERE / "data/key/locations.json").read_text()) if k["stage"] in stages]
    for i, k in enumerate(key):
        if (HERE / "data/panoramas" / k["file"]).exists():
            r = ocr(k["file"])
            print(f"{i + 1}/{len(key)} {k['file']} {len(r['texts'])} texts {r['seconds']}s", flush=True)
