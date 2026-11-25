"""Concrete fixes: a config block to paste, a cloud command to run, or a one-line code change shown as a diff.

Rules only, no AI: every suggestion here is fixed text. When a change cannot be made safely on one line (ECB to GCM
needs a nonce, RSA to ML-DSA changes the API), the fix is advice, not a diff.
"""
import re

SSHD = """# OpenSSH 9.9+ (mlkem768x25519-sha256); sntrup761x25519 needs 8.5+
KexAlgorithms mlkem768x25519-sha256,sntrup761x25519-sha512@openssh.com,curve25519-sha256
HostKeyAlgorithms ssh-ed25519,rsa-sha2-512
Ciphers chacha20-poly1305@openssh.com,aes256-gcm@openssh.com
MACs hmac-sha2-512-etm@openssh.com,hmac-sha2-256-etm@openssh.com"""
NGINX = """# nginx with OpenSSL 3.5+ (X25519MLKEM768)
ssl_protocols TLSv1.2 TLSv1.3;
ssl_ecdh_curve X25519MLKEM768:X25519:prime256v1;
ssl_ciphers ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;
ssl_prefer_server_ciphers off;"""
APACHE = """# Apache httpd with OpenSSL 3.5+
SSLProtocol -all +TLSv1.2 +TLSv1.3
SSLOpenSSLConfCmd Groups X25519MLKEM768:X25519:prime256v1
SSLCipherSuite ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-RSA-CHACHA20-POLY1305"""
ELB_POLICY = "ELBSecurityPolicy-TLS13-1-2-Res-PQ-2025-09"

CODE = {  # (language, pattern on the line, replacement, note)
    "py": [(r"hashlib\.(md5|sha1)\(", "hashlib.sha256(", "for passwords use hashlib.scrypt or Argon2, not a plain hash"),
           (r"hashes\.(SHA1|MD5)\(\)", "hashes.SHA256()", ""),
           (r"key_size=(512|768|1024|2048)\b", "key_size=3072", "interim only: RSA stays Shor-breakable; plan ML-DSA/ML-KEM"),
           (r"ssl\.TLSVersion\.TLSv1(_1)?\b", "ssl.TLSVersion.TLSv1_2", ""),
           (r"ssl\.PROTOCOL_TLSv1(_1)?\b", "ssl.PROTOCOL_TLS_CLIENT", ""),
           (r"\"md5\"|'md5'", '"sha256"', "")],
    "java": [(r"\"(MD5|SHA-?1|SHA)\"", '"SHA-256"', ""),
             (r"\"SHA1with(RSA|ECDSA)\"", r'"SHA256with\1"', "interim only; ML-DSA from Java 24"),
             (r"\"(SHA\d+withECDSA|Ed25519|EdDSA)\"", '"ML-DSA"', "Java 24+ (JEP 497); the key pair must be ML-DSA too"),
             (r"\"HmacSHA1\"|\"HmacMD5\"", '"HmacSHA256"', ""),
             (r"\"PBKDF2WithHmacSHA1\"", '"PBKDF2WithHmacSHA256"', ""),
             (r"\.initialize\((512|768|1024|2048)\)", ".initialize(3072)", "interim only: plan ML-DSA/ML-KEM"),
             (r"\"TLSv1(\.1)?\"", '"TLSv1.3"', ""),
             (r"new\s+(?:java\.util\.)?Random\(\)", "new java.security.SecureRandom()", "")],
    "go": [(r"\bmd5\.Sum\(", "sha256.Sum256(", "import crypto/sha256"),
           (r"\bsha1\.Sum\(", "sha256.Sum256(", "import crypto/sha256"),
           (r"\bcrypto\.SHA1\b", "crypto.SHA256", "hash with sha256.Sum256 as well"),
           (r"(rsa\.GenerateKey\([^,]+,\s*)(512|1024|2048)\)", r"\g<1>3072)", "interim only: plan ML-DSA/ML-KEM"),
           (r"tls\.VersionTLS1[01]\b", "tls.VersionTLS12", ""),
           (r"\bmath/rand\b", "crypto/rand", "crypto/rand.Read fills a byte slice the same way")],
}
ADVICE = {
    "ECB": "Switch to an authenticated mode: AES-GCM with a fresh 12-byte nonce per message (AESGCM in Python, "
           "\"AES/GCM/NoPadding\" in Java, cipher.NewGCM in Go).",
    "hardcoded key": "Load the key from a KMS or secret store; generate it with a cryptographic generator (32 bytes for AES-256).",
    "non-crypto RNG": "Use a cryptographic generator: secrets.token_bytes (Python), SecureRandom (Java), crypto/rand (Go).",
    "AES": "Use 256-bit keys (32 bytes). AES-128 keeps only 64-bit security against Grover's algorithm.",
    "RSA": "Signatures: ML-DSA-65 (FIPS 204). Encryption or key transport: ML-KEM-768 (FIPS 203), hybrid with X25519 "
           "in protocols. Libraries: Java 24+, Go 1.24+ (crypto/mlkem), OpenSSL 3.5+, pyca/cryptography 47+ (backend permitting), liboqs.",
    "ECDSA": "ML-DSA-65 (FIPS 204); SLH-DSA (FIPS 205) for roots and firmware that must stay valid for decades.",
    "Ed25519": "ML-DSA-65 (FIPS 204); for SSH keys, keep Ed25519 until OpenSSH ships post-quantum host keys.",
    "DSA": "ML-DSA-65 (FIPS 204).",
    "DH": "ML-KEM-768 (FIPS 203), or the hybrid X25519MLKEM768 in TLS.",
    "ECDH": "ML-KEM-768 (FIPS 203), or the hybrid X25519MLKEM768 in TLS.",
    "X25519": "Hybrid X25519MLKEM768: keeps X25519 and adds ML-KEM-768 (FIPS 203).",
    "3DES": "AES-256-GCM.", "DES": "AES-256-GCM.", "RC4": "AES-256-GCM or ChaCha20-Poly1305.",
    "MD5": "SHA-256 or SHA-384; for passwords a slow KDF (Argon2id, scrypt, PBKDF2 with 600k iterations).",
    "SHA-1": "SHA-256 or SHA-384.", "HMAC-SHA1": "HMAC-SHA256.", "HMAC-MD5": "HMAC-SHA256.",
    "TLS 1.0": "Disable TLS 1.0/1.1; allow TLS 1.2 and 1.3 only.", "TLS 1.1": "Disable TLS 1.0/1.1; allow TLS 1.2 and 1.3 only.",
    "plaintext": "Serve it over TLS 1.3 with the hybrid X25519MLKEM768 group, or redirect to HTTPS.",
}


