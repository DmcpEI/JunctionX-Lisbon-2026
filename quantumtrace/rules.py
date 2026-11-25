"""How each primitive fares against a quantum computer, and what replaces it.

A finding is a dict: file, where (endpoint or ARN, optional), line (optional), asset, param (key size, curve or
parameter set, optional), evidence. `classify` adds tier, broken and fix.
"""
import re

SHOR = {"RSA", "DSA", "DH", "ECDH", "ECDSA", "X25519", "X448", "Ed25519", "Ed448"}
GROVER = {"3DES", "DES", "RC4", "MD5", "SHA-1", "SHA-224", "HMAC-SHA1", "HMAC-MD5", "SHA-1 (HMAC)"}
SAFE = {"ChaCha20-Poly1305", "SHA-256", "SHA-384", "SHA-512", "SHA3-256", "SHA3-384", "SHA3-512", "SHAKE256",
        "HMAC-SHA256", "HMAC-SHA384", "HMAC-SHA512", "PBKDF2", "scrypt", "bcrypt", "Argon2", "ML-KEM", "ML-DSA",
        "SLH-DSA", "X25519MLKEM768", "SecP256r1MLKEM768", "SecP384r1MLKEM1024", "sntrup761x25519"}
NOT_ALGORITHMS = {"TLS 1.0", "TLS 1.1", "SSL 3.0", "SSL 2.0", "ECB", "hardcoded key", "non-crypto RNG", "plaintext"}
ALWAYS_BROKEN = {"MD5", "SHA-1", "3DES", "DES", "RC4", "HMAC-MD5"} | NOT_ALGORITHMS

KEM = "ML-KEM-768 (FIPS 203), or the hybrid X25519MLKEM768 while peers catch up"
SIGN = "ML-DSA-65 (FIPS 204), or SLH-DSA (FIPS 205) for long-lived roots and firmware"
FIXES = {
    "RSA": f"{KEM} for encryption and key exchange; {SIGN} for signatures",
    "DSA": SIGN, "ECDSA": SIGN, "Ed25519": SIGN, "Ed448": SIGN,
    "DH": KEM, "ECDH": KEM, "X25519": KEM, "X448": KEM,
    "AES": "AES-256 (AES-256-GCM)", "3DES": "AES-256-GCM", "DES": "AES-256-GCM", "RC4": "AES-256-GCM or ChaCha20-Poly1305",
    "MD5": "SHA-384 or SHA3-256 (FIPS 202); for passwords a KDF such as Argon2id or PBKDF2",
    "SHA-1": "SHA-384 or SHA3-256", "SHA-224": "SHA-384", "HMAC-SHA1": "HMAC-SHA384", "HMAC-MD5": "HMAC-SHA384",
    "TLS 1.0": "TLS 1.3 (TLS 1.2 at least)", "TLS 1.1": "TLS 1.3 (TLS 1.2 at least)", "SSL 3.0": "TLS 1.3",
    "ECB": "an authenticated mode such as GCM", "hardcoded key": "a key from a KMS or secret store",
    "non-crypto RNG": "a cryptographic generator (secrets, SecureRandom, crypto/rand)",
    "plaintext": "TLS 1.3 with a hybrid ML-KEM group",
}


def classify(f):
    """Adds tier ('critical', 'medium', 'safe' or 'none' for weaknesses that are not algorithms), broken and fix."""
    asset, param = f["asset"], f.get("param")
    if asset == "library":  # a dependency: what matters is whether it can do post-quantum yet
        f.update(tier="info", broken=False, fix="" if f.get("pq_ready") else f.get("evidence", ""))
        return f
    bits = int(param) if param and param.isdigit() else None
    if f.get("hybrid"):  # paired with ML-KEM: the hybrid holds as long as either half does
        tier = "safe"
    elif asset in SHOR:
        tier = "critical"
    elif asset == "AES":
        tier = "medium" if bits is None or bits < 192 else "safe"  # size unknown: assume the weaker one
    elif asset in GROVER:
        tier = "medium"
    elif asset in SAFE or asset.startswith(("ML-", "SLH-")):
        tier = "safe"
    elif asset in NOT_ALGORITHMS:
        tier = "none"
    else:
        tier = "unknown"
    broken = asset in ALWAYS_BROKEN or (asset in {"RSA", "DH", "DSA"} and bits is not None and bits < 2048)
    f.update(tier=tier, broken=broken, fix=FIXES.get(asset, "") if tier in ("critical", "medium", "none") else "")
    return f


