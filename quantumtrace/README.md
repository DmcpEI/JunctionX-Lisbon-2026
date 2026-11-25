# QuantumTrace rematch

Finds the cryptography a quantum computer will break, in source code (Python, Java, Go), network captures, server
configs (sshd, nginx, Apache), certificates and keys, and AWS exports (KMS, ACM, load balancers). It rates every
primitive, says what replaces it (NIST FIPS 203/204/205) and writes a CycloneDX 1.6 CBOM and a one-page HTML report.

It uses only the Python standard library: no install, no Docker, 1,656 lines, 0.04 s on the challenge data.

```sh
python scan.py data/samples                        # table in the terminal
python scan.py data/samples --html report.html     # one-file report: score, what to fix first, every finding
python scan.py data/samples --cbom cbom.json       # CycloneDX 1.6 CBOM (validates against the official schema)
python scan.py data/samples --json findings.json
python scan.py ./my-repo --fail-on critical        # exit code 1 for CI
python evaluate.py heldout -v                      # score against the answer key
```

The brief is `data/brief.pdf`; the organisers' data is in `data/samples/`.

## Results

Every finding is one primitive at one place (a file, an endpoint `ip:port` or an ARN). The answer keys in
`data/key/` were written and committed **before any scanner code** (commit `765d4a3`); the network keys come from
tshark, an independent dissector. `data/key/README.md` has the rules.

| Set | | Recall | Precision | Tier right | Broken-today right | Size right |
| --- | --- | --- | --- | --- | --- | --- |
| Organisers' samples (502 primitives) | **ours** | **1.000** | **1.000** | **1.000** | **1.000** | **1.000** |
| | event winner | 0.869 | 1.000 | 1.000 | 0.993 | 1.000 |
| Our held-out test (157 primitives) | **ours** | **1.000** | **1.000** | **1.000** | **1.000** | **1.000** |
| | event winner | 0.815 | 1.000 | 0.992 | 0.969 | 0.778 |

The winner is [QuantumTrace-NOC](https://github.com/davidzrs/QuantumTrace-NOC), the overall winner of JunctionX
Lisbon 2026, run from its own CLI; `winner_adapter.py` maps its JSON into our format, choosing in its favour whenever
there was a choice.

Most of the winner's misses are hashes that come with a TLS or SSH cipher suite (the SHA-384 in
TLS_AES_256_GCM_SHA384, the SHA-1 in diffie-hellman-group14-sha1), which it does not list on their own. Without those
(`evaluate.py --core`), the winner scores 0.997 on the samples and 0.936 on the held-out set, and we score 1.000 on
both. What it still misses on the held-out set:

- post-quantum algorithms used through liboqs in Python (ML-KEM-768, ML-DSA-65);
- the hybrid X25519MLKEM768 and X25519 in a Go `tls.Config{CurvePreferences: ...}`;
- SHA3-256 picked by name through a constant (`hashlib.new(FINGERPRINT)`);
- the size of AES from a Java `KeyGenerator.init(128)`;
- the hashes of KMS encryption algorithms (`RSAES_OAEP_SHA_1`).

Its tier and broken-today mistakes: AES-192 rated medium (it is NIST category 3), DSA-2048 called broken, an
RSA-1024 server certificate in a capture not called broken. It also calls HMAC-MD5 not broken; our key says broken,
a judgement call (NIST no longer approves MD5 at all).

**Read these numbers with care.** The held-out set was written by the same person (me) who wrote the scanner. It
was written before the scanner, but with the same idea of what matters, so it tests what I thought of, not what I
did not. The samples are the organisers' data and were used while building. The config and certificate files of
the held-out set were also used while building `file_scan.py`, because the organisers gave none (two bugs found that
way: DER tags and the SHA-256 hidden in `ECDHE-RSA-CHACHA20-POLY1305`). After the first scanner run, the plain-HTTP
endpoints were added to the network key as optional entries, which the key's own rules already required, and the
evaluator was fixed so that a SHA-1 finding cannot claim an HMAC-SHA1 entry.

| | Ours | Winner |
| --- | --- | --- |
| Engine | 1,656 lines of Python, standard library only | 9,465 lines of Python, 173 MB of dependencies |
| Time on the samples | 0.04 s | 0.8 s |
| Interfaces | CLI, HTML report, CBOM | CLI, web app, API, browser and VS Code extensions, PDF, AI fixes |

## How it decides

- **Critical**: Shor's algorithm breaks it (RSA, DSA, DH, ECDH, X25519, ECDSA, EdDSA, at any size).
- **Medium**: Grover's algorithm leaves it under 128 bits (AES-128, 3DES, SHA-1, MD5, SHA-224, HMAC-SHA1).
- **Safe**: AES-192/256, ChaCha20-Poly1305, SHA-256 and up, SHA-3, HMAC-SHA256+, PBKDF2/bcrypt/scrypt/Argon2,
  ML-KEM, ML-DSA, SLH-DSA, and hybrids (X25519MLKEM768, sntrup761x25519): the post-quantum half protects the secret.
- **Broken today**, on top of the tier: RSA/DH/DSA under 2048 bits, MD5, SHA-1, DES, 3DES, RC4, TLS 1.0/1.1, ECB,
  hard-coded keys, non-cryptographic random numbers for secrets, plain HTTP.
- **Harvest now, decrypt later**: key exchange (and RSA carrying keys) in captures, load balancer policies and KMS
  encryption keys comes first in the report, because traffic recorded today is decrypted when the quantum computer
  arrives.

What each input gives:

- **Code** (`code_scan.py`): Python through `ast` (aliases, module constants, parameter defaults); Java and Go with
  comments stripped and constants resolved. Only calls count, so algorithm names in comments, docstrings and log
  messages are ignored. Key sizes come from the call (`key_size=1024`, `initialize(RSA_BITS)`), from the key itself
  (`b"0123456789ABCDEF"` is AES-128) or from the file's key-length constants.
- **Captures** (`net_scan.py`): pcap and pcapng are read into TCP streams. TLS is found on any port, including
  after STARTTLS or a Postgres SSLRequest, and after a HelloRetryRequest. The scanner reports the version, suite,
  group, TLS 1.2 key exchange size and certificate. For SSH it reports what was negotiated, and also what the
  server offers without using it.
- **Configs and certificates** (`file_scan.py`): sshd `KexAlgorithms/HostKeyAlgorithms/Ciphers/MACs`, nginx and
  Apache protocols, cipher strings and groups. Certificates, CSRs, public and private keys (PEM, DER, OpenSSH) are
  read with a small DER parser, including ML-DSA.
- **AWS** (`cloud_scan.py`): KMS key specs and algorithms, ACM certificates, and listeners expanded through AWS's
  own table of security policies (`aws_elb_policies.json`, 46 policies including the 2025 ML-KEM ones).

## Files

```
scan.py          CLI: walks the folder, merges and classifies findings, score and grade
rules.py         tiers, replacements, cipher suite / TLS group / SSH algorithm tables
code_scan.py     Python, Java, Go
net_scan.py      pcap/pcapng -> TCP -> TLS and SSH handshakes
file_scan.py     certificates, keys, sshd/nginx/Apache configs
cloud_scan.py    AWS KMS, ACM, load balancers
cbom.py          CycloneDX 1.6
report.py        HTML report
evaluate.py      scores any findings against the answer keys
winner_adapter.py  maps the winner's JSON for evaluate.py
data/samples     organisers' data      data/heldout  our test set (make_capture.py rebuilds its pcap)
data/key         answer keys and tier table
```
