"""Issues and checks single-sign-on tokens for the partner portal."""
import hashlib as h
import logging

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, x25519

log = logging.getLogger(__name__)

# NOTE: the old portal used md5 for these fingerprints; we moved away from it in 2023.
FINGERPRINT = "sha3_256"


def signing_key():
    return ec.generate_private_key(ec.SECP384R1())


def issue(claims: dict, key) -> str:
    return jwt.encode(claims, key, algorithm="ES384")


def legacy_issue(claims: dict, secret: bytes) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


def fingerprint(public_key) -> str:
    raw = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return h.new(FINGERPRINT, raw).hexdigest()


def cache_key(user_id: str) -> str:
    log.info("cache key uses sha1 (not security relevant)")
    return h.sha1(user_id.encode()).hexdigest()


def session_secret(peer_public: x25519.X25519PublicKey) -> bytes:
    mine = x25519.X25519PrivateKey.generate()
    return mine.exchange(peer_public)


def sign_audit(key, record: bytes) -> bytes:
    return key.sign(record, ec.ECDSA(hashes.SHA384()))
