"""Migration plan: findings grouped by place (a file, an endpoint, a cloud resource) and put in order.

Order follows Mosca's inequality: if data must stay secret for X years and migrating takes Y years, it is already
at risk when X + Y exceeds Z, the years until a cryptographically relevant quantum computer (CRQC). Z is an
assumption the user sets (default: 2035, the date by which NIST IR 8547 disallows RSA and elliptic curves and the EU
roadmap ends the transition).

Waves:
  now       broken today on a normal computer (MD5, SHA-1, RSA-1024, TLS 1.0, ECB, plain HTTP...)
  by 2030   harvest-now-decrypt-later exposure (key exchange, RSA key transport, encryption keys) and long-lived
            signatures (roots, code and firmware signing); EU roadmap: high-risk systems by the end of 2030,
            NIST IR 8547: 112-bit RSA/ECC deprecated after 2030
  by 2035   everything else that is Shor- or Grover-weak
"""
import csv
import io
import re
from collections import defaultdict
from datetime import date

from fixes import suggest

KEY_EXCHANGE = {"DH", "ECDH", "X25519", "X448"}
LONG_LIVED = ("root", " ca", "certificate authority", "firmware", "release", "codesign", "code-sign", "attestation",
              "license", "signing")
EFFORT_YEARS = {"S": 0.25, "M": 1.0, "L": 2.0}


def harvest_risk(f):
    """Recorded today, decrypted later: key exchange, and RSA where it carries keys (captures, policies, KMS encryption)."""
    if f["tier"] != "critical" or f.get("offered"):
        return False
    return f["asset"] in KEY_EXCHANGE or (f["asset"] == "RSA" and (
        f["file"].endswith((".pcap", ".pcapng")) or "listener" in (f.get("where") or "")
        or "ENCRYPT_DECRYPT" in (f.get("evidence") or "") or f["file"] == "probe"))


def label(f):
    """A readable name for where a finding is: an AWS resource's own name, a server's host name, or the file."""
    where, ev = f.get("where") or "", f.get("evidence") or ""
    if m := re.search(r":listener/(?:app|net)/([^/]+)/", where):
        port = re.match(r"(\w+ :\d+)", ev)
        return f"{m.group(1)}" + (f" · {port.group(1)}" if port else "")
    if ":kms:" in where:
        m = re.match(r"KMS (\S+?):", ev)
        return f"KMS {m.group(1)}" if m and m.group(1) != "None" else f"KMS key {where.rsplit('/', 1)[-1][:8]}"
    if ":acm:" in where:
        m = re.match(r"ACM (\S+?):", ev)
        return f"certificate {m.group(1)}" if m else f"certificate {where.rsplit('/', 1)[-1][:8]}"
    if where:
        m = re.search(r" to (\S+)", ev)
        return f"{m.group(1)} ({where})" if m else where
    return f["file"]


def kind(f):
    file, where = f["file"].lower(), f.get("where") or ""
    if ":listener/" in where:
        return "load balancer", "S"
    if ":kms:" in where:
        return "KMS key", "L"
    if ":acm:" in where:
        return "certificate (ACM)", "M"
    if file.endswith((".pcap", ".pcapng")) or file == "probe":
        return "server", "M"
    if file.endswith((".py", ".java", ".go")):
        return "code", "M"
    if file.endswith((".pem", ".crt", ".cer", ".der", ".csr", ".key", ".pub")) or "authorized_keys" in file:
        return "certificate or key", "M"
    if f["asset"] == "library":
        return "dependency", "S"
    return "config", "S"


def shelf_life(items, default_secret):
    """Years the protected thing must stay safe: secrets for key exchange/encryption, trust for long-lived signatures."""
    text = " ".join((f.get("evidence") or "") + " " + (f.get("where") or "") for f in items).lower()
    if any(harvest_risk(f) for f in items):
        return default_secret
    if any(f["asset"] in ("RSA", "ECDSA", "Ed25519", "DSA") for f in items) and any(w in text for w in LONG_LIVED):
        return 15
    return 2


