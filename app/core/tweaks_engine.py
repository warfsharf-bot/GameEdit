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
import stat
import subprocess
import sys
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
TweakCategory = Literal["mouse", "gaming", "network_audio", "system"]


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
    impact: str = ""
    kind: Literal["registry", "power_plan", "directx_flag"] = "registry"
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
            "impact": self.impact,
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
        impact="−Input Lag",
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
        impact="−Input Lag",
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
        impact="Комфорт",
        ops=(
            RegistryOp("HKCU", r"Control Panel\Accessibility\StickyKeys", "Flags", "REG_SZ", "506", "510"),
        ),
    ),
    TweakDefinition(
        id="disable_filter_keys",
        title="Отключить фильтрацию и озвучивание клавиш",
        description="Убирает срабатывание FilterKeys (удержание правого Shift 8 сек) и звуковой сигнал ToggleKeys в игре.",
        category="mouse",
        category_label="Мышь и ввод",
        requires_admin=False,
        recommended=True,
        impact="Комфорт",
        ops=(
            RegistryOp("HKCU", r"Control Panel\Accessibility\Keyboard Response", "Flags", "REG_SZ", "122", "126"),
            RegistryOp("HKCU", r"Control Panel\Accessibility\ToggleKeys", "Flags", "REG_SZ", "58", "62"),
        ),
    ),
    TweakDefinition(
        id="keyboard_fast_response",
        title="Быстрый отклик клавиатуры (Delay 0 / Speed 31)",
        description="Устанавливает минимальную задержку перед повтором и максимальную скорость отклика клавиш (применяется сразу).",
        category="mouse",
        category_label="Мышь и ввод",
        requires_admin=False,
        recommended=True,
        impact="−Input Lag",
        post_apply_hook="apply_keyboard_speed",
        ops=(
            RegistryOp("HKCU", r"Control Panel\Keyboard", "KeyboardDelay", "REG_SZ", "0", "1"),
            RegistryOp("HKCU", r"Control Panel\Keyboard", "KeyboardSpeed", "REG_SZ", "31", "31"),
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
        impact="+FPS",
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
        impact="−Input Lag",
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
        impact="+FPS",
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
        impact="−Input Lag",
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
        id="windowed_game_opt",
        title="Оптимизация для игр в окне (Win 11 Flip Model)",
        description="Включает SwapEffectUpgradeEnable для минимального Input Lag в режиме «Окно без рамки» и поддержки VRR.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=False,
        recommended=True,
        impact="−Input Lag",
        kind="directx_flag",
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\DirectX\UserGpuPreferences",
                "DirectXUserGlobalSettings",
                "REG_SZ",
                "SwapEffectUpgradeEnable=1",
                "SwapEffectUpgradeEnable=0",
            ),
        ),
    ),
    TweakDefinition(
        id="mmcss_games_priority",
        title="Игровой приоритет планировщика MMCSS (Games)",
        description="Настраивает системный профиль Games (GPU Priority = 8, Priority = 6, High) для стабильного фреймтайма.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=True,
        requires_reboot=True,
        recommended=True,
        impact="+FPS",
        ops=(
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games",
                "GPU Priority",
                "REG_DWORD",
                8,
                8,
            ),
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games",
                "Priority",
                "REG_DWORD",
                6,
                2,
            ),
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games",
                "Scheduling Category",
                "REG_SZ",
                "High",
                "Medium",
            ),
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games",
                "SFIO Priority",
                "REG_SZ",
                "High",
                "Normal",
            ),
        ),
    ),
    TweakDefinition(
        id="disable_power_throttling",
        title="Отключить Power Throttling CPU",
        description="Запрещает Windows искусственно снижать частоты процессора ради экономии энергии во время нагрузки.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=True,
        requires_reboot=True,
        recommended=True,
        impact="+FPS",
        ops=(
            RegistryOp(
                "HKLM",
                r"SYSTEM\CurrentControlSet\Control\Power\PowerThrottling",
                "PowerThrottlingOff",
                "REG_DWORD",
                1,
                0,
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
        impact="−Input Lag",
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
        id="disable_mpo",
        title="Отключить MPO (Multi-Plane Overlay)",
        description="Помогает убрать чёрные экраны, мерцание и микрофризы при Alt+Tab на видеокартах NVIDIA/AMD.",
        category="gaming",
        category_label="Игровая производительность",
        requires_admin=True,
        requires_reboot=True,
        recommended=False,
        impact="+FPS",
        ops=(
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Microsoft\Windows\Dwm",
                "OverlayTestMode",
                "REG_DWORD",
                5,
                None,
            ),
        ),
    ),
    # --- Network & Audio ---
    TweakDefinition(
        id="network_throttling_off",
        title="Снять троттлинг сетевого трафика Windows",
        description="Отключает фоновое ограничение сетевых пакетов (NetworkThrottlingIndex) для более стабильного пинга.",
        category="network_audio",
        category_label="Сеть и звук",
        requires_admin=True,
        requires_reboot=True,
        recommended=True,
        impact="−Пинг",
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
    TweakDefinition(
        id="disable_delivery_opt",
        title="Отключить P2P-раздачу обновлений Windows",
        description="Запрещает Windows раздавать обновления другим ПК в фоне (Delivery Optimization), защищая пинг от скачков.",
        category="network_audio",
        category_label="Сеть и звук",
        requires_admin=True,
        recommended=True,
        impact="−Пинг",
        ops=(
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization",
                "DODownloadMode",
                "REG_DWORD",
                0,
                None,
            ),
        ),
    ),
    TweakDefinition(
        id="disable_audio_ducking",
        title="Отключить приглушение звука при звонках",
        description="Windows перестанет снижать громкость шагов в игре на 80% при заходе в Discord, TeamSpeak или голосовой чат.",
        category="network_audio",
        category_label="Сеть и звук",
        requires_admin=False,
        recommended=True,
        impact="Комфорт",
        ops=(
            RegistryOp(
                "HKCU",
                r"Software\Microsoft\Multimedia\Audio",
                "UserDuckingPreference",
                "REG_DWORD",
                3,
                1,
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
        impact="Приватность",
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
        impact="Приватность",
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
        impact="+FPS",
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
        impact="Комфорт",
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
        id="disable_auto_reboot",
        title="Запретить автоперезагрузку Windows Update",
        description="Не даёт Windows автоматически перезагрузить ПК после обновлений, пока вы находитесь за компьютером.",
        category="system",
        category_label="Базовые системные твики",
        requires_admin=True,
        recommended=True,
        impact="Комфорт",
        ops=(
            RegistryOp(
                "HKLM",
                r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU",
                "NoAutoRebootWithLoggedOnUsers",
                "REG_DWORD",
                1,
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
        impact="Комфорт",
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
        impact="Комфорт",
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
    """Low-Integrity restriction mode is disabled; always return False."""
    return False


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
            elif hook_name == "apply_keyboard_speed":
                # SPI_SETKEYBOARDDELAY = 0x0017 (0..3), SPI_SETKEYBOARDSPEED = 0x000B (0..31)
                user32.SystemParametersInfoW(0x0017, 0 if enabled else 1, None, spif)
                user32.SystemParametersInfoW(0x000B, 31, None, spif)
        except Exception:
            pass

    @staticmethod
    def _parse_semicolon_kv(raw: Any) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for chunk in str(raw or "").split(";"):
            part = chunk.strip()
            if not part or "=" not in part:
                continue
            k, v = part.split("=", 1)
            k_s, v_s = k.strip(), v.strip()
            if k_s:
                pairs.append((k_s, v_s))
        return pairs

    def _is_directx_flag_enabled(self, tweak: TweakDefinition) -> bool:
        if not tweak.ops:
            return False
        op = tweak.ops[0]
        exists, current = self._reg.read_value(op.hive, op.subkey, op.name)
        if not exists or not isinstance(current, str):
            return False
        target_k, target_v = str(op.enabled_value).split("=", 1)
        for k, v in self._parse_semicolon_kv(current):
            if k.lower() == target_k.strip().lower():
                return v == target_v.strip()
        return False

    def _set_directx_flag(self, tweak: TweakDefinition, enabled: bool) -> None:
        if not tweak.ops:
            return
        op = tweak.ops[0]
        _, current = self._reg.read_value(op.hive, op.subkey, op.name)
        pairs = self._parse_semicolon_kv(current)
        desired_pair = str(op.enabled_value if enabled else op.disabled_value)
        target_k, target_v = desired_pair.split("=", 1)
        target_k_s, target_v_s = target_k.strip(), target_v.strip()

        updated: list[tuple[str, str]] = []
        found = False
        for k, v in pairs:
            if k.lower() == target_k_s.lower():
                updated.append((target_k_s, target_v_s))
                found = True
            else:
                updated.append((k, v))
        if not found:
            updated.append((target_k_s, target_v_s))

        serialized = ";".join(f"{k}={v}" for k, v in updated) + ";"
        self._reg.write_value(op.hive, op.subkey, op.name, "REG_SZ", serialized)

    def is_enabled(self, tweak: TweakDefinition) -> bool:
        if tweak.kind == "power_plan":
            return self._is_power_high_perf_active()
        if tweak.kind == "directx_flag":
            return self._is_directx_flag_enabled(tweak)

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
        elif tweak.kind == "directx_flag":
            self._set_directx_flag(tweak, enabled)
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
                    if get_process_integrity_level() == "low":
                        raise PermissionError(
                            f"Windows заблокировала запись в реестр ({op.hive}\\{op.subkey}) для «{tweak.title}», "
                            "так как GameEdit запущен из папки с меткой Low Integrity. "
                            "Перенесите или установите GameEdit в обычную папку (например C:\\Program Files\\GameEdit)."
                        ) from exc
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

    @staticmethod
    def _clean_directory_contents(
        root_dir: Path,
        *,
        skip_paths: set[Path] | None = None,
    ) -> tuple[int, int, int, int]:
        """Recursively delete all unlocked files inside root_dir without following symlinks.

        Returns (removed_files, freed_bytes, skipped_locked, permission_denied).
        """
        removed_files = 0
        freed_bytes = 0
        skipped_locked = 0
        permission_denied = 0
        skip = skip_paths or set()

        def _is_skipped(p: Path) -> bool:
            if not skip:
                return False
            try:
                rp = p.resolve()
                return rp in skip
            except OSError:
                return False

        def _unlink_file(path: Path) -> bool:
            nonlocal removed_files, freed_bytes, skipped_locked, permission_denied
            try:
                size = path.stat().st_size if not path.is_symlink() else 0
            except OSError:
                size = 0
            try:
                path.unlink()
                removed_files += 1
                freed_bytes += size
                return True
            except PermissionError as exc:
                # Clear read-only attribute and retry once (common for temp/cache files on Windows)
                winerr = getattr(exc, "winerror", None)
                if winerr not in (32, 33):
                    try:
                        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                        path.unlink()
                        removed_files += 1
                        freed_bytes += size
                        return True
                    except PermissionError:
                        permission_denied += 1
                        skipped_locked += 1
                        return False
                    except OSError:
                        skipped_locked += 1
                        return False
                skipped_locked += 1
                return False
            except OSError:
                skipped_locked += 1
                return False

        def _walk_and_clean(current: Path, is_root: bool) -> None:
            nonlocal removed_files, skipped_locked, permission_denied
            try:
                entries = list(os.scandir(current))
            except PermissionError:
                permission_denied += 1
                skipped_locked += 1
                return
            except OSError:
                skipped_locked += 1
                return

            for entry in entries:
                p = Path(entry.path)
                if _is_skipped(p):
                    skipped_locked += 1
                    continue
                try:
                    if entry.is_symlink():
                        p.unlink()
                        removed_files += 1
                    elif entry.is_dir(follow_symlinks=False):
                        _walk_and_clean(p, is_root=False)
                        try:
                            p.rmdir()
                        except OSError:
                            pass
                    else:
                        _unlink_file(p)
                except PermissionError:
                    permission_denied += 1
                    skipped_locked += 1
                except OSError:
                    skipped_locked += 1

        _walk_and_clean(root_dir, is_root=True)
        return removed_files, freed_bytes, skipped_locked, permission_denied

    def _resolve_safe_temp_dirs(self) -> list[Path]:
        """Resolve verified Windows TEMP directories without ever falling back to CWD."""
        raw_candidates: list[Path] = []
        for env_key in ("TEMP", "TMP"):
            val = os.environ.get(env_key)
            if val:
                raw_candidates.append(Path(val))
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            raw_candidates.append(Path(local_app) / "Temp")
            raw_candidates.append(Path(local_app) / "Temp" / "Low")
        if self.is_admin:
            sys_root = os.environ.get("SystemRoot") or r"C:\Windows"
            raw_candidates.append(Path(sys_root) / "Temp")

        cwd_resolved = Path.cwd().resolve()
        app_file_resolved = Path(__file__).resolve()
        verified: list[Path] = []
        seen: set[Path] = set()

        for cand in raw_candidates:
            try:
                if not cand.exists() or cand.is_symlink() or not cand.is_dir():
                    continue
                res = cand.resolve()
            except OSError:
                continue
            if res in seen:
                continue
            # Safety guards: never clean CWD or any parent of GameEdit itself
            if res == cwd_resolved:
                continue
            if res == app_file_resolved or res in app_file_resolved.parents:
                continue
            name_low = res.name.lower()
            parent_low = res.parent.name.lower() if res.parent else ""
            if name_low not in ("temp", "tmp") and not (name_low == "low" and parent_low in ("temp", "tmp")):
                continue
            seen.add(res)
            verified.append(res)

        return verified

    def clean_temp_files(self, *, roots: list[Path] | None = None) -> dict[str, Any]:
        """Safely clean unlocked files in verified Windows TEMP folders (recursive, file-by-file)."""
        targets = list(roots) if roots is not None else self._resolve_safe_temp_dirs()
        skip_paths: set[Path] = set()
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            try:
                skip_paths.add(Path(meipass).resolve())
            except OSError:
                pass

        removed_files = 0
        freed_bytes = 0
        skipped = 0
        perm_denied = 0

        for folder in targets:
            if not folder.exists() or not folder.is_dir():
                continue
            r, b, s, pd = self._clean_directory_contents(folder, skip_paths=skip_paths)
            removed_files += r
            freed_bytes += b
            skipped += s
            perm_denied += pd

        freed_mb = round(freed_bytes / (1024 * 1024), 2)
        low_integrity_blocked = (
            removed_files == 0
            and perm_denied > 0
            and roots is None
            and get_process_integrity_level() == "low"
        )

        if removed_files > 0:
            extra = f" · занято программами: {skipped}" if skipped > 0 else ""
            message = f"Очищено {freed_mb} МБ (удалено файлов: {removed_files}){extra}"
        elif low_integrity_blocked:
            message = (
                "Windows заблокировала доступ к папке TEMP, так как GameEdit запущен из папки Low Integrity. "
                "Установите GameEdit в C:\\Program Files\\GameEdit или перенесите в обычную папку."
            )
        elif skipped > 0:
            message = f"Все оставшиеся файлы в TEMP сейчас используются открытыми программами (пропущено: {skipped})."
        else:
            message = "Папка TEMP уже чиста."

        return {
            "removed_items": removed_files,
            "skipped_locked": skipped,
            "permission_denied": perm_denied,
            "freed_mb": freed_mb,
            "message": message,
        }

    def flush_dns(self) -> dict[str, Any]:
        res = _run_hidden([resolve_system_binary("ipconfig"), "/flushdns"], timeout=10)
        if res.returncode != 0:
            raise RuntimeError("Не удалось очистить DNS-кэш.")
        return {"message": "DNS-кэш успешно очищен."}

    def clean_shader_cache(self, *, roots: list[Path] | None = None) -> dict[str, Any]:
        """Safely clean unlocked GPU shader cache files (NVIDIA / AMD / DirectX / Intel)."""
        if roots is None:
            local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
            candidates = [
                local_app / "NVIDIA" / "DXCache",
                local_app / "NVIDIA" / "GLCache",
                local_app / "D3DSCache",
                local_app / "AMD" / "DxCache",
                local_app / "AMD" / "GLCache",
                local_app / "Intel" / "ShaderCache",
            ]
        else:
            candidates = list(roots)

        removed_files = 0
        freed_bytes = 0
        skipped = 0
        perm_denied = 0
        cleaned_dirs: list[str] = []

        for folder in candidates:
            if not folder.exists() or not folder.is_dir():
                continue
            r, b, s, pd = self._clean_directory_contents(folder)
            removed_files += r
            freed_bytes += b
            skipped += s
            perm_denied += pd
            if r > 0:
                cleaned_dirs.append(folder.name)

        freed_mb = round(freed_bytes / (1024 * 1024), 2)
        low_integrity_blocked = (
            removed_files == 0
            and perm_denied > 0
            and roots is None
            and get_process_integrity_level() == "low"
        )
        if removed_files > 0:
            message = f"Кэш шейдеров GPU очищен: {freed_mb} МБ (файлов: {removed_files})"
        elif low_integrity_blocked:
            message = (
                "Windows заблокировала доступ к кэшу шейдеров (Low Integrity). "
                "Запустите установленный GameEdit из C:\\Program Files\\GameEdit."
            )
        elif skipped > 0:
            message = f"Файлы кэша шейдеров сейчас используются системой (пропущено: {skipped})."
        else:
            message = "Кэш шейдеров GPU уже чист."

        return {
            "removed_items": removed_files,
            "skipped_locked": skipped,
            "permission_denied": perm_denied,
            "freed_mb": freed_mb,
            "cleaned_dirs": cleaned_dirs,
            "message": message,
        }

    def reset_network_stack(self) -> dict[str, Any]:
        """Flush DNS cache and reset Windows Winsock catalog (requires Administrator)."""
        if not self.is_admin:
            raise PermissionError("Сброс сетевого стека требует прав администратора.")
        _run_hidden([resolve_system_binary("ipconfig"), "/flushdns"], timeout=10)
        res = _run_hidden([resolve_system_binary("netsh"), "winsock", "reset"], timeout=15)
        if res.returncode != 0:
            raise RuntimeError("Не удалось выполнить сброс сетевого стека Winsock.")
        return {
            "message": "Сетевой стек (DNS + Winsock) сброшен. Рекомендуется перезагрузить ПК.",
            "requires_reboot": True,
        }

    @staticmethod
    def _read_display_refresh_info() -> dict[str, int] | None:
        """Read current primary monitor resolution, active Hz, and max supported Hz at that resolution."""
        if sys.platform != "win32":
            return None
        try:
            class _DEVMODEW(ctypes.Structure):
                _fields_ = [
                    ("dmDeviceName", wintypes.WCHAR * 32),
                    ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD),
                    ("dmSize", wintypes.WORD),
                    ("dmDriverExtra", wintypes.WORD),
                    ("dmFields", wintypes.DWORD),
                    ("dmPositionX", wintypes.LONG),
                    ("dmPositionY", wintypes.LONG),
                    ("dmDisplayOrientation", wintypes.DWORD),
                    ("dmDisplayFixedOutput", wintypes.DWORD),
                    ("dmColor", ctypes.c_short),
                    ("dmDuplex", ctypes.c_short),
                    ("dmYResolution", ctypes.c_short),
                    ("dmTTOption", ctypes.c_short),
                    ("dmCollate", ctypes.c_short),
                    ("dmFormName", wintypes.WCHAR * 32),
                    ("dmLogPixels", wintypes.WORD),
                    ("dmBitsPerPel", wintypes.DWORD),
                    ("dmPelsWidth", wintypes.DWORD),
                    ("dmPelsHeight", wintypes.DWORD),
                    ("dmDisplayFlags", wintypes.DWORD),
                    ("dmDisplayFrequency", wintypes.DWORD),
                    ("dmICMMethod", wintypes.DWORD),
                    ("dmICMIntent", wintypes.DWORD),
                    ("dmMediaType", wintypes.DWORD),
                    ("dmDitherType", wintypes.DWORD),
                    ("dmReserved1", wintypes.DWORD),
                    ("dmReserved2", wintypes.DWORD),
                    ("dmPanningWidth", wintypes.DWORD),
                    ("dmPanningHeight", wintypes.DWORD),
                ]

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.EnumDisplaySettingsW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                ctypes.POINTER(_DEVMODEW),
            ]
            user32.EnumDisplaySettingsW.restype = wintypes.BOOL

            cur = _DEVMODEW()
            cur.dmSize = ctypes.sizeof(_DEVMODEW)
            ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
            if not user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(cur)):
                return None

            cur_w = int(cur.dmPelsWidth)
            cur_h = int(cur.dmPelsHeight)
            cur_hz = int(cur.dmDisplayFrequency)
            max_hz = cur_hz

            mode = _DEVMODEW()
            mode.dmSize = ctypes.sizeof(_DEVMODEW)
            idx = 0
            while idx < 512 and user32.EnumDisplaySettingsW(None, idx, ctypes.byref(mode)):
                if int(mode.dmPelsWidth) == cur_w and int(mode.dmPelsHeight) == cur_h:
                    hz = int(mode.dmDisplayFrequency)
                    if hz > max_hz:
                        max_hz = hz
                idx += 1

            return {"width": cur_w, "height": cur_h, "current_hz": cur_hz, "max_hz": max_hz}
        except Exception:
            return None

    @staticmethod
    def _read_ram_info() -> dict[str, Any] | None:
        if sys.platform != "win32":
            return None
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

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
            k32.GlobalMemoryStatusEx.restype = wintypes.BOOL
            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if not k32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return None
            total_gb = round(st.ullTotalPhys / (1024**3), 1)
            avail_gb = round(st.ullAvailPhys / (1024**3), 1)
            return {
                "total_gb": total_gb,
                "avail_gb": avail_gb,
                "used_pct": int(st.dwMemoryLoad),
            }
        except Exception:
            return None

    @staticmethod
    def _read_system_disk_info() -> dict[str, Any] | None:
        try:
            drive = os.environ.get("SystemDrive", "C:") + os.sep
            usage = shutil.disk_usage(drive)
            total_gb = round(usage.total / (1024**3), 1)
            free_gb = round(usage.free / (1024**3), 1)
            free_pct = round((usage.free / usage.total) * 100, 1) if usage.total > 0 else 0.0
            return {
                "drive": drive.rstrip("\\/"),
                "total_gb": total_gb,
                "free_gb": free_gb,
                "free_pct": free_pct,
            }
        except Exception:
            return None

    def get_preflight_diagnostics(
        self,
        *,
        display_info: dict[str, int] | None = None,
        ram_info: dict[str, Any] | None = None,
        disk_info: dict[str, Any] | None = None,
        running_games: list[str] | None = None,
    ) -> dict[str, Any]:
        """Fast Pre-Flight PC readiness scan detecting silent FPS / latency killers."""
        from app.core.game_watcher import WATCHED_GAME_LABELS, detect_running_games

        if running_games is not None:
            detected_games = [str(g).strip().lower() for g in running_games if str(g).strip()]
        elif self._enable_live_hooks:
            detected_games = detect_running_games()
        else:
            detected_games = []
        running_games_meta = [
            {"id": gid, "name": WATCHED_GAME_LABELS.get(gid, gid)}
            for gid in detected_games
        ]
        games_label = ", ".join(item["name"] for item in running_games_meta)

        checks: list[dict[str, Any]] = []

        # 1. Monitor refresh rate check
        disp = display_info if display_info is not None else self._read_display_refresh_info()
        if disp and disp.get("current_hz"):
            cur_hz = int(disp["current_hz"])
            max_hz = int(disp.get("max_hz") or cur_hz)
            res_str = f"{disp.get('width', 0)}×{disp.get('height', 0)}"
            if max_hz > cur_hz + 10:
                checks.append(
                    {
                        "id": "display_hz",
                        "title": "Частота монитора",
                        "status": "warn",
                        "value": f"{cur_hz} Гц (доступно {max_hz} Гц)",
                        "detail": f"Монитор ({res_str}) работает ниже максимума. Откройте «Параметры экрана → Расширенные параметры дисплея» и выберите {max_hz} Гц.",
                        "fix_action": None,
                    }
                )
            else:
                checks.append(
                    {
                        "id": "display_hz",
                        "title": "Частота монитора",
                        "status": "ok",
                        "value": f"{cur_hz} Гц ({res_str})",
                        "detail": "Монитор работает на максимальной поддерживаемой герцовке.",
                        "fix_action": None,
                    }
                )

        # 2. RAM pressure check (aware of currently running games)
        ram = ram_info if ram_info is not None else self._read_ram_info()
        if ram:
            used_pct = int(ram["used_pct"])
            avail_gb = float(ram["avail_gb"])
            total_gb = float(ram["total_gb"])
            if running_games_meta:
                if used_pct >= 95 or avail_gb < 0.8:
                    checks.append(
                        {
                            "id": "ram_usage",
                            "title": "Оперативная память (RAM)",
                            "status": "warn",
                            "value": f"Занято {used_pct}% (свободно {avail_gb} / {total_gb} ГБ)",
                            "detail": f"Сейчас запущена игра ({games_label}), свободной ОЗУ осталось критически мало. Закройте лишние фоновые программы в «Игровом бусте».",
                            "fix_action": "open_boost",
                        }
                    )
                elif used_pct >= 75 or avail_gb < 3.0:
                    checks.append(
                        {
                            "id": "ram_usage",
                            "title": "Оперативная память (RAM)",
                            "status": "ok",
                            "value": f"Занято {used_pct}% (свободно {avail_gb} / {total_gb} ГБ)",
                            "detail": f"Сейчас запущена игра: {games_label} — повышенная загрузка ОЗУ ожидаема во время игры.",
                            "fix_action": None,
                        }
                    )
                else:
                    checks.append(
                        {
                            "id": "ram_usage",
                            "title": "Оперативная память (RAM)",
                            "status": "ok",
                            "value": f"Свободно {avail_gb} / {total_gb} ГБ ({used_pct}%)",
                            "detail": f"Сейчас запущена игра: {games_label}. Свободной оперативной памяти достаточно.",
                            "fix_action": None,
                        }
                    )
            elif used_pct >= 75 or avail_gb < 3.0:
                checks.append(
                    {
                        "id": "ram_usage",
                        "title": "Оперативная память (RAM)",
                        "status": "warn",
                        "value": f"Занято {used_pct}% (свободно {avail_gb} / {total_gb} ГБ)",
                        "detail": "Высокая загрузка ОЗУ перед запуском игры может вызвать фризы. Запустите «Игровой буст».",
                        "fix_action": "open_boost",
                    }
                )
            else:
                checks.append(
                    {
                        "id": "ram_usage",
                        "title": "Оперативная память (RAM)",
                        "status": "ok",
                        "value": f"Свободно {avail_gb} / {total_gb} ГБ ({used_pct}%)",
                        "detail": "Достаточно свободной оперативной памяти для стабильного фреймтайма.",
                        "fix_action": None,
                    }
                )

        # 3. System SSD free space check
        disk = disk_info if disk_info is not None else self._read_system_disk_info()
        if disk:
            free_gb = float(disk["free_gb"])
            free_pct = float(disk["free_pct"])
            if free_gb < 20.0 or free_pct < 12.0:
                checks.append(
                    {
                        "id": "disk_space",
                        "title": f"Системный диск ({disk['drive']})",
                        "status": "warn",
                        "value": f"Свободно {free_gb} ГБ ({free_pct}%)",
                        "detail": "Мало свободного места на диске замедляет SSD и файл подкачки. Очистите TEMP и кэш шейдеров.",
                        "fix_action": "clean_temp",
                    }
                )
            else:
                checks.append(
                    {
                        "id": "disk_space",
                        "title": f"Системный диск ({disk['drive']})",
                        "status": "ok",
                        "value": f"Свободно {free_gb} ГБ ({free_pct}%)",
                        "detail": "Запаса места на системном диске достаточно для кэша и файла подкачки.",
                        "fix_action": None,
                    }
                )

        # 4. Core gaming tweaks readiness (mouse accel, Game DVR, Game Mode, Power Plan)
        core_ids = ("mouse_no_accel", "disable_game_dvr", "game_mode_on", "power_high_perf")
        missing_core = [
            self._by_id[tid].title
            for tid in core_ids
            if tid in self._by_id and not self.is_enabled(self._by_id[tid])
        ]
        if missing_core:
            checks.append(
                {
                    "id": "core_tweaks",
                    "title": "Базовые игровые твики",
                    "status": "warn",
                    "value": f"Не включено: {len(missing_core)} из {len(core_ids)}",
                    "detail": "Рекомендуется включить: " + ", ".join(missing_core[:3]) + ("..." if len(missing_core) > 3 else "."),
                    "fix_action": "apply_preset",
                }
            )
        else:
            checks.append(
                {
                    "id": "core_tweaks",
                    "title": "Базовые игровые твики",
                    "status": "ok",
                    "value": "4 / 4 активны",
                    "detail": "Мышь 1:1 без акселерации, Game Mode, отключение Game DVR и высокая производительность включены.",
                    "fix_action": None,
                }
            )

        ok_count = sum(1 for c in checks if c["status"] == "ok")
        total = len(checks)
        score = round((ok_count / total) * 100) if total else 100
        return {
            "score": score,
            "ok_count": ok_count,
            "warn_count": total - ok_count,
            "total": total,
            "running_games": running_games_meta,
            "checks": checks,
        }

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
            params = subprocess.list2cmdline(["--no-elevate"])
        else:
            # Prefer pythonw.exe so no console flashes
            exe_path = Path(sys.executable)
            pythonw = exe_path.with_name("pythonw.exe")
            executable = str(pythonw if pythonw.exists() else exe_path)
            main_script = Path(__file__).resolve().parent.parent.parent / "main.py"
            params = subprocess.list2cmdline([str(main_script), "--no-elevate"])

        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
        if rc <= 32:
            raise RuntimeError("Запрос прав администратора был отменён пользователем.")
        return {"elevated": True, "message": "Запуск от имени администратора..."}
