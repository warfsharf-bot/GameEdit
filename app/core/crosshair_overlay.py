"""Native Windows click-through, always-on-top screen crosshair overlay.

Uses pure Win32 Layered Window APIs via ctypes (zero external dependencies,
PyInstaller-safe, click-through via WS_EX_TRANSPARENT, never steals game focus).

Stability design:
- Uses a single immortal module-level WNDPROC callback registered once per process,
  preventing any ctypes/libffi trampoline use-after-free across start/stop cycles.
- Wraps all Win32 callbacks in exception guards so Python exceptions can never trigger
  STATUS_FATAL_USER_CALLBACK_EXCEPTION (0xC000041D).
- Creates the window hidden and applies layered attributes before showing it.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import sys
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

# Win32 constants
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

WM_DESTROY = 0x0002
WM_PAINT = 0x000F
WM_CLOSE = 0x0010
WM_ERASEBKGND = 0x0014
WM_DISPLAYCHANGE = 0x007E
WM_TIMER = 0x0113
WM_APP_UPDATE = 0x8001
WM_APP_FG_CHANGED = 0x8002

EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002

HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

MONITORINFOF_PRIMARY = 0x00000001
OVERLAY_WINDOW_SIZE = 300
# Distinct magenta-black chroma key so pure black (0,0,0) outlines remain opaque!
COLORKEY_REF = 0x00010001  # RGB(1, 0, 1)
PS_SOLID = 0
NULL_BRUSH = 5
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4


def _rgb_to_colorref(r: int, g: int, b: int) -> int:
    r = max(0, min(255, int(r)))
    g = max(0, min(255, int(g)))
    b = max(0, min(255, int(b)))
    ref = (b << 16) | (g << 8) | r
    if ref == COLORKEY_REF:
        ref = 0x00020002
    return ref


@dataclass
class OverlayConfig:
    length: float = 4.0
    thickness: float = 1.0
    gap: float = -2.0
    outline: bool = True
    outline_thickness: float = 1.0
    outline_r: int = 0
    outline_g: int = 0
    outline_b: int = 0
    dot: bool = False
    dot_size: float = 0.0
    t_style: bool = False
    rotation: float = 0.0
    ring: bool = False
    ring_radius: float = 10.0
    ring_thickness: float = 1.0
    alpha: int = 255
    r: int = 34
    g: int = 255
    b: int = 85
    scale: float = 1.0
    offset_x: int = 0
    offset_y: int = 0
    monitor_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_payload(cls, data: dict[str, Any], base: OverlayConfig | None = None) -> OverlayConfig:
        ref = base or cls()
        return cls(
            length=max(0.0, min(20.0, float(data.get("length", ref.length)))),
            thickness=max(0.5, min(6.0, float(data.get("thickness", ref.thickness)))),
            gap=max(-6.0, min(15.0, float(data.get("gap", ref.gap)))),
            outline=bool(data.get("outline", ref.outline)),
            outline_thickness=max(0.5, min(4.0, float(data.get("outline_thickness", ref.outline_thickness)))),
            outline_r=max(0, min(255, int(data.get("outline_r", ref.outline_r)))),
            outline_g=max(0, min(255, int(data.get("outline_g", ref.outline_g)))),
            outline_b=max(0, min(255, int(data.get("outline_b", ref.outline_b)))),
            dot=bool(data.get("dot", ref.dot)),
            dot_size=max(0.0, min(6.0, float(data.get("dot_size", ref.dot_size)))),
            t_style=bool(data.get("t_style", ref.t_style)),
            rotation=max(0.0, min(90.0, float(data.get("rotation", ref.rotation)))),
            ring=bool(data.get("ring", ref.ring)),
            ring_radius=max(3.0, min(36.0, float(data.get("ring_radius", ref.ring_radius)))),
            ring_thickness=max(0.5, min(4.0, float(data.get("ring_thickness", ref.ring_thickness)))),
            alpha=max(20, min(255, int(data.get("alpha", ref.alpha)))),
            r=max(0, min(255, int(data.get("r", ref.r)))),
            g=max(0, min(255, int(data.get("g", ref.g)))),
            b=max(0, min(255, int(data.get("b", ref.b)))),
            scale=max(0.5, min(3.0, float(data.get("scale", ref.scale)))),
            offset_x=max(-200, min(200, int(data.get("offset_x", ref.offset_x)))),
            offset_y=max(-200, min(200, int(data.get("offset_y", ref.offset_y)))),
            monitor_index=max(0, int(data.get("monitor_index", ref.monitor_index))),
        )


_INSTANCES_LOCK = threading.Lock()
_INSTANCES_BY_HWND: dict[int, CrosshairOverlayManager] = {}
_CLASS_REGISTERED = False
_OVERLAY_CLASS_NAME = "GameEditCrosshairOverlayWndV2"

if sys.platform == "win32":
    WNDPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    WINEVENTPROC = ctypes.WINFUNCTYPE(
        None,
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.HWND,
        wintypes.LONG,
        wintypes.LONG,
        wintypes.DWORD,
        wintypes.DWORD,
    )
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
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

    class PAINTSTRUCT(ctypes.Structure):
        _fields_ = [
            ("hdc", wintypes.HDC),
            ("fErase", wintypes.BOOL),
            ("rcPaint", wintypes.RECT),
            ("fRestore", wintypes.BOOL),
            ("fIncUpdate", wintypes.BOOL),
            ("rgbReserved", ctypes.c_byte * 32),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    _user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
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

    _user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
    _user32.SetLayeredWindowAttributes.restype = wintypes.BOOL

    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    _user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
    _user32.BeginPaint.restype = wintypes.HDC
    _user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
    _user32.EndPaint.restype = wintypes.BOOL

    _user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
    _user32.FillRect.restype = ctypes.c_int

    _user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT), wintypes.BOOL]
    _user32.InvalidateRect.restype = wintypes.BOOL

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
        wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    ]
    _user32.SetWinEventHook.restype = wintypes.HANDLE
    _user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    _user32.UnhookWinEvent.restype = wintypes.BOOL

    _user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), MONITORENUMPROC, wintypes.LPARAM]
    _user32.EnumDisplayMonitors.restype = wintypes.BOOL
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL

    _gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
    _gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
    _gdi32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
    _gdi32.CreatePen.restype = wintypes.HPEN
    _gdi32.GetStockObject.argtypes = [ctypes.c_int]
    _gdi32.GetStockObject.restype = wintypes.HGDIOBJ
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.Polygon.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.c_int]
    _gdi32.Polygon.restype = wintypes.BOOL
    _gdi32.Ellipse.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    _gdi32.Ellipse.restype = wintypes.BOOL
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL

    def _global_wnd_proc_impl(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        """Process-wide immortal WndProc dispatching safely to registered overlay instances."""
        try:
            hwnd_key = int(hwnd or 0)
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_PAINT:
                with _INSTANCES_LOCK:
                    mgr = _INSTANCES_BY_HWND.get(hwnd_key)
                if mgr is not None:
                    mgr._paint(hwnd_key)
                    return 0
            elif msg in (WM_APP_UPDATE, WM_DISPLAYCHANGE):
                with _INSTANCES_LOCK:
                    mgr = _INSTANCES_BY_HWND.get(hwnd_key)
                if mgr is not None:
                    if msg == WM_DISPLAYCHANGE:
                        list_monitors(force_refresh=True)
                    mgr._apply_window_attributes(hwnd_key)
                    return 0
            elif msg == WM_APP_FG_CHANGED:
                with _INSTANCES_LOCK:
                    mgr = _INSTANCES_BY_HWND.get(hwnd_key)
                if mgr is not None and not mgr._runtime_hidden:
                    _user32.SetWindowPos(
                        hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
                    )
                    _user32.SetTimer(hwnd, 2, 220, None)
                return 0
            elif msg == WM_TIMER:
                with _INSTANCES_LOCK:
                    mgr = _INSTANCES_BY_HWND.get(hwnd_key)
                if wparam == 2:
                    _user32.KillTimer(hwnd, 2)
                if mgr is None or not mgr._runtime_hidden:
                    _user32.SetWindowPos(
                        hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
                    )
                return 0
            elif msg == WM_CLOSE:
                _user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                _user32.KillTimer(hwnd, 1)
                _user32.KillTimer(hwnd, 2)
                with _INSTANCES_LOCK:
                    _INSTANCES_BY_HWND.pop(hwnd_key, None)
                _user32.PostQuitMessage(0)
                return 0
            return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception:
            try:
                return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
            except Exception:
                return 0

    def _global_fg_hook_impl(
        _hook: Any, _event: int, _fg_hwnd: int, _id_obj: int, _id_child: int, _tid: int, _ms: int
    ) -> None:
        try:
            with _INSTANCES_LOCK:
                hwnds = list(_INSTANCES_BY_HWND.keys())
            for h in hwnds:
                _user32.PostMessageW(h, WM_APP_FG_CHANGED, 0, 0)
        except Exception:
            pass

    # Keep WNDPROC & WinEvent callbacks alive forever at module scope so libffi trampolines are never freed
    _IMMORTAL_WNDPROC = WNDPROC(_global_wnd_proc_impl)
    _IMMORTAL_FG_HOOK = WINEVENTPROC(_global_fg_hook_impl)

    def _ensure_window_class_registered(hinstance: Any) -> None:
        global _CLASS_REGISTERED
        with _INSTANCES_LOCK:
            if _CLASS_REGISTERED:
                return
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = _IMMORTAL_WNDPROC
            wc.hInstance = hinstance
            wc.lpszClassName = _OVERLAY_CLASS_NAME
            atom = _user32.RegisterClassExW(ctypes.byref(wc))
            # ERROR_CLASS_ALREADY_EXISTS = 1410 is fine
            if atom or ctypes.get_last_error() == 1410:
                _CLASS_REGISTERED = True


_MONITORS_CACHE_LOCK = threading.Lock()
_MONITORS_CACHE_TS = 0.0
_MONITORS_CACHE: list[dict[str, Any]] | None = None
_MONITORS_CACHE_TTL_S = 5.0


def list_monitors(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    """Enumerate connected Windows monitors with exact bounds and primary flag (TTL-cached)."""
    global _MONITORS_CACHE_TS, _MONITORS_CACHE
    if sys.platform != "win32":
        return [{"index": 0, "left": 0, "top": 0, "width": 1920, "height": 1080, "primary": True, "label": "Монитор 1 (1920×1080)"}]

    now = time.monotonic()
    if not force_refresh:
        with _MONITORS_CACHE_LOCK:
            if _MONITORS_CACHE is not None and (now - _MONITORS_CACHE_TS) < _MONITORS_CACHE_TTL_S:
                return [dict(m) for m in _MONITORS_CACHE]

    found: list[dict[str, Any]] = []

    def _cb(hmon: Any, _hdc: Any, _rect: Any, _lparam: Any) -> bool:
        try:
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if _user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                w = r.right - r.left
                h = r.bottom - r.top
                primary = bool(info.dwFlags & MONITORINFOF_PRIMARY)
                found.append(
                    {
                        "left": r.left,
                        "top": r.top,
                        "width": w,
                        "height": h,
                        "primary": primary,
                    }
                )
            return True
        except Exception:
            return False

    cb = MONITORENUMPROC(_cb)
    _user32.EnumDisplayMonitors(None, None, cb, 0)

    # Put primary monitor first for consistent indexing
    found.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    monitors: list[dict[str, Any]] = []
    for idx, m in enumerate(found):
        tag = " · Основной" if m["primary"] else ""
        monitors.append(
            {
                "index": idx,
                **m,
                "label": f"Монитор {idx + 1} ({m['width']}×{m['height']}{tag})",
            }
        )

    if not monitors:
        monitors.append(
            {
                "index": 0,
                "left": 0,
                "top": 0,
                "width": 1920,
                "height": 1080,
                "primary": True,
                "label": "Монитор 1 (1920×1080)",
            }
        )
    with _MONITORS_CACHE_LOCK:
        _MONITORS_CACHE = [dict(m) for m in monitors]
        _MONITORS_CACHE_TS = now
    return monitors


class CrosshairOverlayManager:
    """Manages a live click-through Win32 crosshair overlay window on a background thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._config = OverlayConfig()
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._ready_event = threading.Event()
        self._active = False
        self._version = 0
        # Dynamic runtime modifiers driven by global hotkeys (ADS / Fire / Reload)
        self._runtime_hidden = False
        self._runtime_alpha_scale = 1.0
        self._runtime_gap_delta = 0.0
        self._runtime_override_rgb: tuple[int, int, int] | None = None

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active": self._active,
                "version": self._version,
                "runtime_hidden": self._runtime_hidden,
                "config": self._config.to_dict(),
                "monitors": list_monitors(),
            }

    def set_runtime_effect(
        self,
        *,
        hidden: bool = False,
        alpha_scale: float = 1.0,
        gap_delta: float = 0.0,
        override_rgb: tuple[int, int, int] | None = None,
    ) -> None:
        """Apply temporary hotkey-driven visual modifiers without mutating saved base config."""
        alpha_scale = max(0.05, min(1.0, float(alpha_scale)))
        gap_delta = max(-6.0, min(12.0, float(gap_delta)))
        with self._lock:
            changed = (
                self._runtime_hidden != bool(hidden)
                or abs(self._runtime_alpha_scale - alpha_scale) > 1e-3
                or abs(self._runtime_gap_delta - gap_delta) > 1e-3
                or self._runtime_override_rgb != override_rgb
            )
            if not changed:
                return
            self._runtime_hidden = bool(hidden)
            self._runtime_alpha_scale = alpha_scale
            self._runtime_gap_delta = gap_delta
            self._runtime_override_rgb = override_rgb
            hwnd = self._hwnd if self._active else None
        if hwnd and sys.platform == "win32":
            _user32.PostMessageW(hwnd, WM_APP_UPDATE, 0, 0)

    def clear_runtime_effect(self) -> None:
        self.set_runtime_effect(hidden=False, alpha_scale=1.0, gap_delta=0.0, override_rgb=None)

    def toggle(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            is_active = self._active
        if is_active:
            return self.stop()
        return self.start(payload)

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if sys.platform != "win32":
            raise RuntimeError("Экранный оверлей доступен только в Windows.")

        with self._lock:
            if payload:
                self._config = OverlayConfig.from_payload(payload, self._config)
            self._version += 1
            if self._active and self._hwnd:
                hwnd = self._hwnd
                _user32.PostMessageW(hwnd, WM_APP_UPDATE, 0, 0)
                return {
                    "active": True,
                    "version": self._version,
                    "runtime_hidden": self._runtime_hidden,
                    "config": self._config.to_dict(),
                    "monitors": list_monitors(),
                }
            old_thread = self._thread

        if old_thread and old_thread.is_alive() and old_thread is not threading.current_thread():
            old_thread.join(timeout=1.5)

        with self._lock:
            self._ready_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="GameEditOverlay", daemon=True)
            self._thread.start()

        self._ready_event.wait(timeout=3.0)
        return self.get_state()

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._config = OverlayConfig.from_payload(payload, self._config)
            self._version += 1
            hwnd = self._hwnd if self._active else None
        if hwnd and sys.platform == "win32":
            _user32.PostMessageW(hwnd, WM_APP_UPDATE, 0, 0)
        return self.get_state()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            hwnd = self._hwnd
            thread = self._thread
            self._version += 1
            self._runtime_hidden = False
            self._runtime_alpha_scale = 1.0
            self._runtime_gap_delta = 0.0
            self._runtime_override_rgb = None
        if hwnd and sys.platform == "win32":
            _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            self._active = False
            self._hwnd = None
            self._thread = None
        return self.get_state()

    def _compute_window_origin(self, cfg: OverlayConfig) -> tuple[int, int]:
        monitors = list_monitors()
        mon = monitors[cfg.monitor_index] if cfg.monitor_index < len(monitors) else monitors[0]
        cx = mon["left"] + mon["width"] // 2 + cfg.offset_x
        cy = mon["top"] + mon["height"] // 2 + cfg.offset_y
        return (cx - OVERLAY_WINDOW_SIZE // 2, cy - OVERLAY_WINDOW_SIZE // 2)

    def _paint(self, hwnd: int) -> None:
        with self._lock:
            cfg = OverlayConfig(**self._config.to_dict())
            gap_delta = self._runtime_gap_delta
            override_rgb = self._runtime_override_rgb

        ps = PAINTSTRUCT()
        hdc = _user32.BeginPaint(hwnd, ctypes.byref(ps))
        if not hdc:
            return

        fg_r, fg_g, fg_b = override_rgb if override_rgb is not None else (cfg.r, cfg.g, cfg.b)
        fg_col = _rgb_to_colorref(fg_r, fg_g, fg_b)
        ol_col = _rgb_to_colorref(cfg.outline_r, cfg.outline_g, cfg.outline_b)

        bg_brush = _gdi32.CreateSolidBrush(COLORKEY_REF)
        fg_brush = _gdi32.CreateSolidBrush(fg_col)
        outline_brush = _gdi32.CreateSolidBrush(ol_col)
        extra_objs: list[Any] = []

        try:
            full_rect = wintypes.RECT(0, 0, OVERLAY_WINDOW_SIZE, OVERLAY_WINDOW_SIZE)
            _user32.FillRect(hdc, ctypes.byref(full_rect), bg_brush)

            cx = OVERLAY_WINDOW_SIZE // 2
            cy = OVERLAY_WINDOW_SIZE // 2

            # Match CS2 / Crosshair Lab proportions scaled cleanly for native monitor pixels
            s = cfg.scale
            length = max(0, round(cfg.length * 2.5 * s))
            thick = max(1, round(cfg.thickness * 2.0 * s))
            gap = max(0, round((cfg.gap + gap_delta + 4.0) * 1.6 * s))
            ol = max(1, round(cfg.outline_thickness * s)) if cfg.outline else 0
            dot_px = max(1, round((cfg.dot_size if cfg.dot_size > 0 else cfg.thickness) * 2.0 * s))
            rot_deg = cfg.rotation % 90.0

            half_t = thick // 2
            half_d = dot_px // 2

            # Optional tactical outer ring
            if cfg.ring:
                r_px = max(3, round(cfg.ring_radius * 2.0 * s))
                r_thick = max(1, round(cfg.ring_thickness * 1.8 * s))
                null_br = _gdi32.GetStockObject(NULL_BRUSH)
                old_br = _gdi32.SelectObject(hdc, null_br)
                if ol > 0:
                    ring_ol_pen = _gdi32.CreatePen(PS_SOLID, r_thick + ol * 2, ol_col)
                    extra_objs.append(ring_ol_pen)
                    old_p = _gdi32.SelectObject(hdc, ring_ol_pen)
                    _gdi32.Ellipse(hdc, cx - r_px, cy - r_px, cx + r_px, cy + r_px)
                    _gdi32.SelectObject(hdc, old_p)
                ring_pen = _gdi32.CreatePen(PS_SOLID, r_thick, fg_col)
                extra_objs.append(ring_pen)
                old_p = _gdi32.SelectObject(hdc, ring_pen)
                _gdi32.Ellipse(hdc, cx - r_px, cy - r_px, cx + r_px, cy + r_px)
                _gdi32.SelectObject(hdc, old_p)
                _gdi32.SelectObject(hdc, old_br)

            if abs(rot_deg) < 0.1:
                def draw_bar(x1: int, y1: int, x2: int, y2: int) -> None:
                    if x2 <= x1 or y2 <= y1:
                        return
                    if ol > 0:
                        r_ol = wintypes.RECT(x1 - ol, y1 - ol, x2 + ol, y2 + ol)
                        _user32.FillRect(hdc, ctypes.byref(r_ol), outline_brush)
                    r_fg = wintypes.RECT(x1, y1, x2, y2)
                    _user32.FillRect(hdc, ctypes.byref(r_fg), fg_brush)

                if length > 0:
                    draw_bar(cx - gap - length, cy - half_t, cx - gap, cy - half_t + thick)
                    draw_bar(cx + gap + (thick % 2), cy - half_t, cx + gap + (thick % 2) + length, cy - half_t + thick)
                    draw_bar(cx - half_t, cy + gap + (thick % 2), cx - half_t + thick, cy + gap + (thick % 2) + length)
                    if not cfg.t_style:
                        draw_bar(cx - half_t, cy - gap - length, cx - half_t + thick, cy - gap)
            else:
                rad = math.radians(rot_deg)
                cos_a = math.cos(rad)
                sin_a = math.sin(rad)
                fg_pen_null = _gdi32.CreatePen(PS_SOLID, 0, fg_col)
                ol_pen_null = _gdi32.CreatePen(PS_SOLID, 0, ol_col)
                extra_objs.extend((fg_pen_null, ol_pen_null))

                def draw_rot_rect(rx1: float, ry1: float, rx2: float, ry2: float, brush: Any, pen: Any) -> None:
                    corners = ((rx1, ry1), (rx2, ry1), (rx2, ry2), (rx1, ry2))
                    pts = (wintypes.POINT * 4)()
                    for i, (px, py) in enumerate(corners):
                        pts[i].x = round(cx + px * cos_a - py * sin_a)
                        pts[i].y = round(cy + px * sin_a + py * cos_a)
                    old_b = _gdi32.SelectObject(hdc, brush)
                    old_p = _gdi32.SelectObject(hdc, pen)
                    _gdi32.Polygon(hdc, pts, 4)
                    _gdi32.SelectObject(hdc, old_b)
                    _gdi32.SelectObject(hdc, old_p)

                def draw_arm(rx1: float, ry1: float, rx2: float, ry2: float) -> None:
                    if ol > 0:
                        draw_rot_rect(rx1 - ol, ry1 - ol, rx2 + ol, ry2 + ol, outline_brush, ol_pen_null)
                    draw_rot_rect(rx1, ry1, rx2, ry2, fg_brush, fg_pen_null)

                if length > 0:
                    ht = thick / 2.0
                    draw_arm(-gap - length, -ht, -gap, ht)
                    draw_arm(gap, -ht, gap + length, ht)
                    draw_arm(-ht, gap, ht, gap + length)
                    if not cfg.t_style:
                        draw_arm(-ht, -gap - length, ht, -gap)

            if cfg.dot:
                x1, y1 = cx - half_d, cy - half_d
                x2, y2 = x1 + dot_px, y1 + dot_px
                if ol > 0:
                    r_ol = wintypes.RECT(x1 - ol, y1 - ol, x2 + ol, y2 + ol)
                    _user32.FillRect(hdc, ctypes.byref(r_ol), outline_brush)
                r_fg = wintypes.RECT(x1, y1, x2, y2)
                _user32.FillRect(hdc, ctypes.byref(r_fg), fg_brush)
        finally:
            for obj in extra_objs:
                if obj:
                    _gdi32.DeleteObject(obj)
            for obj in (bg_brush, fg_brush, outline_brush):
                if obj:
                    _gdi32.DeleteObject(obj)
            _user32.EndPaint(hwnd, ctypes.byref(ps))

    def _apply_window_attributes(self, hwnd: int) -> None:
        with self._lock:
            cfg = OverlayConfig(**self._config.to_dict())
            hidden = self._runtime_hidden
            alpha_scale = self._runtime_alpha_scale
        if hidden:
            _user32.ShowWindow(hwnd, SW_HIDE)
            return
        eff_alpha = max(15, min(255, round(cfg.alpha * alpha_scale)))
        x, y = self._compute_window_origin(cfg)
        _user32.SetLayeredWindowAttributes(hwnd, COLORKEY_REF, eff_alpha, LWA_COLORKEY | LWA_ALPHA)
        _user32.SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            x,
            y,
            OVERLAY_WINDOW_SIZE,
            OVERLAY_WINDOW_SIZE,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        _user32.InvalidateRect(hwnd, None, True)

    def _run_loop(self) -> None:
        hwnd: int | None = None
        fg_hook: Any = None
        try:
            hinstance = _kernel32.GetModuleHandleW(None)
            _ensure_window_class_registered(hinstance)

            with self._lock:
                cfg = OverlayConfig(**self._config.to_dict())
            x, y = self._compute_window_origin(cfg)

            ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            # Create hidden first; show only after hwnd is registered and layered attributes are applied
            raw_hwnd = _user32.CreateWindowExW(
                ex_style,
                _OVERLAY_CLASS_NAME,
                "GameEdit Crosshair Overlay",
                WS_POPUP,
                x,
                y,
                OVERLAY_WINDOW_SIZE,
                OVERLAY_WINDOW_SIZE,
                None,
                None,
                hinstance,
                None,
            )

            if not raw_hwnd:
                self._ready_event.set()
                return

            hwnd = int(raw_hwnd)
            with _INSTANCES_LOCK:
                _INSTANCES_BY_HWND[hwnd] = self
            with self._lock:
                self._hwnd = hwnd
                self._active = True

            fg_hook = _user32.SetWinEventHook(
                EVENT_SYSTEM_FOREGROUND,
                EVENT_SYSTEM_FOREGROUND,
                None,
                _IMMORTAL_FG_HOOK,
                0,
                0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )

            self._apply_window_attributes(hwnd)
            _user32.SetTimer(hwnd, 1, 600, None)
            self._ready_event.set()

            msg = wintypes.MSG()
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if fg_hook:
                try:
                    _user32.UnhookWinEvent(fg_hook)
                except Exception:
                    pass
            if hwnd is not None:
                with _INSTANCES_LOCK:
                    _INSTANCES_BY_HWND.pop(hwnd, None)
            with self._lock:
                self._active = False
                self._hwnd = None
            self._ready_event.set()
