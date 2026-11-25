"""Answer key for a capture, read with tshark (an independent dissector, not our parser).

    python data/key/network_key.py data/samples/network-capture/network.pcap network-capture/network.pcap > data/key/network.json
    python data/key/network_key.py data/heldout/network/heldout.pcap network/heldout.pcap > /tmp/heldout-network.json  # then merged into data/key/heldout.json

One entry per server endpoint and negotiated primitive: TLS from the last ServerHello of the connection (after a
HelloRetryRequest), the TLS 1.2 key exchange message and the server certificate; SSH from both KEXINITs (the first
algorithm of the client's list that the server also offers). Algorithms a server offers but that were not chosen
are marked optional: reporting them is neither a miss nor a false alarm.
"""
import json
import subprocess
import sys
from collections import defaultdict

SUITES = {  # TLS cipher suite -> primitives besides the key exchange group
    "0x002f": ["RSA", "AES:128", "HMAC-SHA1"],                       # TLS_RSA_WITH_AES_128_CBC_SHA
    "0x003c": ["RSA", "AES:128", "HMAC-SHA256"],                     # TLS_RSA_WITH_AES_128_CBC_SHA256
    "0x009f": ["DH", "RSA", "AES:256", "SHA-384"],                   # TLS_DHE_RSA_WITH_AES_256_GCM_SHA384
    "0xc013": ["ECDH", "RSA", "AES:128", "HMAC-SHA1"],               # TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA
    "0xc030": ["ECDH", "RSA", "AES:256", "SHA-384"],                 # TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384
    "0x1301": ["AES:128", "SHA-256"],
    "0x1302": ["AES:256", "SHA-384"],
    "0x1303": ["ChaCha20-Poly1305", "SHA-256"],
}
GROUPS = {"23": "ECDH:P-256", "24": "ECDH:P-384", "25": "ECDH:P-521", "29": "X25519", "30": "X448",
          "4587": "SecP256r1MLKEM768", "4588": "X25519MLKEM768", "4589": "SecP384r1MLKEM1024"}
VERSIONS = {"0x0300": "SSL 3.0", "0x0301": "TLS 1.0", "0x0302": "TLS 1.1"}
OIDS = {"1.2.840.113549.1.1.5": "SHA-1", "1.2.840.113549.1.1.11": "SHA-256", "1.2.840.113549.1.1.12": "SHA-384",
        "1.2.840.10045.4.3.2": "SHA-256", "1.2.840.10045.4.3.3": "SHA-384", "1.3.101.112": "Ed25519",
        "2.16.840.1.101.3.4.3.18": "ML-DSA:65"}
SSH = {
    "mlkem768x25519-sha256": ["X25519MLKEM768", "SHA-256"],
    "sntrup761x25519-sha512": ["sntrup761x25519", "SHA-512"],
    "sntrup761x25519-sha512@openssh.com": ["sntrup761x25519", "SHA-512"],
    "curve25519-sha256": ["X25519", "SHA-256"], "curve25519-sha256@libssh.org": ["X25519", "SHA-256"],
    "ecdh-sha2-nistp256": ["ECDH:P-256", "SHA-256"], "ecdh-sha2-nistp384": ["ECDH:P-384", "SHA-384"],
    "ecdh-sha2-nistp521": ["ECDH:P-521", "SHA-512"],
    "diffie-hellman-group1-sha1": ["DH:1024", "SHA-1"], "diffie-hellman-group14-sha1": ["DH:2048", "SHA-1"],
    "diffie-hellman-group14-sha256": ["DH:2048", "SHA-256"], "diffie-hellman-group16-sha512": ["DH:4096", "SHA-512"],
    "diffie-hellman-group18-sha512": ["DH:8192", "SHA-512"], "diffie-hellman-group-exchange-sha256": ["DH", "SHA-256"],
    "ssh-rsa": ["RSA", "SHA-1"], "rsa-sha2-256": ["RSA", "SHA-256"], "rsa-sha2-512": ["RSA", "SHA-512"],
    "ssh-ed25519": ["Ed25519"], "ecdsa-sha2-nistp256": ["ECDSA:P-256", "SHA-256"],
    "aes128-cbc": ["AES:128"], "aes128-ctr": ["AES:128"], "aes192-ctr": ["AES:192"], "aes256-ctr": ["AES:256"],
    "aes128-gcm@openssh.com": ["AES:128"], "aes256-gcm@openssh.com": ["AES:256"], "3des-cbc": ["3DES"],
    "chacha20-poly1305@openssh.com": ["ChaCha20-Poly1305"],
    "hmac-sha1": ["HMAC-SHA1"], "hmac-sha2-256": ["HMAC-SHA256"], "hmac-sha2-512": ["HMAC-SHA512"],
    "hmac-sha2-256-etm@openssh.com": ["HMAC-SHA256"], "hmac-sha2-512-etm@openssh.com": ["HMAC-SHA512"],
}


