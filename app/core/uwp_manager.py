"""Safe Windows UWP / Appx bloatware scanner and remover.

Queries installed Appx packages via PowerShell (`Get-AppxPackage`) through an injectable
backend protocol so unit tests remain 100% deterministic and never touch the host OS.
Critical Windows system packages, frameworks, codecs, Microsoft Store, and hardware
control panels are strictly protected from removal.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.core.security import resolve_system_binary
from app.core.tweaks_engine import get_process_integrity_level, is_user_admin

UwpFilterMode = Literal["bloatware", "standard", "all"]
UwpTier = Literal["bloatware", "standard", "other"]

_SAFE_PACKAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,200}$")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class InstalledAppx:
    name: str
    package_full_name: str
    version: str = ""
    publisher: str = ""


@dataclass(frozen=True)
class UwpCatalogEntry:
    id: str
    title: str
    package_names: tuple[str, ...]
    tier: Literal["bloatware", "standard"] = "bloatware"
    description: str = ""
    caution: str = ""


# Curated catalog covering all classic Windows bloatware apps (ordered in familiar groups)
# plus optional built-in Windows apps shown when user switches filter from "Только Bloatware".
UWP_CATALOG: tuple[UwpCatalogEntry, ...] = (
    # --- Bloatware (default mode: "Только Bloatware") ---
    UwpCatalogEntry(
        id="windows_mixed_reality",
        title="Windows Mixed Reality",
        package_names=(
            "Microsoft.MixedReality.Portal",
            "Microsoft.Windows.HolographicFirstRun",
        ),
        tier="bloatware",
        description="Портал смешанной реальности VR/MR от Microsoft",
    ),
    UwpCatalogEntry(
        id="mail_calendar",
        title="Люди, Почта, Календарь",
        package_names=("microsoft.windowscommunicationsapps",),
        tier="bloatware",
        description="Встроенные клиенты Почты и Календаря Windows",
    ),
    UwpCatalogEntry(
        id="cortana",
        title="Cortana",
        package_names=("Microsoft.549981C3F5F10",),
        tier="bloatware",
        description="Голосовой ассистент Cortana",
    ),
    UwpCatalogEntry(
        id="solitaire",
        title="Solitaire Collection",
        package_names=("Microsoft.MicrosoftSolitaireCollection",),
        tier="bloatware",
        description="Коллекция карточных игр Microsoft Solitaire",
    ),
    UwpCatalogEntry(
        id="skype",
        title="Skype",
        package_names=("Microsoft.SkypeApp",),
        tier="bloatware",
        description="Предустановленный UWP-клиент Skype",
    ),
    UwpCatalogEntry(
        id="clipchamp",
        title="Clipchamp",
        package_names=("Clipchamp.Clipchamp",),
        tier="bloatware",
        description="Видеоредактор Microsoft Clipchamp",
    ),
    UwpCatalogEntry(
        id="dev_home",
        title="Dev Home",
        package_names=("Microsoft.Windows.DevHome",),
        tier="bloatware",
        description="Панель разработчика Dev Home (фоновая телеметрия и виджеты)",
    ),
    UwpCatalogEntry(
        id="sticky_notes",
        title="Записки",
        package_names=("Microsoft.MicrosoftStickyNotes",),
        tier="bloatware",
        description="Стикеры и заметки на рабочем столе (Sticky Notes)",
    ),
    UwpCatalogEntry(
        id="3d_builder_paint3d",
        title="3D Builder, Paint 3D",
        package_names=(
            "Microsoft.3DBuilder",
            "Microsoft.MSPaint",
            "Microsoft.Microsoft3DViewer",
            "Microsoft.Print3D",
        ),
        tier="bloatware",
        description="Редакторы и просмотрщики 3D-моделей Microsoft",
    ),
    UwpCatalogEntry(
        id="news",
        title="Новости",
        package_names=("Microsoft.BingNews",),
        tier="bloatware",
        description="Лента новостей MSN / Microsoft Start",
    ),
    UwpCatalogEntry(
        id="get_help",
        title="Техническая поддержка",
        package_names=("Microsoft.GetHelp",),
        tier="bloatware",
        description="Приложение справки и поддержки Microsoft Get Help",
    ),
    UwpCatalogEntry(
        id="weather",
        title="Погода",
        package_names=("Microsoft.BingWeather",),
        tier="bloatware",
        description="Приложение прогноза погоды Bing Weather",
    ),
    UwpCatalogEntry(
        id="feedback_hub",
        title="Центр отзывов",
        package_names=("Microsoft.WindowsFeedbackHub",),
        tier="bloatware",
        description="Отправка отзывов и диагностических отчётов в Microsoft",
    ),
    UwpCatalogEntry(
        id="sound_recorder",
        title="Звукозапись",
        package_names=(
            "Microsoft.WindowsSoundRecorder",
            "Microsoft.SoundRecorder",
        ),
        tier="bloatware",
        description="Встроенный диктофон Windows",
    ),
    UwpCatalogEntry(
        id="maps",
        title="Карты",
        package_names=("Microsoft.WindowsMaps",),
        tier="bloatware",
        description="Офлайн-карты Windows Maps",
    ),
    UwpCatalogEntry(
        id="alarms_clock",
        title="Будильники и часы",
        package_names=("Microsoft.WindowsAlarms",),
        tier="bloatware",
        description="Будильники, таймеры и фокус-сессии Windows",
    ),
    UwpCatalogEntry(
        id="onenote",
        title="OneNote",
        package_names=("Microsoft.Office.OneNote",),
        tier="bloatware",
        description="Блокнот OneNote для Windows",
    ),
    UwpCatalogEntry(
        id="outlook",
        title="Outlook",
        package_names=("Microsoft.OutlookForWindows",),
        tier="bloatware",
        description="Новый почтовый клиент Outlook for Windows (WebView)",
    ),
    UwpCatalogEntry(
        id="messaging",
        title="Сообщения",
        package_names=("Microsoft.Messaging", "Microsoft.OneConnect"),
        tier="bloatware",
        description="SMS-сообщения и мобильные планы Windows",
    ),
    UwpCatalogEntry(
        id="power_automate",
        title="Power Automate",
        package_names=("Microsoft.PowerAutomateDesktop",),
        tier="bloatware",
        description="Инструмент автоматизации Microsoft Power Automate",
    ),
    UwpCatalogEntry(
        id="people",
        title="People",
        package_names=("Microsoft.People",),
        tier="bloatware",
        description="Адресная книга и контакты Microsoft People",
    ),
    UwpCatalogEntry(
        id="get_started_tips",
        title="Get Started / Tips",
        package_names=("Microsoft.Getstarted",),
        tier="bloatware",
        description="Советы и приветственный гид по Windows",
    ),
    UwpCatalogEntry(
        id="office_hub",
        title="Microsoft 365 (Office Hub)",
        package_names=("Microsoft.MicrosoftOfficeHub",),
        tier="bloatware",
        description="Промо-хаб подписки Microsoft 365 / Office",
    ),
    UwpCatalogEntry(
        id="bing_extras",
        title="Bing Поиск и сервисы",
        package_names=(
            "Microsoft.BingSearch",
            "Microsoft.BingFinance",
            "Microsoft.BingSports",
            "Microsoft.BingTravel",
            "Microsoft.BingFoodAndDrink",
            "Microsoft.BingHealthAndFitness",
        ),
        tier="bloatware",
        description="Веб-поиск Bing, Финансы и Спорт от MSN",
    ),
    UwpCatalogEntry(
        id="teams",
        title="Microsoft Teams",
        package_names=("MicrosoftTeams", "MSTeams"),
        tier="bloatware",
        description="Чат и видеозвонки Microsoft Teams",
    ),
    UwpCatalogEntry(
        id="copilot",
        title="Microsoft Copilot",
        package_names=("Microsoft.Copilot",),
        tier="bloatware",
        description="Встроенный ИИ-помощник Copilot",
    ),
    UwpCatalogEntry(
        id="todo",
        title="Microsoft To Do",
        package_names=("Microsoft.Todos",),
        tier="bloatware",
        description="Планировщик задач Microsoft To Do",
    ),
    UwpCatalogEntry(
        id="your_phone",
        title="Связь с телефоном (Phone Link)",
        package_names=("Microsoft.YourPhone",),
        tier="bloatware",
        description="Фоновая синхронизация со смартфоном Phone Link",
    ),
    UwpCatalogEntry(
        id="quick_assist",
        title="Быстрая помощь (Quick Assist)",
        package_names=("MicrosoftCorporationII.QuickAssist",),
        tier="bloatware",
        description="Удалённый доступ к экрану Microsoft Quick Assist",
    ),
    UwpCatalogEntry(
        id="family",
        title="Microsoft Family",
        package_names=("MicrosoftCorporationII.MicrosoftFamily",),
        tier="bloatware",
        description="Родительский контроль Microsoft Family Safety",
    ),
    UwpCatalogEntry(
        id="edge_game_assist",
        title="Edge Game Assist",
        package_names=("Microsoft.Edge.GameAssist",),
        tier="bloatware",
        description="Игровой браузерный виджет Edge в Game Bar",
    ),
    UwpCatalogEntry(
        id="spotify_store",
        title="Spotify (Microsoft Store)",
        package_names=("SpotifyAB.SpotifyMusic",),
        tier="bloatware",
        description="Предустановленный промо-пакет Spotify из Store",
    ),
    # --- Standard Windows Apps (shown in "Bloatware + стандартные" and "Все установленные UWP") ---
    UwpCatalogEntry(
        id="xbox_game_bar",
        title="Xbox Game Bar и оверлей",
        package_names=(
            "Microsoft.XboxGamingOverlay",
            "Microsoft.XboxGameOverlay",
            "Microsoft.XboxSpeechToTextOverlay",
        ),
        tier="standard",
        description="Игровая панель Win+G, запись клипов и оверлей Xbox",
        caution="Может требоваться для части игр Xbox / Game Pass",
    ),
    UwpCatalogEntry(
        id="xbox_apps",
        title="Xbox и Gaming App",
        package_names=(
            "Microsoft.GamingApp",
            "Microsoft.XboxApp",
            "Microsoft.Xbox.TCUI",
            "Microsoft.XboxIdentityProvider",
        ),
        tier="standard",
        description="Приложение Xbox, авторизация Xbox Live и TCUI",
        caution="Не удаляйте, если играете в Game Pass, Forza, Sea of Thieves или Minecraft",
    ),
    UwpCatalogEntry(
        id="photos",
        title="Фотографии (Photos)",
        package_names=("Microsoft.Windows.Photos",),
        tier="standard",
        description="Стандартный просмотрщик изображений Windows",
    ),
    UwpCatalogEntry(
        id="camera",
        title="Камера",
        package_names=("Microsoft.WindowsCamera",),
        tier="standard",
        description="Стандартное приложение камеры Windows",
    ),
    UwpCatalogEntry(
        id="media_player",
        title="Медиаплеер (Groove / Media Player)",
        package_names=("Microsoft.ZuneMusic",),
        tier="standard",
        description="Встроенный аудио/видеоплеер Windows",
    ),
    UwpCatalogEntry(
        id="movies_tv",
        title="Кино и ТВ",
        package_names=("Microsoft.ZuneVideo",),
        tier="standard",
        description="Видеоплеер «Кино и ТВ»",
    ),
    UwpCatalogEntry(
        id="paint",
        title="Paint",
        package_names=("Microsoft.Paint",),
        tier="standard",
        description="Графический редактор Paint",
    ),
    UwpCatalogEntry(
        id="snipping_tool",
        title="Ножницы (Snipping Tool)",
        package_names=("Microsoft.ScreenSketch",),
        tier="standard",
        description="Скриншоты Win+Shift+S и запись экрана",
    ),
    UwpCatalogEntry(
        id="calculator",
        title="Калькулятор",
        package_names=("Microsoft.WindowsCalculator",),
        tier="standard",
        description="Стандартный калькулятор Windows",
    ),
    UwpCatalogEntry(
        id="notepad",
        title="Блокнот (Notepad)",
        package_names=("Microsoft.WindowsNotepad",),
        tier="standard",
        description="Системный текстовый редактор Блокнот",
    ),
    UwpCatalogEntry(
        id="widgets",
        title="Виджеты Windows (Web Experience)",
        package_names=("MicrosoftWindows.Client.WebExperience",),
        tier="standard",
        description="Панель новостей и виджетов на панели задач Win 11",
    ),
    UwpCatalogEntry(
        id="whiteboard",
        title="Microsoft Whiteboard",
        package_names=("Microsoft.Whiteboard",),
        tier="standard",
        description="Интерактивная доска Microsoft Whiteboard",
    ),
)

CATALOG_BY_ID: dict[str, UwpCatalogEntry] = {entry.id: entry for entry in UWP_CATALOG}

# Hard-protected OS components, runtimes, codecs, Microsoft Store, and hardware driver apps.
# GameEdit will NEVER list them as removable in "all" mode and refuses to remove them even if requested.
_PROTECTED_PACKAGE_PREFIXES: tuple[str, ...] = (
    "microsoft.windowsstore",
    "microsoft.storepurchaseapp",
    "microsoft.desktopappinstaller",
    "microsoft.winget.source",
    "microsoft.services.store",
    "microsoft.vclibs",
    "microsoft.ui.xaml",
    "microsoft.net.native",
    "microsoft.windowsappruntime",
    "microsoft.directxruntime",
    "microsoft.sechealthui",
    "microsoft.windows.shellexperiencehost",
    "microsoft.windows.startmenuexperiencehost",
    "microsoft.windows.search",
    "microsoft.windows.cloudexperiencehost",
    "microsoft.windows.oobenetwork",
    "microsoft.windows.contentdeliverymanager",
    "microsoft.windows.parentalcontrols",
    "microsoft.windows.apprep",
    "microsoft.windows.assignedaccesslockapp",
    "microsoft.windows.capturepicker",
    "microsoft.windows.narratorquickstart",
    "microsoft.windows.peopleexperiencehost",
    "microsoft.windows.pinningconfirmationdialog",
    "microsoft.windows.secureassessmentbrowser",
    "microsoft.windows.xgpuejectdialog",
    "microsoft.aad.brokerplugin",
    "microsoft.accountscontrol",
    "microsoft.asynctextservice",
    "microsoft.bioenrollment",
    "microsoft.creddialoghost",
    "microsoft.ecapp",
    "microsoft.lockapp",
    "microsoft.microsoftedge",
    "microsoft.microsoftedgewebview",
    "microsoft.win32webviewhost",
    "microsoft.widgetsplatformruntime",
    "microsoft.languageexperiencepack",
    "microsoft.applicationcompatibilityenhancements",
    "microsoft.gamingservices",
    "microsoft.windowsterminal",
    "microsoft.heifimageextension",
    "microsoft.hevcvideoextension",
    "microsoft.vp9videoextensions",
    "microsoft.av1videoextension",
    "microsoft.mpeg2videoextension",
    "microsoft.rawimageextension",
    "microsoft.webpimageextension",
    "microsoft.webmediaextensions",
    "microsoft.avcencodervideoextension",
    "microsoftwindows.client.cbs",
    "microsoftwindows.client.core",
    "microsoftwindows.undockeddevtools",
    "windows.cbs",
    "windows.immersivecontrolpanel",
    "windows.printdialog",
    "1527c705-839a-4832-9118-54d4bd6a0c89",  # FilePicker
    "c5e2524a-ea46-4f67-841f-6a9465d9d515",  # FileExplorer
    "e2a4f912-2574-4a75-9bb0-0d023378592b",  # AppResolverUX
    "f46d4000-fd22-4db4-ac8e-4e1ddde828fe",  # AddSuggestedFoldersToLibraryDialog
    "nvidiacorp.",
    "advancedmicrodevicesinc",
    "appup.intelgraphics",
    "realteksemiconductorcorp.",
    "dolbylaboratories.",
)


def is_protected_package(package_name: str) -> bool:
    """Return True if the Appx package name belongs to critical OS/runtime/driver software."""
    low = (package_name or "").strip().lower()
    if not low:
        return True
    for prefix in _PROTECTED_PACKAGE_PREFIXES:
        if low == prefix or low.startswith(prefix + ".") or low.startswith(prefix):
            return True
    return False


def _encode_ps_command(script: str) -> str:
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def _friendly_name_from_package(pkg_name: str) -> str:
    """Convert raw Appx package identifier into a clean readable display title."""
    cleaned = pkg_name.strip()
    # Strip leading numeric publisher prefix like "47492CenterpointGaming.Foo"
    cleaned = re.sub(r"^\d+", "", cleaned)
    parts = [p for p in cleaned.split(".") if p]
    if len(parts) >= 2 and parts[0].lower() in (
        "microsoft",
        "microsoftcorporationii",
        "microsoftwindows",
        "clipchamp",
        "spotifyab",
    ):
        cleaned = " ".join(parts[1:])
    elif len(parts) >= 2:
        cleaned = f"{parts[-1]} ({parts[0]})"
    # Insert spaces in CamelCase words
    cleaned = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", cleaned)
    cleaned = cleaned.replace("_", " ").strip()
    return cleaned or pkg_name


class UwpBackend(Protocol):
    def list_installed_packages(self) -> list[InstalledAppx]:
        ...

    def remove_package(self, package_full_name: str, *, deprovision_name: str | None = None) -> tuple[bool, str]:
        ...


class PowerShellUwpBackend:
    """Real Windows backend executing Get-AppxPackage / Remove-AppxPackage via System32 PowerShell."""

    @staticmethod
    def _run_ps(script: str, *, timeout: int = 45) -> subprocess.CompletedProcess[str]:
        if sys.platform != "win32":
            raise RuntimeError("Управление UWP-приложениями доступно только в Windows.")
        ps_exe = resolve_system_binary("powershell.exe")
        encoded = _encode_ps_command(script)
        return subprocess.run(
            [
                ps_exe,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )

    def list_installed_packages(self) -> list[InstalledAppx]:
        if sys.platform != "win32":
            return []
        script = (
            "$ProgressPreference = 'SilentlyContinue'\n"
            "$ErrorActionPreference = 'SilentlyContinue'\n"
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
            "$items = @(Get-AppxPackage | Where-Object { -not $_.IsFramework -and -not $_.NonRemovable } "
            "| Select-Object Name, PackageFullName, Version, Publisher)\n"
            "if ($items.Count -eq 0) { '[]' } else { ConvertTo-Json -InputObject $items -Compress -Depth 3 }\n"
        )
        proc = self._run_ps(script, timeout=25)
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        # Strip possible UTF-8 BOM or preamble lines before JSON array/object
        start_idx = raw.find("[")
        obj_idx = raw.find("{")
        if start_idx == -1 or (obj_idx != -1 and obj_idx < start_idx):
            start_idx = obj_idx
        if start_idx > 0:
            raw = raw[start_idx:]
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, dict):
            parsed = [parsed]
        if not isinstance(parsed, list):
            return []

        result: list[InstalledAppx] = []
        seen_full: set[str] = set()
        for row in parsed:
            if not isinstance(row, dict):
                continue
            name = str(row.get("Name") or "").strip()
            full_name = str(row.get("PackageFullName") or "").strip()
            if not name or not full_name:
                continue
            key = full_name.lower()
            if key in seen_full:
                continue
            seen_full.add(key)
            result.append(
                InstalledAppx(
                    name=name,
                    package_full_name=full_name,
                    version=str(row.get("Version") or "").strip(),
                    publisher=str(row.get("Publisher") or "").strip(),
                )
            )
        return result

    def remove_package(self, package_full_name: str, *, deprovision_name: str | None = None) -> tuple[bool, str]:
        if sys.platform != "win32":
            return False, "Удаление UWP-приложений доступно только в Windows."
        full_clean = (package_full_name or "").strip()
        if not _SAFE_PACKAGE_RE.match(full_clean):
            return False, f"Некорректное имя пакета: {full_clean}"

        # Safe single-quoted PowerShell literal (all chars verified by _SAFE_PACKAGE_RE, no quotes possible)
        lines = [
            "$ProgressPreference = 'SilentlyContinue'",
            "$ErrorActionPreference = 'Stop'",
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8",
            f"Remove-AppxPackage -Package '{full_clean}' -ErrorAction Stop",
        ]
        if deprovision_name and _SAFE_PACKAGE_RE.match(deprovision_name.strip()):
            dep_clean = deprovision_name.strip()
            lines.append(
                f"Get-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue "
                f"| Where-Object {{ $_.DisplayName -eq '{dep_clean}' }} "
                f"| Remove-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue | Out-Null"
            )
        script = "\n".join(lines) + "\n"
        try:
            proc = self._run_ps(script, timeout=60)
        except subprocess.TimeoutExpired:
            return False, "Превышено время ожидания удаления пакета."
        except OSError as exc:
            return False, str(exc)

        if proc.returncode == 0:
            return True, ""

        err_text = (proc.stderr or proc.stdout or "").strip()
        first_line = next((ln.strip() for ln in err_text.splitlines() if ln.strip()), "")
        return False, first_line or f"Код возврата PowerShell: {proc.returncode}"


class UwpAppManager:
    """High-level UWP app scanner and safe remover with curated Bloatware / Standard / All views."""

    def __init__(
        self,
        backend: UwpBackend | None = None,
        *,
        admin_override: bool | None = None,
        integrity_override: str | None = None,
    ) -> None:
        self._backend: UwpBackend = backend or PowerShellUwpBackend()
        self._admin_override = admin_override
        self._integrity_override = integrity_override

    @property
    def is_admin(self) -> bool:
        if self._admin_override is not None:
            return self._admin_override
        return is_user_admin()

    @property
    def integrity_level(self) -> str:
        if self._integrity_override is not None:
            return self._integrity_override
        return get_process_integrity_level()

    @property
    def is_low_integrity(self) -> bool:
        return self.integrity_level in ("low", "untrusted")

    def list_apps(self) -> dict[str, Any]:
        installed_raw = self._backend.list_installed_packages()

        # Index installed packages by lowercase Name -> list[InstalledAppx]
        by_name: dict[str, list[InstalledAppx]] = {}
        for pkg in installed_raw:
            by_name.setdefault(pkg.name.lower(), []).append(pkg)

        catalog_pkg_names: set[str] = set()
        items: list[dict[str, Any]] = []

        for entry in UWP_CATALOG:
            matched: list[InstalledAppx] = []
            for p_name in entry.package_names:
                p_low = p_name.lower()
                catalog_pkg_names.add(p_low)
                if p_low in by_name:
                    matched.extend(by_name[p_low])

            # Keep only non-protected packages defensively
            matched = [m for m in matched if not is_protected_package(m.name)]
            is_installed = len(matched) > 0
            items.append(
                {
                    "id": entry.id,
                    "title": entry.title,
                    "tier": entry.tier,
                    "description": entry.description,
                    "caution": entry.caution,
                    "installed": is_installed,
                    "custom": False,
                    "packages": [m.package_full_name for m in matched],
                    "package_names": sorted({m.name for m in matched}),
                    "version": matched[0].version if matched else "",
                }
            )

        # Also surface other non-protected installed UWP apps for the "Все установленные UWP" mode
        other_names = sorted(
            {
                pkg.name
                for pkg in installed_raw
                if pkg.name.lower() not in catalog_pkg_names and not is_protected_package(pkg.name)
            },
            key=lambda s: _friendly_name_from_package(s).lower(),
        )
        for pkg_name in other_names:
            matched = by_name.get(pkg_name.lower(), [])
            if not matched:
                continue
            items.append(
                {
                    "id": f"pkg:{pkg_name}",
                    "title": _friendly_name_from_package(pkg_name),
                    "tier": "other",
                    "description": f"Пакет Windows Store: {pkg_name}",
                    "caution": "",
                    "installed": True,
                    "custom": True,
                    "packages": [m.package_full_name for m in matched],
                    "package_names": [pkg_name],
                    "version": matched[0].version,
                }
            )

        bloat_items = [it for it in items if it["tier"] == "bloatware"]
        installed_bloat_count = sum(1 for it in bloat_items if it["installed"])
        installed_total_count = sum(1 for it in items if it["installed"])

        return {
            "is_admin": self.is_admin,
            "is_low_integrity": self.is_low_integrity,
            "total_catalog_bloat": len(bloat_items),
            "installed_bloat_count": installed_bloat_count,
            "installed_total_count": installed_total_count,
            "items": items,
        }

    def remove_apps(
        self,
        app_ids: list[str],
        *,
        deprovision: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(app_ids, list) or not app_ids:
            raise ValueError("Выберите хотя бы одно UWP-приложение для удаления.")

        clean_ids = list(dict.fromkeys(str(a or "").strip() for a in app_ids if str(a or "").strip()))
        if not clean_ids:
            raise ValueError("Выберите хотя бы одно UWP-приложение для удаления.")

        if self.is_low_integrity:
            raise PermissionError(
                "GameEdit запущен в ограниченном режиме (Low Integrity), поэтому Windows блокирует "
                "удаление UWP-приложений. Установите GameEdit в C:\\Program Files\\GameEdit или "
                "запустите из обычной папки."
            )

        should_deprovision = bool(deprovision) and self.is_admin
        current_state = self.list_apps()
        by_id = {it["id"]: it for it in current_state["items"]}

        removed: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []

        for app_id in clean_ids:
            item = by_id.get(app_id)
            if item is None:
                # Explicitly check if caller tried to pass a raw protected package
                if app_id.startswith("pkg:") and is_protected_package(app_id[4:]):
                    failed.append(
                        {
                            "id": app_id,
                            "title": app_id[4:],
                            "error": "Системный компонент Windows защищён от удаления.",
                        }
                    )
                else:
                    skipped.append({"id": app_id, "title": app_id, "reason": "Приложение не найдено или уже удалено."})
                continue

            if not item["installed"] or not item["packages"]:
                skipped.append(
                    {
                        "id": app_id,
                        "title": item["title"],
                        "reason": "Приложение не установлено.",
                    }
                )
                continue

            pkg_errors: list[str] = []
            removed_pkgs = 0
            for full_name in item["packages"]:
                base_name = full_name.split("_", 1)[0]
                if is_protected_package(base_name):
                    pkg_errors.append("Системный компонент Windows защищён от удаления.")
                    continue
                ok, err = self._backend.remove_package(
                    full_name,
                    deprovision_name=base_name if should_deprovision else None,
                )
                if ok:
                    removed_pkgs += 1
                else:
                    pkg_errors.append(err or "Не удалось удалить пакет.")

            if removed_pkgs > 0 and not pkg_errors:
                removed.append({"id": app_id, "title": item["title"], "packages_removed": removed_pkgs})
            elif removed_pkgs > 0:
                removed.append({"id": app_id, "title": item["title"], "packages_removed": removed_pkgs})
                failed.append({"id": app_id, "title": item["title"], "error": "; ".join(pkg_errors)})
            else:
                failed.append({"id": app_id, "title": item["title"], "error": "; ".join(pkg_errors) or "Ошибка удаления."})

        new_state = self.list_apps()
        if removed and not failed:
            msg = f"Удалено UWP-приложений: {len(removed)}"
        elif removed and failed:
            msg = f"Удалено UWP-приложений: {len(removed)}, ошибок: {len(failed)}"
        elif failed:
            msg = f"Не удалось удалить выбранные приложения ({len(failed)}): {failed[0]['error']}"
        else:
            msg = "Выбранные приложения уже отсутствуют в системе."

        return {
            "removed": removed,
            "removed_count": len(removed),
            "skipped": skipped,
            "failed": failed,
            "failed_count": len(failed),
            "deprovisioned": should_deprovision,
            "message": msg,
            "state": new_state,
        }
