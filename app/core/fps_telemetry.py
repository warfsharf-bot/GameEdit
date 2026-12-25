"""Real-time anti-cheat-safe FPS, Frametime, and Hardware Telemetry Engine for Windows.

Zero DLL injection, zero Ring-0 drivers, zero external dependencies, 100% MIT Open Source.

Frame pacing sources (in priority order):
1. Windows Kernel ETW (`Microsoft-Windows-DXGI`, `Microsoft-Windows-D3D9`, `Microsoft-Windows-DxgKrnl`)
   — kernel Present tracing across DX9, DX10, DX11, DX12, Vulkan, and OpenGL without injecting into any game.
2. DWM Composition Timing (`dwmapi.DwmGetCompositionTimingInfo`) — automatic zero-admin fallback.

Hardware sensor sources (zero subprocesses, <0.1% CPU):
- CPU utilization & per-core peak: `kernel32.GetSystemTimes` + `ntdll.NtQuerySystemInformation`
- CPU dynamic frequency (MHz/GHz): PDH Processor Frequency / Performance + `powrprof.CallNtPowerInformation`
- RAM & Pagefile/Commit usage: `kernel32.GlobalMemoryStatusEx`
- Universal GPU 3D load, Dedicated VRAM, Disk activity: single batched Windows PDH query (`pdh.dll`)
- NVIDIA GPU temp, clocks, load, VRAM, power, fan: `nvml.dll` (if present)
- AMD GPU temp, clocks, power, fan (% / RPM), voltage, VRAM total: `atiadlxx.dll` (if present)
"""

from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
import os
import re
import sys
import threading
import time
import uuid
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

from app.core.fps_benchmark import parse_fps_log

# ETW Provider GUIDs (official Windows graphics tracing providers)
DXGI_PROVIDER_GUID = "CA11C036-0102-4A2D-A6AD-F03CFED5D3C9"
D3D9_PROVIDER_GUID = "783ACA0A-790E-4D7F-8451-AA850511C6B9"
DXGKRNL_PROVIDER_GUID = "802EC45A-1E99-4B83-9920-87C98277BA9D"

_DXGI_DATA1 = 0xCA11C036
_D3D9_DATA1 = 0x783ACA0A
_DXGKRNL_DATA1 = 0x802EC45A

_DXGI_KEYWORD_PRESENT = 0x2
_DXGKRNL_KEYWORD_PRESENT = 0x08000000

_DXGI_PRESENT_EIDS = frozenset({42, 55})  # Present_Start, PresentMultiplaneOverlay_Start
_D3D9_PRESENT_EIDS = frozenset({1})       # Present_Start
_DXGKRNL_PRESENT_EIDS = frozenset({184})  # DxgKrnl Present
_ALL_PRESENT_EIDS = frozenset({1, 42, 55, 184})

_ETW_SESSION_NAME = "GameEditFpsTelemetry"
_IGNORED_PROCESS_NAMES = frozenset({
    "dwm.exe",
    "csrss.exe",
    "explorer.exe",
    "shellexperiencehost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "textinputhost.exe",
    "applicationframehost.exe",
    "lockapp.exe",
})

MAX_BENCHMARK_FRAMES = 600_000


def compute_fps_metrics(
    frametimes_ms: list[float],
    *,
    recent_window_ms: float = 1000.0,
) -> dict[str, Any]:
    """Compute real-time FPS, Avg FPS, 1% Low, 0.1% Low, and current frametime from frame deltas (ms).

    - `fps`: rolling recent-window FPS (default last 1.0s)
    - `avg_fps`: average FPS over the sample buffer
    - `p1_low_fps` / `p01_low_fps`: average FPS of the slowest 1% / 0.1% frames
    """
    clean = [ft for ft in frametimes_ms if 0.2 <= ft <= 2000.0]
    if not clean:
        return {
            "fps": 0.0,
            "avg_fps": 0.0,
            "p1_low_fps": 0.0,
            "p01_low_fps": 0.0,
            "min_fps": 0.0,
            "max_fps": 0.0,
            "frametime_ms": 0.0,
            "sample_count": 0,
        }

    # Instant/recent rolling window (last ~1s) for crisp live FPS readout
    acc_ms = 0.0
    recent_cnt = 0
    for ft in reversed(clean):
        acc_ms += ft
        recent_cnt += 1
        if acc_ms >= recent_window_ms and recent_cnt >= 3:
            break
    recent_avg_ms = acc_ms / max(1, recent_cnt)
    fps = 1000.0 / max(0.2, recent_avg_ms)

    total_ms = sum(clean)
    n = len(clean)
    avg_ms = total_ms / n
    avg_fps = 1000.0 / max(0.2, avg_ms)

    sorted_ft = sorted(clean)
    slow_1 = max(1, int(round(n * 0.01)))
    slow_01 = max(1, int(round(n * 0.001)))
    p1_ms = sum(sorted_ft[-slow_1:]) / slow_1
    p01_ms = sum(sorted_ft[-slow_01:]) / slow_01

    return {
        "fps": round(fps, 1),
        "avg_fps": round(avg_fps, 1),
        "p1_low_fps": round(1000.0 / max(0.2, p1_ms), 1),
        "p01_low_fps": round(1000.0 / max(0.2, p01_ms), 1),
        "min_fps": round(1000.0 / max(0.2, sorted_ft[-1]), 1),
        "max_fps": round(1000.0 / max(0.2, sorted_ft[0]), 1),
        "frametime_ms": round(clean[-1], 2),
        "sample_count": n,
    }


