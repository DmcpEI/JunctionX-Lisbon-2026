"""Cryptography libraries in dependency files, and cryptography compiled into builds (Java classes/JARs, Go and
other native binaries).

Dependency findings have asset "library" and say whether the version can do post-quantum cryptography yet:
the upgrade that unblocks the migration. Build findings are primitives, like code findings, but marked
"in build" because the source is not there to check.
"""
import json
import re
import struct
import tomllib
import zipfile

from code_scan import GO_CALLS, java_algorithm

# name -> (ecosystem, first version with post-quantum algorithms or None if it has none, note)
LIBRARIES = {
    "cryptography": ("python", "47.0", "ML-KEM/ML-DSA APIs from 47 (wheels with OpenSSL may not expose them; AWS-LC/BoringSSL builds do)"),
    "pycryptodome": ("python", None, "no post-quantum algorithms"),
    "pycryptodomex": ("python", None, "no post-quantum algorithms"),
    "pyopenssl": ("python", None, "follows the OpenSSL it links; OpenSSL 3.5+ has ML-KEM/ML-DSA"),
    "paramiko": ("python", None, "classical SSH key exchange only"),
    "pyjwt": ("python", None, "JWT with RSA/ECDSA/EdDSA/HMAC only"),
    "python-jose": ("python", None, "JWT with RSA/ECDSA/HMAC only"),
    "rsa": ("python", None, "pure-Python RSA"),
    "ecdsa": ("python", None, "pure-Python ECDSA"),
    "pynacl": ("python", None, "X25519/Ed25519 only"),
    "liboqs-python": ("python", "0", "post-quantum (Open Quantum Safe)"),
    "oqs": ("python", "0", "post-quantum (Open Quantum Safe)"),
    "golang.org/x/crypto": ("go", None, "classical primitives; Go 1.24+ has crypto/mlkem in the standard library"),
    "github.com/cloudflare/circl": ("go", "0", "post-quantum (ML-KEM, ML-DSA, hybrids)"),
    "org.bouncycastle:bcprov-jdk18on": ("java", "1.79", "ML-KEM, ML-DSA, SLH-DSA from 1.79"),
    "org.bouncycastle:bcprov-jdk15on": ("java", None, "abandoned line (last 1.70): move to bcprov-jdk18on 1.79+"),
    "io.jsonwebtoken:jjwt": ("java", None, "JWT with RSA/ECDSA/EdDSA/HMAC only"),
    "io.jsonwebtoken:jjwt-api": ("java", None, "JWT with RSA/ECDSA/EdDSA/HMAC only"),
    "com.nimbusds:nimbus-jose-jwt": ("java", None, "JOSE with classical algorithms"),
    "node-forge": ("js", None, "classical only, many legacy algorithms"),
    "crypto-js": ("js", None, "classical only; its defaults (MD5-based key derivation) are weak"),
    "jsonwebtoken": ("js", None, "JWT with RSA/ECDSA/HMAC only"),
    "tweetnacl": ("js", None, "X25519/Ed25519 only"),
    "@noble/post-quantum": ("js", "0", "post-quantum (ML-KEM, ML-DSA, SLH-DSA)"),
}
PLATFORMS = {"go": ("1.24", "Go 1.24+: crypto/mlkem and X25519MLKEM768 on by default in crypto/tls"),
             "java": ("24", "Java 24+: ML-KEM and ML-DSA in the JDK (JEP 496, 497)"),
             "node": ("24.7", "Node 24.7+: ML-KEM and ML-DSA in node:crypto and WebCrypto (OpenSSL 3.5)")}


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def library(file, line, name, version, platform=False):
    if platform:
        since, note = PLATFORMS[name]
        eco = name
    else:
        eco, since, note = LIBRARIES[name]
    ready = since is not None and (since == "0" or (version and version_tuple(version) >= version_tuple(since)))
    status = "post-quantum ready" if ready else (f"upgrade to {since}+" if since and since != "0" else "no post-quantum support")
    return {"file": file, "line": line, "asset": "library", "param": f"{name} {version or '(any version)'}".strip(),
            "pq_ready": ready, "evidence": f"{status}: {note}", "ecosystem": eco}


