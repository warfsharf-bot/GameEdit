"""Standalone RFC 8032 Ed25519 signing and GameEdit PRO license key minting.

Self-contained (Python stdlib only) so `telegram_bot/` can be deployed to any Linux/Windows
server without copying the desktop `app/` codebase. Byte-for-byte compatible with
`app/core/ed25519.py` and `app/core/licensing.py`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any

# Embedded 32-byte Ed25519 PUBLIC key that ships inside GameEdit.exe
EXPECTED_PUBLIC_KEY_HEX = "b001f0db0e22d17700ceadc992b713f2b87b8a0a9fa1a8a8af91bc722aaddf83"
LICENSE_PREFIX = "GEPRO-"

VALID_PLANS = frozenset({"pro_monthly", "pro_yearly", "pro_lifetime"})

# --- Pure-Python RFC 8032 Ed25519 ---
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = (4 * pow(5, _P - 2, _P)) % _P
_BX = _xrecover(_BY)
_B_EXT = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)
_ID_EXT = (0, 1, 1, 0)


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


def _point_double(p: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, _ = p
    a = (x1 * x1) % _P
    b = (y1 * y1) % _P
    c = (2 * z1 * z1) % _P
    h = (a + b) % _P
    e = (h - ((x1 + y1) * (x1 + y1))) % _P
    g = (a - b) % _P
    f = (c + g) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _scalar_mul(s: int, p: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = _ID_EXT
    base = p
    n = s
    while n > 0:
        if n & 1:
            q = _point_add(q, base)
        base = _point_double(base)
        n >>= 1
    return q


def _encode_point(p: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = p
    zi = pow(z, _P - 2, _P)
    x_aff = (x * zi) % _P
    y_aff = (y * zi) % _P
    encoded = y_aff | ((x_aff & 1) << 255)
    return encoded.to_bytes(32, "little")


def _clamp_scalar(digest_low: bytes) -> int:
    arr = bytearray(digest_low)
    arr[0] &= 248
    arr[31] &= 127
    arr[31] |= 64
    return int.from_bytes(arr, "little")


def public_key_from_seed(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 private seed must be exactly 32 bytes (64 hex chars).")
    a = _clamp_scalar(_sha512(seed)[:32])
    return _encode_point(_scalar_mul(a, _B_EXT))


def sign_ed25519(seed: bytes, message: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 private seed must be exactly 32 bytes.")
    h = _sha512(seed)
    a = _clamp_scalar(h[:32])
    prefix = h[32:]
    pub = _encode_point(_scalar_mul(a, _B_EXT))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_enc = _encode_point(_scalar_mul(r, _B_EXT))
    k = int.from_bytes(_sha512(r_enc + pub + message), "little") % _L
    s = (r + k * a) % _L
    return r_enc + s.to_bytes(32, "little")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def issue_pro_license_key(
    private_seed: bytes,
    *,
    plan: str,
    email: str,
    days: int | None = None,
    license_id: str | None = None,
    issued_at: int | None = None,
) -> str:
    """Mint a GameEdit PRO Ed25519 license key (`GEPRO-<payload>.<sig>`)."""
    if plan not in VALID_PLANS:
        raise ValueError(f"Unknown PRO plan: {plan}")
    clean_email = email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise ValueError("Email is required to mint a bound GameEdit PRO key.")

    now = int(issued_at if issued_at is not None else time.time())
    exp: int | None = None
    if plan != "pro_lifetime":
        effective_days = days if days is not None else (30 if plan == "pro_monthly" else 365)
        if effective_days <= 0:
            raise ValueError("Validity days must be > 0.")
        exp = now + int(effective_days) * 86400
    elif days is not None and days > 0:
        exp = now + int(days) * 86400

    payload: dict[str, Any] = {
        "v": 1,
        "id": license_id or f"TG-{secrets.token_hex(4).upper()}",
        "plan": plan,
        "email": clean_email,
        "iat": now,
        "exp": exp,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = sign_ed25519(private_seed, payload_bytes)
    return f"{LICENSE_PREFIX}{_b64url_encode(payload_bytes)}.{_b64url_encode(sig)}"
