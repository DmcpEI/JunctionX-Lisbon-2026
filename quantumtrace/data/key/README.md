# Answer keys

Written before any scanner code, so the scanner is scored against what is really in the files, not against its own
output.

| File | Covers | Entries (required) |
| --- | --- | --- |
| `samples.json` | the organisers' code samples and cloud exports (`data/samples/`) | 112 (92) |
| `network.json` | the organisers' capture, generated from tshark by `network_key.py` | 493 (411) |
| `heldout.json` | our own test set (`data/heldout/`): code with traps, SSH/nginx configs, certificates, other cloud exports, and a capture of real handshakes | 197 (158) |
| `tiers.json` | the classification every entry is scored against | |

Each entry is one cryptographic primitive at one place: `file`, `where` (an endpoint `ip:port` or an ARN; absent for
code, configs and certificates, which are matched per file), `asset`, `param` (key size, curve or parameter set
when the input states it) and `optional`.

Rules used when writing the keys:

- A primitive counts when the input really uses or enables it. Names in comments, commented-out config lines and
  log strings do not count. `RSA/ECB/OAEP...` in Java is RSA with OAEP, not ECB.
- Hash functions count where they are chosen (HMAC, signatures, KDFs, cipher suites). An HMAC entry and the bare
  hash match each other (`HMAC-SHA256` ~ `SHA-256`), and `ECDHE` matches `ECDH`.
- Network: what was negotiated is required; what a server offered but did not use is optional. TLS 1.3
  certificates are encrypted, so only TLS 1.2 certificates are in the key.
- Load balancers: the primitives the AWS security policy enables (AWS table of ELB security policies, retrieved
  November 2026). RSA key exchange is optional where the listener's certificate is ECDSA.
- Weaknesses that are not algorithms (ECB, hard-coded keys, non-cryptographic random, plain HTTP) are optional.

Scoring: recall over required entries, precision over reported entries (an entry that matches an optional one is
neither right nor wrong), tier accuracy over matched entries, and parameter accuracy where the key has a parameter.
