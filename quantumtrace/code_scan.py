"""Cryptography in source code: Python (parsed with ast), Java and Go (comments stripped, constants resolved).

Only calls and constants count; algorithm names in comments, docstrings or log messages do not.
"""
import ast
import re

from rules import suite

HASHES = {"md5": "MD5", "sha1": "SHA-1", "sha": "SHA-1", "sha224": "SHA-224", "sha256": "SHA-256", "sha384": "SHA-384",
          "sha512": "SHA-512", "sha3_256": "SHA3-256", "sha3_384": "SHA3-384", "sha3_512": "SHA3-512",
          "shake_256": "SHAKE256", "shake256": "SHAKE256", "sha3256": "SHA3-256", "sha3384": "SHA3-384",
          "sha3512": "SHA3-512", "blake2b": "BLAKE2b", "blake2s": "BLAKE2s"}
CURVES = {"secp256r1": "P-256", "prime256v1": "P-256", "p256": "P-256", "secp384r1": "P-384", "p384": "P-384",
          "secp521r1": "P-521", "p521": "P-521", "secp256k1": "secp256k1"}
PQC = [(r"ML-?KEM-?(512|768|1024)|KYBER(512|768|1024)", "ML-KEM"), (r"ML-?DSA-?(44|65|87)", "ML-DSA"),
       (r"DILITHIUM([235])", "ML-DSA"), (r"SLH-?DSA|SPHINCS", "SLH-DSA"), (r"FALCON|FN-?DSA", "FN-DSA")]
SECRET_WORDS = re.compile(r"token|key|salt|nonce|secret|passw|otp|iv\b|session", re.I)


def hash_name(text):
    """'SHA-384', 'sha384', 'SHA3_256', 'SHA3-256' -> canonical name, or None."""
    return HASHES.get(text.lower().replace("-", "").replace(" ", ""))


def pqc(text):
    t = text.upper()
    for pattern, asset in PQC:
        if m := re.search(pattern, t):
            param = next((g for g in m.groups() if g), None)
            if asset == "ML-DSA" and m.group(0).startswith("DILITHIUM"):
                param = {"2": "44", "3": "65", "5": "87"}[param]
            return asset, param
    return None


def key_bits_from_constants(consts):
    """Symmetric key size stated by the file's constants: KEY_LEN = 32, KEY_BITS = 256, EXPORT_KEY = b'16 chars'."""
    sizes = set()
    for name, value in consts.items():
        if not re.search(r"key", name, re.I) or re.search(r"pub|priv|rsa|ec_|spec", name, re.I):
            continue
        if isinstance(value, int):
            if re.search(r"bit", name, re.I) and value in (128, 192, 256):
                sizes.add(value)
            elif re.search(r"len|size|bytes", name, re.I) and value in (16, 24, 32):
                sizes.add(value * 8)
        elif isinstance(value, (str, bytes)) and len(value) in (16, 24, 32):
            sizes.add(len(value) * 8)
    return str(sizes.pop()) if len(sizes) == 1 else None


class Findings(list):
    def __init__(self, file):
        super().__init__()
        self.file = file

    def add(self, asset, param=None, line=None, evidence=""):
        self.append({"file": self.file, "line": line, "asset": asset, "param": param, "evidence": evidence.strip()[:160]})


# ---------------------------------------------------------------- Python

