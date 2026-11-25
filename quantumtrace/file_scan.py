"""Cryptography in certificates and keys (PEM, DER, OpenSSH public keys) and in server configs (sshd, nginx, Apache).

Certificates are read with a minimal DER parser, so no crypto library is needed.
"""
import base64
import re
import struct

from rules import GROUP_NAMES, GROUPS, ssh, suite

KEY_OIDS = {"1.2.840.113549.1.1.1": "RSA", "1.2.840.10045.2.1": "EC", "1.2.840.10040.4.1": "DSA",
            "1.2.840.113549.1.3.1": "DH", "1.3.101.110": "X25519", "1.3.101.111": "X448", "1.3.101.112": "Ed25519",
            "1.3.101.113": "Ed448", "1.2.840.113549.1.1.10": "RSA"}
CURVE_OIDS = {"1.2.840.10045.3.1.7": "P-256", "1.3.132.0.34": "P-384", "1.3.132.0.35": "P-521",
              "1.3.132.0.10": "secp256k1"}
PQ_OIDS = {"2.16.840.1.101.3.4.3.17": ("ML-DSA", "44"), "2.16.840.1.101.3.4.3.18": ("ML-DSA", "65"),
           "2.16.840.1.101.3.4.3.19": ("ML-DSA", "87"), "2.16.840.1.101.3.4.4.1": ("ML-KEM", "512"),
           "2.16.840.1.101.3.4.4.2": ("ML-KEM", "768"), "2.16.840.1.101.3.4.4.3": ("ML-KEM", "1024")}
PQ_OIDS |= {f"2.16.840.1.101.3.4.3.{n}": ("SLH-DSA", None) for n in range(20, 32)}
SIG_HASH = {"1.2.840.113549.1.1.4": "MD5", "1.2.840.113549.1.1.5": "SHA-1", "1.2.840.113549.1.1.14": "SHA-224",
            "1.2.840.113549.1.1.11": "SHA-256", "1.2.840.113549.1.1.12": "SHA-384", "1.2.840.113549.1.1.13": "SHA-512",
            "1.2.840.10045.4.1": "SHA-1", "1.2.840.10045.4.3.2": "SHA-256", "1.2.840.10045.4.3.3": "SHA-384",
            "1.2.840.10045.4.3.4": "SHA-512", "1.2.840.10040.4.3": "SHA-1", "2.16.840.1.101.3.4.3.2": "SHA-256"}


# ---------------------------------------------------------------- DER

def tlv(data, i=0):
    """-> (tag, value start, value end) of the DER element at i."""
    tag, length = data[i], data[i + 1]
    i += 2
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(data[i:i + n], "big")
        i += n
    return tag, i, i + length


def children(data, start, end):
    out = []
    while start < end:
        tag, s, e = tlv(data, start)
        out.append((tag, s, e))
        start = e
    return out


