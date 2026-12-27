"""RivaTuner Statistics Server (RTSS) Shared Memory v2 OSD bridge for Windows.

Communicates exclusively via RTSS's official `RTSSSharedMemoryV2` named file mapping
(zero DLL injection by GameEdit — RTSS's own signed, anti-cheat-whitelisted renderer
draws the formatted OSD directly inside Exclusive Fullscreen DX9/DX11/DX12/Vulkan/OpenGL
games as well as Borderless windows).

Also reads live hooked-application telemetry from `RTSS_SHARED_MEMORY::arrApp` so
GameEdit knows which processes RTSS is actively hooking and can display exact FPS /
frametime / 3D API tags even when running without Administrator (ETW) privileges.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import struct
import subprocess
import sys
import time
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

# Official RTSS Shared Memory v2 constants (from RTSSSharedMemory.h)
RTSS_SHARED_MEMORY_NAME = "RTSSSharedMemoryV2"
RTSS_SIGNATURE = 0x52545353  # 'RTSS'
RTSS_SIGNATURE_DEAD = 0x0000DEAD
RTSS_MIN_VERSION = 0x00020000  # v2.0
RTSS_VER_EXTENDED_TEXT = 0x00020007  # v2.7 (szOSDEx[4096])
RTSS_VER_FORMAT_TAGS = 0x0002000B  # v2.11 (<C0=...>, <P0>, <A0=...>, <S0=...>)
RTSS_VER_EMBEDDED_OBJ = 0x0002000C  # v2.12 (buffer[262144] + <OBJ=...>)
RTSS_VER_BUSY_LOCK = 0x0002000E  # v2.14 (dwBusy)
RTSS_VER_API_ENUM_V210 = 0x0002000A  # v2.10 (APPFLAG_D3D11=7, D3D12=8, VULKAN=10)

RTSS_OSD_OWNER = "GameEdit"
RTSS_OSD_SZ_SIZE = 256
RTSS_OSD_OWNER_OFFSET = 256
RTSS_OSD_OWNER_SIZE = 256
RTSS_OSD_EX_OFFSET = 512
RTSS_OSD_EX_SIZE = 4096
RTSS_OSD_BUFFER_OFFSET = 512 + 4096  # 4608 (0x1200)
RTSS_OSD_BUFFER_SIZE = 262144

RTSS_GRAPH_SIGNATURE = 0x47523030  # 'GR00'
RTSS_GRAPH_FLAG_FILLED = 1

_FILE_MAP_ALL_ACCESS = 0x000F001F
_FILE_MAP_READ = 0x00000004

_STICKY_POSITION_TAGS: dict[str, str] = {
    "top_left": "<P0>",
    "top_center": "<P1>",
    "top_right": "<P2>",
    "bottom_left": "<P6>",
    "bottom_center": "<P7>",
    "bottom_right": "<P8>",
}

_API_V210_MAP: dict[int, str] = {
    1: "OGL",
    2: "DD",
    3: "DX8",
    4: "DX9",
    5: "DX9",
    6: "DX10",
    7: "DX11",
    8: "DX12",
    9: "DX12",
    10: "VK",
}

# VPN clients, Electron/Flutter utilities, and overlay helpers RTSS should never hook or treat as games
RTSS_EXCLUDED_NON_GAME_EXES: tuple[str, ...] = (
    "Hiddify.exe",
    "Happ.exe",
    "GameEdit.exe",
    "v2rayN.exe",
    "nekoray.exe",
    "nekobox.exe",
    "AmneziaVPN.exe",
    "clash-verge.exe",
    "FlClash.exe",
    "Outline.exe",
    "wireguard.exe",
    "openvpn-gui.exe",
    "ProtonVPN.exe",
    "Mullvad VPN.exe",
    "Windscribe.exe",
    "AdGuardVPN.exe",
)

_RTSS_IGNORED_EXES_LOWER: frozenset[str] = frozenset(
    {exe.lower() for exe in RTSS_EXCLUDED_NON_GAME_EXES}
    | {
        "gameoverlayui.exe",
        "gameoverlayui64.exe",
        "steamwebhelper.exe",
        "discord.exe",
        "telegram.exe",
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "opera.exe",
        "opera_gx.exe",
        "brave.exe",
        "explorer.exe",
        "dwm.exe",
    }
)

# Per-game RTSS renderer compatibility overrides (matches official RTSS ProfileTemplates workarounds)
# PUBG (TslGame.exe) exposes a secondary D3D10 interface via CoherentUI/DXGI; disabling the D3D10
# renderer forces RTSS onto the real D3D11 backbuffer so the OSD is actually visible in Fullscreen.
RTSS_GAME_PROFILE_OVERRIDES: dict[str, str] = {
    "TslGame.exe": (
        "[Hooking]\n"
        "D3D1xDevicePriority\t= 1\n\n"
        "[RendererDirect3D10]\n"
        "Enable\t\t\t= 0\n\n"
        "[OSD]\n"
        "EnableOSD\t\t= 1\n"
    ),
}

if sys.platform == "win32":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenFileMappingW.restype = wintypes.HANDLE
    _k32.MapViewOfFile.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_size_t,
    ]
    _k32.MapViewOfFile.restype = ctypes.c_void_p
    _k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    _k32.UnmapViewOfFile.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.GetTickCount.argtypes = []
    _k32.GetTickCount.restype = wintypes.DWORD

    class _RTSSHeader(ctypes.Structure):
        _fields_ = [
            ("dwSignature", wintypes.DWORD),
            ("dwVersion", wintypes.DWORD),
            ("dwAppEntrySize", wintypes.DWORD),
            ("dwAppArrOffset", wintypes.DWORD),
            ("dwAppArrSize", wintypes.DWORD),
            ("dwOSDEntrySize", wintypes.DWORD),
            ("dwOSDArrOffset", wintypes.DWORD),
            ("dwOSDArrSize", wintypes.DWORD),
            ("dwOSDFrame", wintypes.DWORD),
            ("dwBusy", ctypes.c_long),
        ]

    class _RTSSAppEntryPrefix(ctypes.Structure):
        """Prefix of RTSS_SHARED_MEMORY_APP_ENTRY containing ID, name, flags, and FPS."""

        _fields_ = [
            ("dwProcessID", wintypes.DWORD),
            ("szName", ctypes.c_char * 260),
            ("dwFlags", wintypes.DWORD),
            ("dwTime0", wintypes.DWORD),
            ("dwTime1", wintypes.DWORD),
            ("dwFrames", wintypes.DWORD),
            ("dwFrameTime", wintypes.DWORD),
        ]
else:
    _k32 = None  # type: ignore[assignment]


def _format_version(version_raw: int) -> str:
    if not version_raw:
        return ""
    major = (version_raw >> 16) & 0xFFFF
    minor = version_raw & 0xFFFF
    return f"{major}.{minor}"


def _decode_rtss_api(dw_flags: int, version_raw: int) -> str:
    if version_raw >= RTSS_VER_API_ENUM_V210:
        return _API_V210_MAP.get(dw_flags & 0xFFFF, "3D")
    # Legacy v2.9 and older bitmask flags
    if dw_flags & 0x01000000:
        return "DX11"
    if dw_flags & 0x00100000:
        return "DX10"
    if dw_flags & 0x00010000:
        return "OGL"
    if dw_flags & 0x00003000:
        return "DX9"
    return "3D"


def _hex6(color: str, fallback: str = "FFFFFF") -> str:
    clean = str(color or "").strip().lstrip("#").upper()
    if len(clean) == 6 and all(ch in "0123456789ABCDEF" for ch in clean):
        return clean
    return fallback


def _sanitize_rtss_text(text: str) -> str:
    """Convert text to clean CP1252-compatible string without breaking RTSS tags."""
    s = str(text or "")
    # Replace unicode bullet/glyphs not present in RTSS ANSI bitmap font
    s = s.replace("●", "*").replace("•", "*").replace("—", "-").replace("–", "-")
    # Escape angle brackets in raw values so they are never misinterpreted as RTSS tags
    s = s.replace("<", "(").replace(">", ")")
    return s


def encode_rtss_bytes(text: str, max_bytes: int) -> bytes:
    """Encode formatted RTSS OSD string to null-terminated CP1252 bytes within `max_bytes`."""
    if max_bytes <= 1:
        return b"\x00"
    raw = text.encode("cp1252", errors="replace")
    if len(raw) >= max_bytes:
        raw = raw[: max_bytes - 1]
    return raw + b"\x00"


def format_rtss_osd_text(
    lines: list[tuple[str, str, str]],
    palette: dict[str, str],
    *,
    layout: str = "vertical",
    position: str = "top_left",
    scale: float = 1.0,
    use_format_tags: bool = True,
    use_sticky_position: bool = True,
    embed_graph_offset: int | None = None,
) -> str:
    """Format GameEdit OSD lines into RTSS v2.11+ hypertext (or plain fallback)."""
    if not lines:
        return ""

    if not use_format_tags:
        if layout == "horizontal":
            return " | ".join(
                f"{_sanitize_rtss_text(lbl)} {_sanitize_rtss_text(val)}" for lbl, val, _ in lines
            )
        return "\n".join(
            f"{_sanitize_rtss_text(lbl):<7} {_sanitize_rtss_text(val)}" for lbl, val, _ in lines
        )

    # Color table matching GameEdit's OSD_PALETTE
    # C0=accent, C1=fps, C2=frametime, C3=gpu, C4=cpu, C5=ram, C6=muted/graph, C7=spike
    color_defs = [
        ("accent", "F59E0B"),
        ("fps", "FEF08A"),
        ("frametime", "FED7AA"),
        ("gpu", "38BDF8"),
        ("cpu", "4ADE80"),
        ("ram", "C084FC"),
        ("muted", "E2E8F0"),
        ("spike", "FB7185"),
    ]
    tone_to_idx = {
        "accent": 0,
        "fps": 1,
        "frametime": 2,
        "gpu": 3,
        "cpu": 4,
        "ram": 5,
        "muted": 6,
        "graph": 3,
        "spike": 7,
    }

    parts: list[str] = []
    if use_sticky_position:
        pos_tag = _STICKY_POSITION_TAGS.get(position, "<P0>")
        parts.append(f"{pos_tag}<L0>")

    for idx, (key, fb) in enumerate(color_defs):
        parts.append(f"<C{idx}={_hex6(palette.get(key, ''), fb)}>")

    size_pct = int(round(max(75.0, min(180.0, float(scale or 1.0) * 100.0))))
    has_size = abs(size_pct - 100) >= 4
    if has_size:
        parts.append(f"<S0={size_pct}>")

    if layout == "horizontal":
        row_chunks: list[str] = []
        for idx, (lbl, val, tone) in enumerate(lines):
            if idx > 0:
                row_chunks.append("<C6> | <C>")
            lbl_s = _sanitize_rtss_text(lbl)
            val_s = _sanitize_rtss_text(val)
            val_ci = tone_to_idx.get(tone, 1)
            lbl_ci = val_ci if tone in ("gpu", "cpu", "ram", "spike") else 0
            row_chunks.append(f"<C{lbl_ci}>{lbl_s}<C> <C{val_ci}>{val_s}<C>")
        body = "".join(row_chunks)
    else:
        max_lbl = max((len(_sanitize_rtss_text(lbl)) for lbl, _, _ in lines), default=4)
        col_w = max(5, min(11, max_lbl + 2))
        parts.append(f"<A0={col_w}>")
        row_lines: list[str] = []
        for lbl, val, tone in lines:
            lbl_s = _sanitize_rtss_text(lbl)
            val_s = _sanitize_rtss_text(val)
            val_ci = tone_to_idx.get(tone, 1)
            lbl_ci = val_ci if tone in ("gpu", "cpu", "ram", "spike") else 0
            row_lines.append(f"<C{lbl_ci}><A0>{lbl_s}<A><C><C{val_ci}>{val_s}<C>")
        body = "\n".join(row_lines)

    if has_size:
        body = f"<S0>{body}<S>"
    parts.append(body)

    if embed_graph_offset is not None and embed_graph_offset >= 0:
        parts.append(f"\n<C3><OBJ={embed_graph_offset:08X}><C>")

    return "".join(parts)


def pack_rtss_graph_object(
    samples: list[float],
    *,
    width_chars: int = -26,
    height_chars: int = -3,
    margin_px: int = 1,
    filled: bool = False,
) -> bytes:
    """Pack a `RTSS_EMBEDDED_OBJECT_GRAPH` binary payload for `entry.buffer`."""
    clean = [float(v) for v in samples if 0.1 <= float(v) <= 500.0][-128:]
    if len(clean) < 2:
        return b""
    max_ms = max(35.0, min(120.0, max(clean) * 1.15))
    count = len(clean)
    header_size = 36  # RTSS_EMBEDDED_OBJECT (20) + dwFlags,fltMin,fltMax,dwDataCount (16)
    total_size = header_size + count * 4
    flags = RTSS_GRAPH_FLAG_FILLED if filled else 0
    head = struct.pack(
        "<IIiiiIffI",
        RTSS_GRAPH_SIGNATURE,
        total_size,
        int(width_chars),
        int(height_chars),
        int(margin_px),
        flags,
        0.0,
        float(max_ms),
        count,
    )
    body = struct.pack(f"<{count}f", *clean)
    return head + body


def find_rtss_executable() -> str:
    """Locate installed `RTSS.exe` via Windows registry or standard install directories."""
    if sys.platform != "win32":
        return ""

    candidates: list[str] = []
    if winreg is not None:
        reg_paths = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Unwinder\RTSS"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Unwinder\RTSS"),
        )
        for root, subkey in reg_paths:
            try:
                with winreg.OpenKey(root, subkey) as k:
                    val = str(winreg.QueryValueEx(k, "InstallPath")[0] or "").strip().strip('"')
                    if val:
                        candidates.append(val)
                        if os.path.isdir(val):
                            candidates.append(os.path.join(val, "RTSS.exe"))
            except OSError:
                continue

    for env_var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_var, "")
        if base:
            candidates.append(os.path.join(base, "RivaTuner Statistics Server", "RTSS.exe"))

    seen: set[str] = set()
    for path in candidates:
        norm = os.path.normpath(path)
        low = norm.lower()
        if low in seen:
            continue
        seen.add(low)
        if os.path.isfile(norm) and low.endswith(".exe"):
            return norm
    return ""


def _open_rtss_mapping(*, write: bool = False) -> tuple[Any, int] | tuple[None, int]:
    """Open and map `RTSSSharedMemoryV2`; caller must close via `_close_rtss_mapping`."""
    if sys.platform != "win32" or _k32 is None:
        return None, 0
    access = _FILE_MAP_ALL_ACCESS if write else _FILE_MAP_READ
    h_map = _k32.OpenFileMappingW(access, False, RTSS_SHARED_MEMORY_NAME)
    if not h_map:
        return None, 0
    addr = _k32.MapViewOfFile(h_map, access, 0, 0, 0)
    if not addr:
        _k32.CloseHandle(h_map)
        return None, 0
    return h_map, int(addr)


def _close_rtss_mapping(h_map: Any, addr: int) -> None:
    if sys.platform != "win32" or _k32 is None:
        return
    if addr:
        try:
            _k32.UnmapViewOfFile(ctypes.c_void_p(addr))
        except Exception:
            pass
    if h_map:
        try:
            _k32.CloseHandle(h_map)
        except Exception:
            pass


def _read_header(addr: int) -> _RTSSHeader | None:
    if not addr:
        return None
    hdr = _RTSSHeader.from_address(addr)
    if int(hdr.dwSignature) != RTSS_SIGNATURE or int(hdr.dwVersion) < RTSS_MIN_VERSION:
        return None
    if int(hdr.dwOSDArrOffset) == 0 or int(hdr.dwOSDEntrySize) < 512 or not (1 <= int(hdr.dwOSDArrSize) <= 64):
        return None
    return hdr


def _read_cstr(addr: int, max_len: int) -> bytes:
    raw = ctypes.string_at(addr, max_len)
    nul = raw.find(b"\x00")
    return raw[:nul] if nul >= 0 else raw


def get_rtss_status() -> dict[str, Any]:
    """Inspect RTSS installation and live `RTSSSharedMemoryV2` connectivity."""
    install_path = find_rtss_executable()
    status: dict[str, Any] = {
        "installed": bool(install_path),
        "install_path": install_path,
        "running": False,
        "shared_memory_version": "",
        "version_raw": 0,
        "osd_clients": 0,
        "slot_claimed": False,
        "hooked_apps": 0,
    }
    if sys.platform != "win32":
        return status

    h_map, addr = _open_rtss_mapping(write=False)
    if not h_map or not addr:
        return status
    try:
        hdr = _read_header(addr)
        if hdr is None:
            return status
        ver = int(hdr.dwVersion)
        osd_offset = int(hdr.dwOSDArrOffset)
        osd_size = int(hdr.dwOSDEntrySize)
        osd_count = min(int(hdr.dwOSDArrSize), 64)
        clients = 0
        claimed = False
        owner_bytes = RTSS_OSD_OWNER.encode("ascii")
        for idx in range(osd_count):
            entry_addr = addr + osd_offset + idx * osd_size
            owner = _read_cstr(entry_addr + RTSS_OSD_OWNER_OFFSET, RTSS_OSD_OWNER_SIZE)
            if owner:
                clients += 1
                if owner == owner_bytes:
                    claimed = True

        # Count live hooked 3D apps updated in the last 3 seconds
        hooked = 0
        app_offset = int(hdr.dwAppArrOffset)
        app_size = int(hdr.dwAppEntrySize)
        app_count = min(int(hdr.dwAppArrSize), 256)
        if app_offset > 0 and app_size >= ctypes.sizeof(_RTSSAppEntryPrefix):
            now_tick = int(_k32.GetTickCount())
            for idx in range(app_count):
                app = _RTSSAppEntryPrefix.from_address(addr + app_offset + idx * app_size)
                pid = int(app.dwProcessID)
                t1 = int(app.dwTime1)
                if pid > 0 and t1 > 0 and ((now_tick - t1) & 0xFFFFFFFF) < 3000:
                    hooked += 1

        status.update(
            {
                "running": True,
                "shared_memory_version": _format_version(ver),
                "version_raw": ver,
                "osd_clients": clients,
                "slot_claimed": claimed,
                "hooked_apps": hooked,
            }
        )
    finally:
        _close_rtss_mapping(h_map, addr)
    return status


def trigger_rtss_profile_reload(install_exe: str = "") -> bool:
    """Invoke RTSS's official `UpdateProfiles()` export in `RTSSHooks64.dll` (or `RTSSHooks.dll`)."""
    if sys.platform != "win32":
        return False
    exe = install_exe or find_rtss_executable()
    if not exe:
        return False
    rtss_dir = os.path.dirname(exe)
    is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
    dll_names = ("RTSSHooks64.dll", "RTSSHooks.dll") if is_64 else ("RTSSHooks.dll",)
    for name in dll_names:
        dll_path = os.path.join(rtss_dir, name)
        if not os.path.isfile(dll_path):
            continue
        try:
            lib = ctypes.CDLL(dll_path)
            fn = getattr(lib, "UpdateProfiles", None)
            if fn is not None:
                fn.argtypes = []
                fn.restype = None
                fn()
                return True
        except OSError:
            continue
    return False


