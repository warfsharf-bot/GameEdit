"""Lightweight Windows Game Watcher service for GameEdit.

Polls running processes via Win32 `CreateToolhelp32Snapshot` (zero subprocesses,
zero third-party dependencies, Low-Integrity safe) and automatically applies
per-game crosshair presets & Win32 overlay rules when a supported shooter launches
or exits.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from datetime import datetime, timezone
from typing import Any, Callable


WATCHED_GAME_PROCESSES: dict[str, tuple[str, ...]] = {
    "cs2": ("cs2.exe",),
    "valorant": ("valorant-win64-shipping.exe", "valorant.exe"),
    "apex": ("r5apex.exe", "r5apex_dx12.exe"),
    "fortnite": (
        "fortniteclient-win64-shipping.exe",
        "fortniteclient-win64-shipping_be.exe",
        "fortniteclient-win64-shipping_eac.exe",
    ),
    "pubg": ("tslgame.exe", "tslgame_be.exe", "execpubg.exe"),
    "overwatch2": ("overwatch.exe",),
    "r6s": ("rainbowsix.exe", "rainbowsix_vulkan.exe", "rainbowsix_be.exe"),
    "rust": ("rustclient.exe",),
    "tarkov": ("escapefromtarkov.exe", "escapefromtarkov_be.exe"),
    "warzone": ("cod.exe", "modernwarfare.exe", "blackops6.exe"),
    "the_finals": ("discovery.exe", "discovery-e.exe"),
    "marvel_rivals": ("marvel-win64-shipping.exe",),
    "deadlock": ("project8.exe",),
    "dbd": ("deadbydaylight-win64-shipping.exe", "deadbydaylight-egs-shipping.exe", "deadbydaylight.exe"),
    "minecraft": ("javaw.exe", "minecraft.windows.exe"),
    "tf2": ("tf_win64.exe",),
    "aimlabs": ("aimlab_tb.exe",),
    "kovaaks": ("fpsaimtrainer-win64-shipping.exe",),
}

WATCHED_GAME_LABELS: dict[str, str] = {
    "cs2": "Counter-Strike 2",
    "valorant": "VALORANT",
    "apex": "Apex Legends",
    "fortnite": "Fortnite",
    "pubg": "PUBG: BATTLEGROUNDS",
    "overwatch2": "Overwatch 2",
    "r6s": "Rainbow Six Siege",
    "rust": "Rust",
    "tarkov": "Escape from Tarkov",
    "warzone": "Call of Duty: Warzone / BO6",
    "the_finals": "THE FINALS",
    "marvel_rivals": "Marvel Rivals",
    "deadlock": "Deadlock",
    "dbd": "Dead by Daylight",
    "minecraft": "Minecraft",
    "tf2": "Team Fortress 2",
    "aimlabs": "Aimlabs",
    "kovaaks": "KovaaK's",
}

_EXE_TO_GAME: dict[str, str] = {
    exe.lower(): gid
    for gid, exes in WATCHED_GAME_PROCESSES.items()
    for exe in exes
}


def default_watcher_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "poll_interval_sec": 3.0,
        "auto_stop_overlay_on_exit": True,
        "rules": {},
    }


def sanitize_watcher_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = default_watcher_config()
    if not isinstance(raw, dict):
        return base
    try:
        interval = float(raw.get("poll_interval_sec", base["poll_interval_sec"]))
    except (TypeError, ValueError):
        interval = base["poll_interval_sec"]
    interval = max(1.5, min(15.0, round(interval, 1)))

    rules_clean: dict[str, dict[str, Any]] = {}
    raw_rules = raw.get("rules")
    if isinstance(raw_rules, dict):
        for gid, r in raw_rules.items():
            clean_gid = str(gid or "").strip().lower()
            if clean_gid not in WATCHED_GAME_PROCESSES or not isinstance(r, dict):
                continue
            rules_clean[clean_gid] = {
                "enabled": bool(r.get("enabled", True)),
                "crosshair_id": str(r.get("crosshair_id") or "").strip()[:64],
                "auto_overlay": bool(r.get("auto_overlay", False)),
                "preset_id": str(r.get("preset_id") or "").strip()[:64],
            }

    return {
        "enabled": bool(raw.get("enabled", False)),
        "poll_interval_sec": interval,
        "auto_stop_overlay_on_exit": bool(raw.get("auto_stop_overlay_on_exit", True)),
        "rules": rules_clean,
    }


_TH32CS_SNAPPROCESS = 0x00000002
_MAX_PATH = 260
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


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


_KERNEL32_WATCHER: Any = None
_USER32_WATCHER: Any = None
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM) if sys.platform == "win32" else None

_NON_GAME_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "chrome_widgetwin_1",
        "chrome_widgetwin_0",
        "mozillawindowclass",
        "cabinetwclass",
        "explorewclass",
        "consolewindowclass",
        "cascadia_hosting_window_class",
        "notepad",
        "progman",
        "shell_traywnd",
        "workerw",
        "applicationmanager_desktopshellwindow",
    }
)


def _get_kernel32_watcher() -> Any:
    global _KERNEL32_WATCHER
    if _KERNEL32_WATCHER is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wintypes.BOOL
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32NextW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        _KERNEL32_WATCHER = k32
    return _KERNEL32_WATCHER


def _get_user32_watcher() -> Any:
    global _USER32_WATCHER
    if _USER32_WATCHER is None:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
        u32.EnumWindows.restype = wintypes.BOOL
        u32.IsWindowVisible.argtypes = [wintypes.HWND]
        u32.IsWindowVisible.restype = wintypes.BOOL
        u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u32.GetWindowTextLengthW.restype = ctypes.c_int
        u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetWindowTextW.restype = ctypes.c_int
        u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetClassNameW.restype = ctypes.c_int
        _USER32_WATCHER = u32
    return _USER32_WATCHER


def list_running_process_names() -> set[str]:
    """Enumerate running Windows process executable names (lowercase) using Toolhelp32."""
    if sys.platform != "win32":  # pragma: no cover
        return set()

    kernel32 = _get_kernel32_watcher()
    snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        return set()

    names: set[str] = set()
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                exe = str(entry.szExeFile or "").strip().lower()
                if exe:
                    names.add(exe)
                if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return names


def list_running_window_signatures() -> list[tuple[str, str]]:
    """Enumerate visible top-level window `(class_name, title)` pairs via Win32 EnumWindows.

    Works reliably even under Low Integrity tokens or kernel anti-cheats (BattlEye / Vanguard / EAC)
    where Toolhelp32 may hide game processes.
    """
    if sys.platform != "win32" or _WNDENUMPROC is None:  # pragma: no cover
        return []

    user32 = _get_user32_watcher()
    windows: list[tuple[str, str]] = []
    cls_buf = ctypes.create_unicode_buffer(256)

    def _cb(hwnd: Any, _lparam: Any) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = int(user32.GetWindowTextLengthW(hwnd) or 0)
        if length <= 0:
            return True
        title_buf = ctypes.create_unicode_buffer(min(length, 512) + 1)
        user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
        title = title_buf.value.strip()
        if not title:
            return True
        user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        cls_name = cls_buf.value.strip()
        windows.append((cls_name, title))
        return True

    try:
        user32.EnumWindows(_WNDENUMPROC(_cb), 0)
    except Exception:
        return []
    return windows


def match_window_to_game(class_name: str, title: str) -> str | None:
    """Strictly match a visible Win32 `(class_name, title)` to a supported game ID."""
    cls = str(class_name or "").strip().lower()
    ttl = str(title or "").strip().lower()
    if not ttl:
        return None
    if cls in _NON_GAME_WINDOW_CLASSES or cls.startswith("qt") or cls.startswith("windowsforms10."):
        return None

    if cls in ("unrealwindow", "tslgame") and (ttl.startswith("pubg") or ttl == "tslgame"):
        return "pubg"
    if cls in ("sdl_app", "valve001") and ttl.startswith("counter-strike 2"):
        return "cs2"
    if cls == "unrealwindow" and ttl == "valorant":
        return "valorant"
    if cls == "respawn001" and ttl.startswith("apex legends"):
        return "apex"
    if cls == "unrealwindow" and ttl.startswith("fortnite"):
        return "fortnite"
    if cls == "tankwindowclass" and ttl.startswith("overwatch"):
        return "overwatch2"
    if cls in ("r6game", "scimitar_engine_window") or (
        cls != "applicationframewindow"
        and (ttl.startswith("tom clancy's rainbow six") or ttl.startswith("rainbow six"))
    ):
        return "r6s"
    if cls == "unitywndclass" and ttl == "rust":
        return "rust"
    if cls == "unitywndclass" and (ttl == "escapefromtarkov" or ttl.startswith("escape from tarkov")):
        return "tarkov"
    if cls != "applicationframewindow" and ttl.startswith("call of duty"):
        return "warzone"
    if cls == "unrealwindow" and (ttl.startswith("the finals") or ttl == "discovery"):
        return "the_finals"
    if cls == "unrealwindow" and ttl.startswith("marvel rivals"):
        return "marvel_rivals"
    if cls == "sdl_app" and ttl == "deadlock":
        return "deadlock"
    if cls == "unrealwindow" and (ttl.startswith("deadbydaylight") or ttl.startswith("dead by daylight")):
        return "dbd"
    if cls in ("glfw30", "lwjgl", "applicationframewindow") and ttl.startswith("minecraft"):
        return "minecraft"
    if cls in ("sdl_app", "valve001") and ttl.startswith("team fortress 2"):
        return "tf2"
    if cls == "unitywndclass" and (ttl.startswith("aimlabs") or ttl.startswith("aim lab")):
        return "aimlabs"
    if cls == "unrealwindow" and (ttl.startswith("fpsaimtrainer") or ttl.startswith("kovaak")):
        return "kovaaks"
    return None


def detect_running_games(
    *,
    process_lister: Callable[[], set[str]] | None = None,
    window_lister: Callable[[], list[tuple[str, str]]] | None = None,
) -> list[str]:
    """Detect supported running games using both process names and Win32 window signatures."""
    detected: list[str] = []

    proc_fn = process_lister or list_running_process_names
    try:
        procs = {str(p).lower() for p in proc_fn()}
    except Exception:
        procs = set()
    for exe in sorted(procs):
        gid = _EXE_TO_GAME.get(exe)
        if gid and gid not in detected:
            detected.append(gid)

    win_fn = window_lister if window_lister is not None else (
        (lambda: []) if process_lister is not None else list_running_window_signatures
    )
    try:
        windows = list(win_fn())
    except Exception:
        windows = []
    for cls_name, title in windows:
        gid = match_window_to_game(cls_name, title)
        if gid and gid not in detected:
            detected.append(gid)

    return detected


class GameWatcherService:
    """Monitors running games and executes per-game automation rules."""

    def __init__(
        self,
        *,
        initial_config: dict[str, Any] | None = None,
        on_game_entered: Callable[[str, dict[str, Any]], str | None] | None = None,
        on_game_exited: Callable[[str, bool], str | None] | None = None,
        process_lister: Callable[[], set[str]] | None = None,
        window_lister: Callable[[], list[tuple[str, str]]] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._scan_lock = threading.Lock()
        self._config = sanitize_watcher_config(initial_config)
        self._on_game_entered = on_game_entered
        self._on_game_exited = on_game_exited
        self._process_lister = process_lister or list_running_process_names
        if window_lister is not None:
            self._window_lister: Callable[[], list[tuple[str, str]]] = window_lister
        elif process_lister is not None:
            self._window_lister = lambda: []
        else:
            self._window_lister = list_running_window_signatures

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._running_games: list[str] = []
        self._active_game: str | None = None
        self._overlay_started_by_watcher = False
        self._last_event: dict[str, Any] | None = None
        self._last_scan_at: str = ""
        self._last_scan_mono: float = 0.0

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._thread = threading.Thread(
                target=self._poll_loop,
                daemon=True,
                name="gameedit-game-watcher",
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def update_config(self, config: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._config = sanitize_watcher_config(config)
            res = dict(self._config)
        self._wake_event.set()
        return res

    def _record_event(self, kind: str, game_id: str, message: str) -> None:
        self._last_event = {
            "kind": kind,
            "game_id": game_id,
            "message": message,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    def scan_once(self, *, trigger_actions: bool | None = None) -> dict[str, Any]:
        with self._scan_lock:
            return self._scan_once_locked(trigger_actions=trigger_actions)

    def _scan_once_locked(self, *, trigger_actions: bool | None = None) -> dict[str, Any]:
        # Respect tests that swap `_process_lister` directly without wanting real Win32 windows
        win_fn = self._window_lister
        if (
            self._process_lister is not list_running_process_names
            and self._window_lister is list_running_window_signatures
        ):
            win_fn = lambda: []
        detected = detect_running_games(
            process_lister=self._process_lister,
            window_lister=win_fn,
        )

        with self._lock:
            cfg = dict(self._config)
            prev_active = self._active_game
            next_active = detected[0] if detected else None
            self._running_games = detected
            self._active_game = next_active
            self._last_scan_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._last_scan_mono = time.monotonic()
            should_act = cfg["enabled"] if trigger_actions is None else bool(trigger_actions)

        if should_act:
            next_rule = cfg["rules"].get(next_active) if next_active else None
            next_has_auto_overlay = bool(next_rule and next_rule.get("enabled", True) and next_rule.get("auto_overlay"))

            if prev_active and prev_active not in detected:
                with self._lock:
                    should_stop_ov = (
                        bool(cfg.get("auto_stop_overlay_on_exit", True))
                        and self._overlay_started_by_watcher
                        and not next_has_auto_overlay
                    )
                    if should_stop_ov or not next_has_auto_overlay:
                        self._overlay_started_by_watcher = False
                msg = None
                if self._on_game_exited:
                    msg = self._on_game_exited(prev_active, should_stop_ov)
                with self._lock:
                    self._record_event(
                        "exited",
                        prev_active,
                        msg or f"Игра {prev_active} закрыта",
                    )

            if next_active and next_active != prev_active:
                if next_rule and next_rule.get("enabled", True):
                    msg = None
                    if self._on_game_entered:
                        msg = self._on_game_entered(next_active, next_rule)
                    with self._lock:
                        if next_rule.get("auto_overlay"):
                            self._overlay_started_by_watcher = True
                        self._record_event(
                            "entered",
                            next_active,
                            msg or f"Обнаружен запуск {next_active}",
                        )

        return self.get_status()

    def get_status_fresh(self, *, max_age_sec: float = 1.5) -> dict[str, Any]:
        """Return cached watcher status if a scan ran recently, else run a passive scan."""
        with self._lock:
            age = time.monotonic() - self._last_scan_mono if self._last_scan_mono > 0.0 else float("inf")
        if age < max_age_sec:
            return self.get_status()
        return self.scan_once(trigger_actions=False)

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                enabled = bool(self._config.get("enabled", False))
                interval = float(self._config.get("poll_interval_sec", 3.0))
            if not enabled:
                self._wake_event.clear()
                if self._stop_event.is_set():
                    break
                # Zero wakeups while Game Watcher is disabled
                self._wake_event.wait()
                continue
            try:
                self.scan_once(trigger_actions=True)
            except Exception:
                pass
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            self._wake_event.wait(timeout=interval)

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "config": {
                    **self._config,
                    "rules": {k: dict(v) for k, v in self._config.get("rules", {}).items()},
                },
                "running_games": list(self._running_games),
                "running_game_names": [WATCHED_GAME_LABELS.get(g, g) for g in self._running_games],
                "active_game": self._active_game,
                "last_event": dict(self._last_event) if self._last_event else None,
                "last_scan_at": self._last_scan_at,
                "supported_games": sorted(WATCHED_GAME_PROCESSES.keys()),
                "process_map": {k: list(v) for k, v in WATCHED_GAME_PROCESSES.items()},
            }
