"""Pure-Python RFC 8032 Ed25519 digital signature implementation (zero third-party deps).

Used for asymmetric offline license verification in GameEdit:
- Private 32-byte seed stays exclusively on the owner's machine (owner_tools/).
- Only the 32-byte public key is embedded inside GameEdit.exe.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

# Curve25519 / Edwards25519 constants (RFC 8032 Section 5.1)
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, -1, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)

_BY = (4 * pow(5, -1, _P)) % _P


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, -1, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BX = _xrecover(_BY)
if _BX % 2 != 0:
    _BX = _P - _BX

# Extended homogeneous coordinates (X, Y, Z, T) where x = X/Z, y = Y/Z, xy = T/Z
_BASE = (_BX, _BY, 1, (_BX * _BY) % _P)
_IDENTITY = (0, 1, 1, 0)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _point_add(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * _D * t1 * t2) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(s: int, pt: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = _IDENTITY
    r = pt
    while s > 0:
        if s & 1:
            q = _point_add(q, r)
        r = _point_add(r, r)
        s >>= 1
    return q


def _point_compress(pt: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = pt
    zinv = pow(z, -1, _P)
    x = (x * zinv) % _P
    y = (y * zinv) % _P
    encoded = y | ((x & 1) << 255)
    return encoded.to_bytes(32, "little")


def _point_decompress(data: bytes) -> tuple[int, int, int, int] | None:
    if len(data) != 32:
        return None
    val = int.from_bytes(data, "little")
    sign = (val >> 255) & 1
    y = val & ((1 << 255) - 1)
    if y >= _P:
        return None
    u = (y * y - 1) % _P
    v = (_D * y * y + 1) % _P
    v3 = pow(v, 3, _P)
    v7 = (v3 * v3 * v) % _P
    x = (u * v3 * pow(u * v7, (_P - 5) // 8, _P)) % _P
    vx2 = (v * x * x) % _P
    if vx2 == (-u) % _P:
        x = (x * _I) % _P
    elif vx2 != u:
        return None
    if x == 0 and sign == 1:
        return None
    if (x & 1) != sign:
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def _clamp_scalar(h_prefix: bytes) -> int:
    b = bytearray(h_prefix[:32])
    b[0] &= 248
    b[31] &= 63
    b[31] |= 64
    return int.from_bytes(b, "little")


def generate_keypair() -> tuple[bytes, bytes]:
    """Generate a random (32-byte private seed, 32-byte public key) Ed25519 keypair."""
    seed = secrets.token_bytes(32)
    return seed, public_key_from_seed(seed)


def public_key_from_seed(seed: bytes) -> bytes:
    """Derive the 32-byte Ed25519 public key from a 32-byte private seed."""
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be exactly 32 bytes.")
    h = _sha512(seed)
    a = _clamp_scalar(h)
    return _point_compress(_point_mul(a, _BASE))


def sign(seed: bytes, message: bytes) -> bytes:
    """Sign message with a 32-byte Ed25519 private seed, returning a 64-byte signature."""
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be exactly 32 bytes.")
    h = _sha512(seed)
    a = _clamp_scalar(h)
    prefix = h[32:]
    pub = _point_compress(_point_mul(a, _BASE))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_point = _point_compress(_point_mul(r, _BASE))
    k = int.from_bytes(_sha512(r_point + pub + message), "little") % _L
    s = (r + k * a) % _L
    return r_point + s.to_bytes(32, "little")


def verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a 64-byte Ed25519 signature against a 32-byte public key."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_pt = _point_decompress(public_key)
    r_pt = _point_decompress(signature[:32])
    if a_pt is None or r_pt is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(_sha512(signature[:32] + public_key + message), "little") % _L
    lhs = _point_mul(s, _BASE)
    rhs = _point_add(r_pt, _point_mul(k, a_pt))
    return hmac.compare_digest(_point_compress(lhs), _point_compress(rhs))
