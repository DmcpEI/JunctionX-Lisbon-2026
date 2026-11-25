"""Findings -> CycloneDX 1.6 CBOM: one cryptographic-asset component per primitive, every place it was seen as an
occurrence, and the quantum assessment (tier, NIST quantum security level, replacement standard) as properties.
"""
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from rules import name

PRIMITIVE = {"RSA": "pke", "DSA": "signature", "ECDSA": "signature", "Ed25519": "signature", "Ed448": "signature",
             "ML-DSA": "signature", "SLH-DSA": "signature", "DH": "key-agree", "ECDH": "key-agree", "X25519": "key-agree",
             "X448": "key-agree", "ML-KEM": "kem", "X25519MLKEM768": "kem", "SecP256r1MLKEM768": "kem",
             "SecP384r1MLKEM1024": "kem", "sntrup761x25519": "kem", "AES": "block-cipher", "3DES": "block-cipher",
             "DES": "block-cipher", "Blowfish": "block-cipher", "RC4": "stream-cipher", "ChaCha20-Poly1305": "ae",
             "PBKDF2": "kdf", "scrypt": "kdf", "bcrypt": "kdf", "Argon2": "kdf"}
OID = {"RSA": "1.2.840.113549.1.1.1", "ECDSA": "1.2.840.10045.2.1", "Ed25519": "1.3.101.112", "X25519": "1.3.101.110",
       "DSA": "1.2.840.10040.4.1", "DH": "1.2.840.113549.1.3.1", "MD5": "1.2.840.113549.2.5", "SHA-1": "1.3.14.3.2.26",
       "SHA-256": "2.16.840.1.101.3.4.2.1", "SHA-384": "2.16.840.1.101.3.4.2.2", "SHA-512": "2.16.840.1.101.3.4.2.3",
       "SHA3-256": "2.16.840.1.101.3.4.2.8", "ML-KEM:512": "2.16.840.1.101.3.4.4.1", "ML-KEM:768": "2.16.840.1.101.3.4.4.2",
       "ML-KEM:1024": "2.16.840.1.101.3.4.4.3", "ML-DSA:44": "2.16.840.1.101.3.4.3.17",
       "ML-DSA:65": "2.16.840.1.101.3.4.3.18", "ML-DSA:87": "2.16.840.1.101.3.4.3.19", "AES:128": "2.16.840.1.101.3.4.1",
       "AES:256": "2.16.840.1.101.3.4.1"}
NIST_LEVEL = {"AES:128": 1, "AES:192": 3, "AES:256": 5, "ChaCha20-Poly1305": 5, "SHA-256": 2, "SHA-384": 4,
              "SHA-512": 5, "SHA3-256": 2, "SHA3-384": 4, "SHA3-512": 5, "HMAC-SHA256": 5, "HMAC-SHA384": 5,
              "HMAC-SHA512": 5, "ML-KEM:512": 1, "ML-KEM:768": 3, "ML-KEM:1024": 5, "ML-DSA:44": 2, "ML-DSA:65": 3,
              "ML-DSA:87": 5, "X25519MLKEM768": 3, "SecP256r1MLKEM768": 3, "SecP384r1MLKEM1024": 5, "sntrup761x25519": 3}
STANDARD = {"ML-KEM": "FIPS 203", "ML-DSA": "FIPS 204", "SLH-DSA": "FIPS 205", "X25519MLKEM768": "FIPS 203 (hybrid)",
            "SecP256r1MLKEM768": "FIPS 203 (hybrid)", "SecP384r1MLKEM1024": "FIPS 203 (hybrid)", "AES": "FIPS 197",
            "SHA-256": "FIPS 180-4", "SHA-384": "FIPS 180-4", "SHA-512": "FIPS 180-4", "SHA3-256": "FIPS 202"}


def primitive(asset):
    if asset in PRIMITIVE:
        return PRIMITIVE[asset]
    if asset.startswith("HMAC"):
        return "mac"
    if asset.startswith(("SHA", "MD5", "BLAKE", "SHAKE")):
        return "hash"
    return "other"


def cbom(findings, target):
    assets = defaultdict(list)
    for f in findings:
        assets[(f["asset"], f.get("param"))].append(f)
    components = []
    for (asset, param), items in sorted(assets.items(), key=lambda kv: str(kv[0])):
        first = items[0]
        k = f"{asset}:{param}" if param else asset
        protocol = asset.startswith(("TLS 1.", "SSL "))
        props = {"assetType": "protocol" if protocol else "algorithm"}
        if protocol:
            props["protocolProperties"] = {"type": "tls", "version": asset.split()[-1]}
        else:
            alg = {"primitive": primitive(asset), "executionEnvironment": "software-plain-ram",
                   "nistQuantumSecurityLevel": 0 if first["tier"] == "critical" else NIST_LEVEL.get(k, NIST_LEVEL.get(asset, 0))}
            if param:
                alg["curve" if param.startswith(("P-", "secp")) else "parameterSetIdentifier"] = param
            props["algorithmProperties"] = alg
            if oid := OID.get(k) or OID.get(asset):
                props["oid"] = oid
        occurrences = []
        for f in items:
            where = f.get("where")
            loc = f["file"] + (f" {where}" if where else "") + (f":{f['lines'][0]}" if f.get("lines") else "")
            occurrences.append({"location": loc, "additionalContext": (f.get("evidence") or "")[:200]
                                + (" (offered, not negotiated)" if f.get("offered") else "")})
        components.append({
            "type": "cryptographic-asset", "bom-ref": f"crypto/{k}", "name": name(asset, param),
            "cryptoProperties": props,
            "evidence": {"occurrences": occurrences},
            "properties": [p for p in [
                {"name": "quantumtrace:tier", "value": first["tier"]},
                {"name": "quantumtrace:classically-broken", "value": str(first["broken"]).lower()},
                {"name": "quantumtrace:replacement", "value": first.get("fix") or ""},
                {"name": "quantumtrace:standard", "value": STANDARD.get(asset, "")},
            ] if p["value"]],
        })
    return {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "serialNumber": f"urn:uuid:{uuid.uuid4()}", "version": 1,
        "metadata": {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "tools": {"components": [{"type": "application", "name": "quantumtrace-rematch"}]},
                     "component": {"type": "application", "name": str(target), "bom-ref": "target"}},
        "components": components,
        "dependencies": [{"ref": "target", "dependsOn": [c["bom-ref"] for c in components]}],
    }