def oid(raw):
    first = raw[0]
    parts, n = [first // 40 if first < 80 else 2, first % 40 if first < 80 else first - 80], 0
    for b in raw[1:]:
        n = (n << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(n)
            n = 0
    return ".".join(map(str, parts))


def spki(data, s, e):
    """SubjectPublicKeyInfo -> (asset, param)."""
    alg, bits = children(data, s, e)[:2]
    algid = children(data, alg[1], alg[2])
    key_oid = oid(data[algid[0][1]:algid[0][2]])
    if key_oid in PQ_OIDS:
        return PQ_OIDS[key_oid]
    asset = KEY_OIDS.get(key_oid, key_oid)
    if asset == "EC":
        curve = oid(data[algid[1][1]:algid[1][2]]) if len(algid) > 1 and algid[1][0] == 6 else None
        return "ECDSA", CURVE_OIDS.get(curve, curve)
    if asset == "RSA":
        key = data[bits[1] + 1:bits[2]]  # skip the BIT STRING's unused-bits byte
        n = children(key, *tlv(key)[1:])[0]
        return "RSA", str(int.from_bytes(key[n[1]:n[2]], "big").bit_length())
    if asset in ("DSA", "DH") and len(algid) > 1:
        p = children(data, algid[1][1], algid[1][2])[0]
        return asset, str(int.from_bytes(data[p[1]:p[2]], "big").bit_length())
    return asset, None


def x509(der):
    """Certificate, CSR or bare public key -> {asset, param, hash}; None if it is none of these."""
    try:
        top = children(der, *tlv(der)[1:])
        if len(top) == 2 and top[0][0] == 0x30 and top[1][0] == 0x03:  # SubjectPublicKeyInfo
            asset, param = spki(der, *tlv(der)[1:])
            return {"asset": asset, "param": param, "hash": None, "kind": "public key"}
        tbs, sigalg = top[0], top[1]
        fields = children(der, tbs[1], tbs[2])
        algid = children(der, sigalg[1], sigalg[2])[0]
        sig_oid = oid(der[algid[1]:algid[2]])
        if len(fields) <= 4:  # CertificationRequestInfo: version, subject, key, attributes
            info, kind = fields[2], "certificate request"
        else:
            if fields[0][0] == 0xA0:
                fields = fields[1:]  # explicit version
            info, kind = fields[5], "certificate"
        asset, param = spki(der, info[1], info[2])
        pq = PQ_OIDS.get(sig_oid)
        return {"asset": asset, "param": param, "hash": SIG_HASH.get(sig_oid) if not pq else None, "kind": kind}
    except (IndexError, ValueError):
        return None


def scan_der_or_pem(file, data):
    out = []
    blocks = re.findall(rb"-----BEGIN ([A-Z0-9 ]+)-----(.*?)-----END \1-----", data, re.S)
    ders = [(label.decode(), base64.b64decode(re.sub(rb"[^A-Za-z0-9+/=]", b"", body))) for label, body in blocks] \
        if blocks else [("DER", data)]
    for label, der in ders:
        if label == "RSA PRIVATE KEY":
            f = children(der, *tlv(der)[1:])
            out.append(("RSA", str(int.from_bytes(der[f[1][1]:f[1][2]], "big").bit_length()), label))
        elif label == "EC PRIVATE KEY":
            curve = re.search(rb"\xa0\x0a\x06\x08(.{8})|\xa0\x07\x06\x05(.{5})", der, re.S)
            raw = curve and (curve.group(1) or curve.group(2))
            out.append(("ECDSA", CURVE_OIDS.get(oid(raw)) if raw else None, label))
        elif label == "PRIVATE KEY":
            f = children(der, *tlv(der)[1:])
            algid = children(der, f[1][1], f[1][2])
            key_oid = oid(der[algid[0][1]:algid[0][2]])
            asset, param = PQ_OIDS.get(key_oid) or (KEY_OIDS.get(key_oid, key_oid), None)
            if asset == "EC":
                asset, param = "ECDSA", CURVE_OIDS.get(oid(der[algid[1][1]:algid[1][2]])) if len(algid) > 1 else None
            out.append((asset, param, label))
        elif label in ("CERTIFICATE", "CERTIFICATE REQUEST", "NEW CERTIFICATE REQUEST", "PUBLIC KEY", "DER",
                       "TRUSTED CERTIFICATE"):
            info = x509(der)
            if info:
                out.append((info["asset"], info["param"], info["kind"]))
                if info["hash"]:
                    out.append((info["hash"], None, f"{info['kind']} signature"))
        elif label == "OPENSSH PRIVATE KEY":
            m = re.search(rb"(ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp\d+|ssh-dss)", der)
            if m:
                out += [(a, p, label) for a, p in ssh(m.group(1).decode())[:1]]
    return [{"file": file, "line": None, "asset": a, "param": p, "evidence": e} for a, p, e in out]


def scan_ssh_keys(file, text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        m = re.search(r"(ssh-rsa|ssh-dss|ssh-ed25519|ssh-ed448|ecdsa-sha2-nistp\d+|sk-\S+)(?:-cert-v01@openssh\.com)?\s+"
                      r"([A-Za-z0-9+/=]{40,})", line)
        if not m:
            continue
        kind = m.group(1)
        asset, param = (ssh(kind) or [(kind, None)])[0]
        if kind == "ssh-rsa":
            blob, at, parts = base64.b64decode(m.group(2)), 0, []
            while at + 4 <= len(blob) and len(parts) < 3:
                k = struct.unpack("!I", blob[at:at + 4])[0]
                parts.append(blob[at + 4:at + 4 + k])
                at += 4 + k
            param = str(int.from_bytes(parts[2], "big").bit_length()) if len(parts) == 3 else None
        out.append({"file": file, "line": n, "asset": asset, "param": param, "evidence": line[:80]})
    return out


# ---------------------------------------------------------------- configs

def directives(text, comment="#"):
    """-> [(line number, directive, value)] with comments removed."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split(comment, 1)[0].strip().rstrip(";")
        if line:
            key, _, value = line.partition(" ")
            out.append((n, key, value.strip().strip("'\"")))
    return out


def cipher_string(value):
    """OpenSSL cipher string ('ECDHE-RSA-AES256-GCM-SHA384:EECDH+AESGCM:!aNULL') -> [(asset, param)]."""
    out = []
    for token in re.split(r"[:,\s]+", value):
        if not token or token[0] in "!-@" or token.upper() in ("HIGH", "MEDIUM", "LOW", "DEFAULT", "ALL",
                                                                "COMPLEMENTOFDEFAULT", "SECURE128", "SECURE192"):
            continue
        if "+" in token:  # a family such as EECDH+AESGCM
            t = token.upper()
            out += [("ECDH", None)] if re.search(r"\bK?EECDH|ECDHE", t) else []
            out += [("DH", None)] if re.search(r"\bK?EDH\b|\bDHE\b", t) else []
            out += [("AES", "128"), ("AES", "256")] if re.search(r"AESGCM|\+AES(\+|$)", t) else []
            out += [("AES", "256")] if "AES256" in t else []
            out += [("AES", "128")] if "AES128" in t else []
            out += [("ChaCha20-Poly1305", None)] if "CHACHA20" in t else []
            out += [("3DES", None)] if "3DES" in t else []
            out += [("RSA", None)] if re.search(r"(^|\+)A?RSA(\+|$)", t) else []
        else:
            out += suite(token)
    return out


PROTO = {"SSLV2": "SSL 2.0", "SSLV3": "SSL 3.0", "TLSV1": "TLS 1.0", "TLSV1.1": "TLS 1.1"}


def scan_config(file, text):
    out = []

    def add(n, asset, param=None, evidence=""):
        out.append({"file": file, "line": n, "asset": asset, "param": param, "evidence": evidence[:120]})

    for n, key, value in directives(text):
        k = key.lower()
        if k in ("kexalgorithms", "hostkeyalgorithms", "ciphers", "macs", "pubkeyacceptedalgorithms",
                 "casignaturealgorithms"):
            for alg in value.lstrip("+-^").split(","):
                for asset, param in ssh(alg.strip()):
                    add(n, asset, param, f"{key} {value}")
        elif k == "hostkey":
            m = re.search(r"_(rsa|ecdsa|ed25519|dsa)_key", value)
            if m:
                asset = {"rsa": "RSA", "ecdsa": "ECDSA", "ed25519": "Ed25519", "dsa": "DSA"}[m.group(1)]
                add(n, asset, None, f"{key} {value}")
        elif k in ("ssl_protocols", "sslprotocol", "proxy_ssl_protocols"):
            tokens = value.upper().split()
            for t in tokens:
                if t.lstrip("+") in PROTO:
                    add(n, PROTO[t.lstrip("+")], None, f"{key} {value}")
            if "ALL" in tokens:
                for p in ("TLSV1", "TLSV1.1"):
                    if f"-{p}" not in tokens:
                        add(n, PROTO[p], None, f"{key} {value}")
        elif k in ("ssl_ciphers", "sslciphersuite", "proxy_ssl_ciphers"):
            v = value.split(None, 1)[1] if k == "sslciphersuite" and value.split()[0] in ("SSL", "TLSv1.3") else value
            for asset, param in cipher_string(v):
                add(n, asset, param, f"{key} {value}")
        elif k in ("ssl_ecdh_curve", "ssl_conf_command", "sslopensslconfcmd"):
            v = value
            if k != "ssl_ecdh_curve":
                name, _, v = value.partition(" ")
                if name.lower() not in ("groups", "curves"):
                    continue
            for g in re.split(r"[:,\s]+", v):
                if g.lower() in GROUP_NAMES:
                    add(n, *GROUPS[GROUP_NAMES[g.lower()]], f"{key} {value}")
    return out


def is_config(path, text):
    name = path.name.lower()
    return bool(re.search(r"ssh_?d?_config|\.conf$|\.cnf$|\.config$|nginx|httpd|apache", name)) and bool(
        re.search(r"^\s*(KexAlgorithms|Ciphers|MACs|HostKey|ssl_\w+|SSL\w+)\s", text, re.M | re.I))
