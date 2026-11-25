"""Live check of TLS and SSH servers: what a modern client gets, whether post-quantum key exchange is supported,
and which legacy options the server still accepts. Pure Python: the ClientHello is built by hand, so ML-KEM
support can be tested even where the local OpenSSL has none.

    python probe.py cloudflare.com github.com:22 10.0.0.5:8443
    python probe.py --file hosts.txt --json probe.json

Tests per TLS server (each one a fresh connection, nothing is sent after the server's first reply):
  modern     TLS 1.3 + 1.2, key shares for X25519MLKEM768 and X25519, like a current browser
  pq         only the hybrid ML-KEM groups, with no key share: a server that supports one answers with a
             HelloRetryRequest naming it; otherwise it refuses
  tls12      TLS 1.2 only, every suite: shows its 1.2 choice and the certificate (sent in clear before TLS 1.3)
  legacy     TLS 1.0, TLS 1.1, RSA key transport only, 3DES/RC4 only: accepted or refused
"""
import argparse
import json
import os
import socket
import struct
import sys

from net_scan import kexinit, scan_tls
from rules import classify, ssh

MODERN = [0x1301, 0x1302, 0x1303, 0xC02B, 0xC02F, 0xC02C, 0xC030, 0xCCA9, 0xCCA8]
EVERYTHING = MODERN[3:] + [0xC009, 0xC013, 0xC00A, 0xC014, 0xC023, 0xC027, 0xC024, 0xC028, 0x009E, 0x009F, 0x0033,
                          0x0039, 0x009C, 0x009D, 0x002F, 0x0035, 0x003C, 0x003D, 0x000A, 0xC012, 0x0005, 0x0004]
RSA_ONLY = [0x009C, 0x009D, 0x002F, 0x0035, 0x003C, 0x003D, 0x000A]
WEAK_ONLY = [0x000A, 0xC012, 0x0016, 0x0005, 0x0004]
CLASSICAL_GROUPS = [29, 23, 24, 25]
PQ_GROUPS = [0x11EC, 0x11EB, 0x11ED]
SIGALGS = [0x0403, 0x0503, 0x0603, 0x0804, 0x0805, 0x0806, 0x0401, 0x0501, 0x0601, 0x0807, 0x0904, 0x0905, 0x0906,
           0x0201, 0x0203]
OPENSSH_CLIENT = {  # OpenSSH 9.9+ client preference, used to tell what a current client would negotiate
    "kex": ["mlkem768x25519-sha256", "sntrup761x25519-sha512", "sntrup761x25519-sha512@openssh.com",
            "curve25519-sha256", "curve25519-sha256@libssh.org", "ecdh-sha2-nistp256", "ecdh-sha2-nistp384",
            "ecdh-sha2-nistp521", "diffie-hellman-group-exchange-sha256", "diffie-hellman-group16-sha512",
            "diffie-hellman-group18-sha512", "diffie-hellman-group14-sha256"],
    "hostkey": ["ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "rsa-sha2-512",
                "rsa-sha2-256"],
    "cipher": ["chacha20-poly1305@openssh.com", "aes128-gcm@openssh.com", "aes256-gcm@openssh.com", "aes128-ctr",
               "aes192-ctr", "aes256-ctr"],
    "mac": ["umac-64-etm@openssh.com", "umac-128-etm@openssh.com", "hmac-sha2-256-etm@openssh.com",
            "hmac-sha2-512-etm@openssh.com", "hmac-sha1-etm@openssh.com", "umac-64@openssh.com",
            "umac-128@openssh.com", "hmac-sha2-256", "hmac-sha2-512", "hmac-sha1"],
}


def u16(n):
    return struct.pack("!H", n)


def vec16(b):
    return u16(len(b)) + b


def mlkem768_public_key():
    """Random but well-formed ML-KEM-768 encapsulation key: 768 coefficients below q, packed 12 bits each, + rho.
    The server encapsulates to it; we never need the secret because only its first reply is read."""
    coeffs = [int.from_bytes(os.urandom(2), "big") % 3329 for _ in range(768)]
    packed = bytearray()
    for a, b in zip(coeffs[::2], coeffs[1::2]):
        packed += bytes([a & 0xFF, (a >> 8) | ((b & 0x0F) << 4), b >> 4])
    return bytes(packed) + os.urandom(32)


def client_hello(host, version, suites, groups, shares, tls13=True):
    ext = b""
    if host and not host.replace(".", "").isdigit():
        name = host.encode()
        ext += u16(0) + vec16(vec16(b"\x00" + vec16(name)))
    ext += u16(10) + vec16(vec16(b"".join(map(u16, groups))))
    ext += u16(11) + vec16(b"\x01\x00")
    ext += u16(13) + vec16(vec16(b"".join(map(u16, SIGALGS))))
    ext += u16(23) + vec16(b"") + u16(0xFF01) + vec16(b"\x00")
    if tls13:
        ext += u16(43) + vec16(b"\x04\x03\x04\x03\x03")
        ext += u16(45) + vec16(b"\x01\x01")
        ext += u16(51) + vec16(vec16(b"".join(u16(g) + vec16(k) for g, k in shares)))
    body = u16(version) + os.urandom(32) + b"\x20" + os.urandom(32) + vec16(b"".join(map(u16, suites))) + b"\x01\x00"
    body += vec16(ext)
    hs = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16" + u16(min(version, 0x0301)) + vec16(hs)


def exchange(host, port, hello, timeout=5.0):
    """Sends one ClientHello and returns what the server sends back before going quiet (or b'' on refusal)."""
    data = b""
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(hello)
            s.settimeout(timeout)
            while len(data) < 200_000:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
                s.settimeout(0.8)  # the rest of the server's flight arrives right after the first bytes
    except (socket.timeout, ConnectionError, OSError):
        pass
    return data


