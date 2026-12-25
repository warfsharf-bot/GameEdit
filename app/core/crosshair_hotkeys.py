"""Global Windows keyboard, mouse, and XInput gamepad hotkey listener for Crosshair Overlay.

Design:
- Uses pure Win32 `user32.GetAsyncKeyState` + optional `xinput1_4.dll` polling (~40 Hz)
  on a lightweight daemon thread. Zero low-level hooks (`SetWindowsHookEx`), so it never
  delays game mouse/keyboard input and cannot trigger callback crashes.
- Supports:
  1. Global overlay visibility toggle (default: Shift + Alt + Z)
  2. Aim (ADS) action (hide/show/dim on hold or toggle; default: RightClick / LT)
  3. Fire action (hide/show on hold, recoil gap bloom, fun random color; default: LeftClick / RT)
  4. Reload action (hide for 2s or on hold; default: R / X)
  5. Fun crosshair randomizer hotkey (playable / chaos mode)
  6. Quick-access crosshair slots (instant switch to any saved/catalog crosshair)
"""

from __future__ import annotations

import ctypes
import random
import sys
import threading
import time
import uuid
from typing import Any, Callable

from app.core.crosshair_overlay import CrosshairOverlayManager
from app.core.tweaks_engine import get_process_integrity_level, is_low_integrity_process

MAX_QUICK_SLOTS = 20

VALID_AIM_ACTIONS = frozenset({"none", "hide_hold", "show_hold", "dim_hold", "toggle_hide"})
VALID_FIRE_ACTIONS = frozenset({"none", "hide_hold", "show_hold", "expand_hold", "random_color"})
VALID_RELOAD_ACTIONS = frozenset({"none", "hide_2s", "hide_hold"})
VALID_RANDOMIZE_ACTIONS = frozenset({"playable", "chaos"})

# Standard palette matching ui/js/modules/crosshair.js
CROSSHAIR_SWATCH_RGB: tuple[tuple[int, int, int], ...] = (
    (34, 255, 85),    # 0 Green
    (0, 240, 255),    # 1 Cyan
    (255, 255, 255),  # 2 White
    (255, 230, 0),    # 3 Yellow
    (255, 51, 170),   # 4 Pink
    (255, 51, 51),    # 5 Red
)

# Virtual-Key lookup table (Windows VK codes)
_VK_MAP: dict[str, int] = {
    "leftclick": 0x01,
    "lmb": 0x01,
    "rightclick": 0x02,
    "rmb": 0x02,
    "middleclick": 0x04,
    "mmb": 0x04,
    "mouse4": 0x05,
    "xbutton1": 0x05,
    "mouse5": 0x06,
    "xbutton2": 0x06,
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "insert": 0x2D,
    "delete": 0x2E,
    "~": 0xC0,
    "`": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\": 0xDC,
}
for _c in range(ord("A"), ord("Z") + 1):
    _VK_MAP[chr(_c).lower()] = _c
for _d in range(10):
    _VK_MAP[str(_d)] = ord("0") + _d
    _VK_MAP[f"numpad{_d}"] = 0x60 + _d
for _fn in range(1, 13):
    _VK_MAP[f"f{_fn}"] = 0x70 + (_fn - 1)

# XInput gamepad button names & masks
_XINPUT_BUTTON_MASKS: dict[str, int] = {
    "DPADUP": 0x0001,
    "DPADDOWN": 0x0002,
    "DPADLEFT": 0x0004,
    "DPADRIGHT": 0x0008,
    "START": 0x0010,
    "BACK": 0x0020,
    "LS": 0x0040,
    "RS": 0x0080,
    "LB": 0x0100,
    "RB": 0x0200,
    "A": 0x1000,
    "B": 0x2000,
    "X": 0x4000,
    "Y": 0x8000,
}
VALID_GAMEPAD_BUTTONS = frozenset(set(_XINPUT_BUTTON_MASKS.keys()) | {"LT", "RT"})

_MODIFIER_VKS = frozenset({0x10, 0x11, 0x12})
_VK_LSHIFT = 0xA0
_VK_RSHIFT = 0xA1
_VK_LCONTROL = 0xA2
_VK_RCONTROL = 0xA3
_VK_LMENU = 0xA4
_VK_RMENU = 0xA5
_VK_ESCAPE = 0x1B

# Reverse lookup from Win32 VK -> canonical UI key name (used by native Win32 key capture)
_VK_TO_NAME: dict[int, str] = {
    0x01: "LeftClick",
    0x02: "RightClick",
    0x04: "MiddleClick",
    0x05: "Mouse4",
    0x06: "Mouse5",
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x13: "Pause",
    0x14: "CapsLock",
    0x20: "Space",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2D: "Insert",
    0x2E: "Delete",
    0xC0: "`",
    0xBD: "-",
    0xBB: "=",
    0xDB: "[",
    0xDD: "]",
    0xBA: ";",
    0xDE: "'",
    0xBC: ",",
    0xBE: ".",
    0xBF: "/",
    0xDC: "\\",
}
for _c in range(ord("A"), ord("Z") + 1):
    _VK_TO_NAME[_c] = chr(_c)