def language(file):
    return {"py": "py", "java": "java", "go": "go"}.get(file.rsplit(".", 1)[-1])


def code_diff(file, line_text):
    """-> (new line, note) when one of the line rules applies, else None."""
    for pattern, repl, note in CODE.get(language(file) or "", []):
        if re.search(pattern, line_text):
            return re.sub(pattern, repl, line_text, count=1), note
    return None


def suggest(f, source=None):
    """One finding -> {"advice": str, "snippet": str|None, "diff": str|None}. `source` is the file text, if known."""
    asset, file, where, ev = f["asset"], f["file"], f.get("where") or "", f.get("evidence") or ""
    out = {"advice": ADVICE.get(asset, f.get("fix") or ""), "snippet": None, "diff": None}
    low = file.lower()
    if language(file) and source and f.get("lines"):
        line = source.splitlines()[f["lines"][0] - 1]
        if change := code_diff(file, line):
            new, note = change
            out["diff"] = f"--- {file}:{f['lines'][0]}\n-{line}\n+{new}"
            out["advice"] = (out["advice"] + (f" Note: {note}." if note else "")).strip()
    elif "sshd_config" in low or "ssh_config" in low or ev.startswith("SSH-"):
        out["snippet"] = SSHD
    elif "nginx" in low or "ssl_ciphers" in ev or "ssl_protocols" in ev:
        out["snippet"] = NGINX
    elif "apache" in low or "httpd" in low or "SSLCipherSuite" in ev or "SSLProtocol" in ev:
        out["snippet"] = APACHE
    elif ":listener/" in where and asset == "plaintext":
        out["advice"] = "Add an HTTPS/TLS listener with " + ELB_POLICY + ", or make this one redirect to HTTPS."
    elif ":listener/" in where:
        out["snippet"] = f"aws elbv2 modify-listener --listener-arn {where} \\\n    --ssl-policy {ELB_POLICY}"
        out["advice"] = f"Switch the listener to {ELB_POLICY}: hybrid ML-KEM groups first, TLS 1.2+ only."
    elif ":kms:" in where:
        if "rotation disabled" in ev:
            out["snippet"] = f"aws kms enable-key-rotation --key-id {where}"
        elif asset in ("RSA", "ECDSA") and "SIGN_VERIFY" in ev:
            out["snippet"] = ("aws kms create-key --key-spec ML_DSA_65 --key-usage SIGN_VERIFY \\\n"
                              "    --description \"replacement for " + where.rsplit("/", 1)[-1] + "\"")
            out["advice"] = "Create an ML-DSA-65 KMS key, sign with both during the switch, then retire this one."
        elif asset == "RSA":
            out["advice"] = ("KMS has no post-quantum asymmetric encryption: move the partner exchange to ML-KEM (or "
                             "hybrid TLS) and keep data under a SYMMETRIC_DEFAULT (AES-256) key.")
    elif ":acm:" in where:
        out["advice"] = ("Re-issue with SHA-256 or stronger; public CAs do not issue ML-DSA certificates yet, so plan the "
                         "switch for when they do and keep certificate lifetimes short meanwhile.")
    elif low.endswith((".pem", ".crt", ".cer", ".der", ".csr")):
        out["snippet"] = ("# internal PKI, OpenSSL 3.5+\nopenssl req -x509 -newkey ml-dsa-65 -days 365 -nodes \\\n"
                          "    -subj \"/CN=example\" -keyout key.pem -out cert.pem")
    elif low.endswith(".pub") or "authorized_keys" in low:
        out["snippet"] = "ssh-keygen -t ed25519 -a 100"
        out["advice"] = "Replace RSA/ECDSA keys with Ed25519 now; post-quantum SSH user keys are not standard yet."
    elif asset == "plaintext" and where:
        out["snippet"] = NGINX
    elif asset in ("TLS 1.0", "TLS 1.1", "X25519", "ECDH", "DH", "RSA") and where:
        out["snippet"] = NGINX
        out["advice"] = ("This server negotiates classical key exchange. Enable X25519MLKEM768 (OpenSSL 3.5+, Go 1.24+, "
                         "Java 24+ with TLS 1.3); the nginx block below is one way.")
    return out
