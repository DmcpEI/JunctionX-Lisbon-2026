"""Cryptography in AWS exports (JSON as the AWS APIs return it): KMS keys, ACM certificates and load balancer
listeners. Works on any JSON that holds these objects, wherever they sit in the document.
"""
import json
from pathlib import Path

from rules import GROUP_NAMES, GROUPS, suite

POLICIES = json.loads((Path(__file__).with_name("aws_elb_policies.json")).read_text())
PROTOCOLS = {"TLS 1.0": "TLS 1.0", "TLS 1.1": "TLS 1.1", "SSL 3.0": "SSL 3.0"}


def key_spec(spec, usage=""):
    kind, _, rest = spec.partition("_")
    if spec == "SYMMETRIC_DEFAULT":
        return "AES", "256"  # AES-256-GCM
    if kind == "RSA":
        return "RSA", rest
    if kind in ("ECC", "EC"):
        curve = {"NIST_P256": "P-256", "NIST_P384": "P-384", "NIST_P521": "P-521", "SECG_P256K1": "secp256k1",
                 "prime256v1": "P-256", "secp384r1": "P-384", "secp521r1": "P-521"}.get(rest, rest)
        return ("ECDH" if usage == "KEY_AGREEMENT" else "ECDSA"), curve
    if kind == "HMAC":
        return f"HMAC-SHA{rest}", None
    if kind == "ML":
        return "ML-DSA", rest.split("_")[-1]
    return spec, None


def algorithm_hash(name):
    """RSASSA_PKCS1_V1_5_SHA_256, ECDSA_SHA_384, RSAES_OAEP_SHA_1, ML_DSA_SHAKE_256, SHA256WITHRSA -> hash."""
    u = name.upper().replace("_", "")
    for token, h in (("SHAKE256", "SHAKE256"), ("SHA512", "SHA-512"), ("SHA384", "SHA-384"), ("SHA256", "SHA-256"),
                     ("SHA224", "SHA-224"), ("SHA1", "SHA-1"), ("MD5", "MD5")):
        if token in u:
            return h
    return None


def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


def scan_cloud(file, data):
    out = []

    def add(where, asset, param=None, evidence=""):
        out.append({"file": file, "where": where, "asset": asset, "param": param, "evidence": evidence})

    for obj in walk(data):
        if "KeySpec" in obj:  # KMS key
            where = obj.get("KeyArn") or obj.get("KeyId")
            label = obj.get("AliasName") or obj.get("KeyId", "")
            note = ", ".join(x for x in (obj.get("KeyUsage", ""), obj.get("KeyState", ""),
                                         "rotation disabled" if obj.get("KeyRotationStatus") == "DISABLED" else "") if x)
            asset, param = key_spec(obj["KeySpec"], obj.get("KeyUsage", ""))
            add(where, asset, param, f"KMS {label}: {obj['KeySpec']} ({note})")
            for alg in obj.get("SigningAlgorithms", []) + obj.get("EncryptionAlgorithms", []):
                if h := algorithm_hash(alg):
                    add(where, h, None, f"KMS {label}: {alg}")
        elif "KeyAlgorithm" in obj and "CertificateArn" in obj:  # ACM certificate
            where = obj["CertificateArn"]
            label = f"ACM {obj.get('DomainName', '')}"
            note = f"expires {obj['NotAfter'][:10]}" if obj.get("NotAfter") else ""
            asset, param = key_spec(obj["KeyAlgorithm"])
            add(where, asset, param, f"{label}: {obj['KeyAlgorithm']} {note}".strip())
            if h := algorithm_hash(obj.get("SignatureAlgorithm", "")):
                add(where, h, None, f"{label}: {obj['SignatureAlgorithm']}")
        elif "ListenerArn" in obj or ("Protocol" in obj and "Port" in obj and "SslPolicy" in obj):  # listener
            where = obj.get("ListenerArn") or f"{obj.get('Protocol')}:{obj.get('Port')}"
            policy = obj.get("SslPolicy")
            label = f"{obj.get('Protocol')} :{obj.get('Port')}"
            if not policy:
                redirect = any(a.get("Type") == "redirect" for a in obj.get("DefaultActions", []))
                add(where, "plaintext", None, f"{label} without TLS" + (" (redirects to HTTPS)" if redirect else ""))
                continue
            p = POLICIES.get(policy)
            if not p:
                add(where, f"unknown policy {policy}", None, label)
                continue
            for proto in p["protocols"]:
                if proto in PROTOCOLS:
                    add(where, PROTOCOLS[proto], None, f"{label} {policy}")
            seen = set()
            for c in p["ciphers"]:
                for asset, param in suite(c):
                    if (asset, param) not in seen:
                        seen.add((asset, param))
                        add(where, asset, param, f"{label} {policy}: {c}")
            for g in p["groups"]:
                if g.lower() in GROUP_NAMES:
                    add(where, *GROUPS[GROUP_NAMES[g.lower()]], f"{label} {policy}: group {g}")
    return out