def export_presentmon_csv(frametimes_ms: list[float], app_name: str = "GameEditCapture") -> str:
    """Export captured frametime deltas to standard Intel PresentMon CSV format."""
    safe_app = str(app_name or "GameEditCapture").replace(",", "_").replace("\n", "").strip()[:64] or "GameEditCapture"
    lines = ["Application,MsBetweenPresents"]
    for ft in frametimes_ms:
        if 0.2 <= ft <= 2000.0:
            lines.append(f"{safe_app},{ft:.3f}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Win32 low-level bindings (ETW, DWM, Process lookup, CPU/RAM, PDH, NVML, ADL)
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    except OSError:
        _dwmapi = None
    try:
        _pdh = ctypes.WinDLL("pdh", use_last_error=True)
    except OSError:
        _pdh = None
    try:
        _powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
    except OSError:
        _powrprof = None
    try:
        _ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    except OSError:
        _ntdll = None
    try:
        _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    except OSError:
        _shell32 = None

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, s: str) -> _GUID:
            return cls.from_buffer_copy(uuid.UUID(s).bytes_le)

        def to_bytes(self) -> bytes:
            return bytes(self)

    _DXGI_GUID_STRUCT = _GUID.from_str(DXGI_PROVIDER_GUID)
    _D3D9_GUID_STRUCT = _GUID.from_str(D3D9_PROVIDER_GUID)
    _DXGKRNL_GUID_STRUCT = _GUID.from_str(DXGKRNL_PROVIDER_GUID)
    _DXGI_GUID_BYTES = _DXGI_GUID_STRUCT.to_bytes()
    _D3D9_GUID_BYTES = _D3D9_GUID_STRUCT.to_bytes()
    _DXGKRNL_GUID_BYTES = _DXGKRNL_GUID_STRUCT.to_bytes()

    class _WNODE_HEADER(ctypes.Structure):
        _fields_ = [
            ("BufferSize", wintypes.ULONG),
            ("ProviderId", wintypes.ULONG),
            ("HistoricalContext", ctypes.c_uint64),
            ("TimeStamp", ctypes.c_int64),
            ("Guid", _GUID),
            ("ClientContext", wintypes.ULONG),
            ("Flags", wintypes.ULONG),
        ]

    class _EVENT_TRACE_PROPERTIES(ctypes.Structure):
        _fields_ = [
            ("Wnode", _WNODE_HEADER),
            ("BufferSize", wintypes.ULONG),
            ("MinimumBuffers", wintypes.ULONG),
            ("MaximumBuffers", wintypes.ULONG),
            ("MaximumFileSize", wintypes.ULONG),
            ("LogFileMode", wintypes.ULONG),
            ("FlushTimer", wintypes.ULONG),
            ("EnableFlags", wintypes.ULONG),
            ("AgeLimit", ctypes.c_long),
            ("NumberOfBuffers", wintypes.ULONG),
            ("FreeBuffers", wintypes.ULONG),
            ("EventsLost", wintypes.ULONG),
            ("BuffersWritten", wintypes.ULONG),
            ("LogBuffersLost", wintypes.ULONG),
            ("RealTimeBuffersLost", wintypes.ULONG),
            ("LoggerThreadId", wintypes.HANDLE),
            ("LogFileNameOffset", wintypes.ULONG),
            ("LoggerNameOffset", wintypes.ULONG),
        ]

    class _EVENT_DESCRIPTOR(ctypes.Structure):
        _fields_ = [
            ("Id", wintypes.USHORT),
            ("Version", ctypes.c_ubyte),
            ("Channel", ctypes.c_ubyte),
            ("Level", ctypes.c_ubyte),
            ("Opcode", ctypes.c_ubyte),
            ("Task", wintypes.USHORT),
            ("Keyword", ctypes.c_uint64),
        ]

    class _EVENT_HEADER(ctypes.Structure):
        _fields_ = [
            ("Size", wintypes.USHORT),
            ("HeaderType", wintypes.USHORT),
            ("Flags", wintypes.USHORT),
            ("EventProperty", wintypes.USHORT),
            ("ThreadId", wintypes.ULONG),
            ("ProcessId", wintypes.ULONG),
            ("TimeStamp", ctypes.c_int64),
            ("ProviderId", _GUID),
            ("EventDescriptor", _EVENT_DESCRIPTOR),
            ("KernelTime", wintypes.ULONG),
            ("UserTime", wintypes.ULONG),
            ("ActivityId", _GUID),
        ]

    class _ETW_BUFFER_CONTEXT(ctypes.Structure):
        _fields_ = [
            ("ProcessorNumber", ctypes.c_ubyte),
            ("Alignment", ctypes.c_ubyte),
            ("LoggerId", wintypes.USHORT),
        ]

    class _EVENT_RECORD(ctypes.Structure):
        _fields_ = [
            ("EventHeader", _EVENT_HEADER),
            ("BufferContext", _ETW_BUFFER_CONTEXT),
            ("ExtendedDataCount", wintypes.USHORT),
            ("UserDataLength", wintypes.USHORT),
            ("ExtendedData", ctypes.c_void_p),
            ("UserData", ctypes.c_void_p),
            ("UserContext", ctypes.c_void_p),
        ]

    class _SYSTEMTIME(ctypes.Structure):
        _fields_ = [
            ("wYear", wintypes.WORD),
            ("wMonth", wintypes.WORD),
            ("wDayOfWeek", wintypes.WORD),
            ("wDay", wintypes.WORD),
            ("wHour", wintypes.WORD),
            ("wMinute", wintypes.WORD),
            ("wSecond", wintypes.WORD),
            ("wMilliseconds", wintypes.WORD),
        ]

    class _TIME_ZONE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("Bias", ctypes.c_long),
            ("StandardName", wintypes.WCHAR * 32),
            ("StandardDate", _SYSTEMTIME),
            ("StandardBias", ctypes.c_long),
            ("DaylightName", wintypes.WCHAR * 32),
            ("DaylightDate", _SYSTEMTIME),
            ("DaylightBias", ctypes.c_long),
        ]

    class _TRACE_LOGFILE_HEADER(ctypes.Structure):
        _fields_ = [
            ("BufferSize", wintypes.ULONG),
            ("Version", wintypes.ULONG),
            ("ProviderVersion", wintypes.ULONG),
            ("NumberOfProcessors", wintypes.ULONG),
            ("EndTime", ctypes.c_int64),
            ("TimerResolution", wintypes.ULONG),
            ("MaximumFileSize", wintypes.ULONG),
            ("LogFileMode", wintypes.ULONG),
            ("BuffersWritten", wintypes.ULONG),
            ("StartBuffers", wintypes.ULONG),
            ("PointerSize", wintypes.ULONG),
            ("EventsLost", wintypes.ULONG),
            ("CpuSpeedInMHz", wintypes.ULONG),
            ("LoggerName", wintypes.LPWSTR),
            ("LogFileName", wintypes.LPWSTR),
            ("TimeZone", _TIME_ZONE_INFORMATION),
            ("BootTime", ctypes.c_int64),
            ("PerfFreq", ctypes.c_int64),
            ("StartTime", ctypes.c_int64),
            ("ReservedFlags", wintypes.ULONG),
            ("BuffersRead", wintypes.ULONG),
        ]

    _EVENT_RECORD_CALLBACK = ctypes.WINFUNCTYPE(None, ctypes.POINTER(_EVENT_RECORD))
    _BUFFER_CALLBACK = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
    # Size of EVENT_TRACE struct differs between 64-bit (88) and 32-bit (64) Windows
    _EVENT_TRACE_BYTES = 88 if ctypes.sizeof(ctypes.c_void_p) == 8 else 64

    class _EVENT_TRACE_LOGFILEW(ctypes.Structure):
        _fields_ = [
            ("LogFileName", wintypes.LPWSTR),
            ("LoggerName", wintypes.LPWSTR),
            ("CurrentTime", ctypes.c_int64),
            ("BuffersRead", wintypes.ULONG),
            ("ProcessTraceMode", wintypes.ULONG),
            ("CurrentEvent", ctypes.c_byte * _EVENT_TRACE_BYTES),
            ("LogfileHeader", _TRACE_LOGFILE_HEADER),
            ("BufferCallback", _BUFFER_CALLBACK),
            ("BufferSize", wintypes.ULONG),
            ("Filled", wintypes.ULONG),
            ("EventsLost", wintypes.ULONG),
            ("EventRecordCallback", _EVENT_RECORD_CALLBACK),
            ("IsKernelTrace", wintypes.ULONG),
            ("Context", ctypes.c_void_p),
        ]

    _advapi32.StartTraceW.argtypes = [ctypes.POINTER(ctypes.c_uint64), wintypes.LPCWSTR, ctypes.c_void_p]
    _advapi32.StartTraceW.restype = wintypes.ULONG
    _advapi32.ControlTraceW.argtypes = [ctypes.c_uint64, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.ULONG]
    _advapi32.ControlTraceW.restype = wintypes.ULONG
    _advapi32.EnableTraceEx2.argtypes = [
        ctypes.c_uint64,
        ctypes.POINTER(_GUID),
        wintypes.ULONG,
        ctypes.c_ubyte,
        ctypes.c_uint64,
        ctypes.c_uint64,
        wintypes.ULONG,
        ctypes.c_void_p,
    ]
    _advapi32.EnableTraceEx2.restype = wintypes.ULONG
    _advapi32.OpenTraceW.argtypes = [ctypes.POINTER(_EVENT_TRACE_LOGFILEW)]
    _advapi32.OpenTraceW.restype = ctypes.c_uint64
    _advapi32.ProcessTrace.argtypes = [
        ctypes.POINTER(ctypes.c_uint64),
        wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.ProcessTrace.restype = wintypes.ULONG
    _advapi32.CloseTrace.argtypes = [ctypes.c_uint64]
    _advapi32.CloseTrace.restype = wintypes.ULONG

    _kernel32.QueryPerformanceFrequency.argtypes = [ctypes.POINTER(ctypes.c_int64)]
    _kernel32.QueryPerformanceFrequency.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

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

    _kernel32.GetSystemTimes.argtypes = [
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    _kernel32.GetSystemTimes.restype = wintypes.BOOL
    _kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
    _kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL

    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    class _UNSIGNED_RATIO(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("uiNumerator", wintypes.UINT), ("uiDenominator", wintypes.UINT)]

    class _DWM_TIMING_INFO(ctypes.Structure):
        # Official Windows SDK dwmapi.h packs DWM_TIMING_INFO with #include <pshpack1.h> (292 bytes)
        _pack_ = 1
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("rateRefresh", _UNSIGNED_RATIO),
            ("qpcRefreshPeriod", ctypes.c_uint64),
            ("rateCompose", _UNSIGNED_RATIO),
            ("qpcVBlank", ctypes.c_uint64),
            ("cRefresh", ctypes.c_uint64),
            ("cDXRefresh", wintypes.UINT),
            ("qpcCompose", ctypes.c_uint64),
            ("cFrame", ctypes.c_uint64),
            ("cDXPresent", wintypes.UINT),
            ("cRefreshFrame", ctypes.c_uint64),
            ("cFrameSubmitted", ctypes.c_uint64),
            ("cDXPresentSubmitted", wintypes.UINT),
            ("cFrameConfirmed", ctypes.c_uint64),
            ("cDXPresentConfirmed", wintypes.UINT),
            ("cRefreshConfirmed", ctypes.c_uint64),
            ("cDXRefreshConfirmed", wintypes.UINT),
            ("cFramesLate", ctypes.c_uint64),
            ("cFramesOutstanding", wintypes.UINT),
            ("cFrameDisplayed", ctypes.c_uint64),
            ("qpcFrameDisplayed", ctypes.c_uint64),
            ("cRefreshFrameDisplayed", ctypes.c_uint64),
            ("cFrameComplete", ctypes.c_uint64),
            ("qpcFrameComplete", ctypes.c_uint64),
            ("cFramePending", ctypes.c_uint64),
            ("qpcFramePending", ctypes.c_uint64),
            ("cFramesDisplayed", ctypes.c_uint64),
            ("cFramesComplete", ctypes.c_uint64),
            ("cFramesPending", ctypes.c_uint64),
            ("cFramesAvailable", ctypes.c_uint64),
            ("cFramesDropped", ctypes.c_uint64),
            ("cFramesMissed", ctypes.c_uint64),
            ("cRefreshNextDisplayed", ctypes.c_uint64),
            ("cRefreshNextPresented", ctypes.c_uint64),
            ("cRefreshesDisplayed", ctypes.c_uint64),
            ("cRefreshesPresented", ctypes.c_uint64),
            ("cRefreshStarted", ctypes.c_uint64),
            ("cPixelsReceived", ctypes.c_uint64),
            ("cPixelsDrawn", ctypes.c_uint64),
            ("cBuffersEmpty", ctypes.c_uint64),
        ]

    if _dwmapi is not None:
        _dwmapi.DwmGetCompositionTimingInfo.argtypes = [wintypes.HWND, ctypes.POINTER(_DWM_TIMING_INFO)]
        _dwmapi.DwmGetCompositionTimingInfo.restype = ctypes.c_long

    class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [
                ("longValue", ctypes.c_long),
                ("doubleValue", ctypes.c_double),
                ("largeValue", ctypes.c_longlong),
            ]

        _fields_ = [("CStatus", wintypes.DWORD), ("u", _U)]

    class _PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
        _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _PDH_FMT_COUNTERVALUE)]

    if _pdh is not None:
        _pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(wintypes.HANDLE)]
        _pdh.PdhOpenQueryW.restype = wintypes.LONG
        _pdh.PdhAddEnglishCounterW.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        _pdh.PdhAddEnglishCounterW.restype = wintypes.LONG
        _pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
        _pdh.PdhCollectQueryData.restype = wintypes.LONG
        _pdh.PdhGetFormattedCounterValue.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(_PDH_FMT_COUNTERVALUE),
        ]
        _pdh.PdhGetFormattedCounterValue.restype = wintypes.LONG
        _pdh.PdhGetFormattedCounterArrayW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p,
        ]
        _pdh.PdhGetFormattedCounterArrayW.restype = wintypes.LONG
        _pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]
        _pdh.PdhCloseQuery.restype = wintypes.LONG

    class _PROCESSOR_POWER_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("Number", wintypes.ULONG),
            ("MaxMhz", wintypes.ULONG),
            ("CurrentMhz", wintypes.ULONG),
            ("MhzLimit", wintypes.ULONG),
            ("MaxIdleState", wintypes.ULONG),
            ("CurrentIdleState", wintypes.ULONG),
        ]

    class _SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("IdleTime", ctypes.c_int64),
            ("KernelTime", ctypes.c_int64),
            ("UserTime", ctypes.c_int64),
            ("DpcTime", ctypes.c_int64),
            ("InterruptTime", ctypes.c_int64),
            ("InterruptCount", wintypes.ULONG),
        ]

    # Module-level vendor telemetry structures (avoids dynamic class allocation per poll)
    class _NvmlUtil(ctypes.Structure):
        _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

    class _NvmlMem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_uint64), ("free", ctypes.c_uint64), ("used", ctypes.c_uint64)]

    class _ADLODNPerf(ctypes.Structure):
        _fields_ = [
            ("iCoreClock", ctypes.c_int),
            ("iMemoryClock", ctypes.c_int),
            ("iDCEFClock", ctypes.c_int),
            ("iGFXClock", ctypes.c_int),
            ("iUVDClock", ctypes.c_int),
            ("iVCEClock", ctypes.c_int),
            ("iGPUActivityPercent", ctypes.c_int),
            ("iCurrentCorePerformanceLevel", ctypes.c_int),
            ("iCurrentMemoryPerformanceLevel", ctypes.c_int),
            ("iCurrentDCEFPerformanceLevel", ctypes.c_int),
            ("iCurrentGFXPerformanceLevel", ctypes.c_int),
            ("iUVDPerformanceLevel", ctypes.c_int),
            ("iVCEPerformanceLevel", ctypes.c_int),
            ("iCurrentBusSpeed", ctypes.c_int),
            ("iCurrentBusLanes", ctypes.c_int),
            ("iMaximumBusLanes", ctypes.c_int),
            ("iVDDC", ctypes.c_int),
            ("iVDDCI", ctypes.c_int),
        ]

    class _ADLPMLogSensor(ctypes.Structure):
        _fields_ = [("supported", ctypes.c_int), ("value", ctypes.c_int)]

    class _ADLPMLogOutput(ctypes.Structure):
        _fields_ = [
            ("size", ctypes.c_int),
            ("sensors", _ADLPMLogSensor * 256),
        ]

    class _ADLTemp5(ctypes.Structure):
        _fields_ = [("iSize", ctypes.c_int), ("iTemperature", ctypes.c_int)]

    class _ADLMemInfo(ctypes.Structure):
        _fields_ = [
            ("iMemorySize", ctypes.c_longlong),
            ("strMemoryType", ctypes.c_char * 256),
            ("iMemoryBandwidth", ctypes.c_longlong),
        ]

    class _ADLOD5FanSpeed(ctypes.Structure):
        _fields_ = [
            ("iSize", ctypes.c_int),
            ("iSpeedType", ctypes.c_int),
            ("iFanSpeed", ctypes.c_int),
            ("iFlags", ctypes.c_int),
        ]

    class _ADLODNFanControl(ctypes.Structure):
        _fields_ = [
            ("iMode", ctypes.c_int),
            ("iFanControlMode", ctypes.c_int),
            ("iCurrentFanSpeedMode", ctypes.c_int),
            ("iCurrentFanSpeed", ctypes.c_int),
            ("iTargetFanSpeed", ctypes.c_int),
            ("iTargetTemperature", ctypes.c_int),
            ("iMinPerformanceClock", ctypes.c_int),
            ("iMinFanLimit", ctypes.c_int),
        ]

    if _shell32 is not None:
        _shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
        _shell32.SHQueryUserNotificationState.restype = ctypes.c_long

    _ETW_ACTIVE_LOCK = threading.Lock()
    _ETW_ACTIVE_TRACER: _EtwPresentTracer | None = None

    def _immortal_etw_event_cb(rec_ptr: Any) -> None:
        try:
            tracer = _ETW_ACTIVE_TRACER
            if tracer is not None and rec_ptr:
                tracer._on_event_record(rec_ptr.contents)
        except Exception:
            pass

    _IMMORTAL_ETW_CALLBACK = _EVENT_RECORD_CALLBACK(_immortal_etw_event_cb)