class PythonScan(ast.NodeVisitor):
    def __init__(self, source, out):
        self.lines, self.out = source.splitlines(), out
        self.aliases, self.consts, self.defaults = {}, {}, {}
        self.ec = {"curves": set(), "ecdsa": False, "ecdh": False, "lines": []}
        self.function = ""

    def qual(self, node):
        if isinstance(node, ast.Name):
            return self.aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{self.qual(node.value)}.{node.attr}"
        if isinstance(node, ast.Call):
            return self.qual(node.func)
        return ""

    def value(self, node):
        """Literal value of a node, following module constants and parameter defaults."""
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in self.defaults:
                return self.value(self.defaults[node.id])
            return self.consts.get(node.id)
        return None

    def add(self, node, asset, param=None):
        self.out.add(asset, param, node.lineno, self.lines[node.lineno - 1])

    def visit_Import(self, node):
        for a in node.names:
            self.aliases[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]

    def visit_ImportFrom(self, node):
        for a in node.names:
            self.aliases[a.asname or a.name] = f"{node.module}.{a.name}"

    def visit_Assign(self, node):
        if isinstance(node.value, ast.Constant) and node.col_offset == 0:
            for t in node.targets:
                if isinstance(t, ast.Name):
                    self.consts[t.id] = node.value.value
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        outer, self.function = (self.defaults, self.function), node.name
        args = node.args.args[len(node.args.args) - len(node.args.defaults):]
        self.defaults = dict(self.defaults) | {a.arg: d for a, d in zip(args, node.args.defaults)}
        self.generic_visit(node)
        self.defaults, self.function = outer

    def visit_Attribute(self, node):
        q = self.qual(node)
        if m := re.search(r"(?:PROTOCOL_|TLSVersion\.)(TLSv1|TLSv1_1|SSLv3|SSLv2)$", q):
            if q.startswith("ssl."):
                self.add(node, {"TLSv1": "TLS 1.0", "TLSv1_1": "TLS 1.1", "SSLv3": "SSL 3.0", "SSLv2": "SSL 2.0"}[m.group(1)])
        elif m := re.search(r"asymmetric\.ec\.(SECP\w+|BrainpoolP\w+)$", q):
            self.ec["curves"].add(CURVES.get(m.group(1).lower(), m.group(1)))
        elif q.endswith(".MODE_ECB") and q.startswith(("Crypto", "Cryptodome")):
            self.add(node, "ECB")
        self.generic_visit(node)

    def visit_Call(self, node):
        q, args = self.qual(node.func), node.args
        kw = {k.arg: k.value for k in node.keywords}
        arg = lambda i, name=None: kw.get(name) if name in kw else (args[i] if len(args) > i else None)  # noqa: E731
        if m := re.fullmatch(r"hashlib\.(\w+)", q):
            fn = m.group(1)
            if fn == "new" and isinstance(self.value(arg(0, "name")), str):
                self.add(node, hash_name(self.value(arg(0, "name"))) or self.value(arg(0, "name")))
            elif fn == "pbkdf2_hmac":
                self.add(node, "PBKDF2")
                if isinstance(self.value(arg(0)), str):
                    self.add(node, hash_name(self.value(arg(0))))
            elif fn == "scrypt":
                self.add(node, "scrypt")
            elif hash_name(fn):
                self.add(node, hash_name(fn))
        elif q in ("hmac.new", "hmac.digest"):
            mod = arg(2, "digestmod" if q == "hmac.new" else "digest")
            h = hash_name(self.value(mod)) if isinstance(self.value(mod), str) else hash_name(self.qual(mod).split(".")[-1])
            self.add(node, f"HMAC-{h.replace('-', '')}" if h else "HMAC")
        elif m := re.search(r"primitives\.hashes\.(\w+)$", q):
            self.add(node, hash_name(m.group(1)) or m.group(1))
        elif m := re.search(r"asymmetric\.(rsa|dsa)\.generate_private_key$", q):
            size = self.value(arg(1, "key_size")) if m.group(1) == "rsa" else self.value(arg(0, "key_size"))
            self.add(node, m.group(1).upper(), str(size) if size else None)
        elif re.search(r"asymmetric\.ec\.(generate_private_key|derive_private_key)$", q):
            self.ec["lines"].append(node)
            if c := arg(0, "curve"):
                self.ec["curves"].add(CURVES.get(self.qual(c).split(".")[-1].lower(), self.qual(c).split(".")[-1]))
        elif re.search(r"asymmetric\.ec\.ECDSA$", q):
            self.ec["ecdsa"] = True
        elif re.search(r"asymmetric\.ec\.ECDH$", q):
            self.ec["ecdh"] = True
        elif m := re.search(r"asymmetric\.(mlkem|mldsa)\.(MLKEM|MLDSA)(\d+)", q):  # cryptography 47+
            self.add(node, "ML-KEM" if m.group(1) == "mlkem" else "ML-DSA", m.group(3))
        elif m := re.search(r"asymmetric\.(ed25519|ed448|x25519|x448)\.", q):
            self.add(node, {"ed25519": "Ed25519", "ed448": "Ed448", "x25519": "X25519", "x448": "X448"}[m.group(1)])
        elif m := re.search(r"ciphers\.algorithms\.(AES|AES128|AES256|TripleDES|ARC4|ChaCha20|Blowfish|Camellia|SM4)$", q):
            self.symmetric(node, {"TripleDES": "3DES", "ARC4": "RC4", "ChaCha20": "ChaCha20-Poly1305"}.get(m.group(1), m.group(1)), arg(0, "key"))
        elif re.search(r"ciphers\.modes\.ECB$", q):
            self.add(node, "ECB")
        elif m := re.search(r"ciphers\.aead\.(AESGCM|AESCCM|AESOCB3|AESSIV|AESGCMSIV|ChaCha20Poly1305)(\.generate_key)?$", q):
            if m.group(2):
                bits = self.value(arg(0, "bit_length"))
                self.add(node, "AES", str(bits) if bits else None)
            else:
                self.symmetric(node, "ChaCha20-Poly1305" if m.group(1).startswith("ChaCha") else "AES", arg(0, "key"))
        elif m := re.search(r"kdf\.(pbkdf2|scrypt|argon2|hkdf|concatkdf|x963kdf)\.", q):
            self.add(node, {"pbkdf2": "PBKDF2", "scrypt": "scrypt", "argon2": "Argon2"}.get(m.group(1), m.group(1).upper()))
        elif m := re.fullmatch(r"Crypto(?:dome)?\.(Cipher|Hash|PublicKey|Signature)\.(\w+)\.(new|generate)", q):
            kind, alg = m.group(1), m.group(2)
            if kind == "Cipher":
                name = {"DES3": "3DES", "ARC4": "RC4", "ChaCha20_Poly1305": "ChaCha20-Poly1305"}.get(alg, alg)
                if alg.startswith("PKCS1"):
                    name = "RSA"
                self.symmetric(node, name, arg(0, "key")) if name != "RSA" else self.add(node, name)
            elif kind == "Hash":
                self.add(node, hash_name(alg) or ("HMAC" if alg == "HMAC" else alg))
            elif kind == "PublicKey":
                size = self.value(arg(0, "bits"))
                curve = self.value(kw.get("curve")) if "curve" in kw else None
                self.add(node, {"RSA": "RSA", "DSA": "DSA", "ECC": "ECDSA"}.get(alg, alg),
                         str(size) if alg != "ECC" and size else CURVES.get(str(curve).lower().replace("-", ""), curve))
        elif re.fullmatch(r"jwt\.(encode|decode)", q):
            algs = self.value(kw.get("algorithm")) if "algorithm" in kw else None
            if "algorithms" in kw and isinstance(kw["algorithms"], (ast.List, ast.Tuple)):
                algs = [self.value(e) for e in kw["algorithms"].elts]
            for a in ([algs] if isinstance(algs, str) else algs or []):
                self.jwt(node, a)
        elif q.startswith("bcrypt.") and q.split(".")[-1] in ("hashpw", "gensalt", "kdf"):
            self.add(node, "bcrypt")
        elif q.startswith(("argon2.", "passlib.hash.argon2")):
            self.add(node, "Argon2")
        elif re.fullmatch(r"oqs\.(KeyEncapsulation|Signature)", q) and isinstance(self.value(arg(0)), str):
            found = pqc(self.value(arg(0)))
            self.add(node, *(found or (self.value(arg(0)),)))
        elif q.endswith(".set_ciphers") and isinstance(self.value(arg(0)), str):
            for c in re.split(r"[:,\s]+", self.value(arg(0))):
                for asset, param in suite(c) if c and not c.startswith(("!", "-", "@", "HIGH", "DEFAULT")) else []:
                    self.add(node, asset, param)
        elif re.fullmatch(r"random\.(random|randint|randrange|getrandbits|choice|choices|randbytes|sample)", q):
            if SECRET_WORDS.search(self.function):
                self.add(node, "non-crypto RNG")
        self.generic_visit(node)

    def symmetric(self, node, asset, key):
        literal = self.value(key) if key is not None else None
        param = None
        if asset == "AES":
            if isinstance(literal, (bytes, str)) and len(literal) in (16, 24, 32):
                param = str(len(literal) * 8)
            else:
                param = key_bits_from_constants(self.consts)
        self.add(node, asset, param)
        if isinstance(literal, (bytes, str)):
            self.add(node, "hardcoded key")

    def jwt(self, node, alg):
        m = re.fullmatch(r"(HS|RS|PS|ES)(256|384|512)|EdDSA", alg or "")
        if not m:
            return
        if alg == "EdDSA":
            return self.add(node, "Ed25519")
        h = f"SHA-{m.group(2)}"
        if m.group(1) == "HS":
            return self.add(node, f"HMAC-SHA{m.group(2)}")
        if m.group(1) == "ES":
            self.add(node, "ECDSA", {"256": "P-256", "384": "P-384", "512": "P-521"}[m.group(2)])
        else:
            self.add(node, "RSA")
        self.add(node, h)

    def finish(self):
        if self.ec["lines"] or self.ec["ecdsa"] or self.ec["ecdh"]:
            curve = self.ec["curves"].pop() if len(self.ec["curves"]) == 1 else None
            node = (self.ec["lines"] or [None])[0]
            line = node.lineno if node else None
            text = self.lines[line - 1] if line else "elliptic-curve key"
            roles = (["ECDSA"] if self.ec["ecdsa"] else []) + (["ECDH"] if self.ec["ecdh"] else [])
            for role in roles or ["ECDSA"]:  # a bare EC key is most often a signing key
                self.out.add(role, curve, line, text)


