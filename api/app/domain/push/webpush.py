"""웹 푸시 암호화(RFC 8291 + RFC 8188 aes128gcm)와 VAPID 인증 헤더(RFC 8292).

외부 라이브러리 없이 cryptography 기본 기능과 표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import struct
import time
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_B64U_RE = re.compile(r"[A-Za-z0-9_-]*")
_HEADER_LEN = 86  # salt(16) + rs(4) + idlen(1) + keyid(65)
_TAG_LEN = 16
_MAX_PLAINTEXT = 3993  # 4096 - 헤더 86 - 구분자 1 - 태그 16
_MAX_VAPID_TTL = 24 * 3600
_DEFAULT_PORTS = {"https": 443, "http": 80}


def b64u_encode(b: bytes) -> str:
    """base64url 인코딩(패딩 없음)."""
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def b64u_decode(s: str) -> bytes:
    """base64url 디코딩. 패딩이 없어도 받고, 잘못된 값이면 ValueError."""
    if not isinstance(s, str):
        raise ValueError("base64url 문자열이 아님")
    body = s.strip().rstrip("=")
    if not _B64U_RE.fullmatch(body) or len(body) % 4 == 1:
        raise ValueError("잘못된 base64url 값")
    return base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))


def _hmac_sha256(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def _public_bytes(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def encrypt_aes128gcm(
    plaintext: bytes,
    ua_public: bytes,
    auth_secret: bytes,
    *,
    as_private: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
    record_size: int = 4096,
) -> bytes:
    """푸시 메시지 본문을 한 레코드 aes128gcm 으로 암호화한다. 결과 = 헤더 || 암호문."""
    if len(ua_public) != 65 or ua_public[0] != 0x04:
        raise ValueError("ua_public 은 65바이트 비압축 P-256 공개키여야 함")
    if len(auth_secret) != 16:
        raise ValueError("auth_secret 은 16바이트여야 함")
    if salt is None:
        salt = os.urandom(16)
    if len(salt) != 16:
        raise ValueError("salt 는 16바이트여야 함")
    if not 18 <= record_size < 2**32:
        raise ValueError("record_size 범위 오류")
    if len(plaintext) > _MAX_PLAINTEXT or len(plaintext) + 1 + _TAG_LEN > record_size:
        raise ValueError("평문이 한 레코드에 들어가지 않음")

    if as_private is None:
        as_private = ec.generate_private_key(ec.SECP256R1())
    # 곡선 위의 점인지도 여기서 검사됨(아니면 ValueError)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    as_public = _public_bytes(as_private.public_key())
    ecdh_secret = as_private.exchange(ec.ECDH(), ua_key)

    # RFC 8291 3.3/3.4: 인증 비밀과 ECDH 비밀을 섞어 IKM 생성
    prk_key = _hmac_sha256(auth_secret, ecdh_secret)
    key_info = b"WebPush: info\x00" + ua_public + as_public
    ikm = _hmac_sha256(prk_key, key_info + b"\x01")

    # RFC 8188: CEK 와 NONCE 유도
    prk = _hmac_sha256(salt, ikm)
    cek = _hmac_sha256(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac_sha256(prk, b"Content-Encoding: nonce\x00\x01")[:12]

    # 마지막(유일한) 레코드라서 구분자는 0x02
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack(">I", record_size) + bytes([len(as_public)]) + as_public
    return header + ciphertext


def load_vapid_private(private_b64u: str) -> ec.EllipticCurvePrivateKey:
    """32바이트 원시 비밀값(base64url)으로 P-256 비밀키를 만든다."""
    raw = b64u_decode(private_b64u)
    if len(raw) != 32:
        raise ValueError("VAPID 비밀키는 32바이트여야 함")
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def _audience(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    scheme = parts.scheme.lower()
    host = parts.hostname
    if scheme not in _DEFAULT_PORTS or not host:
        raise ValueError("endpoint 는 http(s) 절대 URL 이어야 함")
    if ":" in host:  # IPv6
        host = f"[{host}]"
    port = parts.port
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def vapid_authorization(
    endpoint: str,
    private_b64u: str,
    public_b64u: str,
    subject: str,
    *,
    now: int | None = None,
    ttl_s: int = 12 * 3600,
) -> str:
    """RFC 8292 Authorization 헤더 값 `vapid t=<JWT>, k=<공개키>` 를 만든다."""
    if not 0 < ttl_s <= _MAX_VAPID_TTL:
        raise ValueError("ttl_s 는 0 초과 24시간 이하여야 함")
    if now is None:
        now = int(time.time())
    key = load_vapid_private(private_b64u)
    claims = {"aud": _audience(endpoint), "exp": int(now) + ttl_s, "sub": subject}
    # pyjwt 의 ES256 서명은 JOSE 형식(r||s 64바이트)
    token = jwt.encode(claims, key, algorithm="ES256", headers={"typ": "JWT", "alg": "ES256"})
    return f"vapid t={token}, k={public_b64u}"


def public_key_matches(private_b64u: str, public_b64u: str) -> bool:
    """공개키가 비밀키의 비압축 점과 같은지 확인한다."""
    try:
        key = load_vapid_private(private_b64u)
        return hmac.compare_digest(_public_bytes(key.public_key()), b64u_decode(public_b64u))
    except ValueError:
        return False


def generate_vapid_keys() -> tuple[str, str]:
    """테스트용 VAPID 키 쌍(비밀 32바이트, 공개 65바이트, 둘 다 base64url)."""
    key = ec.generate_private_key(ec.SECP256R1())
    private_raw = key.private_numbers().private_value.to_bytes(32, "big")
    return b64u_encode(private_raw), b64u_encode(_public_bytes(key.public_key()))