def get_process_path_by_pid(pid: int) -> str:
    if sys.platform != "win32" or pid <= 4:
        return ""
    handle = _kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def _get_process_name_by_pid(pid: int) -> str:
    full = get_process_path_by_pid(pid)
    return os.path.basename(full) if full else ""


def _get_foreground_pid() -> int:
    if sys.platform != "win32":
        return 0
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


# ---------------------------------------------------------------------------
# Vendor & Universal Hardware Telemetry Readers (Zero Admin, Zero Subprocess)
# ---------------------------------------------------------------------------


class _NvmlReader:
    """Reads live NVIDIA GPU sensors via nvml.dll (temp, load, VRAM, clocks, power, fan)."""

    def __init__(self) -> None:
        self._lib: Any = None
        self._dev: Any = None
        self._available = False
        if sys.platform != "win32":
            return
        candidates = (
            "nvml.dll",
            os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll"),
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
        )
        for path in candidates:
            try:
                lib = ctypes.WinDLL(path)
                if lib.nvmlInit_v2() != 0:
                    continue
                cnt = ctypes.c_uint(0)
                if lib.nvmlDeviceGetCount_v2(ctypes.byref(cnt)) != 0 or cnt.value == 0:
                    lib.nvmlShutdown()
                    continue
                dev = ctypes.c_void_p()
                if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)) != 0:
                    lib.nvmlShutdown()
                    continue
                self._lib = lib
                self._dev = dev
                self._available = True
                break
            except Exception:
                continue

    @property
    def available(self) -> bool:
        return self._available

    def read(self) -> dict[str, Any]:
        if not self._available or self._lib is None:
            return {}
        out: dict[str, Any] = {"gpu_vendor": "NVIDIA"}
        lib = self._lib
        dev = self._dev
        try:
            temp = ctypes.c_uint(0)
            if lib.nvmlDeviceGetTemperature(dev, 0, ctypes.byref(temp)) == 0 and 0 < temp.value < 130:
                out["gpu_temp_c"] = float(temp.value)
        except Exception:
            pass
        try:
            util = _NvmlUtil()
            if lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(util)) == 0:
                out["gpu_load_pct"] = float(min(100, util.gpu))
        except Exception:
            pass
        try:
            mem = _NvmlMem()
            if lib.nvmlDeviceGetMemoryInfo(dev, ctypes.byref(mem)) == 0 and mem.total > 0:
                out["vram_used_mb"] = round(mem.used / (1024.0 * 1024.0), 0)
                out["vram_total_mb"] = round(mem.total / (1024.0 * 1024.0), 0)
        except Exception:
            pass
        try:
            clk = ctypes.c_uint(0)
            if lib.nvmlDeviceGetClockInfo(dev, 0, ctypes.byref(clk)) == 0 and clk.value > 0:
                out["gpu_clock_mhz"] = int(clk.value)
            mclk = ctypes.c_uint(0)
            if lib.nvmlDeviceGetClockInfo(dev, 2, ctypes.byref(mclk)) == 0 and mclk.value > 0:
                out["gpu_mem_clock_mhz"] = int(mclk.value)
        except Exception:
            pass
        try:
            pwr_mw = ctypes.c_uint(0)
            if lib.nvmlDeviceGetPowerUsage(dev, ctypes.byref(pwr_mw)) == 0 and pwr_mw.value > 0:
                out["gpu_power_w"] = round(pwr_mw.value / 1000.0, 1)
        except Exception:
            pass
        try:
            fan = ctypes.c_uint(0)
            if lib.nvmlDeviceGetFanSpeed(dev, ctypes.byref(fan)) == 0:
                out["gpu_fan_pct"] = int(fan.value)
        except Exception:
            pass
        return out

    def close(self) -> None:
        if self._available and self._lib is not None:
            try:
                self._lib.nvmlShutdown()
            except Exception:
                pass
        self._available = False
        self._lib = None