for _d in range(10):
    _VK_TO_NAME[ord("0") + _d] = str(_d)
    _VK_TO_NAME[0x60 + _d] = f"Numpad{_d}"
for _fn in range(1, 13):
    _VK_TO_NAME[0x70 + (_fn - 1)] = f"F{_fn}"

# Keys scanned during native Win32 keybind capture (exclude LeftClick so UI clicks don't steal capture)
_CAPTURE_TRIGGER_VKS: tuple[int, ...] = tuple(
    vk for vk in _VK_TO_NAME.keys() if vk != 0x01
)
_FUNCTION_VKS = frozenset(range(0x70, 0x7C))


def parse_hex_rgb(hex_str: str, fallback: tuple[int, int, int] = (34, 255, 85)) -> tuple[int, int, int]:
    clean = str(hex_str or "").strip().lstrip("#")
    if len(clean) == 6:
        try:
            return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
        except ValueError:
            pass
    return fallback


def crosshair_settings_to_overlay_payload(settings: dict[str, Any]) -> dict[str, Any]:
    """Convert stored frontend crosshair settings dict into OverlayConfig payload."""
    custom_hex = str(settings.get("customColor") or "").strip()
    if custom_hex.startswith("#") and len(custom_hex) == 7:
        r, g, b = parse_hex_rgb(custom_hex)
    else:
        idx = int(settings.get("colorIdx", 0) or 0)
        r, g, b = CROSSHAIR_SWATCH_RGB[idx] if 0 <= idx < len(CROSSHAIR_SWATCH_RGB) else CROSSHAIR_SWATCH_RGB[0]
    ol_r, ol_g, ol_b = parse_hex_rgb(str(settings.get("outlineColor") or "#000000"), fallback=(0, 0, 0))
    return {
        "length": float(settings.get("length", 4.0)),
        "thickness": float(settings.get("thickness", 1.0)),
        "gap": float(settings.get("gap", -2.0)),
        "outline": bool(settings.get("outline", True)),
        "outline_thickness": float(settings.get("outlineThickness", 1.0)),
        "outline_r": ol_r,
        "outline_g": ol_g,
        "outline_b": ol_b,
        "dot": bool(settings.get("dot", False)),
        "dot_size": float(settings.get("dotSize", 0.0)),
        "t_style": bool(settings.get("tStyle", False)),
        "rotation": float(settings.get("rotation", 0.0)),
        "ring": bool(settings.get("ring", False)),
        "ring_radius": float(settings.get("ringRadius", 10.0)),
        "ring_thickness": float(settings.get("ringThickness", 1.0)),
        "alpha": int(settings.get("alpha", 255)),
        "r": r,
        "g": g,
        "b": b,
        "scale": float(settings.get("overlayScale", 1.0)),
        "offset_x": int(settings.get("offsetX", 0)),
        "offset_y": int(settings.get("offsetY", 0)),
        "monitor_index": int(settings.get("monitorIndex", 0)),
    }


