"""Turns the JSON of the event's winning scanner (github.com/davidzrs/QuantumTrace-NOC, `quantumtrace scan -f json`)
into our finding format, so evaluate.py can score both tools against the same answer key.

    uv run quantumtrace scan data/heldout -f json -o winner.json      # in their backend/
    python winner_adapter.py winner.json data/heldout > winner-findings.json
    python evaluate.py heldout --findings winner-findings.json

Mapping choices, all in their favour where there was a choice: their size, curve or hash is taken from `key_size` and
`variant` when they state it; TLS 1.2 / 1.3 version findings are dropped (versions that are not weak are not
primitives, and the key has no entry for them); composite names such as SHA256WITHRSA become the signature algorithm
(they report the hash on its own too); SSH algorithms a server permits but did not negotiate are marked offered.
"""
import json
import re
import sys
from pathlib import Path

NAMES = {"SHA1": "SHA-1", "SHA256": "SHA-256", "SHA384": "SHA-384", "SHA512": "SHA-512", "HMACSHA1": "HMAC-SHA1",
         "HMACSHA256": "HMAC-SHA256", "HMACMD5": "HMAC-MD5", "HMAC_256": "HMAC-SHA256", "HMAC_384": "HMAC-SHA384",
         "PLAINTEXT": "plaintext", "NON-CSPRNG": "non-crypto RNG", "TLSV1": "TLS 1.0", "TLSV1.1": "TLS 1.1",
         "SSLV3": "SSL 3.0", "CHACHA20-POLY1305": "ChaCha20-Poly1305", "3DES-CBC": "3DES", "DHE": "DH", "ECDHE": "ECDH",
         "SYMMETRIC_DEFAULT": "AES"}
CURVES = {"P-256": "P-256", "P256": "P-256", "SECP256R1": "P-256", "NISTP256": "P-256", "P-384": "P-384",
          "SECP384R1": "P-384", "NISTP384": "P-384", "P-521": "P-521", "SECP521R1": "P-521", "NISTP521": "P-521",
          "SECP256K1": "secp256k1"}


def convert(f, root):
    a, c = f["asset"], f["classification"]
    ev = a["evidence"]
    ctx = ev.get("context") or {}
    file = ctx.get("file") or ev.get("location") or ""
    try:
        file = str(Path(file).resolve().relative_to(root))
    except ValueError:
        pass
    where = None
    if ev["source_type"] == "network":
        where = f"{ctx.get('server')}:{ctx.get('server_port')}"
    elif ev["source_type"] == "cloud":
        where = ev.get("location")
    alg, variant = a["algorithm"], a.get("variant") or ""
    u = alg.upper()
    if u in ("TLSV1.2", "TLSV1.3", "TLSV1.3-CLASSICAL"):
        return []
    out = []

    def add(asset, param=None):
        out.append({"file": file, "where": where, "line": ev.get("line"), "asset": asset, "param": param,
                    "tier": c["tier"], "broken": bool(c.get("classically_broken")),
                    "offered": ev["source_type"] == "network" and a.get("observation") == "permitted"})

    if m := re.fullmatch(r"(SHA\d*|MD5)WITH(RSA|ECDSA)|ECDSA_WITH_(SHA\d+)", u):
        add(m.group(2) or "ECDSA")  # they report the hash as its own finding too
        return out
    if m := re.fullmatch(r"AES-?(128|192|256)(-\w+)?", u):
        add("AES", m.group(1))
        return out
    asset = NAMES.get(u, alg)
    param = None
    if asset in ("RSA", "DH", "DSA", "AES") and a.get("key_size"):
        param = str(a["key_size"])
    if asset == "AES" and (m := re.search(r"AES-(128|192|256)", variant)):
        param = m.group(1)
    if asset in ("ECDH", "ECDSA"):
        v = variant.upper().replace("ECDSA ", "").replace("ECDH ", "").replace("ECDH-SHA2-", "").replace("ECDSA-SHA2-", "")
        if "25519" in v:
            asset = "X25519"
        param = CURVES.get(v)
    if m := re.fullmatch(r"(ML-KEM|ML-DSA)-?(\d+)", alg):
        asset, param = m.group(1), m.group(2)
    if asset == "PBKDF2" and (m := re.search(r"HMAC-(SHA\d+)", variant)):
        add("HMAC-" + m.group(1))
    if asset == "AES" and "ECB" in variant:
        add("ECB")
    add(asset, param)
    return out


def main(path, root):
    root = Path(root).resolve()
    findings = json.loads(Path(path).read_text())["findings"]
    out = [g for f in findings for g in convert(f, root)]
    json.dump(out, sys.stdout, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
