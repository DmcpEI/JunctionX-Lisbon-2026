"""Train the 3 MB YOLO11n classifier (empty / half / full) on square-padded training crops and score it on Sensei's
validation set. Runs on a laptop CPU in a few minutes.

    python train_cls.py data/sensei-rule-labels.json --name sensei-rule

Saves work/cls-<name>/best.pt and work/validation/pred-<name>.json (P(empty/half/full) per crop), then prints the
validation score with the cost-aware decision (no tuning on validation): probabilities are divided by the training
label shares (uniform prior; our labels are 73% full), then the level with the best expected Sensei points is picked.
"""
import argparse
import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from score import score

LEVELS = ("empty", "half", "full")
PAYOFF = np.array([[1, -2, -2], [-3, 1, -2], [-3, -3, 1]])  # row = predicted, column = truth


def square(path):
    image = Image.open(path).convert("RGB")
    side = max(image.size)
    canvas = Image.new("RGB", (side, side))  # black, like out-of-view pixels
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return canvas


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--weights", default="yolo11n-cls.pt")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    from ultralytics import YOLO
    labels = json.loads(args.labels.read_text())
    root = Path(f"work/cls-{args.name}").resolve()
    shutil.rmtree(root, ignore_errors=True)
    for split in ("train", "val"):
        for level in LEVELS:
            (root / "data" / split / level).mkdir(parents=True)
    for sample, level in labels.items():
        square(f"work/train/crops/{sample}.png").save(root / "data" / "train" / level / f"{sample}.png")
    for level in LEVELS:  # ultralytics wants a val split; the real test is Sensei's validation below
        first = next(s for s, l in labels.items() if l == level)
        shutil.copy(root / "data" / "train" / level / f"{first}.png", root / "data" / "val" / level)
    model = YOLO(args.weights)
    model.train(data=str(root / "data"), epochs=args.epochs, imgsz=224, batch=32, device=args.device, project=str(root),
                name="run", exist_ok=True, verbose=False, plots=False, seed=0, val=False)
    shutil.copy(model.trainer.last, root / "best.pt")

    index = json.loads(Path("work/validation/index.json").read_text())
    model = YOLO(root / "best.pt")
    share = np.array([list(labels.values()).count(level) for level in LEVELS], float) / len(labels)
    probs, submission = {}, {}
    for s in index:
        p = model.predict(square(f"work/validation/crops/{s['id']}.png"), imgsz=224, device=args.device, verbose=False)[0]
        named = dict(zip(model.names.values(), p.probs.data.tolist()))
        probs[s["id"]] = [named[level] for level in LEVELS]
        p = np.array(probs[s["id"]]) / share
        level = LEVELS[int((PAYOFF @ (p / p.sum())).argmax())]
        submission.setdefault(s["camera"], {}).setdefault(s["image"], {})[s["area_id"]] = dict(
            planogram_compliant=True, stock_level=level, stock_value=dict(empty=0, half=0.5, full=1)[level])
    Path(f"work/validation/pred-{args.name}.json").write_text(json.dumps(probs) + "\n")
    Path(f"work/validation/submission-{args.name}.json").write_text(json.dumps(submission, indent=1) + "\n")
    truth = json.loads(Path("data/validation-annotations.json").read_text())
    print(json.dumps(score(truth, submission), indent=1))


if __name__ == "__main__":
    main()
