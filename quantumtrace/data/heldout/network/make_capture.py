"""Builds heldout.pcap: real TLS and SSH handshakes recorded through a small TCP proxy and written as a pcap with
made-up addresses (198.51.100.0/24 clients, 203.0.113.0/24 servers).

    python data/heldout/network/make_capture.py

TLS servers are local `openssl s_server` processes (Homebrew OpenSSL 3.5 or newer, for ML-KEM and ML-DSA); SSH goes
to github.com. Run once; the pcap is committed and its answer key comes from tshark (data/key/network_key.py).
"""
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

OPENSSL = "/opt/homebrew/bin/openssl"
OUT = Path(__file__).with_name("heldout.pcap")
TLS = [  # (server port in the pcap, certificate key, server options, client options)
    (443, "mldsa65", ["-tls1_3", "-groups", "X25519MLKEM768", "-ciphersuites", "TLS_AES_256_GCM_SHA384"], []),
    (443, "p384", ["-tls1_3", "-groups", "SecP384r1MLKEM1024"], ["-groups", "SecP384r1MLKEM1024:X25519"]),
    (8443, "p384", ["-tls1_3", "-groups", "secp384r1", "-ciphersuites", "TLS_CHACHA20_POLY1305_SHA256"], []),
    (443, "rsa2048", ["-tls1_2", "-groups", "P-256", "-cipher", "ECDHE-RSA-AES256-GCM-SHA384"], []),
    (993, "rsa1024", ["-tls1_2", "-cipher", "AES128-SHA256:@SECLEVEL=0"], ["-cipher", "ALL:@SECLEVEL=0"]),
    (636, "rsa2048", ["-tls1", "-cipher", "ECDHE-RSA-AES128-SHA:@SECLEVEL=0"], ["-tls1", "-cipher", "ALL:@SECLEVEL=0"]),
    (5061, "rsa2048", ["-tls1_2", "-cipher", "DHE-RSA-AES256-GCM-SHA384", "-dhparam", "ffdhe2048"], []),
    (9093, "p256", ["-tls1_3", "-groups", "X25519", "-ciphersuites", "TLS_AES_128_GCM_SHA256"], []),
]
SSH = [  # extra ssh client options; the server is github.com:22
    [],
    ["-o", "KexAlgorithms=ecdh-sha2-nistp256", "-o", "HostKeyAlgorithms=ecdsa-sha2-nistp256",
     "-o", "Ciphers=aes128-ctr", "-o", "MACs=hmac-sha2-256"],
]
KEYS = {"rsa2048": ["-newkey", "rsa:2048", "-sha256"], "rsa1024": ["-newkey", "rsa:1024", "-sha1"],
        "p384": ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-384", "-sha384"],
        "p256": ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-sha256"],
        "mldsa65": ["-newkey", "ml-dsa-65"]}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def record(upstream, run_client):
    """Proxies one connection to `upstream` while `run_client(port)` runs; returns [(from_client, bytes), ...]."""
    listener = socket.create_server(("127.0.0.1", 0))
    chunks, lock = [], threading.Lock()

    def pump(src, dst, from_client):
        while data := src.recv(65536):
            with lock:
                chunks.append((from_client, data))
            dst.sendall(data)
        dst.shutdown(socket.SHUT_WR)

    def serve():
        client, _ = listener.accept()
        server = socket.create_connection(upstream)
        threads = [threading.Thread(target=pump, args=(client, server, True), daemon=True),
                   threading.Thread(target=pump, args=(server, client, False), daemon=True)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    run_client(listener.getsockname()[1])
    t.join(12)
    listener.close()
    return chunks


def pcap(sessions):
    """sessions: [(client_ip, server_ip, server_port, chunks)] -> pcap bytes (Ethernet, IPv4, TCP)."""
    def ip(a):
        return socket.inet_aton(a)

    def packet(src, dst, sport, dport, seq, ack, flags, payload):
        tcp = struct.pack("!HHIIBBHHH", sport, dport, seq, ack, 5 << 4, flags, 65535, 0, 0) + payload
        ipv4 = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0x4000, 64, 6, 0, ip(src), ip(dst)) + tcp
        return b"\x02\x00\x00\x00\x00\x02\x02\x00\x00\x00\x00\x01\x08\x00" + ipv4

    out = [struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)]
    clock = 1_790_000_000.0
    for n, (cip, sip, port, chunks) in enumerate(sessions):
        cport, cseq, sseq = 49200 + n, 1000, 5000
        frames = [(cip, sip, cport, port, cseq, 0, 0x02, b""), (sip, cip, port, cport, sseq, cseq + 1, 0x12, b""),
                  (cip, sip, cport, port, cseq + 1, sseq + 1, 0x10, b"")]
        cseq, sseq = cseq + 1, sseq + 1
        for from_client, data in chunks:
            for i in range(0, len(data), 1400):
                part = data[i:i + 1400]
                if from_client:
                    frames.append((cip, sip, cport, port, cseq, sseq, 0x18, part))
                    cseq += len(part)
                else:
                    frames.append((sip, cip, port, cport, sseq, cseq, 0x18, part))
                    sseq += len(part)
        for f in frames:
            clock += 0.001
            frame = packet(*f)
            out.append(struct.pack("<IIII", int(clock), int(clock % 1 * 1e6), len(frame), len(frame)) + frame)
    return b"".join(out)


def main():
    sessions = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, (port, keytype, server_opts, client_opts) in enumerate(TLS):
            key, cert = f"{tmp}/{keytype}.key", f"{tmp}/{keytype}.pem"
            if not Path(cert).exists():
                subprocess.run([OPENSSL, "req", "-x509", *KEYS[keytype], "-nodes", "-days", "365",
                                "-subj", f"/CN={keytype}.heldout.test", "-keyout", key, "-out", cert],
                               check=True, capture_output=True)
            local = free_port()
            server = subprocess.Popen([OPENSSL, "s_server", "-accept", str(local), "-cert", cert, "-key", key,
                                       "-naccept", "1", "-quiet", *server_opts],
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.5)
            chunks = record(("127.0.0.1", local), lambda p: subprocess.run(
                [OPENSSL, "s_client", "-connect", f"127.0.0.1:{p}", "-servername", f"svc{n}.heldout.test",
                 *client_opts], input=b"Q\n", capture_output=True, timeout=10))
            server.kill()
            sessions.append((f"198.51.100.{10 + n}", f"203.0.113.{10 + n}", port, chunks))
        for n, opts in enumerate(SSH):
            chunks = record((socket.gethostbyname("github.com"), 22), lambda p: subprocess.run(
                ["ssh", "-p", str(p), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
                 "-o", "UserKnownHostsFile=/dev/null", "-o", "PubkeyAuthentication=no", *opts, "git@127.0.0.1"],
                capture_output=True, timeout=15))
            sessions.append((f"198.51.100.{50 + n}", f"203.0.113.{50 + n}", 22, chunks))
    OUT.write_bytes(pcap(sessions))
    print(f"{OUT}: {len(sessions)} sessions")


if __name__ == "__main__":
    main()
