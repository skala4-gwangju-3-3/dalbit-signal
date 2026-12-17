"""웹 푸시 암호화/VAPID 단위 시험(DB·네트워크 없음).

RFC 8291 시험 값 출처: https://www.rfc-editor.org/rfc/rfc8291.txt (5절, 부록 A)
"""

from __future__ import annotations

import hashlib
import hmac
import struct
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.domain.push.webpush import (
    b64u_decode,
    b64u_encode,
    encrypt_aes128gcm,
    generate_vapid_keys,
    load_vapid_private,
    public_key_matches,
    vapid_authorization,
)

# RFC 8291 부록 A 입력값
PLAINTEXT = b"When I grow up, I want to be a watermelon"
PLAINTEXT_B64U = "V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24"
AS_PUBLIC = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
AUTH_SECRET = "BTBZMqHH6r4Tts7J_aSIgg"  # gitleaks:allow (RFC 8291 부록 A 공개 시험 벡터)
# 부록 A 중간값
ECDH_SECRET = "kyrL1jIIOHEzg3sM2ZWRHDRB62YACZhhSlknJ672kSs"  # gitleaks:allow (RFC 8291 부록 A 공개 시험 벡터)
CEK = "oIhVW04MRdy2XN9CiKLxTg"
NONCE = "4h_95klXJ5E_qnoN"
HEADER = "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
CIPHERTEXT = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"
# 5절 최종 본문(헤더 || 암호문)
BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
    "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)


def _key(raw_b64u: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(b64u_decode(raw_b64u), "big"), ec.SECP256R1())


