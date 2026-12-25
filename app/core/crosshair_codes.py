"""Bidirectional CS2 (`CS...` 32-byte v1 + legacy `CSGO-xxxxx-...`) and VALORANT (`0;P;...`) crosshair codecs.

Implements:
- Valve's current CS2 crosshair share-code format (`CS` + 44 Base-57 chars = 46 chars, 32-byte payload,
  resolution-independent whole-pixel scaling with `cl_crosshair_screen_height` and outline RGBA),
  verified against real post-overhaul CS2 client share codes.
- Backward-compatible decoder for legacy 18-byte `CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx` codes
  (automatically re-encoded to the current `CS...` format on output).
- Canonical Riot VALORANT crosshair profile code encoder/decoder (`0;P;...` / `0;s;1;P;...`)
  matching VALORANT's native default-omitting serializer.
- CS2 console command parser supporting both current (`cl_crosshair_length`, `cl_crosshair_thickness`,
  `cl_crosshair_gap`) and legacy (`cl_crosshairsize`, `cl_crosshairthickness`, `cl_crosshairgap`) cvars.
"""

from __future__ import annotations

import re
from typing import Any

# Valve's official 57-character alphabet (omits 0, 1, I, l, g)
CS2_ALPHABET = "ABCDEFGHJKLMNOPQRSTUVWXYZabcdefhijkmnopqrstuvwxyz23456789"
_CS2_CHAR_TO_IDX = {ch: idx for idx, ch in enumerate(CS2_ALPHABET)}

# Current CS2 share code: `CS` + 44 characters from Valve's Base-57 alphabet (46 chars total, no hyphens)
_CS2_V1_CODE_RE = re.compile(rf"\bCS[{re.escape(CS2_ALPHABET)}]{{44}}\b")
# Legacy CS:GO / early CS2 share code: `CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx`
_CS2_LEGACY_CODE_RE = re.compile(r"CSGO-[A-Za-z0-9]{5}(?:-[A-Za-z0-9]{5}){4}")

DEFAULT_CS2_SCREEN_HEIGHT = 1080

# Matches ui/js/modules/crosshair.js CROSSHAIR_SWATCHES
# Official VALORANT color index table:
# 0=White, 1=Green, 2=Yellow-Green, 3=Green-Yellow, 4=Yellow, 5=Cyan, 6=Pink, 7=Red, 8=Custom
GAMEEDIT_SWATCHES: tuple[dict[str, Any], ...] = (
    {"idx": 0, "name": "Зелёный", "hex": "#22ff55", "r": 34, "g": 255, "b": 85, "val_idx": 1},
    {"idx": 1, "name": "Циан", "hex": "#00f0ff", "r": 0, "g": 240, "b": 255, "val_idx": 5},
    {"idx": 2, "name": "Белый", "hex": "#ffffff", "r": 255, "g": 255, "b": 255, "val_idx": 0},
    {"idx": 3, "name": "Жёлтый", "hex": "#ffe600", "r": 255, "g": 230, "b": 0, "val_idx": 4},
    {"idx": 4, "name": "Розовый", "hex": "#ff33aa", "r": 255, "g": 51, "b": 170, "val_idx": 6},
    {"idx": 5, "name": "Красный", "hex": "#ff3333", "r": 255, "g": 51, "b": 51, "val_idx": 7},
)

# Valve preset cl_crosshaircolor 0..4 RGB approximations (for legacy CSGO codes & console cvars)
_CS2_PRESET_RGB: dict[int, tuple[int, int, int]] = {
    0: (255, 51, 51),    # Red
    1: (34, 255, 85),    # Green
    2: (255, 230, 0),    # Yellow
    3: (50, 120, 255),   # Blue
    4: (0, 240, 255),    # Cyan
}

