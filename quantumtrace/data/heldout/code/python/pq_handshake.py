import hmac
import ssl

import oqs


def client_context() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1
    return ctx


def kem_keypair():
    kem = oqs.KeyEncapsulation("ML-KEM-768")
    return kem, kem.generate_keypair()


def kem_signer():
    return oqs.Signature("ML-DSA-65")


def legacy_mac(key: bytes, message: bytes) -> str:
    return hmac.new(key, message, "md5").hexdigest()
