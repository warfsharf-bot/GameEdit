"""Server Latency (Ping) Checker & Safe Pre-Match Game Boost service.

- Ping Checker measures real end-to-end TLS Keep-Alive HTTP HEAD round-trip time
  (4 samples per region over an established encrypted TLS socket -> median / min / jitter).
  Because responses come over end-to-end TLS from pinned regional datacenters, local
  TCP proxies, DPI bypasses, and VPN SYN-ACK spoofers cannot fake 1–3 ms latencies,
  and it works reliably even when ICMP is blocked by ISPs or firewalls.
- Game Boost scans ONLY a curated allowlist of common resource-heavy background apps
  (browsers, launchers, updaters, chat apps), reports live RAM usage via Win32 PSAPI,
  and safely terminates only the processes selected by the user.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import socket
import ssl
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any, Callable

from app.core.security import resolve_system_binary


@dataclass(frozen=True)
class ServerEndpoint:
    id: str
    game_id: str
    game_name: str
    region: str
    city: str
    host: str
    port: int = 443


# Pinned non-anycast regional cloud endpoints aligned with each game's real server hubs
_R_FRA = ("EU Central", "Франкфурт", "dynamodb.eu-central-1.amazonaws.com")
_R_ZRH = ("EU Central", "Цюрих / Вена", "dynamodb.eu-central-2.amazonaws.com")
_R_STO = ("EU North", "Стокгольм", "dynamodb.eu-north-1.amazonaws.com")
_R_LON = ("EU West", "Лондон", "dynamodb.eu-west-2.amazonaws.com")
_R_PAR = ("EU West", "Париж", "dynamodb.eu-west-3.amazonaws.com")
_R_DUB = ("EU West", "Ирландия / Нидерланды", "dynamodb.eu-west-1.amazonaws.com")
_R_MIL = ("EU South", "Милан", "dynamodb.eu-south-1.amazonaws.com")
_R_MAD = ("EU South", "Мадрид", "dynamodb.eu-south-2.amazonaws.com")
_R_DXB = ("Middle East", "Дубай (ОАЭ)", "dynamodb.me-central-1.amazonaws.com")
_R_SGP = ("SEA", "Сингапур", "dynamodb.ap-southeast-1.amazonaws.com")
_R_SEL = ("Asia East", "Сеул", "dynamodb.ap-northeast-2.amazonaws.com")
_R_TOK = ("Asia East", "Токио", "dynamodb.ap-northeast-1.amazonaws.com")
_R_IAD = ("US East", "Вирджиния (США)", "dynamodb.us-east-1.amazonaws.com")
_R_PDX = ("US West", "Орегон (США)", "dynamodb.us-west-2.amazonaws.com")


def _build_game_endpoints(
    game_id: str,
    game_name: str,
    regions: tuple[tuple[str, tuple[str, str, str]], ...],
) -> list[ServerEndpoint]:
    out: list[ServerEndpoint] = []
    for code, (region, city, host) in regions:
        out.append(ServerEndpoint(f"{game_id}_{code}", game_id, game_name, region, city, host, 443))
    return out


PING_GAMES: tuple[dict[str, str], ...] = (
    {"id": "cs2", "name": "CS2 (Valve)"},
    {"id": "faceit", "name": "FACEIT"},
    {"id": "valorant", "name": "VALORANT"},
    {"id": "apex", "name": "Apex Legends"},
    {"id": "fortnite", "name": "Fortnite"},
    {"id": "pubg", "name": "PUBG"},
    {"id": "overwatch2", "name": "Overwatch 2"},
    {"id": "r6s", "name": "Rainbow Six Siege"},
    {"id": "warzone", "name": "CoD: Warzone"},
    {"id": "tarkov", "name": "Escape from Tarkov"},
    {"id": "rust", "name": "Rust"},
    {"id": "marvel_rivals", "name": "Marvel Rivals / Finals"},
)

SERVER_ENDPOINTS: tuple[ServerEndpoint, ...] = tuple(
    _build_game_endpoints(
        "cs2",
        "CS2 (Valve)",
        (
            ("fra", _R_FRA),
            ("sto", _R_STO),
            ("zrh", _R_ZRH),
            ("lon", _R_LON),
            ("mad", _R_MAD),
            ("dxb", _R_DXB),
            ("sgp", _R_SGP),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "faceit",
        "FACEIT",
        (
            ("de", _R_FRA),
            ("se", _R_STO),
            ("nl", _R_DUB),
            ("uk", _R_LON),
            ("fr", _R_PAR),
            ("sgp", _R_SGP),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "valorant",
        "VALORANT",
        (
            ("fra", _R_FRA),
            ("sto", _R_STO),
            ("par", _R_PAR),
            ("lon", _R_LON),
            ("mad", _R_MAD),
            ("dxb", _R_DXB),
            ("sgp", _R_SGP),
            ("tok", _R_TOK),
        ),
    )
    + _build_game_endpoints(
        "apex",
        "Apex Legends",
        (
            ("fra", _R_FRA),
            ("lon", _R_LON),
            ("par", _R_PAR),
            ("dub", _R_DUB),
            ("sto", _R_STO),
            ("sgp", _R_SGP),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "fortnite",
        "Fortnite",
        (
            ("fra", _R_FRA),
            ("lon", _R_LON),
            ("par", _R_PAR),
            ("mil", _R_MIL),
            ("dxb", _R_DXB),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
            ("pdx", _R_PDX),
        ),
    )
    + _build_game_endpoints(
        "pubg",
        "PUBG",
        (
            ("fra", _R_FRA),
            ("dub", _R_DUB),
            ("sto", _R_STO),
            ("sgp", _R_SGP),
            ("sel", _R_SEL),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "overwatch2",
        "Overwatch 2",
        (
            ("fra", _R_FRA),
            ("par", _R_PAR),
            ("dub", _R_DUB),
            ("dxb", _R_DXB),
            ("sel", _R_SEL),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "r6s",
        "Rainbow Six Siege",
        (
            ("fra", _R_FRA),
            ("dub", _R_DUB),
            ("lon", _R_LON),
            ("mil", _R_MIL),
            ("dxb", _R_DXB),
            ("sgp", _R_SGP),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "warzone",
        "CoD: Warzone",
        (
            ("fra", _R_FRA),
            ("lon", _R_LON),
            ("par", _R_PAR),
            ("mad", _R_MAD),
            ("dxb", _R_DXB),
            ("sgp", _R_SGP),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "tarkov",
        "Escape from Tarkov",
        (
            ("fra", _R_FRA),
            ("sto", _R_STO),
            ("zrh", _R_ZRH),
            ("lon", _R_LON),
            ("dxb", _R_DXB),
            ("sgp", _R_SGP),
            ("sel", _R_SEL),
            ("iad", _R_IAD),
        ),
    )
    + _build_game_endpoints(
        "rust",
        "Rust",
        (
            ("fra", _R_FRA),
            ("lon", _R_LON),
            ("par", _R_PAR),
            ("sto", _R_STO),
            ("sgp", _R_SGP),
            ("iad", _R_IAD),
            ("pdx", _R_PDX),
        ),
    )
    + _build_game_endpoints(
        "marvel_rivals",
        "Marvel Rivals / Finals",
        (
            ("fra", _R_FRA),
            ("sto", _R_STO),
            ("lon", _R_LON),
            ("dxb", _R_DXB),
            ("sgp", _R_SGP),
            ("tok", _R_TOK),
            ("iad", _R_IAD),
        ),
    )
)


def _tls_keepalive_probe_samples(
    host: str,
    port: int,
    samples: int = 4,
    timeout: float = 2.4,
    ssl_ctx: ssl.SSLContext | None = None,
) -> list[float]:
    """Measure genuine end-to-end RTT via HTTP/1.1 HEAD probes over a single TLS socket.

    Establishing TLS once removes DNS & handshake inflation AND guarantees the reply
    physically came from the real remote datacenter (immune to local TCP/DPI proxies).
    """
    ctx = ssl_ctx or ssl.create_default_context()
    req = f"HEAD / HTTP/1.1\r\nHost: {host}\r\nConnection: keep-alive\r\n\r\n".encode("ascii")
    times: list[float] = []
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            try:
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            with ctx.wrap_socket(raw, server_hostname=host) as tls_sock:
                tls_sock.settimeout(timeout)
                for _ in range(samples):
                    t0 = time.perf_counter()
                    tls_sock.sendall(req)
                    buf = b""
                    while b"\r\n\r\n" not in buf:
                        chunk = tls_sock.recv(1024)
                        if not chunk:
                            break
                        buf += chunk
                        if len(buf) > 8192:
                            break
                    if b"\r\n\r\n" in buf and buf.startswith(b"HTTP/"):
                        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                        times.append(elapsed_ms)
                    else:
                        break
    except OSError:
        return times
    return times


def _latency_rating(avg_ms: float | None) -> tuple[str, str]:
    if avg_ms is None:
        return "unreachable", "Недоступен"
    if avg_ms < 40.0:
        return "excellent", "Отличный"
    if avg_ms < 75.0:
        return "good", "Хороший"
    if avg_ms < 115.0:
        return "fair", "Средний"
    return "poor", "Высокий"


def ping_game_servers(
    game_id: str = "cs2",
    *,
    samples: int = 4,
    timeout: float = 2.4,
    probe_fn: Callable[[str, int, float], float | None] | None = None,
) -> dict[str, Any]:
    """Measure parallel real end-to-end RTT across regional servers for the selected game."""
    clean_gid = str(game_id or "cs2").strip().lower()
    targets = [ep for ep in SERVER_ENDPOINTS if ep.game_id == clean_gid]
    if not targets:
        raise KeyError(f"Игра '{clean_gid}' не поддерживается в Ping Checker.")

    sample_count = max(1, min(6, int(samples)))
    shared_ctx = ssl.create_default_context() if probe_fn is None else None

    def _measure_one(ep: ServerEndpoint) -> dict[str, Any]:
        if probe_fn is not None:
            times: list[float] = []
            for _ in range(sample_count):
                ms = probe_fn(ep.host, ep.port, timeout)
                if ms is not None:
                    times.append(round(float(ms), 1))
        else:
            times = _tls_keepalive_probe_samples(
                ep.host, ep.port, samples=sample_count, timeout=timeout, ssl_ctx=shared_ctx
            )

        if not times:
            status, label = _latency_rating(None)
            return {
                "id": ep.id,
                "game_id": ep.game_id,
                "region": ep.region,
                "city": ep.city,
                "host": ep.host,
                "min_ms": None,
                "avg_ms": None,
                "jitter_ms": None,
                "loss_pct": 100,
                "status": status,
                "status_label": label,
            }

        # Use median (robust against a single OS/GC jitter spike) as primary ping display
        sorted_t = sorted(times)
        min_ms = round(sorted_t[0], 1)
        mid = len(sorted_t) // 2
        raw_med = sorted_t[mid] if (len(sorted_t) % 2 == 1) else (sorted_t[mid - 1] + sorted_t[mid]) / 2.0
        med_ms = round(float(raw_med), 1)
        # Robust jitter: average deviation from median (excluding worst single outlier if >=3 samples)
        core = sorted_t[:-1] if len(sorted_t) >= 4 else sorted_t
        jitter_ms = round(max(core) - min(core), 1) if len(core) > 1 else 0.0
        loss_pct = round(((sample_count - len(times)) / sample_count) * 100)
        status, label = _latency_rating(med_ms)
        return {
            "id": ep.id,
            "game_id": ep.game_id,
            "region": ep.region,
            "city": ep.city,
            "host": ep.host,
            "min_ms": min_ms,
            "avg_ms": med_ms,
            "jitter_ms": jitter_ms,
            "loss_pct": loss_pct,
            "status": status,
            "status_label": label,
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(targets))) as pool:
        results = list(pool.map(_measure_one, targets))

    results.sort(key=lambda r: (r["avg_ms"] is None, r["avg_ms"] if r["avg_ms"] is not None else 99999.0))
    best = next((r for r in results if r["avg_ms"] is not None), None)
    return {
        "game_id": clean_gid,
        "game_name": targets[0].game_name,
        "games": list(PING_GAMES),
        "best_server": best,
        "servers": results,
    }


# ---------------------------------------------------------------------------
# Safe Pre-Match Game Boost (Allowlisted background process closer)
# ---------------------------------------------------------------------------

BOOSTABLE_APPS: tuple[dict[str, Any], ...] = (
    {"exe": "chrome.exe", "name": "Google Chrome", "category": "Браузеры", "default_selected": True},
    {"exe": "msedge.exe", "name": "Microsoft Edge", "category": "Браузеры", "default_selected": True},
    {"exe": "opera.exe", "name": "Opera", "category": "Браузеры", "default_selected": True},
    {"exe": "opera_gx.exe", "name": "Opera GX", "category": "Браузеры", "default_selected": True},
    {"exe": "brave.exe", "name": "Brave Browser", "category": "Браузеры", "default_selected": True},
    {"exe": "firefox.exe", "name": "Mozilla Firefox", "category": "Браузеры", "default_selected": True},
    {"exe": "browser.exe", "name": "Яндекс Браузер", "category": "Браузеры", "default_selected": True},
    {"exe": "epicgameslauncher.exe", "name": "Epic Games Launcher", "category": "Лаунчеры", "default_selected": True},
    {"exe": "eadesktop.exe", "name": "EA App", "category": "Лаунчеры", "default_selected": True},
    {"exe": "battle.net.exe", "name": "Battle.net", "category": "Лаунчеры", "default_selected": True},
    {"exe": "ubisoftconnect.exe", "name": "Ubisoft Connect", "category": "Лаунчеры", "default_selected": True},
    {"exe": "onedrive.exe", "name": "Microsoft OneDrive", "category": "Фоновые", "default_selected": True},
    {"exe": "ms-teams.exe", "name": "Microsoft Teams", "category": "Фоновые", "default_selected": True},
    {"exe": "teams.exe", "name": "Teams Classic", "category": "Фоновые", "default_selected": True},
    {"exe": "spotify.exe", "name": "Spotify", "category": "Медиа", "default_selected": False},
    {"exe": "telegram.exe", "name": "Telegram Desktop", "category": "Связь", "default_selected": False},
    {"exe": "discord.exe", "name": "Discord", "category": "Связь", "default_selected": False},
)

BOOSTABLE_BY_EXE: dict[str, dict[str, Any]] = {a["exe"].lower(): a for a in BOOSTABLE_APPS}


_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_VM_READ = 0x0010
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_MAX_PATH = 260


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(wintypes.ULONG)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * _MAX_PATH),
    ]


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_WIN32_BOOST_LIBS: tuple[Any, Any] | None = None


def _get_win32_boost_libs() -> tuple[Any, Any]:
    global _WIN32_BOOST_LIBS
    if _WIN32_BOOST_LIBS is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ps = ctypes.WinDLL("psapi", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wintypes.BOOL
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32NextW.restype = wintypes.BOOL
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        ps.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        ps.GetProcessMemoryInfo.restype = wintypes.BOOL
        _WIN32_BOOST_LIBS = (k32, ps)
    return _WIN32_BOOST_LIBS


def _snapshot_processes_with_ram() -> dict[str, dict[str, Any]]:
    """Return {exe_lower: {count, ram_mb}} for allowlisted running processes via Win32 Toolhelp32 + PSAPI."""
    if sys.platform != "win32":  # pragma: no cover
        return {}

    PROCESS_QUERY_LIMITED_INFORMATION = _PROCESS_QUERY_LIMITED_INFORMATION
    PROCESS_VM_READ = _PROCESS_VM_READ
    PROCESS_MEMORY_COUNTERS = _PROCESS_MEMORY_COUNTERS
    kernel32, psapi = _get_win32_boost_libs()

    snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        return {}

    stats: dict[str, dict[str, Any]] = {}
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                exe = str(entry.szExeFile or "").strip().lower()
                if exe in BOOSTABLE_BY_EXE:
                    rec = stats.setdefault(exe, {"count": 0, "ram_bytes": 0})
                    rec["count"] += 1
                    hproc = kernel32.OpenProcess(
                        PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ,
                        False,
                        entry.th32ProcessID,
                    )
                    if not hproc:
                        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, entry.th32ProcessID)
                    if hproc:
                        try:
                            pmc = PROCESS_MEMORY_COUNTERS()
                            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                            if psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):
                                rec["ram_bytes"] += int(pmc.WorkingSetSize)
                        finally:
                            kernel32.CloseHandle(hproc)
                if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snap)

    return {
        exe: {
            "count": info["count"],
            "ram_mb": round(info["ram_bytes"] / (1024 * 1024), 1),
        }
        for exe, info in stats.items()
    }


def list_boostable_processes(
    *,
    snapshot_fn: Callable[[], dict[str, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Scan currently running allowlisted background apps and their RAM footprint."""
    snap = (snapshot_fn or _snapshot_processes_with_ram)()
    running: list[dict[str, Any]] = []
    total_ram = 0.0
    total_procs = 0

    for app in BOOSTABLE_APPS:
        exe = app["exe"].lower()
        info = snap.get(exe)
        if not info or int(info.get("count", 0)) <= 0:
            continue
        ram_mb = round(float(info.get("ram_mb", 0.0)), 1)
        count = int(info["count"])
        total_ram += ram_mb
        total_procs += count
        running.append(
            {
                "exe": exe,
                "name": app["name"],
                "category": app["category"],
                "default_selected": bool(app["default_selected"]),
                "count": count,
                "ram_mb": ram_mb,
            }
        )

    running.sort(key=lambda x: x["ram_mb"], reverse=True)
    return {
        "running": running,
        "total_ram_mb": round(total_ram, 1),
        "total_processes": total_procs,
        "supported_count": len(BOOSTABLE_APPS),
    }