# Official VALORANT preset c;0..7 RGB values
_VAL_PRESET_RGB: dict[int, tuple[int, int, int]] = {
    0: (255, 255, 255),  # White
    1: (0, 255, 0),      # Green
    2: (127, 255, 0),    # Yellow Green
    3: (223, 255, 0),    # Green Yellow
    4: (255, 255, 0),    # Yellow
    5: (0, 255, 255),    # Cyan
    6: (255, 0, 255),    # Pink
    7: (255, 0, 0),      # Red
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
    best_idx = -1
    best_dist = 999
    for sw in GAMEEDIT_SWATCHES:
        dist = abs(r - sw["r"]) + abs(g - sw["g"]) + abs(b - sw["b"])
        if dist < best_dist:
            best_dist = dist
            best_idx = int(sw["idx"])
    if best_idx >= 0 and best_dist <= 42:
        return best_idx, ""
    return 0, _rgb_to_hex(r, g, b)


def _signed_byte(val: int) -> int:
    return val - 256 if val >= 128 else val


def _format_val_float(val: float) -> str:
    """Format VALORANT float parameter without trailing zeros (e.g. 1.00 -> '1', 0.50 -> '0.5')."""
    txt = f"{round(float(val), 3):.3f}".rstrip("0").rstrip(".")
    return txt or "0"


# ---------------------------------------------------------------------------
# Current CS2 Share Code (`CS` + 44 Base-57 chars, 32-byte payload, v1)
# ---------------------------------------------------------------------------


def _gameedit_to_cs2_pixels(settings: dict[str, Any], screen_height: int = DEFAULT_CS2_SCREEN_HEIGHT) -> dict[str, int]:
    """Convert GameEdit units into CS2 whole-pixel crosshair values at `screen_height`."""
    scale = screen_height / 1080.0
    length_u = _clamp(float(settings.get("length", 4.0)), 0.0, 20.0)
    thickness_u = _clamp(float(settings.get("thickness", 1.0)), 0.0, 6.0)
    gap_u = _clamp(float(settings.get("gap", -2.0)), -12.0, 15.0)
    draw_outline = bool(settings.get("outline", True))
    outline_t = _clamp(float(settings.get("outlineThickness", 1.0)), 0.0, 4.0)

    length_px = int(_clamp(round(length_u * 2.0 * scale), 0, 255))
    thickness_px = int(_clamp(round(thickness_u * 2.0 * scale), 1, 31))
    gap_px = int(_clamp(round((gap_u + 4.0) * 1.0 * scale), -128, 128))
    if not draw_outline:
        outline_mode = 0
    elif outline_t < 0.85:
        outline_mode = 2  # Half-outline (CS2 v1 mode 2)
    else:
        outline_mode = 1  # Full outline (CS2 v1 mode 1)

    return {
        "length_px": length_px,
        "thickness_px": thickness_px,
        "gap_px": gap_px,
        "outline_mode": outline_mode,
    }


def _cs2_pixels_to_gameedit(
    length_px: int,
    thickness_px: int,
    gap_px: int,
    outline_mode: int,
    screen_height: int = DEFAULT_CS2_SCREEN_HEIGHT,
) -> dict[str, Any]:
    """Convert CS2 whole-pixel crosshair values back into GameEdit editor units."""
    scale = (screen_height / 1080.0) if screen_height > 0 else 1.0
    length_u = round(_clamp((length_px / scale) / 2.0, 0.0, 20.0), 2)
    thickness_u = round(_clamp(max(0.5, (thickness_px / scale) / 2.0), 0.5, 6.0), 2)
    gap_u = round(_clamp((gap_px / scale) - 4.0, -6.0, 15.0), 2)
    draw_outline = outline_mode > 0
    outline_thickness = 0.5 if outline_mode == 2 else 1.0
    return {
        "length": length_u,
        "thickness": thickness_u,
        "gap": gap_u,
        "outline": draw_outline,
        "outlineThickness": outline_thickness,
    }


def encode_cs2_code(settings: dict[str, Any], *, screen_height: int = DEFAULT_CS2_SCREEN_HEIGHT) -> str:
    """Encode GameEdit crosshair settings into the current Valve CS2 46-char share code (`CS...`)."""
    sh = int(_clamp(screen_height, 480, 4320))
    px = _gameedit_to_cs2_pixels(settings, sh)
    dot = bool(settings.get("dot", False))
    t_style = bool(settings.get("tStyle", False))
    recoil = bool(settings.get("followRecoil", False))
    alpha = int(_clamp(int(settings.get("alpha", 255)), 0, 255))
    r, g, b, _ = _resolve_settings_rgb(settings)
    ol_rgb = _hex_to_rgb(str(settings.get("outlineColor") or "#000000")) or (0, 0, 0)

    style = 4  # Classic Static
    spread_limit = 255
    split_dist = 7
    inner_split_alpha = 100  # 1.00
    outer_split_alpha_enc = 20  # (20 + 30) / 100 = 0.50
    split_ratio = 30  # 0.30
    ironsight_use_color = 0
    ironsight_dot_scale_enc = 90  # (90 + 10) / 100 = 1.00

    buf = bytearray(32)
    buf[1] = 1  # Format version 1 (cs2-v1)
    buf[2:4] = sh.to_bytes(2, "little", signed=False)
    buf[4] = (
        (style & 0x1F)
        | ((1 if recoil else 0) << 5)
        | ((1 if dot else 0) << 6)
        | ((1 if t_style else 0) << 7)
    )
    buf[5] = int(_clamp(r, 0, 255))
    buf[6] = int(_clamp(g, 0, 255))
    buf[7] = int(_clamp(b, 0, 255))
    buf[8] = alpha
    buf[9] = int(_clamp(ol_rgb[0], 0, 255))
    buf[10] = int(_clamp(ol_rgb[1], 0, 255))
    buf[11] = int(_clamp(ol_rgb[2], 0, 255))
    buf[12] = 255  # outline alpha
    buf[13] = (px["thickness_px"] & 0x3F) | ((px["outline_mode"] & 0x03) << 6)
    buf[14:16] = int(px["gap_px"]).to_bytes(2, "little", signed=True)
    buf[16] = px["length_px"] & 0xFF
    buf[17] = spread_limit

    packed_dyn = (
        (split_dist & 0x7F)
        | ((inner_split_alpha & 0x7F) << 7)
        | ((outer_split_alpha_enc & 0x7F) << 14)
        | ((split_ratio & 0x7F) << 21)
        | ((ironsight_use_color & 0x01) << 28)
    )
    buf[18:22] = packed_dyn.to_bytes(4, "little", signed=False)
    buf[22] = ironsight_dot_scale_enc
    # Bytes 23..31 remain 0 (reserved padding)
    buf[0] = sum(buf[1:32]) & 0xFF

    num = int.from_bytes(buf, "big")
    chars: list[str] = []
    for _ in range(44):
        num, rem = divmod(num, 57)
        chars.append(CS2_ALPHABET[rem])
    return "CS" + "".join(chars)


def decode_cs2_v1_code(code: str) -> dict[str, Any]:
    """Decode a current 46-char CS2 share code (`CS` + 44 Base-57 chars, 32-byte payload)."""
    raw = str(code or "").strip()
    match = _CS2_V1_CODE_RE.search(raw)
    if not match:
        raise ValueError("Неверный формат кода CS2. Ожидается актуальный код CS... (46 символов) или CSGO-...")

    token = match.group(0)
    body = token[2:]
    num = 0
    for ch in reversed(body):
        idx = _CS2_CHAR_TO_IDX.get(ch)
        if idx is None:
            raise ValueError(f"Недопустимый символ '{ch}' в коде прицела CS2.")
        num = num * 57 + idx

    try:
        buf = num.to_bytes(32, "big")
    except OverflowError as exc:
        raise ValueError("Повреждённый код прицела CS2 (переполнение буфера).") from exc

    expected_chk = sum(buf[1:32]) & 0xFF
    if buf[0] != expected_chk:
        raise ValueError("Контрольная сумма кода CS2 не совпадает — проверьте точность ввода.")

    version = int(buf[1])
    if version < 1:
        raise ValueError(f"Неподдерживаемая версия кода прицела CS2: {version}.")

    screen_height = int.from_bytes(buf[2:4], "little", signed=False) or DEFAULT_CS2_SCREEN_HEIGHT
    style = buf[4] & 0x1F
    follow_recoil = bool((buf[4] >> 5) & 0x01)
    center_dot = bool((buf[4] >> 6) & 0x01)
    t_style = bool((buf[4] >> 7) & 0x01)

    r, g, b, alpha = int(buf[5]), int(buf[6]), int(buf[7]), int(buf[8])
    ol_r, ol_g, ol_b, ol_a = int(buf[9]), int(buf[10]), int(buf[11]), int(buf[12])
    thickness_px = int(buf[13] & 0x3F)
    outline_mode = int((buf[13] >> 6) & 0x03)
    gap_px = int.from_bytes(buf[14:16], "little", signed=True)
    length_px = int(buf[16])
    spread_limit = int(buf[17])
    packed_dyn = int.from_bytes(buf[18:22], "little", signed=False)
    split_dist = packed_dyn & 0x7F
    inner_split_alpha = ((packed_dyn >> 7) & 0x7F) / 100.0
    outer_split_alpha = (((packed_dyn >> 14) & 0x7F) + 30) / 100.0
    split_ratio = ((packed_dyn >> 21) & 0x7F) / 100.0
    ironsight_use_color = bool((packed_dyn >> 28) & 0x01)
    ironsight_dot_scale = (int(buf[22]) + 10) / 100.0

    mapped = _cs2_pixels_to_gameedit(length_px, thickness_px, gap_px, outline_mode, screen_height)
    color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)
    outline_hex = _rgb_to_hex(ol_r, ol_g, ol_b)

    settings = {
        "length": mapped["length"],
        "thickness": mapped["thickness"],
        "gap": mapped["gap"],
        "outline": mapped["outline"],
        "outlineThickness": mapped["outlineThickness"],
        "outlineColor": outline_hex,
        "dot": center_dot,
        "dotSize": round(_clamp(max(1.0, mapped["thickness"]), 0.5, 6.0), 2) if center_dot else 0.0,
        "tStyle": t_style,
        "rotation": 0.0,
        "ring": False,
        "alpha": int(_clamp(alpha, 20, 255)),
        "colorIdx": color_idx,
        "customColor": custom_color,
    }

    return {
        "source": "cs2_code",
        "format": "cs2_v1",
        "code": token,
        "settings": settings,
        "raw": {
            "version": version,
            "screen_height": screen_height,
            "style": style,
            "follow_recoil": follow_recoil,
            "r": r,
            "g": g,
            "b": b,
            "alpha": alpha,
            "outline_r": ol_r,
            "outline_g": ol_g,
            "outline_b": ol_b,
            "outline_alpha": ol_a,
            "length_px": length_px,
            "thickness_px": thickness_px,
            "gap_px": gap_px,
            "outline_mode": outline_mode,
            "outline": outline_mode > 0,
            "dot": center_dot,
            "t_style": t_style,
            "spread_limit": spread_limit,
            "split_dist": split_dist,
            "inner_split_alpha": round(inner_split_alpha, 2),
            "outer_split_alpha": round(outer_split_alpha, 2),
            "split_ratio": round(split_ratio, 2),
            "ironsight_use_color": ironsight_use_color,
            "ironsight_dot_scale": round(ironsight_dot_scale, 2),
        },
    }