class _AmdAdlReader:
    """Reads live AMD Radeon GPU sensors via atiadlxx.dll (OverdriveN / Overdrive5 / PMLog)."""

    def __init__(self) -> None:
        self._lib = None
        self._ctx = ctypes.c_void_p()
        self._adapter_idx: int = -1
        self._available = False
        self._malloc_cb: Any = None
        self._alloc_refs: list[Any] = []
        self._vram_total_mb: float | None = None
        self._vram_type: str = ""
        self._has_pmlog: bool | None = None
        if sys.platform != "win32":
            return
        try:
            lib = ctypes.WinDLL("atiadlxx.dll")
            malloc_type = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)

            def _alloc(sz: int) -> int:
                buf = ctypes.create_string_buffer(max(1, int(sz)))
                if len(self._alloc_refs) < 32:
                    self._alloc_refs.append(buf)
                return ctypes.addressof(buf)

            self._malloc_cb = malloc_type(_alloc)
            if lib.ADL2_Main_Control_Create(self._malloc_cb, 1, ctypes.byref(self._ctx)) != 0:
                return
            num = ctypes.c_int(0)
            if lib.ADL2_Adapter_NumberOfAdapters_Get(self._ctx, ctypes.byref(num)) != 0 or num.value <= 0:
                lib.ADL2_Main_Control_Destroy(self._ctx)
                return

            # Pick first active adapter with working temperature/activity sensor
            chosen = -1
            for idx in range(min(num.value, 16)):
                active = ctypes.c_int(0)
                if lib.ADL2_Adapter_Active_Get(self._ctx, idx, ctypes.byref(active)) == 0 and active.value:
                    chosen = idx
                    temp = ctypes.c_int(0)
                    if hasattr(lib, "ADL2_OverdriveN_Temperature_Get"):
                        if lib.ADL2_OverdriveN_Temperature_Get(self._ctx, idx, 1, ctypes.byref(temp)) == 0 and temp.value > 0:
                            break
            if chosen < 0:
                chosen = 0
            self._lib = lib
            self._adapter_idx = chosen
            self._available = True

            # Cache static VRAM total & memory type once (zero runtime overhead)
            try:
                if hasattr(lib, "ADL2_Adapter_MemoryInfo_Get"):
                    mi = _ADLMemInfo()
                    if lib.ADL2_Adapter_MemoryInfo_Get(self._ctx, chosen, ctypes.byref(mi)) == 0 and mi.iMemorySize > 0:
                        self._vram_total_mb = round(mi.iMemorySize / (1024.0 * 1024.0), 0)
                        raw_t = mi.strMemoryType.decode("ascii", errors="ignore").strip("\x00 ").strip()
                        if raw_t:
                            self._vram_type = raw_t[:16]
            except Exception:
                pass
        except Exception:
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def read(self) -> dict[str, Any]:
        if not self._available or self._lib is None or self._adapter_idx < 0:
            return {}
        out: dict[str, Any] = {"gpu_vendor": "AMD"}
        if self._vram_total_mb:
            out["vram_total_mb"] = self._vram_total_mb
        if self._vram_type:
            out["vram_type"] = self._vram_type
        lib = self._lib
        ctx = self._ctx
        idx = self._adapter_idx

        # 1. Overdrive8 PMLog (RDNA2/3/4 RX 6000/7000/9000) — check once if supported
        if self._has_pmlog is not False and hasattr(lib, "ADL2_New_QueryPMLogData_Get"):
            try:
                pm = _ADLPMLogOutput()
                pm.size = ctypes.sizeof(_ADLPMLogOutput)
                if lib.ADL2_New_QueryPMLogData_Get(ctx, idx, ctypes.byref(pm)) == 0:
                    self._has_pmlog = True
                    # Official ADL PMLog indices: 1=CLK_GFXCLK, 3=CLK_MEMCLK, 8=TEMP_EDGE, 9=TEMP_HOTSPOT,
                    # 16=FAN_RPM, 17=FAN_PERCENTAGE, 20=INFO_ACTIVITY_GFX, 26=GFX_POWER
                    if pm.sensors[1].supported and pm.sensors[1].value > 0:
                        out["gpu_clock_mhz"] = int(pm.sensors[1].value)
                    if pm.sensors[3].supported and pm.sensors[3].value > 0:
                        out["gpu_mem_clock_mhz"] = int(pm.sensors[3].value)
                    if pm.sensors[8].supported and 5 <= pm.sensors[8].value <= 130:
                        out["gpu_temp_c"] = float(pm.sensors[8].value)
                    if pm.sensors[9].supported and 5 <= pm.sensors[9].value <= 135:
                        out["gpu_hotspot_c"] = float(pm.sensors[9].value)
                    if pm.sensors[16].supported and 0 <= pm.sensors[16].value <= 10000:
                        out["gpu_fan_rpm"] = int(pm.sensors[16].value)
                    if pm.sensors[17].supported and 0 <= pm.sensors[17].value <= 100:
                        out["gpu_fan_pct"] = int(pm.sensors[17].value)
                    if pm.sensors[20].supported and 0 <= pm.sensors[20].value <= 100:
                        out["gpu_load_pct"] = float(pm.sensors[20].value)
                    if pm.sensors[26].supported and pm.sensors[26].value > 0:
                        out["gpu_power_w"] = float(pm.sensors[26].value)
                else:
                    self._has_pmlog = False
            except Exception:
                self._has_pmlog = False

        # 2. OverdriveN Temperature (Polaris / Vega / Navi)
        if "gpu_temp_c" not in out:
            try:
                temp = ctypes.c_int(0)
                if hasattr(lib, "ADL2_OverdriveN_Temperature_Get"):
                    if lib.ADL2_OverdriveN_Temperature_Get(ctx, idx, 1, ctypes.byref(temp)) == 0 and temp.value > 0:
                        c = temp.value / 1000.0
                        if 5.0 <= c <= 130.0:
                            out["gpu_temp_c"] = round(c, 1)
            except Exception:
                pass

        # 3. OverdriveN PerformanceStatus (Core Clock, Mem Clock, VDDC mV, fallback load)
        if "gpu_clock_mhz" not in out or "gpu_voltage_mv" not in out:
            try:
                if hasattr(lib, "ADL2_OverdriveN_PerformanceStatus_Get"):
                    st = _ADLODNPerf()
                    if lib.ADL2_OverdriveN_PerformanceStatus_Get(ctx, idx, ctypes.byref(st)) == 0:
                        if "gpu_clock_mhz" not in out and st.iCoreClock > 0:
                            out["gpu_clock_mhz"] = int(round(st.iCoreClock / 100.0))
                        if "gpu_mem_clock_mhz" not in out and st.iMemoryClock > 0:
                            out["gpu_mem_clock_mhz"] = int(round(st.iMemoryClock / 100.0))
                        if 500 <= st.iVDDC <= 1600:
                            out["gpu_voltage_mv"] = int(st.iVDDC)
                        if "gpu_load_pct" not in out and 0 <= st.iGPUActivityPercent <= 100:
                            # Mark as OverdriveN fallback: Polaris ODN activity can stick at 100% at desktop,
                            # so _HardwareSensorReader prefers accurate PDH 3D utilization when available.
                            out["_odn_gpu_load_pct"] = float(st.iGPUActivityPercent)
            except Exception:
                pass

        # 4. Overdrive6 Power Draw (Watts, fixed-point 1/256 W on Polaris / Vega / GCN)
        if "gpu_power_w" not in out:
            try:
                if hasattr(lib, "ADL2_Overdrive6_CurrentPower_Get"):
                    pwr = ctypes.c_int(0)
                    if lib.ADL2_Overdrive6_CurrentPower_Get(ctx, idx, 0, ctypes.byref(pwr)) == 0 and pwr.value > 0:
                        w = pwr.value / 256.0
                        if 1.0 <= w <= 800.0:
                            out["gpu_power_w"] = round(w, 1)
            except Exception:
                pass

        # 5. Fan Speed (% and RPM via Overdrive5 / OverdriveN)
        if "gpu_fan_pct" not in out or "gpu_fan_rpm" not in out:
            try:
                if hasattr(lib, "ADL2_Overdrive5_FanSpeed_Get"):
                    f5 = _ADLOD5FanSpeed()
                    f5.iSize = ctypes.sizeof(_ADLOD5FanSpeed)
                    if "gpu_fan_pct" not in out:
                        f5.iSpeedType = 1  # PERCENT
                        if lib.ADL2_Overdrive5_FanSpeed_Get(ctx, idx, 0, ctypes.byref(f5)) == 0 and 0 <= f5.iFanSpeed <= 100:
                            out["gpu_fan_pct"] = int(f5.iFanSpeed)
                    if "gpu_fan_rpm" not in out:
                        f5.iSpeedType = 2  # RPM
                        if lib.ADL2_Overdrive5_FanSpeed_Get(ctx, idx, 0, ctypes.byref(f5)) == 0 and 0 <= f5.iFanSpeed <= 10000:
                            out["gpu_fan_rpm"] = int(f5.iFanSpeed)
            except Exception:
                pass

        if "gpu_fan_rpm" not in out:
            try:
                if hasattr(lib, "ADL2_OverdriveN_FanControl_Get"):
                    fc = _ADLODNFanControl()
                    if lib.ADL2_OverdriveN_FanControl_Get(ctx, idx, ctypes.byref(fc)) == 0 and 0 <= fc.iCurrentFanSpeed <= 10000:
                        if fc.iCurrentFanSpeedMode == 2 or fc.iCurrentFanSpeed > 100:
                            out["gpu_fan_rpm"] = int(fc.iCurrentFanSpeed)
                        elif "gpu_fan_pct" not in out and 0 <= fc.iCurrentFanSpeed <= 100:
                            out["gpu_fan_pct"] = int(fc.iCurrentFanSpeed)
            except Exception:
                pass

        # 6. Overdrive5 Temperature legacy fallback (older GCN)
        if "gpu_temp_c" not in out:
            try:
                if hasattr(lib, "ADL2_Overdrive5_Temperature_Get"):
                    t5 = _ADLTemp5()
                    t5.iSize = ctypes.sizeof(_ADLTemp5)
                    if lib.ADL2_Overdrive5_Temperature_Get(ctx, idx, 0, ctypes.byref(t5)) == 0 and t5.iTemperature > 0:
                        c = t5.iTemperature / 1000.0
                        if 5.0 <= c <= 130.0:
                            out["gpu_temp_c"] = round(c, 1)
            except Exception:
                pass

        return out

    def close(self) -> None:
        if self._available and self._lib is not None:
            try:
                self._lib.ADL2_Main_Control_Destroy(self._ctx)
            except Exception:
                pass
        self._available = False
        self._lib = None
        self._alloc_refs.clear()


def _shorten_gpu_name(raw: str) -> str:
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s:
        return ""
    for prefix in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon(TM) ", "AMD Radeon ", "Radeon ", "Intel(R) Arc(TM) ", "Intel(R) "):
        if s.lower().startswith(prefix.lower()):
            s = s[len(prefix):].strip()
            break
    s = re.sub(r"\s+Series$", "", s, flags=re.IGNORECASE).strip()
    return s[:22]


def _shorten_cpu_name(raw: str) -> str:
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s:
        return ""
    s = re.sub(r"\(R\)|\(TM\)|Processor|CPU|@.*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+\d+-Core.*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^(AMD|Intel)\s+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:22]


def _read_static_hardware_info() -> dict[str, Any]:
    """Read static CPU/GPU names and universal Registry total VRAM once at startup (0ms runtime)."""
    info: dict[str, Any] = {
        "cpu_name": "",
        "cpu_threads": int(os.cpu_count() or 0),
        "gpu_name": "",
        "vram_total_mb_reg": None,
    }
    if sys.platform != "win32" or winreg is None:
        return info
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            raw_cpu = str(winreg.QueryValueEx(k, "ProcessorNameString")[0] or "").strip()
            info["cpu_name"] = _shorten_cpu_name(raw_cpu)
    except OSError:
        pass
    try:
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        best_name = ""
        best_vram_mb = 0.0
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            for i in range(16):
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub) as k:
                        desc = str(winreg.QueryValueEx(k, "DriverDesc")[0] or "").strip()
                        if not desc or "basic display" in desc.lower():
                            continue
                        vram_bytes = 0
                        for val_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw = winreg.QueryValueEx(k, val_name)[0]
                                if isinstance(raw, bytes):
                                    vram_bytes = int.from_bytes(raw, "little")
                                elif isinstance(raw, int):
                                    vram_bytes = raw
                                if vram_bytes > 0:
                                    break
                            except OSError:
                                pass
                        vram_mb = round(vram_bytes / (1024.0 * 1024.0), 0) if vram_bytes > 0 else 0.0
                        if vram_mb >= best_vram_mb:
                            best_vram_mb = vram_mb
                            best_name = desc
                except OSError:
                    continue
        if best_name:
            info["gpu_name"] = _shorten_gpu_name(best_name)
        if best_vram_mb >= 256.0:
            info["vram_total_mb_reg"] = best_vram_mb
    except OSError:
        pass
    return info


