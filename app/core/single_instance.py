"""Windows single-instance guard with zero-CPU window activation wakeup.

Ensures clicking the GameEdit desktop/Start Menu shortcut while the application
is already running restores and focuses the existing window (including from the
system tray) instead of launching a second instance.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes
from typing import Callable

DEFAULT_MUTEX_NAME = r"Local\GameEdit_SingleInstance_Mutex_v1"
DEFAULT_EVENT_NAME = r"Local\GameEdit_ActivateWindow_Event_v1"

ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0x00000000
INFINITE = 0xFFFFFFFF
ASFW_ANY = 0xFFFFFFFF
SW_SHOW = 5
SW_RESTORE = 9


def _setup_win32():
    if sys.platform != "win32":
        return None, None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE

    kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE

    kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenEventW.restype = wintypes.HANDLE

    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL

    kernel32.WaitForMultipleObjects.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    kernel32.WaitForMultipleObjects.restype = wintypes.DWORD

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    kernel32.GetCurrentProcessId.argtypes = []
    kernel32.GetCurrentProcessId.restype = wintypes.DWORD

    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL

    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int

    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int

    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL

    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL

    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL

    return kernel32, user32


def _focus_hwnd(user32, hwnd: int) -> None:
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def focus_window_by_title(title_prefix: str = "GameEdit", *, only_pid: int | None = None) -> bool:
    """Restore and bring to foreground a top-level Win32 window matching title_prefix."""
    if sys.platform != "win32":
        return False
    _kernel32, user32 = _setup_win32()
    if user32 is None:
        return False

    found: list[int] = []
    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if only_pid is not None:
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) != only_pid:
                return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value or ""
        if title.startswith(title_prefix):
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows.argtypes = [enum_proc_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    try:
        user32.EnumWindows(enum_proc_type(_cb), 0)
    except Exception:
        return False

    if not found:
        return False
    _focus_hwnd(user32, found[0])
    return True


def focus_current_process_window(title_prefix: str = "GameEdit") -> bool:
    """Restore and focus the main window owned by the current process."""
    if sys.platform != "win32":
        return False
    kernel32, _user32 = _setup_win32()
    if kernel32 is None:
        return False
    return focus_window_by_title(title_prefix, only_pid=int(kernel32.GetCurrentProcessId()))


class SingleInstanceGuard:
    """Named-mutex single-instance lock with event-based activation of the existing window."""

    def __init__(
        self,
        mutex_name: str = DEFAULT_MUTEX_NAME,
        event_name: str = DEFAULT_EVENT_NAME,
    ) -> None:
        self._mutex_name = mutex_name
        self._event_name = event_name
        self._mutex_handle: int | None = None
        self._wake_event: int | None = None
        self._stop_event: int | None = None
        self._thread: threading.Thread | None = None
        self._kernel32, self._user32 = _setup_win32()

    @property
    def is_primary(self) -> bool:
        return self._mutex_handle is not None or sys.platform != "win32"

    def acquire(self) -> bool:
        """Acquire the single-instance lock. Returns False if another instance is already running."""
        if sys.platform != "win32" or self._kernel32 is None:
            return True
        if self._mutex_handle is not None:
            return True

        ctypes.set_last_error(0)
        handle = self._kernel32.CreateMutexW(None, False, self._mutex_name)
        err = ctypes.get_last_error()

        if not handle:
            return err != ERROR_ACCESS_DENIED

        if err == ERROR_ALREADY_EXISTS:
            self._kernel32.CloseHandle(handle)
            return False

        self._mutex_handle = int(handle)
        wake = self._kernel32.CreateEventW(None, False, False, self._event_name)
        self._wake_event = int(wake) if wake else None
        stop = self._kernel32.CreateEventW(None, True, False, None)
        self._stop_event = int(stop) if stop else None
        return True

    def signal_existing_instance(self, title_prefix: str = "GameEdit") -> bool:
        """Ask the already-running instance to show & focus its window."""
        if sys.platform != "win32" or self._kernel32 is None or self._user32 is None:
            return False

        try:
            self._user32.AllowSetForegroundWindow(ASFW_ANY)
        except Exception:
            pass

        signaled = False
        h_event = self._kernel32.OpenEventW(EVENT_MODIFY_STATE, False, self._event_name)
        if h_event:
            try:
                signaled = bool(self._kernel32.SetEvent(h_event))
            finally:
                self._kernel32.CloseHandle(h_event)

        if not signaled:
            signaled = focus_window_by_title(title_prefix)
        return signaled

    def start_activation_listener(self, on_activate: Callable[[], None]) -> None:
        """Wait (0% CPU) for secondary launches to signal activation and invoke on_activate."""
        if (
            sys.platform != "win32"
            or self._kernel32 is None
            or not self._wake_event
            or not self._stop_event
            or self._thread is not None
        ):
            return

        handles_arr = (wintypes.HANDLE * 2)(self._wake_event, self._stop_event)

        def _loop() -> None:
            while True:
                res = self._kernel32.WaitForMultipleObjects(2, handles_arr, False, INFINITE)
                if res == WAIT_OBJECT_0:
                    try:
                        on_activate()
                    except Exception:
                        pass
                else:
                    break

        self._thread = threading.Thread(target=_loop, name="GameEditSingleInstance", daemon=True)
        self._thread.start()

    def release(self) -> None:
        """Stop the activation listener and release all Win32 handles."""
        if sys.platform != "win32" or self._kernel32 is None:
            return

        if self._stop_event:
            try:
                self._kernel32.SetEvent(self._stop_event)
            except Exception:
                pass

        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

        for attr in ("_wake_event", "_stop_event", "_mutex_handle"):
            h = getattr(self, attr, None)
            if h:
                try:
                    self._kernel32.CloseHandle(h)
                except Exception:
                    pass
                setattr(self, attr, None)
