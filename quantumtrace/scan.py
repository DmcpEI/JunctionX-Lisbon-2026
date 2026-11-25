"""QuantumTrace rematch: find the cryptography a quantum computer will break, in code, captures, configs,
certificates and AWS exports. Python standard library only.

    python scan.py data/samples                        # table in the terminal
    python scan.py data/samples --json findings.json   # every finding
    python scan.py data/samples --cbom cbom.json       # CycloneDX 1.6 CBOM
    python scan.py data/samples --html report.html     # one-file report to share
    python scan.py ./repo --fail-on critical           # exit 1 for CI when something Shor-breakable is found
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from cloud_scan import scan_cloud
from code_scan import SCANNERS
from file_scan import is_config, scan_config, scan_der_or_pem, scan_ssh_keys
from net_scan import scan_capture
from rules import classify, name

SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
CERT = {".pem", ".crt", ".cer", ".der", ".csr", ".key", ".p7b"}


def scan_file(path, rel):
    suffix, low = path.suffix.lower(), path.name.lower()
    try:
        if suffix in SCANNERS:
            return SCANNERS[suffix](rel, path.read_text(errors="replace"))
        if suffix in (".pcap", ".pcapng", ".cap"):
            return scan_capture(rel, path.read_bytes())
        if suffix == ".json":
            return scan_cloud(rel, json.loads(path.read_text()))
        if suffix in CERT:
            return scan_der_or_pem(rel, path.read_bytes())
        if suffix == ".pub" or low in ("authorized_keys", "known_hosts"):
            return scan_ssh_keys(rel, path.read_text(errors="replace"))
        if path.stat().st_size < 1_000_000:
            text = path.read_text(errors="replace")
            if is_config(path, text):
                return scan_config(rel, text)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError, IndexError):
        return []
    return []


def merge(findings):
    """One finding per (file, where, asset, param): a sized finding replaces the unsized one for the same asset,
    and something used anywhere is not 'offered only'."""
    groups = defaultdict(list)
    for f in findings:
        groups[(f["file"], f.get("where"))].append(f)
    out = []
    for items in groups.values():
        sized = {f["asset"] for f in items if f.get("param")}
        merged = {}
        for f in items:
            if not f.get("param") and f["asset"] in sized:
                continue
            k = (f["asset"], f.get("param"))
            if k not in merged:
                merged[k] = dict(f, lines=[f["line"]] if f.get("line") else [], count=1)
            else:
                m = merged[k]
                m["count"] += 1
                m["offered"] = m.get("offered", False) and f.get("offered", False)
                if f.get("line") and f["line"] not in m["lines"]:
                    m["lines"].append(f["line"])
        out += merged.values()
    return [classify(f) for f in out]


def scan(root):
    root = Path(root)
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file()
                                                and not SKIP & set(p.relative_to(root).parts))
    found = []
    for p in files:
        found += scan_file(p, p.name if root.is_file() else str(p.relative_to(root)))
    return merge(found)


ORDER = {"critical": 0, "medium": 1, "none": 2, "unknown": 3, "safe": 4}


def score(findings):
    """Quantum risk score 0-100 (higher is safer) and a grade: what share of the inventory is critical or medium,
    weighted 3:1, with things already broken today counting extra."""
    used = [f for f in findings if not f.get("offered") and f["tier"] in ("critical", "medium", "safe")]
    if not used:
        return 100, "A"
    weight = sum(3 if f["tier"] == "critical" else 1 if f["tier"] == "medium" else 0 for f in used)
    broken = sum(f["broken"] for f in used)
    risk = (weight + broken) / (3 * len(used) + len(used))
    value = round(100 * (1 - risk))
    grade = "A" if value >= 90 else "B" if value >= 75 else "C" if value >= 60 else "D" if value >= 40 else "F"
    return value, grade


def table(findings):
    rows = sorted(findings, key=lambda f: (ORDER[f["tier"]], not f["broken"], f["file"], f.get("where") or ""))
    for f in rows:
        if f.get("offered"):
            continue
        where = f.get("where") or (f"line {','.join(map(str, f['lines'][:3]))}" if f["lines"] else "")
        flag = " BROKEN" if f["broken"] else ""
        print(f"{f['tier'].upper():8}{flag:7} {name(f['asset'], f.get('param')):22} {f['file']}  {where}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--cbom", type=Path)
    parser.add_argument("--html", type=Path)
    parser.add_argument("--fail-on", choices=["critical", "medium"])
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    findings = scan(args.path)
    value, grade = score(findings)
    if not args.quiet:
        table(findings)
        used = [f for f in findings if not f.get("offered")]
        tiers = defaultdict(int)
        for f in used:
            tiers[f["tier"]] += 1
        print(f"\n{len(used)} findings: {tiers['critical']} critical, {tiers['medium']} medium, "
              f"{tiers['safe']} safe, {sum(f['broken'] for f in used)} broken today "
              f"(+{len(findings) - len(used)} offered by servers but not used). "
              f"Quantum risk score {value}/100 (grade {grade}).")
    if args.json:
        args.json.write_text(json.dumps(findings, indent=1))
    if args.cbom:
        from cbom import cbom
        args.cbom.write_text(json.dumps(cbom(findings, args.path), indent=1))
    if args.html:
        from report import html
        args.html.write_text(html(findings, args.path, value, grade))
    if args.fail_on:
        bad = {"critical"} if args.fail_on == "critical" else {"critical", "medium"}
        if any(f["tier"] in bad and not f.get("offered") for f in findings):
            sys.exit(1)


if __name__ == "__main__":
    main()