def plan(findings, crqc_year=2035, secret_years=10, sources=None):
    """-> list of items in priority order. `sources` maps a file to its text, for code diffs."""
    sources = sources or {}
    today = date.today().year
    places = defaultdict(list)
    for f in findings:
        if f["tier"] in ("critical", "medium", "none") and not f.get("offered") and not f.get("accepted"):
            places[(f["file"], f.get("where") or "")].append(f)
    items = []
    for (file, where), fs in places.items():
        what, effort = kind(fs[0])
        harvest = any(harvest_risk(f) for f in fs)
        broken = [f for f in fs if f["broken"]]
        critical = [f for f in fs if f["tier"] == "critical"]
        x = shelf_life(fs, secret_years)
        y = EFFORT_YEARS[effort]
        z = max(crqc_year - today, 0)
        long_lived = x >= 15
        wave = "now" if broken else "by 2030" if harvest or long_lived else "by 2035"
        actions, seen = [], {}
        for f in sorted(fs, key=lambda f: (not f["broken"], f["tier"] != "critical")):
            s = suggest(f, sources.get(file))
            key = (s["advice"], s["snippet"], s["diff"])
            covered = {"asset": f["asset"], "param": f.get("param"), "tier": f["tier"], "broken": f["broken"]}
            if key in seen:  # one change fixes several findings here (a policy switch, a config block)
                seen[key]["covers"].append(covered)
                continue
            seen[key] = {**covered, "line": (f.get("lines") or [None])[0], "covers": [covered], **s}
            actions.append(seen[key])
        items.append({
            "file": file, "where": where, "label": label(fs[0]), "kind": what, "effort": effort, "wave": wave, "harvest": harvest,
            "broken": len(broken), "critical": len(critical), "findings": len(fs),
            "mosca": {"x": x, "y": y, "z": z, "at_risk": x + y > z},
            "why": "; ".join(filter(None, [
                f"{len(broken)} broken today" if broken else "",
                "traffic or data can be recorded now and decrypted later" if harvest else "",
                "long-lived signature" if long_lived and not harvest else "",
                f"secret for {x} y + {y:g} y to migrate > {z} y to a quantum computer" if x + y > z else ""])),
            "actions": actions,
        })
    items = group_endpoints(items)
    rank = {"now": 0, "by 2030": 1, "by 2035": 2}
    items.sort(key=lambda i: (rank[i["wave"]], not i["harvest"], not i["mosca"]["at_risk"], -i["broken"],
                              -i["critical"], EFFORT_YEARS[i["effort"]], i["file"], i["where"]))
    for n, item in enumerate(items, 1):
        item["rank"] = n
    return items


def group_endpoints(items):
    """Servers in one capture or probe with the same weaknesses become one item listing every endpoint."""
    out, groups = [], {}
    for i in items:
        if i["kind"] != "server":
            out.append(i)
            continue
        profile = (i["file"], i["wave"], tuple(sorted((a["asset"], a["param"] or "", a["broken"]) for a in i["actions"])))
        if profile in groups:
            groups[profile]["endpoints"].append(i["where"])
        else:
            groups[profile] = dict(i, endpoints=[i["where"]])
            out.append(groups[profile])
    for i in out:
        if len(i.get("endpoints", [])) > 1:
            assets = {a["asset"] for a in i["actions"]}
            what = "servers without TLS" if assets == {"plaintext"} else \
                "SSH servers" if any(e.endswith(":22") for e in i["endpoints"]) else "TLS servers"
            same = "" if what == "servers without TLS" else " with the same set-up"
            i["where"] = i["label"] = f"{len(i['endpoints'])} {what}{same}"
            i["findings"] *= len(i["endpoints"])
    return out


def to_csv(items):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["rank", "wave", "effort", "kind", "what", "file", "where", "harvest-now-decrypt-later", "broken today",
                "critical", "why", "first action"])
    for i in items:
        first = i["actions"][0] if i["actions"] else {}
        where = " ".join(i["endpoints"]) if len(i.get("endpoints", [])) > 1 else i["where"]
        w.writerow([i["rank"], i["wave"], i["effort"], i["kind"], i["label"], i["file"], where, "yes" if i["harvest"] else "",
                    i["broken"], i["critical"], i["why"], first.get("advice", "")])
    return "﻿" + out.getvalue()


if __name__ == "__main__":  # self-check on the organisers' data
    import sys
    from pathlib import Path

    from scan import scan
    root = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "data/samples")
    findings = scan(root)
    sources = {f["file"]: (root / f["file"]).read_text() for f in findings if f["file"].endswith((".py", ".java", ".go"))}
    items = plan(findings, sources=sources)
    assert items and items[0]["wave"] == "now", "broken things come first"
    assert all(rank["wave"] != "now" or rank["broken"] for rank in items)
    for i in items[:12] + [i for i in items if i["kind"] == "code"][:6]:
        print(f"{i['rank']:3} {i['wave']:8} {i['effort']} {i['kind']:18} {i['file']} {i['where'][-40:]}  {i['why']}")
        for a in i["actions"][:2]:
            print(f"      {a['asset']}: {a['advice'][:90]}" + (f"\n      {a['diff']}".replace("\n", "\n      ") if a["diff"] else ""))
    waves = defaultdict(int)
    for i in items:
        waves[i["wave"]] += 1
    print(dict(waves), len(items), "items")