def scan_manifest(file, text, filename):
    out = []
    low = filename.lower()
    if low.startswith("requirements") and low.endswith(".txt"):
        for n, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*([A-Za-z0-9_.\-]+)\s*(?:\[[^\]]*\])?\s*(?:[=~><!]=?\s*([\w.]+))?", line)
            if m and m.group(1).lower() in LIBRARIES:
                out.append(library(file, n, m.group(1).lower(), m.group(2)))
    elif low == "pyproject.toml":
        data = tomllib.loads(text)
        deps = list(data.get("project", {}).get("dependencies", []))
        deps += [f"{k}{'==' + v if isinstance(v, str) else ''}"
                 for k, v in data.get("tool", {}).get("poetry", {}).get("dependencies", {}).items()]
        for d in deps:
            m = re.match(r"\s*([A-Za-z0-9_.\-]+)\s*(?:\[[^\]]*\])?\s*(?:[=~><!^]=?\s*([\w.]+))?", d)
            if m and m.group(1).lower() in LIBRARIES:
                out.append(library(file, None, m.group(1).lower(), m.group(2)))
    elif low == "go.mod":
        for n, line in enumerate(text.splitlines(), 1):
            if m := re.match(r"\s*go\s+(\d+\.\d+)", line):
                out.append(library(file, n, "go", m.group(1), platform=True))
            elif m := re.match(r"\s*(?:require\s+)?([\w./-]+)\s+v([\w.\-]+)", line):
                if m.group(1) in LIBRARIES:
                    out.append(library(file, n, m.group(1), m.group(2)))
    elif low == "pom.xml":
        for m in re.finditer(r"<dependency>.*?<groupId>([^<]+)</groupId>.*?<artifactId>([^<]+)</artifactId>"
                             r"(?:.*?<version>([^<]+)</version>)?.*?</dependency>", text, re.S):
            name = f"{m.group(1).strip()}:{m.group(2).strip()}"
            if name in LIBRARIES:
                out.append(library(file, text.count("\n", 0, m.start()) + 1, name, m.group(3)))
        if m := re.search(r"<(?:maven\.compiler\.release|maven\.compiler\.target|java\.version|release)>(\d+)<", text):
            out.append(library(file, text.count("\n", 0, m.start()) + 1, "java", m.group(1), platform=True))
    elif low in ("build.gradle", "build.gradle.kts"):
        for n, line in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"[\"']([\w.\-]+):([\w.\-]+):([\w.\-]+)[\"']", line):
                name = f"{m.group(1)}:{m.group(2)}"
                if name in LIBRARIES:
                    out.append(library(file, n, name, m.group(3)))
            if m := re.search(r"(?:languageVersion\.set\(JavaLanguageVersion\.of\(|sourceCompatibility\s*=\s*['\"]?)(\d+)", line):
                out.append(library(file, n, "java", m.group(1), platform=True))
    elif low == "package.json":
        data = json.loads(text)
        for section in ("dependencies", "devDependencies"):
            for name, version in data.get(section, {}).items():
                if name in LIBRARIES:
                    out.append(library(file, None, name, re.sub(r"^[\^~>=<\s]+", "", version)))
        if node := data.get("engines", {}).get("node"):
            out.append(library(file, None, "node", re.sub(r"^[\^~>=<\s]+", "", node), platform=True))
    return out


MANIFESTS = {"go.mod", "pom.xml", "build.gradle", "build.gradle.kts", "package.json", "pyproject.toml"}


def is_manifest(name):
    low = name.lower()
    return low in MANIFESTS or (low.startswith("requirements") and low.endswith(".txt"))


# ---------------------------------------------------------------- builds