def decode_cs2_legacy_code(code: str) -> dict[str, Any]:
    """Decode a legacy Valve CS:GO / early CS2 share code (`CSGO-xxxxx-...`, 18-byte payload)."""
    raw = str(code or "").strip()
    match = _CS2_LEGACY_CODE_RE.search(raw)
    if not match:
        raise ValueError("Неверный формат устаревшего кода CSGO-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx.")

    token = match.group(0)
    clean = token.removeprefix("CSGO-").replace("-", "")
    if len(clean) != 25:
        raise ValueError("Код прицела CSGO должен содержать 25 символов после CSGO-.")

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
        "format": "csgo_legacy",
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


def decode_cs2_code(code: str) -> dict[str, Any]:
    """Decode either a current 46-char CS2 share code (`CS...`) or legacy `CSGO-xxxxx-...` code."""
    raw = str(code or "").strip()
    if _CS2_V1_CODE_RE.search(raw):
        return decode_cs2_v1_code(raw)
    if _CS2_LEGACY_CODE_RE.search(raw):
        return decode_cs2_legacy_code(raw)
    raise ValueError("Неверный формат кода CS2. Ожидается актуальный код CS... (46 символов) или CSGO-...")


# ---------------------------------------------------------------------------
# VALORANT Share Code (`0;P;...` / `0;s;1;P;...`) — Riot Canonical Format
# ---------------------------------------------------------------------------