def name(asset, param=None):
    if not param:
        return asset
    return f"{asset}-{param}" if asset in {"AES", "RSA", "DH", "DSA", "ML-KEM", "ML-DSA"} else f"{asset} {param}"


# OpenSSL / IANA cipher suite names -> primitives. Used for TLS configs, cloud policies and captured handshakes.
def suite(cipher):
    """'ECDHE-RSA-AES256-GCM-SHA384' or 'TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384' -> [(asset, param), ...]."""
    c = cipher.upper().replace("_", "-").removeprefix("TLS-").replace("-WITH-", "-")
    out = []
    if re.fullmatch(r"(AES-\d+-(GCM|CCM)|CHACHA20-POLY1305)-SHA\d+", c):
        pass  # a TLS 1.3 suite: the key exchange group is negotiated separately
    elif c.startswith(("ECDHE-", "EECDH")):
        out.append(("ECDH", None))
    elif c.startswith(("DHE-", "EDH-")):
        out.append(("DH", None))
    elif not c.startswith(("PSK-", "SRP-")):
        out.append(("RSA", None))  # plain RSA key transport
    if "-ECDSA-" in c:
        out.append(("ECDSA", None))
    elif "-RSA-" in c and ("ECDHE" in c or "DHE" in c):
        out.append(("RSA", None))
    if m := re.search(r"AES-?(128|256)", c):
        out.append(("AES", m.group(1)))
    if "CHACHA20" in c:
        out.append(("ChaCha20-Poly1305", None))
    if "DES-CBC3" in c or "3DES" in c:
        out.append(("3DES", None))
    elif re.search(r"(^|-)DES-CBC(-|$)", c):
        out.append(("DES", None))
    if "RC4" in c:
        out.append(("RC4", None))
    aead = "GCM" in c or "CCM" in c or "CHACHA20" in c
    if "CHACHA20-POLY1305" in c and not re.search(r"-SHA\d*$", c):
        out.append(("SHA-256", None))  # OpenSSL leaves the PRF hash out of ECDHE-RSA-CHACHA20-POLY1305
    if m := re.search(r"-(SHA|SHA256|SHA384|MD5)$", c):
        h = {"SHA": "SHA-1", "SHA256": "SHA-256", "SHA384": "SHA-384", "MD5": "MD5"}[m.group(1)]
        out.append((h if aead else {"SHA-1": "HMAC-SHA1", "MD5": "HMAC-MD5"}.get(h, "HMAC-" + h.replace("-", "")), None))
    return out


GROUPS = {  # TLS named groups (IANA id and OpenSSL/nginx spellings) -> (asset, param)
    23: ("ECDH", "P-256"), 24: ("ECDH", "P-384"), 25: ("ECDH", "P-521"), 29: ("X25519", None), 30: ("X448", None),
    256: ("DH", "2048"), 257: ("DH", "3072"), 258: ("DH", "4096"), 259: ("DH", "6144"), 260: ("DH", "8192"),
    0x11EB: ("SecP256r1MLKEM768", None), 0x11EC: ("X25519MLKEM768", None), 0x11ED: ("SecP384r1MLKEM1024", None),
    0x6399: ("X25519Kyber768Draft00", None), 0x0200: ("ML-KEM", "512"), 0x0201: ("ML-KEM", "768"),
    0x0202: ("ML-KEM", "1024"),
}
GROUP_NAMES = {"prime256v1": 23, "secp256r1": 23, "p-256": 23, "p256": 23, "secp384r1": 24, "p-384": 24, "p384": 24,
               "secp521r1": 25, "p-521": 25, "p521": 25, "x25519": 29, "x448": 30, "ffdhe2048": 256,
               "ffdhe3072": 257, "ffdhe4096": 258, "x25519mlkem768": 0x11EC, "secp256r1mlkem768": 0x11EB,
               "secp384r1mlkem1024": 0x11ED, "mlkem768": 0x0201, "mlkem1024": 0x0202}

