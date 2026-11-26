"""The stock classifier as the app runs it: the 3 MB YOLO11n-cls trained by train_cls.py (labels: Sensei's rule),
exported to ONNX and run with onnxruntime on the CPU, no PyTorch. Same preprocessing and the same cost-aware decision
as the evaluated pipeline: probabilities divided by the training label shares, then the level with the best expected
Sensei points.

    python banca/model.py          # check: the validation score must equal the evaluated pipeline's
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
import sys  # noqa: E402
WEIGHTS = (Path(sys._MEIPASS) / "best.onnx") if hasattr(sys, "_MEIPASS") else ROOT / "work/cls-sensei-rule/best.onnx"
LEVELS = ("empty", "half", "full")
ORDER = ("empty", "full", "half")  # the network's output order
PAYOFF = np.array([[1, -2, -2], [-3, 1, -2], [-3, -3, 1]])  # row = predicted, column = truth
SHARE = np.array([22, 142, 436], float) / 600  # training labels (data/sensei-rule-labels.json): empty, half, full
_SESSION = None


def session():
    global _SESSION
    if _SESSION is None:
        import onnxruntime as ort
        _SESSION = ort.InferenceSession(str(WEIGHTS), providers=["CPUExecutionProvider"])
    return _SESSION


def square(image):
    image = image.convert("RGB")
    side = max(image.size)
    canvas = Image.new("RGB", (side, side))  # black, like out-of-view pixels
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return canvas


def probabilities(crops):
    """[PIL crop] -> array (n, 3) of P(empty, half, full)."""
    if not crops:
        return np.zeros((0, 3))
    x = np.stack([np.asarray(square(c).resize((224, 224), Image.BILINEAR), np.float32).transpose(2, 0, 1) / 255 for c in crops])
    out = np.concatenate([session().run(None, {"images": x[i:i + 1]})[0] for i in range(len(x))])  # exported with batch 1
    return out[:, [ORDER.index(level) for level in LEVELS]]


def decide(p):
    """P(empty, half, full) -> (level, value): uniform prior, then the best expected points."""
    q = np.asarray(p) / SHARE
    level = LEVELS[int((PAYOFF @ (q / q.sum())).argmax())]
    return level, {"empty": 0, "half": 0.5, "full": 1}[level]


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    from score import score
    index = json.loads((ROOT / "work/validation/index.json").read_text())
    stored = json.loads((ROOT / "work/validation/pred-sensei-rule.json").read_text())
    probs = probabilities([Image.open(ROOT / f"work/validation/crops/{s['id']}.png") for s in index])
    diff = max(abs(probs[i] - np.array(stored[s["id"]])).max() for i, s in enumerate(index))
    submission, same = {}, 0
    for i, s in enumerate(index):
        level, value = decide(probs[i])
        same += level == decide(stored[s["id"]])[0]
        submission.setdefault(s["camera"], {}).setdefault(s["image"], {})[s["area_id"]] = dict(
            planogram_compliant=True, stock_level=level, stock_value=value)
    truth = json.loads((ROOT / "data/validation-annotations.json").read_text())
    result = score(truth, submission)
    print(f"largest probability difference vs PyTorch: {diff:.4f}; same decision on {same}/{len(index)} crops")
    print(json.dumps(result))
