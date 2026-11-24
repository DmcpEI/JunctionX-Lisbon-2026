"""Experiment: 'is there room for one more item?' Largest empty patch (distance transform of the in-view, uncovered
pixels) compared with the size of one item. Writes <split>/features-room.json.

    python room.py work/validation
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

PROMPTS = ("specific", "fruit", "vegetable", "bag")

split = Path(sys.argv[1])
out = {}
for s in json.loads((split / "index.json").read_text()):
    z = np.load(split / "sam3" / f"{s['id']}.npz")
    w = int(z["shape"][1])
    valid = np.asarray(Image.open(split / "masks" / f"{s['id']}.png")) > 0
    masks = [m & valid for p in PROMPTS for m in np.unpackbits(z[f"{p}_masks"], axis=-1, count=w).astype(bool)]
    masks = [m for m in masks if m.any()]
    union = np.logical_or.reduce(masks) if masks else np.zeros_like(valid)
    empty = (valid & ~union).astype(np.uint8)
    # distance to the nearest produce pixel or out-of-view pixel: radius of the biggest empty disc
    radius = float(cv2.distanceTransform(np.pad(empty, 1), cv2.DIST_L2, 5).max())
    unit = float(np.median([m.sum() for m in masks])) if masks else 0.0
    out[s["id"]] = dict(radius=radius / max(np.sqrt(valid.sum()), 1),           # share of the area's size
                        room=radius / max(np.sqrt(unit / np.pi), 1) if unit else 99.0)  # in item radii
(split / "features-room.json").write_text(json.dumps(out) + "\n")
print(len(out), "->", split / "features-room.json")