def generate_random_crosshair(mode: str = "playable") -> dict[str, Any]:
    """Generate a random crosshair preset (`playable` for clean aim or `chaos` for fun challenges)."""
    is_chaos = mode == "chaos"
    if is_chaos:
        palette = [
            "#00ff88", "#00f0ff", "#ff00cc", "#ffe600", "#ff3333",
            "#a855f7", "#ff6600", "#39ff14", "#ffffff", "#00aaff",
        ]
        color_hex = random.choice(palette)
        ol_hex = random.choice(["#000000", "#000000", "#ff00ff", "#00ffff", "#ffffff"])
        use_ring = random.random() < 0.65
        return {
            "length": round(random.uniform(0.0, 16.0), 1),
            "thickness": round(random.uniform(0.5, 5.0), 1),
            "gap": round(random.uniform(-5.0, 12.0), 1),
            "outline": random.random() < 0.8,
            "outlineThickness": round(random.uniform(0.5, 3.5), 1),
            "outlineColor": ol_hex,
            "dot": random.random() < 0.65,
            "dotSize": round(random.uniform(1.0, 5.5), 1),
            "tStyle": random.random() < 0.45,
            "rotation": random.choice([0, 15, 22, 30, 45, 45, 60, 75]),
            "ring": use_ring,
            "ringRadius": round(random.uniform(5.0, 26.0), 1),
            "ringThickness": round(random.uniform(0.5, 3.5), 1),
            "alpha": random.randint(140, 255),
            "colorIdx": 0,
            "customColor": color_hex,
        }

    # Playable fun styles: classic, dot, t-style, x-cross, tactical ring
    style = random.choice(["classic", "classic", "dot", "tstyle", "xcross", "ring"])
    color_idx = random.randint(0, len(CROSSHAIR_SWATCH_RGB) - 1)
    r, g, b = CROSSHAIR_SWATCH_RGB[color_idx]
    color_hex = f"#{r:02x}{g:02x}{b:02x}"

    if style == "dot":
        return {
            "length": 0.0,
            "thickness": round(random.uniform(1.0, 2.0), 1),
            "gap": 0.0,
            "outline": True,
            "outlineThickness": round(random.uniform(0.8, 1.5), 1),
            "outlineColor": "#000000",
            "dot": True,
            "dotSize": round(random.uniform(1.5, 3.0), 1),
            "tStyle": False,
            "rotation": 0.0,
            "ring": random.random() < 0.3,
            "ringRadius": round(random.uniform(7.0, 12.0), 1),
            "ringThickness": 1.0,
            "alpha": random.randint(220, 255),
            "colorIdx": color_idx,
            "customColor": color_hex,
        }
    if style == "xcross":
        return {
            "length": round(random.uniform(2.5, 5.5), 1),
            "thickness": round(random.uniform(0.8, 1.6), 1),
            "gap": round(random.uniform(-2.0, 1.0), 1),
            "outline": random.random() < 0.8,
            "outlineThickness": 1.0,
            "outlineColor": "#000000",
            "dot": random.random() < 0.4,
            "dotSize": round(random.uniform(1.0, 2.0), 1),
            "tStyle": False,
            "rotation": 45.0,
            "ring": False,
            "ringRadius": 10.0,
            "ringThickness": 1.0,
            "alpha": random.randint(220, 255),
            "colorIdx": color_idx,
            "customColor": color_hex,
        }
    if style == "ring":
        return {
            "length": round(random.uniform(0.0, 3.0), 1),
            "thickness": round(random.uniform(0.8, 1.4), 1),
            "gap": round(random.uniform(-1.0, 2.0), 1),
            "outline": True,
            "outlineThickness": 1.0,
            "outlineColor": "#000000",
            "dot": True,
            "dotSize": round(random.uniform(1.2, 2.2), 1),
            "tStyle": False,
            "rotation": 0.0,
            "ring": True,
            "ringRadius": round(random.uniform(8.0, 16.0), 1),
            "ringThickness": round(random.uniform(0.8, 1.6), 1),
            "alpha": random.randint(210, 255),
            "colorIdx": color_idx,
            "customColor": color_hex,
        }
    return {
        "length": round(random.uniform(2.0, 6.0), 1),
        "thickness": round(random.uniform(0.6, 1.8), 1),
        "gap": round(random.uniform(-3.0, 1.5), 1),
        "outline": random.random() < 0.7,
        "outlineThickness": round(random.uniform(0.8, 1.4), 1),
        "outlineColor": "#000000",
        "dot": random.random() < 0.3,
        "dotSize": round(random.uniform(1.0, 2.0), 1),
        "tStyle": style == "tstyle",
        "rotation": 0.0,
        "ring": False,
        "ringRadius": 10.0,
        "ringThickness": 1.0,
        "alpha": random.randint(220, 255),
        "colorIdx": color_idx,
        "customColor": color_hex,
    }


def normalize_kb_combo(raw: str) -> str:
    """Normalize a keyboard/mouse combo string like 'shift + alt + z' -> 'Shift+Alt+Z'."""
    parts = [p.strip() for p in str(raw or "").split("+") if p.strip()]
    if not parts:
        return ""
    mods: list[str] = []
    keys: list[str] = []
    mod_canon = {"ctrl": "Ctrl", "control": "Ctrl", "shift": "Shift", "alt": "Alt"}
    mouse_canon = {
        "leftclick": "LeftClick",
        "lmb": "LeftClick",
        "rightclick": "RightClick",
        "rmb": "RightClick",
        "middleclick": "MiddleClick",
        "mmb": "MiddleClick",
        "mouse4": "Mouse4",
        "xbutton1": "Mouse4",
        "mouse5": "Mouse5",
        "xbutton2": "Mouse5",
    }
    for part in parts:
        low = part.lower()
        if low in mod_canon:
            canon = mod_canon[low]
            if canon not in mods:
                mods.append(canon)
        elif low in mouse_canon:
            canon = mouse_canon[low]
            if canon not in keys:
                keys.append(canon)
        elif low in _VK_MAP:
            canon = part.upper() if len(part) == 1 or low.startswith("f") else part.capitalize()
            if low.startswith("numpad"):
                canon = "Numpad" + low[6:]
            elif low == "pageup":
                canon = "PageUp"
            elif low == "pagedown":
                canon = "PageDown"
            elif low == "capslock":
                canon = "CapsLock"
            if canon not in keys:
                keys.append(canon)
    ordered_mods = [m for m in ("Ctrl", "Shift", "Alt") if m in mods]
    if not keys and not ordered_mods:
        return ""
    return "+".join(ordered_mods + keys[:1])