def tshark(pcap, filter_, *fields):
    out = subprocess.run(["tshark", "-r", pcap, "-Y", filter_, "-T", "fields", "-E", "separator=|",
                          *[a for f in fields for a in ("-e", f)]], capture_output=True, text=True, check=True).stdout
    return [line.split("|") for line in out.splitlines() if line]


def main(pcap, file):
    found = defaultdict(dict)  # where -> {(asset, param): optional}

    def add(where, item, optional=False):
        asset, _, param = item.partition(":")
        k = (asset, param or None)
        found[where][k] = found[where].get(k, True) and optional

    hello = {}
    for stream, src, port, version, supported, suite, group in tshark(
            pcap, "tls.handshake.type==2", "tcp.stream", "ip.src", "tcp.srcport", "tls.handshake.version",
            "tls.handshake.extensions.supported_version", "tls.handshake.ciphersuite",
            "tls.handshake.extensions_key_share_group"):
        hello[stream] = (f"{src}:{port}", supported or version, suite, group)  # the last ServerHello wins (HRR)
    kx = {s: (curve, plen) for s, curve, plen in tshark(pcap, "tls.handshake.type==12", "tcp.stream",
                                                         "tls.handshake.server_named_curve", "tls.handshake.p_len")}
    certs = {s: (oids, modulus) for s, oids, modulus in tshark(pcap, "tls.handshake.type==11", "tcp.stream",
                                                              "x509af.algorithm.id", "pkcs1.modulus")}
    for stream, (where, version, suite, group) in hello.items():
        if version in VERSIONS:
            add(where, VERSIONS[version])
        curve, plen = kx.get(stream, ("", ""))
        for item in SUITES[suite]:
            if item == "ECDH" and curve:
                item = GROUPS[str(int(curve, 16))]
            if item == "DH" and plen:
                item = f"DH:{int(plen) * 8}"
            if item == "RSA" and stream in certs:
                modulus = certs[stream][1].split(",")[0]
                item = f"RSA:{len(modulus.removeprefix('00')) * 4}"
            add(where, item)
        if group:
            add(where, GROUPS[group])
        if stream in certs:
            add(where, OIDS[certs[stream][0].split(",")[0]])  # the leaf certificate's signature hash

    for src, port in tshark(pcap, "http.response", "ip.src", "tcp.srcport"):
        add(f"{src}:{port}", "plaintext", optional=True)  # HTTP without TLS: a weakness, not an algorithm

    kexinit = {}
    for stream, src, sport, dport, *lists in tshark(
            pcap, "ssh.message_code==20", "tcp.stream", "ip.src", "tcp.srcport", "tcp.dstport", "ssh.kex_algorithms",
            "ssh.server_host_key_algorithms", "ssh.encryption_algorithms_client_to_server",
            "ssh.mac_algorithms_client_to_server"):
        side = "server" if sport == "22" or int(sport) < int(dport) else "client"
        kexinit.setdefault(stream, {})[side] = (f"{src}:{sport}", [lst.split(",") for lst in lists])
    for sides in kexinit.values():
        where, server = sides["server"]
        client = sides["client"][1]
        aead = False
        for i, (offer, wants) in enumerate(zip(server, client)):
            pick = next(a for a in wants if a in offer)
            aead = aead or (i == 2 and ("gcm" in pick or "poly1305" in pick))
            for alg in offer:
                if alg.startswith(("ext-info", "kex-strict")):
                    continue
                for item in SSH[alg]:
                    add(where, item, optional=alg != pick or (i == 3 and aead))  # AEAD ciphers carry their own MAC

    key = []
    for where, items in found.items():
        sized = {a for (a, p) in items if p}
        for (asset, param), optional in sorted(items.items(), key=str):
            if param is None and asset in sized and not optional:
                continue  # "RSA" from the cipher suite is the same key as "RSA 2048" from the certificate
            e = {"file": file, "where": where, "asset": asset}
            if param:
                e["param"] = param
            if optional:
                e["optional"] = True
            key.append(e)
    json.dump(key, sys.stdout, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