def get_fullscreen_compatibility() -> dict[str, Any]:
    """Check whether Windows Fullscreen Optimizations (FSO) or MPO is blocked in registry or FSE is active."""
    fso_disabled = False
    exclusive_active = False
    notif_state = 0
    blockers: list[str] = []
    if sys.platform == "win32":
        if winreg is not None:
            def _q_dword(hive: int, subkey: str, name: str) -> int | None:
                try:
                    with winreg.OpenKey(hive, subkey) as k:
                        return int(winreg.QueryValueEx(k, name)[0])
                except (OSError, TypeError, ValueError):
                    return None

            fse_mode = _q_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_FSEBehaviorMode")
            fse_beh = _q_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_FSEBehavior")
            dse_beh = _q_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_DSEBehavior")
            honor_compat = _q_dword(
                winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_DXGIHonorFSEWindowsCompatible"
            )
            policy_dvr = _q_dword(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\GameDVR", "AllowGameDVR"
            )
            dwm_overlay_test = _q_dword(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\Dwm", "OverlayTestMode"
            )
            gfx_disable_ov = _q_dword(
                winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "DisableOverlays"
            )

            if fse_mode == 2:
                blockers.append("GameDVR_FSEBehaviorMode=2")
            if fse_beh == 2:
                blockers.append("GameDVR_FSEBehavior=2")
            if dse_beh == 2:
                blockers.append("GameDVR_DSEBehavior=2")
            if honor_compat == 1:
                blockers.append("GameDVR_DXGIHonorFSEWindowsCompatible=1")
            if policy_dvr == 0:
                blockers.append("Policy AllowGameDVR=0")
            if dwm_overlay_test == 5:
                blockers.append("DWM OverlayTestMode=5 (MPO выключен)")
            if gfx_disable_ov == 1:
                blockers.append("GraphicsDrivers DisableOverlays=1 (MPO выключен)")

            fso_disabled = bool(blockers)

        if _shell32 is not None:
            try:
                st = ctypes.c_int(0)
                if _shell32.SHQueryUserNotificationState(ctypes.byref(st)) == 0:
                    notif_state = int(st.value)
                    # QUNS_RUNNING_D3D_FULL_SCREEN == 3
                    exclusive_active = notif_state == 3
            except Exception:
                pass
    return {
        "fso_disabled_globally": fso_disabled,
        "blockers": blockers,
        "exclusive_fullscreen_active": exclusive_active,
        "notification_state": notif_state,
    }


def enable_fullscreen_overlay_compatibility() -> dict[str, Any]:
    """Restore Windows Fullscreen Optimizations (FSO) & Multi-Plane Overlay (MPO) for DX11/DX12/Vulkan fullscreen games.

    Clears global FSO/DSE disables in HKCU\\System\\GameConfigStore, enables Win11 SwapEffectUpgradeEnable,
    and (when elevated) removes HKLM Group Policy AllowGameDVR=0 and DWM/GraphicsDrivers MPO disables so
    anti-cheat-safe layered overlays (FPS & Crosshair) render natively over Fullscreen games without DLL injection.
    """
    if sys.platform != "win32" or winreg is None:
        return {"changed": False, "reboot_recommended": False, "compatibility": get_fullscreen_compatibility()}

    changed = False
    reboot_recommended = False

    # 1. HKCU\System\GameConfigStore — restore FSO/DSE flags (keeps background clip recording GameDVR_Enabled untouched)
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", 0, winreg.KEY_SET_VALUE) as k:
            for val_name, target_val in (
                ("GameDVR_FSEBehaviorMode", 0),
                ("GameDVR_FSEBehavior", 0),
                ("GameDVR_DSEBehavior", 0),
                ("GameDVR_DXGIHonorFSEWindowsCompatible", 0),
                ("GameDVR_HonorUserFSEBehaviorMode", 0),
            ):
                try:
                    winreg.SetValueEx(k, val_name, 0, winreg.REG_DWORD, target_val)
                    changed = True
                except OSError:
                    pass
    except OSError:
        pass

    # 2. HKCU\Software\Microsoft\DirectX\UserGpuPreferences — ensure Win11 Flip Model optimization is enabled
    try:
        dx_key_path = r"Software\Microsoft\DirectX\UserGpuPreferences"
        cur_str = ""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, dx_key_path) as rk:
                cur_str = str(winreg.QueryValueEx(rk, "DirectXUserGlobalSettings")[0] or "")
        except OSError:
            cur_str = ""
        if "SwapEffectUpgradeEnable=1" not in cur_str:
            parts = [p for p in cur_str.split(";") if p.strip() and not p.strip().startswith("SwapEffectUpgradeEnable=")]
            parts.append("SwapEffectUpgradeEnable=1")
            new_str = ";".join(parts) + ";"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, dx_key_path, 0, winreg.KEY_SET_VALUE) as wk:
                winreg.SetValueEx(wk, "DirectXUserGlobalSettings", 0, winreg.REG_SZ, new_str)
                changed = True
    except OSError:
        pass

    # 3. HKLM policies & DWM/MPO overrides (requires Admin; silently skipped if non-elevated)
    for subkey, val_name, bad_val in (
        (r"SOFTWARE\Policies\Microsoft\Windows\GameDVR", "AllowGameDVR", 0),
        (r"SOFTWARE\Microsoft\Windows\Dwm", "OverlayTestMode", 5),
        (r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "DisableOverlays", 1),
    ):
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
            ) as hk:
                try:
                    cur_v = int(winreg.QueryValueEx(hk, val_name)[0])
                except (OSError, TypeError, ValueError):
                    cur_v = None
                if cur_v == bad_val:
                    winreg.DeleteValue(hk, val_name)
                    changed = True
                    reboot_recommended = True
        except OSError:
            pass

    return {
        "changed": changed,
        "reboot_recommended": reboot_recommended,
        "compatibility": get_fullscreen_compatibility(),
    }


class _PdhGpuReader:
    """Universal Windows 10/11 batched PDH reader (GPU 3D %, Dedicated VRAM, CPU MHz, Disk %)."""

    def __init__(self) -> None:
        self._hq = wintypes.HANDLE()
        self._hc_gpu = wintypes.HANDLE()
        self._hc_vram = wintypes.HANDLE()
        self._hc_cpu_freq = wintypes.HANDLE()
        self._hc_cpu_perf = wintypes.HANDLE()
        self._hc_disk = wintypes.HANDLE()
        self._available = False
        if sys.platform != "win32" or _pdh is None:
            return
        try:
            if _pdh.PdhOpenQueryW(None, None, ctypes.byref(self._hq)) != 0:
                return
            rc_gpu = _pdh.PdhAddEnglishCounterW(
                self._hq,
                r"\GPU Engine(*engtype_3D)\Utilization Percentage",
                None,
                ctypes.byref(self._hc_gpu),
            )
            rc_vram = _pdh.PdhAddEnglishCounterW(
                self._hq,
                r"\GPU Adapter Memory(*)\Dedicated Usage",
                None,
                ctypes.byref(self._hc_vram),
            )
            rc_freq = _pdh.PdhAddEnglishCounterW(
                self._hq,
                r"\Processor Information(_Total)\Processor Frequency",
                None,
                ctypes.byref(self._hc_cpu_freq),
            )
            rc_perf = _pdh.PdhAddEnglishCounterW(
                self._hq,
                r"\Processor Information(_Total)\% Processor Performance",
                None,
                ctypes.byref(self._hc_cpu_perf),
            )
            rc_disk = _pdh.PdhAddEnglishCounterW(
                self._hq,
                r"\PhysicalDisk(_Total)\% Disk Time",
                None,
                ctypes.byref(self._hc_disk),
            )
            if rc_gpu != 0:
                self._hc_gpu = wintypes.HANDLE()
            if rc_vram != 0:
                self._hc_vram = wintypes.HANDLE()
            if rc_freq != 0:
                self._hc_cpu_freq = wintypes.HANDLE()
            if rc_perf != 0:
                self._hc_cpu_perf = wintypes.HANDLE()
            if rc_disk != 0:
                self._hc_disk = wintypes.HANDLE()

            if not any((self._hc_gpu, self._hc_vram, self._hc_cpu_freq, self._hc_disk)):
                _pdh.PdhCloseQuery(self._hq)
                return
            _pdh.PdhCollectQueryData(self._hq)
            self._available = True
        except Exception:
            self._available = False

    def _read_scalar(self, hc: wintypes.HANDLE) -> float | None:
        if not hc or _pdh is None:
            return None
        val = _PDH_FMT_COUNTERVALUE()
        if _pdh.PdhGetFormattedCounterValue(hc, 0x00000200, None, ctypes.byref(val)) == 0:
            if val.CStatus in (0, 1):
                return float(val.u.doubleValue)
        return None

    def _read_array(self, hc: wintypes.HANDLE) -> list[float]:
        if not hc or _pdh is None:
            return []
        buf_sz = wintypes.DWORD(0)
        cnt = wintypes.DWORD(0)
        _pdh.PdhGetFormattedCounterArrayW(hc, 0x00000200, ctypes.byref(buf_sz), ctypes.byref(cnt), None)
        if buf_sz.value == 0 or cnt.value == 0:
            return []
        buf = ctypes.create_string_buffer(buf_sz.value)
        rc = _pdh.PdhGetFormattedCounterArrayW(hc, 0x00000200, ctypes.byref(buf_sz), ctypes.byref(cnt), buf)
        if rc != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
        vals: list[float] = []
        for i in range(cnt.value):
            if items[i].FmtValue.CStatus in (0, 1):
                vals.append(float(items[i].FmtValue.u.doubleValue))
        return vals

    def read(self) -> dict[str, Any]:
        if not self._available or _pdh is None:
            return {}
        out: dict[str, Any] = {}
        try:
            if _pdh.PdhCollectQueryData(self._hq) != 0:
                return {}
            gvals = self._read_array(self._hc_gpu)
            if gvals:
                out["gpu_load_pct"] = round(min(100.0, max(0.0, sum(gvals))), 1)
            vvals = self._read_array(self._hc_vram)
            if vvals:
                max_bytes = max(vvals)
                if max_bytes > 0:
                    out["vram_used_mb"] = round(max_bytes / (1024.0 * 1024.0), 0)
            base_mhz = self._read_scalar(self._hc_cpu_freq)
            perf_pct = self._read_scalar(self._hc_cpu_perf)
            if base_mhz and base_mhz > 200.0:
                eff_mhz = base_mhz * (perf_pct / 100.0) if (perf_pct and 10.0 <= perf_pct <= 250.0) else base_mhz
                if 200.0 <= eff_mhz <= 9000.0:
                    out["cpu_clock_mhz"] = int(round(eff_mhz))
            disk_pct = self._read_scalar(self._hc_disk)
            if disk_pct is not None:
                out["disk_load_pct"] = round(min(100.0, max(0.0, disk_pct)), 1)
        except Exception:
            pass
        return out

    def close(self) -> None:
        if self._available and _pdh is not None and self._hq:
            try:
                _pdh.PdhCloseQuery(self._hq)
            except Exception:
                pass
        self._available = False


