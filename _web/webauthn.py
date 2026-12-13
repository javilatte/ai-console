"""WebAuthn (passkeys) for the portal: just what is needed, standard library only.

Supported: ES256 (ECDSA P-256 with SHA-256), which is what Touch ID, iCloud Keychain, Android and
security keys use. Attestation is not checked (we ask for `none`): a passkey here proves "this is the
same key as at registration", not which device made it. Verifying a signature needs no secret, so this
code has nothing to leak through timing.

What is checked, every time: the ceremony type, the one-time challenge, the exact origin, the hash of
the relying party id, user presence AND user verification (the Touch ID / PIN step), and for logins the
signature and that the signature counter never goes back.
"""
import base64
import hashlib
import json
import struct

# ----- base64url -----


def b64e(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64d(text):
    if not isinstance(text, str) or len(text) > 8192:
        raise WebAuthnError("campo no válido")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise WebAuthnError("campo no válido")


class WebAuthnError(Exception):
    pass


# ----- CBOR (the subset WebAuthn uses: definite lengths, no tags, no floats) -----

MAX_DEPTH = 8
MAX_ITEMS = 64


def cbor_decode(data, pos=0, depth=0):
    """Returns (value, next position)."""
    if depth > MAX_DEPTH or pos >= len(data):
        raise WebAuthnError("CBOR no válido")
    initial = data[pos]
    major, info = initial >> 5, initial & 0x1F
    pos += 1
    if info < 24:
        arg = info
    elif info in (24, 25, 26, 27):
        size = 1 << (info - 24)
        if pos + size > len(data):
            raise WebAuthnError("CBOR cortado")
        arg = int.from_bytes(data[pos : pos + size], "big")
        pos += size
    else:
        raise WebAuthnError("CBOR no admitido")  # indefinite lengths
    if major == 0:
        return arg, pos
    if major == 1:
        return -1 - arg, pos
    if major in (2, 3):
        if arg > len(data) - pos:
            raise WebAuthnError("CBOR cortado")
        raw = data[pos : pos + arg]
        pos += arg
        if major == 3:
            try:
                return raw.decode("utf-8"), pos
            except UnicodeDecodeError:
                raise WebAuthnError("CBOR no válido")
        return bytes(raw), pos
    if major == 4:
        if arg > MAX_ITEMS:
            raise WebAuthnError("CBOR demasiado grande")
        out = []
        for _ in range(arg):
            item, pos = cbor_decode(data, pos, depth + 1)
            out.append(item)
        return out, pos
    if major == 5:
        if arg > MAX_ITEMS:
            raise WebAuthnError("CBOR demasiado grande")
        out = {}
        for _ in range(arg):
            key, pos = cbor_decode(data, pos, depth + 1)
            value, pos = cbor_decode(data, pos, depth + 1)
            if not isinstance(key, (int, str)) or key in out:
                raise WebAuthnError("CBOR no válido")
            out[key] = value
        return out, pos
    if major == 7 and info in (20, 21, 22):
        return {20: False, 21: True, 22: None}[info], pos
    raise WebAuthnError("CBOR no admitido")


# ----- ECDSA P-256 verification -----

P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def on_curve(point):
    if point is None:
        return False
    x, y = point
    return 0 <= x < P and 0 <= y < P and (y * y - (x * x * x - 3 * x + B)) % P == 0


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    (x1, y1), (x2, y2) = a, b
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        slope = (3 * x1 * x1 - 3) * pow(2 * y1, -1, P) % P
    else:
        slope = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (slope * slope - x1 - x2) % P
    return x3, (slope * (x1 - x3) - y1) % P


def _mul(k, point):
    result = None
    while k:
        if k & 1:
            result = _add(result, point)
        point = _add(point, point)
        k >>= 1
    return result


def ecdsa_verify(public, message, der_signature):
    """public = (x, y) integers. True only for a valid signature of `message` (SHA-256)."""
    try:
        r, s = _der_pair(der_signature)
    except WebAuthnError:
        return False
    if not on_curve(public) or not (1 <= r < N and 1 <= s < N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, N)
    point = _add(_mul(z * w % N, G), _mul(r * w % N, public))
    return point is not None and point[0] % N == r


def _der_pair(sig):
    """Strict DER: SEQUENCE { INTEGER r, INTEGER s } and nothing else."""
    if len(sig) < 8 or len(sig) > 80 or sig[0] != 0x30 or sig[1] != len(sig) - 2:
        raise WebAuthnError("firma no válida")
    out, pos = [], 2
    for _ in range(2):
        if pos + 2 > len(sig) or sig[pos] != 0x02:
            raise WebAuthnError("firma no válida")
        n = sig[pos + 1]
        raw = sig[pos + 2 : pos + 2 + n]
        if n == 0 or len(raw) != n or raw[0] & 0x80 or (n > 1 and raw[0] == 0 and not raw[1] & 0x80):
            raise WebAuthnError("firma no válida")
        out.append(int.from_bytes(raw, "big"))
        pos += 2 + n
    if pos != len(sig):
        raise WebAuthnError("firma no válida")
    return out[0], out[1]


# ----- ceremonies -----

FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40


def _client_data(raw, kind, challenge, origin):
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise WebAuthnError("clientData no válido")
    if not isinstance(data, dict):
        raise WebAuthnError("clientData no válido")
    if data.get("type") != kind:
        raise WebAuthnError("tipo de operación incorrecto")
    if b64d(data.get("challenge", "")) != challenge:
        raise WebAuthnError("el desafío no coincide")
    if data.get("origin") != origin:
        raise WebAuthnError("origen no permitido")
    if data.get("crossOrigin"):
        raise WebAuthnError("origen no permitido")


def _auth_data(raw, rp_id, need_credential):
    if len(raw) < 37:
        raise WebAuthnError("authenticatorData no válido")
    if raw[:32] != hashlib.sha256(rp_id.encode()).digest():
        raise WebAuthnError("el dominio no coincide")
    flags = raw[32]
    if not flags & FLAG_UP:
        raise WebAuthnError("falta la presencia del usuario")
    if not flags & FLAG_UV:
        raise WebAuthnError("falta la verificación del usuario (huella, cara o PIN)")
    count = struct.unpack(">I", raw[33:37])[0]
    if need_credential != bool(flags & FLAG_AT):
        raise WebAuthnError("authenticatorData no válido")
    return flags, count


def verify_registration(client_data_json, attestation_object, challenge, origin, rp_id):
    """Returns {"id": b64url credential id, "x": hex, "y": hex, "count": int}."""
    _client_data(client_data_json, "webauthn.create", challenge, origin)
    attestation, end = cbor_decode(attestation_object)
    if end != len(attestation_object) or not isinstance(attestation, dict) or not isinstance(attestation.get("authData"), (bytes, bytearray)):
        raise WebAuthnError("attestationObject no válido")
    auth = bytes(attestation["authData"])
    _, count = _auth_data(auth, rp_id, True)
    if len(auth) < 55:
        raise WebAuthnError("authenticatorData no válido")
    cred_len = struct.unpack(">H", auth[53:55])[0]
    if not 16 <= cred_len <= 1023 or len(auth) < 55 + cred_len:
        raise WebAuthnError("identificador de credencial no válido")
    cred_id = auth[55 : 55 + cred_len]
    key, _ = cbor_decode(auth, 55 + cred_len)
    if not isinstance(key, dict) or key.get(1) != 2 or key.get(3) != -7 or key.get(-1) != 1:
        raise WebAuthnError("solo se admiten claves ES256 (P-256)")
    x, y = key.get(-2), key.get(-3)
    if not (isinstance(x, bytes) and isinstance(y, bytes) and len(x) == 32 and len(y) == 32):
        raise WebAuthnError("clave pública no válida")
    point = (int.from_bytes(x, "big"), int.from_bytes(y, "big"))
    if not on_curve(point):
        raise WebAuthnError("la clave pública no está en la curva")
    return {"id": b64e(cred_id), "x": x.hex(), "y": y.hex(), "count": count}


def verify_assertion(client_data_json, authenticator_data, signature, challenge, origin, rp_id, key, stored_count):
    """`key` = {"x": hex, "y": hex}. Returns the new signature counter."""
    _client_data(client_data_json, "webauthn.get", challenge, origin)
    _, count = _auth_data(authenticator_data, rp_id, False)
    signed = authenticator_data + hashlib.sha256(client_data_json).digest()
    public = (int(key["x"], 16), int(key["y"], 16))
    if not ecdsa_verify(public, signed, signature):
        raise WebAuthnError("firma no válida")
    if (count or stored_count) and count <= stored_count:
        raise WebAuthnError("el contador de la passkey retrocedió: puede estar clonada")
    return count
