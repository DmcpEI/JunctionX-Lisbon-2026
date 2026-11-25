"""Scores findings against an answer key (data/key/README.md explains the keys).

    python evaluate.py samples            # scan data/samples, score against samples.json + network.json
    python evaluate.py heldout -v         # our held-out set, listing every miss and false alarm
    python evaluate.py samples --findings other-tool.json   # score another tool's findings (same JSON format)
    python evaluate.py heldout --core     # leave out the hashes implied by TLS/SSH suites and policies

Recall = required key entries found; precision = reported findings that are in the key (matching an optional entry
counts neither way); tier / broken / param accuracy over the entries found (tier only for algorithms).
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from scan import scan

HERE = Path(__file__).parent
SETS = {"samples": ("data/samples", ["samples.json", "network.json"]), "heldout": ("data/heldout", ["heldout.json"])}
TIERS = json.loads((HERE / "data/key/tiers.json").read_text())


def norm(asset):
    asset = {"ECDHE": "ECDH"}.get(asset, asset)
    if asset.startswith("HMAC-"):
        h = asset[5:]
        return {"MD5": "MD5"}.get(h, h.replace("SHA", "SHA-", 1) if not h.startswith("SHA-") else h)
    return asset


def truth(entry):
    k = f"{entry['asset']}:{entry['param']}" if entry.get("param") else entry["asset"]
    tier = next((t for t in ("critical", "medium", "safe", "none") if k in TIERS[t] or entry["asset"] in TIERS[t]), "?")
    return tier, k in TIERS["broken"] or entry["asset"] in TIERS["broken"]


def kind(file):
    f = file.lower()
    if f.endswith((".py", ".java", ".go")):
        return "code"
    if f.endswith((".pcap", ".pcapng")):
        return "network"
    if f.endswith(".json"):
        return "cloud"
    if "config" in f or f.endswith(".conf"):
        return "configs"
    return "certs"


def suite_hash(e):
    """A hash that comes with a TLS/SSH cipher suite, key exchange or load balancer policy, not chosen on its own."""
    return (norm(e["asset"]).startswith(("SHA", "MD5")) and
            (kind(e["file"]) in ("network", "configs") or "listener" in (e.get("where") or "")))


def compare(findings, key):
    keyed = defaultdict(list)
    for e in key:
        keyed[(e["file"], e.get("where"))].append(e)
    stats = defaultdict(lambda: defaultdict(int))
    misses, false_alarms, wrong = [], [], []
    hit = set()
    for f in findings:
        place = (f["file"], f.get("where"))
        match = [e for e in keyed.get(place, []) if norm(e["asset"]) == norm(f["asset"])
                 and (not e.get("param") or not f.get("param") or e["param"] == f["param"])]
        s = stats[kind(f["file"])]
        if not match:
            if not f.get("offered"):
                s["false alarms"] += 1
                false_alarms.append(f"{f['file']} {f.get('where') or ''} {f['asset']} {f.get('param') or ''}")
            continue
        exact = [e for e in match if e["asset"] == f["asset"]]
        match = exact or match  # SHA-1 and HMAC-SHA1 at one endpoint each claim their own entry
        required = [e for e in match if not e.get("optional")]
        for e in required:
            if id(e) in hit:
                continue
            hit.add(id(e))
            s["found"] += 1
            tier, broken = truth(e)
            if tier != "none":  # weaknesses that are not algorithms (TLS 1.0, ECB) have no quantum tier
                s["tier scored"] += 1
                s["tier right"] += f["tier"] == tier
            s["broken right"] += f["broken"] == broken
            if (tier != "none" and f["tier"] != tier) or f["broken"] != broken:
                wrong.append(f"{e['file']} {e.get('where') or ''} {e['asset']}: said {f['tier']}"
                             f"{' broken' if f['broken'] else ''}, key {tier}{' broken' if broken else ''}")
            if e.get("param"):
                s["param stated"] += 1
                s["param right"] += f.get("param") == e["param"]
        if required:
            s["true"] += 1
        elif not f.get("offered"):
            s["optional"] += 1
    for e in key:
        if not e.get("optional"):
            stats[kind(e["file"])]["required"] += 1
            if id(e) not in hit:
                misses.append(f"{e['file']} {e.get('where') or ''} {e['asset']} {e.get('param') or ''}")
    return stats, misses, false_alarms, wrong


def report(stats):
    total = defaultdict(int)
    print(f"{'':9} {'recall':>8} {'precision':>9} {'tier':>6} {'broken':>7} {'param':>6}   found/required, false alarms")
    for k in sorted(stats) + ["all"]:
        s = total if k == "all" else stats[k]
        if k != "all":
            for x, v in s.items():
                total[x] += v
        found, req, fa = s["found"], s["required"], s["false alarms"]
        print(f"{k:9} {found / max(req, 1):8.3f} {s['true'] / max(s['true'] + fa, 1):9.3f} "
              f"{s['tier right'] / max(s['tier scored'], 1):6.3f} {s['broken right'] / max(found, 1):7.3f} "
              f"{s['param right'] / max(s['param stated'], 1):6.3f}   {found}/{req}, {fa}")
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("set", choices=SETS)
    parser.add_argument("--findings", type=Path)
    parser.add_argument("--core", action="store_true", help="skip hashes implied by TLS/SSH suites and policies")
    parser.add_argument("-v", action="store_true")
    args = parser.parse_args()
    root, keys = SETS[args.set]
    key = [e for k in keys for e in json.loads((HERE / "data/key" / k).read_text())]
    findings = json.loads(args.findings.read_text()) if args.findings else scan(HERE / root)
    findings = [f for f in findings if f["asset"] != "library"]  # dependencies are not primitives: no key entries
    if args.core:
        key = [e for e in key if not suite_hash(e)]
        findings = [f for f in findings if not suite_hash(f)]
    stats, misses, false_alarms, wrong = compare(findings, key)
    report(stats)
    if args.v:
        for title, items in (("missed", misses), ("false alarms", false_alarms), ("wrong tier/broken", wrong)):
            print(f"\n{title} ({len(items)}):")
            for i in sorted(set(items)):
                print("  " + i)


if __name__ == "__main__":
    main()