def refused(data):
    return not data or data[0] == 0x15


def probe_tls(host, port):
    where = f"{host}:{port}"
    out = []

    def add(asset, param, evidence, offered=False):
        out.append(classify({"file": "probe", "where": where, "asset": asset, "param": param, "evidence": evidence,
                             "offered": offered, "lines": []}))

    x25519 = os.urandom(32)
    modern = exchange(host, port, client_hello(host, 0x0303, MODERN, PQ_GROUPS[:1] + CLASSICAL_GROUPS,
                                               [(0x11EC, mlkem768_public_key() + x25519), (29, x25519)]))
    result = scan_tls(modern) if not refused(modern) else None
    version, found = result or ("", [])
    for asset, param in found:
        add(asset, param, f"{version} with a current client")
    picked_pq = any(a in ("X25519MLKEM768", "SecP256r1MLKEM768", "SecP384r1MLKEM1024") for a, _ in found)
    pq = exchange(host, port, client_hello(host, 0x0303, MODERN[:3], PQ_GROUPS, []))
    pq_result = scan_tls(pq) if not refused(pq) else None
    if not picked_pq:
        if pq_result:
            for asset, param in pq_result[1]:
                if asset in ("X25519MLKEM768", "SecP256r1MLKEM768", "SecP384r1MLKEM1024"):
                    add(asset, param, "supported, but not chosen when X25519 is also offered", offered=True)
    tls12 = exchange(host, port, client_hello(host, 0x0303, EVERYTHING, CLASSICAL_GROUPS, [], tls13=False))
    if (r := scan_tls(tls12)) if not refused(tls12) else None:
        for asset, param in r[1]:
            add(asset, param, r[0] + (" (also accepted)" if version else ""), offered=bool(version) and version != r[0])
        version = version or r[0]
    for label, ver, suites in (("TLS 1.0", 0x0301, EVERYTHING), ("TLS 1.1", 0x0302, EVERYTHING),
                               ("RSA key transport", 0x0303, RSA_ONLY), ("3DES/RC4", 0x0303, WEAK_ONLY)):
        reply = exchange(host, port, client_hello(host, ver, suites, CLASSICAL_GROUPS, [], tls13=False))
        if (r := scan_tls(reply)) if not refused(reply) else None:
            for asset, param in r[1]:
                if label.startswith("TLS 1.") and asset == label or label == "RSA key transport" and asset == "RSA" \
                        or label == "3DES/RC4" and asset in ("3DES", "RC4"):
                    add(asset, param, f"accepted: {label} (a client or attacker can still pick it)")
                    if not version:
                        version = label
                        for a, p in r[1]:
                            add(a, p, f"{label}, the best this server offers")
    if not out:
        return out, "no TLS answer"
    return out, version + (" + ML-KEM" if picked_pq else " + PQ supported" if pq_result else "")


def probe_ssh(host, port):
    where = f"{host}:{port}"
    try:
        with socket.create_connection((host, port), timeout=5) as s:
            s.settimeout(5)
            data = b""
            while b"\r\n" not in data and len(data) < 4096:
                data += s.recv(4096)
            s.sendall(b"SSH-2.0-Cifra_probe\r\n")
            while kexinit(data) is None and len(data) < 65536:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
    except OSError:
        return [], "no SSH answer"
    server = kexinit(data)
    if not server:
        return [], "no SSH answer"
    banner = data.split(b"\r\n", 1)[0].decode(errors="replace")
    out = []
    aead = False
    for part in ("kex", "hostkey", "cipher", "mac"):
        pick = next((a for a in OPENSSH_CLIENT[part] if a in server[part]), None)
        aead = aead or (part == "cipher" and bool(pick) and ("gcm" in pick or "poly1305" in pick))
        for alg in server[part]:
            for asset, param in ssh(alg):
                used = alg == pick and not (part == "mac" and aead)
                out.append(classify({"file": "probe", "where": where, "asset": asset, "param": param, "lines": [],
                                     "evidence": f"{banner}: {alg}" + ("" if used else " (offered, not used by OpenSSH 9.9)"),
                                     "offered": not used}))
    return out, banner


def probe(target):
    host, _, port = target.rpartition(":") if target.count(":") == 1 else (target, "", "")
    host = host or target
    port = int(port) if port else 443
    return probe_ssh(host, port) if port == 22 else probe_tls(host, port)


def merge(findings):
    """One finding per (place, primitive): used beats offered."""
    best = {}
    for f in findings:
        k = (f["where"], f["asset"], f.get("param"))
        if k not in best or (best[k].get("offered") and not f.get("offered")):
            best[k] = f
    from scan import fingerprint
    for f in best.values():
        f["id"] = fingerprint(f)
        f["count"] = 1
    return list(best.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="*")
    parser.add_argument("--file", type=argparse.FileType())
    parser.add_argument("--json", type=argparse.FileType("w"))
    args = parser.parse_args()
    targets = args.targets + ([t.strip() for t in args.file if t.strip() and not t.startswith("#")] if args.file else [])
    findings = []
    for t in targets:
        found, summary = probe(t)
        found = merge(found)
        findings += found
        critical = sorted({f["asset"] for f in found if f["tier"] == "critical" and not f.get("offered")})
        broken = sorted({f["asset"] for f in found if f["broken"] and not f.get("offered")})
        print(f"{t:32} {summary:40} critical: {', '.join(critical) or '-'}" + (f"  broken: {', '.join(broken)}" if broken else ""))
    if args.json:
        json.dump(findings, args.json, indent=1)


if __name__ == "__main__":
    sys.exit(main())
