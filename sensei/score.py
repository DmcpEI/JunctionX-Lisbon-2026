"""Sensei's scoring: per labelled area, identification +1 right / -2 wrong; stock +1 right, -2 too low, -3 too high;
a missing area costs -5. Maximum = 2 x areas (578 on the validation set). Extra predictions are ignored.

    python score.py data/validation-annotations.json work/validation/submission.json
"""
import argparse
import json
from pathlib import Path

LEVELS = {"empty": 0, "half": 0.5, "full": 1}


def flatten(data):
    return {(camera, image, area): pred for camera, images in data.items()
            for image, areas in images.items() for area, pred in areas.items()}


def score(truth, predictions):
    truth, predictions = flatten(truth), flatten(predictions)
    counts = dict(areas=len(truth), missing=0, identification_correct=0, identification_wrong=0,
                  stock_correct=0, stock_under=0, stock_over=0)
    total = 0
    for key, target in truth.items():
        pred = predictions.get(key)
        if pred is None:
            counts["missing"] += 1
            total -= 5
            continue
        assert pred["stock_value"] == LEVELS[pred["stock_level"]], f"stock_value does not match stock_level: {key}"
        right = pred["planogram_compliant"] == target["planogram_compliant"]
        counts["identification_correct" if right else "identification_wrong"] += 1
        total += 1 if right else -2
        delta = pred["stock_value"] - target["stock_value"]
        outcome = "stock_correct" if delta == 0 else "stock_under" if delta < 0 else "stock_over"
        counts[outcome] += 1
        total += {"stock_correct": 1, "stock_under": -2, "stock_over": -3}[outcome]
    return {**counts, "score": total, "maximum": 2 * len(truth)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("truth", type=Path)
    parser.add_argument("predictions", type=Path)
    args = parser.parse_args()
    print(json.dumps(score(json.loads(args.truth.read_text()), json.loads(args.predictions.read_text())), indent=2))
