"""Cryptography negotiated in captured traffic (.pcap / .pcapng): TLS on any port, including after STARTTLS or a
Postgres SSLRequest, and SSH. Pure Python: the capture is read into TCP streams, then each side is parsed.

What the server chose is reported as used; what an SSH server offers but did not choose is reported with
offered=True. TLS 1.3 encrypts the certificate, so its size is only known for TLS 1.2 and older.
"""
import re
import struct
from collections import defaultdict

from rules import GROUPS, ssh, suite

SUITE_NAMES = {  # IANA cipher suite ids seen in practice -> OpenSSL-style names understood by rules.suite
    0x0004: "RC4-MD5", 0x0005: "RC4-SHA", 0x000A: "DES-CBC3-SHA", 0x002F: "AES128-SHA", 0x0035: "AES256-SHA",
    0x003C: "AES128-SHA256", 0x003D: "AES256-SHA256", 0x009C: "AES128-GCM-SHA256", 0x009D: "AES256-GCM-SHA384",
    0x0033: "DHE-RSA-AES128-SHA", 0x0039: "DHE-RSA-AES256-SHA", 0x0067: "DHE-RSA-AES128-SHA256",
    0x006B: "DHE-RSA-AES256-SHA256", 0x009E: "DHE-RSA-AES128-GCM-SHA256", 0x009F: "DHE-RSA-AES256-GCM-SHA384",
    0x0016: "EDH-RSA-DES-CBC3-SHA",
    0xC009: "ECDHE-ECDSA-AES128-SHA", 0xC00A: "ECDHE-ECDSA-AES256-SHA", 0xC013: "ECDHE-RSA-AES128-SHA",
    0xC014: "ECDHE-RSA-AES256-SHA", 0xC012: "ECDHE-RSA-DES-CBC3-SHA", 0xC023: "ECDHE-ECDSA-AES128-SHA256",
    0xC024: "ECDHE-ECDSA-AES256-SHA384", 0xC027: "ECDHE-RSA-AES128-SHA256", 0xC028: "ECDHE-RSA-AES256-SHA384",
    0xC02B: "ECDHE-ECDSA-AES128-GCM-SHA256", 0xC02C: "ECDHE-ECDSA-AES256-GCM-SHA384",
    0xC02F: "ECDHE-RSA-AES128-GCM-SHA256", 0xC030: "ECDHE-RSA-AES256-GCM-SHA384",
    0xCCA8: "ECDHE-RSA-CHACHA20-POLY1305", 0xCCA9: "ECDHE-ECDSA-CHACHA20-POLY1305",
    0xCCAA: "DHE-RSA-CHACHA20-POLY1305",
    0x1301: "TLS_AES_128_GCM_SHA256", 0x1302: "TLS_AES_256_GCM_SHA384", 0x1303: "TLS_CHACHA20_POLY1305_SHA256",
    0x1304: "TLS_AES_128_CCM_SHA256",
}
VERSIONS = {0x0300: "SSL 3.0", 0x0301: "TLS 1.0", 0x0302: "TLS 1.1", 0x0303: "TLS 1.2", 0x0304: "TLS 1.3"}
HRR = bytes.fromhex("CF21AD74E59A6111BE1D8C021E65B891C2A211167ABB8C5E079E09E2C8A8339C")


# ---------------------------------------------------------------- capture -> TCP streams

def packets(data):
    """Yields (link type, frame bytes) from a pcap or pcapng file."""
    magic = data[:4]
    if magic in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        e = "<" if magic[0] in (0xD4, 0x4D) else ">"
        link = struct.unpack(e + "I", data[20:24])[0] & 0xFFFF
        i = 24
        while i + 16 <= len(data):
            incl = struct.unpack(e + "I", data[i + 8:i + 12])[0]
            yield link, data[i + 16:i + 16 + incl]
            i += 16 + incl
    elif magic == b"\x0a\x0d\x0d\x0a":
        e = "<" if data[8:12] == b"\x4d\x3c\x2b\x1a" else ">"
        links, i = [], 0
        while i + 12 <= len(data):
            btype, blen = struct.unpack(e + "II", data[i:i + 8])
            if blen < 12:
                break
            body = data[i + 8:i + blen - 4]
            if btype == 0x0A0D0D0A:
                e = "<" if body[:4] == b"\x4d\x3c\x2b\x1a" else ">"
                links = []
            elif btype == 1:
                links.append(struct.unpack(e + "H", body[:2])[0])
            elif btype == 6:
                iface, _, _, caplen = struct.unpack(e + "IIII", body[:16])
                yield links[iface] if iface < len(links) else 1, body[20:20 + caplen]
            elif btype == 3:
                yield links[0] if links else 1, body[4:]
            i += blen
    else:
        raise ValueError("not a pcap or pcapng file")


