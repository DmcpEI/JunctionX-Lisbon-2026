"""Word-level score of an anonymised document against a reference (each masked word is one `*`, punctuation kept).

    python evaluate.py data/reference.txt out/submission.txt

Precision / recall / F1 over masked words, exact lines, and the words that leaked (masked in the reference, kept in
the submission) — leaks are what matters for privacy.
"""
import argparse
import re
from pathlib import Path


def masked(token):
    return bool(re.fullmatch(r"[^\w*]*\*[^\w*]*", token))  # "*", "*,", "(*", "#*", "<*>"


def compare(reference, submission):
    ref = [l.split() for l in reference.splitlines() if l.strip()]
    sub = [l.split() for l in submission.splitlines() if l.strip()]
    tp = fp = fn = exact = 0
    leaks, extra = [], []
    for i, r in enumerate(ref):
        s = sub[i] if i < len(sub) else []
        exact += r == s
        if len(r) != len(s):  # word count differs: every reference mask on this line counts as missed
            fn += sum(map(masked, r))
            fp += sum(map(masked, s))
            leaks.append(f"line {i + 1}: word count differs: {' '.join(s)!r}")
            continue
        for a, b in zip(r, s):
            if masked(a) and masked(b):
                tp += 1
            elif masked(a):
                fn += 1
                leaks.append(f"line {i + 1}: {b!r}")
            elif masked(b):
                fp += 1
                extra.append(f"line {i + 1}: {a!r}")
    precision, recall = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    return dict(lines=len(ref), lines_submitted=len(sub), exact_lines=exact, masked_words=tp + fn,
                precision=round(precision, 3), recall=round(recall, 3),
                f1=round(2 * precision * recall / max(precision + recall, 1e-9), 3), leaks=leaks, over_masked=extra)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reference", type=Path)
    parser.add_argument("submission", type=Path)
    args = parser.parse_args()
    result = compare(args.reference.read_text(), args.submission.read_text())
    for key, value in result.items():
        if isinstance(value, list):
            print(f"{key}: {len(value)}")
            for v in value:
                print(f"  {v}")
        else:
            print(f"{key}: {value}")