def parse_kb_combo(combo: str) -> frozenset[int]:
    """Convert normalized combo string into a frozenset of Win32 VK codes."""
    if not combo:
        return frozenset()
    vks: set[int] = set()
    for token in combo.split("+"):
        vk = _VK_MAP.get(token.strip().lower())
        if vk is not None:
            vks.add(vk)
    return frozenset(vks)


def normalize_pad_button(raw: str) -> str:
    clean = str(raw or "").strip().upper().replace(" ", "")
    return clean if clean in VALID_GAMEPAD_BUTTONS else ""


def default_hotkey_config() -> dict[str, Any]:
    return {
        "enabled": True,
        "toggle_overlay": {"kb": "Shift+Alt+Z", "pad": ""},
        "aim": {"action": "none", "kb": "RightClick", "pad": "LT"},
        "fire": {"action": "none", "kb": "LeftClick", "pad": "RT"},
        "reload": {"action": "none", "kb": "R", "pad": "X"},
        "randomize": {"action": "playable", "kb": "", "pad": ""},
        "quick_slots": [],
    }


def sanitize_hotkey_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = default_hotkey_config()
    if not isinstance(raw, dict):
        return base

    def _clean_binding(obj: Any, fallback: dict[str, Any], valid_actions: frozenset[str] | None = None) -> dict[str, Any]:
        src = obj if isinstance(obj, dict) else {}
        out: dict[str, Any] = {
            "kb": normalize_kb_combo(src.get("kb", fallback["kb"]) if "kb" in src else fallback["kb"]),
            "pad": normalize_pad_button(src.get("pad", fallback["pad"]) if "pad" in src else fallback["pad"]),
        }
        if valid_actions is not None:
            act = str(src.get("action", fallback["action"]) or fallback["action"]).strip().lower()
            out["action"] = act if act in valid_actions else fallback["action"]
        return out

    clean_slots: list[dict[str, Any]] = []
    for item in (raw.get("quick_slots") or [])[:MAX_QUICK_SLOTS]:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("crosshair_id") or "").strip()[:48]
        cname = str(item.get("crosshair_name") or "Прицел").strip()[:48] or "Прицел"
        settings = item.get("settings") if isinstance(item.get("settings"), dict) else {}
        clean_slots.append(
            {
                "id": str(item.get("id") or uuid.uuid4().hex[:10]).strip()[:24],
                "crosshair_id": cid,
                "crosshair_name": cname,
                "settings": dict(settings),
                "kb": normalize_kb_combo(str(item.get("kb") or "")),
                "pad": normalize_pad_button(str(item.get("pad") or "")),
            }
        )

    return {
        "enabled": bool(raw.get("enabled", base["enabled"])),
        "toggle_overlay": _clean_binding(raw.get("toggle_overlay"), base["toggle_overlay"]),
        "aim": _clean_binding(raw.get("aim"), base["aim"], VALID_AIM_ACTIONS),
        "fire": _clean_binding(raw.get("fire"), base["fire"], VALID_FIRE_ACTIONS),
        "reload": _clean_binding(raw.get("reload"), base["reload"], VALID_RELOAD_ACTIONS),
        "randomize": _clean_binding(raw.get("randomize"), base["randomize"], VALID_RANDOMIZE_ACTIONS),
        "quick_slots": clean_slots,
    }


# --- Optional Win32 + XInput hardware readers ---

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short

    class _XINPUT_GAMEPAD(ctypes.Structure):
        _fields_ = [
            ("wButtons", ctypes.c_ushort),
            ("bLeftTrigger", ctypes.c_ubyte),
            ("bRightTrigger", ctypes.c_ubyte),
            ("sThumbLX", ctypes.c_short),
            ("sThumbLY", ctypes.c_short),
            ("sThumbRX", ctypes.c_short),
            ("sThumbRY", ctypes.c_short),
        ]

    class _XINPUT_STATE(ctypes.Structure):
        _fields_ = [
            ("dwPacketNumber", ctypes.c_ulong),
            ("Gamepad", _XINPUT_GAMEPAD),
        ]

    _xinput: Any = None
    for _dll_name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
        try:
            _xinput = ctypes.WinDLL(_dll_name)
            _xinput.XInputGetState.argtypes = [ctypes.c_ulong, ctypes.POINTER(_XINPUT_STATE)]
            _xinput.XInputGetState.restype = ctypes.c_ulong
            break
        except OSError:
            continue
else:
    _user32 = None
    _xinput = None


def _is_vk_down(vk: int) -> bool:
    return bool(_user32 is not None and (_user32.GetAsyncKeyState(vk) & 0x8000))


