"""Per-crop stock features from instance masks (SAM 3 teacher now, YOLO student later), inside the camera view only:
coverage = share of the in-view area covered by the union of masks; count = number of instances; unit = median
instance size as a share of the in-view area.

    python features.py work/validation            # reads <split>/sam3/*.npz -> <split>/features-sam3.json
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

GROUPS = dict(specific=("specific",), generic=("fruit", "vegetable", "bag"), all=("specific", "fruit", "vegetable", "bag"))


def measure(masks, valid):
    """masks: list of (h, w) bool arrays."""
    real = max(int(valid.sum()), 1)
    union = np.zeros(valid.shape, bool)
    sizes = []
    for m in masks:
        m = m & valid
        if m.any():
            union |= m
            sizes.append(m.sum() / real)
    return dict(coverage=float(union.sum() / real), count=len(sizes), unit=float(np.median(sizes)) if sizes else 0.0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split", type=Path)
    args = parser.parse_args()
    out = {}
    for sample in json.loads((args.split / "index.json").read_text()):
        z = np.load(args.split / "sam3" / f"{sample['id']}.npz")
        w = int(z["shape"][1])
        valid = np.asarray(Image.open(args.split / "masks" / f"{sample['id']}.png")) > 0
        masks = {p: list(np.unpackbits(z[f"{p}_masks"], axis=-1, count=w).astype(bool)) for p in GROUPS["all"]}
        out[sample["id"]] = {g: measure([m for p in prompts for m in masks[p]], valid) for g, prompts in GROUPS.items()}
    (args.split / "features-sam3.json").write_text(json.dumps(out) + "\n")
    print(f"{len(out)} crops -> {args.split / 'features-sam3.json'}")


if __name__ == "__main__":
    main()