def class_strings(data):
    """UTF-8 constants of a Java class file (algorithm names, class references)."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        return []
    count = struct.unpack(">H", data[8:10])[0]
    i, n, out = 10, 1, []
    sizes = {3: 4, 4: 4, 5: 8, 6: 8, 7: 2, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
    while n < count and i < len(data):
        tag = data[i]
        if tag == 1:
            length = struct.unpack(">H", data[i + 1:i + 3])[0]
            out.append(data[i + 3:i + 3 + length].decode("utf-8", errors="replace"))
            i += 3 + length
        elif tag in sizes:
            i += 1 + sizes[tag]
            n += 1 if tag in (5, 6) else 0
        else:
            break
        n += 1
    return out


JAVA_API = {"java/security/MessageDigest": "MessageDigest", "javax/crypto/Cipher": "Cipher", "javax/crypto/Mac": "Mac",
            "java/security/Signature": "Signature", "java/security/KeyPairGenerator": "KeyPairGenerator",
            "javax/crypto/KeyGenerator": "KeyGenerator", "javax/crypto/KeyAgreement": "KeyAgreement",
            "javax/crypto/SecretKeyFactory": "SecretKeyFactory", "javax/net/ssl/SSLContext": "SSLContext",
            "javax/crypto/KEM": "KEM", "javax/crypto/spec/SecretKeySpec": "KeyGenerator"}
DIGESTS = {"MD5", "MD2", "SHA", "SHA1", "SHA-1", "SHA-224", "SHA-256", "SHA-384", "SHA-512", "SHA3-256", "SHA3-384", "SHA3-512"}
KEYPAIR = {"RSA", "EC", "DSA", "DH", "DiffieHellman", "Ed25519", "Ed448", "EdDSA", "X25519", "X448", "XDH", "ML-KEM",
           "ML-DSA", "ML-KEM-768", "ML-KEM-1024", "ML-DSA-65", "ML-DSA-87"}


def java_class(file, data, label):
    strings = class_strings(data)
    apis = {JAVA_API[s] for s in strings if s in JAVA_API}
    out = []

    def add(asset, param=None):
        out.append({"file": file, "line": None, "asset": asset, "param": param, "evidence": f"in build: {label}"})

    for s in strings:
        u = s.upper()
        if "/" in s and "Cipher" in apis and re.fullmatch(r"(AES|DES|DESEDE|RSA|BLOWFISH|RC4|CHACHA20)(/\w+/[\w-]+)?", u):
            java_algorithm("Cipher", s, add)
        elif "Signature" in apis and re.fullmatch(r"(MD5|SHA\d*|SHA3-\d+|NONE)WITH(RSA|ECDSA|DSA|RSA/PSS|RSAANDMGF1)", u):
            java_algorithm("Signature", s, add)
        elif u.startswith("HMAC") and apis & {"Mac", "KeyGenerator"}:
            java_algorithm("Mac", s, add)
        elif u.startswith("PBKDF2") and "SecretKeyFactory" in apis:
            java_algorithm("SecretKeyFactory", s, add)
        elif s in DIGESTS and "MessageDigest" in apis:
            java_algorithm("MessageDigest", s, add)
        elif s in KEYPAIR and apis & {"KeyPairGenerator", "KeyAgreement", "Signature", "KEM"}:
            java_algorithm("KeyAgreement" if s == "ECDH" else "KeyPairGenerator", s, add)
        elif s in ("AES", "DESede", "DES", "Blowfish") and "KeyGenerator" in apis:
            add({"DESede": "3DES"}.get(s, s))  # a key algorithm name: the mode is not known from it
        elif re.fullmatch(r"TLSv1(\.1)?|SSLv3", s) and "SSLContext" in apis:
            java_algorithm("SSLContext", s, add)
    return out


def scan_build(file, data):
    if data[:4] == b"\xca\xfe\xba\xbe":
        return java_class(file, data, file)
    if data[:2] == b"PK" and file.lower().endswith((".jar", ".war", ".ear")):
        out = []
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.endswith(".class"):
                    out += java_class(file, z.read(n), n)
        return out
    if data[:4] in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe") or data[:2] == b"MZ":
        return native(file, data)
    return []


def native(file, data):
    """Go binaries keep their function names: crypto/rsa.GenerateKey etc. are only linked in if used."""
    out, seen = [], set()
    for m in re.finditer(rb"(crypto/[a-z0-9/]+|golang\.org/x/crypto/[a-z0-9/]+)\.(\w+)", data):
        path, fn = m.group(1).decode(), m.group(2).decode()
        for p, pattern, asset in GO_CALLS:
            if p == path and re.fullmatch(pattern, fn) and asset not in seen:
                seen.add(asset)
                out.append({"file": file, "line": None, "asset": asset, "param": None,
                            "evidence": f"in build: {path}.{fn} linked in"})
        extra = {"crypto/rsa": "RSA", "crypto/ecdsa": "ECDSA", "crypto/ecdh": "ECDH", "crypto/mlkem": "ML-KEM",
                 "crypto/aes": "AES"}.get(path)
        if extra and extra not in seen and fn[:1].isupper():
            seen.add(extra)
            out.append({"file": file, "line": None, "asset": extra, "param": None,
                        "evidence": f"in build: {path}.{fn} linked in"})
    return out