def scan_python(file, source):
    out = Findings(file)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return out
    scan = PythonScan(source, out)
    for node in tree.body:  # module constants first, so calls above their definition still resolve
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    scan.consts[t.id] = node.value.value
    scan.visit(tree)
    scan.finish()
    return out


# ---------------------------------------------------------------- Java and Go (shared helpers)

def strip_comments(source):
    """Blanks // and /* */ comments (keeping line numbers and string literals)."""
    out, i, n = [], 0, len(source)
    while i < n:
        c = source[i]
        if c in "\"`'":
            j = i + 1
            while j < n and source[j] != c:
                j += 2 if source[j] == "\\" and c != "`" else 1
            out.append(source[i:j + 1])
            i = j + 1
        elif source.startswith("//", i):
            j = source.find("\n", i)
            i = n if j < 0 else j
        elif source.startswith("/*", i):
            j = source.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", source[i:j]))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def constants(text):
    """NAME = 32 / NAME = "x" / byte[] NAME = "x".getBytes(...) / name = []byte("x") / const name = 32."""
    consts = {}
    for m in re.finditer(r"\b(\w+)\s*(?::=|=)\s*(?:\[\]byte\()?\s*(\"(?:[^\"\\]|\\.)*\"|\d[\d_]*\b)(?!\s*[+\-*/])", text):
        name, value = m.group(1), m.group(2)
        consts.setdefault(name, value[1:-1] if value.startswith('"') else int(value.replace("_", "")))
    return consts


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def enclosing_function(text, pos):
    names = re.findall(r"(?:func\s+(?:\([^)]*\)\s*)?|\b(?:public|private|protected|static)[\w<>\[\],\s]*\s)(\w+)\s*\(", text[:pos])
    return names[-1] if names else ""