class _HardwareSensorReader:
    """Combines CPU, Per-Core, RAM, Commit, Disk, PDH GPU, NVIDIA NVML, and AMD ADL2 into a fast snapshot."""

    def __init__(self) -> None:
        self._prev_cpu: tuple[int, int, int] | None = None
        self._prev_cores: list[tuple[int, int, int]] | None = None
        self._ncpu = max(1, int(os.cpu_count() or 1))
        self._static = _read_static_hardware_info()
        self._nvml = _NvmlReader()
        self._adl = _AmdAdlReader() if not self._nvml.available else None
        self._pdh = _PdhGpuReader()
        self._last_snapshot: dict[str, Any] = {
            "cpu_name": self._static.get("cpu_name", ""),
            "cpu_threads": self._static.get("cpu_threads", self._ncpu),
            "cpu_load_pct": 0.0,
            "cpu_max_core_pct": None,
            "cpu_clock_mhz": None,
            "ram_used_gb": 0.0,
            "ram_total_gb": 0.0,
            "ram_pct": 0.0,
            "commit_used_gb": 0.0,
            "commit_total_gb": 0.0,
            "disk_load_pct": None,
            "gpu_name": self._static.get("gpu_name", ""),
            "gpu_load_pct": None,
            "gpu_temp_c": None,
            "gpu_hotspot_c": None,
            "gpu_clock_mhz": None,
            "gpu_mem_clock_mhz": None,
            "gpu_power_w": None,
            "gpu_fan_pct": None,
            "gpu_fan_rpm": None,
            "gpu_voltage_mv": None,
            "vram_used_mb": None,
            "vram_total_mb": self._static.get("vram_total_mb_reg"),
            "vram_type": "",
            "gpu_vendor": "",
        }
        # Prime CPU times deltas
        self._read_cpu_pct()
        self._read_cpu_max_core_pct()

    def _read_cpu_pct(self) -> float:
        if sys.platform != "win32":
            return 0.0
        idle = _FILETIME()
        kernel = _FILETIME()
        user = _FILETIME()
        if not _kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return 0.0
        i = (idle.dwHighDateTime << 32) | idle.dwLowDateTime
        k = (kernel.dwHighDateTime << 32) | kernel.dwLowDateTime
        u = (user.dwHighDateTime << 32) | user.dwLowDateTime
        prev = self._prev_cpu
        self._prev_cpu = (i, k, u)
        if prev is None:
            return 0.0
        di = i - prev[0]
        dk = k - prev[1]
        du = u - prev[2]
        total = dk + du
        if total <= 0:
            return 0.0
        busy = max(0, total - di)
        return round(min(100.0, max(0.0, (busy / total) * 100.0)), 1)

    def _read_cpu_max_core_pct(self) -> float | None:
        if sys.platform != "win32" or _ntdll is None:
            return None
        try:
            arr = (_SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION * self._ncpu)()
            ret_len = wintypes.ULONG(0)
            if _ntdll.NtQuerySystemInformation(8, arr, ctypes.sizeof(arr), ctypes.byref(ret_len)) != 0:
                return None
            cur = [(arr[i].IdleTime, arr[i].KernelTime, arr[i].UserTime) for i in range(self._ncpu)]
            prev = self._prev_cores
            self._prev_cores = cur
            if prev is None or len(prev) != len(cur):
                return None
            max_load = 0.0
            for (i1, k1, u1), (i2, k2, u2) in zip(prev, cur):
                tot = (k2 - k1) + (u2 - u1)
                if tot > 0:
                    busy = max(0, tot - (i2 - i1))
                    pct = min(100.0, max(0.0, (busy / tot) * 100.0))
                    if pct > max_load:
                        max_load = pct
            return round(max_load, 1)
        except Exception:
            return None

    def _read_cpu_clock_fallback_mhz(self) -> int | None:
        if sys.platform != "win32" or _powrprof is None:
            return None
        try:
            arr = (_PROCESSOR_POWER_INFORMATION * self._ncpu)()
            if _powrprof.CallNtPowerInformation(11, None, 0, arr, ctypes.sizeof(arr)) == 0:
                freqs = [int(arr[i].CurrentMhz) for i in range(self._ncpu) if 200 <= arr[i].CurrentMhz <= 9000]
                if freqs:
                    return int(round(sum(freqs) / len(freqs)))
        except Exception:
            pass
        return None

    @staticmethod
    def _read_ram() -> tuple[float, float, float, float, float]:
        if sys.platform != "win32":
            return 0.0, 0.0, 0.0, 0.0, 0.0
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(st)) or st.ullTotalPhys == 0:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        gb = 1024.0 ** 3
        total_gb = st.ullTotalPhys / gb
        used_gb = max(0.0, (st.ullTotalPhys - st.ullAvailPhys) / gb)
        commit_total_gb = st.ullTotalPageFile / gb
        commit_used_gb = max(0.0, (st.ullTotalPageFile - st.ullAvailPageFile) / gb)
        return (
            round(used_gb, 1),
            round(total_gb, 1),
            float(st.dwMemoryLoad),
            round(commit_used_gb, 1),
            round(commit_total_gb, 1),
        )

    def poll(self) -> dict[str, Any]:
        snap = dict(self._last_snapshot)
        snap["cpu_load_pct"] = self._read_cpu_pct()
        max_core = self._read_cpu_max_core_pct()
        if max_core is not None:
            snap["cpu_max_core_pct"] = max_core

        ram_used, ram_total, ram_pct, c_used, c_total = self._read_ram()
        snap["ram_used_gb"] = ram_used
        snap["ram_total_gb"] = ram_total
        snap["ram_pct"] = ram_pct
        snap["commit_used_gb"] = c_used
        snap["commit_total_gb"] = c_total

        pdh_data = self._pdh.read()
        pdh_has_gpu_load = "gpu_load_pct" in pdh_data
        if pdh_has_gpu_load:
            snap["gpu_load_pct"] = pdh_data["gpu_load_pct"]
        if "vram_used_mb" in pdh_data:
            snap["vram_used_mb"] = pdh_data["vram_used_mb"]
        if "cpu_clock_mhz" in pdh_data:
            snap["cpu_clock_mhz"] = pdh_data["cpu_clock_mhz"]
        elif snap.get("cpu_clock_mhz") is None:
            fb_mhz = self._read_cpu_clock_fallback_mhz()
            if fb_mhz:
                snap["cpu_clock_mhz"] = fb_mhz
        if "disk_load_pct" in pdh_data:
            snap["disk_load_pct"] = pdh_data["disk_load_pct"]

        vendor_data: dict[str, Any] = {}
        if self._nvml.available:
            vendor_data = self._nvml.read()
        elif self._adl is not None and self._adl.available:
            vendor_data = self._adl.read()

        odn_fallback_load = vendor_data.pop("_odn_gpu_load_pct", None)
        for k, v in vendor_data.items():
            if v is not None:
                snap[k] = v

        # Only use AMD OverdriveN legacy load when PDH GPU 3D engine counter is unavailable
        if not pdh_has_gpu_load and snap.get("gpu_load_pct") is None and odn_fallback_load is not None:
            snap["gpu_load_pct"] = odn_fallback_load

        if not snap.get("vram_total_mb") and self._static.get("vram_total_mb_reg"):
            snap["vram_total_mb"] = self._static["vram_total_mb_reg"]

        self._last_snapshot = snap
        return snap

    def close(self) -> None:
        self._nvml.close()
        if self._adl is not None:
            self._adl.close()
        self._pdh.close()


# ---------------------------------------------------------------------------
# ETW Real-Time Present Tracer (DX9 / DX10 / DX11 / DX12 / Vulkan / OpenGL)
# ---------------------------------------------------------------------------


class _PidFrameTrack:
    __slots__ = ("last_qpc", "last_mono", "api_name", "deltas", "dxgi_seen_mono")

    def __init__(self) -> None:
        self.last_qpc: int = 0
        self.last_mono: float = 0.0
        self.api_name: str = "DXGI"
        self.deltas: deque[float] = deque(maxlen=1000)
        self.dxgi_seen_mono: float = 0.0


