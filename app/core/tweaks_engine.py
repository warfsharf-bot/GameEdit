"""Safe, reversible Windows gaming & system tweaks engine.

All registry operations go through an injectable RegistryBackend so unit tests
can verify read/apply/revert logic without touching the real Windows Registry.
"""

from __future__ import annotations

import ctypes
import functools
from ctypes import wintypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from app.core.security import resolve_system_binary

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

RootHive = Literal["HKCU", "HKLM"]
RegValueType = Literal["REG_DWORD", "REG_SZ"]
TweakCategory = Literal["mouse", "gaming", "system"]


@dataclass(frozen=True)
class RegistryOp:
    hive: RootHive
    subkey: str
    name: str  # "" means the key's (Default) value
    value_type: RegValueType
    enabled_value: Any
    disabled_value: Any  # None means delete value (or key if delete_key_on_disable=True)
    delete_key_on_disable: bool = False


@dataclass(frozen=True)
class TweakDefinition:
    id: str
    title: str
    description: str
    category: TweakCategory
    category_label: str
    requires_admin: bool = False
    requires_reboot: bool = False
    requires_explorer_restart: bool = False
    recommended: bool = True
    kind: Literal["registry", "power_plan"] = "registry"
    ops: tuple[RegistryOp, ...] = field(default_factory=tuple)
    post_apply_hook: str | None = None

    def to_status_dict(self, *, enabled: bool, is_admin: bool) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "category_label": self.category_label,
            "requires_admin": self.requires_admin,
            "requires_reboot": self.requires_reboot,
            "requires_explorer_restart": self.requires_explorer_restart,
            "recommended": self.recommended,
            "enabled": enabled,
            "locked": self.requires_admin and not is_admin,
        }


class RegistryBackend(Protocol):
    def read_value(self, hive: RootHive, subkey: str, name: str) -> tuple[bool, Any]:
        ...

    def key_exists(self, hive: RootHive, subkey: str) -> bool:
        ...

    def write_value(
        self, hive: RootHive, subkey: str, name: str, value_type: RegValueType, value: Any
    ) -> None:
        ...

    def delete_value(self, hive: RootHive, subkey: str, name: str) -> None:
        ...

    def delete_tree(self, hive: RootHive, subkey: str) -> None:
        ...


class WinRegBackend:
    """Real Windows Registry backend via stdlib winreg (64-bit view, minimal required rights)."""

    @staticmethod
    def _wow64() -> int:
        return int(getattr(winreg, "KEY_WOW64_64KEY", 0)) if winreg is not None else 0

    def _hive(self, hive: RootHive) -> int:
        if winreg is None:
            raise RuntimeError("winreg доступен только в Windows.")
        return winreg.HKEY_CURRENT_USER if hive == "HKCU" else winreg.HKEY_LOCAL_MACHINE

    def _type(self, value_type: RegValueType) -> int:
        if winreg is None:
            raise RuntimeError("winreg доступен только в Windows.")
        return winreg.REG_DWORD if value_type == "REG_DWORD" else winreg.REG_SZ

    def read_value(self, hive: RootHive, subkey: str, name: str) -> tuple[bool, Any]:
        if winreg is None:
            return False, None
        try:
            with winreg.OpenKey(self._hive(hive), subkey, 0, winreg.KEY_READ | self._wow64()) as key:
                val, _ = winreg.QueryValueEx(key, name)
                return True, val
        except FileNotFoundError:
            return False, None
        except OSError:
            return False, None

    def key_exists(self, hive: RootHive, subkey: str) -> bool:
        if winreg is None:
            return False
        try:
            with winreg.OpenKey(self._hive(hive), subkey, 0, winreg.KEY_READ | self._wow64()):
                return True
        except OSError:
            return False

    def write_value(
        self, hive: RootHive, subkey: str, name: str, value_type: RegValueType, value: Any
    ) -> None:
        if winreg is None:
            raise RuntimeError("winreg доступен только в Windows.")
        root = self._hive(hive)
        access = winreg.KEY_SET_VALUE | self._wow64()
        # Open existing key first to avoid requesting KEY_CREATE_SUB_KEY on restricted parent keys
        try:
            with winreg.OpenKey(root, subkey, 0, access) as key:
                winreg.SetValueEx(key, name, 0, self._type(value_type), value)
                return
        except FileNotFoundError:
            pass
        with winreg.CreateKeyEx(root, subkey, 0, access) as key:
            winreg.SetValueEx(key, name, 0, self._type(value_type), value)

    def delete_value(self, hive: RootHive, subkey: str, name: str) -> None:
        if winreg is None:
            return
        try:
            with winreg.OpenKey(self._hive(hive), subkey, 0, winreg.KEY_SET_VALUE | self._wow64()) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass

    def delete_tree(self, hive: RootHive, subkey: str) -> None:
        if winreg is None:
            return
        root = self._hive(hive)
        wow64 = self._wow64()
        access = winreg.KEY_READ | winreg.KEY_WRITE | wow64

        def _delete_recursive(path: str) -> None:
            try:
                with winreg.OpenKey(root, path, 0, access) as key:
                    while True:
                        try:
                            child = winreg.EnumKey(key, 0)
                        except OSError:
                            break
                        _delete_recursive(f"{path}\\{child}")
                if hasattr(winreg, "DeleteKeyEx"):
                    winreg.DeleteKeyEx(root, path, wow64, 0)
                else:
                    winreg.DeleteKey(root, path)
            except FileNotFoundError:
                pass

        _delete_recursive(subkey)


