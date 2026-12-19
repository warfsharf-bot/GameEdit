"""Bidirectional CS2 (`CSGO-xxxxx-...`) and VALORANT (`0;P;...`) crosshair share-code codecs.

Implements Valve's official 57-character Base57 18-byte CS:GO/CS2 crosshair share code
protocol (verified against real CS2 client codes) plus VALORANT profile code encoder/decoder
and CS2 console command parser (`cl_crosshair*`).
"""

from __future__ import annotations

import re
from typing import Any

# Valve's official 57-character alphabet (omits I, l, g, 0, 1)
CS2_ALPHABET = "ABCDEFGHJKLMNOPQRSTUVWXYZabcdefhijkmnopqrstuvwxyz23456789"
_CS2_CHAR_TO_IDX = {ch: idx for idx, ch in enumerate(CS2_ALPHABET)}
_CS2_CODE_RE = re.compile(r"CSGO-[A-Za-z0-9]{5}(?:-[A-Za-z0-9]{5}){4}")

# Matches ui/js/modules/crosshair.js CROSSHAIR_SWATCHES
GAMEEDIT_SWATCHES: tuple[dict[str, Any], ...] = (
    {"idx": 0, "name": "Зелёный", "hex": "#22ff55", "r": 34, "g": 255, "b": 85, "val_idx": 1},
    {"idx": 1, "name": "Циан", "hex": "#00f0ff", "r": 0, "g": 240, "b": 255, "val_idx": 5},
    {"idx": 2, "name": "Белый", "hex": "#ffffff", "r": 255, "g": 255, "b": 255, "val_idx": 0},
    {"idx": 3, "name": "Жёлтый", "hex": "#ffe600", "r": 255, "g": 230, "b": 0, "val_idx": 2},
    {"idx": 4, "name": "Розовый", "hex": "#ff33aa", "r": 255, "g": 51, "b": 170, "val_idx": 6},
    {"idx": 5, "name": "Красный", "hex": "#ff3333", "r": 255, "g": 51, "b": 51, "val_idx": 7},
)

# Valve preset cl_crosshaircolor 0..4 RGB approximations
_CS2_PRESET_RGB: dict[int, tuple[int, int, int]] = {
    0: (255, 51, 51),    # Red
    1: (34, 255, 85),    # Green
    2: (255, 230, 0),    # Yellow
    3: (50, 120, 255),   # Blue
    4: (0, 240, 255),    # Cyan
}

# VALORANT preset c;0..7 RGB values
_VAL_PRESET_RGB: dict[int, tuple[int, int, int]] = {
    0: (255, 255, 255),  # White
    1: (34, 255, 85),    # Green
    2: (220, 255, 0),    # Yellow Green
    3: (255, 230, 0),    # Green Yellow / Yellow
    4: (255, 255, 0),    # Yellow
    5: (0, 240, 255),    # Cyan
    6: (255, 51, 170),   # Pink
    7: (255, 51, 51),    # Red
}


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, float(val)))


def _hex_to_rgb(hex_str: str) -> tuple[int, int, int] | None:
    clean = str(hex_str or "").strip().lstrip("#")
    if len(clean) == 8:
        clean = clean[:6]
    if len(clean) == 6 and all(c in "0123456789abcdefABCDEF" for c in clean):
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    return None


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{int(_clamp(r, 0, 255)):02x}{int(_clamp(g, 0, 255)):02x}{int(_clamp(b, 0, 255)):02x}"


def _resolve_settings_rgb(settings: dict[str, Any]) -> tuple[int, int, int, int]:
    """Return (r, g, b, val_idx) for GameEdit crosshair settings."""
    custom = str(settings.get("customColor") or "").strip()
    parsed = _hex_to_rgb(custom)
    if parsed is not None:
        return parsed[0], parsed[1], parsed[2], 8
    idx = int(_clamp(int(settings.get("colorIdx", 0) or 0), 0, len(GAMEEDIT_SWATCHES) - 1))
    sw = GAMEEDIT_SWATCHES[idx]
    return int(sw["r"]), int(sw["g"]), int(sw["b"]), int(sw["val_idx"])