# ---------------------------------------------------------------- Java

JAVA_NAMES = {"RSA": "RSA", "DSA": "DSA", "DH": "DH", "DIFFIEHELLMAN": "DH", "ECDH": "ECDH", "X25519": "X25519",
              "X448": "X448", "XDH": "X25519", "ED25519": "Ed25519", "ED448": "Ed448", "EDDSA": "Ed25519",
              "AES": "AES", "DES": "DES", "DESEDE": "3DES", "TRIPLEDES": "3DES", "RC4": "RC4", "ARCFOUR": "RC4",
              "BLOWFISH": "Blowfish", "CHACHA20-POLY1305": "ChaCha20-Poly1305", "CHACHA20": "ChaCha20-Poly1305",
              "RSASSA-PSS": "RSA"}
PROTOCOLS = {"TLSV1": "TLS 1.0", "TLSV1.1": "TLS 1.1", "SSLV3": "SSL 3.0", "SSL": "SSL 3.0", "SSLV2": "SSL 2.0"}


def java_algorithm(kind, name, add):
    """One getInstance("...") argument -> primitives."""
    u = name.upper()
    if kind == "SSLContext":
        return add(PROTOCOLS[u]) if u in PROTOCOLS else None
    if found := pqc(u):
        return add(*found)
    if kind in ("MessageDigest",):
        return add(hash_name(u) or name)
    if kind == "Mac" or (kind == "KeyGenerator" and u.startswith("HMAC")):
        h = hash_name(u.removeprefix("HMAC"))
        return add(f"HMAC-{h.replace('-', '')}" if h else name)
    if kind == "SecretKeyFactory" and u.startswith("PBKDF2WITHHMAC"):
        add("PBKDF2")
        h = hash_name(u.removeprefix("PBKDF2WITHHMAC"))
        return add(f"HMAC-{h.replace('-', '')}") if h else None
    if kind == "Signature" and "WITH" in u:
        h, alg = u.split("WITH", 1)
        add(hash_name(h) or h)
        return add({"RSA": "RSA", "ECDSA": "ECDSA", "DSA": "DSA", "RSA/PSS": "RSA", "RSAANDMGF1": "RSA"}.get(alg, alg))
    if kind == "Cipher":
        alg, _, rest = u.partition("/")
        mode, _, padding = rest.partition("/")
        asset = JAVA_NAMES.get(alg, alg)
        add(asset)
        if asset in ("AES", "DES", "3DES", "Blowfish") and mode in ("ECB", ""):
            add("ECB")  # Java's default mode for a bare "AES" is ECB
        if m := re.search(r"OAEPWITH(SHA-?\d+|MD5)", padding):
            add(hash_name(m.group(1)) or m.group(1))
        return None
    if u == "EC":
        return add("EC")
    return add(JAVA_NAMES.get(u, name))