# Curated gaming + basic system tweaks catalog
TWEAKS_CATALOG: tuple[TweakDefinition, ...] = (
    # --- Mouse & Input ---
    TweakDefinition(
        id="mouse_no_accel",
        title="Отключить акселерацию мыши",
        description="Отключает «Повышенную точность указателя» Windows (MouseSpeed=0) для стабильной мышечной памяти.",
        category="mouse",
        category_label="Мышь и ввод",
        requires_admin=False,
        recommended=True,
        post_apply_hook="apply_mouse_accel",
        ops=(
            RegistryOp("HKCU", r"Control Panel\Mouse", "MouseSpeed", "REG_SZ", "0", "1"),
            RegistryOp("HKCU", r"Control Panel\Mouse", "MouseThreshold1", "REG_SZ", "0", "6"),
            RegistryOp("HKCU", r"Control Panel\Mouse", "MouseThreshold2", "REG_SZ", "0", "10"),
        ),
    ),
    TweakDefinition(
        id="mouse_sensitivity_1_1",
        title="Скорость мыши Windows 6/11 (1:1)",
        description="Устанавливает нейтральную скорость указателя Windows (10 из 20), исключая программное искажение отсчётов.",
        category="mouse",
        category_label="Мышь и ввод",
        requires_admin=False,
        recommended=True,
        post_apply_hook="apply_mouse_speed",
        ops=(
            RegistryOp("HKCU", r"Control Panel\Mouse", "MouseSensitivity", "REG_SZ", "10", "10"),
        ),
    ),
    TweakDefinition(
        id="disable_sticky_keys",
        title="Отключить залипание клавиш (Shift ×5)",
        description="Убирает системное окно «Залипание клавиш» при частом нажатии Shift во время игры.",
        category="mouse",
        category_label="Мышь и ввод",
        requires_admin=False,
        recommended=True,
        ops=(
            RegistryOp("HKCU", r"Control Panel\Accessibility\StickyKeys", "Flags", "REG_SZ", "506", "510"),
        ),
    ),
    # --- Gaming Performance ---
    TweakDefinition(
        id="game_mode_on",
        title="Игровой режим Windows (Game Mode)",
        description="Приоритезирует ресурсы CPU/GPU для активной игры и подавляет фоновые уведомления Windows Update.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=False,
        recommended=True,
        ops=(
            RegistryOp("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled", "REG_DWORD", 1, 0),
            RegistryOp("HKCU", r"Software\Microsoft\GameBar", "AllowAutoGameMode", "REG_DWORD", 1, 0),
        ),
    ),
    TweakDefinition(
        id="disable_game_dvr",
        title="Отключить фоновую запись Game DVR",
        description="Выключает скрытую запись клипов Xbox Game Bar, снижая задержку ввода и микрофризы в шутерах.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=False,
        recommended=True,
        ops=(
            RegistryOp("HKCU", r"System\GameConfigStore", "GameDVR_Enabled", "REG_DWORD", 0, 1),
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
                "AppCaptureEnabled",
                "REG_DWORD",
                0,
                1,
            ),
        ),
    ),
    TweakDefinition(
        id="power_high_perf",
        title="Схема питания «Высокая производительность»",
        description="Переключает план электропитания Windows на High / Ultimate Performance (откат возвращает «Сбалансированную»).",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=False,
        recommended=True,
        kind="power_plan",
    ),
    TweakDefinition(
        id="hags_enable",
        title="Аппаратное планирование GPU (HAGS)",
        description="Включает Hardware-Accelerated GPU Scheduling для снижения задержки рендера и поддержки DLSS Frame Gen.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=True,
        requires_reboot=True,
        recommended=True,
        ops=(
            RegistryOp(
                "HKLM",
                r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers",
                "HwSchMode",
                "REG_DWORD",
                2,
                1,
            ),
        ),
    ),
    TweakDefinition(
        id="win32_priority_gaming",
        title="Приоритет активного окна (Win32Priority = 0x26)",
        description="Выделяет короткие кванты процессорного времени с повышенным приоритетом для активной игры.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=True,
        recommended=False,
        ops=(
            RegistryOp(
                "HKLM",
                r"SYSTEM\CurrentControlSet\Control\PriorityControl",
                "Win32PrioritySeparation",
                "REG_DWORD",
                38,
                2,
            ),
        ),
    ),
    TweakDefinition(
        id="network_throttling_off",
        title="Снять троттлинг сетевого трафика Windows",
        description="Отключает фоновое ограничение сетевых пакетов (NetworkThrottlingIndex) для более стабильного пинга.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=True,
        requires_reboot=True,
        recommended=True,
        ops=(
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
                "NetworkThrottlingIndex",
                "REG_DWORD",
                0xFFFFFFFF,
                10,
            ),
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
                "SystemResponsiveness",
                "REG_DWORD",
                0,
                20,
            ),
        ),
    ),
    # --- Basic System & Privacy ---
    TweakDefinition(
        id="disable_telemetry",
        title="Ограничить телеметрию и рекламный ID",
        description="Снижает фоновую отправку диагностических данных Windows и отключает рекламный идентификатор.",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=True,
        recommended=True,
        ops=(
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Policies\Microsoft\Windows\DataCollection",
                "AllowTelemetry",
                "REG_DWORD",
                0,
                None,
            ),
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
                "Enabled",
                "REG_DWORD",
                0,
                1,
            ),
        ),
    ),
    TweakDefinition(
        id="disable_bing_search",
        title="Отключить веб-поиск Bing в меню «Пуск»",
        description="Ускоряет поиск в Пуске, убирая сетевые запросы и веб-подсказки Bing.",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=True,
        requires_explorer_restart=True,
        recommended=True,
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Policies\Microsoft\Windows\Explorer",
                "DisableSearchBoxSuggestions",
                "REG_DWORD",
                1,
                None,
            ),
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Windows\CurrentVersion\Search",
                "BingSearchEnabled",
                "REG_DWORD",
                0,
                1,
            ),
        ),
    ),
    TweakDefinition(
        id="disable_transparency",
        title="Отключить прозрачность интерфейса Windows",
        description="Убирает эффекты размытия (Acrylic/Mica) на панели задач и окнах, снижая нагрузку на DWM.",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=False,
        recommended=False,
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                "EnableTransparency",
                "REG_DWORD",
                0,
                1,
            ),
        ),
    ),
    TweakDefinition(
        id="disable_startup_delay",
        title="Убрать задержку автозагрузки программ",
        description="Отключает искусственную 10-секундную паузу Windows при запуске программ из автозагрузки.",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=False,
        recommended=True,
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Serialize",
                "StartupDelayInMSec",
                "REG_DWORD",
                0,
                None,
            ),
        ),
    ),
    TweakDefinition(
        id="show_file_extensions",
        title="Показывать расширения всех файлов",
        description="Отображает .exe, .cfg, .ini и другие расширения файлов в Проводнике Windows.",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=False,
        requires_explorer_restart=True,
        recommended=True,
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
                "HideFileExt",
                "REG_DWORD",
                0,
                1,
            ),
        ),
    ),
    TweakDefinition(
        id="classic_context_menu",
        title="Классическое контекстное меню Windows 11",
        description="Возвращает полное классическое меню ПКМ без пункта «Показать дополнительные параметры».",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=False,
        requires_explorer_restart=True,
        recommended=False,
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32",
                "",
                "REG_SZ",
                "",
                None,
                delete_key_on_disable=True,
            ),
        ),
    ),
)

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE_PERF_GUID = "e9a42b02-d5df-448d-aa00-03f14749eb61"
BALANCED_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"