def ip_payload(link, frame):
    """-> (src, dst, protocol, payload) for IPv4/IPv6 over Ethernet, Linux SLL, raw IP or loopback."""
    if link == 1:
        off, etype = 14, struct.unpack("!H", frame[12:14])[0]
        while etype in (0x8100, 0x88A8):
            etype, off = struct.unpack("!H", frame[off + 2:off + 4])[0], off + 4
        frame = frame[off:]
    elif link == 113:
        frame = frame[16:]
    elif link == 276:
        frame = frame[20:]
    elif link in (0, 108):
        frame = frame[4:]
    if not frame:
        return None
    if frame[0] >> 4 == 4:
        ihl, total = (frame[0] & 15) * 4, struct.unpack("!H", frame[2:4])[0]
        return ".".join(map(str, frame[12:16])), ".".join(map(str, frame[16:20])), frame[9], frame[ihl:total or None]
    if frame[0] >> 4 == 6:
        import ipaddress
        length = struct.unpack("!H", frame[4:6])[0]
        return (str(ipaddress.IPv6Address(frame[8:24])), str(ipaddress.IPv6Address(frame[24:40])), frame[6],
                frame[40:40 + length])
    return None


def tcp_streams(data):
    """-> {(client, server): (client bytes, server bytes)}; the client is the side that sent the first SYN."""
    segments = defaultdict(dict)  # (src, dst) -> {seq: payload}
    syn = {}
    for link, frame in packets(data):
        parsed = ip_payload(link, frame)
        if not parsed or parsed[2] != 6 or len(parsed[3]) < 20:
            continue
        src, dst, _, tcp = parsed
        sport, dport, seq = struct.unpack("!HHI", tcp[:8])
        flags, off = tcp[13], (tcp[12] >> 4) * 4
        a, b = f"{src}:{sport}" if ":" not in src else f"[{src}]:{sport}", f"{dst}:{dport}" if ":" not in dst else f"[{dst}]:{dport}"
        if flags & 0x02:
            syn.setdefault((a, b), not flags & 0x10)  # True for SYN, False for SYN-ACK
            seq += 1
        if payload := tcp[off:]:
            segments[(a, b)].setdefault(seq, payload)
    streams = {}
    for (a, b) in list(segments) + [k for k in syn if k not in segments]:
        if (b, a) in streams or (a, b) in streams:
            continue
        client_first = syn.get((a, b), None)
        if client_first is None:
            client_first = not syn.get((b, a), True) if (b, a) in syn else int(a.rsplit(":", 1)[1]) > int(b.rsplit(":", 1)[1])
        c, s = (a, b) if client_first else (b, a)
        streams[(c, s)] = (join(segments.get((c, s), {})), join(segments.get((s, c), {})))
    return streams


def join(segs):
    """Reassembles one direction from {seq: payload}, dropping retransmissions and stopping at a gap."""
    out, expect = bytearray(), None
    for seq in sorted(segs, key=lambda s: (s - min(segs)) % 2**32):
        data = segs[seq]
        if expect is None:
            expect = seq
        skip = (expect - seq) % 2**32
        if skip >= 2**31:
            break  # a hole: bytes are missing
        if skip < len(data):
            out += data[skip:]
            expect = (seq + len(data)) % 2**32
    return bytes(out)


# ---------------------------------------------------------------- TLS

def tls_start(data):
    """Offset of the first TLS handshake record (skipping STARTTLS chatter or a Postgres SSLRequest reply)."""
    for m in re.finditer(rb"\x16\x03[\x00-\x04]", data[:8192]):
        i = m.start()
        if i + 5 < len(data) and data[i + 5] in (1, 2) and struct.unpack("!H", data[i + 3:i + 5])[0] > 4:
            return i
    return None


def handshakes(data):
    """Yields (type, body) of every handshake message sent in cleartext on one side."""
    start = tls_start(data)
    if start is None:
        return
    buf, i = bytearray(), start
    while i + 5 <= len(data):
        ctype, length = data[i], struct.unpack("!H", data[i + 3:i + 5])[0]
        if ctype == 0x16:
            buf += data[i + 5:i + 5 + length]
        elif ctype == 0x14:
            pass
        else:
            break  # encrypted application data (or an alert): the cleartext handshake is over
        i += 5 + length
    j = 0
    while j + 4 <= len(buf):
        htype, hlen = buf[j], int.from_bytes(buf[j + 1:j + 4], "big")
        yield htype, bytes(buf[j + 4:j + 4 + hlen])
        j += 4 + hlen


def extensions(body, at):
    out = {}
    if at + 2 > len(body):
        return out
    end = at + 2 + struct.unpack("!H", body[at:at + 2])[0]
    at += 2
    while at + 4 <= end:
        etype, elen = struct.unpack("!HH", body[at:at + 4])
        out[etype] = body[at + 4:at + 4 + elen]
        at += 4 + elen
    return out


def server_hello(body):
    version = struct.unpack("!H", body[:2])[0]
    random = body[2:34]
    sid = body[34]
    at = 35 + sid
    cipher = struct.unpack("!H", body[at:at + 2])[0]
    ext = extensions(body, at + 3)
    if 43 in ext and len(ext[43]) == 2:
        version = struct.unpack("!H", ext[43])[0]
    group = struct.unpack("!H", ext[51][:2])[0] if len(ext.get(51, b"")) >= 2 else None
    return {"version": version, "cipher": cipher, "group": group, "hrr": random == HRR}