def scan_java(file, source):
    out = Findings(file)
    text = strip_comments(source)
    consts = constants(text)
    lines = source.splitlines()
    found = []  # (asset, param, pos)

    def resolve(token):
        token = token.strip()
        return token[1:-1] if token.startswith('"') else consts.get(token)

    for m in re.finditer(r"\b(MessageDigest|Cipher|Mac|Signature|KeyPairGenerator|KeyGenerator|KeyAgreement|"
                         r"SecretKeyFactory|KEM|SSLContext|KeyFactory)\.getInstance\(\s*(\"[^\"]*\"|\w+)", text):
        value = resolve(m.group(2))
        if isinstance(value, str):
            java_algorithm(m.group(1), value, lambda a, p=None, pos=m.start(): found.append((a, p, pos)))
            if m.group(1) == "KeyGenerator" and value.upper() == "AES":
                init = re.search(r"\.init\(\s*(\d+|\w+)", text[m.end():m.end() + 300])
                bits = resolve(init.group(1)) if init and not init.group(1).isdigit() else (int(init.group(1)) if init else None)
                if bits in (128, 192, 256):
                    found[-1] = ("AES", str(bits), m.start())
    for m in re.finditer(r"new\s+SecretKeySpec\(\s*(\w+)\s*,\s*(\"[^\"]*\"|\w+)", text):
        alg, key = resolve(m.group(2)), consts.get(m.group(1))
        if isinstance(alg, str) and alg.upper() in ("AES", "DESEDE", "DES", "BLOWFISH", "RC4"):
            if isinstance(key, str):
                found.append(("hardcoded key", None, m.start()))
                if alg.upper() == "AES" and len(key) in (16, 24, 32):
                    found.append(("AES", str(len(key) * 8), m.start()))
    for m in re.finditer(r"\.initialize\(\s*(\d+|\w+)\s*[,)]", text):  # KeyPairGenerator size
        bits = int(m.group(1)) if m.group(1).isdigit() else consts.get(m.group(1))
        before = [f for f in found if f[2] < m.start() and f[0] in ("RSA", "DSA", "DH")]
        if isinstance(bits, int) and before:
            a, _, pos = before[-1]
            found.append((a, str(bits), pos))
    curves = {CURVES.get(c.lower().replace("-", ""), c) for c in re.findall(r"ECGenParameterSpec\(\s*\"([^\"]+)\"", text)}
    for m in re.finditer(r"NamedParameterSpec\.(ML_KEM_\d+|ML_DSA_\d+|X25519|X448|ED25519|ED448)", text):
        p = pqc(m.group(1).replace("_", "-"))
        found.append(p + (m.start(),) if p else (JAVA_NAMES.get(m.group(1), m.group(1)), None, m.start()))
    for m in re.finditer(r"new\s+(?:java\.util\.)?Random\s*\(|\bMath\.random\s*\(", text):
        if SECRET_WORDS.search(enclosing_function(text, m.start())):
            found.append(("non-crypto RNG", None, m.start()))

    curve = curves.pop() if len(curves) == 1 else None
    has_ec_role = any(a in ("ECDSA", "ECDH") for a, _, _ in found)
    for asset, param, pos in found:
        if asset == "EC":
            if has_ec_role:
                continue
            asset = "ECDSA"
        if asset in ("ECDSA", "ECDH") and not param:
            param = curve
        if asset == "AES" and not param:
            param = key_bits_from_constants(consts)
        line = line_of(text, pos)
        out.add(asset, param, line, lines[line - 1])
    return out