def encode_valorant_code(settings: dict[str, Any]) -> str:
    """Encode GameEdit crosshair settings into a canonical VALORANT profile import string.

    Follows Riot Games' exact default-omitting serializer rules:
    - Defaults omitted: c=0 (White), h=1 (Outlines ON), t=1, d=0 (Dot OFF), z=2, a=1,
      0b=1 (Inner Lines ON), 0t=2, 0l=6, 0o=3, 0a=0.8, 0m=0 (Movement Error OFF).
    - Non-defaults explicitly emitted: f;0 (disable firing fade), 0f;0 (disable firing error),
      1b;0 (disable outer lines), c;8;u;RRGGBBFF;b;1 for custom RGB colors.
    """
    r, g, b, val_idx = _resolve_settings_rgb(settings)
    opacity = round(_clamp(float(settings.get("alpha", 255)) / 255.0, 0.05, 1.0), 2)
    val_len = int(_clamp(round(float(settings.get("length", 4.0)) * 1.4), 0, 20))
    val_thick = int(_clamp(round(float(settings.get("thickness", 1.0)) * 2.0), 1, 10))
    val_offset = int(_clamp(round(float(settings.get("gap", -2.0)) + 4.0), 0, 20))
    outline = bool(settings.get("outline", True))
    outline_t = int(_clamp(round(float(settings.get("outlineThickness", 1.0))), 1, 6))
    dot = bool(settings.get("dot", False))
    dot_raw = float(settings.get("dotSize") or settings.get("thickness", 1.0) or 1.0)
    dot_z = int(_clamp(round(dot_raw * 2.0), 1, 6))

    parts = ["0", "P"]

    # Color: omit c;0 (White is Riot default); custom color requires c;8;u;RRGGBBFF;b;1
    if val_idx == 8:
        hex_no_hash = _rgb_to_hex(r, g, b).lstrip("#").upper()
        parts.extend(["c", "8", "u", f"{hex_no_hash}FF", "b", "1"])
    elif val_idx != 0:
        parts.extend(["c", str(val_idx)])

    # Outlines: h defaults to 1 (ON), o defaults to 0.5, t defaults to 1
    if outline:
        parts.extend(["o", "1"])
        if outline_t != 1:
            parts.extend(["t", str(outline_t)])
    else:
        parts.extend(["h", "0"])

    # Center dot: d defaults to 0 (OFF), z defaults to 2, a defaults to 1
    if dot:
        parts.extend(["d", "1"])
        if dot_z != 2:
            parts.extend(["z", str(dot_z)])
        if abs(opacity - 1.0) > 0.005:
            parts.extend(["a", _format_val_float(opacity)])

    # Disable "Fade Crosshair with Firing Error" (defaults to 1 in VALORANT)
    parts.extend(["f", "0"])

    # Inner lines: 0b defaults to 1 (ON), 0t=2, 0l=6, 0o=3, 0a=0.8, 0f=1 (ON)
    if val_len <= 0:
        parts.extend(["0b", "0"])
    else:
        if val_thick != 2:
            parts.extend(["0t", str(val_thick)])
        if val_len != 6:
            parts.extend(["0l", str(val_len)])
        if val_offset != 3:
            parts.extend(["0o", str(val_offset)])
        if abs(opacity - 0.8) > 0.005:
            parts.extend(["0a", _format_val_float(opacity)])
        parts.extend(["0f", "0"])

    # Disable outer lines (1b defaults to 1 = ON in VALORANT)
    parts.extend(["1b", "0"])
    return ";".join(parts)


