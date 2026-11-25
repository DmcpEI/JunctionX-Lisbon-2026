"""Site recognition: does this panorama show a place we already know? On-device image feature prints
(Apple Vision VNGenerateImageFeaturePrintRequest) of eight views around each panorama; two panoramas are compared by
their best-matching pair of views, so the camera's rotation does not matter.

    python retrieve.py index 1 2 3      # feature prints for these stages -> work/prints/<file>.npy
    python retrieve.py check            # leave-one-out on the development set: is the nearest known panorama close?
"""
import json
import sys
from pathlib import Path

import numpy as np

from score import haversine
from views import jpeg, load, perspective

HERE = Path(__file__).parent
OUT = HERE / "work" / "prints"
_KEY = HERE / "data/key/locations.json"
KEY = json.loads(_KEY.read_text()) if _KEY.exists() else []  # absent in the packaged app
YAWS = list(range(-180, 180, 45))


def feature_print(array):
    import Vision
    from Foundation import NSData
    data = jpeg(array, 90)
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(NSData.dataWithBytes_length_(data, len(data)), None)
    request = Vision.VNGenerateImageFeaturePrintRequest.alloc().init()
    handler.performRequests_error_([request], None)
    obs = request.results()[0]
    raw = bytes(obs.data())
    dtype = np.float32 if obs.elementType() == 1 else np.float64
    return np.frombuffer(raw, dtype=dtype).astype(np.float32)


def prints(file):
    path = OUT / f"{Path(file).stem}.npy"
    if path.exists():
        return np.load(path)
    pano = load(HERE / "data/panoramas" / file)
    vecs = np.stack([feature_print(perspective(pano, yaw, 0, 90, 512, 384)) for yaw in YAWS])
    OUT.mkdir(parents=True, exist_ok=True)
    np.save(path, vecs)
    return vecs


def distance(a, b):
    """Smallest distance between any view of a and any view of b (Euclidean on feature prints)."""
    d = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=-1)
    return float(d.min())


def neighbours(file, known, k=5):
    """[(distance, known item)] nearest first. `known` is a list of key entries (with lat/lon)."""
    q = prints(file)
    scored = [(distance(q, prints(o["file"])), o) for o in known if o["file"] != file]
    return sorted(scored, key=lambda x: x[0])[:k]


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "index":
        stages = {int(a) for a in sys.argv[2:]} or {1, 2, 3}
        items = [k for k in KEY if k["stage"] in stages and (HERE / "data/panoramas" / k["file"]).exists()]
        for i, k in enumerate(items):
            prints(k["file"])
            print(f"\r{i + 1}/{len(items)}", end="", flush=True)
        print()
    elif cmd == "check":
        dev = [k for k in KEY if k["stage"] in (1, 2) and (HERE / "data/panoramas" / k["file"]).exists()]
        rows = []
        for k in dev:
            (d, o), *_ = neighbours(k["file"], dev, 1)
            rows.append((d, haversine((k["lat"], k["lon"]), (o["lat"], o["lon"])), k["notes"], o["notes"]))
        rows.sort()
        for d, m, a, b in rows:
            print(f"{d:6.3f} {m / 1000:8.2f} km  {a[:28]:28} <- {b[:28]}")
