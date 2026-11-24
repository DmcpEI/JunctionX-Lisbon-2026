"""Accuracy and speed of each detection engine on every document set, in one process (models stay loaded, as in
the app). Sets: nos (the challenge document), heldout + heldout2 (Portuguese, used while developing) and heldout3
(multilingual, written before the engine comparison: the honest test).

    python benchmark.py rules gemma4:e4b gliner gliner+gemma4:e2b
"""
import sys
import time
from pathlib import Path

from anonymize import detect, extract, masked_text, pieces
from evaluate import compare

SETS = {"nos": [(Path("data/document.pdf"), Path("data/reference.txt"))]}
for folder in ("heldout", "heldout2", "heldout3"):
    SETS[folder] = [(p, p.with_suffix("").with_suffix(".reference.txt"))
                    for p in sorted(Path("data", folder).glob("*.txt")) if not p.name.endswith(".reference.txt")]


def run(engine, verbose=False):
    model = None if engine == "rules" else engine
    detect(["Warm-up: Ana Silva, Rua Augusta 1, Lisboa."], model)  # load models before timing
    rows = {}
    for name, docs in SETS.items():
        tp = fp = fn = 0
        seconds, leaks = 0.0, []
        for doc, ref in docs:
            lines = extract(doc)
            started = time.perf_counter()
            found = detect(lines, model)
            seconds += time.perf_counter() - started
            r = compare(ref.read_text(), masked_text(lines, pieces(lines, found)))
            hit = round(r["recall"] * r["masked_words"])
            tp, fn, fp = tp + hit, fn + r["masked_words"] - hit, fp + len(r["over_masked"])
            leaks += [f"{doc.stem} {leak}" for leak in r["leaks"]]
        precision, recall = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
        rows[name] = dict(recall=recall, precision=precision, f1=2 * precision * recall / max(precision + recall, 1e-9),
                          leaked=fn, over=fp, seconds=seconds / len(docs), leaks=leaks)
    print(f"{engine:28} " + "  ".join(f"{n}: R {r['recall']:.3f} P {r['precision']:.3f} leak {r['leaked']:3} over {r['over']:3} "
                                       f"{r['seconds']:5.1f}s/doc" for n, r in rows.items()), flush=True)
    if verbose:
        for leak in rows["heldout3"]["leaks"]:
            print(f"    leak: {leak}")
    return rows


if __name__ == "__main__":
    verbose = "-v" in sys.argv
    for engine in [a for a in sys.argv[1:] if a != "-v"]:
        run(engine, verbose)
