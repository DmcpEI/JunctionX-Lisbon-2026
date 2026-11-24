"""Run the anonymiser on the NOS document and the held-out documents (written before the pipeline saw them) and
total the word-level scores per model.

    python benchmark.py gemma4:e4b qwen3.5:4b rules
"""
import subprocess
import sys
from pathlib import Path

from evaluate import compare

DOCS = [(Path("data/document.pdf"), Path("data/reference.txt"), "nos")] + [
    (p, p.with_suffix("").with_suffix(".reference.txt"), folder)
    for folder in ("heldout", "heldout2")
    for p in sorted(Path("data", folder).glob("*.txt")) if not p.name.endswith(".reference.txt")]

for model in sys.argv[1:]:
    totals = {}
    for doc, ref, group in DOCS:
        out = Path("out") / model.replace(":", "-") / group / doc.stem
        flags = ["--no-llm"] if model == "rules" else ["--model", model]
        subprocess.run([sys.executable, "anonymize.py", str(doc), "--out", str(out), *flags], check=True, capture_output=True)
        r = compare(ref.read_text(), (out / "submission.txt").read_text())
        t = totals.setdefault(group, dict(tp=0, fp=0, fn=0, lines=0, exact=0, leaks=[]))
        t["tp"] += round(r["recall"] * r["masked_words"])
        t["fn"] += r["masked_words"] - round(r["recall"] * r["masked_words"])
        t["fp"] += len(r["over_masked"])
        t["lines"] += r["lines"]
        t["exact"] += r["exact_lines"]
        t["leaks"] += [f"{doc.stem} {leak}" for leak in r["leaks"]]
    for group, t in totals.items():
        p, rec = t["tp"] / max(t["tp"] + t["fp"], 1), t["tp"] / max(t["tp"] + t["fn"], 1)
        print(f"{model:14} {group:8} precision {p:.3f} recall {rec:.3f} f1 {2 * p * rec / max(p + rec, 1e-9):.3f} "
              f"exact lines {t['exact']}/{t['lines']} leaked words {t['fn']} over-masked {t['fp']}")
        for leak in t["leaks"]:
            print(f"    leak: {leak}")