def _pub(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _h(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def _decrypt(body: bytes, ua_private: ec.EllipticCurvePrivateKey, auth_secret: bytes) -> tuple[bytes, dict[str, bytes]]:
    """받는 쪽(UA) 복호화. 평문과 중간값을 돌려준다."""
    salt, rs, idlen = body[:16], struct.unpack(">I", body[16:20])[0], body[20]
    as_public = body[21 : 21 + idlen]
    ciphertext = body[21 + idlen :]
    assert len(ciphertext) <= rs
    ua_public = _pub(ua_private)
    as_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
    ecdh = ua_private.exchange(ec.ECDH(), as_key)
    ikm = _h(_h(auth_secret, ecdh), b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _h(salt, ikm)
    cek = _h(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _h(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    padded = AESGCM(cek).decrypt(nonce, ciphertext, None)
    body_end = padded.rstrip(b"\x00")
    assert body_end[-1:] == b"\x02"
    return body_end[:-1], {"ecdh": ecdh, "cek": cek, "nonce": nonce}


def test_rfc8291_vector_keys_consistent() -> None:
    assert b64u_decode(PLAINTEXT_B64U) == PLAINTEXT
    assert _pub(_key(AS_PRIVATE)) == b64u_decode(AS_PUBLIC)
    assert _pub(_key(UA_PRIVATE)) == b64u_decode(UA_PUBLIC)
    assert b64u_decode(HEADER) + b64u_decode(CIPHERTEXT) == b64u_decode(BODY)


def test_rfc8291_appendix_a_exact_body() -> None:
    body = encrypt_aes128gcm(
        PLAINTEXT,
        b64u_decode(UA_PUBLIC),
        b64u_decode(AUTH_SECRET),
        as_private=_key(AS_PRIVATE),
        salt=b64u_decode(SALT),
    )
    assert body == b64u_decode(BODY)
    assert b64u_encode(body) == BODY
    assert len(body) == 86 + len(PLAINTEXT) + 1 + 16
    # 받는 쪽에서 풀어 중간값도 대조
    plain, mid = _decrypt(body, _key(UA_PRIVATE), b64u_decode(AUTH_SECRET))
    assert plain == PLAINTEXT
    assert mid["ecdh"] == b64u_decode(ECDH_SECRET)
    assert mid["cek"] == b64u_decode(CEK)
    assert mid["nonce"] == b64u_decode(NONCE)


def test_round_trip_random_key_and_salt() -> None:
    ua_private = ec.generate_private_key(ec.SECP256R1())
    auth = b"\x11" * 16
    msg = '{"title":"달빛","body":"야간 알림"}'.encode()
    a = encrypt_aes128gcm(msg, _pub(ua_private), auth)
    b = encrypt_aes128gcm(msg, _pub(ua_private), auth)
    assert a != b  # 매번 새 salt/임시키
    assert struct.unpack(">I", a[16:20])[0] == 4096 and a[20] == 65
    assert _decrypt(a, ua_private, auth)[0] == msg
    assert _decrypt(b, ua_private, auth)[0] == msg


def test_max_plaintext_fits() -> None:
    ua_private = ec.generate_private_key(ec.SECP256R1())
    body = encrypt_aes128gcm(b"x" * 3993, _pub(ua_private), b"\x00" * 16)
    assert len(body) == 4096
    assert _decrypt(body, ua_private, b"\x00" * 16)[0] == b"x" * 3993


def test_vapid_authorization_header() -> None:
    priv, pub = generate_vapid_keys()
    assert len(b64u_decode(priv)) == 32 and len(b64u_decode(pub)) == 65
    now = int(time.time())
    header = vapid_authorization("https://fcm.googleapis.com/fcm/send/abc", priv, pub, "mailto:ops@example.com", now=now)
    assert header.startswith("vapid t=")
    token_part, k_part = header[len("vapid ") :].split(", ")
    token = token_part.removeprefix("t=")
    assert k_part == f"k={pub}"

    assert jwt.get_unverified_header(token) == {"typ": "JWT", "alg": "ES256"}
    assert len(b64u_decode(token.split(".")[2])) == 64  # r||s 원시 서명
    public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64u_decode(pub))
    claims = jwt.decode(token, public_key, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"] == "mailto:ops@example.com"
    assert now < claims["exp"] <= now + 24 * 3600


def test_vapid_audience_port_and_ttl() -> None:
    priv, pub = generate_vapid_keys()
    h = vapid_authorization("https://push.example.net:8443/a/b?c=1", priv, pub, "mailto:a@b.c", now=1_000_000)
    token = h.split("t=", 1)[1].split(",", 1)[0]
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["aud"] == "https://push.example.net:8443"
    assert claims["exp"] == 1_000_000 + 12 * 3600
    h = vapid_authorization("https://push.example.net:443/x", priv, pub, "mailto:a@b.c", now=1)
    token = h.split("t=", 1)[1].split(",", 1)[0]
    assert jwt.decode(token, options={"verify_signature": False})["aud"] == "https://push.example.net"
    with pytest.raises(ValueError):
        vapid_authorization("https://push.example.net/x", priv, pub, "mailto:a@b.c", ttl_s=24 * 3600 + 1)


def test_public_key_matches() -> None:
    priv, pub = generate_vapid_keys()
    priv2, pub2 = generate_vapid_keys()
    assert public_key_matches(priv, pub)
    assert public_key_matches(priv2, pub2)
    assert not public_key_matches(priv, pub2)
    assert not public_key_matches(priv, "not*base64")
    assert _pub(load_vapid_private(priv)) == b64u_decode(pub)


def test_b64u_helpers() -> None:
    assert b64u_encode(b"\xfb\xff") == "-_8"
    assert b64u_decode("-_8") == b"\xfb\xff"
    assert b64u_decode("-_8=") == b"\xfb\xff"
    for bad in ("a", "ab+c", "ab/c", "a b!"):
        with pytest.raises(ValueError):
            b64u_decode(bad)


def test_bad_inputs_raise() -> None:
    ua_public = b64u_decode(UA_PUBLIC)
    auth = b64u_decode(AUTH_SECRET)
    with pytest.raises(ValueError):
        encrypt_aes128gcm(b"hi", ua_public[:-1], auth)
    with pytest.raises(ValueError):
        encrypt_aes128gcm(b"hi", b"\x02" + ua_public[1:], auth)
    with pytest.raises(ValueError):
        encrypt_aes128gcm(b"hi", ua_public, auth[:15])
    with pytest.raises(ValueError):
        encrypt_aes128gcm(b"hi", ua_public, auth + b"\x00")
    with pytest.raises(ValueError):
        encrypt_aes128gcm(b"x" * 3994, ua_public, auth)
    with pytest.raises(ValueError):
        load_vapid_private(b64u_encode(b"\x01" * 31))