def ensure_rtss_profiles(*, install_exe: str = "", reload_now: bool = True) -> dict[str, Any]:
    """Ensure RTSS excludes VPN/utility apps (e.g. Hiddify, Happ) and fixes PUBG DX11 OSD rendering.

    Writes minimal `.cfg` files into `<RTSS>\\Profiles` only when missing (never clobbering
    custom user profiles) and triggers `UpdateProfiles()` when any profile was created.
    """
    result: dict[str, Any] = {"written": [], "profiles_dir": "", "reloaded": False}
    if sys.platform != "win32":
        return result
    exe = install_exe or find_rtss_executable()
    if not exe:
        return result
    profiles_dir = os.path.join(os.path.dirname(exe), "Profiles")
    result["profiles_dir"] = profiles_dir
    try:
        os.makedirs(profiles_dir, exist_ok=True)
    except OSError:
        return result

    desired: dict[str, str] = {
        f"{app_exe}.cfg": "[Hooking]\nEnableHooking\t\t= 0\n\n[OSD]\nEnableOSD\t\t= 0\n"
        for app_exe in RTSS_EXCLUDED_NON_GAME_EXES
    }
    for game_exe, cfg_body in RTSS_GAME_PROFILE_OVERRIDES.items():
        desired[f"{game_exe}.cfg"] = cfg_body

    written: list[str] = []
    for filename, content in desired.items():
        target = os.path.join(profiles_dir, filename)
        if os.path.exists(target):
            continue
        try:
            with open(target, "w", encoding="ascii", newline="\r\n") as fh:
                fh.write(content)
            written.append(filename)
        except OSError:
            continue

    result["written"] = written
    if written and reload_now:
        result["reloaded"] = trigger_rtss_profile_reload(exe)
    return result