# ---------------------------------------------------------------- Go

GO_CALLS = [  # (package path, function regex, primitive)
    ("crypto/md5", r"Sum|New", "MD5"), ("crypto/sha1", r"Sum|New", "SHA-1"),
    ("crypto/sha256", r"Sum256|New", "SHA-256"), ("crypto/sha256", r"Sum224|New224", "SHA-224"),
    ("crypto/sha512", r"Sum512|New", "SHA-512"), ("crypto/sha512", r"Sum384|New384", "SHA-384"),
    ("crypto/sha3", r"Sum256|New256", "SHA3-256"), ("crypto/sha3", r"Sum384|New384", "SHA3-384"),
    ("crypto/sha3", r"Sum512|New512", "SHA3-512"), ("crypto/sha3", r"(Sum)?SHAKE256|NewSHAKE256", "SHAKE256"),
    ("golang.org/x/crypto/sha3", r"Sum256|New256", "SHA3-256"),
    ("crypto/des", r"NewTripleDESCipher", "3DES"), ("crypto/des", r"NewCipher", "DES"), ("crypto/rc4", r"NewCipher", "RC4"),
    ("crypto/ed25519", r"\w+", "Ed25519"), ("crypto/dsa", r"\w+", "DSA"),
    ("golang.org/x/crypto/chacha20poly1305", r"New\w*", "ChaCha20-Poly1305"),
    ("golang.org/x/crypto/pbkdf2", r"Key", "PBKDF2"), ("crypto/pbkdf2", r"Key", "PBKDF2"),
    ("golang.org/x/crypto/bcrypt", r"\w+", "bcrypt"), ("golang.org/x/crypto/argon2", r"\w+", "Argon2"),
    ("golang.org/x/crypto/scrypt", r"Key", "scrypt"), ("golang.org/x/crypto/curve25519", r"\w+", "X25519"),
    ("golang.org/x/crypto/blowfish", r"NewCipher", "Blowfish"),
]
GO_HASH = {"crypto/md5": "MD5", "crypto/sha1": "SHA-1", "crypto/sha256": "SHA-256", "crypto/sha512": "SHA-512",
           "crypto/sha3": "SHA3-256"}
GO_TLS = {"VersionTLS10": "TLS 1.0", "VersionTLS11": "TLS 1.1", "VersionSSL30": "SSL 3.0", "X25519MLKEM768": "X25519MLKEM768",
          "SecP256r1MLKEM768": "SecP256r1MLKEM768", "SecP384r1MLKEM1024": "SecP384r1MLKEM1024", "X25519": "X25519",
          "CurveP256": "ECDH:P-256", "CurveP384": "ECDH:P-384", "CurveP521": "ECDH:P-521"}