class _EtwPresentTracer:
    """Real-time Windows ETW session capturing GPU Present events across all processes."""

    def __init__(self, on_frame: Any) -> None:
        self._on_frame = on_frame
        self._lock = threading.Lock()
        self._session_handle = ctypes.c_uint64(0)
        self._trace_handle = ctypes.c_uint64(0)
        self._props_buf: Any = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._error = ""
        self._qpc_freq = 10_000_000.0
        if sys.platform == "win32":
            freq = ctypes.c_int64(0)
            if _kernel32.QueryPerformanceFrequency(ctypes.byref(freq)) and freq.value > 0:
                self._qpc_freq = float(freq.value)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def last_error(self) -> str:
        return self._error

    def start(self) -> bool:
        if sys.platform != "win32":
            self._error = "ETW доступен только в Windows"
            return False
        global _ETW_ACTIVE_TRACER
        with self._lock:
            if self._running:
                return True
            self._error = ""
            name_bytes = (_ETW_SESSION_NAME + "\x00").encode("utf-16-le")
            buf_size = ctypes.sizeof(_EVENT_TRACE_PROPERTIES) + len(name_bytes) + 64
            buf = ctypes.create_string_buffer(buf_size)
            props = ctypes.cast(buf, ctypes.POINTER(_EVENT_TRACE_PROPERTIES)).contents
            props.Wnode.BufferSize = buf_size
            props.Wnode.Flags = 0x00020000  # WNODE_FLAG_TRACED_GUID
            props.Wnode.ClientContext = 1   # QPC
            props.LogFileMode = 0x00000100  # EVENT_TRACE_REAL_TIME_MODE
            props.BufferSize = 64
            props.MinimumBuffers = 2
            props.MaximumBuffers = 8
            props.FlushTimer = 1
            props.LoggerNameOffset = ctypes.sizeof(_EVENT_TRACE_PROPERTIES)

            # Stop any leftover session with the same name
            _advapi32.ControlTraceW(ctypes.c_uint64(0), _ETW_SESSION_NAME, buf, 1)

            # Re-zero and repopulate props cleanly after ControlTraceW
            ctypes.memset(buf, 0, buf_size)
            props.Wnode.BufferSize = buf_size
            props.Wnode.Flags = 0x00020000
            props.Wnode.ClientContext = 1
            props.LogFileMode = 0x00000100
            props.BufferSize = 64
            props.MinimumBuffers = 2
            props.MaximumBuffers = 8
            props.FlushTimer = 1
            props.LoggerNameOffset = ctypes.sizeof(_EVENT_TRACE_PROPERTIES)

            sh = ctypes.c_uint64(0)
            rc = _advapi32.StartTraceW(ctypes.byref(sh), _ETW_SESSION_NAME, buf)
            if rc != 0:
                self._error = f"StartTraceW failed (code {rc})"
                return False

            # Enable minimal Present-only providers
            _advapi32.EnableTraceEx2(
                sh,
                ctypes.byref(_DXGI_GUID_STRUCT),
                1,
                5,
                ctypes.c_uint64(_DXGI_KEYWORD_PRESENT),
                ctypes.c_uint64(0),
                0,
                None,
            )
            _advapi32.EnableTraceEx2(
                sh,
                ctypes.byref(_D3D9_GUID_STRUCT),
                1,
                5,
                ctypes.c_uint64(0),
                ctypes.c_uint64(0),
                0,
                None,
            )
            _advapi32.EnableTraceEx2(
                sh,
                ctypes.byref(_DXGKRNL_GUID_STRUCT),
                1,
                5,
                ctypes.c_uint64(_DXGKRNL_KEYWORD_PRESENT),
                ctypes.c_uint64(0),
                0,
                None,
            )

            lf = _EVENT_TRACE_LOGFILEW()
            lf.LoggerName = _ETW_SESSION_NAME
            lf.ProcessTraceMode = 0x00000100 | 0x10000000  # REAL_TIME | EVENT_RECORD
            lf.EventRecordCallback = _IMMORTAL_ETW_CALLBACK

            th = _advapi32.OpenTraceW(ctypes.byref(lf))
            invalid_handle = (1 << 64) - 1
            if th == 0 or th == invalid_handle:
                _advapi32.ControlTraceW(sh, _ETW_SESSION_NAME, buf, 1)
                self._error = "OpenTraceW failed"
                return False

            self._session_handle = sh
            self._trace_handle = ctypes.c_uint64(th)
            self._props_buf = buf
            self._running = True

            with _ETW_ACTIVE_LOCK:
                _ETW_ACTIVE_TRACER = self

            self._thread = threading.Thread(
                target=self._process_loop,
                args=(th,),
                name="GameEditEtwFps",
                daemon=True,
            )
            self._thread.start()
            return True

    def _process_loop(self, trace_h: int) -> None:
        try:
            arr = (ctypes.c_uint64 * 1)(trace_h)
            _advapi32.ProcessTrace(arr, 1, None, None)
        except Exception:
            pass
        finally:
            self._running = False

    def _on_event_record(self, rec: Any) -> None:
        hdr = rec.EventHeader
        eid = hdr.EventDescriptor.Id
        if eid not in _ALL_PRESENT_EIDS:
            return
        pid = hdr.ProcessId
        if pid <= 4:
            return
        # Fast integer Data1 dispatch avoids allocating ProviderId bytes on every Present event
        data1 = hdr.ProviderId.Data1
        if data1 == _DXGI_DATA1 and eid in _DXGI_PRESENT_EIDS:
            self._on_frame(pid, hdr.TimeStamp, self._qpc_freq, "DXGI", True)
        elif data1 == _D3D9_DATA1 and eid in _D3D9_PRESENT_EIDS:
            self._on_frame(pid, hdr.TimeStamp, self._qpc_freq, "D3D9", True)
        elif data1 == _DXGKRNL_DATA1 and eid in _DXGKRNL_PRESENT_EIDS:
            self._on_frame(pid, hdr.TimeStamp, self._qpc_freq, "GPU", False)

    def stop(self) -> None:
        global _ETW_ACTIVE_TRACER
        with self._lock:
            sh = self._session_handle
            th = self._trace_handle
            buf = self._props_buf
            thread = self._thread
            self._running = False
            self._session_handle = ctypes.c_uint64(0)
            self._trace_handle = ctypes.c_uint64(0)
            self._thread = None

        with _ETW_ACTIVE_LOCK:
            if _ETW_ACTIVE_TRACER is self:
                _ETW_ACTIVE_TRACER = None

        if sys.platform == "win32":
            try:
                if buf is not None:
                    _advapi32.ControlTraceW(sh, _ETW_SESSION_NAME, buf, 1)
            except Exception:
                pass
            try:
                if th.value:
                    _advapi32.CloseTrace(th)
            except Exception:
                pass

        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)


# ---------------------------------------------------------------------------
# Unified Telemetry Engine (ETW + DWM Fallback + Hardware Sensors + Recorder)
# ---------------------------------------------------------------------------


