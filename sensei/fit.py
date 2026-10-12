"""How well do mask features predict Sensei's stock labels? Leave-one-camera-out on the validation set: thresholds or
a small classifier are fitted on 13 cameras and scored on the 14th, so every area is predicted by a rule that never
saw its camera. Stock points only (+1 / -2 under / -3 over); identification is reported separately.

    python fit.py work/validation
"""
import argparse
import json
from pathlib import Path

import numpy as np

LEVELS = ("empty", "half", "full")
VALUE = dict(empty=0, half=0.5, full=1)
PAYOFF = np.array([[1, -2, -2], [-3, 1, -2], [-3, -3, 1]])  # row = predicted, column = truth


def points(pred, truth):
    d = VALUE[pred] - VALUE[truth]
    return 1 if d == 0 else -2 if d < 0 else -3


def rule(x, e, f):
    return "empty" if x < e else "full" if x >= f else "half"


def fit_rule(xs, ys):
    grid = np.linspace(0, 1, 41)
    return max(((sum(points(rule(x, e, f), y) for x, y in zip(xs, ys)), e, f) for e in grid for f in grid if f >= e))[1:]


def table(split):
    index = json.loads((split / "index.json").read_text())
    features = json.loads((split / "features-sam3.json").read_text())
    truth = json.loads(Path(__file__).with_name("data").joinpath("validation-annotations.json").read_text())
    rows = []
    for s in index:
        t = truth.get(s["camera"], {}).get(s["image"], {}).get(s["area_id"])
        if t:
            rows.append((s, features[s["id"]], t))
    return rows


def vector(f):
    return [f[g][k] for g in ("specific", "generic", "all") for k in ("coverage", "count", "unit")]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split", type=Path)
    args = parser.parse_args()
    rows = table(args.split)
    cameras = sorted({s["camera"] for s, _, _ in rows})
    ys = [t["stock_level"] for _, _, t in rows]
    print(f"{len(rows)} areas, {len(cameras)} cameras; identification if always compliant: "
          f"{sum(1 if t['planogram_compliant'] else -2 for _, _, t in rows)}")
    for level in LEVELS:
        print(f"  '{level}' everywhere: {sum(points(level, y) for y in ys)}")
    for group in ("specific", "generic", "all"):
        preds = [None] * len(rows)
        for cam in cameras:
            train = [i for i, (s, _, _) in enumerate(rows) if s["camera"] != cam]
            e, f = fit_rule([rows[i][1][group]["coverage"] for i in train], [ys[i] for i in train])
            for i, (s, feat, _) in enumerate(rows):
                if s["camera"] == cam:
                    preds[i] = rule(feat[group]["coverage"], e, f)
        print(f"coverage rule ({group}), leave-one-camera-out: {sum(points(p, y) for p, y in zip(preds, ys))}"
              f"  | fitted on all (optimistic): {fit_rule([r[1][group]['coverage'] for r in rows], ys)}")
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    X, Y = np.array([vector(f) for _, f, _ in rows]), np.array([LEVELS.index(y) for y in ys])
    for name, make in (("logistic", lambda: LogisticRegression(max_iter=2000, C=1.0)),
                       ("boosted trees", lambda: HistGradientBoostingClassifier(max_depth=3, max_iter=100, learning_rate=0.05))):
        total = 0
        for cam in cameras:
            test = np.array([s["camera"] == cam for s, _, _ in rows])
            model = make().fit(X[~test], Y[~test])
            proba = np.zeros((test.sum(), 3))
            proba[:, model.classes_] = model.predict_proba(X[test])
            pred = (proba @ PAYOFF.T).argmax(1)  # expected Sensei points per predicted level
            total += sum(points(LEVELS[p], LEVELS[y]) for p, y in zip(pred, Y[test]))
        print(f"{name} on 9 mask features, leave-one-camera-out: {total}")


if __name__ == "__main__":
    main()