def scan_go(file, source):
    out = Findings(file)
    text = strip_comments(source)
    lines = source.splitlines()
    consts = constants(text)
    imports = {}
    for block in re.findall(r"\bimport\s*\(([^)]*)\)", text) + re.findall(r"\bimport\s+((?:\w+\s+)?\"[^\"]+\")", text):
        for alias, path in re.findall(r"(?:(\w+)\s+)?\"([^\"]+)\"", block):
            imports[alias or path.split("/")[-1]] = path
    pkg = {v: k for k, v in imports.items()}

    def add(asset, pos, param=None):
        if ":" in asset:
            asset, param = asset.split(":")
        line = line_of(text, pos)
        out.add(asset, param, line, lines[line - 1])

    def calls(path, fn):
        if path in pkg:
            yield from re.finditer(rf"\b{pkg[path]}\.({fn})\b(\s*\()?", text)

    for path, fn, asset in GO_CALLS:
        for m in calls(path, fn):
            if m.group(2) or asset in ("Ed25519",):
                add(asset, m.start())
    for m in calls("crypto/hmac", "New"):
        arg = re.match(r"\s*\(\s*(\w+)\.(New\w*)", text[m.end() - 1:] if m.group(2) else "")
        if arg and arg.group(1) in imports:
            h = {"New384": "SHA-384", "New224": "SHA-224", "New512": "SHA-512"}.get(arg.group(2), GO_HASH.get(imports[arg.group(1)]))
            add(f"HMAC-{h.replace('-', '')}" if h else "HMAC", m.start())
    for m in calls("crypto", r"SHA1|SHA224|SHA256|SHA384|SHA512|MD5|SHA3_256"):
        add(hash_name(m.group(1)), m.start())
    for m in calls("crypto/rsa", r"GenerateKey|GenerateMultiPrimeKey|SignPKCS1v15|SignPSS|EncryptOAEP|EncryptPKCS1v15|"
                                 r"DecryptOAEP|VerifyPKCS1v15|VerifyPSS|DecryptPKCS1v15"):
        bits = None
        if m.group(1) == "GenerateKey":
            a = re.match(r"\s*\([^,]+,\s*(\w+)", text[m.end() - 1:])
            bits = a and (int(a.group(1)) if a.group(1).isdigit() else consts.get(a.group(1)))
        add("RSA", m.start(), str(bits) if isinstance(bits, int) else None)
    for m in calls("crypto/ecdsa", r"\w+"):
        curve = re.match(r"\s*\(\s*\w+\.(P224|P256|P384|P521)\(", text[m.end() - 1:])
        add("ECDSA", m.start(), "P-" + curve.group(1)[1:] if curve else None)
    for m in calls("crypto/ecdh", r"X25519|P256|P384|P521"):
        add("X25519" if m.group(1) == "X25519" else f"ECDH:P-{m.group(1)[1:]}", m.start())
    for m in calls("crypto/mlkem", r"GenerateKey(768|1024)|NewDecapsulationKey(768|1024)|NewEncapsulationKey(768|1024)"):
        add("ML-KEM", m.start(), re.search(r"\d+$", m.group(1)).group(0))
    for m in calls("crypto/tls", "|".join(GO_TLS) + r"|TLS_\w+"):
        if m.group(1).startswith("TLS_"):
            for asset, param in suite(m.group(1)):
                add(asset, m.start(), param)
        else:
            add(GO_TLS[m.group(1)], m.start())
    aes_calls = list(calls("crypto/aes", "NewCipher"))
    for m in aes_calls:
        arg = re.match(r"\s*\(\s*(\w+)", text[m.end() - 1:])
        key = consts.get(arg.group(1)) if arg else None
        param = str(len(key) * 8) if isinstance(key, str) and len(key) in (16, 24, 32) else key_bits_from_constants(consts)
        add("AES", m.start(), param)
        if isinstance(key, str):
            add("hardcoded key", m.start())
    if aes_calls and "crypto/cipher" not in pkg and re.search(r"\.Encrypt\(|\.Decrypt\(", text):
        add("ECB", aes_calls[0].start())  # blocks encrypted one by one with no mode
    if "math/rand" in pkg:
        for m in re.finditer(rf"\b{pkg['math/rand']}\.(Read|Int\w*|Uint\w*)\(", text):
            if SECRET_WORDS.search(enclosing_function(text, m.start())):
                add("non-crypto RNG", m.start())
    return out


SCANNERS = {".py": scan_python, ".java": scan_java, ".go": scan_go}