class FpsTelemetryEngine:
    """Thread-safe live FPS, frametime graph, hardware sensors, and benchmark capture engine."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._self_pid = os.getpid()
        self._tracks: dict[int, _PidFrameTrack] = {}
        self._pid_names: dict[int, str] = {}
        self._ignored_pids: set[int] = {self._self_pid}
        self._active_pid: int = 0
        self._active_process: str = ""
        self._active_api: str = "IDLE"
        self._preferred_process: str = ""
        self._source_mode: str = "idle"  # etw | dwm | idle
        self._etw_error: str = ""

        self._etw = _EtwPresentTracer(self._record_etw_frame)
        self._hw: _HardwareSensorReader | None = None
        self._hw_snapshot: dict[str, Any] = {}
        self._hw_last_poll = 0.0

        # DWM zero-admin fallback state
        self._dwm_prev_frames: int = 0
        self._dwm_prev_ts: float = 0.0
        self._dwm_deltas: deque[float] = deque(maxlen=600)

        # Live benchmark recorder (feeds straight into Before/After comparator!)
        self._recording: bool = False
        self._record_started_ts: float = 0.0
        self._record_app: str = ""
        self._record_frames: list[float] = []
        self._last_capture: dict[str, Any] | None = None

        self._running = False
        self._stop_event = threading.Event()
        self._poll_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._running:
                return self.get_snapshot()
            self._running = True
            self._stop_event.clear()
            if self._hw is None:
                self._hw = _HardwareSensorReader()
            if self._etw.start():
                self._source_mode = "etw"
                self._etw_error = ""
            else:
                self._source_mode = "dwm"
                self._etw_error = self._etw.last_error
            self._poll_thread = threading.Thread(
                target=self._sensor_loop,
                name="GameEditFpsSensors",
                daemon=True,
            )
            self._poll_thread.start()
        return self.get_snapshot()

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
            self._recording = False
            self._stop_event.set()
            thread = self._poll_thread
            self._poll_thread = None

        self._etw.stop()
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        with self._lock:
            if self._hw is not None:
                self._hw.close()
                self._hw = None
            self._tracks.clear()
            self._source_mode = "idle"

    def _record_etw_frame(
        self,
        pid: int,
        qpc: int,
        qpc_freq: float,
        api_name: str,
        is_dxgi_or_d3d9: bool,
    ) -> None:
        # Lock-free fast reject for GameEdit itself & cached Windows shell/DWM PIDs
        if pid in self._ignored_pids:
            return
        now = time.monotonic()
        with self._lock:
            track = self._tracks.get(pid)
            if track is None:
                name = self._lookup_pid_name(pid)
                if name and name.lower() in _IGNORED_PROCESS_NAMES:
                    if len(self._ignored_pids) > 256:
                        self._ignored_pids = {self._self_pid}
                    self._ignored_pids.add(pid)
                    return
                track = _PidFrameTrack()
                self._tracks[pid] = track

            # Deduplicate DxgKrnl(184) when this PID already emits DXGI/D3D9 Present events
            if is_dxgi_or_d3d9:
                track.dxgi_seen_mono = now
                track.api_name = api_name
            else:
                if (now - track.dxgi_seen_mono) < 2.0:
                    return
                if not track.api_name:
                    track.api_name = api_name

            prev_qpc = track.last_qpc
            track.last_qpc = qpc
            track.last_mono = now
            if prev_qpc > 0 and qpc > prev_qpc:
                dt_ms = ((qpc - prev_qpc) * 1000.0) / qpc_freq
                if 0.2 <= dt_ms <= 2000.0:
                    track.deltas.append(dt_ms)
                    if self._recording and (self._active_pid == 0 or pid == self._active_pid):
                        if len(self._record_frames) < MAX_BENCHMARK_FRAMES:
                            self._record_frames.append(dt_ms)
                            if not self._record_app:
                                self._record_app = self._lookup_pid_name(pid)

    def _lookup_pid_name(self, pid: int) -> str:
        cached = self._pid_names.get(pid)
        if cached is not None:
            return cached
        name = _get_process_name_by_pid(pid)
        if len(self._pid_names) > 256:
            self._pid_names.clear()
        self._pid_names[pid] = name
        return name

    def _poll_dwm_fallback(self) -> None:
        if sys.platform != "win32" or _dwmapi is None:
            return
        info = _DWM_TIMING_INFO()
        info.cbSize = ctypes.sizeof(_DWM_TIMING_INFO)
        if _dwmapi.DwmGetCompositionTimingInfo(None, ctypes.byref(info)) != 0:
            return
        now = time.monotonic()
        frames = int(info.cFramesDisplayed or info.cFrame)
        if self._dwm_prev_ts > 0 and frames > self._dwm_prev_frames:
            dt_total_ms = (now - self._dwm_prev_ts) * 1000.0
            df = frames - self._dwm_prev_frames
            if dt_total_ms > 5.0 and df > 0:
                per_frame_ms = dt_total_ms / df
                if 0.5 <= per_frame_ms <= 500.0:
                    for _ in range(min(df, 20)):
                        self._dwm_deltas.append(per_frame_ms)
                        if self._recording and len(self._record_frames) < MAX_BENCHMARK_FRAMES:
                            self._record_frames.append(per_frame_ms)
        self._dwm_prev_frames = frames
        self._dwm_prev_ts = now

    def _sensor_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            hw = self._hw
            if hw is not None and (now - self._hw_last_poll) >= 0.48:
                try:
                    snap = hw.poll()
                    with self._lock:
                        self._hw_snapshot = snap
                        self._hw_last_poll = now
                except Exception:
                    pass
            is_dwm = self._source_mode == "dwm"
            if is_dwm:
                try:
                    self._poll_dwm_fallback()
                except Exception:
                    pass
            # Prune stale PID tracks (>15s idle)
            with self._lock:
                stale = [pid for pid, tr in self._tracks.items() if (now - tr.last_mono) > 15.0]
                for pid in stale:
                    self._tracks.pop(pid, None)
                    self._pid_names.pop(pid, None)
                    self._ignored_pids.discard(pid)
            # In ETW mode, wake only twice per second (minimal CPU overhead); in DWM mode poll faster for frames
            self._stop_event.wait(0.15 if is_dwm else 0.5)

    def set_preferred_process(self, exe_name: str | None) -> None:
        clean = os.path.basename(str(exe_name or "").strip()).lower()
        with self._lock:
            self._preferred_process = clean

    def has_active_3d_frames(self, pid: int) -> bool:
        """Return True if `pid` has actively presented 3D frames in ETW within the last 2 seconds."""
        if pid <= 4:
            return False
        now = time.monotonic()
        with self._lock:
            tr = self._tracks.get(pid)
            return tr is not None and (now - tr.last_mono) <= 2.2 and len(tr.deltas) >= 4

    def _select_active_track_locked(self, now: float) -> tuple[int, str, str, list[float]]:
        if self._source_mode == "etw":
            # 0. If bound to a specific app, lock telemetry to that process when active
            if self._preferred_process:
                for pid, tr in self._tracks.items():
                    if pid == self._self_pid or (now - tr.last_mono) > 2.0 or len(tr.deltas) < 2:
                        continue
                    name = self._lookup_pid_name(pid)
                    if name.lower() == self._preferred_process:
                        return pid, name, tr.api_name, list(tr.deltas)

            fg_pid = _get_foreground_pid()
            # 1. Prefer active foreground process (if it rendered frames recently and isn't GameEdit itself)
            if fg_pid and fg_pid != self._self_pid:
                tr = self._tracks.get(fg_pid)
                if tr is not None and (now - tr.last_mono) <= 1.8 and len(tr.deltas) >= 2:
                    name = self._lookup_pid_name(fg_pid)
                    if name.lower() not in _IGNORED_PROCESS_NAMES:
                        return fg_pid, name, tr.api_name, list(tr.deltas)

            # 2. Otherwise pick the most active non-system 3D process (e.g. game running in background/borderless)
            best_pid = 0
            best_name = ""
            best_track: _PidFrameTrack | None = None
            best_score = -1
            for pid, tr in self._tracks.items():
                if pid == self._self_pid or (now - tr.last_mono) > 1.8 or len(tr.deltas) < 2:
                    continue
                name = self._lookup_pid_name(pid)
                low = name.lower()
                if low in _IGNORED_PROCESS_NAMES or not name:
                    continue
                score = len(tr.deltas) + (1000 if tr.api_name in ("DXGI", "D3D9") else 0)
                if score > best_score:
                    best_score = score
                    best_pid = pid
                    best_name = name
                    best_track = tr

            if best_track is not None:
                return best_pid, best_name, best_track.api_name, list(best_track.deltas)

            # 3. Last resort: if DWM itself or foreground shell presented, fall back cleanly to 0 FPS Idle
            return 0, "", "ETW", []

        if self._source_mode == "dwm":
            fg_pid = _get_foreground_pid()
            name = self._lookup_pid_name(fg_pid) if fg_pid and fg_pid != self._self_pid else "Desktop"
            return fg_pid, name, "DWM", list(self._dwm_deltas)

        return 0, "", "IDLE", []

    def start_benchmark(self) -> dict[str, Any]:
        with self._lock:
            if not self._running:
                self.start()
            self._recording = True
            self._record_started_ts = time.monotonic()
            self._record_frames = []
            self._record_app = self._active_process or ""
        return self.get_benchmark_status()

    def stop_benchmark(self) -> dict[str, Any]:
        with self._lock:
            self._recording = False
            frames = list(self._record_frames)
            app_name = self._record_app or self._active_process or "GameEditCapture"
            duration = max(0.0, time.monotonic() - self._record_started_ts) if self._record_started_ts > 0 else 0.0

        if len(frames) < 5:
            return {
                "recording": False,
                "captured": False,
                "sample_count": len(frames),
                "duration_sec": round(duration, 1),
                "error": "Слишком мало кадров для отчёта (нужно минимум 5 кадров в игре).",
            }

        csv_text = export_presentmon_csv(frames, app_name=app_name)
        parsed = parse_fps_log(csv_text, filename=f"{app_name}.csv")
        result = {
            "recording": False,
            "captured": True,
            "app_name": app_name,
            "filename": f"{app_name}_{time.strftime('%H%M%S')}.csv",
            "csv": csv_text,
            "summary": parsed,
        }
        with self._lock:
            self._last_capture = result
        return result

    def get_benchmark_status(self) -> dict[str, Any]:
        with self._lock:
            dur = round(max(0.0, time.monotonic() - self._record_started_ts), 1) if self._recording else 0.0
            return {
                "recording": self._recording,
                "sample_count": len(self._record_frames),
                "duration_sec": dur,
                "app_name": self._record_app or self._active_process,
                "has_last_capture": self._last_capture is not None,
            }

    def get_snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            pid, proc_name, api_name, deltas = self._select_active_track_locked(now)
            self._active_pid = pid
            self._active_process = proc_name
            self._active_api = api_name
            hw = dict(self._hw_snapshot)
            rec = self._recording
            rec_count = len(self._record_frames)
            rec_dur = round(max(0.0, now - self._record_started_ts), 1) if rec else 0.0
            source_mode = self._source_mode
            etw_error = self._etw_error

        metrics = compute_fps_metrics(deltas)
        # Last 90 frametimes for live frametime graph
        graph = [round(ft, 2) for ft in deltas[-90:]]

        return {
            "running": self._running,
            "source_mode": source_mode,
            "etw_error": etw_error,
            "pid": pid,
            "process_name": proc_name,
            "api_name": api_name,
            **metrics,
            "frametime_graph": graph,
            "cpu_name": hw.get("cpu_name", ""),
            "cpu_threads": hw.get("cpu_threads", 0),
            "cpu_load_pct": hw.get("cpu_load_pct", 0.0),
            "cpu_max_core_pct": hw.get("cpu_max_core_pct"),
            "cpu_clock_mhz": hw.get("cpu_clock_mhz"),
            "ram_used_gb": hw.get("ram_used_gb", 0.0),
            "ram_total_gb": hw.get("ram_total_gb", 0.0),
            "ram_pct": hw.get("ram_pct", 0.0),
            "commit_used_gb": hw.get("commit_used_gb", 0.0),
            "commit_total_gb": hw.get("commit_total_gb", 0.0),
            "disk_load_pct": hw.get("disk_load_pct"),
            "gpu_name": hw.get("gpu_name", ""),
            "gpu_load_pct": hw.get("gpu_load_pct"),
            "gpu_temp_c": hw.get("gpu_temp_c"),
            "gpu_hotspot_c": hw.get("gpu_hotspot_c"),
            "gpu_clock_mhz": hw.get("gpu_clock_mhz"),
            "gpu_mem_clock_mhz": hw.get("gpu_mem_clock_mhz"),
            "gpu_power_w": hw.get("gpu_power_w"),
            "gpu_fan_pct": hw.get("gpu_fan_pct"),
            "gpu_fan_rpm": hw.get("gpu_fan_rpm"),
            "gpu_voltage_mv": hw.get("gpu_voltage_mv"),
            "vram_used_mb": hw.get("vram_used_mb"),
            "vram_total_mb": hw.get("vram_total_mb"),
            "vram_type": hw.get("vram_type", ""),
            "gpu_vendor": hw.get("gpu_vendor", ""),
            "recording": rec,
            "record_samples": rec_count,
            "record_duration_sec": rec_dur,
            "clock_str": time.strftime("%H:%M:%S"),
        }
