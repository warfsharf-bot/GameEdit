"""RTSS-powered FPS & Hardware Telemetry OSD Controller for Windows.

Renders GameEdit's real-time FPS, 1%/0.1% Low, frametime, frametime graph, and
GPU/CPU/RAM/Disk telemetry exclusively through RivaTuner Statistics Server (RTSS)
via its official `RTSSSharedMemoryV2` interface:
- Native Exclusive Fullscreen & Borderless support (DX9, DX10, DX11, DX12, Vulkan, OpenGL)
- Zero DLL injection by GameEdit (signed, anti-cheat-whitelisted RTSS renders the OSD)
- Lightweight event-driven worker thread (<0.1% CPU, zero Win32 overlay windows)
- Global hotkeys (`Shift+Alt+F` toggle OSD, `Shift+Alt+B` start/stop FPS capture)
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

from app.core.crosshair_hotkeys import (
    _read_pressed_vks,
    normalize_kb_combo,
    parse_kb_combo,
)
from app.core.crosshair_overlay import list_monitors
from app.core.fps_telemetry import (
    FpsTelemetryEngine,
    get_fullscreen_compatibility,
    get_process_path_by_pid,
)
from app.core.game_watcher import WATCHED_GAME_PROCESSES
from app.core.rtss_osd import (
    RtssOsdClient,
    ensure_rtss_profiles,
    get_rtss_status,
    launch_rtss,
    read_rtss_hooked_apps,
)
from app.core.security import resolve_system_binary

DWMWA_CLOAKED = 14

VALID_LAYOUTS = ("vertical", "horizontal", "compact")
VALID_ATTACH_MODES = ("games", "app")
VALID_RENDER_BACKENDS = ("rtss",)
VALID_POSITIONS = (
    "top_left",
    "top_center",
    "top_right",
    "bottom_left",
    "bottom_center",
    "bottom_right",
)

_KNOWN_GAME_EXES: frozenset[str] = frozenset(
    exe.lower() for exes in WATCHED_GAME_PROCESSES.values() for exe in exes
)

_NON_GAME_PROCESSES: frozenset[str] = frozenset(
    {
        "explorer.exe",
        "dwm.exe",
        "csrss.exe",
        "shellexperiencehost.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "textinputhost.exe",
        "applicationframehost.exe",
        "lockapp.exe",
        "systemsettings.exe",
        "taskmgr.exe",
        "mmc.exe",
        "regedit.exe",
        "cmd.exe",
        "powershell.exe",
        "pwsh.exe",
        "windowsterminal.exe",
        "conhost.exe",
        "notepad.exe",
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "opera.exe",
        "opera_gx.exe",
        "brave.exe",
        "vivaldi.exe",
        "browser.exe",
        "waterfox.exe",
        "discord.exe",
        "telegram.exe",
        "whatsapp.exe",
        "slack.exe",
        "teams.exe",
        "steam.exe",
        "steamwebhelper.exe",
        "epicgameslauncher.exe",
        "epicwebhelper.exe",
        "riotclientux.exe",
        "riotclientservices.exe",
        "battle.net.exe",
        "upc.exe",
        "eadesktop.exe",
        "galaxyclient.exe",
        "code.exe",
        "antigravity.exe",
        "devenv.exe",
        "pycharm64.exe",
        "idea64.exe",
        "cursor.exe",
        "windsurf.exe",
        "obs64.exe",
        "obs32.exe",
        "amdow.exe",
        "amddvr.exe",
        "radeonsoftware.exe",
        "nvidia overlay.exe",
        "nvidia share.exe",
        "nvcontainer.exe",
        "spotify.exe",
        "vlc.exe",
        "mpv.exe",
        "gameedit.exe",
        "rtss.exe",
        "hiddify.exe",
        "happ.exe",
        "v2rayn.exe",
        "nekoray.exe",
        "nekobox.exe",
        "amneziavpn.exe",
        "clash-verge.exe",
        "flclash.exe",
        "outline.exe",
        "wireguard.exe",
        "openvpn-gui.exe",
        "gameoverlayui.exe",
        "gameoverlayui64.exe",
        "python.exe",
        "pythonw.exe",
    }
)

_NON_GAME_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "progman",
        "workerw",
        "shell_traywnd",
        "shell_secondarytraywnd",
        "cabinetwclass",
        "explorewclass",
        "windows.ui.core.corewindow",
        "applicationmanager_desktopshellwindow",
        "notifyiconoverflowwindow",
        "multitaskingviewframe",
        "tasklistthumbnailwnd",
        "chrome_widgetwin_1",
        "chrome_widgetwin_0",
        "mozillawindowclass",
        "cascadia_hosting_window_class",
        "consolewindowclass",
    }
)

_GAME_PATH_MARKERS: tuple[str, ...] = (
    "\\steamapps\\common\\",
    "\\epic games\\",
    "\\riot games\\",
    "\\ubisoft game launcher\\games\\",
    "\\gog galaxy\\games\\",
    "\\xboxgames\\",
    "\\ea games\\",
    "\\origin games\\",
    "\\battlestate games\\",
    "\\wargaming.net\\",
    "\\rockstar games\\",
    "\\hoyoverse\\",
)

_AUTOSTART_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_AUTOSTART_VALUE_NAME = "GameEdit"
_AUTOSTART_TASK_NAME = "GameEditAutostart"


def normalize_target_process(raw: Any) -> str:
    text = str(raw or "").replace("\x00", "").strip().strip('"').strip("'")
    clean = os.path.basename(text).strip().lower()
    clean = "".join(ch for ch in clean if ch >= " " and ch not in '<>:"/\\|?*')
    if not clean:
        return ""
    if "." not in clean and len(clean) <= 56:
        clean = f"{clean}.exe"
    return clean[:64]


def _get_autostart_command() -> tuple[str, str]:
    """Return `(executable, arguments)` for silent minimized Windows startup."""
    if getattr(sys, "frozen", False):
        return sys.executable, "--minimized --no-elevate"
    exe_path = Path(sys.executable)
    pythonw = exe_path.with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else exe_path)
    main_py = Path(__file__).resolve().parents[2] / "main.py"
    return exe, f'"{main_py}" --minimized --no-elevate'


def _has_scheduled_autostart_task() -> bool:
    if sys.platform != "win32":
        return False
    task_file = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "Tasks" / _AUTOSTART_TASK_NAME
    try:
        return task_file.exists()
    except OSError:
        return False


def get_windows_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_RUN_KEY) as k:
                val = str(winreg.QueryValueEx(k, _AUTOSTART_VALUE_NAME)[0] or "").strip()
                if val:
                    return True
        except OSError:
            pass
    return _has_scheduled_autostart_task()


def set_windows_autostart_enabled(enabled: bool) -> dict[str, Any]:
    """Enable or disable silent GameEdit startup at Windows login (minimized to tray)."""
    if sys.platform != "win32":
        return {"enabled": False, "method": "unsupported"}

    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                try:
                    winreg.DeleteValue(k, _AUTOSTART_VALUE_NAME)
                except FileNotFoundError:
                    pass
        except OSError:
            pass
    schtasks_exe = resolve_system_binary("schtasks.exe")
    try:
        subprocess.run(
            [schtasks_exe, "/Delete", "/TN", _AUTOSTART_TASK_NAME, "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4,
            creationflags=no_win,
        )
    except Exception:
        pass

    if not enabled:
        return {"enabled": False, "method": "removed"}

    exe, args = _get_autostart_command()
    is_admin = False
    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        pass

    if is_admin:
        try:
            tr_cmd = f'"{exe}" {args}'
            r = subprocess.run(
                [
                    schtasks_exe,
                    "/Create",
                    "/TN",
                    _AUTOSTART_TASK_NAME,
                    "/SC",
                    "ONLOGON",
                    "/RL",
                    "HIGHEST",
                    "/F",
                    "/TR",
                    tr_cmd,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                creationflags=no_win,
            )
            if r.returncode == 0:
                return {"enabled": True, "method": "task_scheduler_admin"}
        except Exception:
            pass

    if winreg is not None:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _AUTOSTART_RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, _AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, f'"{exe}" {args}')
        return {"enabled": True, "method": "hkcu_run"}

    return {"enabled": False, "method": "failed"}


# High-contrast OSD palette (used by both RTSS color tags and UI live preview)
OSD_PALETTE: dict[str, str] = {
    "accent": "#f59e0b",
    "fps": "#fef08a",
    "frametime": "#fed7aa",
    "gpu": "#38bdf8",
    "cpu": "#4ade80",
    "ram": "#c084fc",
    "muted": "#e2e8f0",
    "graph": "#38bdf8",
    "spike": "#fb7185",
    "bg": "#090c12",
}

_CURRENT_CONFIG_VERSION = 2


@dataclass
class FpsOverlayConfig:
    config_version: int = _CURRENT_CONFIG_VERSION
    preset: str = "default"
    attach_mode: str = "games"  # games | app
    render_backend: str = "rtss"  # RTSS-only
    target_process: str = ""
    auto_start: bool = False
    layout: str = "vertical"
    position: str = "top_left"
    monitor_index: int = 0
    offset_x: int = 16
    offset_y: int = 16
    scale: float = 1.0
    opacity: int = 230
    show_bg: bool = False
    show_fps: bool = True
    show_frametime: bool = True
    show_lows: bool = True
    show_graph: bool = False
    show_gpu: bool = True
    show_gpu_extra: bool = True
    show_vram: bool = True
    show_cpu: bool = True
    show_ram: bool = True
    show_disk: bool = False
    show_process: bool = False
    show_clock: bool = False
    refresh_ms: int = 500
    hotkeys_enabled: bool = True
    hotkey_toggle: str = "Shift+Alt+F"
    hotkey_record: str = "Shift+Alt+B"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_payload(
        cls,
        data: dict[str, Any] | None,
        base: FpsOverlayConfig | None = None,
    ) -> FpsOverlayConfig:
        ref = base or cls()
        if not isinstance(data, dict):
            return cls(**ref.to_dict())

        raw_ver = data.get("config_version")
        try:
            ver = int(raw_ver) if raw_ver is not None else 1
        except (TypeError, ValueError):
            ver = 1
        is_legacy_v1 = (
            base is None
            and ver < _CURRENT_CONFIG_VERSION
            and str(data.get("preset") or "").strip().lower()
            in ("afterburner", "rtss_pink", "esports_green", "cyber_cyan", "minimal_white", "custom")
        )

        attach_mode = str(data.get("attach_mode", ref.attach_mode) or ref.attach_mode).strip().lower()
        if attach_mode == "monitor":
            attach_mode = "games"
        if attach_mode not in VALID_ATTACH_MODES:
            attach_mode = ref.attach_mode if ref.attach_mode in VALID_ATTACH_MODES else "games"

        target_process = (
            normalize_target_process(data.get("target_process"))
            if "target_process" in data
            else ref.target_process
        )

        layout = str(data.get("layout", ref.layout) or ref.layout).strip().lower()
        if layout not in VALID_LAYOUTS:
            layout = ref.layout

        position = str(data.get("position", ref.position) or ref.position).strip().lower()
        if position not in VALID_POSITIONS:
            position = ref.position

        try:
            refresh = int(data.get("refresh_ms", ref.refresh_ms))
        except (TypeError, ValueError):
            refresh = ref.refresh_ms
        refresh = max(250, min(2000, refresh))

        try:
            scale = float(data.get("scale", ref.scale))
        except (TypeError, ValueError):
            scale = ref.scale
        scale = round(max(0.75, min(1.8, scale)), 2)

        def _int_clamped(key: str, lo: int, hi: int, default: int) -> int:
            try:
                return max(lo, min(hi, int(round(float(data.get(key, default))))))
            except (TypeError, ValueError):
                return default

        hk_toggle = (
            normalize_kb_combo(str(data.get("hotkey_toggle") or ""))
            if "hotkey_toggle" in data
            else ref.hotkey_toggle
        )
        hk_record = (
            normalize_kb_combo(str(data.get("hotkey_record") or ""))
            if "hotkey_record" in data
            else ref.hotkey_record
        )

        show_bg = False if is_legacy_v1 else bool(data.get("show_bg", ref.show_bg))
        show_graph = False if is_legacy_v1 else bool(data.get("show_graph", ref.show_graph))

        return cls(
            config_version=_CURRENT_CONFIG_VERSION,
            preset="default",
            attach_mode=attach_mode,
            render_backend="rtss",
            target_process=target_process,
            auto_start=bool(data.get("auto_start", ref.auto_start)),
            layout=layout,
            position=position,
            monitor_index=_int_clamped("monitor_index", 0, 15, ref.monitor_index),
            offset_x=_int_clamped("offset_x", -400, 400, ref.offset_x),
            offset_y=_int_clamped("offset_y", -400, 400, ref.offset_y),
            scale=scale,
            opacity=_int_clamped("opacity", 80, 255, ref.opacity),
            show_bg=show_bg,
            show_fps=bool(data.get("show_fps", ref.show_fps)),
            show_frametime=bool(data.get("show_frametime", ref.show_frametime)),
            show_lows=bool(data.get("show_lows", ref.show_lows)),
            show_graph=show_graph,
            show_gpu=bool(data.get("show_gpu", ref.show_gpu)),
            show_gpu_extra=bool(data.get("show_gpu_extra", ref.show_gpu_extra)),
            show_vram=bool(data.get("show_vram", ref.show_vram)),
            show_cpu=bool(data.get("show_cpu", ref.show_cpu)),
            show_ram=bool(data.get("show_ram", ref.show_ram)),
            show_disk=bool(data.get("show_disk", ref.show_disk)),
            show_process=bool(data.get("show_process", ref.show_process)),
            show_clock=bool(data.get("show_clock", ref.show_clock)),
            refresh_ms=refresh,
            hotkeys_enabled=bool(data.get("hotkeys_enabled", ref.hotkeys_enabled)),
            hotkey_toggle=hk_toggle,
            hotkey_record=hk_record,
        )


def default_fps_overlay_config() -> dict[str, Any]:
    return FpsOverlayConfig().to_dict()


def sanitize_fps_overlay_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    return FpsOverlayConfig.from_payload(raw).to_dict()


def resolve_osd_palette(_cfg: FpsOverlayConfig | None = None) -> dict[str, str]:
    return dict(OSD_PALETTE)


def build_osd_lines(cfg: FpsOverlayConfig, snap: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Build structured `(label, value, tone)` lines for both RTSS OSD and UI live preview."""
    lines: list[tuple[str, str, str]] = []

    fps_val = float(snap.get("fps") or 0.0)
    ft_val = float(snap.get("frametime_ms") or 0.0)
    p1_val = float(snap.get("p1_low_fps") or 0.0)
    p01_val = float(snap.get("p01_low_fps") or 0.0)
    api_tag = str(snap.get("api_name") or "FPS").upper()
    if api_tag in ("IDLE", "ETW"):
        api_tag = "FPS"
    proc = str(snap.get("process_name") or "").strip()
    if proc.lower().endswith(".exe"):
        proc = proc[:-4]

    if snap.get("recording"):
        rec_s = float(snap.get("record_duration_sec") or 0.0)
        rec_n = int(snap.get("record_samples") or 0)
        lines.append(("● REC", f"{rec_s:.1f}s ({rec_n})", "spike"))

    if cfg.layout == "compact":
        if cfg.show_fps:
            lines.append((api_tag, f"{round(fps_val)} FPS" if fps_val > 0 else "-- FPS", "fps"))
        if cfg.show_frametime:
            lines.append(("FT", f"{ft_val:.1f} ms" if ft_val > 0 else "-- ms", "frametime"))
        if cfg.show_lows:
            lines.append(("1% LOW", f"{round(p1_val)}" if p1_val > 0 else "--", "frametime"))
        if cfg.show_gpu and snap.get("gpu_temp_c") is not None:
            g_load = f" {round(float(snap['gpu_load_pct']))}%" if snap.get("gpu_load_pct") is not None else ""
            lines.append(("GPU", f"{round(float(snap['gpu_temp_c']))}°C{g_load}", "gpu"))
        if cfg.show_cpu:
            c_clk = f" {float(snap['cpu_clock_mhz']) / 1000.0:.2f}GHz" if snap.get("cpu_clock_mhz") else ""
            lines.append(("CPU", f"{round(float(snap.get('cpu_load_pct') or 0.0))}%{c_clk}", "cpu"))
        if not lines:
            lines.append((api_tag, f"{round(fps_val)} FPS" if fps_val > 0 else "-- FPS", "fps"))
        return lines

    if cfg.show_process and proc:
        lines.append(("APP", proc[:18], "muted"))

    if cfg.show_fps:
        lines.append((api_tag, f"{round(fps_val)} FPS" if fps_val > 0 else "-- FPS", "fps"))

    if cfg.show_frametime:
        lines.append(("FT", f"{ft_val:.1f} ms" if ft_val > 0 else "-- ms", "frametime"))

    if cfg.show_lows:
        if p1_val > 0 or p01_val > 0:
            lines.append(("1%/0.1%", f"{round(p1_val)} / {round(p01_val)}", "frametime"))
        else:
            lines.append(("1%/0.1%", "-- / --", "frametime"))

    if cfg.show_gpu:
        parts: list[str] = []
        if snap.get("gpu_temp_c") is not None:
            parts.append(f"{round(float(snap['gpu_temp_c']))}°C")
        if snap.get("gpu_load_pct") is not None:
            parts.append(f"{round(float(snap['gpu_load_pct']))}%")
        if snap.get("gpu_clock_mhz") is not None:
            parts.append(f"{int(snap['gpu_clock_mhz'])}MHz")
        if snap.get("gpu_power_w") is not None:
            parts.append(f"{round(float(snap['gpu_power_w']))}W")
        lines.append(("GPU", " ".join(parts) if parts else "--", "gpu"))

        if cfg.show_gpu_extra and cfg.layout != "horizontal":
            extra: list[str] = []
            if snap.get("gpu_hotspot_c") is not None:
                extra.append(f"Hot {round(float(snap['gpu_hotspot_c']))}°C")
            if snap.get("gpu_fan_pct") is not None:
                fan_s = f"Fan {int(snap['gpu_fan_pct'])}%"
                if snap.get("gpu_fan_rpm") is not None and int(snap["gpu_fan_rpm"]) > 0:
                    fan_s += f" ({int(snap['gpu_fan_rpm'])})"
                extra.append(fan_s)
            elif snap.get("gpu_fan_rpm") is not None and int(snap["gpu_fan_rpm"]) > 0:
                extra.append(f"Fan {int(snap['gpu_fan_rpm'])}RPM")
            if snap.get("gpu_voltage_mv") is not None:
                extra.append(f"{float(snap['gpu_voltage_mv']) / 1000.0:.2f}V")
            if extra:
                lines.append(("GPU+", " ".join(extra), "gpu"))

    if cfg.show_vram:
        used_mb = snap.get("vram_used_mb")
        total_mb = snap.get("vram_total_mb")
        mclk = snap.get("gpu_mem_clock_mhz")
        v_parts: list[str] = []
        if used_mb is not None and total_mb:
            v_parts.append(f"{int(round(used_mb))}/{int(round(total_mb))} MB")
        elif used_mb is not None:
            v_parts.append(f"{int(round(used_mb))} MB")
        else:
            v_parts.append("-- MB")
        if mclk and cfg.layout != "horizontal":
            v_parts.append(f"{int(mclk)}MHz")
        lines.append(("VRAM", " ".join(v_parts), "gpu"))

    if cfg.show_cpu:
        cpu_pct = float(snap.get("cpu_load_pct") or 0.0)
        c_parts = [f"{round(cpu_pct)}%"]
        max_core = snap.get("cpu_max_core_pct")
        if max_core is not None and cfg.layout != "horizontal":
            c_parts.append(f"max {round(float(max_core))}%")
        cpu_mhz = snap.get("cpu_clock_mhz")
        if cpu_mhz:
            c_parts.append(f"{float(cpu_mhz) / 1000.0:.2f}GHz")
        lines.append(("CPU", " ".join(c_parts), "cpu"))

    if cfg.show_ram:
        r_used = float(snap.get("ram_used_gb") or 0.0)
        r_tot = float(snap.get("ram_total_gb") or 0.0)
        r_pct = float(snap.get("ram_pct") or 0.0)
        if r_tot > 0:
            pct_str = f" ({round(r_pct)}%)" if (r_pct > 0 and cfg.layout != "horizontal") else ""
            lines.append(("RAM", f"{r_used:.1f}/{r_tot:.0f} GB{pct_str}", "ram"))
        else:
            lines.append(("RAM", "-- GB", "ram"))

    if cfg.show_disk:
        d_pct = snap.get("disk_load_pct")
        lines.append(("DISK", f"{round(float(d_pct))}%" if d_pct is not None else "--%", "ram"))

    if cfg.show_clock:
        lines.append(("TIME", str(snap.get("clock_str") or time.strftime("%H:%M:%S")), "muted"))

    if not lines:
        lines.append((api_tag, f"{round(fps_val)} FPS" if fps_val > 0 else "-- FPS", "fps"))

    return lines