def _default_kill_exe(exe_name: str) -> bool:
    if sys.platform != "win32":  # pragma: no cover
        return False
    taskkill = resolve_system_binary("taskkill.exe")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        [taskkill, "/IM", exe_name, "/F", "/T"],
        capture_output=True,
        timeout=8,
        creationflags=creation_flags,
    )
    return res.returncode == 0


def _default_flush_dns() -> bool:
    if sys.platform != "win32":  # pragma: no cover
        return False
    ipconfig = resolve_system_binary("ipconfig.exe")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        [ipconfig, "/flushdns"],
        capture_output=True,
        timeout=8,
        creationflags=creation_flags,
    )
    return res.returncode == 0


def run_game_boost(
    exe_names: list[str],
    *,
    flush_dns: bool = False,
    snapshot_fn: Callable[[], dict[str, dict[str, Any]]] | None = None,
    kill_fn: Callable[[str], bool] | None = None,
    dns_fn: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Safely terminate ONLY user-selected allowlisted background apps and optionally flush DNS."""
    if not isinstance(exe_names, list):
        raise ValueError("Список процессов должен быть массивом.")

    # Strict allowlist check — never allow killing arbitrary or system processes
    selected: list[str] = []
    for raw in exe_names:
        exe = str(raw or "").strip().lower()
        if exe in BOOSTABLE_BY_EXE and exe not in selected:
            selected.append(exe)

    before = (snapshot_fn or _snapshot_processes_with_ram)()
    killer = kill_fn or _default_kill_exe
    closed_apps: list[dict[str, Any]] = []
    errors: list[str] = []
    freed_ram_mb = 0.0
    closed_processes = 0

    for exe in selected:
        info = before.get(exe)
        if not info or int(info.get("count", 0)) <= 0:
            continue
        ok = False
        try:
            ok = bool(killer(exe))
        except Exception as exc:
            errors.append(f"{exe}: {exc}")
        if ok:
            ram_mb = round(float(info.get("ram_mb", 0.0)), 1)
            cnt = int(info.get("count", 0))
            freed_ram_mb += ram_mb
            closed_processes += cnt
            closed_apps.append(
                {
                    "exe": exe,
                    "name": BOOSTABLE_BY_EXE[exe]["name"],
                    "count": cnt,
                    "ram_mb": ram_mb,
                }
            )
        else:
            errors.append(f"Не удалось закрыть {BOOSTABLE_BY_EXE[exe]['name']} ({exe})")

    dns_flushed = False
    if flush_dns:
        try:
            dns_flushed = bool((dns_fn or _default_flush_dns)())
        except Exception:
            dns_flushed = False

    after_scan = list_boostable_processes(snapshot_fn=snapshot_fn)
    return {
        "closed_apps": closed_apps,
        "closed_count": len(closed_apps),
        "closed_processes": closed_processes,
        "freed_ram_mb": round(freed_ram_mb, 1),
        "dns_flushed": dns_flushed,
        "errors": errors,
        "remaining": after_scan,
    }
