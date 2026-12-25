"""PC Gaming Readiness & Bottleneck Checklist (pure Win32/Registry, zero Ring-0 drivers)."""

from __future__ import annotations

import sys
from typing import Any, Callable

from app.core.game_watcher import list_running_process_names
from app.core.hardware_profiler import HardwareProfilerService
from app.core.tweaks_engine import WindowsTweaksEngine

# Running background apps known to inject overlays that can impact 1% Low frametimes
_OVERLAY_PROCESSES: dict[str, tuple[str, str]] = {
    "overwolf.exe": ("Overwolf", "Тяжёлый оверлей часто снижает 1% Low на 5–12%."),
    "overwolfbrowser.exe": ("Overwolf Browser", "Браузерный процесс Overwolf в фоне."),
    "gamebar.exe": ("Xbox Game Bar", "Оверлей записи Windows Game Bar активен."),
    "nvidia share.exe": ("NVIDIA Overlay / ShadowPlay", "Мгновенный повтор может отнимать 3–7% FPS на 4–8 ГБ GPU."),
    "nvidia overlay.exe": ("NVIDIA App Overlay", "Оверлей NVIDIA App активен в фоне."),
    "discord.exe": ("Discord", "Убедитесь, что внутриигровой оверлей и аппаратное ускорение отключены при просадках."),
    "rtss.exe": ("RivaTuner (RTSS)", "Оверлей мониторинга активен (обычно лёгкий, но иногда конфликтует с античитами)."),
}


def _read_reg_value(hive_name: str, subkey: str, value_name: str) -> Any:
    if sys.platform != "win32":  # pragma: no cover
        return None
    import winreg

    hives = {
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
    }
    hive = hives.get(hive_name)
    if hive is None:
        return None
    try:
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return val
    except OSError:
        return None


