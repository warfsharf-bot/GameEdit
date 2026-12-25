"""Native Windows click-through, always-on-top transparent FPS & Hardware Telemetry OSD.

Pure Win32 `UpdateLayeredWindow` + GDI+ 32-bit per-pixel alpha rendering via ctypes:
- 100% transparent floating text by default (zero intrusive background box or border)
- Razor-sharp antialiased text with crisp dark outline for readability over any game scene
- Zero DLL injection (100% anti-cheat safe: Vanguard, EAC, BattlEye, VAC, Ricochet)
- Zero external dependencies, PyInstaller-safe
- Never steals game focus (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW`)
- `WM_DISPLAYCHANGE` + `EVENT_SYSTEM_FOREGROUND` WinEvent hook keep the overlay positioned and
  topmost across resolution changes and Fullscreen Optimizations (FSO) / Borderless games
- Immortal module-level WNDPROC & WinEvent callbacks preventing ctypes use-after-free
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
from app.core.security import resolve_system_binary

# Win32 constants
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_ERASEBKGND = 0x0014
WM_DISPLAYCHANGE = 0x007E
WM_TIMER = 0x0113
WM_APP_CONFIG = 0x8011
WM_APP_FG_CHANGED = 0x8012

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MOVESIZEEND = 0x000B
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

# GDI+ constants
_GDIP_FONT_BOLD = 1
_GDIP_UNIT_PIXEL = 2
_GDIP_TEXT_HINT_AA_GRID = 3
_GDIP_SMOOTH_AA = 4

VALID_LAYOUTS = ("vertical", "horizontal", "compact")
VALID_ATTACH_MODES = ("games", "app", "monitor")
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
    # Clean any existing entries first so switching modes never leaves duplicates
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

    # If Admin, create an elevated ONLOGON Scheduled Task so ETW works at boot with ZERO UAC prompt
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

    # Fallback: HKCU Run key (works without Admin, boots minimized with zero UAC dialog)
    if winreg is not None:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _AUTOSTART_RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, _AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, f'"{exe}" {args}')
        return {"enabled": True, "method": "hkcu_run"}

    return {"enabled": False, "method": "failed"}

# Single clean, high-contrast transparent-text palette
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


def _hex_to_argb(hex_str: str, alpha: int = 255) -> int:
    clean = str(hex_str or "").strip().lstrip("#")
    if len(clean) != 6:
        return (max(0, min(255, alpha)) << 24) | 0xFFFFFF
    try:
        r = int(clean[0:2], 16)
        g = int(clean[2:4], 16)
        b = int(clean[4:6], 16)
    except ValueError:
        return (max(0, min(255, alpha)) << 24) | 0xFFFFFF
    return (max(0, min(255, alpha)) << 24) | (r << 16) | (g << 8) | b


@dataclass
class FpsOverlayConfig:
    config_version: int = _CURRENT_CONFIG_VERSION
    preset: str = "default"
    attach_mode: str = "games"  # games | app | monitor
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

        # Migrate legacy v1 configs (which forced opaque box + Afterburner presets) cleanly once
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
        if attach_mode not in VALID_ATTACH_MODES:
            attach_mode = ref.attach_mode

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
    """Build structured `(label, value, tone)` lines for both native Win32 OSD and UI live preview."""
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
# Win32 + GDI+ Per-Pixel Alpha Layered Window Bindings
# ---------------------------------------------------------------------------

_FPS_INSTANCES_LOCK = threading.Lock()
_FPS_INSTANCES_BY_HWND: dict[int, FpsOverlayManager] = {}
_FPS_CLASS_REGISTERED = False
_FPS_CLASS_NAME = "GameEditFpsOsdOverlayWndV2"

if sys.platform == "win32":
    _WNDPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    _WINEVENTPROC = ctypes.WINFUNCTYPE(
        None,
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.HWND,
        wintypes.LONG,
        wintypes.LONG,
        wintypes.DWORD,
        wintypes.DWORD,
    )

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HICON),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", ctypes.c_long),
            ("biHeight", ctypes.c_long),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", ctypes.c_long),
            ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte),
            ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte),
            ("AlphaFormat", ctypes.c_ubyte),
        ]

    class _GdiplusStartupInput(ctypes.Structure):
        _fields_ = [
            ("GdiplusVersion", wintypes.UINT),
            ("DebugEventCallback", ctypes.c_void_p),
            ("SuppressBackgroundThread", wintypes.BOOL),
            ("SuppressExternalCodecs", wintypes.BOOL),
        ]

    class _RectF(ctypes.Structure):
        _fields_ = [
            ("X", ctypes.c_float),
            ("Y", ctypes.c_float),
            ("Width", ctypes.c_float),
            ("Height", ctypes.c_float),
        ]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        _dwmapi_ov = ctypes.WinDLL("dwmapi", use_last_error=True)
    except OSError:
        _dwmapi_ov = None
    try:
        _gdip = ctypes.WinDLL("gdiplus", use_last_error=True)
    except OSError:
        _gdip = None

    _WNDENUMPROC_OV = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    _user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    _user32.RegisterClassExW.restype = wintypes.ATOM
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.DefWindowProcW.restype = ctypes.c_ssize_t
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND,
        wintypes.HDC,
        ctypes.POINTER(wintypes.POINT),
        ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC,
        ctypes.POINTER(wintypes.POINT),
        wintypes.COLORREF,
        ctypes.POINTER(_BLENDFUNCTION),
        wintypes.DWORD,
    ]
    _user32.UpdateLayeredWindow.restype = wintypes.BOOL
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = ctypes.c_int
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.restype = ctypes.c_ssize_t
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None
    _user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, wintypes.LPVOID]
    _user32.SetTimer.restype = ctypes.c_size_t
    _user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    _user32.KillTimer.restype = wintypes.BOOL
    _user32.SetWinEventHook.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, _WINEVENTPROC,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    ]
    _user32.SetWinEventHook.restype = wintypes.HANDLE
    _user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    _user32.UnhookWinEvent.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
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

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_BITMAPINFOHEADER),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL

    if _gdip is not None:
        _gdip.GdiplusStartup.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(_GdiplusStartupInput),
            ctypes.c_void_p,
        ]
        _gdip.GdiplusStartup.restype = ctypes.c_int
        _gdip.GdiplusShutdown.argtypes = [ctypes.c_void_p]
        _gdip.GdiplusShutdown.restype = None
        _gdip.GdipCreateFromHDC.argtypes = [wintypes.HDC, ctypes.POINTER(ctypes.c_void_p)]
        _gdip.GdipCreateFromHDC.restype = ctypes.c_int
        _gdip.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
        _gdip.GdipDeleteGraphics.restype = ctypes.c_int
        _gdip.GdipGraphicsClear.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        _gdip.GdipGraphicsClear.restype = ctypes.c_int
        _gdip.GdipSetTextRenderingHint.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _gdip.GdipSetTextRenderingHint.restype = ctypes.c_int
        _gdip.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _gdip.GdipSetSmoothingMode.restype = ctypes.c_int
        _gdip.GdipCreateFontFamilyFromName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        _gdip.GdipCreateFontFamilyFromName.restype = ctypes.c_int
        _gdip.GdipDeleteFontFamily.argtypes = [ctypes.c_void_p]
        _gdip.GdipDeleteFontFamily.restype = ctypes.c_int
        _gdip.GdipCreateFont.argtypes = [
            ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
        ]
        _gdip.GdipCreateFont.restype = ctypes.c_int
        _gdip.GdipDeleteFont.argtypes = [ctypes.c_void_p]
        _gdip.GdipDeleteFont.restype = ctypes.c_int
        _gdip.GdipCreateStringFormat.argtypes = [ctypes.c_int, wintypes.WORD, ctypes.POINTER(ctypes.c_void_p)]
        _gdip.GdipCreateStringFormat.restype = ctypes.c_int
        _gdip.GdipSetStringFormatAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _gdip.GdipSetStringFormatAlign.restype = ctypes.c_int
        _gdip.GdipDeleteStringFormat.argtypes = [ctypes.c_void_p]
        _gdip.GdipDeleteStringFormat.restype = ctypes.c_int
        _gdip.GdipCreateSolidFill.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        _gdip.GdipCreateSolidFill.restype = ctypes.c_int
        _gdip.GdipDeleteBrush.argtypes = [ctypes.c_void_p]
        _gdip.GdipDeleteBrush.restype = ctypes.c_int
        _gdip.GdipCreatePen1.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        _gdip.GdipCreatePen1.restype = ctypes.c_int
        _gdip.GdipDeletePen.argtypes = [ctypes.c_void_p]
        _gdip.GdipDeletePen.restype = ctypes.c_int
        _gdip.GdipFillRectangle.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float
        ]
        _gdip.GdipFillRectangle.restype = ctypes.c_int
        _gdip.GdipDrawLine.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float
        ]
        _gdip.GdipDrawLine.restype = ctypes.c_int
        _gdip.GdipDrawString.argtypes = [
            ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p,
            ctypes.POINTER(_RectF), ctypes.c_void_p, ctypes.c_void_p,
        ]
        _gdip.GdipDrawString.restype = ctypes.c_int

    def _fps_wnd_proc_impl(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        try:
            hwnd_key = int(hwnd or 0)
            if msg == WM_ERASEBKGND:
                return 1
            if msg in (WM_APP_CONFIG, WM_DISPLAYCHANGE):
                with _FPS_INSTANCES_LOCK:
                    mgr = _FPS_INSTANCES_BY_HWND.get(hwnd_key)
                if mgr is not None:
                    if msg == WM_DISPLAYCHANGE:
                        list_monitors(force_refresh=True)
                    mgr._apply_layout_and_timer(hwnd_key)
                    mgr._arm_topmost_burst(hwnd_key)
                    return 0
            elif msg == WM_APP_FG_CHANGED:
                with _FPS_INSTANCES_LOCK:
                    mgr = _FPS_INSTANCES_BY_HWND.get(hwnd_key)
                if mgr is not None:
                    mgr._on_foreground_event(hwnd_key)
                    mgr._arm_topmost_burst(hwnd_key)
                    return 0
            elif msg == WM_TIMER:
                with _FPS_INSTANCES_LOCK:
                    mgr = _FPS_INSTANCES_BY_HWND.get(hwnd_key)
                if wparam == 1:
                    if mgr is not None:
                        mgr._on_refresh_tick(hwnd_key)
                elif wparam == 2:
                    if mgr is not None and mgr._is_currently_visible():
                        _user32.SetWindowPos(
                            hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                        )
                elif wparam == 3:
                    if mgr is not None:
                        mgr._step_topmost_burst(hwnd_key)
                return 0
            elif msg == WM_CLOSE:
                _user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                _user32.KillTimer(hwnd, 1)
                _user32.KillTimer(hwnd, 2)
                _user32.KillTimer(hwnd, 3)
                with _FPS_INSTANCES_LOCK:
                    _FPS_INSTANCES_BY_HWND.pop(hwnd_key, None)
                _user32.PostQuitMessage(0)
                return 0
            return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception:
            try:
                return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
            except Exception:
                return 0

    def _foreground_hook_impl(
        _hook: Any, _event: int, _fg_hwnd: int, _id_obj: int, _id_child: int, _tid: int, _ms: int
    ) -> None:
        # Immediately re-evaluate attachment visibility, anchor rect, and TOPMOST on focus/move changes
        try:
            with _FPS_INSTANCES_LOCK:
                hwnds = list(_FPS_INSTANCES_BY_HWND.keys())
            for h in hwnds:
                _user32.PostMessageW(h, WM_APP_FG_CHANGED, 0, 0)
        except Exception:
            pass

    _IMMORTAL_FPS_WNDPROC = _WNDPROC(_fps_wnd_proc_impl)
    _IMMORTAL_FG_HOOK_CB = _WINEVENTPROC(_foreground_hook_impl)

    def _ensure_fps_class_registered(hinstance: Any) -> None:
        global _FPS_CLASS_REGISTERED
        with _FPS_INSTANCES_LOCK:
            if _FPS_CLASS_REGISTERED:
                return
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = _IMMORTAL_FPS_WNDPROC
            wc.hInstance = hinstance
            wc.lpszClassName = _FPS_CLASS_NAME
            atom = _user32.RegisterClassExW(ctypes.byref(wc))
            if atom or ctypes.get_last_error() == 1410:
                _FPS_CLASS_REGISTERED = True


class _GdipSurfaceCache:
    """Reusable 32-bit premultiplied BGRA DIB + GDI+ Font/Brush cache for minimal CPU/GC overhead."""

    def __init__(self) -> None:
        self.token = ctypes.c_void_p()
        self.ready = False
        self.mem_dc: Any = None
        self.hbmp: Any = None
        self.old_bmp: Any = None
        self.w = 0
        self.h = 0
        self.font_family = ctypes.c_void_p()
        self.font = ctypes.c_void_p()
        self.font_size = 0.0
        self.sf_left = ctypes.c_void_p()
        self.sf_right = ctypes.c_void_p()
        self.brushes: dict[int, ctypes.c_void_p] = {}
        self.pens: dict[tuple[int, float], ctypes.c_void_p] = {}

        if sys.platform != "win32" or _gdip is None:
            return
        si = _GdiplusStartupInput(1, None, False, False)
        if _gdip.GdiplusStartup(ctypes.byref(self.token), ctypes.byref(si), None) != 0:
            return
        for fname in ("Consolas", "Cascadia Mono", "Segoe UI"):
            fam = ctypes.c_void_p()
            if _gdip.GdipCreateFontFamilyFromName(fname, None, ctypes.byref(fam)) == 0 and fam.value:
                self.font_family = fam
                break
        if not self.font_family.value:
            _gdip.GdiplusShutdown(self.token)
            return
        _gdip.GdipCreateStringFormat(0, 0, ctypes.byref(self.sf_left))
        _gdip.GdipSetStringFormatAlign(self.sf_left, 0)  # Near (left)
        _gdip.GdipCreateStringFormat(0, 0, ctypes.byref(self.sf_right))
        _gdip.GdipSetStringFormatAlign(self.sf_right, 2)  # Far (right)
        self.mem_dc = _gdi32.CreateCompatibleDC(None)
        self.ready = bool(self.mem_dc)

    def ensure_surface(self, w: int, h: int, font_px: float) -> bool:
        if not self.ready or _gdip is None:
            return False
        if w != self.w or h != self.h or not self.hbmp:
            if self.hbmp:
                _gdi32.SelectObject(self.mem_dc, self.old_bmp)
                _gdi32.DeleteObject(self.hbmp)
                self.hbmp = None
            bmi = _BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h  # Top-down 32-bit BGRA
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bits = ctypes.c_void_p()
            self.hbmp = _gdi32.CreateDIBSection(self.mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
            if not self.hbmp:
                return False
            self.old_bmp = _gdi32.SelectObject(self.mem_dc, self.hbmp)
            self.w = w
            self.h = h
        if abs(font_px - self.font_size) > 0.1 or not self.font.value:
            if self.font.value:
                _gdip.GdipDeleteFont(self.font)
                self.font = ctypes.c_void_p()
            _gdip.GdipCreateFont(
                self.font_family, ctypes.c_float(font_px), _GDIP_FONT_BOLD, _GDIP_UNIT_PIXEL, ctypes.byref(self.font)
            )
            self.font_size = font_px
        return bool(self.hbmp and self.font.value)

    def brush(self, argb: int) -> ctypes.c_void_p:
        b = self.brushes.get(argb)
        if b is None:
            b = ctypes.c_void_p()
            _gdip.GdipCreateSolidFill(ctypes.c_uint32(argb), ctypes.byref(b))
            self.brushes[argb] = b
        return b

    def pen(self, argb: int, width: float) -> ctypes.c_void_p:
        key = (argb, round(width, 2))
        p = self.pens.get(key)
        if p is None:
            p = ctypes.c_void_p()
            _gdip.GdipCreatePen1(ctypes.c_uint32(argb), ctypes.c_float(width), _GDIP_UNIT_PIXEL, ctypes.byref(p))
            self.pens[key] = p
        return p

    def dispose(self) -> None:
        if _gdip is not None:
            for b in self.brushes.values():
                if b.value:
                    _gdip.GdipDeleteBrush(b)
            self.brushes.clear()
            for p in self.pens.values():
                if p.value:
                    _gdip.GdipDeletePen(p)
            self.pens.clear()
            for obj, fn in (
                (self.font, _gdip.GdipDeleteFont),
                (self.font_family, _gdip.GdipDeleteFontFamily),
                (self.sf_left, _gdip.GdipDeleteStringFormat),
                (self.sf_right, _gdip.GdipDeleteStringFormat),
            ):
                if obj.value:
                    fn(obj)
        if self.hbmp and self.mem_dc:
            _gdi32.SelectObject(self.mem_dc, self.old_bmp)
            _gdi32.DeleteObject(self.hbmp)
            self.hbmp = None
        if self.mem_dc:
            _gdi32.DeleteDC(self.mem_dc)
            self.mem_dc = None
        if self.ready and _gdip is not None and self.token.value:
            _gdip.GdiplusShutdown(self.token)
        self.ready = False


def _get_window_visible_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return `(left, top, width, height)` of the visible window bounds (excluding DWM shadow margins)."""
    if sys.platform != "win32" or not hwnd:
        return None
    rc = wintypes.RECT()
    got = False
    if _dwmapi_ov is not None:
        try:
            hr = _dwmapi_ov.DwmGetWindowAttribute(
                hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rc), ctypes.sizeof(rc)
            )
            if hr == 0:
                got = True
        except Exception:
            pass
    if not got:
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rc)):
            return None
    w = rc.right - rc.left
    h = rc.bottom - rc.top
    if w < 120 or h < 80:
        return None
    return int(rc.left), int(rc.top), int(w), int(h)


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
    """List visible top-level desktop apps/games the user can attach the FPS overlay to."""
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
    """Manages the live transparent Win32 OSD window, telemetry engine, and global hotkeys."""

    def __init__(
        self,
        telemetry: FpsTelemetryEngine | None = None,
        initial_config: dict[str, Any] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._telemetry = telemetry or FpsTelemetryEngine()
        self._config = FpsOverlayConfig.from_payload(initial_config)
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._ready_event = threading.Event()
        self._active = False
        self._visible_now = False
        self._attached_process = ""
        self._self_pid = os.getpid()
        self._pid_path_cache: dict[int, tuple[str, str]] = {}
        self._last_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._topmost_burst_left: int = 0
        self._last_snapshot: dict[str, Any] = self._telemetry.get_snapshot()
        self._gdip_cache: _GdipSurfaceCache | None = None
        self._apply_telemetry_target_locked()

        # Cached parsed hotkey VKs (recomputed only on config updates, zero string/set allocations per tick)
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

    def _is_currently_visible(self) -> bool:
        with self._lock:
            return self._active and self._visible_now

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
                    # Zero wakeups while FPS hotkeys are disabled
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

    def get_state(self, *, include_live: bool = True) -> dict[str, Any]:
        with self._lock:
            cfg = self._config.to_dict()
            active = self._active
            visible_now = self._visible_now
            attached_proc = self._attached_process
        snap = self._telemetry.get_snapshot() if include_live else dict(self._last_snapshot)
        return {
            "active": active,
            "visible_now": visible_now,
            "attached_process": attached_proc,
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
            self._last_snapshot = snap
        return {
            "active": active,
            "visible_now": visible_now,
            "attached_process": attached_proc,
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
            if self._active and self._hwnd:
                hwnd = self._hwnd
                _user32.PostMessageW(hwnd, WM_APP_CONFIG, 0, 0)
                return self.get_state()
            old_thread = self._thread

        if old_thread and old_thread.is_alive() and old_thread is not threading.current_thread():
            old_thread.join(timeout=1.5)

        self._telemetry.start()

        with self._lock:
            self._ready_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="GameEditFpsOsd", daemon=True)
            self._thread.start()

        self._ready_event.wait(timeout=3.0)
        return self.get_state()

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._config = FpsOverlayConfig.from_payload(payload, self._config)
            self._refresh_cached_hotkeys_locked()
            self._apply_telemetry_target_locked()
            hwnd = self._hwnd if self._active else None
        if hwnd and sys.platform == "win32":
            _user32.PostMessageW(hwnd, WM_APP_CONFIG, 0, 0)
        return self.get_state()

    def stop(self, *, stop_telemetry: bool = True) -> dict[str, Any]:
        with self._lock:
            hwnd = self._hwnd
            thread = self._thread
        if hwnd and sys.platform == "win32":
            _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            self._active = False
            self._visible_now = False
            self._attached_process = ""
            self._hwnd = None
            self._thread = None
        if stop_telemetry and not self._telemetry.get_benchmark_status().get("recording"):
            self._telemetry.stop()
        return self.get_state(include_live=False)

    def shutdown(self) -> None:
        self.stop_hotkey_listener()
        self.stop(stop_telemetry=True)
        self._telemetry.stop()

    # --- Window Attachment, Geometry & Per-Pixel Alpha GDI+ Painting ---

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

    def _resolve_attach_target(
        self,
        cfg: FpsOverlayConfig,
    ) -> tuple[bool, tuple[int, int, int, int] | None, str]:
        """Determine `(should_show, anchor_rect, attached_exe)` for current attach_mode."""
        if cfg.attach_mode == "monitor":
            return True, None, ""

        if sys.platform != "win32":
            return False, None, ""

        fg_hwnd = _user32.GetForegroundWindow()
        if not fg_hwnd or not _user32.IsWindowVisible(fg_hwnd) or _user32.IsIconic(fg_hwnd):
            return False, None, ""

        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(pid))
        pid_int = int(pid.value)
        if pid_int <= 4 or pid_int == self._self_pid:
            return False, None, ""

        exe, full_low = self._lookup_pid_exe_path(pid_int)
        exe_low = exe.lower()
        if not exe_low:
            return False, None, ""

        if cfg.attach_mode == "app":
            target = cfg.target_process.lower()
            if not target or exe_low != target:
                return False, None, ""
            rect = _get_window_visible_rect(int(fg_hwnd))
            return (rect is not None), rect, exe

        # Default "games" mode: auto-attach only to active game windows, never desktop/browsers/shell
        cls_buf = ctypes.create_unicode_buffer(128)
        _user32.GetClassNameW(fg_hwnd, cls_buf, len(cls_buf))
        cls_low = cls_buf.value.strip().lower()
        has_3d = self._telemetry.has_active_3d_frames(pid_int)
        if not _is_likely_game_process(exe_low, full_low, cls_low, has_3d_etw=has_3d):
            return False, None, ""

        rect = _get_window_visible_rect(int(fg_hwnd))
        return (rect is not None), rect, exe

    def _compute_window_rect(
        self,
        cfg: FpsOverlayConfig,
        lines: list[tuple[str, str, str]],
        anchor_rect: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int, int, int]:
        s = cfg.scale
        pad_x = max(6, round((10 if cfg.show_bg else 5) * s))
        pad_y = max(4, round((8 if cfg.show_bg else 4) * s))
        row_h = max(16, round(19 * s))
        char_w = max(6.8, 8.6 * s)

        if cfg.layout == "horizontal":
            parts = [f"{lbl} {val}" for lbl, val, _ in lines]
            full_text = "  |  ".join(parts)
            w = max(round(200 * s), pad_x * 2 + round(len(full_text) * char_w) + round(14 * s))
            h = pad_y * 2 + row_h + (round(34 * s) if cfg.show_graph else 0)
        else:
            max_lbl = max((len(lbl) for lbl, _, _ in lines), default=4)
            max_val = max((len(val) for _, val, _ in lines), default=6)
            col_gap = round(14 * s)
            w = max(
                round(190 * s),
                pad_x * 2 + round((max_lbl + max_val) * char_w) + col_gap + round(14 * s),
            )
            graph_h = round(42 * s) if (cfg.show_graph and cfg.layout != "compact") else 0
            h = pad_y * 2 + len(lines) * row_h + (graph_h + round(6 * s) if graph_h else 0)

        w = min(1280, max(140, int(w)))
        h = min(680, max(28, int(h)))

        if anchor_rect is not None:
            ml, mt, mw, mh = anchor_rect
        else:
            monitors = list_monitors()
            mon = monitors[cfg.monitor_index] if cfg.monitor_index < len(monitors) else monitors[0]
            ml, mt, mw, mh = mon["left"], mon["top"], mon["width"], mon["height"]

        pos = cfg.position
        if pos.endswith("_left"):
            x = ml + cfg.offset_x
        elif pos.endswith("_right"):
            x = ml + mw - w - cfg.offset_x
        else:
            x = ml + (mw - w) // 2 + cfg.offset_x

        if pos.startswith("top_"):
            y = mt + cfg.offset_y
        else:
            y = mt + mh - h - cfg.offset_y

        return x, y, w, h

    def _render_layered(
        self,
        hwnd: int,
        cfg: FpsOverlayConfig,
        snap: dict[str, Any],
        anchor_rect: tuple[int, int, int, int] | None = None,
    ) -> None:
        cache = self._gdip_cache
        if cache is None or not cache.ready or _gdip is None:
            return

        lines = build_osd_lines(cfg, snap)
        x, y, w, h = self._compute_window_rect(cfg, lines, anchor_rect=anchor_rect)
        s = cfg.scale
        font_px = max(11.5, round(13.5 * s, 1))
        if not cache.ensure_surface(w, h, font_px):
            return

        gfx = ctypes.c_void_p()
        if _gdip.GdipCreateFromHDC(cache.mem_dc, ctypes.byref(gfx)) != 0 or not gfx.value:
            return

        try:
            _gdip.GdipSetTextRenderingHint(gfx, _GDIP_TEXT_HINT_AA_GRID)
            _gdip.GdipSetSmoothingMode(gfx, _GDIP_SMOOTH_AA)
            # Clear to 100% transparent alpha (0x00000000)
            _gdip.GdipGraphicsClear(gfx, 0x00000000)

            palette = resolve_osd_palette(cfg)

            # Optional subtle translucent backdrop (OFF by default — pure floating text!)
            if cfg.show_bg:
                bg_brush = cache.brush(_hex_to_argb(palette["bg"], 122))
                _gdip.GdipFillRectangle(gfx, bg_brush, 0.0, 0.0, float(w), float(h))

            shadow_brush = cache.brush(0xE8000000)
            accent_argb = _hex_to_argb(palette["accent"], 255)
            muted_argb = _hex_to_argb(palette["muted"], 220)

            def tone_argb(tone: str) -> int:
                return _hex_to_argb(palette.get(tone, palette["fps"]), 255)

            def draw_outlined(tx: float, ty: float, tw: float, th: float, text: str, argb: int, sf: ctypes.c_void_p) -> None:
                if not text:
                    return
                n = len(text)
                # Crisp 4-way dark outline + subtle drop shadow for maximum contrast on any game background
                for dx, dy in ((-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0), (1.0, 1.0)):
                    rc_s = _RectF(tx + dx, ty + dy, tw, th)
                    _gdip.GdipDrawString(gfx, text, n, cache.font, ctypes.byref(rc_s), sf, shadow_brush)
                rc = _RectF(tx, ty, tw, th)
                _gdip.GdipDrawString(gfx, text, n, cache.font, ctypes.byref(rc), sf, cache.brush(argb))

            pad_x = float(max(6, round((10 if cfg.show_bg else 5) * s)))
            pad_y = float(max(4, round((8 if cfg.show_bg else 4) * s)))
            row_h = float(max(16, round(19 * s)))
            char_w = float(max(6.8, 8.6 * s))

            if cfg.layout == "horizontal":
                cx = pad_x
                cy = pad_y
                for idx, (lbl, val, tone) in enumerate(lines):
                    if idx > 0:
                        sep = " | "
                        sw = len(sep) * char_w + 4.0
                        draw_outlined(cx, cy, sw, row_h + 2.0, sep, muted_argb, cache.sf_left)
                        cx += len(sep) * char_w
                    lbl_col = tone_argb(tone) if tone in ("gpu", "cpu", "ram", "spike") else accent_argb
                    lw = (len(lbl) + 1) * char_w + 6.0
                    draw_outlined(cx, cy, lw, row_h + 2.0, lbl + " ", lbl_col, cache.sf_left)
                    cx += (len(lbl) + 1) * char_w
                    vw = len(val) * char_w + 8.0
                    draw_outlined(cx, cy, vw, row_h + 2.0, val, tone_argb(tone), cache.sf_left)
                    cx += len(val) * char_w
                graph_top = pad_y + row_h + 4.0 * s
            else:
                cy = pad_y
                inner_w = max(40.0, float(w) - pad_x * 2.0)
                for lbl, val, tone in lines:
                    lbl_col = tone_argb(tone) if tone in ("gpu", "cpu", "ram", "spike") else accent_argb
                    draw_outlined(pad_x, cy, inner_w, row_h + 2.0, lbl, lbl_col, cache.sf_left)
                    draw_outlined(pad_x, cy, inner_w, row_h + 2.0, val, tone_argb(tone), cache.sf_right)
                    cy += row_h
                graph_top = cy + 3.0 * s

            # Transparent floating Frametime Graph (no solid black box!)
            if cfg.show_graph and cfg.layout != "compact":
                g_left = pad_x
                g_right = float(w) - pad_x
                g_bottom = float(h) - pad_y
                g_top = graph_top
                gw = g_right - g_left
                gh = g_bottom - g_top
                if gw >= 40.0 and gh >= 16.0:
                    if cfg.show_bg:
                        g_bg = cache.brush(0x5506080C)
                        _gdip.GdipFillRectangle(gfx, g_bg, g_left, g_top, gw, gh)

                    samples = list(snap.get("frametime_graph") or [])
                    max_ms = max(35.0, min(100.0, (max(samples) * 1.15) if samples else 35.0))

                    # Subtle 16.67ms (60 FPS) guide line
                    ref_y = g_bottom - ((16.67 / max_ms) * (gh - 4.0)) - 2.0
                    if g_top + 2.0 < ref_y < g_bottom - 2.0:
                        ref_pen = cache.pen(0x554ADE80, 1.0)
                        _gdip.GdipDrawLine(gfx, ref_pen, g_left, ref_y, g_right, ref_y)

                    if len(samples) >= 2:
                        line_w = max(1.3, 1.6 * s)
                        sh_pen = cache.pen(0xC0000000, line_w + 1.4)
                        g_pen = cache.pen(_hex_to_argb(palette["graph"], 245), line_w)
                        sp_pen = cache.pen(_hex_to_argb(palette["spike"], 255), line_w)
                        n = len(samples)
                        step_x = (gw - 2.0) / max(1, n - 1)
                        prev_x = g_left + 1.0
                        prev_y = g_bottom - 2.0 - (min(samples[0], max_ms) / max_ms * (gh - 4.0))
                        for i in range(1, n):
                            px = g_left + 1.0 + i * step_x
                            val_ms = samples[i]
                            py = g_bottom - 2.0 - (min(val_ms, max_ms) / max_ms * (gh - 4.0))
                            _gdip.GdipDrawLine(gfx, sh_pen, prev_x, prev_y + 1.0, px, py + 1.0)
                            _gdip.GdipDrawLine(gfx, sp_pen if val_ms >= 33.3 else g_pen, prev_x, prev_y, px, py)
                            prev_x, prev_y = px, py
        finally:
            _gdip.GdipDeleteGraphics(gfx)

        pt_dst = wintypes.POINT(x, y)
        sz = wintypes.SIZE(w, h)
        pt_src = wintypes.POINT(0, 0)
        blend = _BLENDFUNCTION(AC_SRC_OVER, 0, max(80, min(255, int(cfg.opacity))), AC_SRC_ALPHA)
        _user32.UpdateLayeredWindow(
            hwnd, None, ctypes.byref(pt_dst), ctypes.byref(sz),
            cache.mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        if (x, y, w, h) != self._last_rect:
            self._last_rect = (x, y, w, h)
            _user32.SetWindowPos(
                hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW
            )

    def _sync_visibility_and_render(self, hwnd: int, *, force_reposition: bool = False) -> None:
        with self._lock:
            cfg = FpsOverlayConfig(**self._config.to_dict())
            was_visible = self._visible_now

        should_show, anchor_rect, attached_exe = self._resolve_attach_target(cfg)
        if not should_show:
            with self._lock:
                self._visible_now = False
                self._attached_process = ""
            if was_visible or force_reposition:
                _user32.ShowWindow(hwnd, SW_HIDE)
            return

        snap = self._telemetry.get_snapshot()
        with self._lock:
            self._last_snapshot = snap
            self._visible_now = True
            self._attached_process = attached_exe

        if force_reposition or not was_visible:
            self._last_rect = (0, 0, 0, 0)
        self._render_layered(hwnd, cfg, snap, anchor_rect=anchor_rect)
        if force_reposition or not was_visible:
            _user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )

    def _on_foreground_event(self, hwnd: int) -> None:
        self._sync_visibility_and_render(hwnd, force_reposition=True)

    def _arm_topmost_burst(self, hwnd: int) -> None:
        """Schedule 4 fast TOPMOST re-assertions (every 180ms) after focus/mode switches so DX11 FSO games stay behind."""
        self._topmost_burst_left = 4
        _user32.SetTimer(hwnd, 3, 180, None)

    def _step_topmost_burst(self, hwnd: int) -> None:
        if self._topmost_burst_left <= 0:
            _user32.KillTimer(hwnd, 3)
            return
        self._topmost_burst_left -= 1
        self._sync_visibility_and_render(hwnd, force_reposition=True)
        if self._topmost_burst_left <= 0:
            _user32.KillTimer(hwnd, 3)

    def _on_refresh_tick(self, hwnd: int) -> None:
        self._sync_visibility_and_render(hwnd, force_reposition=False)

    def _apply_layout_and_timer(self, hwnd: int) -> None:
        with self._lock:
            refresh_ms = self._config.refresh_ms
        self._sync_visibility_and_render(hwnd, force_reposition=True)
        _user32.KillTimer(hwnd, 1)
        _user32.SetTimer(hwnd, 1, refresh_ms, None)

    def _run_loop(self) -> None:
        hwnd: int | None = None
        fg_hook: Any = None
        move_hook: Any = None
        cache = _GdipSurfaceCache()
        self._gdip_cache = cache
        try:
            hinstance = _kernel32.GetModuleHandleW(None)
            _ensure_fps_class_registered(hinstance)

            with self._lock:
                cfg = FpsOverlayConfig(**self._config.to_dict())
                snap = self._telemetry.get_snapshot()
                self._last_snapshot = snap
            lines = build_osd_lines(cfg, snap)
            x, y, w, h = self._compute_window_rect(cfg, lines)

            ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            raw_hwnd = _user32.CreateWindowExW(
                ex_style,
                _FPS_CLASS_NAME,
                "GameEdit FPS Overlay",
                WS_POPUP,
                x, y, w, h,
                None, None, hinstance, None,
            )
            if not raw_hwnd:
                self._ready_event.set()
                return

            hwnd = int(raw_hwnd)
            with _FPS_INSTANCES_LOCK:
                _FPS_INSTANCES_BY_HWND[hwnd] = self
            with self._lock:
                self._hwnd = hwnd
                self._active = True

            # Zero-polling OS hooks: react instantly on window focus switch or move/resize end
            fg_hook = _user32.SetWinEventHook(
                EVENT_SYSTEM_FOREGROUND,
                EVENT_SYSTEM_FOREGROUND,
                None,
                _IMMORTAL_FG_HOOK_CB,
                0,
                0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )
            move_hook = _user32.SetWinEventHook(
                EVENT_SYSTEM_MOVESIZEEND,
                EVENT_SYSTEM_MOVESIZEEND,
                None,
                _IMMORTAL_FG_HOOK_CB,
                0,
                0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )

            self._apply_layout_and_timer(hwnd)
            _user32.SetTimer(hwnd, 2, 500, None)
            self._ready_event.set()

            msg = wintypes.MSG()
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hk in (fg_hook, move_hook):
                if hk:
                    try:
                        _user32.UnhookWinEvent(hk)
                    except Exception:
                        pass
            if hwnd is not None:
                with _FPS_INSTANCES_LOCK:
                    _FPS_INSTANCES_BY_HWND.pop(hwnd, None)
            cache.dispose()
            self._gdip_cache = None
            with self._lock:
                self._active = False
                self._visible_now = False
                self._attached_process = ""
                self._hwnd = None
            self._ready_event.set()