@functools.lru_cache(maxsize=1)
def get_process_integrity_level() -> str:
    """Return the Windows Mandatory Integrity Level of the current process.

    Returns one of: 'untrusted', 'low', 'medium', 'high', 'system', or 'unknown'.
    A process launched from a Low-Integrity folder (S-1-16-4096) is restricted by Windows
    from writing to Medium/High-integrity registry keys, files, and UIPI hooks even when
    IsUserAnAdmin() returns True.
    """
    if sys.platform != "win32":
        return "medium"
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
        advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return "unknown"
        try:
            needed = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, 25, None, 0, ctypes.byref(needed))
            if needed.value <= 0:
                return "unknown"
            buf = (ctypes.c_byte * needed.value)()
            if not advapi32.GetTokenInformation(token, 25, buf, needed.value, ctypes.byref(needed)):
                return "unknown"
            sid_ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            if not sid_ptr:
                return "unknown"
            count = advapi32.GetSidSubAuthorityCount(sid_ptr)[0]
            if count <= 0:
                return "unknown"
            rid = int(advapi32.GetSidSubAuthority(sid_ptr, count - 1)[0])
            if rid >= 0x4000:
                return "system"
            if rid >= 0x3000:
                return "high"
            if rid >= 0x2000:
                return "medium"
            if rid >= 0x1000:
                return "low"
            return "untrusted"
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return "unknown"