def _rgb_to_gameedit_color(r: int, g: int, b: int) -> tuple[int, str]:
    """Map an arbitrary RGB color to a matching GameEdit swatch or customColor hex."""
    for sw in GAMEEDIT_SWATCHES:
        dist = abs(r - sw["r"]) + abs(g - sw["g"]) + abs(b - sw["b"])
        if dist <= 36:
            return int(sw["idx"]), ""
    return 0, _rgb_to_hex(r, g, b)


def _signed_byte(val: int) -> int:
    return val - 256 if val >= 128 else val


def _to_signed_byte(val: int) -> int:
    clamped = max(-128, min(127, int(val)))
    return clamped & 0xFF


# ---------------------------------------------------------------------------
# CS2 Share Code (`CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx`)
# ---------------------------------------------------------------------------


def encode_cs2_code(settings: dict[str, Any]) -> str:
    """Encode GameEdit crosshair settings into an official Valve CS2 share code."""
    length = _clamp(float(settings.get("length", 4.0)), 0.0, 20.0)
    thickness = _clamp(float(settings.get("thickness", 1.0)), 0.0, 6.0)
    gap = _clamp(float(settings.get("gap", -2.0)), -12.0, 12.0)
    draw_outline = bool(settings.get("outline", True))
    outline_thickness = _clamp(float(settings.get("outlineThickness", 1.0)), 0.0, 3.0)
    dot = bool(settings.get("dot", False))
    t_style = bool(settings.get("tStyle", False))
    alpha = int(_clamp(int(settings.get("alpha", 255)), 0, 255))
    r, g, b, _ = _resolve_settings_rgb(settings)

    # Always use cl_crosshaircolor 5 (custom RGB) so exact colors survive in CS2
    color_mode = 5
    style = 4  # Classic Static
    use_alpha = True
    inner_split_alpha = 10  # 1.0
    outer_split_alpha = 5   # 0.5
    split_size_ratio = 3    # 0.3
    split_distance = 7
    fixed_gap = 30          # 3.0

    size_raw = max(0, min(8191, int(round(length * 10))))

    buf = bytearray(18)
    buf[1] = 0x01
    buf[2] = _to_signed_byte(int(round(gap * 10)))
    buf[3] = int(_clamp(round(outline_thickness * 2), 0, 6))
    buf[4] = int(_clamp(r, 0, 255))
    buf[5] = int(_clamp(g, 0, 255))
    buf[6] = int(_clamp(b, 0, 255))
    buf[7] = alpha
    buf[8] = split_distance
    buf[9] = _to_signed_byte(fixed_gap)
    buf[10] = (color_mode & 0x07) | ((1 if draw_outline else 0) << 3) | ((inner_split_alpha & 0x0F) << 4)
    buf[11] = (outer_split_alpha & 0x0F) | ((split_size_ratio & 0x0F) << 4)
    buf[12] = int(_clamp(round(thickness * 10), 0, 63))
    buf[13] = (
        ((style & 0x07) << 1)
        | ((1 if dot else 0) << 4)
        | ((1 if use_alpha else 0) << 6)
        | ((1 if t_style else 0) << 7)
    )
    buf[14] = size_raw & 0xFF
    buf[15] = (size_raw >> 8) & 0x1F
    buf[16] = 0
    buf[17] = 0
    buf[0] = sum(buf[1:18]) & 0xFF

    num = int.from_bytes(buf, "big")
    chars: list[str] = []
    for _ in range(25):
        num, rem = divmod(num, 57)
        chars.append(CS2_ALPHABET[rem])
    payload = "".join(chars)
    groups = [payload[i : i + 5] for i in range(0, 25, 5)]
    return "CSGO-" + "-".join(groups)


