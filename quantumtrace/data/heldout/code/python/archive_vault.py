import os

import bcrypt
from Crypto.Cipher import DES3
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import dsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305

ARCHIVE_KEY_BYTES = 24


def new_archive_key() -> bytes:
    return os.urandom(ARCHIVE_KEY_BYTES)


def seal(key: bytes, blob: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, blob, None)


def seal_stream(key: bytes, blob: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + ChaCha20Poly1305(key).encrypt(nonce, blob, None)


def read_2009_archive(key: bytes, iv: bytes, blob: bytes) -> bytes:
    return DES3.new(key, DES3.MODE_CBC, iv).decrypt(blob)


def operator_password(password: bytes) -> bytes:
    return bcrypt.hashpw(password, bcrypt.gensalt(rounds=12))


def notary_key():
    return dsa.generate_private_key(key_size=2048)


def notarise(key, digest_input: bytes) -> bytes:
    return key.sign(digest_input, hashes.SHA256())