def launch_rtss(*, wait_sec: float = 4.0) -> dict[str, Any]:
    """Ensure RTSS compatibility profiles and launch RTSS in the background if not running."""
    cur = get_rtss_status()
    if cur["installed"]:
        ensure_rtss_profiles(install_exe=cur["install_path"], reload_now=cur["running"])
    if cur["running"]:
        return {**cur, "launched": False}
    exe = cur["install_path"]
    if not exe or sys.platform != "win32":
        return {**cur, "launched": False, "error": "RTSS не установлен на этом ПК."}

    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            [exe],
            cwd=os.path.dirname(exe),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except OSError as exc:
        return {**cur, "launched": False, "error": f"Не удалось запустить RTSS: {exc}"}

    deadline = time.monotonic() + max(0.5, float(wait_sec))
    while time.monotonic() < deadline:
        st = get_rtss_status()
        if st["running"]:
            return {**st, "launched": True}
        time.sleep(0.15)
    return {**get_rtss_status(), "launched": True}


def read_rtss_hooked_apps(
    *,
    preferred_pid: int | None = None,
    preferred_exe: str = "",
    stale_ms: int = 2500,
) -> dict[str, Any]:
    """Read active 3D games currently hooked by RTSS (excluding VPN/browser/overlay utilities)."""
    result: dict[str, Any] = {
        "running": False,
        "hooked_pids": set(),
        "pid_to_exe": {},
        "active_app": None,
    }
    if sys.platform != "win32" or _k32 is None:
        return result

    h_map, addr = _open_rtss_mapping(write=False)
    if not h_map or not addr:
        return result
    try:
        hdr = _read_header(addr)
        if hdr is None:
            return result
        result["running"] = True
        ver = int(hdr.dwVersion)
        app_offset = int(hdr.dwAppArrOffset)
        app_size = int(hdr.dwAppEntrySize)
        app_count = min(int(hdr.dwAppArrSize), 256)
        if app_offset == 0 or app_size < ctypes.sizeof(_RTSSAppEntryPrefix):
            return result

        now_tick = int(_k32.GetTickCount())
        pref_exe_low = str(preferred_exe or "").strip().lower()
        best_match: dict[str, Any] | None = None
        fallback_recent: dict[str, Any] | None = None
        best_age = stale_ms + 1

        for idx in range(app_count):
            app = _RTSSAppEntryPrefix.from_address(addr + app_offset + idx * app_size)
            pid = int(app.dwProcessID)
            if pid <= 0:
                continue
            t0 = int(app.dwTime0)
            t1 = int(app.dwTime1)
            if t1 == 0:
                continue
            age = (now_tick - t1) & 0xFFFFFFFF
            if age > stale_ms:
                continue

            raw_name = bytes(app.szName).split(b"\x00", 1)[0].decode("mbcs", errors="ignore").strip()
            exe_name = os.path.basename(raw_name)
            exe_low = exe_name.lower()

            # Ignore VPN clients, browsers, and helper overlays unless explicitly requested by user
            if exe_low in _RTSS_IGNORED_EXES_LOWER and exe_low != pref_exe_low:
                continue

            result["hooked_pids"].add(pid)
            if exe_name:
                result["pid_to_exe"][pid] = exe_name

            dt_ms = (t1 - t0) & 0xFFFFFFFF
            frames = int(app.dwFrames)
            ft_us = int(app.dwFrameTime)

            fps = 0.0
            if dt_ms > 0 and frames > 0:
                fps = round((1000.0 * frames) / dt_ms, 1)
            elif ft_us > 0:
                fps = round(1_000_000.0 / ft_us, 1)

            frametime_ms = round(ft_us / 1000.0, 2) if ft_us > 0 else (round(1000.0 / fps, 2) if fps > 0 else 0.0)
            api_name = _decode_rtss_api(int(app.dwFlags), ver)

            item = {
                "pid": pid,
                "process_name": exe_name,
                "fps": fps,
                "frametime_ms": frametime_ms,
                "api_name": api_name,
                "age_ms": age,
            }

            if preferred_pid and pid == preferred_pid:
                best_match = item
            elif pref_exe_low and exe_low == pref_exe_low and best_match is None:
                best_match = item
            if age < best_age:
                best_age = age
                fallback_recent = item

        result["active_app"] = best_match or fallback_recent
    finally:
        _close_rtss_mapping(h_map, addr)
    return result


