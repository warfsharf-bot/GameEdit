"""Real Windows Hardware Profiler, SMBIOS RAM/Timing Analyzer & Per-PC Game Advisor.

Reads real PC hardware telemetry via zero-subprocess, Low-Integrity-safe Win32 APIs:
- CPU: Registry (ProcessorNameString, ~MHz) + SMBIOS Type 4 (cores, threads, speeds) + SMBIOS Type 7 (L1/L2/L3 cache)
- GPU: Registry Display Class ({4d36e968-...}: exact 64-bit VRAM qwMemorySize, model, vendor, driver version)
- RAM: GlobalMemoryStatusEx + BIOS SMBIOS Type 16/17 (sticks, DDR gen, rated vs configured MT/s for XMP/EXPO check,
       channels/slot topology, manufacturer, part number, JEDEC die speed suffix analysis)
- Motherboard & BIOS: SMBIOS Type 0 & Type 2
- Windows System Timer Resolution: ntdll!NtQueryTimerResolution (real ms)
- Display: EnumDisplaySettingsW (resolution, current Hz vs max Hz)

Uses these real measurements to generate concrete hardware/frequency/timing recommendations
and compute honest, per-PC game optimization recommendations without fabricated FPS gain percentages.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
import time
from ctypes import wintypes
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


_SMBIOS_MEMORY_TYPES: dict[int, str] = {
    0x14: "DDR",
    0x15: "DDR2",
    0x18: "DDR3",
    0x1A: "DDR4",
    0x1B: "LPDDR",
    0x1C: "LPDDR2",
    0x1D: "LPDDR3",
    0x1E: "LPDDR4",
    0x22: "DDR5",
    0x23: "LPDDR5",
}

# Common JEDEC speed-bin suffixes on Samsung / SK Hynix / Micron OEM sticks (for honest die-rating hints)
_JEDEC_SUFFIX_HINTS: dict[str, tuple[int, str]] = {
    "CRC": (2400, "DDR4-2400 CL17 (JEDEC)"),
    "CTD": (2666, "DDR4-2666 CL19 (JEDEC)"),
    "CVF": (2933, "DDR4-2933 CL21 (JEDEC)"),
    "CWE": (3200, "DDR4-3200 CL22 (JEDEC)"),
    "CPB": (2133, "DDR4-2133 CL15 (JEDEC)"),
    "UHC": (2400, "DDR4-2400 CL17 (JEDEC)"),
    "VKC": (2666, "DDR4-2666 CL19 (JEDEC)"),
    "XNC": (3200, "DDR4-3200 CL22 (JEDEC)"),
}

# Per-game hardware demand profiles (all 15 Games Hub titles)
# ref_gpu_fps / ref_cpu_fps: calibrated 1080p medium-baseline FPS at GPU score=55 / CPU score=60
GAME_HARDWARE_PROFILES: dict[str, dict[str, Any]] = {
    "cs2": {
        "name": "Counter-Strike 2",
        "gpu_demand": 5,
        "cpu_demand": 8,
        "vram_low_gb": 3.0,
        "vram_med_gb": 5.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 210,
        "ref_cpu_fps": 225,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "valorant": {
        "name": "VALORANT",
        "gpu_demand": 3,
        "cpu_demand": 8,
        "vram_low_gb": 2.0,
        "vram_med_gb": 4.0,
        "vram_high_gb": 6.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 340,
        "ref_cpu_fps": 270,
        "supports_reflex": True,
        "supports_fsr": False,
        "competitive": True,
    },
    "apex": {
        "name": "Apex Legends",
        "gpu_demand": 6,
        "cpu_demand": 6,
        "vram_low_gb": 4.0,
        "vram_med_gb": 6.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 175,
        "ref_cpu_fps": 195,
        "supports_reflex": True,
        "supports_fsr": False,
        "competitive": True,
    },
    "overwatch2": {
        "name": "Overwatch 2",
        "gpu_demand": 5,
        "cpu_demand": 6,
        "vram_low_gb": 3.0,
        "vram_med_gb": 4.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 240,
        "ref_cpu_fps": 250,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "fortnite": {
        "name": "Fortnite",
        "gpu_demand": 7,
        "cpu_demand": 8,
        "vram_low_gb": 4.0,
        "vram_med_gb": 6.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 165,
        "ref_cpu_fps": 175,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "r6s": {
        "name": "Rainbow Six Siege",
        "gpu_demand": 5,
        "cpu_demand": 7,
        "vram_low_gb": 3.0,
        "vram_med_gb": 6.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 235,
        "ref_cpu_fps": 240,
        "supports_reflex": True,
        "supports_fsr": False,
        "competitive": True,
    },
    "pubg": {
        "name": "PUBG: BATTLEGROUNDS",
        "gpu_demand": 7,
        "cpu_demand": 8,
        "vram_low_gb": 4.0,
        "vram_med_gb": 6.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 135,
        "ref_cpu_fps": 145,
        "supports_reflex": False,
        "supports_fsr": False,
        "competitive": True,
    },
    "warzone": {
        "name": "Call of Duty: Warzone / BO6",
        "gpu_demand": 8,
        "cpu_demand": 8,
        "vram_low_gb": 6.0,
        "vram_med_gb": 8.0,
        "vram_high_gb": 12.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 32,
        "ref_gpu_fps": 115,
        "ref_cpu_fps": 130,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "rust": {
        "name": "Rust",
        "gpu_demand": 7,
        "cpu_demand": 9,
        "vram_low_gb": 4.0,
        "vram_med_gb": 8.0,
        "vram_high_gb": 10.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 32,
        "ref_gpu_fps": 120,
        "ref_cpu_fps": 105,
        "supports_reflex": True,
        "supports_fsr": False,
        "competitive": False,
    },
    "tarkov": {
        "name": "Escape from Tarkov",
        "gpu_demand": 7,
        "cpu_demand": 9,
        "vram_low_gb": 6.0,
        "vram_med_gb": 8.0,
        "vram_high_gb": 12.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 32,
        "ref_gpu_fps": 110,
        "ref_cpu_fps": 92,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": False,
    },
    "marvel_rivals": {
        "name": "Marvel Rivals",
        "gpu_demand": 8,
        "cpu_demand": 7,
        "vram_low_gb": 6.0,
        "vram_med_gb": 8.0,
        "vram_high_gb": 12.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 110,
        "ref_cpu_fps": 145,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "the_finals": {
        "name": "THE FINALS",
        "gpu_demand": 8,
        "cpu_demand": 8,
        "vram_low_gb": 6.0,
        "vram_med_gb": 8.0,
        "vram_high_gb": 10.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 115,
        "ref_cpu_fps": 125,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "deadlock": {
        "name": "Deadlock",
        "gpu_demand": 6,
        "cpu_demand": 7,
        "vram_low_gb": 4.0,
        "vram_med_gb": 6.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 16,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 150,
        "ref_cpu_fps": 145,
        "supports_reflex": True,
        "supports_fsr": True,
        "competitive": True,
    },
    "minecraft": {
        "name": "Minecraft (Java)",
        "gpu_demand": 3,
        "cpu_demand": 7,
        "vram_low_gb": 2.0,
        "vram_med_gb": 4.0,
        "vram_high_gb": 6.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 310,
        "ref_cpu_fps": 220,
        "supports_reflex": False,
        "supports_fsr": False,
        "competitive": False,
    },
    "dbd": {
        "name": "Dead by Daylight",
        "gpu_demand": 6,
        "cpu_demand": 5,
        "vram_low_gb": 4.0,
        "vram_med_gb": 6.0,
        "vram_high_gb": 8.0,
        "ram_min_gb": 8,
        "ram_rec_gb": 16,
        "ref_gpu_fps": 120,
        "ref_cpu_fps": 120,
        "fps_cap": 120,
        "supports_reflex": False,
        "supports_fsr": True,
        "competitive": False,
    },
}


# ---------------------------------------------------------------------------
# Low-level Win32 & SMBIOS telemetry readers (zero subprocesses)
# ---------------------------------------------------------------------------


def _parse_smbios_raw(raw: bytes) -> dict[str, Any]:
    """Parse raw SMBIOS buffer from GetSystemFirmwareTable('RSMB', 0)."""
    result: dict[str, Any] = {
        "bios": {"vendor": "", "version": "", "date": ""},
        "motherboard": {"manufacturer": "", "product": ""},
        "cpu": {"socket_name": "", "cores": 0, "threads": 0, "max_mhz": 0, "current_mhz": 0},
        "caches_kb": {"l1": 0, "l2": 0, "l3": 0},
        "total_slots": 0,
        "ram_sticks": [],
    }
    if not raw or len(raw) < 12:
        return result

    pos = 8  # RawSMBIOSData header: Used20CallingMethod(1), Major(1), Minor(1), DmiRevision(1), Length(4)
    total_len = len(raw)
    while pos + 4 <= total_len:
        stype = raw[pos]
        slen = raw[pos + 1]
        if slen < 4 or pos + slen > total_len:
            break
        sd = raw[pos : pos + slen]
        s_pos = pos + slen
        strings: list[str] = []
        while s_pos < total_len:
            end = raw.find(b"\x00", s_pos)
            if end == -1:
                s_pos = total_len
                break
            if end == s_pos:
                s_pos = end + 1
                break
            strings.append(raw[s_pos:end].decode("latin1", errors="replace").strip())
            s_pos = end + 1
        if not strings and s_pos < total_len and raw[s_pos] == 0:
            s_pos += 1

        def _s(idx: int) -> str:
            return strings[idx - 1] if 1 <= idx <= len(strings) else ""

        if stype == 0 and slen >= 9:
            result["bios"] = {
                "vendor": _s(sd[4]),
                "version": _s(sd[5]),
                "date": _s(sd[8]),
            }
        elif stype == 2 and slen >= 8:
            result["motherboard"] = {
                "manufacturer": _s(sd[4]),
                "product": _s(sd[5]),
            }
        elif stype == 4 and slen >= 24:
            max_mhz = int.from_bytes(sd[20:22], "little")
            cur_mhz = int.from_bytes(sd[22:24], "little")
            cores = int(sd[35]) if slen > 35 else 0
            threads = int(sd[37]) if slen > 37 else 0
            if cores == 0xFF and slen >= 44:
                cores = int.from_bytes(sd[42:44], "little")
            if threads == 0xFF and slen >= 48:
                threads = int.from_bytes(sd[46:48], "little")
            if max_mhz > 0 or cur_mhz > 0 or cores > 0:
                result["cpu"] = {
                    "socket_name": _s(sd[16]) if slen > 16 else "",
                    "cores": cores,
                    "threads": threads,
                    "max_mhz": max_mhz,
                    "current_mhz": cur_mhz,
                }
        elif stype == 7 and slen >= 11:
            cfg = int.from_bytes(sd[5:7], "little")
            level = (cfg & 0x07) + 1
            inst = int.from_bytes(sd[9:11], "little")
            kb = (inst & 0x7FFF) * (64 if (inst & 0x8000) else 1)
            if slen >= 27 and inst == 0xFFFF:
                inst2 = int.from_bytes(sd[23:27], "little")
                kb = (inst2 & 0x7FFFFFFF) * (64 if (inst2 & 0x80000000) else 1)
            key = f"l{level}"
            if key in result["caches_kb"] and kb > 0:
                # Some boards list per-core L1/L2 or combined; take the max reported per level
                result["caches_kb"][key] = max(result["caches_kb"][key], kb)
        elif stype == 16 and slen >= 15:
            slots = int.from_bytes(sd[13:15], "little")
            if slots > 0:
                result["total_slots"] += slots
        elif stype == 17 and slen >= 21:
            size_raw = int.from_bytes(sd[12:14], "little")
            size_mb = 0
            if size_raw == 0x7FFF and slen >= 32:
                size_mb = int.from_bytes(sd[28:32], "little")
            elif size_raw not in (0, 0xFFFF):
                if size_raw & 0x8000:
                    size_mb = max(1, (size_raw & 0x7FFF) // 1024)
                else:
                    size_mb = size_raw
            if size_mb > 0:
                locator = _s(sd[16]) if slen > 16 else ""
                bank = _s(sd[17]) if slen > 17 else ""
                mtype_code = int(sd[18]) if slen > 18 else 0
                rated_mhz = int.from_bytes(sd[21:23], "little") if slen >= 23 else 0
                mfg = _s(sd[23]) if slen > 23 else ""
                part = _s(sd[26]) if slen > 26 else ""
                cfg_mhz = int.from_bytes(sd[32:34], "little") if slen >= 34 else 0
                # Filter sentinel 0xFFFF values
                if rated_mhz >= 0xFFFE:
                    rated_mhz = 0
                if cfg_mhz >= 0xFFFE:
                    cfg_mhz = 0
                result["ram_sticks"].append(
                    {
                        "locator": locator,
                        "bank": bank,
                        "size_mb": size_mb,
                        "size_gb": round(size_mb / 1024.0, 1),
                        "ddr_type": _SMBIOS_MEMORY_TYPES.get(mtype_code, "DDR"),
                        "rated_mhz": rated_mhz,
                        "configured_mhz": cfg_mhz or rated_mhz,
                        "manufacturer": mfg if mfg.lower() not in ("unknown", "not specified") else "",
                        "part_number": part if part.lower() not in ("unknown", "not specified") else "",
                    }
                )
        elif stype == 127:
            break

        pos = s_pos

    return result


def _read_smbios_tables() -> dict[str, Any]:
    if sys.platform != "win32":  # pragma: no cover
        return _parse_smbios_raw(b"")
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetSystemFirmwareTable.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
        k32.GetSystemFirmwareTable.restype = wintypes.UINT
        rsmb = 0x52534D42  # 'RSMB'
        size = int(k32.GetSystemFirmwareTable(rsmb, 0, None, 0))
        if size <= 0 or size > 4 * 1024 * 1024:
            return _parse_smbios_raw(b"")
        buf = ctypes.create_string_buffer(size)
        written = int(k32.GetSystemFirmwareTable(rsmb, 0, buf, size))
        if written <= 0:
            return _parse_smbios_raw(b"")
        return _parse_smbios_raw(buf.raw[:written])
    except Exception:
        return _parse_smbios_raw(b"")


def _read_cpu_registry() -> dict[str, Any]:
    name = ""
    mhz = 0
    if sys.platform == "win32" and winreg is not None:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as k:
                name = str(winreg.QueryValueEx(k, "ProcessorNameString")[0] or "").strip()
                mhz = int(winreg.QueryValueEx(k, "~MHz")[0] or 0)
        except OSError:
            pass
    return {"name": name, "mhz": mhz, "logical_threads": int(os.cpu_count() or 0)}


def _read_gpus_registry() -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    if sys.platform != "win32" or winreg is None:
        return gpus

    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            for idx in range(16):
                try:
                    sub = winreg.EnumKey(root, idx)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub) as sk:
                        desc = str(winreg.QueryValueEx(sk, "DriverDesc")[0] or "").strip()
                        if not desc:
                            continue
                        low = desc.lower()
                        if any(skip in low for skip in ("microsoft basic", "virtual", "parsec", "idd ", "remote display")):
                            continue
                        try:
                            driver_ver = str(winreg.QueryValueEx(sk, "DriverVersion")[0] or "").strip()
                        except OSError:
                            driver_ver = ""
                        vram_bytes = 0
                        for val_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_v = winreg.QueryValueEx(sk, val_name)[0]
                                if isinstance(raw_v, bytes):
                                    vram_bytes = int.from_bytes(raw_v, "little")
                                else:
                                    vram_bytes = int(raw_v)
                                if vram_bytes > 0:
                                    break
                            except OSError:
                                continue
                        vendor = _detect_gpu_vendor(desc)
                        vram_gb = round(vram_bytes / (1024 ** 3), 1) if vram_bytes > 0 else 0.0
                        gpus.append(
                            {
                                "name": desc,
                                "vendor": vendor,
                                "vram_gb": vram_gb,
                                "driver_version": driver_ver,
                                "is_integrated": _is_integrated_gpu(desc, vram_gb),
                            }
                        )
                except OSError:
                    continue
    except OSError:
        pass
    return gpus


def _read_memory_status() -> dict[str, Any]:
    if sys.platform != "win32":  # pragma: no cover
        return {"total_gb": 0.0, "avail_gb": 0.0, "used_pct": 0}
    try:
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", wintypes.DWORD),
                ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if not k32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return {"total_gb": 0.0, "avail_gb": 0.0, "used_pct": 0}
        return {
            "total_gb": round(st.ullTotalPhys / (1024 ** 3), 1),
            "avail_gb": round(st.ullAvailPhys / (1024 ** 3), 1),
            "used_pct": int(st.dwMemoryLoad),
        }
    except Exception:
        return {"total_gb": 0.0, "avail_gb": 0.0, "used_pct": 0}


def _read_timer_resolution() -> dict[str, float]:
    if sys.platform != "win32":  # pragma: no cover
        return {"current_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}
    try:
        ntdll = ctypes.WinDLL("ntdll")
        mn, mx, cur = wintypes.ULONG(0), wintypes.ULONG(0), wintypes.ULONG(0)
        status = ntdll.NtQueryTimerResolution(ctypes.byref(mn), ctypes.byref(mx), ctypes.byref(cur))
        if status != 0:
            return {"current_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}
        return {
            "current_ms": round(cur.value / 10000.0, 2),
            "min_ms": round(mn.value / 10000.0, 2),
            "max_ms": round(mx.value / 10000.0, 2),
        }
    except Exception:
        return {"current_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}


def _read_display_info() -> dict[str, int]:
    from app.core.tweaks_engine import WindowsTweaksEngine

    info = WindowsTweaksEngine._read_display_refresh_info()
    if info:
        return info
    return {"width": 1920, "height": 1080, "current_hz": 60, "max_hz": 60}


# ---------------------------------------------------------------------------
# Scoring & classification helpers
# ---------------------------------------------------------------------------


def _detect_gpu_vendor(name: str) -> str:
    low = (name or "").lower()
    if any(k in low for k in ("nvidia", "geforce", "rtx", "gtx", "quadro")):
        return "NVIDIA"
    if any(k in low for k in ("amd", "radeon", "rx ", "vega", "firepro")):
        return "AMD"
    if any(k in low for k in ("intel", "arc ", "uhd", "iris")):
        return "Intel"
    return "Other"


def _is_integrated_gpu(name: str, vram_gb: float) -> bool:
    low = (name or "").lower()
    if any(k in low for k in ("uhd graphics", "hd graphics", "iris", "radeon(tm) graphics", "vega 3", "vega 6", "vega 7", "vega 8", "vega 11")):
        return True
    if "amd radeon graphics" in low and vram_gb <= 2.5:
        return True
    return False


def _score_gpu(name: str, vram_gb: float, is_integrated: bool) -> int:
    """Estimate realistic 0-100 gaming GPU capability score from model family + VRAM."""
    if is_integrated:
        if "780m" in name.lower() or "890m" in name.lower() or "arc" in name.lower():
            return 28
        return 14

    low = (name or "").lower()

    # NVIDIA RTX 50 / 40 / 30 / 20 & GTX series
    m_rtx = re.search(r"rtx\s*(\d{4})\s*(ti|super)?", low)
    if m_rtx:
        num = int(m_rtx.group(1))
        suf = m_rtx.group(2) or ""
        series = num // 1000
        tier = num % 100
        base = {2: 46, 3: 56, 4: 68, 5: 76}.get(series, 58)
        tier_add = {50: -10, 60: 0, 70: 14, 80: 24, 90: 32}.get(tier, 4)
        suf_add = 5 if "ti" in suf else (4 if "super" in suf else 0)
        laptop_pen = -10 if "laptop" in low or "mobile" in low else 0
        return max(25, min(100, base + tier_add + suf_add + laptop_pen))

    m_gtx = re.search(r"gtx\s*(\d{3,4})\s*(ti|super)?", low)
    if m_gtx:
        num = int(m_gtx.group(1))
        suf = m_gtx.group(2) or ""
        if num >= 1660:
            score = 42 + (4 if suf else 0)
        elif num >= 1650:
            score = 32 + (3 if suf else 0)
        elif num >= 1080:
            score = 48 + (6 if "ti" in suf else 0)
        elif num >= 1070:
            score = 42
        elif num >= 1060:
            score = 34
        elif num >= 1050:
            score = 24 + (4 if "ti" in suf else 0)
        else:
            score = 20
        return max(15, min(70, score))

    # AMD Radeon RX 9000 / 7000 / 6000 / 5000 / 500 / 400
    m_rx = re.search(r"rx\s*(\d{3,4})\s*(xtx|xt|gre)?", low)
    if m_rx:
        num = int(m_rx.group(1))
        suf = m_rx.group(2) or ""
        if num >= 9000:
            return min(96, 82 + (8 if "xt" in suf else 0))
        if num >= 7900:
            return min(96, 86 + (6 if "xtx" in suf else 2))
        if num >= 7800:
            return 80
        if num >= 7700:
            return 72
        if num >= 7600:
            return 60 + (4 if "xt" in suf else 0)
        if num >= 6800:
            return 76 + (6 if num >= 6900 else 0)
        if num >= 6700:
            return 66
        if num >= 6600:
            return 54 + (5 if "xt" in suf else 0)
        if num >= 6500:
            return 34
        if num >= 5600:
            return 46 + (8 if num >= 5700 else 0)
        if num >= 5500:
            return 36
        if num >= 580:
            # RX 580 / 590: 4 GB version is VRAM-limited vs 8 GB
            return 34 if vram_gb <= 4.5 else 39
        if num >= 570:
            return 30 if vram_gb <= 4.5 else 34
        if num >= 560:
            return 22
        return 26

    # Intel Arc
    if "arc" in low:
        if "a770" in low or "b580" in low:
            return 64
        if "a750" in low or "b570" in low:
            return 58
        if "a580" in low:
            return 48
        return 38

    # Fallback purely from VRAM
    if vram_gb >= 12:
        return 75
    if vram_gb >= 8:
        return 55
    if vram_gb >= 6:
        return 42
    if vram_gb >= 4:
        return 30
    return 18


def _score_cpu(name: str, cores: int, threads: int, mhz: int, l3_mb: float) -> int:
    """Estimate realistic 0-100 gaming CPU capability score from model, cores, clocks & L3 cache."""
    low = (name or "").lower()
    score = 40

    # Cores & threads baseline
    eff_cores = cores or max(2, threads // 2)
    if eff_cores >= 8:
        score += 18
    elif eff_cores >= 6:
        score += 12
    elif eff_cores >= 4:
        score += 4
    else:
        score -= 12

    # Clock speed contribution
    if mhz >= 5000:
        score += 14
    elif mhz >= 4400:
        score += 10
    elif mhz >= 3800:
        score += 5
    elif 0 < mhz < 3000:
        score -= 8

    # Architecture / generation bonus
    if "x3d" in low:
        score += 24
    elif re.search(r"ryzen\s*[579]\s*[789]\d{3}", low):
        score += 18
    elif re.search(r"ryzen\s*[579]\s*5\d{3}", low):
        score += 11
    elif re.search(r"ryzen\s*[579]\s*3\d{3}", low):
        score += 3
    elif re.search(r"ryzen\s*[357]\s*[12]\d{3}", low):
        score -= 6
    elif re.search(r"i[579]-1[34]\d{3}|ultra\s*[579]", low):
        score += 18
    elif re.search(r"i[579]-12\d{3}", low):
        score += 12
    elif re.search(r"i[579]-1[01]\d{3}", low):
        score += 5
    elif re.search(r"i[357]-[6789]\d{3}", low):
        score -= 6
    elif "pentium" in low or "celeron" in low or "athlon" in low:
        score -= 22

    # L3 cache impact on competitive shooter 1% lows
    if l3_mb >= 64:
        score += 10
    elif l3_mb >= 32:
        score += 5
    elif 0 < l3_mb <= 16:
        score -= 3

    return max(15, min(100, score))


def _extract_jedec_hint(part_number: str) -> tuple[int, str] | None:
    clean = (part_number or "").strip().upper()
    if not clean:
        return None
    for suffix, info in _JEDEC_SUFFIX_HINTS.items():
        if clean.endswith(f"-{suffix}") or clean.endswith(suffix):
            return info
    return None


def _analyze_ram_topology(sticks: list[dict[str, Any]], total_slots: int) -> dict[str, Any]:
    """Analyze DDR generation, channel mode, XMP/EXPO status, mixed kits, and JEDEC suffixes."""
    count = len(sticks)
    if count == 0:
        return {
            "stick_count": 0,
            "total_slots": total_slots,
            "ddr_type": "Unknown",
            "rated_mhz": 0,
            "configured_mhz": 0,
            "channel_mode": "unknown",
            "channel_label": "Не определено",
            "xmp_status": "unknown",
            "mixed_modules": False,
            "unique_parts": [],
            "jedec_notes": [],
            "is_2dpc": False,
        }

    ddr_type = sticks[0].get("ddr_type") or "DDR"
    rated_speeds = [int(s.get("rated_mhz") or 0) for s in sticks if int(s.get("rated_mhz") or 0) > 0]
    cfg_speeds = [int(s.get("configured_mhz") or 0) for s in sticks if int(s.get("configured_mhz") or 0) > 0]
    rated_mhz = max(rated_speeds) if rated_speeds else 0
    configured_mhz = min(cfg_speeds) if cfg_speeds else rated_mhz

    # Channel topology detection from SMBIOS bank/locator strings
    channel_keys: set[str] = set()
    for s in sticks:
        bank = str(s.get("bank") or "").upper()
        loc = str(s.get("locator") or "").upper()
        m_ch = re.search(r"CHANNEL\s*([A-D0-9])", bank) or re.search(r"DIMM[_\s-]*([A-D])", loc)
        if m_ch:
            channel_keys.add(m_ch.group(1))

    if count == 1:
        channel_mode = "single"
        channel_label = "Одноканальный (1 планка)"
    elif len(channel_keys) == 1 and count >= 2:
        channel_mode = "single_misplaced"
        channel_label = f"Одноканальный ({count} планки в одном канале)"
    elif len(channel_keys) >= 2:
        channel_mode = "dual"
        channel_label = f"Двухканальный ({count} планки · 2DPC)" if count >= 4 else f"Двухканальный ({count} планки)"
    else:
        channel_mode = "dual" if count >= 2 else "single"
        channel_label = f"Двухканальный ({count} планки)" if count >= 2 else "Одноканальный (1 планка)"

    is_2dpc = count >= 4 and len(channel_keys) <= 2

    # XMP / EXPO check
    if rated_mhz > 0 and configured_mhz > 0 and configured_mhz + 100 < rated_mhz:
        xmp_status = "disabled"
    elif ddr_type == "DDR4" and 0 < configured_mhz <= 2400:
        xmp_status = "likely_jedec_low"
    elif ddr_type == "DDR5" and 0 < configured_mhz <= 4800:
        xmp_status = "likely_jedec_low"
    elif configured_mhz > 0:
        xmp_status = "active"
    else:
        xmp_status = "unknown"

    unique_parts = sorted({str(s.get("part_number") or "").strip() for s in sticks if str(s.get("part_number") or "").strip()})
    unique_mfgs = sorted({str(s.get("manufacturer") or "").strip() for s in sticks if str(s.get("manufacturer") or "").strip()})
    mixed_modules = len(unique_parts) > 1 or len(unique_mfgs) > 1

    jedec_notes: list[str] = []
    for part in unique_parts:
        hint = _extract_jedec_hint(part)
        if hint:
            base_mhz, desc = hint
            if configured_mhz > base_mhz + 100:
                jedec_notes.append(f"{part} (база {desc}, разгон до {configured_mhz} MT/s)")
            else:
                jedec_notes.append(f"{part} ({desc})")

    return {
        "stick_count": count,
        "total_slots": max(total_slots, count),
        "ddr_type": ddr_type,
        "rated_mhz": rated_mhz,
        "configured_mhz": configured_mhz,
        "channel_mode": channel_mode,
        "channel_label": channel_label,
        "xmp_status": xmp_status,
        "mixed_modules": mixed_modules,
        "unique_parts": unique_parts,
        "jedec_notes": jedec_notes,
        "is_2dpc": is_2dpc,
    }


def build_hardware_profile(
    *,
    smbios: dict[str, Any] | None = None,
    cpu_reg: dict[str, Any] | None = None,
    gpus: list[dict[str, Any]] | None = None,
    mem_status: dict[str, Any] | None = None,
    timer_info: dict[str, float] | None = None,
    display_info: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Assemble full PC hardware profile, scores, bottleneck diagnosis, and timing/frequency recommendations."""
    sm = smbios if smbios is not None else _read_smbios_tables()
    c_reg = cpu_reg if cpu_reg is not None else _read_cpu_registry()
    gpu_list = gpus if gpus is not None else _read_gpus_registry()
    mem = mem_status if mem_status is not None else _read_memory_status()
    timer = timer_info if timer_info is not None else _read_timer_resolution()
    disp = display_info if display_info is not None else _read_display_info()

    # 1. CPU synthesis
    sm_cpu = sm.get("cpu") or {}
    cpu_name = (c_reg.get("name") or sm_cpu.get("socket_name") or "Неизвестный CPU").strip()
    cpu_threads = int(sm_cpu.get("threads") or c_reg.get("logical_threads") or 0)
    cpu_cores = int(sm_cpu.get("cores") or (max(1, cpu_threads // 2) if cpu_threads else 0))
    cpu_cur_mhz = int(c_reg.get("mhz") or sm_cpu.get("current_mhz") or sm_cpu.get("max_mhz") or 0)
    cpu_max_mhz = int(sm_cpu.get("max_mhz") or cpu_cur_mhz)
    caches_kb = sm.get("caches_kb") or {}
    l1_kb = int(caches_kb.get("l1") or 0)
    l2_mb = round(int(caches_kb.get("l2") or 0) / 1024.0, 1)
    l3_mb = round(int(caches_kb.get("l3") or 0) / 1024.0, 1)
    cpu_vendor = "AMD" if "amd" in cpu_name.lower() or "ryzen" in cpu_name.lower() else (
        "Intel" if "intel" in cpu_name.lower() else "Other"
    )
    cpu_score = _score_cpu(cpu_name, cpu_cores, cpu_threads, max(cpu_cur_mhz, cpu_max_mhz), l3_mb)

    # 2. Primary GPU selection (prefer discrete GPU with highest score/VRAM)
    if gpu_list:
        sorted_gpus = sorted(
            gpu_list,
            key=lambda g: (
                0 if g.get("is_integrated") else 1,
                _score_gpu(g.get("name", ""), float(g.get("vram_gb") or 0.0), bool(g.get("is_integrated"))),
                float(g.get("vram_gb") or 0.0),
            ),
            reverse=True,
        )
        primary_gpu = dict(sorted_gpus[0])
    else:
        primary_gpu = {
            "name": "Видеокарта не определена",
            "vendor": "Other",
            "vram_gb": 0.0,
            "driver_version": "",
            "is_integrated": False,
        }
    gpu_score = _score_gpu(
        primary_gpu["name"],
        float(primary_gpu.get("vram_gb") or 0.0),
        bool(primary_gpu.get("is_integrated")),
    )
    primary_gpu["score"] = gpu_score

    # 3. RAM topology & frequencies
    sticks = list(sm.get("ram_sticks") or [])
    topo = _analyze_ram_topology(sticks, int(sm.get("total_slots") or 0))
    total_gb = float(mem.get("total_gb") or 0.0)
    if total_gb <= 0 and sticks:
        total_gb = round(sum(float(s.get("size_gb") or 0.0) for s in sticks), 1)

    ram_info = {
        "total_gb": total_gb,
        "avail_gb": float(mem.get("avail_gb") or 0.0),
        "used_pct": int(mem.get("used_pct") or 0),
        **topo,
        "sticks": sticks,
    }

    # 4. Display & resolution scaling factor
    width = int(disp.get("width") or 1920)
    height = int(disp.get("height") or 1080)
    cur_hz = int(disp.get("current_hz") or 60)
    max_hz = int(disp.get("max_hz") or cur_hz)
    pixels = width * height
    if pixels >= 3840 * 2160 * 0.9:
        res_tier = "4K"
        gpu_res_penalty = 24
    elif pixels >= 2560 * 1440 * 0.9:
        res_tier = "1440p"
        gpu_res_penalty = 11
    else:
        res_tier = "1080p"
        gpu_res_penalty = 0

    eff_gpu_score = max(10, gpu_score - gpu_res_penalty)

    # 5. Overall PC balance & bottleneck
    vram_gb = float(primary_gpu.get("vram_gb") or 0.0)
    if primary_gpu.get("is_integrated"):
        bottleneck = "gpu"
        bottleneck_label = f"Встроенная графика ({primary_gpu['name']})"
    elif eff_gpu_score + 14 < cpu_score:
        bottleneck = "vram" if 0 < vram_gb <= 4.5 else "gpu"
        bottleneck_label = (
            f"Упор в GPU и {vram_gb:g} ГБ VRAM ({primary_gpu['name']})"
            if bottleneck == "vram"
            else f"Упор в видеокарту ({primary_gpu['name']} на {res_tier})"
        )
    elif cpu_score + 14 < eff_gpu_score:
        bottleneck = "cpu"
        bottleneck_label = f"Упор в процессор ({cpu_name})"
    elif 0 < total_gb < 12:
        bottleneck = "ram"
        bottleneck_label = f"Упор в объём ОЗУ ({total_gb:g} ГБ)"
    else:
        bottleneck = "balanced"
        bottleneck_label = f"Сбалансированная связка CPU + GPU ({res_tier})"

    # Overall PC tier classification
    limiting = min(cpu_score, eff_gpu_score)
    if primary_gpu.get("is_integrated") or limiting < 42 or (0 < vram_gb <= 4.5 and gpu_score < 42):
        pc_tier = "low"
        pc_tier_label = "Начальный / Ограничен по GPU"
    elif limiting < 64:
        pc_tier = "medium"
        pc_tier_label = "Средний игровой ПК"
    else:
        pc_tier = "high"
        pc_tier_label = "Мощный игровой ПК"

    # 6. Concrete hardware, frequency & timing recommendations
    recommendations: list[dict[str, Any]] = []

    # 6a. RAM Channel Topology
    if topo["channel_mode"] == "single":
        recommendations.append(
            {
                "id": "ram_channel",
                "category": "ОЗУ · Каналы",
                "severity": "critical",
                "title": "Одноканальный режим памяти (1 планка)",
                "measured": topo["channel_label"],
                "detail": "Работа в 1 канале режет пропускную способность ОЗУ вдвое и сильно просаживает 1% Low FPS в шутерах. Добавьте вторую планку такого же объёма/частоты в парный слот (A2+B2).",
            }
        )
    elif topo["channel_mode"] == "single_misplaced":
        recommendations.append(
            {
                "id": "ram_channel",
                "category": "ОЗУ · Слоты",
                "severity": "critical",
                "title": "Планки установлены в один канал",
                "measured": topo["channel_label"],
                "detail": "Модули стоят в одном канале памяти, из-за чего Dual Channel не активен. Переставьте планки через один слот (обычно A2 и B2 согласно инструкции к материнской плате).",
            }
        )

    # 6b. RAM Frequency / XMP / Timings
    cfg_mhz = topo["configured_mhz"]
    rat_mhz = topo["rated_mhz"]
    if topo["xmp_status"] == "disabled":
        recommendations.append(
            {
                "id": "ram_xmp",
                "category": "ОЗУ · Частота и XMP",
                "severity": "critical",
                "title": "XMP / DOCP / EXPO не включён в BIOS",
                "measured": f"{cfg_mhz} MT/s (доступно {rat_mhz} MT/s)",
                "detail": f"Память {topo['ddr_type']} работает ниже паспортной частоты ({cfg_mhz} вместо {rat_mhz} MT/s). Включите профиль XMP/DOCP/EXPO в BIOS — это напрямую снизит задержки и поднимет 1% Low FPS.",
            }
        )
    elif topo["xmp_status"] == "likely_jedec_low" and cfg_mhz > 0:
        target = "3200–3600 MT/s" if topo["ddr_type"] == "DDR4" else "5600–6000 MT/s"
        recommendations.append(
            {
                "id": "ram_freq_low",
                "category": "ОЗУ · Частота",
                "severity": "warn",
                "title": f"Базовая JEDEC-частота {topo['ddr_type']} ({cfg_mhz} MT/s)",
                "measured": f"{cfg_mhz} MT/s · {topo['channel_label']}",
                "detail": f"Частота {cfg_mhz} MT/s ограничивает контроллер памяти. Если модули поддерживают XMP/EXPO — включите профиль в BIOS (целевой ориентир для {topo['ddr_type']}: {target}).",
            }
        )

    # 6c. Mixed RAM sticks / 2DPC / Ryzen FCLK:MCLK & Timings
    if topo["mixed_modules"] or topo["is_2dpc"]:
        parts_str = ", ".join(topo["unique_parts"][:3]) if topo["unique_parts"] else f"{topo['stick_count']} модулей"
        fclk_mhz = cfg_mhz // 2 if cfg_mhz > 0 else 1600
        ryzen_tip = (
            f" На {cpu_name} обязательно проверьте в BIOS синхронный режим FCLK = {fclk_mhz} МГц (1:1 к MCLK), "
            f"GearDownMode = Enabled и стабильность первичных/вторичных таймингов (CL / tRFC) в TestMem5 или OCCT."
            if cpu_vendor == "AMD"
            else " Проверьте в BIOS одинаковые тайминги для всех 4 слотов и стабильность контроллера памяти (2DPC) в TestMem5 / OCCT."
        )
        jedec_extra = (
            f" Определены чипы: {'; '.join(topo['jedec_notes'][:2])}."
            if topo["jedec_notes"]
            else ""
        )
        recommendations.append(
            {
                "id": "ram_timings_mixed",
                "category": "ОЗУ · Тайминги и 2DPC",
                "severity": "warn",
                "title": (
                    f"Смешанные модули ОЗУ ({topo['stick_count']}× в 2DPC)"
                    if topo["mixed_modules"]
                    else f"4 планки ОЗУ (режим 2DPC · {cfg_mhz} MT/s)"
                ),
                "measured": f"{cfg_mhz} MT/s · {parts_str}",
                "detail": f"4 планки создают повышенную нагрузку на контроллер памяти, а разные ревизии могут заставлять BIOS завышать вторичные тайминги (tRFC/tFAW).{jedec_extra}{ryzen_tip}",
            }
        )
    elif cfg_mhz > 0 and topo["channel_mode"] == "dual":
        fclk_note = (
            f" На Ryzen убедитесь в BIOS, что FCLK = {cfg_mhz // 2} МГц (делитель 1:1 к MCLK)."
            if cpu_vendor == "AMD" and topo["ddr_type"] == "DDR4"
            else ""
        )
        recommendations.append(
            {
                "id": "ram_ok",
                "category": "ОЗУ · Частота и каналы",
                "severity": "ok",
                "title": f"{topo['ddr_type']}-{cfg_mhz} MT/s · Dual Channel",
                "measured": f"{total_gb:g} ГБ ({topo['stick_count']}/{topo['total_slots']} слотов)",
                "detail": f"Двухканальный режим и частота {cfg_mhz} MT/s активны.{fclk_note} Точные первичные/вторичные тайминги (CL-tRCD-tRP-tRAS) настраиваются в BIOS (Windows не отдаёт их без драйверов ядра, блокируемых античитами).",
            }
        )

    # 6d. RAM Capacity
    if 0 < total_gb < 12:
        recommendations.append(
            {
                "id": "ram_capacity",
                "category": "ОЗУ · Объём",
                "severity": "critical",
                "title": f"Малый объём ОЗУ ({total_gb:g} ГБ)",
                "measured": f"{total_gb:g} ГБ",
                "detail": "Для современных шутеров (PUBG, Warzone, Fortnite, Tarkov, Rust) 8 ГБ недостаточно — игра будет активно обращаться к файлу подкачки. Закрывайте браузер перед игрой и рассмотрите апгрейд до 16–32 ГБ.",
            }
        )
    elif 12 <= total_gb <= 17:
        recommendations.append(
            {
                "id": "ram_capacity_16",
                "category": "ОЗУ · Объём",
                "severity": "info",
                "title": f"16 ГБ ОЗУ — базовый стандарт ({total_gb:g} ГБ)",
                "measured": f"Свободно {ram_info['avail_gb']:g} / {total_gb:g} ГБ",
                "detail": "Для CS2, VALORANT, Apex и Overwatch 2 запаса хватает, но в Tarkov, Rust и Warzone закрывайте браузер и лишние вкладки перед запуском, чтобы избежать подгрузок со свопа.",
            }
        )

    # 6e. GPU & VRAM & Low-Latency Driver
    if primary_gpu.get("is_integrated"):
        recommendations.append(
            {
                "id": "gpu_igpu",
                "category": "GPU · Графика",
                "severity": "critical",
                "title": f"Встроенная графика ({primary_gpu['name']})",
                "measured": f"VRAM: {vram_gb:g} ГБ",
                "detail": "Используйте профиль «Слабый ПК», масштабирование рендера (FSR / 75–85%) и держите ОЗУ строго в двухканальном режиме — iGPU использует системную память как видеопамять.",
            }
        )
    elif 0 < vram_gb <= 4.5:
        vendor_lag = (
            "В драйвере AMD Software: Adrenalin включите AMD Anti-Lag (NVIDIA Reflex на Radeon не работает)."
            if primary_gpu["vendor"] == "AMD"
            else (
                "В играх включайте NVIDIA Reflex On+Boost и отключайте V-Sync."
                if primary_gpu["vendor"] == "NVIDIA"
                else "В драйвере включите режим низкой задержки (Low Latency)."
            )
        )
        recommendations.append(
            {
                "id": "gpu_vram_4gb",
                "category": "GPU · VRAM и драйвер",
                "severity": "warn",
                "title": f"Ограничение видеопамяти: {vram_gb:g} ГБ VRAM ({primary_gpu['name']})",
                "measured": f"{vram_gb:g} ГБ VRAM · {primary_gpu['vendor']}",
                "detail": f"При 4 ГБ VRAM высокие текстуры, MSAA 4×/8× и высокие тени переполняют видеопамять и вызывают резкие статтеры. Держите текстуры/тени на Низком или Среднем. {vendor_lag}",
            }
        )
    else:
        vendor_lag = (
            "Включайте NVIDIA Reflex On+Boost и отключайте V-Sync."
            if primary_gpu["vendor"] == "NVIDIA"
            else (
                "Используйте AMD Anti-Lag в драйвере Adrenalin (NVIDIA Reflex на AMD не применяется)."
                if primary_gpu["vendor"] == "AMD"
                else "Используйте встроенный режим Low Latency в драйвере."
            )
        )
        recommendations.append(
            {
                "id": "gpu_ok",
                "category": "GPU · VRAM и драйвер",
                "severity": "ok",
                "title": f"{primary_gpu['name']} ({vram_gb:g} ГБ VRAM)",
                "measured": f"Драйвер {primary_gpu.get('driver_version') or 'установлен'}",
                "detail": f"Запаса видеопамяти ({vram_gb:g} ГБ) достаточно для комфортных текстур на {res_tier}. {vendor_lag}",
            }
        )

    # 6f. CPU Clocks & L3 Cache
    if cpu_cores > 0:
        ghz = round(cpu_cur_mhz / 1000.0, 2) if cpu_cur_mhz else 0.0
        l3_str = f" · L3 {l3_mb:g} МБ" if l3_mb > 0 else ""
        if 0 < l3_mb <= 16 and cpu_vendor == "AMD":
            recommendations.append(
                {
                    "id": "cpu_l3_cache",
                    "category": "CPU · Частота и кэш",
                    "severity": "info",
                    "title": f"{cpu_name} ({cpu_cores}C/{cpu_threads}T · {ghz} ГГц{l3_str})",
                    "measured": f"Частота ~{cpu_cur_mhz} МГц · L3 {l3_mb:g} МБ",
                    "detail": "У процессоров с кэшем L3 16 МБ (архитектура Cezanne) минимальные кадры (1% Low) сильнее зависят от частоты ОЗУ и таймингов (tRFC / CL). Держите план питания «Высокая производительность» и стабильный буст.",
                }
            )
        elif cpu_cores < 6:
            recommendations.append(
                {
                    "id": "cpu_cores_low",
                    "category": "CPU · Ядра и частота",
                    "severity": "warn",
                    "title": f"{cpu_name} ({cpu_cores} ядра · {ghz} ГГц)",
                    "measured": f"{cpu_cores}C / {cpu_threads}T · ~{cpu_cur_mhz} МГц",
                    "detail": "Менее 6 физических ядер может стать узким местом в CS2, PUBG, Fortnite и Warzone. Закрывайте фоновые приложения («Игровой буст») и снижайте эффекты/частицы.",
                }
            )
        else:
            recommendations.append(
                {
                    "id": "cpu_ok",
                    "category": "CPU · Частота и кэш",
                    "severity": "ok",
                    "title": f"{cpu_name} ({cpu_cores}C/{cpu_threads}T · {ghz} ГГц{l3_str})",
                    "measured": f"~{cpu_cur_mhz} МГц",
                    "detail": "Хороший запас по ядрам и частоте для современных соревновательных игр.",
                }
            )

    # 6g. Windows System Timer Resolution
    cur_timer = float(timer.get("current_ms") or 0.0)
    max_timer = float(timer.get("max_ms") or 0.5)
    if cur_timer > 2.5:
        recommendations.append(
            {
                "id": "win_timer",
                "category": "Тайминги системы",
                "severity": "info",
                "title": f"Системный таймер Windows: {cur_timer:.2f} мс",
                "measured": f"Текущий {cur_timer:.2f} мс (мин. шаг {max_timer:.2f} мс)",
                "detail": "В простое Windows использует шаг таймера ~15.6 мс; во время игры он должен автоматически снижаться до 0.5–1.0 мс. Убедитесь, что Game Mode включён.",
            }
        )
    elif cur_timer > 0:
        recommendations.append(
            {
                "id": "win_timer",
                "category": "Тайминги системы",
                "severity": "ok",
                "title": f"Системный таймер Windows: {cur_timer:.2f} мс",
                "measured": f"Шаг {cur_timer:.2f} мс (доступно {max_timer:.2f} мс)",
                "detail": "Высокое разрешение системного таймера активно — задержки планировщика минимальны.",
            }
        )

    # 6h. Display Refresh Rate
    if max_hz > cur_hz + 10:
        recommendations.append(
            {
                "id": "display_hz",
                "category": "Монитор · Герцовка",
                "severity": "critical" if cur_hz <= 75 else "warn",
                "title": f"Монитор работает на {cur_hz} Гц вместо {max_hz} Гц",
                "measured": f"{width}×{height} @ {cur_hz} Гц (макс. {max_hz} Гц)",
                "detail": f"Откройте «Параметры экрана → Расширенные параметры дисплея» и переключите частоту на {max_hz} Гц (если режим {width}×{height} поддерживает {max_hz} Гц).",
            }
        )

    mobo = sm.get("motherboard") or {}
    mobo_name = " ".join(x for x in (mobo.get("manufacturer", ""), mobo.get("product", "")) if x).strip()
    bios = sm.get("bios") or {}

    return {
        "cpu": {
            "name": cpu_name,
            "vendor": cpu_vendor,
            "cores": cpu_cores,
            "threads": cpu_threads,
            "current_mhz": cpu_cur_mhz,
            "max_mhz": cpu_max_mhz,
            "l1_kb": l1_kb,
            "l2_mb": l2_mb,
            "l3_mb": l3_mb,
            "score": cpu_score,
        },
        "gpu": primary_gpu,
        "all_gpus": gpu_list,
        "ram": ram_info,
        "motherboard": {
            "name": mobo_name or "Не определена",
            "bios_version": bios.get("version", ""),
            "bios_date": bios.get("date", ""),
        },
        "display": {
            "width": width,
            "height": height,
            "current_hz": cur_hz,
            "max_hz": max_hz,
            "res_tier": res_tier,
        },
        "timer": timer,
        "summary": {
            "pc_tier": pc_tier,
            "pc_tier_label": pc_tier_label,
            "bottleneck": bottleneck,
            "bottleneck_label": bottleneck_label,
            "cpu_score": cpu_score,
            "gpu_score": gpu_score,
            "eff_gpu_score": eff_gpu_score,
        },
        "recommendations": recommendations,
    }


_TIER_FPS_FACTORS: dict[str, tuple[float, float]] = {
    "low": (1.26, 1.09),
    "esports": (1.14, 1.06),
    "medium": (1.00, 1.00),
    "high": (0.74, 0.91),
}


def _calc_tier_fps_for_pc(
    hw: dict[str, Any],
    gprof: dict[str, Any],
    profile: str,
) -> dict[str, Any]:
    """Calculate realistic avg FPS, 1% Low FPS, and active bottleneck for a specific PC + game + tier."""
    cpu = hw.get("cpu") or {}
    gpu = hw.get("gpu") or {}
    ram = hw.get("ram") or {}
    summary = hw.get("summary") or {}

    cpu_score = max(14, int(cpu.get("score") or 50))
    eff_gpu_score = max(14, int(summary.get("eff_gpu_score") or gpu.get("score") or 50))
    vram_gb = float(gpu.get("vram_gb") or 0.0)
    is_igpu = bool(gpu.get("is_integrated"))
    l3_mb = float(cpu.get("l3_mb") or 0.0)
    ram_gb = float(ram.get("total_gb") or 0.0)
    ram_channel = str(ram.get("channel_mode") or "unknown")
    xmp_status = str(ram.get("xmp_status") or "unknown")
    is_2dpc = bool(ram.get("is_2dpc"))
    mixed = bool(ram.get("mixed_modules"))

    ref_gpu = float(gprof.get("ref_gpu_fps") or 160.0)
    ref_cpu = float(gprof.get("ref_cpu_fps") or 170.0)
    vram_low = float(gprof.get("vram_low_gb") or 4.0)
    vram_med = float(gprof.get("vram_med_gb") or 6.0)
    vram_high = float(gprof.get("vram_high_gb") or 8.0)
    ram_rec = float(gprof.get("ram_rec_gb") or 16.0)
    fps_cap = int(gprof.get("fps_cap") or 0)

    gpu_mult, cpu_mult = _TIER_FPS_FACTORS.get(profile, (1.0, 1.0))

    # VRAM pressure multiplier per tier
    vram_mult = 1.0
    if is_igpu:
        vram_mult = 0.85 if profile in ("medium", "high") else 0.94
    elif vram_gb > 0:
        if profile == "high" and vram_gb < vram_high:
            vram_mult = max(0.66, 1.0 - (vram_high - vram_gb) * 0.075)
        elif profile == "medium" and vram_gb < vram_med:
            vram_mult = max(0.76, 1.0 - (vram_med - vram_gb) * 0.065)
        elif profile in ("low", "esports") and vram_gb < vram_low:
            vram_mult = max(0.84, 1.0 - (vram_low - vram_gb) * 0.06)

    # RAM / memory controller multiplier on CPU frame throughput & 1% Low stability
    cpu_ram_mult = 1.0
    low1_pen = 0.0
    if ram_channel in ("single", "single_misplaced"):
        cpu_ram_mult *= 0.84
        low1_pen += 0.11
    if xmp_status == "disabled":
        cpu_ram_mult *= 0.93
        low1_pen += 0.04
    elif xmp_status == "likely_jedec_low":
        cpu_ram_mult *= 0.96
        low1_pen += 0.02
    if 0 < ram_gb < (ram_rec - 1.5):
        cpu_ram_mult *= 0.91
        low1_pen += 0.07
    if is_2dpc and mixed:
        cpu_ram_mult *= 0.97
        low1_pen += 0.02

    gpu_fps = ref_gpu * ((eff_gpu_score / 55.0) ** 1.22) * gpu_mult * vram_mult
    cpu_fps = ref_cpu * ((cpu_score / 60.0) ** 1.12) * cpu_mult * cpu_ram_mult

    # Smooth-min bottleneck model (frames wait for max(T_gpu, T_cpu))
    lo = min(gpu_fps, cpu_fps)
    hi = max(gpu_fps, cpu_fps, 1.0)
    avg_fps = lo * (0.93 + 0.07 * (lo / hi))
    if fps_cap > 0:
        avg_fps = min(avg_fps, float(fps_cap))
    avg_fps_int = max(18, min(600, int(round(avg_fps))))

    # 1% Low ratio calibrated by L3 cache, RAM & VRAM pressure
    low1_ratio = 0.72 - low1_pen
    if l3_mb >= 64:
        low1_ratio += 0.05
    elif 0 < l3_mb <= 16:
        low1_ratio -= 0.04
    if vram_mult < 0.95:
        low1_ratio -= min(0.10, (1.0 - vram_mult) * 0.5)
    low1_ratio = max(0.44, min(0.82, low1_ratio))
    low1_fps_int = max(12, min(avg_fps_int - 2, int(round(avg_fps_int * low1_ratio))))

    # Effective share of GPU vs CPU limitation for THIS game & tier
    gpu_share = cpu_fps / (gpu_fps + cpu_fps) if (gpu_fps + cpu_fps) > 0 else 0.5
    cpu_share = 1.0 - gpu_share
    if gpu_fps < cpu_fps * 0.88:
        limiter = "vram" if vram_mult < 0.92 else "gpu"
    elif cpu_fps < gpu_fps * 0.88:
        limiter = "cpu"
    else:
        limiter = "balanced"

    return {
        "avg_fps": avg_fps_int,
        "low1_fps": low1_fps_int,
        "gpu_fps": round(gpu_fps, 1),
        "cpu_fps": round(cpu_fps, 1),
        "gpu_share": round(gpu_share, 3),
        "cpu_share": round(cpu_share, 3),
        "limiter": limiter,
        "vram_pressure": vram_mult < 0.95,
    }


def _issue_fps_weight(rec: dict[str, Any]) -> tuple[float, float]:
    """Split a single config audit issue's FPS cost into (gpu_cost_pct, cpu_cost_pct)."""
    fmin = float(rec.get("fps_min") or 0)
    fmax = float(rec.get("fps_max") or 0)
    mid = (fmin + fmax) / 2.0
    if mid <= 0:
        return (0.0, 0.0)
    key_l = str(rec.get("key") or "").lower()
    lbl_l = str(rec.get("label") or "").lower()
    # Classify whether this setting primarily stresses GPU, CPU, or both
    if any(t in key_l or t in lbl_l for t in ("chunk", "renderdistance", "simulation", "viewdistance", "draw", "lod")):
        return (mid * 0.35, mid * 0.65)
    if any(t in key_l or t in lbl_l for t in ("particle", "effect", "foliage", "grass")):
        return (mid * 0.60, mid * 0.40)
    if any(t in key_l or t in lbl_l for t in ("shadow", "тени")):
        return (mid * 0.72, mid * 0.28)
    return (mid * 0.88, mid * 0.12)


def estimate_fps_for_pc(
    hw: dict[str, Any],
    game_id: str,
    *,
    profile: str = "esports",
    before_audit: dict[str, Any] | None = None,
    after_audit: dict[str, Any] | None = None,
    applied: bool = False,
) -> dict[str, Any]:
    """Calculate personalized, hardware-calibrated FPS & post-optimization gain for this PC and game.

    Unlike static fake percentages, the estimated gain is computed from:
    1) Actual GPU/VRAM, CPU/L3, RAM channel/XMP, and display resolution/Hz of THIS PC;
    2) Actual suboptimal parameters found in the user's real game config (before vs after);
    3) True GPU-bound vs CPU-bound coupling (lowering GPU settings yields less gain on a CPU-bound PC).
    """
    gprof = GAME_HARDWARE_PROFILES.get(
        game_id,
        {
            "name": game_id,
            "gpu_demand": 6,
            "cpu_demand": 6,
            "vram_low_gb": 4.0,
            "vram_med_gb": 6.0,
            "vram_high_gb": 8.0,
            "ram_min_gb": 8,
            "ram_rec_gb": 16,
            "ref_gpu_fps": 160,
            "ref_cpu_fps": 170,
            "supports_reflex": False,
            "supports_fsr": False,
            "competitive": True,
        },
    )

    cpu = hw.get("cpu") or {}
    gpu = hw.get("gpu") or {}
    disp = hw.get("display") or {}
    gpu_name = str(gpu.get("name") or "GPU")
    cpu_name = str(cpu.get("name") or "CPU")
    vram_gb = float(gpu.get("vram_gb") or 0.0)
    res_tier = str(disp.get("res_tier") or "1080p")
    cur_hz = int(disp.get("current_hz") or 60)
    gpu_vendor = str(gpu.get("vendor") or "Other")

    # Compute projected FPS for all 4 tiers on THIS PC
    tier_raw = {
        pid: _calc_tier_fps_for_pc(hw, gprof, pid)
        for pid in ("low", "medium", "high", "esports")
    }
    target = tier_raw.get(profile, tier_raw["esports"])
    after_avg = int(target["avg_fps"])
    after_1low = int(target["low1_fps"])
    gpu_share = float(target["gpu_share"])
    cpu_share = float(target["cpu_share"])

    has_before = isinstance(before_audit, dict) and bool(before_audit.get("has_config"))
    before_recs = list(before_audit.get("recommendations") or []) if has_before else []
    after_recs = (
        list(after_audit.get("recommendations") or [])
        if isinstance(after_audit, dict) and after_audit.get("has_config")
        else []
    )

    # Identify issues that were fixed (or would be fixed by applying a clean preset)
    if applied and isinstance(after_audit, dict) and after_audit.get("has_config"):
        remaining_keys = {str(r.get("key") or "").lower() for r in after_recs}
        fixed_recs = [r for r in before_recs if str(r.get("key") or "").lower() not in remaining_keys]
    else:
        # In preview mode, estimate which current config issues are solved by the selected tier
        if profile == "high":
            # High keeps heavy graphics, mainly fixes V-Sync / Reflex / Motion Blur
            fixed_recs = [
                r for r in before_recs
                if r.get("impact") in ("Input Lag", "Точность") or "blur" in str(r.get("key") or "").lower()
            ]
        elif profile == "medium":
            # Medium fixes critical FPS hogs + latency issues (partial credit for heavy settings)
            fixed_recs = [
                r for r in before_recs
                if r.get("severity") == "critical" or r.get("impact") in ("Input Lag", "Точность")
            ]
        else:
            fixed_recs = list(before_recs)

    # Compute realistic hardware-weighted gain ratio from the actually fixed settings
    gpu_drag_pct = 0.0
    cpu_drag_pct = 0.0
    vsync_fixed = False
    reflex_fixed = False
    for rec in fixed_recs:
        g_cost, c_cost = _issue_fps_weight(rec)
        gpu_drag_pct += g_cost
        cpu_drag_pct += c_cost
        kl = str(rec.get("key") or "").lower()
        ll = str(rec.get("label") or "").lower()
        if "vsync" in kl or "v-sync" in ll:
            vsync_fixed = True
        if "reflex" in kl or "low_latency" in kl or "latency" in kl or "reflex" in ll:
            reflex_fixed = True

    # Diminishing returns (settings don't stack linearly) + bottleneck weighting
    # On a GPU-bound PC, gpu_share ~ 0.65-0.80 -> GPU tweaks have strong effect.
    # On a CPU-bound PC, gpu_share ~ 0.20-0.35 -> GPU tweaks give smaller, honest effect.
    raw_weighted = (gpu_drag_pct * (0.45 + 0.95 * gpu_share)) + (cpu_drag_pct * (0.45 + 0.95 * cpu_share))
    # For "low" profile with FSR/render scale reduction, add realistic upscaling/low-detail headroom on GPU-bound PCs
    if profile == "low" and has_before and fixed_recs and gpu_share >= 0.55:
        raw_weighted += 5.0 * gpu_share
    # Diminishing-returns curve capped strictly at 42% (never unrealistic 100% claims)
    gain_ratio = min(0.42, (raw_weighted / 100.0) / (1.0 + (raw_weighted / 100.0) * 0.65)) if raw_weighted > 0 else 0.0

    if has_before:
        if gain_ratio > 0.005:
            before_avg = max(15, int(round(after_avg / (1.0 + gain_ratio))))
        else:
            before_avg = after_avg

        # If V-Sync was enabled before optimization, FPS was capped at monitor Hz
        if vsync_fixed and before_avg > cur_hz and cur_hz >= 60:
            before_avg = cur_hz

        vram_relief = bool(target["vram_pressure"] or (0 < vram_gb <= float(gprof.get("vram_med_gb") or 6.0)))
        low1_gain_ratio = min(0.48, gain_ratio * 1.18 + (0.05 if (vram_relief and gain_ratio > 0.04) else 0.0))
        if low1_gain_ratio > 0.005:
            before_1low = max(12, int(round(after_1low / (1.0 + low1_gain_ratio))))
        else:
            before_1low = after_1low
        if before_1low > before_avg:
            before_1low = max(12, before_avg - 4)
        source = "config_diff" if applied else "config_audit"
    else:
        # No config file yet: compare selected tier against Medium baseline
        med_base = tier_raw["medium"]
        before_avg = int(med_base["avg_fps"])
        before_1low = int(med_base["low1_fps"])
        source = "hardware_baseline"

    delta_fps = after_avg - before_avg
    delta_pct = int(round((delta_fps / before_avg) * 100)) if before_avg > 0 else 0
    delta_1low_fps = after_1low - before_1low
    delta_1low_pct = int(round((delta_1low_fps / before_1low) * 100)) if before_1low > 0 else 0

    # Input lag assessment
    if vsync_fixed and reflex_fixed and gpu_vendor == "NVIDIA":
        input_lag_note = "−20–35 мс (выкл. V-Sync + NVIDIA Reflex)"
    elif vsync_fixed:
        input_lag_note = "−15–30 мс (отключён V-Sync)"
    elif reflex_fixed:
        input_lag_note = (
            "−5–12 мс (NVIDIA Reflex On+Boost)"
            if gpu_vendor == "NVIDIA"
            else "Снижен буфер кадров (включите AMD Anti-Lag в драйвере)"
        )
    elif fixed_recs:
        input_lag_note = "−2–6 мс за счёт более короткого времени кадра"
    else:
        input_lag_note = "Задержка уже минимальна"

    # Bottleneck explanation tailored to THIS PC + THIS game
    limiter = target["limiter"]
    if limiter == "vram":
        limiting_factor = f"Упор в видеопамять: {gpu_name} ({vram_gb:g} ГБ VRAM)"
    elif limiter == "gpu":
        limiting_factor = f"Упор в видеокарту: {gpu_name} ({res_tier})"
    elif limiter == "cpu":
        limiting_factor = f"Упор в процессор: {cpu_name}"
    else:
        limiting_factor = f"Сбалансированная связка ({cpu_name} + {gpu_name})"

    # Monitor Hz comparison
    if after_avg >= cur_hz:
        monitor_status = f"Раскрывает ваш монитор {cur_hz} Гц (~{after_avg} FPS)"
    else:
        shortfall = cur_hz - after_avg
        monitor_status = f"До {cur_hz} Гц монитора не хватает ~{shortfall} FPS ({limiting_factor})"

    # Per-tier projected FPS & gain relative to current config (or Medium baseline)
    tier_fps: dict[str, dict[str, Any]] = {}
    for pid in ("low", "medium", "high", "esports"):
        t = tier_raw[pid]
        t_avg = int(t["avg_fps"])
        t_low1 = int(t["low1_fps"])
        if has_before:
            # Estimate relative to current before_avg
            t_delta = t_avg - before_avg if pid == profile else t_avg - max(before_avg, int(round(before_avg)))
            # When comparing other tiers to current config, keep consistent anchor:
            # if config is already optimal (delta_fps == 0 for recommended/current), compare vs current tier
            if not fixed_recs and not before_recs:
                t_delta = t_avg - after_avg
            t_pct = int(round((t_delta / max(1, before_avg)) * 100)) if (fixed_recs or before_recs) else int(round(((t_avg - after_avg) / max(1, after_avg)) * 100))
        else:
            med_avg = int(tier_raw["medium"]["avg_fps"])
            t_delta = t_avg - med_avg
            t_pct = int(round((t_delta / max(1, med_avg)) * 100))

        if t_delta > 2:
            t_label = f"~{t_avg} FPS (+{t_delta} / +{t_pct}%)"
        elif t_delta < -2:
            t_label = f"~{t_avg} FPS ({t_delta} / {t_pct}%)"
        else:
            t_label = f"~{t_avg} FPS (1% Low ~{t_low1})"

        tier_fps[pid] = {
            "avg_fps": t_avg,
            "low1_fps": t_low1,
            "delta_fps": t_delta,
            "delta_pct": t_pct,
            "label": t_label,
        }

    # Build human-readable summary note
    if applied:
        if len(fixed_recs) == 0 and delta_fps <= 0:
            note = (
                f"Настройки {gprof['name']} уже были близки к оптимальным для вашего ПК ({gpu_name}, {res_tier}), "
                f"поэтому заметного прироста FPS (+0%) повторное применение не даёт. Для дальнейшего роста нужен апгрейд железа."
            )
        else:
            note = (
                f"Расчёт выполнен относительно вашего ПК ({cpu_name} + {gpu_name}, {res_tier}) по реально исправленным параметрам конфига "
                f"({len(fixed_recs)}). Это расчётная оценка — реальный FPS зависит от карты и сцены; 100% прироста одними настройками не бывает."
            )
    elif has_before and len(before_recs) == 0:
        note = (
            f"Текущий конфиг {gprof['name']} уже оптимален для вашего ПК — расчётный уровень ~{after_avg} FPS (1% Low ~{after_1low} FPS)."
        )
    elif has_before:
        note = (
            f"Расчёт под ваш ПК ({cpu_name} + {gpu_name}, {res_tier}) на основе {len(before_recs)} проблемных настроек в реальном конфиге. "
            f"Фактический FPS зависит от карты и нагрузки в бою."
        )
    else:
        note = (
            f"Расчётная производительность {gprof['name']} на вашем ПК ({gpu_name}, {res_tier}) — конфиг пока не найден, сравнение дано относительно профиля «Средний ПК»."
        )

    fixed_items = [
        {
            "label": str(r.get("label") or ""),
            "before": str(r.get("current") or ""),
            "after": str(r.get("recommended") or ""),
            "impact": str(r.get("impact") or ""),
        }
        for r in fixed_recs[:6]
    ]

    score_before = before_audit.get("score") if has_before else None
    grade_before = before_audit.get("grade") if has_before else None
    has_after = isinstance(after_audit, dict) and bool(after_audit.get("has_config"))
    score_after = after_audit.get("score") if has_after else (100 if has_before else None)
    grade_after = after_audit.get("grade") if has_after else ("S" if has_before else None)

    pc_label = f"{cpu_name} · {gpu_name}{f' ({vram_gb:g} ГБ)' if vram_gb > 0 else ''} · {res_tier} @ {cur_hz} Гц"

    return {
        "game_id": game_id,
        "game_name": gprof["name"],
        "profile": profile,
        "applied": bool(applied),
        "source": source,
        "pc_label": pc_label,
        "before_avg_fps": before_avg,
        "after_avg_fps": after_avg,
        "delta_fps": delta_fps,
        "delta_pct": delta_pct,
        "before_1low_fps": before_1low,
        "after_1low_fps": after_1low,
        "delta_1low_fps": delta_1low_fps,
        "delta_1low_pct": delta_1low_pct,
        "input_lag_note": input_lag_note,
        "limiting_factor": limiting_factor,
        "limiter": limiter,
        "monitor_hz": cur_hz,
        "monitor_status": monitor_status,
        "fixed_count": len(fixed_recs),
        "fixed_items": fixed_items,
        "score_before": score_before,
        "score_after": score_after,
        "grade_before": grade_before,
        "grade_after": grade_after,
        "note": note,
        "tier_fps": tier_fps,
    }


def recommend_for_game(
    hw: dict[str, Any],
    game_id: str,
    audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute honest, hardware-driven preset recommendation and per-tier assessments for a specific game."""
    gprof = GAME_HARDWARE_PROFILES.get(
        game_id,
        {
            "name": game_id,
            "gpu_demand": 6,
            "cpu_demand": 6,
            "vram_low_gb": 4.0,
            "vram_med_gb": 6.0,
            "vram_high_gb": 8.0,
            "ram_min_gb": 8,
            "ram_rec_gb": 16,
            "supports_reflex": False,
            "supports_fsr": False,
            "competitive": True,
        },
    )

    cpu = hw.get("cpu") or {}
    gpu = hw.get("gpu") or {}
    ram = hw.get("ram") or {}
    disp = hw.get("display") or {}
    summary = hw.get("summary") or {}

    cpu_score = int(cpu.get("score") or 50)
    eff_gpu_score = int(summary.get("eff_gpu_score") or gpu.get("score") or 50)
    vram_gb = float(gpu.get("vram_gb") or 0.0)
    ram_gb = float(ram.get("total_gb") or 0.0)
    gpu_vendor = str(gpu.get("vendor") or "Other")
    gpu_name = str(gpu.get("name") or "GPU")
    is_igpu = bool(gpu.get("is_integrated"))
    res_tier = str(disp.get("res_tier") or "1080p")
    cur_hz = int(disp.get("current_hz") or 60)

    gpu_demand = int(gprof["gpu_demand"])
    cpu_demand = int(gprof["cpu_demand"])
    vram_med = float(gprof["vram_med_gb"])
    vram_high = float(gprof["vram_high_gb"])

    # Compute effective hardware headroom against THIS game's GPU & CPU demand
    gpu_margin = eff_gpu_score - (gpu_demand * 7.5)
    cpu_margin = cpu_score - (cpu_demand * 6.5)
    vram_tight = 0 < vram_gb <= (vram_med - 0.5)
    vram_ok_high = vram_gb == 0 or vram_gb >= vram_high

    # Choose the single most honest recommended preset for THIS PC + THIS game
    if is_igpu or gpu_margin < -12 or (vram_tight and gpu_demand >= 7):
        rec_profile = "low"
        rec_reason = (
            f"Для {gprof['name']} на {gpu_name} ({vram_gb:g} ГБ VRAM, {res_tier}) профиль «Слабый ПК» "
            f"снимает перегрузку GPU/видеопамяти и даёт наиболее стабильный фреймтайм."
        )
    elif gpu_margin < 4 or vram_tight or cpu_margin < -4:
        # Mid-range or VRAM-constrained on lighter/competitive shooters -> Esports (low visual clutter, safe VRAM)
        if gprof.get("competitive"):
            rec_profile = "esports"
            rec_reason = (
                f"Связка {cpu.get('name', 'CPU')} + {gpu_name} ({vram_gb:g} ГБ VRAM, {res_tier}) лучше всего раскрывается "
                f"в профиле «Киберспорт»: минимальная нагрузка на VRAM, чистая видимость врагов и низкая задержка."
            )
        else:
            rec_profile = "low" if vram_tight else "medium"
            rec_reason = (
                f"На {gpu_name} ({vram_gb:g} ГБ VRAM) для {gprof['name']} оптимален умеренный профиль без тяжёлых теней и переполнения видеопамяти."
            )
    elif gpu_margin >= 20 and cpu_margin >= 10 and vram_ok_high:
        rec_profile = "esports" if (gprof.get("competitive") and cur_hz >= 144) else "high"
        rec_reason = (
            f"Ваш ПК ({gpu_name}, {vram_gb:g} ГБ VRAM, {cur_hz} Гц) уверенно тянет {gprof['name']} на {res_tier}: "
            + (
                f"для {cur_hz} Гц и соревновательной игры лучше всего подойдёт «Киберспорт» (или «Мощный ПК» ради графики)."
                if rec_profile == "esports"
                else "можно смело ставить «Мощный ПК» для высокой чёткости без V-Sync."
            )
        )
    else:
        rec_profile = "esports" if gprof.get("competitive") else "medium"
        rec_reason = (
            f"Под ваш ПК ({gpu_name}, {res_tier}, {cur_hz} Гц) для {gprof['name']} оптимален баланс между стабильным FPS и чёткостью картинки."
        )

    # Honest per-tier assessments (replaces hardcoded "+35-55% FPS" tags)
    tier_assessments: dict[str, dict[str, str]] = {}

    # LOW tier assessment
    if rec_profile == "low":
        tier_assessments["low"] = {
            "fit": "recommended",
            "tag": f"★ Рекомендуется ({gpu_name[:22]})",
            "note": f"Снижает нагрузку на GPU и укладывается в {vram_gb:g} ГБ VRAM." if vram_gb > 0 else "Максимальная разгрузка GPU и CPU.",
        }
    elif gpu_margin >= 18:
        tier_assessments["low"] = {
            "fit": "overkill",
            "tag": "Избыточно для вашего GPU",
            "note": f"{gpu_name} позволяет более высокую чёткость без потери плавности.",
        }
    else:
        tier_assessments["low"] = {
            "fit": "good",
            "tag": "Макс. запас по GPU / VRAM",
            "note": "Подходит, если нужен максимальный запас кадров в тяжёлых сценах.",
        }

    # MEDIUM tier assessment
    if rec_profile == "medium":
        tier_assessments["medium"] = {
            "fit": "recommended",
            "tag": f"★ Рекомендуется ({res_tier})",
            "note": "Сбалансированная нагрузка под ваш CPU и GPU.",
        }
    elif vram_tight and gpu_demand >= 7:
        tier_assessments["medium"] = {
            "fit": "heavy",
            "tag": f"Впритык для {vram_gb:g} ГБ VRAM",
            "note": f"В {gprof['name']} рекомендуется ≥{vram_med:g} ГБ VRAM для средних текстур.",
        }
    else:
        tier_assessments["medium"] = {
            "fit": "good",
            "tag": "Баланс графики и FPS",
            "note": "Комфортная картинка без тяжёлых эффектов и V-Sync.",
        }

    # HIGH tier assessment
    if rec_profile == "high":
        tier_assessments["high"] = {
            "fit": "recommended",
            "tag": f"★ Рекомендуется ({vram_gb:g} ГБ VRAM)" if vram_gb > 0 else "★ Рекомендуется для вашего ПК",
            "note": "Ваш GPU справляется с высокой детализацией на текущем разрешении.",
        }
    elif not vram_ok_high or gpu_margin < 10:
        tier_assessments["high"] = {
            "fit": "heavy",
            "tag": f"Тяжело · нужно ≥{vram_high:g} ГБ VRAM" if not vram_ok_high else "Высокая нагрузка на GPU",
            "note": f"На {gpu_name} ({vram_gb:g} ГБ VRAM) возможны просадки 1% Low и статтеры.",
        }
    else:
        tier_assessments["high"] = {
            "fit": "good",
            "tag": "Высокое качество · запас есть",
            "note": "Подойдёт, если чёткость картинки важнее максимального FPS.",
        }

    # ESPORTS tier assessment
    if rec_profile == "esports":
        tier_assessments["esports"] = {
            "fit": "recommended",
            "tag": f"★ Рекомендуется · отклик ({cur_hz} Гц)",
            "note": "Лучший баланс видимости врагов и минимального Input Lag для вашего ПК.",
        }
    elif is_igpu or (vram_tight and gpu_demand >= 7):
        tier_assessments["esports"] = {
            "fit": "good",
            "tag": "Турнирная видимость · следите за VRAM",
            "note": f"Хороший отклик, но на {vram_gb:g} ГБ VRAM профиль «Слабый ПК» даст стабильнее 1% Low.",
        }
    else:
        tier_assessments["esports"] = {
            "fit": "good",
            "tag": "Приоритет видимости и отклика",
            "note": "Минимум визуального мусора и максимальная стабильность кадров.",
        }

    # Game-specific hardware adjustments tailored to THIS PC
    game_tips: list[str] = []
    if gprof.get("supports_reflex"):
        if gpu_vendor == "AMD":
            game_tips.append(
                f"Видеокарта AMD ({gpu_name}): настройка NVIDIA Reflex в игре не активна — включите AMD Anti-Lag в драйвере Adrenalin."
            )
        elif gpu_vendor == "NVIDIA":
            game_tips.append(
                f"Видеокарта NVIDIA ({gpu_name}): используйте NVIDIA Reflex On+Boost для снижения задержки рендера."
            )
    if 0 < vram_gb < vram_med:
        game_tips.append(
            f"Лимит видеопамяти ({vram_gb:g} ГБ из рекомендуемых {vram_med:g}+ ГБ): держите текстуры и тени на минимуме, отключите MSAA 4×/8×."
        )
    if gprof.get("supports_fsr") and (is_igpu or gpu_margin < -5):
        game_tips.append(
            f"Для {gpu_name} на {res_tier} при нехватке FPS поможет апскейл FSR Quality/Balanced."
        )
    if 0 < ram_gb < (float(gprof["ram_rec_gb"]) - 1.5):
        game_tips.append(
            f"{gprof['name']} требовательна к ОЗУ (желательно {gprof['ram_rec_gb']} ГБ, у вас {ram_gb:g} ГБ) — закрывайте браузер перед игрой."
        )
    if ram.get("channel_mode") in ("single", "single_misplaced"):
        game_tips.append(
            "ОЗУ работает в 1 канале — это сильно бьёт по 1% Low FPS; включение Dual Channel даст больший эффект, чем правка конфига."
        )
    if ram.get("xmp_status") == "disabled":
        game_tips.append(
            f"В BIOS не включён XMP/EXPO ({ram.get('configured_mhz')} вместо {ram.get('rated_mhz')} MT/s) — включите его для стабильных 1% Low."
        )
    if cur_hz < int(disp.get("max_hz") or cur_hz) - 10:
        game_tips.append(
            f"Монитор работает на {cur_hz} Гц вместо {disp.get('max_hz')} Гц — переключите герцовку в Windows."
        )

    # Honest config-audit synthesis (no made-up FPS gain if config is already clean!)
    audit_note = ""
    if isinstance(audit, dict):
        if not audit.get("has_config"):
            audit_note = "Конфиг игры пока не найден — после обнаружения файла покажем точный список проблемных параметров."
        elif int(audit.get("issues_count") or 0) == 0:
            audit_note = "Ваш текущий конфиг уже настроен оптимально: повторное применение пресета не даст дополнительного прироста FPS."
        else:
            audit_note = (
                f"В вашем реальном конфиге найдено {audit['issues_count']} неоптимальных параметров "
                f"(оценка {audit.get('score', 0)}/100) — их исправление напрямую разгрузит "
                f"{'GPU/VRAM' if summary.get('bottleneck') in ('gpu', 'vram') else 'систему'} и снизит Input Lag."
            )

    fps_estimate = estimate_fps_for_pc(
        hw,
        game_id,
        profile=rec_profile,
        before_audit=audit,
        applied=False,
    )

    return {
        "game_id": game_id,
        "recommended_profile": rec_profile,
        "reason": rec_reason,
        "bottleneck": summary.get("bottleneck", "balanced"),
        "bottleneck_label": summary.get("bottleneck_label", ""),
        "gpu_vendor": gpu_vendor,
        "vram_gb": vram_gb,
        "res_tier": res_tier,
        "target_hz": cur_hz,
        "tier_assessments": tier_assessments,
        "fps_estimate": fps_estimate,
        "game_tips": game_tips,
        "audit_note": audit_note,
        "upgrade_plan": suggest_upgrades_for_game(hw, game_id),
    }


def detect_platform_socket(hw: dict[str, Any]) -> dict[str, str]:
    """Infer CPU socket & DDR platform from CPU model, motherboard name, and SMBIOS DDR type."""
    cpu_name = str((hw.get("cpu") or {}).get("name") or "").lower()
    mobo_name = str((hw.get("motherboard") or {}).get("name") or "").lower()
    ddr = str((hw.get("ram") or {}).get("ddr_type") or "").upper()

    if "amd" in cpu_name or "ryzen" in cpu_name:
        if any(chip in mobo_name for chip in ("x670", "b650", "a620", "x870", "b850", "b840")) or ddr == "DDR5" or re.search(r"ryzen\s*[579]\s*[789]\d{3}", cpu_name):
            return {"socket": "AM5", "ddr": "DDR5", "label": "AMD AM5 (DDR5)"}
        if any(chip in mobo_name for chip in ("a320", "b350", "x370", "b450", "x470", "a520", "b550", "x570")) or re.search(r"ryzen\s*[3579]\s*[12345]\d{3}", cpu_name):
            return {"socket": "AM4", "ddr": "DDR4", "label": "AMD AM4 (DDR4)"}
        return {"socket": "AMD", "ddr": ddr or "DDR4", "label": f"AMD ({ddr or 'DDR4'})"}

    if "intel" in cpu_name or re.search(r"\bi[3579]-\d", cpu_name) or "ultra " in cpu_name:
        if "ultra " in cpu_name or any(chip in mobo_name for chip in ("z890", "b860", "h810")):
            return {"socket": "LGA1851", "ddr": "DDR5", "label": "Intel LGA1851 (DDR5)"}
        if re.search(r"i[3579]-1[234]\d{3}", cpu_name) or any(chip in mobo_name for chip in ("h610", "b660", "h670", "z690", "b760", "h770", "z790")):
            return {"socket": "LGA1700", "ddr": ddr or "DDR4/DDR5", "label": f"Intel LGA1700 ({ddr or 'DDR4/DDR5'})"}
        if re.search(r"i[3579]-1[01]\d{3}", cpu_name) or any(chip in mobo_name for chip in ("h410", "b460", "z490", "h510", "b560", "z590")):
            return {"socket": "LGA1200", "ddr": "DDR4", "label": "Intel LGA1200 (DDR4)"}
        if re.search(r"i[3579]-[6789]\d{3}", cpu_name):
            return {"socket": "LGA1151", "ddr": "DDR4", "label": "Intel LGA1151 (DDR4)"}
        return {"socket": "Intel", "ddr": ddr or "DDR4", "label": f"Intel ({ddr or 'DDR4'})"}

    return {"socket": "Unknown", "ddr": ddr or "DDR4", "label": ddr or "ПК"}


def suggest_upgrades_for_game(hw: dict[str, Any], game_id: str) -> dict[str, Any]:
    """Build a prioritized, platform-aware hardware upgrade roadmap for a specific game."""
    gprof = GAME_HARDWARE_PROFILES.get(
        game_id,
        {
            "name": game_id,
            "gpu_demand": 6,
            "cpu_demand": 6,
            "vram_low_gb": 4.0,
            "vram_med_gb": 6.0,
            "vram_high_gb": 8.0,
            "ram_min_gb": 8,
            "ram_rec_gb": 16,
            "supports_reflex": False,
            "supports_fsr": False,
            "competitive": True,
        },
    )

    cpu = hw.get("cpu") or {}
    gpu = hw.get("gpu") or {}
    ram = hw.get("ram") or {}
    disp = hw.get("display") or {}
    mobo = hw.get("motherboard") or {}
    summary = hw.get("summary") or {}
    platform = detect_platform_socket(hw)

    cpu_name = str(cpu.get("name") or "CPU")
    cpu_score = int(cpu.get("score") or 50)
    cpu_l3 = float(cpu.get("l3_mb") or 0.0)
    gpu_name = str(gpu.get("name") or "GPU")
    gpu_score = int(gpu.get("score") or 50)
    eff_gpu_score = int(summary.get("eff_gpu_score") or gpu_score)
    vram_gb = float(gpu.get("vram_gb") or 0.0)
    is_igpu = bool(gpu.get("is_integrated"))
    ram_gb = float(ram.get("total_gb") or 0.0)
    ram_channel = str(ram.get("channel_mode") or "unknown")
    ram_slots = int(ram.get("total_slots") or 0)
    ram_sticks = int(ram.get("stick_count") or 0)
    ram_mixed = bool(ram.get("mixed_modules"))
    ram_2dpc = bool(ram.get("is_2dpc"))
    res_tier = str(disp.get("res_tier") or "1080p")
    cur_hz = int(disp.get("current_hz") or 60)
    max_hz = int(disp.get("max_hz") or cur_hz)
    mobo_name = str(mobo.get("name") or "")

    gpu_demand = int(gprof["gpu_demand"])
    cpu_demand = int(gprof["cpu_demand"])
    vram_med = float(gprof["vram_med_gb"])
    vram_high = float(gprof["vram_high_gb"])
    ram_rec = float(gprof["ram_rec_gb"])

    gpu_gap = (gpu_demand * 8.0) - eff_gpu_score
    cpu_gap = (cpu_demand * 7.5) - cpu_score
    vram_deficit = (0 < vram_gb < vram_med) or is_igpu
    ram_deficit = 0 < ram_gb < (ram_rec - 1.5)

    steps: list[dict[str, Any]] = []

    # 1. Single-channel RAM fix (highest bang-for-buck if present!)
    if ram_channel == "single":
        steps.append(
            {
                "component": "ОЗУ (Dual Channel)",
                "priority_score": 98,
                "impact_label": "Главный дешёвый прирост",
                "severity": "critical",
                "current": f"{ram_gb:g} ГБ · 1 планка ({ram.get('ddr_type', 'DDR')})",
                "why": f"В {gprof['name']} одноканальная память режет пропускную способность вдвое и вызывает фризы 1% Low. Добавление второй планки даёт один из самых заметных приростов на рубль.",
                "options": [
                    f"Докупить вторую аналогичную планку {ram.get('ddr_type', 'DDR4')} (в слоты A2+B2)",
                    f"Или поставить парный комплект 2×16 ГБ ({'DDR5-6000 CL30' if platform['ddr'] == 'DDR5' else 'DDR4-3200/3600 CL16'})",
                ],
            }
        )
    elif ram_channel == "single_misplaced":
        steps.append(
            {
                "component": "ОЗУ (Перестановка слотов — 0 ₽)",
                "priority_score": 100,
                "impact_label": "Без вложений (0 ₽)",
                "severity": "critical",
                "current": str(ram.get("channel_label") or "1 канал"),
                "why": "Планки уже куплены, но стоят в одном канале — перестановка в слоты A2 и B2 включит Dual Channel без вложений.",
                "options": ["Переставить модули через один слот (обычно A2 + B2 по схеме материнской платы)"],
            }
        )

    # 2. GPU upgrade analysis
    if is_igpu or gpu_gap > 4 or vram_deficit:
        if is_igpu or (0 < vram_gb <= 4.5):
            gpu_prio = 95 if gpu_demand >= 5 else 85
            gpu_sev = "critical"
            gpu_impact = "Главный прирост FPS"
            if res_tier == "1080p":
                gpu_opts = [
                    "Бюджет (1080p, 8–12 ГБ VRAM): RTX 3060 12 ГБ / RX 6600 8 ГБ / RTX 4060 8 ГБ",
                    "С запасом (1080p 144–240 Гц / 1440p): RTX 4060 Ti / RTX 4070 / RX 7700 XT / RX 7800 XT",
                ]
            else:
                gpu_opts = [
                    f"Оптимум под {res_tier} (12–16 ГБ VRAM): RTX 4070 / RTX 4070 Super / RX 7800 XT",
                    f"Топ под {res_tier}: RTX 4070 Ti Super / RTX 4080 Super / RX 7900 XT",
                ]
            gpu_why = (
                f"Встроенная графика ({gpu_name}) не рассчитана на высокий FPS в {gprof['name']} — установка дискретной видеокарты даст кратный скачок кадров."
                if is_igpu
                else f"Для {gprof['name']} {gpu_name} ({vram_gb:g} ГБ VRAM) — главное узкое место по графике и объёму видеопамяти (желательно ≥{vram_med:g}–{vram_high:g} ГБ VRAM). Замена видеокарты даст наибольший реальный прирост FPS и уберёт статтеры от нехватки VRAM."
            )
        else:
            gpu_prio = 75 if gpu_gap > 12 else 55
            gpu_sev = "warn"
            gpu_impact = "Высокий прирост на " + res_tier
            gpu_opts = [
                f"Средний апгрейд ({res_tier}): RTX 4070 / RTX 4070 Super / RX 7800 XT (12–16 ГБ VRAM)",
                f"Топ ({res_tier} 144–240 Гц): RTX 4070 Ti Super / RTX 4080 Super / RX 7900 XTX",
            ]
            gpu_why = f"В {gprof['name']} на {res_tier} видеокарта {gpu_name} ({vram_gb:g} ГБ VRAM) ограничивает запас кадров на средних/высоких настройках."
        steps.append(
            {
                "component": "Видеокарта (GPU)",
                "priority_score": gpu_prio,
                "impact_label": gpu_impact,
                "severity": gpu_sev,
                "current": f"{gpu_name} ({vram_gb:g} ГБ VRAM)" if vram_gb > 0 else gpu_name,
                "why": gpu_why,
                "options": gpu_opts,
            }
        )

    # 3. CPU upgrade analysis (strictly platform/socket-aware!)
    is_x3d = "x3d" in cpu_name.lower()
    needs_cpu_for_game = (not is_x3d) and (cpu_gap > 0 or (cpu_demand >= 8 and (cpu_score < 76 or (0 < cpu_l3 <= 16))))
    if needs_cpu_for_game:
        sock = platform["socket"]
        if sock == "AM4":
            cpu_opts = [
                "Без замены платы (AM4, оптимум): Ryzen 5 5600 / 5600X (32 МБ L3)",
                "Топ для шутеров на AM4 (без замены платы и ОЗУ): Ryzen 7 5700X3D / 5800X3D (96 МБ L3 — максимальный 1% Low)",
            ]
            board_hint = f" Ваша плата ({mobo_name}, AM4) позволяет обновиться без замены материнки и памяти." if mobo_name and mobo_name != "Не определена" else " Платформа AM4 позволяет обновиться без замены материнской платы и ОЗУ."
        elif sock == "AM5":
            cpu_opts = [
                "Оптимум на AM5: Ryzen 5 7500F / 7600 / 9600X",
                "Топ для игр на AM5: Ryzen 7 7800X3D / 9800X3D (96 МБ L3)",
            ]
            board_hint = " Платформа AM5 поддерживает апгрейд на X3D без замены платы."
        elif sock == "LGA1700":
            cpu_opts = [
                "Оптимум на LGA1700: Core i5-13600KF / i5-14600KF",
                "Топ на LGA1700: Core i7-14700KF (при хорошем охлаждении и VRM)",
            ]
            board_hint = " Обновление возможно в текущий сокет LGA1700 после обновления BIOS."
        elif sock in ("LGA1200", "LGA1151"):
            cpu_opts = [
                "Бюджетный переход на новую платформу: AM4 (B550 + Ryzen 5 5600) или AM5 (B650 + Ryzen 5 7500F + DDR5)",
                "С запасом на годы: AM5 (B650 + Ryzen 7 7800X3D + 32 ГБ DDR5-6000 CL30)",
            ]
            board_hint = f" Платформа {sock} устарела — выгоднее планировать переход на AM5 или LGA1700."
        else:
            cpu_opts = [
                "Оптимум: Ryzen 5 7500F / 7600 (AM5) или Core i5-14600KF",
                "Топ для 1% Low в шутерах: Ryzen 7 7800X3D / 9800X3D",
            ]
            board_hint = ""

        l3_note = (
            f" Кэш L3 ({cpu_l3:g} МБ) ограничивает 1% Low FPS в насыщенных перестрелках {gprof['name']}."
            if 0 < cpu_l3 <= 16 and cpu_demand >= 8
            else f" {gprof['name']} сильно нагружает процессор в бою и при большом числе игроков."
        )
        cpu_prio = 88 if cpu_gap > 10 else 65
        steps.append(
            {
                "component": f"Процессор (CPU · {platform['socket']})",
                "priority_score": cpu_prio,
                "impact_label": "Рост 1% Low и стабильности" if cpu_prio < 80 else "Высокий прирост FPS и 1% Low",
                "severity": "warn" if cpu_prio >= 70 else "info",
                "current": f"{cpu_name} ({cpu.get('cores', 0)}C/{cpu.get('threads', 0)}T{f', L3 {cpu_l3:g} МБ' if cpu_l3 > 0 else ''})",
                "why": f"{l3_note}{board_hint}",
                "options": cpu_opts,
            }
        )

    # 4. RAM capacity / 2DPC mixed-kit upgrade analysis
    if ram_channel not in ("single", "single_misplaced") and (ram_deficit or (ram_2dpc and ram_mixed and ram_gb <= 17)):
        ddr_rec = "DDR5-6000 CL30" if platform["ddr"] == "DDR5" else "DDR4-3600 CL16 (или 3200 CL16)"
        if ram_deficit:
            ram_prio = 82 if ram_gb < 12 else 72
            ram_sev = "critical" if ram_gb < 12 else "warn"
            ram_impact = "Убирает фризы и своп"
            ram_why = (
                f"Для {gprof['name']} желательно {int(ram_rec)} ГБ ОЗУ (у вас {ram_gb:g} ГБ"
                + (f", занято {ram_sticks}/{ram_slots} слотов" if ram_slots > 0 else "")
                + "). Нехватка памяти вызывает резкие подгрузки с диска."
            )
        else:
            ram_prio = 40
            ram_sev = "info"
            ram_impact = "Стабильнее тайминги (1DPC)"
            ram_why = (
                f"Сейчас стоят {ram_sticks} смешанные планки (2DPC) общим объёмом {ram_gb:g} ГБ — в {gprof['name']} объёма хватает, "
                f"но замена на 2×16 ГБ (1DPC) снимет нагрузку с контроллера памяти, позволит ужать тайминги и даст запас на тяжёлые игры."
            )
        steps.append(
            {
                "component": "Оперативная память (RAM)",
                "priority_score": ram_prio,
                "impact_label": ram_impact,
                "severity": ram_sev,
                "current": f"{ram_gb:g} ГБ {ram.get('ddr_type', '')} · {ram.get('configured_mhz', 0)} MT/s ({ram_sticks}/{ram_slots or ram_sticks} слотов)",
                "why": ram_why,
                "options": [
                    f"Парный комплект 2×16 ГБ (32 ГБ) {ddr_rec} в слоты A2+B2 (режим 1DPC)",
                ],
            }
        )

    # 5. Monitor upgrade (if PC is strong enough for >144 FPS but screen is locked at 60–75 Hz)
    if max_hz <= 75 and eff_gpu_score >= 48 and cpu_score >= 55:
        steps.append(
            {
                "component": "Монитор (Герцовка)",
                "priority_score": 68,
                "impact_label": "Плавность и реакция",
                "severity": "info",
                "current": f"{disp.get('width', 1920)}×{disp.get('height', 1080)} @ {max_hz} Гц",
                "why": f"Ваше железо способно выдавать в {gprof['name']} значительно выше {max_hz} FPS, но экран {max_hz} Гц физически не может показать эту плавность.",
                "options": [
                    "1080p 144–240 Гц IPS/Fast VA с откликом 1 мс и FreeSync / G-Sync Compatible",
                    "Или 1440p 165–240 Гц IPS (если планируете GPU уровня RTX 4070 / RX 7800 XT+)",
                ],
            }
        )

    steps.sort(key=lambda s: s["priority_score"], reverse=True)
    for idx, step in enumerate(steps, start=1):
        step["priority"] = idx

    if not steps:
        headline = f"Ваш ПК уже отлично подходит для {gprof['name']} ({res_tier}, {cur_hz} Гц) — срочный апгрейд не требуется."
    else:
        top = steps[0]
        headline = f"Главный шаг для профита в {gprof['name']}: {top['component']} ({top['impact_label']})."

    return {
        "game_id": game_id,
        "game_name": gprof["name"],
        "platform": platform,
        "headline": headline,
        "disclaimer": (
            "Программная оптимизация помогает настроить игру и Windows под ваш компьютер и убрать лишние задержки, "
            "но стопроцентного прироста FPS одними настройками никогда не будет — при упоре в железо реальный скачок даёт докупка или замена слабого компонента."
        ),
        "steps": steps,
    }


class HardwareProfilerService:
    """Thread-safe cached hardware profiler for GameEdit."""

    def __init__(self, *, ttl_sec: float = 30.0) -> None:
        self._ttl_sec = ttl_sec
        self._lock = threading.RLock()
        self._cached: dict[str, Any] | None = None
        self._cached_at: float = 0.0

    def get_profile(self, *, force_refresh: bool = False) -> dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            if not force_refresh and self._cached is not None and (now - self._cached_at) < self._ttl_sec:
                return self._cached
            profile = build_hardware_profile()
            self._cached = profile
            self._cached_at = now
            return profile

    def recommend_for_game(
        self,
        game_id: str,
        *,
        audit: dict[str, Any] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        hw = self.get_profile(force_refresh=force_refresh)
        return recommend_for_game(hw, game_id, audit=audit)

    def get_upgrade_advisor(
        self,
        game_id: str,
        *,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        hw = self.get_profile(force_refresh=force_refresh)
        return suggest_upgrades_for_game(hw, game_id)