SSH = {  # SSH algorithm names (kex, host key, cipher, MAC) -> primitives
    "mlkem768x25519-sha256": [("X25519MLKEM768", None), ("SHA-256", None)],
    "sntrup761x25519-sha512": [("sntrup761x25519", None), ("SHA-512", None)],
    "curve25519-sha256": [("X25519", None), ("SHA-256", None)], "curve448-sha512": [("X448", None), ("SHA-512", None)],
    "ecdh-sha2-nistp256": [("ECDH", "P-256"), ("SHA-256", None)], "ecdh-sha2-nistp384": [("ECDH", "P-384"), ("SHA-384", None)],
    "ecdh-sha2-nistp521": [("ECDH", "P-521"), ("SHA-512", None)],
    "diffie-hellman-group1-sha1": [("DH", "1024"), ("SHA-1", None)],
    "diffie-hellman-group14-sha1": [("DH", "2048"), ("SHA-1", None)],
    "diffie-hellman-group14-sha256": [("DH", "2048"), ("SHA-256", None)],
    "diffie-hellman-group15-sha512": [("DH", "3072"), ("SHA-512", None)],
    "diffie-hellman-group16-sha512": [("DH", "4096"), ("SHA-512", None)],
    "diffie-hellman-group18-sha512": [("DH", "8192"), ("SHA-512", None)],
    "diffie-hellman-group-exchange-sha1": [("DH", None), ("SHA-1", None)],
    "diffie-hellman-group-exchange-sha256": [("DH", None), ("SHA-256", None)],
    "ssh-rsa": [("RSA", None), ("SHA-1", None)], "rsa-sha2-256": [("RSA", None), ("SHA-256", None)],
    "rsa-sha2-512": [("RSA", None), ("SHA-512", None)], "ssh-dss": [("DSA", "1024"), ("SHA-1", None)],
    "ssh-ed25519": [("Ed25519", None)], "ssh-ed448": [("Ed448", None)],
    "ecdsa-sha2-nistp256": [("ECDSA", "P-256"), ("SHA-256", None)],
    "ecdsa-sha2-nistp384": [("ECDSA", "P-384"), ("SHA-384", None)],
    "ecdsa-sha2-nistp521": [("ECDSA", "P-521"), ("SHA-512", None)],
    "aes128-cbc": [("AES", "128")], "aes192-cbc": [("AES", "192")], "aes256-cbc": [("AES", "256")],
    "aes128-ctr": [("AES", "128")], "aes192-ctr": [("AES", "192")], "aes256-ctr": [("AES", "256")],
    "aes128-gcm": [("AES", "128")], "aes256-gcm": [("AES", "256")], "3des-cbc": [("3DES", None)],
    "blowfish-cbc": [("Blowfish", None)], "arcfour": [("RC4", None)], "arcfour128": [("RC4", None)],
    "arcfour256": [("RC4", None)], "chacha20-poly1305": [("ChaCha20-Poly1305", None)],
    "hmac-sha1": [("HMAC-SHA1", None)], "hmac-sha1-96": [("HMAC-SHA1", None)], "hmac-md5": [("HMAC-MD5", None)],
    "hmac-md5-96": [("HMAC-MD5", None)], "hmac-sha2-256": [("HMAC-SHA256", None)],
    "hmac-sha2-512": [("HMAC-SHA512", None)], "umac-64": [], "umac-128": [],
}


def ssh(alg):
    """SSH algorithm name -> primitives; certificate, security-key and @vendor suffixes are dropped."""
    base = re.sub(r"(-cert-v01|-etm)?@[\w.]+$", "", alg).removeprefix("sk-")
    return SSH.get(base, [] if alg.startswith(("ext-info", "kex-strict")) else [(alg, None)])