# ---------------------------------------------------------------------------
# Minimal Win32 Foreground & Window Inspection Helpers
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        _dwmapi_ov = ctypes.WinDLL("dwmapi", use_last_error=True)
    except OSError:
        _dwmapi_ov = None

    _WNDENUMPROC_OV = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.EnumWindows.argtypes = [_WNDENUMPROC_OV, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL

    if _dwmapi_ov is not None:
        _dwmapi_ov.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        _dwmapi_ov.DwmGetWindowAttribute.restype = ctypes.c_long


def _is_window_cloaked(hwnd: int) -> bool:
    if sys.platform != "win32" or _dwmapi_ov is None or not hwnd:
        return False
    try:
        cloaked = wintypes.DWORD(0)
        hr = _dwmapi_ov.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and bool(cloaked.value)
    except Exception:
        return False


def _is_likely_game_process(
    exe_lower: str,
    full_path_lower: str,
    class_lower: str,
    *,
    has_3d_etw: bool = False,
) -> bool:
    if not exe_lower or exe_lower in _NON_GAME_PROCESSES:
        return False
    if class_lower in _NON_GAME_WINDOW_CLASSES:
        return False
    if exe_lower in _KNOWN_GAME_EXES:
        return True
    if exe_lower.endswith(("-win64-shipping.exe", "-win32-shipping.exe")):
        return True
    if full_path_lower and any(marker in full_path_lower for marker in _GAME_PATH_MARKERS):
        return True
    if has_3d_etw and not class_lower.startswith(("chrome_widgetwin", "qt", "windowsforms10.")):
        return True
    return False


def list_attachable_windows() -> list[dict[str, Any]]:
    """List visible top-level desktop apps/games the user can target in RTSS app mode."""
    if sys.platform != "win32":
        return []
    self_pid = os.getpid()
    seen_exes: dict[str, dict[str, Any]] = {}
    cls_buf = ctypes.create_unicode_buffer(256)

    def _cb(hwnd: Any, _lparam: Any) -> bool:
        try:
            if not _user32.IsWindowVisible(hwnd):
                return True
            if _is_window_cloaked(hwnd):
                return True
            length = int(_user32.GetWindowTextLengthW(hwnd) or 0)
            if length <= 0:
                return True
            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pid_int = int(pid.value)
            if pid_int <= 4 or pid_int == self_pid:
                return True
            full_path = get_process_path_by_pid(pid_int)
            exe = os.path.basename(full_path).strip()
            exe_low = exe.lower()
            if not exe_low or exe_low in (
                "explorer.exe",
                "applicationframehost.exe",
                "textinputhost.exe",
                "searchhost.exe",
                "shellexperiencehost.exe",
                "startmenuexperiencehost.exe",
                "lockapp.exe",
                "amdow.exe",
                "amddvr.exe",
                "nvidia overlay.exe",
                "nvidia share.exe",
                "gameedit.exe",
                "rtss.exe",
            ):
                return True
            _user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
            cls_low = cls_buf.value.strip().lower()
            if cls_low in ("progman", "workerw", "shell_traywnd", "shell_secondarytraywnd"):
                return True
            title_buf = ctypes.create_unicode_buffer(min(length, 160) + 1)
            _user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
            title = title_buf.value.strip()
            if not title:
                return True
            is_game = _is_likely_game_process(exe_low, full_path.lower(), cls_low)
            prev = seen_exes.get(exe_low)
            if prev is None or (is_game and not prev["is_game"]):
                seen_exes[exe_low] = {
                    "exe": exe,
                    "title": title[:64],
                    "pid": pid_int,
                    "is_game": is_game,
                }
        except Exception:
            pass
        return True

    try:
        _user32.EnumWindows(_WNDENUMPROC_OV(_cb), 0)
    except Exception:
        return []

    items = list(seen_exes.values())
    items.sort(key=lambda it: (0 if it["is_game"] else 1, it["exe"].lower()))
    return items[:40]


class FpsOverlayManager:
    """Manages RTSS SharedMemoryV2 OSD output, hardware telemetry, and global hotkeys."""

    def __init__(
        self,
        telemetry: FpsTelemetryEngine | None = None,
        initial_config: dict[str, Any] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._telemetry = telemetry or FpsTelemetryEngine()
        self._config = FpsOverlayConfig.from_payload(initial_config)
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._active = False
        self._visible_now = False
        self._attached_process = ""
        self._active_backend = "rtss"
        self._rtss = RtssOsdClient()
        self._self_pid = os.getpid()
        self._pid_path_cache: dict[int, tuple[str, str]] = {}
        self._last_snapshot: dict[str, Any] = self._telemetry.get_snapshot()
        self._apply_telemetry_target_locked()

        # Cached parsed hotkey VKs (recomputed only on config updates)
        self._hk_stop = threading.Event()
        self._hk_wake = threading.Event()
        self._hk_thread: threading.Thread | None = None
        self._hk_prev_toggle = False
        self._hk_prev_record = False
        self._hk_toggle_vks: frozenset[int] = frozenset()
        self._hk_record_vks: frozenset[int] = frozenset()
        self._hk_toggle_mods: frozenset[int] = frozenset()
        self._hk_record_mods: frozenset[int] = frozenset()
        self._hk_watch_all: frozenset[int] = frozenset()
        self._refresh_cached_hotkeys_locked()

    def _refresh_cached_hotkeys_locked(self) -> None:
        if self._config.hotkeys_enabled:
            self._hk_toggle_vks = parse_kb_combo(self._config.hotkey_toggle)
            self._hk_record_vks = parse_kb_combo(self._config.hotkey_record)
        else:
            self._hk_toggle_vks = frozenset()
            self._hk_record_vks = frozenset()
        mods = frozenset((0x10, 0x11, 0x12))
        self._hk_toggle_mods = self._hk_toggle_vks & mods
        self._hk_record_mods = self._hk_record_vks & mods
        combined = self._hk_toggle_vks | self._hk_record_vks
        self._hk_watch_all = (combined | mods) if combined else frozenset()
        self._hk_wake.set()

    def _apply_telemetry_target_locked(self) -> None:
        if self._config.attach_mode == "app" and self._config.target_process:
            self._telemetry.set_preferred_process(self._config.target_process)
        else:
            self._telemetry.set_preferred_process("")

    @property
    def telemetry(self) -> FpsTelemetryEngine:
        return self._telemetry

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def start_hotkey_listener(self) -> None:
        if sys.platform != "win32":
            return
        with self._lock:
            if self._hk_thread and self._hk_thread.is_alive():
                return
            self._hk_stop.clear()
            self._hk_thread = threading.Thread(
                target=self._hotkey_loop,
                name="GameEditFpsHotkeys",
                daemon=True,
            )
            self._hk_thread.start()

    def stop_hotkey_listener(self) -> None:
        self._hk_stop.set()
        self._hk_wake.set()
        with self._lock:
            t = self._hk_thread
            self._hk_thread = None
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)

    def _hotkey_loop(self) -> None:
        mod_mask = frozenset((0x10, 0x11, 0x12))
        while not self._hk_stop.is_set():
            try:
                with self._lock:
                    toggle_vks = self._hk_toggle_vks
                    record_vks = self._hk_record_vks
                    toggle_mods = self._hk_toggle_mods
                    record_mods = self._hk_record_mods
                    watch_all = self._hk_watch_all
                if not watch_all:
                    self._hk_prev_toggle = False
                    self._hk_prev_record = False
                    self._hk_wake.clear()
                    if self._hk_stop.is_set():
                        break
                    self._hk_wake.wait()
                    continue

                pressed = _read_pressed_vks(watch_all)
                mods_pressed = pressed & mod_mask

                t_down = bool(toggle_vks) and toggle_vks.issubset(pressed) and mods_pressed == toggle_mods
                r_down = bool(record_vks) and record_vks.issubset(pressed) and mods_pressed == record_mods

                if t_down and not self._hk_prev_toggle:
                    try:
                        self.toggle()
                    except Exception:
                        pass
                if r_down and not self._hk_prev_record:
                    try:
                        if self._telemetry.get_benchmark_status().get("recording"):
                            self._telemetry.stop_benchmark()
                        else:
                            self._telemetry.start_benchmark()
                    except Exception:
                        pass

                self._hk_prev_toggle = t_down
                self._hk_prev_record = r_down
            except Exception:
                pass
            self._hk_stop.wait(0.075)

    @staticmethod
    def _merge_rtss_telemetry(snap: dict[str, Any], active_app: dict[str, Any] | None) -> dict[str, Any]:
        if not active_app:
            return snap
        out = dict(snap)
        cur_fps = float(out.get("fps") or 0.0)
        rtss_fps = float(active_app.get("fps") or 0.0)
        if rtss_fps > 0.0 and (cur_fps <= 0.0 or out.get("source_mode") != "etw"):
            out["fps"] = rtss_fps
            if float(active_app.get("frametime_ms") or 0.0) > 0.0:
                out["frametime_ms"] = float(active_app["frametime_ms"])
            if active_app.get("api_name"):
                out["api_name"] = str(active_app["api_name"])
            if active_app.get("process_name"):
                out["process_name"] = str(active_app["process_name"])
            if out.get("source_mode") != "etw":
                out["source_mode"] = "rtss"
        elif not out.get("process_name") and active_app.get("process_name"):
            out["process_name"] = str(active_app["process_name"])
        return out

    def get_state(self, *, include_live: bool = True) -> dict[str, Any]:
        with self._lock:
            cfg = self._config.to_dict()
            active = self._active
            visible_now = self._visible_now
            attached_proc = self._attached_process
            active_backend = self._active_backend
        snap = self._telemetry.get_snapshot() if include_live else dict(self._last_snapshot)
        rtss_status = get_rtss_status()
        if include_live and rtss_status["running"]:
            rtss_apps = read_rtss_hooked_apps(preferred_exe=attached_proc)
            snap = self._merge_rtss_telemetry(snap, rtss_apps.get("active_app"))
        return {
            "active": active,
            "visible_now": visible_now,
            "attached_process": attached_proc,
            "active_backend": active_backend,
            "rtss": rtss_status,
            "telemetry_running": self._telemetry.is_running,
            "windows_autostart": get_windows_autostart_enabled(),
            "config": cfg,
            "monitors": list_monitors(),
            "running_apps": list_attachable_windows() if include_live else [],
            "fullscreen_compat": get_fullscreen_compatibility(),
            "telemetry": snap,
            "osd_lines": [
                {"label": lbl, "value": val, "tone": tone}
                for lbl, val, tone in build_osd_lines(FpsOverlayConfig.from_payload(cfg), snap)
            ],
        }

    def get_live_snapshot(self, *, ensure_telemetry: bool = False) -> dict[str, Any]:
        if ensure_telemetry and not self._telemetry.is_running:
            self._telemetry.start()
        snap = self._telemetry.get_snapshot()
        with self._lock:
            cfg = FpsOverlayConfig(**self._config.to_dict())
            active = self._active
            visible_now = self._visible_now
            attached_proc = self._attached_process
            active_backend = self._active_backend
        rtss_status = get_rtss_status()
        if rtss_status["running"]:
            rtss_apps = read_rtss_hooked_apps(preferred_exe=attached_proc)
            snap = self._merge_rtss_telemetry(snap, rtss_apps.get("active_app"))
        with self._lock:
            self._last_snapshot = snap
        return {
            "active": active,
            "visible_now": visible_now,
            "attached_process": attached_proc,
            "active_backend": active_backend,
            "rtss": rtss_status,
            "telemetry": snap,
            "osd_lines": [
                {"label": lbl, "value": val, "tone": tone}
                for lbl, val, tone in build_osd_lines(cfg, snap)
            ],
        }

    def toggle(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.is_active:
            return self.stop()
        return self.start(payload)

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if sys.platform != "win32":
            raise RuntimeError("Экранный FPS-оверлей доступен только в Windows.")

        with self._lock:
            if payload:
                self._config = FpsOverlayConfig.from_payload(payload, self._config)
                self._refresh_cached_hotkeys_locked()
                self._apply_telemetry_target_locked()
            if self._active and self._thread and self._thread.is_alive():
                self._wake_event.set()
                return self.get_state()
            old_thread = self._thread

        if old_thread and old_thread.is_alive() and old_thread is not threading.current_thread():
            old_thread.join(timeout=1.5)

        st_rtss = get_rtss_status()
        if st_rtss["installed"]:
            ensure_rtss_profiles(install_exe=st_rtss["install_path"], reload_now=st_rtss["running"])
            if not st_rtss["running"]:
                launch_rtss(wait_sec=3.0)

        self._telemetry.start()

        with self._lock:
            self._stop_event.clear()
            self._wake_event.clear()
            self._active = True
            self._active_backend = "rtss" if get_rtss_status()["running"] else "rtss_waiting"
            self._thread = threading.Thread(target=self._run_loop, name="GameEditRtssOsd", daemon=True)
            self._thread.start()

        return self.get_state()

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._config = FpsOverlayConfig.from_payload(payload, self._config)
            self._refresh_cached_hotkeys_locked()
            self._apply_telemetry_target_locked()
            active = self._active
        if active:
            self._wake_event.set()
        return self.get_state()

    def stop(self, *, stop_telemetry: bool = True) -> dict[str, Any]:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._rtss.release_osd()
        with self._lock:
            self._active = False
            self._visible_now = False
            self._attached_process = ""
            self._active_backend = "rtss"
            self._thread = None
        if stop_telemetry and not self._telemetry.get_benchmark_status().get("recording"):
            self._telemetry.stop()
        return self.get_state(include_live=False)

    def shutdown(self) -> None:
        self.stop_hotkey_listener()
        self.stop(stop_telemetry=True)
        self._telemetry.stop()

    # --- Foreground Detection & RTSS Push Loop ---

    def _lookup_pid_exe_path(self, pid: int) -> tuple[str, str]:
        cached = self._pid_path_cache.get(pid)
        if cached is not None:
            return cached
        full = get_process_path_by_pid(pid)
        exe = os.path.basename(full).strip()
        pair = (exe, full.lower())
        if len(self._pid_path_cache) > 128:
            self._pid_path_cache.clear()
        self._pid_path_cache[pid] = pair
        return pair

    def _inspect_foreground(self) -> tuple[int, str, str, str]:
        """Return `(pid, exe, full_path_lower, class_lower)` for the foreground window."""
        if sys.platform != "win32":
            return 0, "", "", ""
        fg_hwnd = _user32.GetForegroundWindow()
        if not fg_hwnd or not _user32.IsWindowVisible(fg_hwnd) or _user32.IsIconic(fg_hwnd):
            return 0, "", "", ""
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(pid))
        pid_int = int(pid.value)
        if pid_int <= 4 or pid_int == self._self_pid:
            return 0, "", "", ""
        exe, full_low = self._lookup_pid_exe_path(pid_int)
        cls_buf = ctypes.create_unicode_buffer(128)
        _user32.GetClassNameW(fg_hwnd, cls_buf, len(cls_buf))
        cls_low = cls_buf.value.strip().lower()
        return pid_int, exe, full_low, cls_low

    def _sync_rtss_tick(self) -> None:
        with self._lock:
            cfg = FpsOverlayConfig(**self._config.to_dict())

        fg_pid, fg_exe, fg_full_low, fg_cls_low = self._inspect_foreground()
        fg_exe_low = fg_exe.lower()
        target_low = cfg.target_process.lower()

        pref_exe = target_low if (cfg.attach_mode == "app" and target_low) else fg_exe
        rtss_info = read_rtss_hooked_apps(preferred_pid=fg_pid or None, preferred_exe=pref_exe)

        if not rtss_info["running"]:
            with self._lock:
                self._visible_now = False
                self._attached_process = ""
                self._active_backend = "rtss_waiting"
            return

        active_app = rtss_info.get("active_app")
        pid_to_exe = rtss_info.get("pid_to_exe") or {}
        if not fg_exe and fg_pid in pid_to_exe:
            fg_exe = str(pid_to_exe[fg_pid])
            fg_exe_low = fg_exe.lower()
        fg_hooked = fg_pid > 4 and fg_pid in rtss_info["hooked_pids"]
        active_proc_name = str((active_app or {}).get("process_name") or "")

        if cfg.attach_mode == "app":
            if not target_low:
                should_push = False
                disp_proc = ""
            else:
                fg_matches = fg_exe_low == target_low
                rtss_matches = active_proc_name.lower() == target_low
                should_push = fg_matches or rtss_matches
                disp_proc = fg_exe if fg_matches else (active_proc_name if rtss_matches else "")
        else:
            # Default "games" mode: push ONLY when the focused foreground window is a game
            # (never leak OSD onto VPN clients like Hiddify, browsers, or desktop apps)
            has_3d = fg_pid > 4 and self._telemetry.has_active_3d_frames(fg_pid)
            fg_is_game = bool(fg_exe_low) and _is_likely_game_process(
                fg_exe_low, fg_full_low, fg_cls_low, has_3d_etw=has_3d
            )
            should_push = fg_hooked or fg_is_game
            disp_proc = fg_exe if should_push else ""

        if not should_push:
            if self._rtss.is_slot_claimed:
                self._rtss.release_osd()
            with self._lock:
                self._visible_now = False
                self._attached_process = ""
                self._active_backend = "rtss"
            return

        snap = self._merge_rtss_telemetry(self._telemetry.get_snapshot(), active_app)
        lines = build_osd_lines(cfg, snap)
        graph_samples = (
            list(snap.get("frametime_graph") or [])
            if (cfg.show_graph and cfg.layout != "compact")
            else None
        )
        pushed = self._rtss.update_osd(
            lines,
            resolve_osd_palette(cfg),
            layout=cfg.layout,
            position=cfg.position,
            scale=cfg.scale,
            graph_samples=graph_samples,
        )
        with self._lock:
            self._last_snapshot = snap
            self._visible_now = bool(pushed)
            self._attached_process = disp_proc
            self._active_backend = "rtss"

    def _run_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    self._sync_rtss_tick()
                except Exception:
                    pass
                with self._lock:
                    wait_sec = max(0.2, self._config.refresh_ms / 1000.0)
                self._wake_event.wait(timeout=wait_sec)
                self._wake_event.clear()
        finally:
            self._rtss.release_osd()
            with self._lock:
                self._active = False
                self._visible_now = False
                self._attached_process = ""
                self._active_backend = "rtss"