class RtssOsdClient:
    """Thread-safe client that claims a dedicated `GameEdit` OSD slot in `RTSSSharedMemoryV2`."""

    def __init__(self, owner_name: str = RTSS_OSD_OWNER) -> None:
        self._owner_bytes = owner_name.encode("ascii", errors="ignore")[:64] or b"GameEdit"
        self._slot_claimed = False
        self._last_error = ""

    @property
    def is_slot_claimed(self) -> bool:
        return self._slot_claimed

    def update_osd(
        self,
        lines: list[tuple[str, str, str]],
        palette: dict[str, str],
        *,
        layout: str = "vertical",
        position: str = "top_left",
        scale: float = 1.0,
        graph_samples: list[float] | None = None,
    ) -> bool:
        """Write formatted OSD lines (and optional frametime graph) to RTSS shared memory."""
        if sys.platform != "win32" or _k32 is None:
            return False

        h_map, addr = _open_rtss_mapping(write=True)
        if not h_map or not addr:
            self._slot_claimed = False
            return False

        try:
            hdr = _read_header(addr)
            if hdr is None:
                self._slot_claimed = False
                return False

            ver = int(hdr.dwVersion)
            osd_offset = int(hdr.dwOSDArrOffset)
            osd_size = int(hdr.dwOSDEntrySize)
            osd_count = min(int(hdr.dwOSDArrSize), 64)

            # Count active other clients so we only emit sticky corner tags when uncontested
            other_clients = 0
            for idx in range(osd_count):
                e_addr = addr + osd_offset + idx * osd_size
                ow = _read_cstr(e_addr + RTSS_OSD_OWNER_OFFSET, RTSS_OSD_OWNER_SIZE)
                if ow and ow != self._owner_bytes:
                    other_clients += 1

            # 2-pass slot selection starting from slot 1 (reserving slot 0 for Afterburner)
            slot_addr = 0
            start_idx = 1 if osd_count > 1 else 0
            for scan_pass in range(2):
                for idx in range(start_idx, osd_count):
                    e_addr = addr + osd_offset + idx * osd_size
                    ow = _read_cstr(e_addr + RTSS_OSD_OWNER_OFFSET, RTSS_OSD_OWNER_SIZE)
                    if scan_pass == 0:
                        if ow == self._owner_bytes:
                            slot_addr = e_addr
                            break
                    else:
                        if not ow:
                            owner_payload = self._owner_bytes + b"\x00"
                            ctypes.memmove(e_addr + RTSS_OSD_OWNER_OFFSET, owner_payload, len(owner_payload))
                            slot_addr = e_addr
                            break
                if slot_addr:
                    break

            if not slot_addr:
                self._slot_claimed = False
                self._last_error = "Все OSD-слоты RTSS заняты."
                return False

            # Optional embedded frametime graph (v2.12+)
            graph_bytes = b""
            embed_offset: int | None = None
            if (
                graph_samples
                and ver >= RTSS_VER_EMBEDDED_OBJ
                and osd_size >= RTSS_OSD_BUFFER_OFFSET + 1024
            ):
                graph_bytes = pack_rtss_graph_object(graph_samples)
                if graph_bytes and len(graph_bytes) <= RTSS_OSD_BUFFER_SIZE:
                    embed_offset = 0

            text = format_rtss_osd_text(
                lines,
                palette,
                layout=layout,
                position=position,
                scale=scale,
                use_format_tags=(ver >= RTSS_VER_FORMAT_TAGS),
                use_sticky_position=(other_clients == 0),
                embed_graph_offset=embed_offset,
            )

            use_ex = ver >= RTSS_VER_EXTENDED_TEXT and osd_size >= RTSS_OSD_EX_OFFSET + RTSS_OSD_EX_SIZE
            target_offset = RTSS_OSD_EX_OFFSET if use_ex else 0
            max_len = RTSS_OSD_EX_SIZE if use_ex else RTSS_OSD_SZ_SIZE
            encoded = encode_rtss_bytes(text, max_len)

            # Respect v2.14+ dwBusy flag safely without risking a stuck lock
            locked_busy = False
            if ver >= RTSS_VER_BUSY_LOCK:
                for _ in range(3):
                    if (int(hdr.dwBusy) & 1) == 0:
                        hdr.dwBusy = 1
                        locked_busy = True
                        break
                    time.sleep(0.002)
                if not locked_busy:
                    # Renderer is mid-rebuild; skip this tick safely
                    return True

            try:
                if graph_bytes and embed_offset is not None:
                    ctypes.memmove(slot_addr + RTSS_OSD_BUFFER_OFFSET + embed_offset, graph_bytes, len(graph_bytes))
                ctypes.memmove(slot_addr + target_offset, encoded, len(encoded))
                if use_ex:
                    # Ensure legacy szOSD is empty so RTSS prefers szOSDEx cleanly
                    ctypes.memset(slot_addr, 0, 1)
            finally:
                if locked_busy:
                    hdr.dwBusy = 0

            hdr.dwOSDFrame = (int(hdr.dwOSDFrame) + 1) & 0xFFFFFFFF
            self._slot_claimed = True
            self._last_error = ""
            return True
        except Exception as exc:
            self._last_error = str(exc)
            return False
        finally:
            _close_rtss_mapping(h_map, addr)

    def release_osd(self) -> bool:
        """Clear and release the `GameEdit` OSD slot in RTSS so nothing lingers on screen."""
        if sys.platform != "win32" or _k32 is None:
            self._slot_claimed = False
            return False

        h_map, addr = _open_rtss_mapping(write=True)
        if not h_map or not addr:
            self._slot_claimed = False
            return False

        released = False
        try:
            hdr = _read_header(addr)
            if hdr is None:
                self._slot_claimed = False
                return False

            osd_offset = int(hdr.dwOSDArrOffset)
            osd_size = int(hdr.dwOSDEntrySize)
            osd_count = min(int(hdr.dwOSDArrSize), 64)
            ver = int(hdr.dwVersion)

            for idx in range(osd_count):
                e_addr = addr + osd_offset + idx * osd_size
                ow = _read_cstr(e_addr + RTSS_OSD_OWNER_OFFSET, RTSS_OSD_OWNER_SIZE)
                if ow == self._owner_bytes:
                    locked_busy = False
                    if ver >= RTSS_VER_BUSY_LOCK and (int(hdr.dwBusy) & 1) == 0:
                        hdr.dwBusy = 1
                        locked_busy = True
                    try:
                        # Zero text, owner, extended text, and graph header cleanly
                        clear_bytes = min(osd_size, RTSS_OSD_BUFFER_OFFSET + 64)
                        ctypes.memset(e_addr, 0, clear_bytes)
                    finally:
                        if locked_busy:
                            hdr.dwBusy = 0
                    hdr.dwOSDFrame = (int(hdr.dwOSDFrame) + 1) & 0xFFFFFFFF
                    released = True
        except Exception:
            pass
        finally:
            _close_rtss_mapping(h_map, addr)
            self._slot_claimed = False
        return released
