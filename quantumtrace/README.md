# QuantumTrace rematch: Cifra

**Cifra** finds the cryptography a quantum computer will break and plans the migration. It reads source code
(Python, Java, Go), network captures, server configs (sshd, nginx, Apache), certificates and keys, AWS exports (KMS,
ACM, load balancers), dependency files and builds (JARs, Go binaries), and checks live servers. It rates every
primitive, says what replaces it (NIST FIPS 203/204/205), orders the work by Mosca's rule, gives the fix (config
block, AWS command or code diff) and exports a CycloneDX 1.6 CBOM, SARIF, CSV and a sign-off report.

Everything runs on this computer, with the Python standard library only (pywebview for the Mac window). The one
exception is optional and explicit: **Fix with Claude** sends a single file to Claude, through the user's own Claude
Code login, and gets back a patch.

[![Cifra demo video (78 s): paramiko scanned live, Claude adds a hybrid ML-KEM key exchange, public servers checked](../media/cifra-poster.jpg)](../media/cifra.mp4)

| | |
| --- | --- |
| ![Overview](cifra/screenshots/overview.png) | ![Plan](cifra/screenshots/plan.png) |
| ![Findings](cifra/screenshots/findings.png) | ![Live check](cifra/screenshots/live-check.png) |

## Use it

```sh
python cifra/server.py                 # the app in a browser: http://127.0.0.1:8766
python cifra/app.py                    # the same in a native window (pip install pywebview)
cifra/build_mac.sh                     # Cifra.app, 28 MB
```

Drop a folder, files or a zip, paste a public repository link (GitHub, GitLab, Bitbucket, Codeberg or any
`https://….git`), or try the challenge data. The scan is shown live: counters per tier climb, the kinds of files
light up and the findings scroll past as they are found (paced to about three seconds, however fast the scan).
Then:

- **Overview**: score and grade, counts per tier, what to fix first, where the cryptography is, libraries that
  block post-quantum (e.g. `cryptography 46` needs 47+), and what changed since the last scan of the same target.
- **Findings**: filter by tier or source, search, and open one for the evidence, the standard that replaces it and
  the fix (`J`/`K` to move, `Esc` to close). If Ollama has a model, "Explain" asks it locally.
- **Plan**: three waves:
  - **now**: broken today (MD5, SHA-1, RSA-1024, TLS 1.0, ECB, plain HTTP);
  - **by 2030**: anything that can be recorded today and decrypted later, plus long-lived signatures (EU roadmap
    for high-risk systems; NIST IR 8547 deprecates RSA/ECC-112 after 2030);
  - **by 2035**: everything else Shor- or Grover-weak.

  Each item has an effort (S/M/L), the Mosca check (secret lifetime + migration time vs the year you expect a
  quantum computer, both adjustable) and the fixes. Servers with an identical set-up are one item.
- **Fix with Claude**: on any code file in the plan or the findings. A sandboxed Claude Code session (an empty
  folder with a copy of that one file; it may edit only that copy and its notes, read, and search the web for
  library APIs; no shell, no personal settings or MCP servers) rewrites the file: ML-KEM or the X25519 hybrid for
  key exchange, ML-DSA for signatures, 256-bit symmetric and hashes, broken primitives removed, behaviour and
  public functions kept. Its steps appear as it works (each edit as a small diff); then the full diff arrives line by
  line with a summary, what changed, the caveats before merging and the dependencies it needs. Download it as a
  `.patch` (or all fixes of a scan as one) for `git apply`. Examples: a Python export module moved from AES-128-ECB
  with a hard-coded key to AES-256-GCM with the key from the environment (and the note that old exports must be
  re-encrypted); paramiko's Curve25519 key exchange given the `mlkem768x25519-sha256` hybrid, with the note that
  `transport.py` must offer it before anything uses it.
- **Live check**: hosts or host:port, TLS or SSH, all checked at once, each shown as soon as it answers. Cifra builds its own ClientHello, so it can ask whether a server
  supports hybrid ML-KEM even where the local OpenSSL cannot. It offers only the post-quantum groups with no key
  share; a server that supports one answers with a HelloRetryRequest naming it. It also asks whether the server
  still accepts TLS 1.0/1.1, RSA key exchange or 3DES/RC4. (On 25 Nov 2026 cloudflare.com and google.com used
  X25519MLKEM768 and github.com did not; google.com and cloudflare.com still accept TLS 1.0, google.com 3DES.)