def decode_cs2_code(code: str) -> dict[str, Any]:
    """Decode an official Valve CS2 share code into GameEdit crosshair settings."""
    raw = str(code or "").strip()
    match = _CS2_CODE_RE.search(raw)
    if not match:
        raise ValueError("Неверный формат кода CS2. Ожидается формат CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx.")

    token = match.group(0)
    clean = token.removeprefix("CSGO-").replace("-", "")
    if len(clean) != 25:
        raise ValueError("Код прицела CS2 должен содержать 25 символов после CSGO-.")

    num = 0
    for ch in reversed(clean):
        idx = _CS2_CHAR_TO_IDX.get(ch)
        if idx is None:
            raise ValueError(f"Недопустимый символ '{ch}' в коде прицела CS2.")
        num = num * 57 + idx

    try:
        buf = num.to_bytes(18, "big")
    except OverflowError as exc:
        raise ValueError("Повреждённый код прицела CS2 (переполнение буфера).") from exc

    expected_chk = sum(buf[1:18]) & 0xFF
    if buf[0] != expected_chk:
        raise ValueError("Контрольная сумма кода CS2 не совпадает — проверьте точность ввода.")

    gap = round(_signed_byte(buf[2]) / 10.0, 2)
    outline_thickness = round(buf[3] / 2.0, 2)
    r, g, b, alpha = int(buf[4]), int(buf[5]), int(buf[6]), int(buf[7])

    color_mode = buf[10] & 0x07
    draw_outline = bool((buf[10] >> 3) & 0x01)
    thickness = round(buf[12] / 10.0, 2)
    style = (buf[13] >> 1) & 0x07
    center_dot = bool((buf[13] >> 4) & 0x01)
    use_alpha = bool((buf[13] >> 6) & 0x01)
    t_style = bool((buf[13] >> 7) & 0x01)
    size_raw = buf[14] | ((buf[15] & 0x1F) << 8)
    length = round(size_raw / 10.0, 2)

    if color_mode in _CS2_PRESET_RGB:
        r, g, b = _CS2_PRESET_RGB[color_mode]
    if not use_alpha:
        alpha = 255

    color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)

    settings = {
        "length": round(_clamp(length, 0.0, 20.0), 2),
        "thickness": round(_clamp(max(0.5, thickness), 0.5, 6.0), 2),
        "gap": round(_clamp(gap, -6.0, 15.0), 2),
        "outline": draw_outline,
        "outlineThickness": round(_clamp(max(0.5, outline_thickness), 0.5, 4.0), 2),
        "outlineColor": "#000000",
        "dot": center_dot,
        "dotSize": round(_clamp(max(1.0, thickness), 0.5, 6.0), 2) if center_dot else 0.0,
        "tStyle": t_style,
        "rotation": 0.0,
        "ring": False,
        "alpha": int(_clamp(alpha, 20, 255)),
        "colorIdx": color_idx,
        "customColor": custom_color,
    }

    return {
        "source": "cs2_code",
        "code": token,
        "settings": settings,
        "raw": {
            "style": style,
            "color_mode": color_mode,
            "r": r,
            "g": g,
            "b": b,
            "alpha": alpha,
            "use_alpha": use_alpha,
            "length": length,
            "thickness": thickness,
            "gap": gap,
            "outline": draw_outline,
            "outline_thickness": outline_thickness,
            "dot": center_dot,
            "t_style": t_style,
        },
    }


# ---------------------------------------------------------------------------
# VALORANT Share Code (`0;P;...` / `0;s;1;P;...`)
# ---------------------------------------------------------------------------


