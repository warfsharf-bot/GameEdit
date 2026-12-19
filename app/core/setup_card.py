"""Portable GameEdit Setup Share Card codec (`GESETUP-...`).

Encodes a player's aim loadout (game, sensitivity, DPI, cm/360, eDPI, mouse, mousepad,
resolution/notes, and optional crosshair) into a compact, URL-safe, versioned share string
for Discord/Telegram/Twitch and PNG card generation.
"""

from __future__ import annotations

import base64
import json
import zlib
from typing import Any

SETUP_PREFIX = "GESETUP-"
MAX_SETUP_CODE_LEN = 4096
MAX_DECOMPRESSED_BYTES = 16 * 1024


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _clean_str(val: Any, max_len: int) -> str:
    return str(val or "").strip()[:max_len]


def _clean_num(val: Any, low: float, high: float, fallback: float, decimals: int = 4) -> float:
    try:
        n = float(val)
    except (TypeError, ValueError):
        return fallback
    return round(max(low, min(high, n)), decimals)


def sanitize_setup_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize setup card fields into a clean canonical dict."""
    if not isinstance(raw, dict):
        raise ValueError("Некорректные данные карточки сетапа.")

    sens = _clean_num(raw.get("sensitivity"), 0.0001, 10000.0, 1.0, 4)
    dpi = int(_clean_num(raw.get("dpi"), 50, 32000, 800, 0))
    cm360 = _clean_num(raw.get("cm_per_360"), 0.5, 500.0, 0.0, 2)
    edpi = _clean_num(raw.get("edpi"), 1.0, 10_000_000.0, round(sens * dpi, 1), 1)
    fov_raw = raw.get("fov")
    fov = _clean_num(fov_raw, 40.0, 170.0, 0.0, 1) if fov_raw not in (None, "", 0) else None

    out: dict[str, Any] = {
        "v": 1,
        "player": _clean_str(raw.get("player"), 32) or "Player",
        "game_id": _clean_str(raw.get("game_id"), 32).lower() or "cs2",
        "game_name": _clean_str(raw.get("game_name"), 48) or "Counter-Strike 2",
        "sensitivity": sens,
        "dpi": dpi,
        "edpi": edpi,
        "cm_per_360": cm360,
        "fov": fov,
        "resolution": _clean_str(raw.get("resolution"), 32),
        "mouse": _clean_str(raw.get("mouse"), 48),
        "mousepad": _clean_str(raw.get("mousepad"), 48),
        "notes": _clean_str(raw.get("notes"), 120),
        "cs2_crosshair": _clean_str(raw.get("cs2_crosshair"), 64),
        "val_crosshair": _clean_str(raw.get("val_crosshair"), 160),
    }

    ch = raw.get("crosshair")
    if isinstance(ch, dict):
        out["crosshair"] = {
            "length": _clean_num(ch.get("length"), 0.0, 20.0, 4.0, 2),
            "thickness": _clean_num(ch.get("thickness"), 0.5, 6.0, 1.0, 2),
            "gap": _clean_num(ch.get("gap"), -6.0, 15.0, -2.0, 2),
            "outline": bool(ch.get("outline", True)),
            "outlineThickness": _clean_num(ch.get("outlineThickness"), 0.5, 4.0, 1.0, 2),
            "dot": bool(ch.get("dot", False)),
            "dotSize": _clean_num(ch.get("dotSize"), 0.0, 6.0, 0.0, 2),
            "tStyle": bool(ch.get("tStyle", False)),
            "alpha": int(_clean_num(ch.get("alpha"), 20, 255, 255, 0)),
            "colorIdx": int(_clean_num(ch.get("colorIdx"), 0, 5, 0, 0)),
            "customColor": _clean_str(ch.get("customColor"), 12),
        }
    return out


def encode_setup_code(payload: dict[str, Any]) -> dict[str, Any]:
    """Encode setup dictionary into a compact `GESETUP-...` share string."""
    clean = sanitize_setup_payload(payload)
    # Strip empty optional keys to keep share codes short
    compact = {k: v for k, v in clean.items() if v not in ("", None)}
    raw_bytes = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(raw_bytes, level=9)
    code = f"{SETUP_PREFIX}{_b64url_encode(compressed)}"
    return {
        "code": code,
        "setup": clean,
    }


def decode_setup_code(raw_code: str) -> dict[str, Any]:
    """Decode a `GESETUP-...` string back into a validated setup dictionary."""
    cleaned = "".join(str(raw_code or "").split())
    if not cleaned.startswith(SETUP_PREFIX):
        raise ValueError("Неверный формат кода сетапа. Код должен начинаться с GESETUP-.")
    if len(cleaned) > MAX_SETUP_CODE_LEN:
        raise ValueError("Код сетапа слишком длинный.")

    body = cleaned.removeprefix(SETUP_PREFIX)
    if not body:
        raise ValueError("Пустой код сетапа.")

    try:
        compressed = _b64url_decode(body)
        decomp_obj = zlib.decompressobj()
        raw_bytes = decomp_obj.decompress(compressed, MAX_DECOMPRESSED_BYTES + 1)
        if len(raw_bytes) > MAX_DECOMPRESSED_BYTES or decomp_obj.unconsumed_tail:
            raise ValueError("Код сетапа превышает допустимый размер.")
        data = json.loads(raw_bytes.decode("utf-8"))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Повреждённый или некорректный код сетапа GESETUP-.") from exc

    if not isinstance(data, dict) or data.get("v") != 1:
        raise ValueError("Неподдерживаемая версия кода сетапа.")

    return {
        "code": cleaned,
        "setup": sanitize_setup_payload(data),
    }