def run_system_checklist(
    *,
    hardware_profile: dict[str, Any] | None = None,
    hardware_service: HardwareProfilerService | None = None,
    tweaks_engine: WindowsTweaksEngine | None = None,
    reg_reader: Callable[[str, str, str], Any] | None = None,
    process_lister: Callable[[], set[str]] | None = None,
    display_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate key BIOS/Windows/Mouse/Overlay settings that silently hurt FPS or input lag."""
    read_reg = reg_reader or _read_reg_value
    hw = hardware_profile
    if hw is None and hardware_service is not None:
        hw = hardware_service.get_profile()
    hw = hw or {}

    checks: list[dict[str, Any]] = []

    # 1. RAM Channel Mode & XMP/EXPO
    ram = hw.get("ram") or {}
    ch_mode = str(ram.get("channel_mode") or "").strip().lower()
    ch_label = str(ram.get("channel_label") or ("Одноканальный" if ch_mode.startswith("single") else "Двухканальный" if ch_mode.startswith("dual") else ram.get("channel_mode") or "RAM"))
    speed_mhz = int(ram.get("configured_mhz") or ram.get("speed_mhz") or ram.get("rated_mhz") or 0)
    mem_type = str(ram.get("ddr_type") or ram.get("memory_type") or "")
    total_gb = float(ram.get("total_gb") or 0)
    xmp_status = str(ram.get("xmp_status") or "").strip().lower()
    xmp_disabled = bool(ram.get("xmp_likely_disabled")) or xmp_status in ("disabled", "off", "jedec_below_rated")
    if ch_mode.startswith("single"):
        checks.append(
            {
                "id": "ram_channel",
                "category": "Память (BIOS)",
                "title": "Режим работы ОЗУ (Dual Channel)",
                "status": "warn",
                "value": f"Single Channel · {total_gb:.0f} ГБ" + (f" @ {speed_mhz} МТ/с" if speed_mhz else ""),
                "detail": "Память работает в одноканальном режиме — в CPU-зависимых играх это режет 1% Low на 15–30%. Установите 2 планки в слоты A2/B2.",
                "fix_hint": "Добавьте вторую планку ОЗУ или переставьте модули в слоты A2 + B2 по схеме материнской платы.",
                "fix_action": "open_upgrade",
            }
        )
    elif xmp_disabled:
        checks.append(
            {
                "id": "ram_channel",
                "category": "Память (BIOS)",
                "title": "Профиль XMP / EXPO в BIOS",
                "status": "warn",
                "value": f"{mem_type or 'RAM'} {speed_mhz} МТ/с (базовая JEDEC)",
                "detail": "Оперативная память работает на заниженной базовой частоте. Включение XMP / DOCP / EXPO в BIOS заметно поднимает 1% Low без покупки деталей.",
                "fix_hint": "Перезагрузите ПК → BIOS (Del/F2) → включите XMP / DOCP / EXPO Profile 1.",
                "fix_action": "open_upgrade",
            }
        )
    elif total_gb > 0:
        checks.append(
            {
                "id": "ram_channel",
                "category": "Память (BIOS)",
                "title": "ОЗУ: Dual Channel и частота",
                "status": "ok",
                "value": f"{ch_label} · {total_gb:.1f} ГБ" + (f" · {mem_type} {speed_mhz} МТ/с" if speed_mhz else ""),
                "detail": "Оперативная память работает в оптимальном многоканальном режиме с нормальной частотой.",
                "fix_hint": "",
                "fix_action": None,
            }
        )

    # 2. Monitor Refresh Rate
    disp = display_info
    if disp is None and tweaks_engine is not None:
        disp = tweaks_engine._read_display_refresh_info()
    if not disp and isinstance(hw.get("display"), dict):
        d = hw["display"]
        disp = {
            "width": d.get("width", 0),
            "height": d.get("height", 0),
            "current_hz": d.get("refresh_hz", 0),
            "max_hz": d.get("max_refresh_hz") or d.get("refresh_hz", 0),
        }
    if disp and int(disp.get("current_hz") or 0) > 0:
        cur_hz = int(disp["current_hz"])
        max_hz = int(disp.get("max_hz") or cur_hz)
        res = f"{disp.get('width', 0)}×{disp.get('height', 0)}"
        if max_hz > cur_hz + 10:
            checks.append(
                {
                    "id": "monitor_hz",
                    "category": "Монитор",
                    "title": "Герцовка монитора",
                    "status": "warn",
                    "value": f"{cur_hz} Гц вместо {max_hz} Гц",
                    "detail": f"Дисплей ({res}) ограничен на {cur_hz} Гц при поддержке {max_hz} Гц.",
                    "fix_hint": f"Параметры Windows → Система → Дисплей → Расширенные параметры дисплея → выберите {max_hz} Гц.",
                    "fix_action": None,
                }
            )
        else:
            checks.append(
                {
                    "id": "monitor_hz",
                    "category": "Монитор",
                    "title": "Герцовка монитора",
                    "status": "ok",
                    "value": f"{cur_hz} Гц ({res})",
                    "detail": "Выставлена максимальная поддерживаемая частота обновления монитора.",
                    "fix_hint": "",
                    "fix_action": None,
                }
            )

    # 3. Windows Mouse Precision & 6/11 Speed
    mouse_speed = str(read_reg("HKCU", r"Control Panel\Mouse", "MouseSpeed") or "")
    mouse_sens = str(read_reg("HKCU", r"Control Panel\Mouse", "MouseSensitivity") or "")
    accel_on = mouse_speed not in ("", "0")
    sens_ok = mouse_sens in ("", "10")
    if accel_on or not sens_ok:
        issues = []
        if accel_on:
            issues.append("включена акселерация Windows")
        if not sens_ok:
            issues.append(f"скорость указателя {mouse_sens}/20 вместо 10 (6/11)")
        checks.append(
            {
                "id": "mouse_precision",
                "category": "Мышь (1:1 Raw)",
                "title": "Точность и скорость указателя Windows",
                "status": "warn",
                "value": "; ".join(issues),
                "detail": "Для стабильной мышечной памяти в шутерах рекомендуется отключить «Повышенную точность указателя» и держать ползунок скорости на 6/11 (значение 10).",
                "fix_hint": "Можно отключить акселерацию в 1 клик твиком «Мышь 1:1 (без акселерации)» на вкладке Оптимизация системы.",
                "fix_action": "apply_mouse_tweak",
            }
        )
    else:
        checks.append(
            {
                "id": "mouse_precision",
                "category": "Мышь (1:1 Raw)",
                "title": "Точность и скорость указателя Windows",
                "status": "ok",
                "value": "Акселерация выкл · 6/11 (1:1)",
                "detail": "Ввод мыши в Windows не искажается программным ускорением и масштабированием.",
                "fix_hint": "",
                "fix_action": None,
            }
        )

    # 4. Windows Game Mode & Game DVR
    game_mode = read_reg("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled")
    dvr_enabled = read_reg("HKCU", r"System\GameConfigStore", "GameDVR_Enabled")
    gm_ok = game_mode in (None, 1)
    dvr_off = dvr_enabled == 0
    if gm_ok and dvr_off:
        checks.append(
            {
                "id": "game_mode_dvr",
                "category": "Windows Gaming",
                "title": "Игровой режим и фоновая запись (Game DVR)",
                "status": "ok",
                "value": "Game Mode вкл · Game DVR выкл",
                "detail": "Игровой режим приоритизирует игру, а фоновая запись экрана не тратит ресурсы GPU.",
                "fix_hint": "",
                "fix_action": None,
            }
        )
    else:
        parts = []
        if not gm_ok:
            parts.append("Game Mode выключен")
        if not dvr_off:
            parts.append("Game DVR активен")
        checks.append(
            {
                "id": "game_mode_dvr",
                "category": "Windows Gaming",
                "title": "Игровой режим и фоновая запись (Game DVR)",
                "status": "warn",
                "value": " · ".join(parts),
                "detail": "Отключение фоновой записи Game DVR и включение Game Mode снижает лишнюю нагрузку и микрофризы.",
                "fix_hint": "Примените базовые игровые твики на вкладке «Оптимизация системы».",
                "fix_action": "apply_preset",
            }
        )

    # 5. Hardware-Accelerated GPU Scheduling (HAGS)
    hags = read_reg("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode")
    if hags == 2:
        checks.append(
            {
                "id": "hags",
                "category": "Графика (Windows)",
                "title": "Планирование GPU с аппаратным ускорением (HAGS)",
                "status": "ok",
                "value": "Включено (HwSchMode = 2)",
                "detail": "Необходимо для DLSS 3 Frame Generation и снижает нагрузку на CPU в современных DX12-играх.",
                "fix_hint": "",
                "fix_action": None,
            }
        )
    else:
        checks.append(
            {
                "id": "hags",
                "category": "Графика (Windows)",
                "title": "Планирование GPU с аппаратным ускорением (HAGS)",
                "status": "info",
                "value": "Выключено" if hags == 1 else "По умолчанию / не задано",
                "detail": "На старых видеокартах (4 ГБ VRAM) выключенный HAGS иногда стабильнее; на RTX 30/40 и RX 6000/7000 включение полезно.",
                "fix_hint": "Параметры Windows → Дисплей → Графика → Изменить стандартные параметры графики.",
                "fix_action": None,
            }
        )

    # 6. Core Isolation / VBS (Memory Integrity)
    hvci = read_reg(
        "HKLM",
        r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity",
        "Enabled",
    )
    if hvci == 1:
        checks.append(
            {
                "id": "vbs_hvci",
                "category": "Безопасность / Производительность",
                "title": "Изоляция ядра (Memory Integrity / HVCI)",
                "status": "info",
                "value": "Включена (повышенная защита)",
                "detail": "Защищает ядро Windows от вредоносного кода, но может снижать FPS на 3–8% в CPU-зависимых играх. Отключайте только осознанно (и не трогайте, если играете в Valorant / FACEIT с требованием VBS).",
                "fix_hint": "Безопасность Windows → Безопасность устройства → Изоляция ядра.",
                "fix_action": None,
            }
        )
    else:
        checks.append(
            {
                "id": "vbs_hvci",
                "category": "Безопасность / Производительность",
                "title": "Изоляция ядра (Memory Integrity / HVCI)",
                "status": "ok",
                "value": "Выключена (без оверхеда HVCI)",
                "detail": "Дополнительная виртуализация ядра не отнимает процессорное время у игр.",
                "fix_hint": "",
                "fix_action": None,
            }
        )

    # 7. Running Heavy Overlays Detector
    try:
        procs = (process_lister or list_running_process_names)()
    except Exception:
        procs = set()
    detected_overlays: list[dict[str, str]] = []
    seen_names: set[str] = set()
    for exe, (label, tip) in _OVERLAY_PROCESSES.items():
        if exe in procs and label not in seen_names:
            seen_names.add(label)
            detected_overlays.append({"exe": exe, "name": label, "tip": tip})

    heavy_overlays = [o for o in detected_overlays if o["exe"] in ("overwolf.exe", "overwolfbrowser.exe", "gamebar.exe", "nvidia share.exe", "nvidia overlay.exe")]
    if heavy_overlays:
        names_str = ", ".join(o["name"] for o in detected_overlays[:4])
        checks.append(
            {
                "id": "overlays",
                "category": "Фоновые оверлеи",
                "title": "Активные игровые оверлеи",
                "status": "warn",
                "value": f"Обнаружено: {names_str}",
                "detail": heavy_overlays[0]["tip"] + " Отключите ненужные оверлеи перед соревновательными матчами.",
                "fix_hint": "Закройте лишние фоновые программы во вкладке «Игровой буст».",
                "fix_action": "open_boost",
            }
        )
    elif detected_overlays:
        names_str = ", ".join(o["name"] for o in detected_overlays[:4])
        checks.append(
            {
                "id": "overlays",
                "category": "Фоновые оверлеи",
                "title": "Активные фоновые приложения с оверлеем",
                "status": "info",
                "value": names_str,
                "detail": detected_overlays[0]["tip"],
                "fix_hint": "При просадках 1% Low проверьте, выключен ли внутриигровой оверлей в настройках приложения.",
                "fix_action": "open_boost",
            }
        )
    else:
        checks.append(
            {
                "id": "overlays",
                "category": "Фоновые оверлеи",
                "title": "Тяжёлые фоновые оверлеи",
                "status": "ok",
                "value": "Не обнаружены",
                "detail": "Overwolf, Game Bar и другие ресурсоёмкие оверлеи сейчас не запущены.",
                "fix_hint": "",
                "fix_action": None,
            }
        )

    ok_count = sum(1 for c in checks if c["status"] == "ok")
    warn_count = sum(1 for c in checks if c["status"] == "warn")
    info_count = sum(1 for c in checks if c["status"] == "info")
    # Score counts ok=1.0, info=0.85, warn=0.0
    total = len(checks)
    weighted = ok_count + info_count * 0.85
    score = round((weighted / total) * 100) if total else 100

    return {
        "score": score,
        "ok_count": ok_count,
        "warn_count": warn_count,
        "info_count": info_count,
        "total": total,
        "checks": checks,
    }