def encode_valorant_code(settings: dict[str, Any]) -> str:
    """Encode GameEdit crosshair settings into a VALORANT profile import string."""
    r, g, b, val_idx = _resolve_settings_rgb(settings)
    opacity = round(_clamp(float(settings.get("alpha", 255)) / 255.0, 0.05, 1.0), 2)
    val_len = int(_clamp(round(float(settings.get("length", 4.0)) * 1.4), 0, 20))
    val_thick = int(_clamp(round(float(settings.get("thickness", 1.0)) * 2.0), 1, 10))
    val_offset = int(_clamp(round(float(settings.get("gap", -2.0)) + 4.0), 0, 20))
    outline = bool(settings.get("outline", True))
    outline_t = int(_clamp(round(float(settings.get("outlineThickness", 1.0))), 1, 6))
    dot = bool(settings.get("dot", False))
    dot_z = int(_clamp(round(float(settings.get("dotSize", 2.0) or 2.0)), 1, 6))

    parts = ["0", "P"]
    if val_idx == 8:
        hex_no_hash = _rgb_to_hex(r, g, b).lstrip("#").upper()
        parts.extend(["c", "8", "u", f"{hex_no_hash}FF", "b", "1"])
    else:
        parts.extend(["c", str(val_idx)])

    if outline:
        parts.extend(["h", "1", "o", "1", "t", str(outline_t)])
    else:
        parts.extend(["h", "0"])

    if dot:
        parts.extend(["d", "1", "z", str(dot_z), "a", f"{opacity:.2f}".rstrip("0").rstrip(".")])

    if val_len <= 0:
        parts.extend(["0b", "0"])
    else:
        parts.extend(
            [
                "0t", str(val_thick),
                "0l", str(val_len),
                "0o", str(val_offset),
                "0a", f"{opacity:.2f}".rstrip("0").rstrip("."),
                "0f", "0",
            ]
        )
    parts.extend(["1b", "0"])
    return ";".join(parts)


def decode_valorant_code(code: str) -> dict[str, Any]:
    """Decode a VALORANT crosshair profile code (`0;P;...` or `0;s;1;P;...`) into GameEdit settings."""
    cleaned = "".join(str(code or "").split())
    if not cleaned.startswith("0;"):
        raise ValueError("Код прицела VALORANT должен начинаться с «0;» (например, 0;P;c;5;h;0;0l;4;0o;2;0a;1;0f;0;1b;0).")

    tokens = [t for t in cleaned.split(";") if t != ""]
    if len(tokens) < 3:
        raise ValueError("Слишком короткий код прицела VALORANT.")

    # Locate primary profile section ("P"); stop if secondary ADS/Sniper section ("A" / "S") begins
    start_idx = 1
    if "P" in tokens:
        start_idx = tokens.index("P") + 1

    kv: dict[str, str] = {}
    i = start_idx
    while i + 1 < len(tokens):
        key = tokens[i]
        if key in ("A", "S", "c_ads"):
            break
        val = tokens[i + 1]
        kv[key] = val
        i += 2

    # Parse color
    c_idx = int(kv.get("c", "0")) if kv.get("c", "0").isdigit() else 0
    r, g, b = _VAL_PRESET_RGB.get(c_idx, (255, 255, 255))
    if c_idx == 8 or "u" in kv:
        parsed_u = _hex_to_rgb(kv.get("u", ""))
        if parsed_u is not None:
            r, g, b = parsed_u
    color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)

    # VALORANT defaults: outlines ON unless h=0 or o=0; inner lines ON unless 0b=0
    show_outline = kv.get("h", "1") != "0" and float(kv.get("o", "0.5") or 0.5) > 0.01
    outline_t = float(kv.get("t", "1") or 1)
    show_dot = kv.get("d", "0") == "1"
    dot_size = float(kv.get("z", "2") or 2) if show_dot else 0.0

    show_inner = kv.get("0b", "1") != "0"
    if show_inner:
        val_l = float(kv.get("0l", "6") or 6)
        val_t = float(kv.get("0t", "2") or 2)
        val_o = float(kv.get("0o", "3") or 3)
        val_a = float(kv.get("0a", "0.8") or 0.8)
        length = round(_clamp(val_l / 1.4, 0.0, 20.0), 2)
        thickness = round(_clamp(val_t / 2.0, 0.5, 6.0), 2)
        gap = round(_clamp(val_o - 4.0, -6.0, 15.0), 2)
        alpha = int(_clamp(round(val_a * 255), 20, 255))
    else:
        length = 0.0
        thickness = 1.0
        gap = 0.0
        dot_a = float(kv.get("a", "1") or 1)
        alpha = int(_clamp(round(dot_a * 255), 20, 255))

    settings = {
        "length": length,
        "thickness": thickness,
        "gap": gap,
        "outline": show_outline,
        "outlineThickness": round(_clamp(outline_t, 0.5, 4.0), 2),
        "outlineColor": "#000000",
        "dot": show_dot,
        "dotSize": round(_clamp(dot_size, 0.0, 6.0), 2),
        "tStyle": False,
        "rotation": 0.0,
        "ring": False,
        "alpha": alpha,
        "colorIdx": color_idx,
        "customColor": custom_color,
    }

    return {
        "source": "valorant_code",
        "code": cleaned,
        "settings": settings,
        "raw": kv,
    }