- **History**: every scan, score over time, and a comparison of any two (new and fixed findings).
- **Exports**: report (prints to a PDF for sign-off), CBOM, SARIF, plan CSV, JSON.

The same engine on the command line and in CI:

```sh
python scan.py ./repo                                   # table
python scan.py ./repo --html report.html --cbom cbom.cdx.json --sarif cifra.sarif
python scan.py ./repo --update-baseline .cifra-baseline.json    # accept what is there today...
python scan.py ./repo --baseline .cifra-baseline.json --fail-on critical   # ...fail only on new findings
python plan.py ./repo                                   # the plan in the terminal
python probe.py example.com git.example.com:22 --json probe.json
python collect_aws.py --region eu-west-1 --out aws-export && python scan.py aws-export
python evaluate.py heldout -v                           # score against the answer key
python tests/check.py                                   # every check
```

- **GitHub Action**: `uses: DmcpEI/JunctionXLisbon2026-Rematch/quantumtrace@main` with `fail-on`, `baseline` and
  `upload-sarif` (findings appear as code-scanning alerts).
- **pre-commit**: hook `cifra` from this repository (`.pre-commit-hooks.yaml`); it blocks commits that add critical
  or already-broken cryptography.
- **AWS**: `collect_aws.py` only makes read-only list/describe calls (the SecurityAudit policy covers them), so
  it changes nothing and costs nothing on a normal account. It is tested without AWS: `tests/fake_aws.py` replays
  the organisers' exports through the same calls.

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
| Engine | 2,615 lines of Python, standard library only (the app adds 1,633 lines of Python, HTML, CSS and JS) | 9,465 lines of Python, 173 MB of dependencies |
| Time on the samples | 0.04 s | 0.8 s |
| App | local web app and 28 MB Mac app; nothing leaves the computer | web app on Vercel, API, accounts (Firebase) |
| Beyond the scan | migration plan with fixes, live TLS/SSH check (ML-KEM), history and diffs, SARIF, baselines, GitHub Action, pre-commit, AWS collector, local-model explanations | browser and VS Code extensions, PDF, AI fixes (Gemini), runtime tracer |

## How it decides

Python code that implements a named hybrid key exchange (paramiko's `mlkem768x25519-sha256`, detected with the
`cryptography` package's `MLKEM768PrivateKey`) has its X25519 counted as the hybrid's classical half, so quantum-safe.
In TLS settings a plain X25519 listed after `X25519MLKEM768` stays critical: it is a classical fallback (the held-out
answer key says so, and the evaluation is unchanged).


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
scan.py          CLI: walks the folder, merges and classifies findings, score, SARIF/CBOM/HTML, baselines
rules.py         tiers, replacements, cipher suite / TLS group / SSH algorithm tables
code_scan.py     Python, Java, Go
net_scan.py      pcap/pcapng -> TCP -> TLS and SSH handshakes
file_scan.py     certificates, keys, sshd/nginx/Apache configs
cloud_scan.py    AWS KMS, ACM, load balancers (aws_elb_policies.json: AWS's policy table)
deps_scan.py     dependency files, JARs and class files, Go binaries
plan.py          migration plan (Mosca, waves, effort, grouping)      fixes.py   config blocks, AWS commands, code diffs
probe.py         live TLS/SSH check                                   collect_aws.py   read-only AWS collection
cbom.py, sarif.py, report.py   exports
evaluate.py, winner_adapter.py  scoring against the answer keys
cifra/           the app: server.py, app.py (Mac window), static/, build_mac.sh, tests/smoke.mjs
action.yml, hooks/precommit.py  CI
tests/           check.py (everything), fake_aws.py
data/samples     organisers' data      data/heldout  our test set      data/key  answer keys and tier table
```

Limits: Go binaries show what is linked in, which can include what a used package pulls in (crypto/rsa brings
crypto/sha3); key sizes are not recoverable from Java bytecode; TLS 1.3 certificates are encrypted in captures.
