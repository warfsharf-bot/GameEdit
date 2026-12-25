"""Safe Windows Startup Manager using native Explorer\\StartupApproved flags.

Never deletes Run entries; toggling an item writes the exact same 12-byte REG_BINARY
approval record used by Windows Task Manager so every change is 100% lossless and reversible.
Critical Windows security entries (e.g. SecurityHealth / Windows Defender) are protected.
"""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

StartupScope = Literal["hkcu_run", "hklm_run", "hklm_run32"]


@dataclass(frozen=True)
class StartupLocation:
    scope: StartupScope
    hive: Literal["HKCU", "HKLM"]
    run_subkey: str
    approved_subkey: str
    requires_admin: bool
    scope_label: str


STARTUP_LOCATIONS: tuple[StartupLocation, ...] = (
    StartupLocation(
        scope="hkcu_run",
        hive="HKCU",
        run_subkey=r"Software\Microsoft\Windows\CurrentVersion\Run",
        approved_subkey=r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
        requires_admin=False,
        scope_label="Пользователь",
    ),
    StartupLocation(
        scope="hklm_run",
        hive="HKLM",
        run_subkey=r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
        approved_subkey=r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run",
        requires_admin=True,
        scope_label="Система (64-bit)",
    ),
    StartupLocation(
        scope="hklm_run32",
        hive="HKLM",
        run_subkey=r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
        approved_subkey=r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run32",
        requires_admin=True,
        scope_label="Система (32-bit)",
    ),
)

LOCATIONS_BY_SCOPE: dict[str, StartupLocation] = {loc.scope: loc for loc in STARTUP_LOCATIONS}

# Critical OS security components that GameEdit refuses to disable
_PROTECTED_TOKENS = (
    "securityhealth",
    "windowsdefender",
    "msascuil",
    "windefend",
    "ctfmon",
)

# Driver / hardware entries marked as System/Driver (caution, still user-controllable except protected)
_DRIVER_TOKENS = (
    "rtkaud",
    "realtek",
    "nvbackend",
    "nvcontainer",
    "igfx",
    "hkcmd",
    "radeon",
    "amdrsserv",
    "synaptics",
    "etdctrl",
    "logi",
    "razer",
    "ghub",
    "steelseries",
    "icue",
    "armoury",
)

# Common background bloatware safe to disable for faster boot & lower idle RAM
_SAFE_DISABLE_HINTS: tuple[tuple[str, str], ...] = (
    ("steam", "Лаунчеры"),
    ("epicgames", "Лаунчеры"),
    ("eadesktop", "Лаунчеры"),
    ("battle.net", "Лаунчеры"),
    ("ubisoft", "Лаунчеры"),
    ("riotclient", "Лаунчеры"),
    ("gog galaxy", "Лаунчеры"),
    ("overwolf", "Лаунчеры"),
    ("discord", "Связь и медиа"),
    ("telegram", "Связь и медиа"),
    ("spotify", "Связь и медиа"),
    ("skype", "Связь и медиа"),
    ("zoom", "Связь и медиа"),
    ("teams", "Связь и медиа"),
    ("medal", "Связь и медиа"),
    ("onedrive", "Облако / Офис"),
    ("dropbox", "Облако / Офис"),
    ("googledrive", "Облако / Офис"),
    ("yandexdisk", "Облако / Офис"),
    ("adobe", "Утилиты"),
    ("ccxprocess", "Утилиты"),
    ("msedge", "Браузеры"),
    ("chrome", "Браузеры"),
    ("opera", "Браузеры"),
    ("yandex", "Браузеры"),
    ("brave", "Браузеры"),
    ("utorrent", "Утилиты"),
    ("qbittorrent", "Утилиты"),
    ("wallpaper", "Утилиты"),
)


class StartupRegistryBackend(Protocol):
    def enum_string_values(self, hive: Literal["HKCU", "HKLM"], subkey: str) -> list[tuple[str, str]]:
        ...

    def read_binary_value(self, hive: Literal["HKCU", "HKLM"], subkey: str, name: str) -> bytes | None:
        ...

    def write_binary_value(self, hive: Literal["HKCU", "HKLM"], subkey: str, name: str, data: bytes) -> None:
        ...


class WinRegStartupBackend:
    """Real Windows Registry backend for Startup Run + StartupApproved keys."""

    @staticmethod
    def _wow64() -> int:
        return int(getattr(winreg, "KEY_WOW64_64KEY", 0)) if winreg is not None else 0

    @staticmethod
    def _hive(hive: Literal["HKCU", "HKLM"]) -> int:
        if winreg is None:
            raise RuntimeError("winreg доступен только в Windows.")
        return winreg.HKEY_CURRENT_USER if hive == "HKCU" else winreg.HKEY_LOCAL_MACHINE

    def enum_string_values(self, hive: Literal["HKCU", "HKLM"], subkey: str) -> list[tuple[str, str]]:
        if winreg is None:
            return []
        items: list[tuple[str, str]] = []
        try:
            with winreg.OpenKey(self._hive(hive), subkey, 0, winreg.KEY_READ | self._wow64()) as key:
                idx = 0
                while True:
                    try:
                        name, val, vtype = winreg.EnumValue(key, idx)
                        idx += 1
                    except OSError:
                        break
                    if name and isinstance(val, str) and vtype in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        items.append((name, val))
        except OSError:
            return []
        return items

    def read_binary_value(self, hive: Literal["HKCU", "HKLM"], subkey: str, name: str) -> bytes | None:
        if winreg is None:
            return None
        try:
            with winreg.OpenKey(self._hive(hive), subkey, 0, winreg.KEY_READ | self._wow64()) as key:
                val, _ = winreg.QueryValueEx(key, name)
                if isinstance(val, (bytes, bytearray)):
                    return bytes(val)
        except OSError:
            return None
        return None

    def write_binary_value(self, hive: Literal["HKCU", "HKLM"], subkey: str, name: str, data: bytes) -> None:
        if winreg is None:
            raise RuntimeError("winreg доступен только в Windows.")
        root = self._hive(hive)
        access = winreg.KEY_SET_VALUE | self._wow64()
        try:
            with winreg.OpenKey(root, subkey, 0, access) as key:
                winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, data)
                return
        except FileNotFoundError:
            pass
        with winreg.CreateKeyEx(root, subkey, 0, access) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, data)