def is_low_integrity_process() -> bool:
    """Return True when Windows forced this process into Low/Untrusted Mandatory Integrity."""
    return get_process_integrity_level() in ("low", "untrusted")


@functools.lru_cache(maxsize=1)
def is_user_admin() -> bool:
    """Check whether the current process has effective Windows Administrator privileges."""
    try:
        if not bool(ctypes.windll.shell32.IsUserAnAdmin()):
            return False
        return not is_low_integrity_process()
    except Exception:
        return False


def _run_hidden(cmd: list[str], timeout: int = 15) -> subprocess.CompletedProcess[str]:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    raw = subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        creationflags=creation_flags,
    )
    encoding = "oem" if sys.platform == "win32" else "utf-8"
    return subprocess.CompletedProcess(
        args=raw.args,
        returncode=raw.returncode,
        stdout=(raw.stdout or b"").decode(encoding, errors="replace"),
        stderr=(raw.stderr or b"").decode(encoding, errors="replace"),
    )


class WindowsTweaksEngine:
    """Reads, applies, and reverts curated Windows tweaks safely."""

    def __init__(
        self,
        registry: RegistryBackend | None = None,
        *,
        admin_override: bool | None = None,
        catalog: tuple[TweakDefinition, ...] = TWEAKS_CATALOG,
        enable_live_hooks: bool = True,
    ) -> None:
        self._reg: RegistryBackend = registry or WinRegBackend()
        self._admin_override = admin_override
        self._catalog = catalog
        self._by_id = {t.id: t for t in catalog}
        self._enable_live_hooks = enable_live_hooks
        self._power_cache: tuple[float, bool] | None = None

    @property
    def integrity_level(self) -> str:
        if self._admin_override is not None:
            return "high" if self._admin_override else "medium"
        return get_process_integrity_level()

    @property
    def is_low_integrity(self) -> bool:
        if self._admin_override is not None:
            return False
        return is_low_integrity_process()

    @property
    def is_admin(self) -> bool:
        if self._admin_override is not None:
            return self._admin_override
        return is_user_admin()

    def _is_power_high_perf_active(self) -> bool:
        now = time.monotonic()
        if self._power_cache is not None and (now - self._power_cache[0]) < 5.0:
            return self._power_cache[1]
        # Fast path (<0.1ms): read ActivePowerScheme directly from Windows Registry instead of spawning powercfg.exe
        try:
            exists, guid_val = self._reg.read_value(
                "HKLM",
                r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes",
                "ActivePowerScheme",
            )
            if exists and isinstance(guid_val, str) and guid_val.strip():
                guid_low = guid_val.strip().lower()
                active = HIGH_PERF_GUID in guid_low or ULTIMATE_PERF_GUID in guid_low
                self._power_cache = (now, active)
                return active
        except Exception:
            pass
        try:
            proc = _run_hidden([resolve_system_binary("powercfg"), "/getactivescheme"], timeout=5)
            out = proc.stdout.lower()
            active = HIGH_PERF_GUID in out or ULTIMATE_PERF_GUID in out
            self._power_cache = (now, active)
            return active
        except Exception:
            return False

    def _set_power_high_perf(self, enabled: bool) -> None:
        powercfg = resolve_system_binary("powercfg")
        if enabled:
            proc = _run_hidden([powercfg, "/list"], timeout=5)
            out = proc.stdout.lower()
            if ULTIMATE_PERF_GUID in out:
                target = ULTIMATE_PERF_GUID
            elif HIGH_PERF_GUID in out:
                target = HIGH_PERF_GUID
            else:
                # Duplicate High Performance scheme if hidden on modern standby devices
                _run_hidden([powercfg, "/duplicatescheme", HIGH_PERF_GUID], timeout=5)
                target = HIGH_PERF_GUID
            res = _run_hidden([powercfg, "/setactive", target], timeout=5)
            if res.returncode != 0:
                raise RuntimeError(
                    "Не удалось активировать схему «Высокая производительность» "
                    "(на ноутбуках с Modern Standby Windows может ограничивать схемы питания)."
                )
        else:
            res = _run_hidden([powercfg, "/setactive", BALANCED_GUID], timeout=5)
            if res.returncode != 0:
                raise RuntimeError("Не удалось вернуть сбалансированную схему питания.")
        self._power_cache = None

    def _run_post_hook(self, hook_name: str | None, enabled: bool) -> None:
        if not self._enable_live_hooks or not hook_name or sys.platform != "win32":
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SystemParametersInfoW.argtypes = [
                wintypes.UINT,
                wintypes.UINT,
                ctypes.c_void_p,
                wintypes.UINT,
            ]
            user32.SystemParametersInfoW.restype = wintypes.BOOL
            spif = 0x01 | 0x02  # SPIF_UPDATEINIFILE | SPIF_SENDCHANGE
            if hook_name == "apply_mouse_accel":
                # SPI_SETMOUSE = 0x0004
                params = (ctypes.c_int * 3)(0, 0, 0) if enabled else (ctypes.c_int * 3)(6, 10, 1)
                user32.SystemParametersInfoW(0x0004, 0, ctypes.byref(params), spif)
            elif hook_name == "apply_mouse_speed":
                # SPI_SETMOUSESPEED = 0x0071, 10 = exact 6/11 notch (pvParam is integer value, not pointer)
                user32.SystemParametersInfoW(0x0071, 0, ctypes.c_void_p(10), spif)
        except Exception:
            pass

    def is_enabled(self, tweak: TweakDefinition) -> bool:
        if tweak.kind == "power_plan":
            return self._is_power_high_perf_active()

        if not tweak.ops:
            return False

        for op in tweak.ops:
            if op.delete_key_on_disable:
                if not self._reg.key_exists(op.hive, op.subkey):
                    return False
                continue
            exists, current = self._reg.read_value(op.hive, op.subkey, op.name)
            if not exists:
                return False
            if op.value_type == "REG_DWORD":
                # Handle unsigned 32-bit comparison (e.g. 0xFFFFFFFF vs -1)
                if (int(current) & 0xFFFFFFFF) != (int(op.enabled_value) & 0xFFFFFFFF):
                    return False
            else:
                if str(current) != str(op.enabled_value):
                    return False
        return True

    def list_tweaks(self) -> list[dict[str, Any]]:
        admin = self.is_admin
        return [
            t.to_status_dict(enabled=self.is_enabled(t), is_admin=admin)
            for t in self._catalog
        ]

    def set_tweak(self, tweak_id: str, enabled: bool) -> dict[str, Any]:
        if tweak_id not in self._by_id:
            raise KeyError(f"Твик '{tweak_id}' не найден.")

        tweak = self._by_id[tweak_id]
        if self.is_low_integrity:
            raise PermissionError(
                "GameEdit запущен из папки с ограниченным уровнем целостности Windows (Low Integrity), "
                "поэтому Windows блокирует запись в реестр. Установите GameEdit в C:\\Program Files\\GameEdit "
                "через установщик GameEdit_Setup или перенесите папку dist\\GameEdit в обычную папку на диске."
            )
        if tweak.requires_admin and not self.is_admin:
            raise PermissionError(
                "Этот твик требует прав администратора. Нажмите «Запустить от администратора» сверху."
            )

        if tweak.kind == "power_plan":
            self._set_power_high_perf(enabled)
        else:
            for op in tweak.ops:
                try:
                    if enabled:
                        self._reg.write_value(
                            op.hive, op.subkey, op.name, op.value_type, op.enabled_value
                        )
                    else:
                        if op.delete_key_on_disable:
                            # Delete parent CLSID key for classic context menu cleanly
                            parent_key = op.subkey.rsplit("\\", 1)[0] if "\\" in op.subkey else op.subkey
                            self._reg.delete_tree(op.hive, parent_key)
                        elif op.disabled_value is None:
                            self._reg.delete_value(op.hive, op.subkey, op.name)
                        else:
                            self._reg.write_value(
                                op.hive, op.subkey, op.name, op.value_type, op.disabled_value
                            )
                except PermissionError as exc:
                    raise PermissionError(
                        f"Нет доступа к реестру ({op.hive}\\{op.subkey}) для «{tweak.title}». "
                        "Убедитесь, что GameEdit запущен от имени администратора и антивирус не блокирует запись."
                    ) from exc
            self._run_post_hook(tweak.post_apply_hook, enabled)

        return tweak.to_status_dict(enabled=self.is_enabled(tweak), is_admin=self.is_admin)

    def apply_gaming_preset(self) -> dict[str, Any]:
        """Apply all recommended tweaks permitted under current privileges."""
        applied: list[str] = []
        skipped_admin: list[str] = []
        errors: list[str] = []

        for tweak in self._catalog:
            if not tweak.recommended:
                continue
            if tweak.requires_admin and not self.is_admin:
                skipped_admin.append(tweak.title)
                continue
            try:
                self.set_tweak(tweak.id, True)
                applied.append(tweak.id)
            except Exception as exc:
                errors.append(f"{tweak.title}: {exc}")

        return {
            "applied_count": len(applied),
            "skipped_admin_count": len(skipped_admin),
            "skipped_admin": skipped_admin,
            "errors": errors,
            "tweaks": self.list_tweaks(),
        }

    def revert_all(self) -> dict[str, Any]:
        """Revert all currently enabled tweaks back to Windows defaults."""
        reverted: list[str] = []
        skipped_admin: list[str] = []
        errors: list[str] = []

        for tweak in self._catalog:
            if not self.is_enabled(tweak):
                continue
            if tweak.requires_admin and not self.is_admin:
                skipped_admin.append(tweak.title)
                continue
            try:
                self.set_tweak(tweak.id, False)
                reverted.append(tweak.id)
            except Exception as exc:
                errors.append(f"{tweak.title}: {exc}")

        return {
            "reverted_count": len(reverted),
            "skipped_admin_count": len(skipped_admin),
            "errors": errors,
            "tweaks": self.list_tweaks(),
        }

    def clean_temp_files(self) -> dict[str, Any]:
        """Safely clean unlocked files in the current user's %TEMP% folder."""
        temp_dir = Path(tempfile.gettempdir())
        removed_files = 0
        freed_bytes = 0
        skipped = 0

        for entry in list(temp_dir.iterdir()):
            try:
                if entry.is_symlink():
                    # Unlink symlink/junction itself without ever descending into target
                    entry.unlink()
                    removed_files += 1
                elif entry.is_file():
                    size = entry.stat().st_size
                    entry.unlink()
                    removed_files += 1
                    freed_bytes += size
                elif entry.is_dir():
                    size = sum(
                        f.stat().st_size
                        for f in entry.rglob("*")
                        if not f.is_symlink() and f.is_file()
                    )
                    shutil.rmtree(entry)
                    removed_files += 1
                    freed_bytes += size
            except OSError:
                skipped += 1

        return {
            "removed_items": removed_files,
            "skipped_locked": skipped,
            "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        }

    def flush_dns(self) -> dict[str, Any]:
        res = _run_hidden([resolve_system_binary("ipconfig"), "/flushdns"], timeout=10)
        if res.returncode != 0:
            raise RuntimeError("Не удалось очистить DNS-кэш.")
        return {"message": "DNS-кэш успешно очищен."}

    def restart_explorer(self) -> dict[str, Any]:
        _run_hidden([resolve_system_binary("taskkill"), "/f", "/im", "explorer.exe"], timeout=10)
        subprocess.Popen([resolve_system_binary("explorer.exe")])
        return {"message": "Проводник Windows перезапущен."}

    def create_restore_point(self) -> dict[str, Any]:
        if not self.is_admin:
            raise PermissionError(
                "Создание точки восстановления требует прав администратора."
            )
        cmd = [
            resolve_system_binary("powershell"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Checkpoint-Computer -Description 'GameEdit Backup' -RestorePointType 'MODIFY_SETTINGS'",
        ]
        res = _run_hidden(cmd, timeout=45)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout or "").strip()
            raise RuntimeError(
                "Не удалось создать точку восстановления. Убедитесь, что «Защита системы» включена для диска C:."
                + (f" ({detail[:140]})" if detail else "")
            )
        return {"message": "Точка восстановления «GameEdit Backup» создана."}

    def elevate_self(self) -> dict[str, Any]:
        """Relaunch GameEdit with Windows UAC elevation."""
        if self.is_admin:
            return {"elevated": False, "message": "Приложение уже запущено от имени администратора."}

        if getattr(sys, "frozen", False):
            executable = sys.executable
            params = ""
        else:
            # Prefer pythonw.exe so no console flashes
            exe_path = Path(sys.executable)
            pythonw = exe_path.with_name("pythonw.exe")
            executable = str(pythonw if pythonw.exists() else exe_path)
            main_script = Path(__file__).resolve().parent.parent.parent / "main.py"
            params = f'"{main_script}"'

        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
        if rc <= 32:
            raise RuntimeError("Запрос прав администратора был отменён пользователем.")
        return {"elevated": True, "message": "Запуск от имени администратора..."}