# ---------------------------------------------------------------------------
# CS2 Console Commands Parser (`cl_crosshairsize 2; cl_crosshairgap -3; ...`)
# ---------------------------------------------------------------------------

_CVAR_RE = re.compile(r"\b(cl_crosshair[a-z0-9_]+)\s+[\"']?([-+]?\d+(?:\.\d+)?)[\"']?", re.IGNORECASE)


def decode_cs2_console_commands(raw: str) -> dict[str, Any]:
    """Parse CS2 console commands into GameEdit crosshair settings."""
    found = {m.group(1).lower(): float(m.group(2)) for m in _CVAR_RE.finditer(str(raw or ""))}
    if not found:
        raise ValueError("Не найдено ни одной консольной команды cl_crosshair*.")

    color_mode = int(found.get("cl_crosshaircolor", 5))
    if color_mode in _CS2_PRESET_RGB:
        r, g, b = _CS2_PRESET_RGB[color_mode]
    else:
        r = int(_clamp(found.get("cl_crosshaircolor_r", 34), 0, 255))
        g = int(_clamp(found.get("cl_crosshaircolor_g", 255), 0, 255))
        b = int(_clamp(found.get("cl_crosshaircolor_b", 85), 0, 255))
    color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)

    thickness = round(_clamp(max(0.5, found.get("cl_crosshairthickness", 1.0)), 0.5, 6.0), 2)
    dot = bool(int(found.get("cl_crosshairdot", 0)))

    settings = {
        "length": round(_clamp(found.get("cl_crosshairsize", 4.0), 0.0, 20.0), 2),
        "thickness": thickness,
        "gap": round(_clamp(found.get("cl_crosshairgap", -2.0), -6.0, 15.0), 2),
        "outline": bool(int(found.get("cl_crosshair_drawoutline", 1))),
        "outlineThickness": round(_clamp(max(0.5, found.get("cl_crosshair_outlinethickness", 1.0)), 0.5, 4.0), 2),
        "outlineColor": "#000000",
        "dot": dot,
        "dotSize": thickness if dot else 0.0,
        "tStyle": bool(int(found.get("cl_crosshair_t", 0))),
        "rotation": 0.0,
        "ring": False,
        "alpha": int(_clamp(found.get("cl_crosshairalpha", 255), 20, 255)),
        "colorIdx": color_idx,
        "customColor": custom_color,
    }
    return {
        "source": "cs2_console",
        "code": "",
        "settings": settings,
        "raw": found,
    }


def decode_any_crosshair_code(raw: str) -> dict[str, Any]:
    """Auto-detect and decode CS2 share code (`CSGO-...`), VALORANT code (`0;...`), or CS2 console commands."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("Вставьте код прицела CS2 (CSGO-...), VALORANT (0;P;...) или консольные команды.")
    if _CS2_CODE_RE.search(text):
        res = decode_cs2_code(text)
    elif text.startswith("0;"):
        res = decode_valorant_code(text)
    elif "cl_crosshair" in text.lower():
        res = decode_cs2_console_commands(text)
    else:
        raise ValueError(
            "Неизвестный формат кода прицела. Поддерживаются CS2 (CSGO-xxxxx-...), "
            "VALORANT (0;P;...) и консольные команды cl_crosshair*."
        )

    # Always attach fresh cross-encoded CS2 & VALORANT codes for instant copy
    res["cs2_code"] = encode_cs2_code(res["settings"])
    res["valorant_code"] = encode_valorant_code(res["settings"])
    return res


def encode_crosshair_codes(settings: dict[str, Any]) -> dict[str, str]:
    """Return both CS2 share code and VALORANT code for the given settings."""
    return {
        "cs2_code": encode_cs2_code(settings),
        "valorant_code": encode_valorant_code(settings),
    }
