#!/usr/bin/env python3
"""pre-commit hook: blocks a commit that adds Shor-breakable or already-broken cryptography.

Findings listed in .cifra-baseline.json (scan.py --update-baseline) are accepted. Set CIFRA_FAIL_ON=medium to be
stricter, or =none to only report.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rules import name  # noqa: E402
from scan import apply_baseline, merge, scan_file  # noqa: E402

fail_on = os.environ.get("CIFRA_FAIL_ON", "critical")
found = []
for arg in sys.argv[1:]:
    p = Path(arg)
    if p.is_file():
        found += scan_file(p, arg)
findings = merge(found)
if Path(".cifra-baseline.json").exists():
    apply_baseline(findings, ".cifra-baseline.json")
bad = {"critical": {"critical"}, "medium": {"critical", "medium"}}.get(fail_on, set())
blocking = [f for f in findings if not f.get("offered") and not f.get("accepted") and (f["tier"] in bad or (bad and f["broken"]))]
for f in sorted(blocking, key=lambda f: (f["file"], f.get("lines") or [0])):
    where = f.get("where") or (str(f["lines"][0]) if f.get("lines") else "")
    print(f"{f['file']}{':' + where if where else ''}: {name(f['asset'], f.get('param'))} is {f['tier']}"
          f"{' and broken today' if f['broken'] else ''}. {f.get('fix') or ''}".rstrip())
if blocking:
    print(f"\nCifra: {len(blocking)} finding(s). Fix them, or accept with: python scan.py . --update-baseline .cifra-baseline.json")
sys.exit(1 if blocking else 0)