def decode_valorant_code(code: str) -> dict[str, Any]:
    """Decode a VALORANT crosshair profile code (`0;P;...` or `0;s;1;P;...`) into GameEdit settings."""
    cleaned = "".join(str(code or "").split())
    if not cleaned.startswith("0;"):
        raise ValueError("Код прицела VALORANT должен начинаться с «0;» (например, 0;P;c;5;h;0;f;0;0l;4;0o;2;0a;1;0f;0;1b;0).")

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
    _val_to_swatch = {int(sw["val_idx"]): int(sw["idx"]) for sw in GAMEEDIT_SWATCHES}
    if c_idx == 8 or "u" in kv:
        parsed_u = _hex_to_rgb(kv.get("u", ""))
        if parsed_u is not None:
            r, g, b = parsed_u
            color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)
        else:
            color_idx, custom_color = 2, ""
    elif c_idx in _val_to_swatch:
        color_idx, custom_color = _val_to_swatch[c_idx], ""
    else:
        r, g, b = _VAL_PRESET_RGB.get(c_idx, (255, 255, 255))
        color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)

    # VALORANT defaults: outlines ON unless h=0 or o=0; inner lines ON unless 0b=0
    show_outline = kv.get("h", "1") != "0" and float(kv.get("o", "0.5") or 0.5) > 0.01
    outline_t = float(kv.get("t", "1") or 1)
    show_dot = kv.get("d", "0") == "1"
    dot_z_raw = float(kv.get("z", "2") or 2)
    dot_size = round(_clamp(dot_z_raw / 2.0, 0.5, 6.0), 2) if show_dot else 0.0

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
        "dotSize": dot_size,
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
# CS2 Console Commands Parser (current pixel cvars + legacy cvars)
# ---------------------------------------------------------------------------

