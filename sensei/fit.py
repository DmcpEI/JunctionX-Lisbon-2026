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
    grid = np.linspace(0, 1.5, 61)
    return max(((sum(points(rule(x, e, f), y) for x, y in zip(xs, ys)), e, f) for e in grid for f in grid if f >= e))[1:]


def table(split):
    index = json.loads((split / "index.json").read_text())
    features = json.loads((split / "features-sam3.json").read_text())
    truth = json.loads(Path(__file__).with_name("data").joinpath("validation-annotations.json").read_text())
    references = area_references()
    rows = []
    for s in index:
        t = truth.get(s["camera"], {}).get(s["image"], {}).get(s["area_id"])
        if t:
            f = features[s["id"]]
            for group, ref in references.get(s["area_id"], {}).items():
                f[group]["relative"] = f[group]["coverage"] / max(ref["coverage"], 1e-3)
                f[group]["relative_count"] = f[group]["count"] / max(ref["count"], 1)
            rows.append((s, f, t))
    return rows


def area_references(train=Path("work/train"), q=90):
    """Each area's own 'full': the 90th percentile of its coverage and count over the training day (no labels needed)."""
    if not (train / "features-sam3.json").exists():
        return {}
    features = json.loads((train / "features-sam3.json").read_text())
    by_area = {}
    for s in json.loads((train / "index.json").read_text()):
        by_area.setdefault(s["area_id"], []).append(features[s["id"]])
    return {area: {g: {k: float(np.percentile([f[g][k] for f in fs], q)) for k in ("coverage", "count")}
                   for g in fs[0]} for area, fs in by_area.items()}


def vector(f):
    return [v for g in ("specific", "generic", "all") for k, v in f[g].items()]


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
        for kind in [k for k in ("coverage", "relative", "relative_count") if k in rows[0][1][group]]:
            preds = {}
            for cam in cameras:
                train = [i for i, (s, _, _) in enumerate(rows) if s["camera"] != cam]
                e, f = fit_rule([rows[i][1][group][kind] for i in train], [ys[i] for i in train])
                preds.update({i: rule(feat[group][kind], e, f) for i, (s, feat, _) in enumerate(rows) if s["camera"] == cam})
            e, f = fit_rule([r[1][group][kind] for r in rows], ys)
            print(f"{kind} rule ({group}), leave-one-camera-out: {sum(points(preds[i], y) for i, y in enumerate(ys))}"
                  f"  | fitted on all (optimistic): {sum(points(rule(r[1][group][kind], e, f), y) for r, y in zip(rows, ys))}")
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
        print(f"{name} on {X.shape[1]} mask features, leave-one-camera-out: {total}")


if __name__ == "__main__":
    main()