def _decode_approved_enabled(raw: bytes | None) -> bool:
    """Decode Windows StartupApproved 12-byte REG_BINARY flag (even first byte = enabled, odd = disabled)."""
    if not raw:
        return True
    first = raw[0]
    return (first & 1) == 0


def _encode_approved_flag(enabled: bool) -> bytes:
    """Build standard 12-byte Windows StartupApproved REG_BINARY flag."""
    if enabled:
        return b"\x02" + (b"\x00" * 11)
    # Windows FILETIME (100-ns intervals since 1601-01-01)
    filetime = int((time.time() + 11644473600) * 10_000_000)
    return struct.pack("<IQ", 3, filetime)


def _classify_entry(name: str, command: str) -> tuple[str, bool, bool]:
    """Return (category_label, safe_to_disable, protected)."""
    haystack = f"{name} {command}".lower()
    if any(tok in haystack for tok in _PROTECTED_TOKENS):
        return "Защита Windows", False, True
    if any(tok in haystack for tok in _DRIVER_TOKENS):
        return "Драйвер / Периферия", False, False
    for tok, cat in _SAFE_DISABLE_HINTS:
        if tok in haystack:
            return cat, True, False
    return "Программы", False, False


class StartupManager:
    """Lists and safely toggles Windows startup programs via StartupApproved."""

    def __init__(
        self,
        registry: StartupRegistryBackend | None = None,
        *,
        admin_override: bool | None = None,
    ) -> None:
        self._reg: StartupRegistryBackend = registry or WinRegStartupBackend()
        self._admin_override = admin_override

    @property
    def is_admin(self) -> bool:
        if self._admin_override is not None:
            return self._admin_override
        from app.core.tweaks_engine import is_user_admin

        return is_user_admin()

    def list_items(self) -> dict[str, Any]:
        admin = self.is_admin
        items: list[dict[str, Any]] = []
        for loc in STARTUP_LOCATIONS:
            for name, command in self._reg.enum_string_values(loc.hive, loc.run_subkey):
                raw_flag = self._reg.read_binary_value(loc.hive, loc.approved_subkey, name)
                enabled = _decode_approved_enabled(raw_flag)
                category, safe_to_disable, protected = _classify_entry(name, command)
                locked = (loc.requires_admin and not admin) or protected
                items.append(
                    {
                        "id": f"{loc.scope}::{name}",
                        "scope": loc.scope,
                        "scope_label": loc.scope_label,
                        "name": name,
                        "command": command,
                        "category": category,
                        "enabled": enabled,
                        "safe_to_disable": safe_to_disable,
                        "protected": protected,
                        "requires_admin": loc.requires_admin,
                        "locked": locked,
                    }
                )

        # Sort: enabled recommended-to-disable first, then enabled, then disabled
        items.sort(
            key=lambda x: (
                not x["enabled"],
                not x["safe_to_disable"],
                x["protected"],
                x["name"].lower(),
            )
        )
        enabled_count = sum(1 for x in items if x["enabled"])
        safe_enabled_count = sum(1 for x in items if x["enabled"] and x["safe_to_disable"])
        return {
            "is_admin": admin,
            "total_count": len(items),
            "enabled_count": enabled_count,
            "safe_enabled_count": safe_enabled_count,
            "items": items,
        }

    def set_item_enabled(self, scope: str, name: str, enabled: bool) -> dict[str, Any]:
        loc = LOCATIONS_BY_SCOPE.get(str(scope or "").strip())
        if loc is None:
            raise KeyError(f"Неизвестная область автозагрузки: '{scope}'.")
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Имя элемента автозагрузки не указано.")

        entries = dict(self._reg.enum_string_values(loc.hive, loc.run_subkey))
        if clean_name not in entries:
            raise KeyError(f"Элемент автозагрузки '{clean_name}' не найден.")

        _, _, protected = _classify_entry(clean_name, entries[clean_name])
        if protected and not enabled:
            raise PermissionError("Системный компонент защиты Windows защищён от отключения.")

        if loc.requires_admin and not self.is_admin:
            raise PermissionError("Отключение системной автозагрузки требует прав администратора.")

        self._reg.write_binary_value(loc.hive, loc.approved_subkey, clean_name, _encode_approved_flag(bool(enabled)))
        state = self.list_items()
        item = next((x for x in state["items"] if x["scope"] == loc.scope and x["name"] == clean_name), None)
        return {
            "item": item,
            "state": state,
        }