_CVAR_RE = re.compile(r"\b(cl_crosshair[a-z0-9_]+)\s+[\"']?([-+]?\d+(?:\.\d+)?)[\"']?", re.IGNORECASE)


def decode_cs2_console_commands(raw: str) -> dict[str, Any]:
    """Parse both current CS2 pixel cvars and legacy `cl_crosshair*` console commands."""
    found = {m.group(1).lower(): float(m.group(2)) for m in _CVAR_RE.finditer(str(raw or ""))}
    if not found:
        raise ValueError("Не найдено ни одной консольной команды cl_crosshair*.")

    is_modern = any(
        k in found
        for k in ("cl_crosshair_length", "cl_crosshair_thickness", "cl_crosshair_gap", "cl_crosshair_screen_height")
    )

    color_mode = int(found.get("cl_crosshaircolor", 5))
    if not is_modern and color_mode in _CS2_PRESET_RGB and "cl_crosshaircolor_r" not in found:
        r, g, b = _CS2_PRESET_RGB[color_mode]
    else:
        r = int(_clamp(found.get("cl_crosshaircolor_r", 34), 0, 255))
        g = int(_clamp(found.get("cl_crosshaircolor_g", 255), 0, 255))
        b = int(_clamp(found.get("cl_crosshaircolor_b", 85), 0, 255))
    color_idx, custom_color = _rgb_to_gameedit_color(r, g, b)

    ol_r = int(_clamp(found.get("cl_crosshairoutline_r", 0), 0, 255))
    ol_g = int(_clamp(found.get("cl_crosshairoutline_g", 0), 0, 255))
    ol_b = int(_clamp(found.get("cl_crosshairoutline_b", 0), 0, 255))
    outline_color = _rgb_to_hex(ol_r, ol_g, ol_b)

    dot = bool(int(found.get("cl_crosshairdot", 0)))
    t_style = bool(int(found.get("cl_crosshair_t", 0)))

    if is_modern:
        sh = int(_clamp(found.get("cl_crosshair_screen_height", DEFAULT_CS2_SCREEN_HEIGHT), 480, 4320))
        mapped = _cs2_pixels_to_gameedit(
            int(round(found.get("cl_crosshair_length", 8))),
            int(round(found.get("cl_crosshair_thickness", 2))),
            int(round(found.get("cl_crosshair_gap", 2))),
            int(round(found.get("cl_crosshair_drawoutline", 1))),
            sh,
        )
        alpha = int(_clamp(found.get("cl_crosshaircolor_a", found.get("cl_crosshairalpha", 255)), 20, 255))
        length = mapped["length"]
        thickness = mapped["thickness"]
        gap = mapped["gap"]
        outline = mapped["outline"]
        outline_thickness = mapped["outlineThickness"]
    else:
        length = round(_clamp(found.get("cl_crosshairsize", 4.0), 0.0, 20.0), 2)
        thickness = round(_clamp(max(0.5, found.get("cl_crosshairthickness", 1.0)), 0.5, 6.0), 2)
        gap = round(_clamp(found.get("cl_crosshairgap", -2.0), -6.0, 15.0), 2)
        outline = bool(int(found.get("cl_crosshair_drawoutline", 1)))
        outline_thickness = round(_clamp(max(0.5, found.get("cl_crosshair_outlinethickness", 1.0)), 0.5, 4.0), 2)
        alpha = int(_clamp(found.get("cl_crosshairalpha", 255), 20, 255))

    settings = {
        "length": length,
        "thickness": thickness,
        "gap": gap,
        "outline": outline,
        "outlineThickness": outline_thickness,
        "outlineColor": outline_color,
        "dot": dot,
        "dotSize": thickness if dot else 0.0,
        "tStyle": t_style,
        "rotation": 0.0,
        "ring": False,
        "alpha": alpha,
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
    """Auto-detect and decode CS2 (`CS...` or legacy `CSGO-...`), VALORANT (`0;...`), or CS2 console commands."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("Вставьте код прицела CS2 (CS... / CSGO-...), VALORANT (0;P;...) или консольные команды.")
    if _CS2_V1_CODE_RE.search(text) or _CS2_LEGACY_CODE_RE.search(text):
        res = decode_cs2_code(text)
    elif text.startswith("0;"):
        res = decode_valorant_code(text)
    elif "cl_crosshair" in text.lower():
        res = decode_cs2_console_commands(text)
    else:
        raise ValueError(
            "Неизвестный формат кода прицела. Поддерживаются CS2 (CS... / CSGO-...), "
            "VALORANT (0;P;...) и консольные команды cl_crosshair*."
        )

    # Always attach fresh cross-encoded CS2 (v1) & VALORANT codes for instant copy
    res["cs2_code"] = encode_cs2_code(res["settings"])
    res["valorant_code"] = encode_valorant_code(res["settings"])
    return res


def encode_crosshair_codes(settings: dict[str, Any]) -> dict[str, str]:
    """Return both current CS2 share code (`CS...`) and canonical VALORANT code (`0;P;...`)."""
    return {
        "cs2_code": encode_cs2_code(settings),
        "valorant_code": encode_valorant_code(settings),
    }