def client_sni(data):
    for htype, body in handshakes(data):
        if htype == 1:
            sid = body[34]
            at = 35 + sid
            at += 2 + struct.unpack("!H", body[at:at + 2])[0]
            at += 1 + body[at]
            sni = extensions(body, at).get(0)
            return sni[5:].decode(errors="replace") if sni and len(sni) > 5 else None
    return None


def scan_tls(server_data):
    hello, kx, cert = None, None, None
    for htype, body in handshakes(server_data):
        if htype == 2:
            hello = server_hello(body)  # after a HelloRetryRequest the second ServerHello is the real one
        elif htype == 11 and cert is None:
            cert = first_certificate(body)
        elif htype == 12:
            kx = body
    if not hello:
        return None
    found = []
    version = VERSIONS.get(hello["version"], hex(hello["version"]))
    if hello["version"] < 0x0303:
        found.append((version, None))
    name = SUITE_NAMES.get(hello["cipher"])
    parts = suite(name) if name else [(f"cipher suite 0x{hello['cipher']:04x}", None)]
    for asset, param in parts:
        if asset == "ECDH" and kx and kx[0] == 3:
            asset, param = GROUPS.get(struct.unpack("!H", kx[1:3])[0], ("ECDH", None))
        elif asset == "DH" and kx:
            param = str(struct.unpack("!H", kx[:2])[0] * 8)
        elif asset == "RSA" and cert and cert[0] == "RSA":
            param = cert[1]
        found.append((asset, param))
    if hello["group"] is not None:
        found.append(GROUPS.get(hello["group"], (f"group 0x{hello['group']:04x}", None)))
    if cert:
        if cert[0] != "RSA" or not any(a == "RSA" for a, _ in parts):
            found.append(cert[:2])
        if cert[2]:
            found.append((cert[2], None))
    return version, found


def first_certificate(body):
    """TLS 1.2 Certificate message -> (key asset, param, signature hash) of the leaf certificate."""
    from file_scan import x509
    if len(body) < 6:
        return None
    clen = int.from_bytes(body[3:6], "big")
    info = x509(body[6:6 + clen])
    return (info["asset"], info["param"], info["hash"]) if info else None


# ---------------------------------------------------------------- SSH

def kexinit(data):
    """The name lists of the first SSH_MSG_KEXINIT on one side (after the version banner)."""
    end = data.find(b"\r\n") if data.startswith(b"SSH-") else -1
    if end < 0:
        return None
    i = end + 2
    while i + 6 <= len(data):
        length, pad = struct.unpack("!IB", data[i:i + 5])
        if data[i + 5] == 20:
            body, at, lists = data[i + 6 + 16:i + 4 + length - pad], 0, []
            for _ in range(10):
                n = struct.unpack("!I", body[at:at + 4])[0]
                lists.append(body[at + 4:at + 4 + n].decode(errors="replace").split(",") if n else [])
                at += 4 + n
            return {"kex": lists[0], "hostkey": lists[1], "cipher": lists[2], "mac": lists[4]}
        i += 4 + length
    return None


def scan_ssh(client_data, server_data):
    server, client = kexinit(server_data), kexinit(client_data)
    if not server:
        return None
    found = []
    aead = False
    for part in ("kex", "hostkey", "cipher", "mac"):
        offer = server[part]
        pick = next((a for a in (client or {}).get(part, []) if a in offer), None)
        if part == "cipher":
            aead = bool(pick and ("gcm" in pick or "poly1305" in pick))
        for alg in offer:
            for asset, param in ssh(alg):
                used = alg == pick and not (part == "mac" and aead)
                found.append((asset, param, not used, alg))
    banner = server_data.split(b"\r\n", 1)[0].decode(errors="replace")
    return banner, found


# ---------------------------------------------------------------- entry point

def scan_capture(file, data):
    out = []
    for (client, server), (c2s, s2c) in tcp_streams(data).items():
        def add(asset, param=None, evidence="", offered=False):
            out.append({"file": file, "where": server, "asset": asset, "param": param, "offered": offered,
                        "evidence": evidence, "client": client})
        if s2c.startswith(b"SSH-") and (r := scan_ssh(c2s, s2c)):
            banner, found = r
            for asset, param, offered, alg in found:
                add(asset, param, f"{banner}: {alg}" + (" (offered, not used)" if offered else ""), offered)
        elif r := scan_tls(s2c):
            version, found = r
            sni = client_sni(c2s)
            for asset, param in found:
                add(asset, param, f"{version}" + (f" to {sni}" if sni else ""))
        elif s2c[:5] in (b"HTTP/",) or c2s[:4] in (b"GET ", b"POST", b"PUT ", b"HEAD"):
            add("plaintext", None, c2s.split(b"\r\n", 1)[0].decode(errors="replace")[:80])
    return out