def _read_pressed_vks(watch_vks: set[int]) -> set[int]:
    if _user32 is None or not watch_vks:
        return set()
    pressed: set[int] = set()

    # Check Left/Right modifier keys explicitly and suppress synthetic Ctrl injected by AltGr (RMENU)
    shift_down = _is_vk_down(_VK_LSHIFT) or _is_vk_down(_VK_RSHIFT) or _is_vk_down(0x10)
    lctrl_down = _is_vk_down(_VK_LCONTROL)
    rctrl_down = _is_vk_down(_VK_RCONTROL)
    lalt_down = _is_vk_down(_VK_LMENU)
    ralt_down = _is_vk_down(_VK_RMENU)
    alt_down = lalt_down or ralt_down or _is_vk_down(0x12)
    # Windows synthesizes LCONTROL whenever AltGr (RMENU) is pressed on international layouts
    is_altgr = ralt_down and lctrl_down and not rctrl_down
    ctrl_down = (rctrl_down or (lctrl_down and not is_altgr)) or (not is_altgr and _is_vk_down(0x11))

    if 0x10 in watch_vks and shift_down:
        pressed.add(0x10)
    if 0x11 in watch_vks and ctrl_down:
        pressed.add(0x11)
    if 0x12 in watch_vks and alt_down:
        pressed.add(0x12)

    for vk in watch_vks:
        if vk in _MODIFIER_VKS:
            continue
        if _is_vk_down(vk):
            pressed.add(vk)
    return pressed


_XINPUT_NEXT_RETRY_TS = 0.0
_XINPUT_BACKOFF_S = 1.5


def _read_pressed_gamepad() -> set[str]:
    global _XINPUT_NEXT_RETRY_TS
    if _xinput is None:
        return set()
    now = time.monotonic()
    if now < _XINPUT_NEXT_RETRY_TS:
        return set()
    state = _XINPUT_STATE()
    rc = _xinput.XInputGetState(0, ctypes.byref(state))
    if rc != 0:
        if rc == 1167:  # ERROR_DEVICE_NOT_CONNECTED
            _XINPUT_NEXT_RETRY_TS = now + _XINPUT_BACKOFF_S
        return set()
    gp = state.Gamepad
    pressed: set[str] = set()
    for name, mask in _XINPUT_BUTTON_MASKS.items():
        if gp.wButtons & mask:
            pressed.add(name)
    if gp.bLeftTrigger > 80:
        pressed.add("LT")
    if gp.bRightTrigger > 80:
        pressed.add("RT")
    return pressed


class CrosshairHotkeyService:
    """Background global hotkey service driving CrosshairOverlayManager."""

    def __init__(
        self,
        overlay: CrosshairOverlayManager,
        *,
        get_current_crosshair: Callable[[], dict[str, Any]],
        on_crosshair_switched: Callable[[dict[str, Any]], None] | None = None,
        initial_config: dict[str, Any] | None = None,
        poll_interval: float = 0.025,
    ) -> None:
        self._overlay = overlay
        self._get_current_crosshair = get_current_crosshair
        self._on_crosshair_switched = on_crosshair_switched
        self._poll_interval = max(0.008, float(poll_interval))
        self._idle_poll_interval = max(self._poll_interval, 0.045)
        self._lock = threading.RLock()
        self._config = sanitize_hotkey_config(initial_config)
        self._compiled_combos: dict[str, frozenset[int]] = {}
        self._watch_idle: tuple[set[int], bool] = (set(), False)
        self._watch_active: tuple[set[int], bool] = (set(), False)
        self._recompile_inputs()
        self._paused = False
        self._suppress_until = 0.0
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        # Native Win32 key/mouse capture state (reliable even when WebView2 intercepts XButton/Alt/F-keys)
        self._capturing = False
        self._capture_initial_down: set[int] = set()
        self._captured_combo: str | None = None

        # Edge-detection, dynamic state, and diagnostics
        self._prev_states: dict[str, bool] = {}
        self._last_trigger_ts: dict[str, float] = {}
        self._aim_toggled_hidden = False
        self._reload_hide_until = 0.0
        self._fire_override_rgb: tuple[int, int, int] | None = None
        self._last_event = ""
        self._last_event_ts = 0.0
        self._last_error = ""

    def get_config(self) -> dict[str, Any]:
        with self._lock:
            return sanitize_hotkey_config(self._config)

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            running = bool(self._thread and self._thread.is_alive())
            age = round(time.monotonic() - self._last_event_ts, 2) if self._last_event_ts > 0 else None
            integrity = get_process_integrity_level()
            return {
                "running": running,
                "enabled": bool(self._config.get("enabled", True)),
                "paused": self._paused,
                "capturing": self._capturing,
                "integrity_level": integrity,
                "is_low_integrity": is_low_integrity_process(),
                "last_event": self._last_event,
                "last_event_age_s": age,
                "last_error": self._last_error,
            }

    def update_config(self, raw_config: dict[str, Any]) -> dict[str, Any]:
        clean = sanitize_hotkey_config(raw_config)
        with self._lock:
            self._config = clean
            self._recompile_inputs()
            self._prev_states.clear()
            self._aim_toggled_hidden = False
            self._reload_hide_until = 0.0
            self._fire_override_rgb = None
            # Brief grace period so a key the user just bound doesn't immediately fire on release
            self._suppress_until = max(self._suppress_until, time.monotonic() + 0.35)
        if not clean["enabled"]:
            self._overlay.clear_runtime_effect()
        return self.get_config()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            was_paused = self._paused
            self._paused = bool(paused)
            if self._paused:
                self._prev_states.clear()
            elif was_paused:
                self._prev_states.clear()
                self._suppress_until = max(self._suppress_until, time.monotonic() + 0.35)

    def start_capture(self) -> dict[str, Any]:
        """Pause normal hotkey triggering and begin native Win32 key/mouse capture."""
        initial_down = _read_pressed_vks(set(_CAPTURE_TRIGGER_VKS) | {_VK_ESCAPE} | set(_MODIFIER_VKS))
        with self._lock:
            self._paused = True
            self._capturing = True
            self._captured_combo = None
            self._capture_initial_down = initial_down
            self._prev_states.clear()
        return {"capturing": True}

    def poll_capture(self) -> dict[str, Any]:
        """Return captured combo if a key/mouse press was detected natively."""
        with self._lock:
            combo = self._captured_combo
            capturing = self._capturing
            if combo is not None:
                self._captured_combo = None
                self._capturing = False
                self._paused = False
                self._prev_states.clear()
                self._suppress_until = max(self._suppress_until, time.monotonic() + 0.40)
            return {"capturing": capturing, "combo": combo}

    def stop_capture(self) -> dict[str, Any]:
        with self._lock:
            self._capturing = False
            self._captured_combo = None
            self._paused = False
            self._prev_states.clear()
            self._suppress_until = max(self._suppress_until, time.monotonic() + 0.35)
        return {"capturing": False}

    def _step_capture(self) -> None:
        watch = set(_CAPTURE_TRIGGER_VKS) | {_VK_ESCAPE} | set(_MODIFIER_VKS)
        pressed = _read_pressed_vks(watch)
        with self._lock:
            if not self._capturing:
                return
            # Remove keys from initial_down once released so re-pressing them counts
            self._capture_initial_down &= pressed
            newly_pressed = pressed - self._capture_initial_down

            if _VK_ESCAPE in newly_pressed:
                self._captured_combo = "__CANCEL__"
                self._capturing = False
                return

            trigger_vk = next((vk for vk in _CAPTURE_TRIGGER_VKS if vk in newly_pressed), None)
            if trigger_vk is None:
                return

            key_name = _VK_TO_NAME.get(trigger_vk, "")
            if not key_name:
                return

            is_mouse = trigger_vk <= 0x06
            parts: list[str] = []
            if not is_mouse:
                if 0x11 in pressed:
                    parts.append("Ctrl")
                if 0x10 in pressed:
                    parts.append("Shift")
                if 0x12 in pressed:
                    parts.append("Alt")
            parts.append(key_name)
            self._captured_combo = normalize_kb_combo("+".join(parts))
            self._capturing = False

    def start(self) -> None:
        if sys.platform != "win32":
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="GameEditHotkeys",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            t = self._thread
            self._thread = None
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)
        self._overlay.clear_runtime_effect()

    def _recompile_inputs(self) -> None:
        """Pre-compile VK combos and idle/active watch sets so the polling loop does zero parsing."""
        cfg = self._config
        combos: dict[str, frozenset[int]] = {}
        idle_vks: set[int] = set()
        idle_pad = False
        active_vks: set[int] = set()
        active_pad = False

        def _add_entry(key: str, entry: dict[str, Any], *, active_only: bool) -> None:
            nonlocal idle_pad, active_pad
            vks = parse_kb_combo(entry.get("kb", ""))
            combos[key] = vks
            has_pad = bool(entry.get("pad"))
            active_vks.update(vks)
            if has_pad:
                active_pad = True
            if not active_only:
                idle_vks.update(vks)
                if has_pad:
                    idle_pad = True

        _add_entry("toggle_overlay", cfg["toggle_overlay"], active_only=False)
        _add_entry("randomize", cfg["randomize"], active_only=False)
        for slot in cfg["quick_slots"]:
            _add_entry(f"slot:{slot['id']}", slot, active_only=False)

        for dyn_key in ("aim", "fire", "reload"):
            entry = cfg[dyn_key]
            if entry.get("action", "none") != "none":
                _add_entry(dyn_key, entry, active_only=True)
            else:
                combos[dyn_key] = frozenset()

        if idle_vks:
            idle_vks |= set(_MODIFIER_VKS)
        if active_vks:
            active_vks |= set(_MODIFIER_VKS)

        self._compiled_combos = combos
        self._watch_idle = (idle_vks, idle_pad)
        self._watch_active = (active_vks, active_pad)

    def _overlay_is_active(self) -> bool:
        val = getattr(self._overlay, "is_active", None)
        if val is not None:
            return bool(val)
        return bool(self._overlay.get_state().get("active"))

    def _collect_watched_inputs(self, cfg: dict[str, Any]) -> tuple[set[int], bool]:
        if cfg is self._config:
            return self._watch_active if self._overlay_is_active() else self._watch_idle
        vks: set[int] = set()
        watch_pad = False
        entries: list[dict[str, Any]] = [
            cfg["toggle_overlay"],
            cfg["randomize"],
            *cfg["quick_slots"],
        ]
        if self._overlay_is_active():
            for dyn_key in ("aim", "fire", "reload"):
                if cfg[dyn_key].get("action", "none") != "none":
                    entries.append(cfg[dyn_key])
        for entry in entries:
            vks |= parse_kb_combo(entry.get("kb", ""))
            if entry.get("pad"):
                watch_pad = True
        if vks:
            vks |= set(_MODIFIER_VKS)
        return vks, watch_pad

    @staticmethod
    def _is_binding_down(
        entry: dict[str, Any],
        pressed_vks: set[int],
        pressed_pad: set[str],
        *,
        strict_modifiers: bool = True,
        combo_vks: frozenset[int] | None = None,
    ) -> bool:
        pad_btn = entry.get("pad", "")
        if pad_btn and pad_btn in pressed_pad:
            return True
        resolved_vks = combo_vks if combo_vks is not None else parse_kb_combo(entry.get("kb", ""))
        if not resolved_vks:
            return False
        if not resolved_vks.issubset(pressed_vks):
            return False
        if strict_modifiers:
            required_mods = resolved_vks & _MODIFIER_VKS
            active_mods = pressed_vks & _MODIFIER_VKS
            is_mouse_only = all(vk <= 0x06 for vk in resolved_vks)
            is_fn_only = not required_mods and all(vk in _FUNCTION_VKS for vk in resolved_vks)
            if is_mouse_only or is_fn_only:
                # Mouse buttons and F1-F12 work even while sprinting (Shift) or crouching (Ctrl) in games
                return True
            if required_mods:
                if active_mods != required_mods:
                    return False
            else:
                # Plain single-key binds allow Shift (walking/sprinting), only reject Ctrl/Alt combos
                if active_mods & {0x11, 0x12}:
                    return False
        return True

    def _rising_edge(self, key: str, is_down: bool, now: float, debounce_s: float = 0.22) -> bool:
        was_down = self._prev_states.get(key, False)
        self._prev_states[key] = is_down
        if is_down and not was_down:
            if (now - self._last_trigger_ts.get(key, 0.0)) >= debounce_s:
                self._last_trigger_ts[key] = now
                return True
        return False

    def poll_once(
        self,
        pressed_vks: set[int],
        pressed_pad: set[str],
        now: float | None = None,
    ) -> list[str]:
        """Process one snapshot of pressed keys/gamepad buttons. Returns list of triggered event IDs."""
        ts = float(now if now is not None else time.monotonic())
        with self._lock:
            if self._paused or not self._config.get("enabled", True):
                return []
            if now is None and ts < self._suppress_until:
                return []
            cfg = self._config
            combos = self._compiled_combos

        events: list[str] = []

        # 1. Global Overlay Toggle
        toggle_down = self._is_binding_down(
            cfg["toggle_overlay"], pressed_vks, pressed_pad, combo_vks=combos.get("toggle_overlay")
        )
        if self._rising_edge("toggle_overlay", toggle_down, ts):
            cur = self._get_current_crosshair()
            payload = crosshair_settings_to_overlay_payload(cur)
            self._aim_toggled_hidden = False
            self._reload_hide_until = 0.0
            self._fire_override_rgb = None
            self._overlay.toggle(payload)
            events.append("toggle_overlay")

        # 2. Fun Randomizer Hotkey
        rand_entry = cfg["randomize"]
        if rand_entry.get("kb") or rand_entry.get("pad"):
            rand_down = self._is_binding_down(
                rand_entry, pressed_vks, pressed_pad, combo_vks=combos.get("randomize")
            )
            if self._rising_edge("randomize", rand_down, ts):
                cur = dict(self._get_current_crosshair())
                cur.update(generate_random_crosshair(rand_entry.get("action", "playable")))
                self._fire_override_rgb = None
                if self._on_crosshair_switched:
                    self._on_crosshair_switched(cur)
                payload = crosshair_settings_to_overlay_payload(cur)
                if self._overlay_is_active():
                    self._overlay.update(payload)
                else:
                    self._overlay.start(payload)
                events.append("randomize")

        # 3. Quick-Access Crosshair Slots
        for slot in cfg["quick_slots"]:
            if not slot.get("kb") and not slot.get("pad"):
                continue
            slot_key = f"slot:{slot['id']}"
            slot_down = self._is_binding_down(
                slot, pressed_vks, pressed_pad, combo_vks=combos.get(slot_key)
            )
            if self._rising_edge(slot_key, slot_down, ts):
                cur = dict(self._get_current_crosshair())
                cur.update(slot.get("settings") or {})
                self._fire_override_rgb = None
                if self._on_crosshair_switched:
                    self._on_crosshair_switched(cur)
                payload = crosshair_settings_to_overlay_payload(cur)
                if self._overlay_is_active():
                    self._overlay.update(payload)
                else:
                    self._overlay.start(payload)
                events.append(slot_key)

        # 4. Dynamic Runtime Modifiers (only relevant while overlay is active)
        if not self._overlay_is_active():
            if events:
                with self._lock:
                    self._last_event = events[-1]
                    self._last_event_ts = ts
            return events

        hidden = False
        alpha_scale = 1.0
        gap_delta = 0.0

        # Aim (ADS)
        aim_cfg = cfg["aim"]
        aim_act = aim_cfg.get("action", "none")
        if aim_act != "none":
            aim_down = self._is_binding_down(
                aim_cfg, pressed_vks, pressed_pad, strict_modifiers=False, combo_vks=combos.get("aim")
            )
            if aim_act == "hide_hold" and aim_down:
                hidden = True
            elif aim_act == "show_hold" and not aim_down:
                hidden = True
            elif aim_act == "dim_hold" and aim_down:
                alpha_scale = min(alpha_scale, 0.30)
            elif aim_act == "toggle_hide":
                if self._rising_edge("aim_toggle", aim_down, ts):
                    self._aim_toggled_hidden = not self._aim_toggled_hidden
                    events.append("aim_toggle")
                if self._aim_toggled_hidden:
                    hidden = True

        # Fire
        fire_cfg = cfg["fire"]
        fire_act = fire_cfg.get("action", "none")
        if fire_act != "none":
            fire_down = self._is_binding_down(
                fire_cfg, pressed_vks, pressed_pad, strict_modifiers=False, combo_vks=combos.get("fire")
            )
            if fire_act == "hide_hold" and fire_down:
                hidden = True
            elif fire_act == "show_hold" and not fire_down:
                hidden = True
            elif fire_act == "expand_hold" and fire_down:
                gap_delta += 3.0
            elif fire_act == "random_color":
                if self._rising_edge("fire_rand_color", fire_down, ts, debounce_s=0.06):
                    self._fire_override_rgb = random.choice(
                        [
                            (34, 255, 85),
                            (0, 240, 255),
                            (255, 230, 0),
                            (255, 51, 170),
                            (255, 51, 51),
                            (168, 85, 247),
                            (255, 130, 0),
                        ]
                    )
                    events.append("fire_random_color")

        # Reload
        reload_cfg = cfg["reload"]
        reload_act = reload_cfg.get("action", "none")
        if reload_act != "none":
            reload_down = self._is_binding_down(
                reload_cfg, pressed_vks, pressed_pad, strict_modifiers=False, combo_vks=combos.get("reload")
            )
            if reload_act == "hide_hold" and reload_down:
                hidden = True
            elif reload_act == "hide_2s":
                if self._rising_edge("reload_hide_2s", reload_down, ts):
                    self._reload_hide_until = ts + 2.0
                    events.append("reload_hide_2s")
                if ts < self._reload_hide_until:
                    hidden = True

        self._overlay.set_runtime_effect(
            hidden=hidden,
            alpha_scale=alpha_scale,
            gap_delta=gap_delta,
            override_rgb=self._fire_override_rgb if fire_act == "random_color" else None,
        )
        if events:
            with self._lock:
                self._last_event = events[-1]
                self._last_event_ts = ts
        return events

    def _run_loop(self) -> None:
        while True:
            with self._lock:
                capturing = self._capturing
                paused = self._paused
                enabled = bool(self._config.get("enabled", True))
                ov_active = self._overlay_is_active()
                watch_pair = self._watch_active if ov_active else self._watch_idle
            if capturing:
                wait_s = 0.012
            elif paused or not enabled or (not watch_pair[0] and not watch_pair[1]):
                wait_s = 0.25
            else:
                wait_s = self._poll_interval if ov_active else self._idle_poll_interval
            if self._stop_event.wait(wait_s):
                break
            try:
                if capturing:
                    self._step_capture()
                    continue
                if paused or not enabled:
                    continue
                watch_vks, watch_pad = watch_pair
                if not watch_vks and not watch_pad:
                    continue
                pressed_vks = _read_pressed_vks(watch_vks)
                pressed_pad = _read_pressed_gamepad() if watch_pad else set()
                self.poll_once(pressed_vks, pressed_pad)
            except Exception as exc:
                # Never crash background hotkey thread, but record diagnostic error
                with self._lock:
                    self._last_error = str(exc)
                continue
