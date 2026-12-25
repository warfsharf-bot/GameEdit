"""Interactive Per-Game Config Builder («Сборщик конфига») for all 14 Games Hub titles.

Lets users visually choose a base PC preset (Low / Medium / High / Esports), fine-tune
individual graphics, display, and gameplay/sensitivity parameters, pick and customize
keybinds (plus add custom binds), preview live game-accurate config file(s), export them,
or safely install/patch them directly into the game's local config directory with 1-click
backup and restore.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core.game_optimizer import (
    GameAutoOptimizer,
    _find_steam_install_locations,
    _find_steam_roots,
    patch_cod_cst_text,
    patch_colon_kv_text,
    patch_ini_text,
    patch_json_text,
    patch_rust_cfg_text,
    patch_vdf_text,
)
from app.core.security import atomic_write_text, validate_game_config_dir, validate_game_config_path
from app.core.config_sens import _decode_config_bytes, _patch_pubg_sens

PRESET_BUTTONS: tuple[dict[str, str], ...] = (
    {"id": "low", "label": "Слабый ПК", "badge": "Макс. FPS"},
    {"id": "medium", "label": "Средний ПК", "badge": "Баланс"},
    {"id": "high", "label": "Мощный ПК", "badge": "Качество"},
    {"id": "esports", "label": "Киберспорт", "badge": "Pro"},
)

RESOLUTION_OPTIONS: list[dict[str, str]] = [
    {"value": "1920x1080", "label": "1920×1080 (Full HD · 16:9)"},
    {"value": "2560x1440", "label": "2560×1440 (2K QHD · 16:9)"},
    {"value": "1280x960", "label": "1280×960 (4:3 Stretch)"},
    {"value": "1440x1080", "label": "1440×1080 (4:3 HD Stretch)"},
    {"value": "1280x1024", "label": "1280×1024 (5:4 Stretch)"},
    {"value": "1680x1050", "label": "1680×1050 (16:10)"},
    {"value": "1600x900", "label": "1600×900 (16:9)"},
    {"value": "1280x720", "label": "1280×720 (HD · 16:9)"},
    {"value": "3840x2160", "label": "3840×2160 (4K UHD · 16:9)"},
]

UE_QUALITY_4: list[dict[str, str]] = [
    {"value": "0", "label": "Низкое (Low)"},
    {"value": "1", "label": "Среднее (Medium)"},
    {"value": "2", "label": "Высокое (High)"},
    {"value": "3", "label": "Эпическое (Epic)"},
]

PUBG_QUALITY_5: list[dict[str, str]] = [
    {"value": "0", "label": "Очень низкое"},
    {"value": "1", "label": "Низкое"},
    {"value": "2", "label": "Среднее"},
    {"value": "3", "label": "Высокое"},
    {"value": "4", "label": "Ультра"},
]


def _split_res(res_str: str) -> tuple[int, int]:
    m = re.match(r"^\s*(\d{3,5})\s*[xX×]\s*(\d{3,5})\s*$", str(res_str or ""))
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if 640 <= w <= 7680 and 480 <= h <= 4320:
            return w, h
    return 1920, 1080


def _clean_key(raw: str, *, fallback: str = "") -> str:
    cleaned = re.sub(r'[\r\n\t";`]+', "", str(raw or "")).strip()
    return cleaned[:32] or fallback


def _clean_cmd(raw: str) -> str:
    cleaned = re.sub(r'[\r\n"\x00-\x08\x0b-\x1f]+', " ", str(raw or "")).strip()
    return cleaned[:240]


def _as_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    return default


def _as_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _as_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _as_choice(val: Any, allowed: list[dict[str, str]], default: str) -> str:
    s = str(val if val is not None else default)
    valid = {opt["value"] for opt in allowed}
    return s if s in valid else default


_MC_KEY_ALIASES: dict[str, str] = {
    "space": "key.keyboard.space",
    "lctrl": "key.keyboard.left.control",
    "left ctrl": "key.keyboard.left.control",
    "ctrl": "key.keyboard.left.control",
    "rctrl": "key.keyboard.right.control",
    "lshift": "key.keyboard.left.shift",
    "left shift": "key.keyboard.left.shift",
    "shift": "key.keyboard.left.shift",
    "rshift": "key.keyboard.right.shift",
    "lalt": "key.keyboard.left.alt",
    "left alt": "key.keyboard.left.alt",
    "alt": "key.keyboard.left.alt",
    "ralt": "key.keyboard.right.alt",
    "tab": "key.keyboard.tab",
    "capslock": "key.keyboard.caps.lock",
    "caps": "key.keyboard.caps.lock",
    "esc": "key.keyboard.escape",
    "enter": "key.keyboard.enter",
    "backspace": "key.keyboard.backspace",
    "mouse1": "key.mouse.left",
    "lmb": "key.mouse.left",
    "mouse2": "key.mouse.right",
    "rmb": "key.mouse.right",
    "mouse3": "key.mouse.middle",
    "mmb": "key.mouse.middle",
    "mouse4": "key.mouse.4",
    "mouse5": "key.mouse.5",
    "`": "key.keyboard.grave.accent",
    "~": "key.keyboard.grave.accent",
}


def _to_minecraft_key(raw: str) -> str:
    k = _clean_key(raw).lower()
    if not k:
        return "key.keyboard.unknown"
    if k.startswith(("key.keyboard.", "key.mouse.")):
        return k
    if k in _MC_KEY_ALIASES:
        return _MC_KEY_ALIASES[k]
    if re.fullmatch(r"[a-z0-9]", k) or re.fullmatch(r"f([1-9]|1[0-2])", k):
        return f"key.keyboard.{k}"
    m_mouse = re.fullmatch(r"mouse\s*(\d+)", k)
    if m_mouse:
        return f"key.mouse.{m_mouse.group(1)}"
    return f"key.keyboard.{re.sub(r'[^a-z0-9.]+', '.', k).strip('.') or 'unknown'}"


def _ensure_writable(path: Path) -> None:
    if path.exists():
        try:
            mode = path.stat().st_mode
            if not (mode & stat.S_IWRITE):
                os.chmod(path, mode | stat.S_IWRITE)
        except OSError:
            pass


# ==============================================================================
# Per-game schemas (14 games): sections, presets, binds, file descriptors
# ==============================================================================

CONFIG_BUILDER_SCHEMAS: dict[str, dict[str, Any]] = {
    "cs2": {
        "game_id": "cs2",
        "title": "Counter-Strike 2",
        "native_binds": True,
        "has_sensitivity": True,
        "has_crosshair_sync": True,
        "binds_note": "Все выбранные бинды и команды записываются напрямую в autoexec.cfg и работают в CS2 сразу после запуска.",
        "launch_options": "+exec autoexec.cfg -novid -high",
        "files_meta": [
            {"id": "autoexec", "filename": "autoexec.cfg", "label": "autoexec.cfg (Сенса + Бинды)", "format": "cfg"},
            {"id": "video", "filename": "cs2_video.txt", "label": "cs2_video.txt (Графика)", "format": "vdf"},
        ],
        "presets": {
            "low": {
                "resolution": "1280x960", "window_mode": "fullscreen", "msaa": "0",
                "shadows": "0", "dynamic_shadows": "0", "shaders": "0", "tex_detail": "0",
                "tex_filter": "0", "particles": "0", "ao": "0", "hdr": "3", "fsr": "4",
                "reflex": "2", "player_contrast": True, "vsync": False, "fps_max": 0,
            },
            "medium": {
                "resolution": "1920x1080", "window_mode": "fullscreen", "msaa": "2",
                "shadows": "1", "dynamic_shadows": "1", "shaders": "0", "tex_detail": "1",
                "tex_filter": "2", "particles": "1", "ao": "0", "hdr": "3", "fsr": "0",
                "reflex": "2", "player_contrast": True, "vsync": False, "fps_max": 0,
            },
            "high": {
                "resolution": "1920x1080", "window_mode": "fullscreen", "msaa": "4",
                "shadows": "2", "dynamic_shadows": "1", "shaders": "1", "tex_detail": "2",
                "tex_filter": "4", "particles": "2", "ao": "1", "hdr": "-1", "fsr": "0",
                "reflex": "2", "player_contrast": True, "vsync": False, "fps_max": 0,
            },
            "esports": {
                "resolution": "1280x960", "window_mode": "fullscreen", "msaa": "2",
                "shadows": "2", "dynamic_shadows": "1", "shaders": "0", "tex_detail": "0",
                "tex_filter": "1", "particles": "0", "ao": "0", "hdr": "3", "fsr": "0",
                "reflex": "2", "player_contrast": True, "vsync": False, "fps_max": 0,
            },
        },
        "sections": [
            {
                "id": "gameplay",
                "title": "Сенса, камера и радар (autoexec.cfg)",
                "fields": [
                    {"id": "sensitivity", "label": "sensitivity", "type": "number", "min": 0.01, "max": 20, "step": 0.001, "default": 1.25},
                    {"id": "zoom_sensitivity_ratio", "label": "zoom_sensitivity_ratio", "type": "number", "min": 0.1, "max": 5, "step": 0.0001, "default": 0.8189},
                    {"id": "m_yaw", "label": "m_yaw", "type": "number", "min": 0.005, "max": 0.1, "step": 0.0001, "default": 0.022},
                    {"id": "fps_max", "label": "fps_max (0 = без лимита)", "type": "number", "min": 0, "max": 1000, "step": 10, "default": 0},
                    {
                        "id": "viewmodel_preset", "label": "Пресет Viewmodel", "type": "select", "default": "classic",
                        "options": [
                            {"value": "classic", "label": "Classic (стандарт про-сцены)"},
                            {"value": "pro_compact", "label": "Pro Compact (минимум перекрытия)"},
                            {"value": "desktop", "label": "Desktop (классический)"},
                        ],
                    },
                    {"id": "radar_scale", "label": "Масштаб радара (cl_radar_scale)", "type": "range", "min": 0.25, "max": 0.85, "step": 0.05, "default": 0.4},
                    {"id": "telemetry_hud", "label": "Телеметрия FPS / Ping HUD", "type": "toggle", "default": True},
                    {"id": "disable_silencer", "label": "Отключить снятие глушителя (cl_silencer_mode 0)", "type": "toggle", "default": True},
                    {"id": "include_crosshair", "label": "Включить прицел из Crosshair Lab", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика и экран (cs2_video.txt)",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1280x960", "options": RESOLUTION_OPTIONS},
                    {
                        "id": "window_mode", "label": "Режим экрана", "type": "select", "default": "fullscreen",
                        "options": [
                            {"value": "fullscreen", "label": "Полноэкранный (Мин. Input Lag)"},
                            {"value": "borderless", "label": "Окно без рамки"},
                        ],
                    },
                    {
                        "id": "msaa", "label": "Сглаживание (MSAA)", "type": "select", "default": "2",
                        "options": [
                            {"value": "0", "label": "Выкл (Макс. FPS)"},
                            {"value": "2", "label": "2× MSAA (Pro выбор)"},
                            {"value": "4", "label": "4× MSAA"},
                            {"value": "8", "label": "8× MSAA"},
                        ],
                    },
                    {
                        "id": "shadows", "label": "Общее качество теней", "type": "select", "default": "2",
                        "options": [
                            {"value": "0", "label": "Низкое"},
                            {"value": "1", "label": "Среднее"},
                            {"value": "2", "label": "Высокое (видны тени врагов)"},
                            {"value": "3", "label": "Очень высокое"},
                        ],
                    },
                    {
                        "id": "dynamic_shadows", "label": "Динамические тени", "type": "select", "default": "1",
                        "options": [
                            {"value": "0", "label": "Только от солнца"},
                            {"value": "1", "label": "От всех источников (Pro)"},
                        ],
                    },
                    {
                        "id": "shaders", "label": "Детализация шейдеров", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Высокое"}],
                    },
                    {
                        "id": "tex_detail", "label": "Детализация моделей и текстур", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "tex_filter", "label": "Фильтрация текстур", "type": "select", "default": "1",
                        "options": [
                            {"value": "0", "label": "Билинейная"},
                            {"value": "1", "label": "Трилинейная"},
                            {"value": "2", "label": "Анизотропная 4×"},
                            {"value": "4", "label": "Анизотропная 16×"},
                        ],
                    },
                    {
                        "id": "particles", "label": "Детализация частиц", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "ao", "label": "Ambient Occlusion", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "hdr", "label": "HDR режим", "type": "select", "default": "3",
                        "options": [{"value": "3", "label": "Производительность"}, {"value": "-1", "label": "Качество"}],
                    },
                    {
                        "id": "fsr", "label": "AMD FidelityFX Super Resolution", "type": "select", "default": "0",
                        "options": [
                            {"value": "0", "label": "Выкл (Натив — чёткие модели)"},
                            {"value": "1", "label": "Ультра-качество"},
                            {"value": "2", "label": "Качество"},
                            {"value": "3", "label": "Баланс"},
                            {"value": "4", "label": "Производительность"},
                        ],
                    },
                    {
                        "id": "reflex", "label": "NVIDIA Reflex Low Latency", "type": "select", "default": "2",
                        "options": [
                            {"value": "0", "label": "Выкл"},
                            {"value": "1", "label": "Вкл"},
                            {"value": "2", "label": "Вкл + Ускорение (Pro)"},
                        ],
                    },
                    {"id": "player_contrast", "label": "Повышенный контраст игроков", "type": "toggle", "default": True},
                    {"id": "vsync", "label": "Вертикальная синхронизация (V-Sync)", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "mwheel_jump", "title": "Прыжок на колёсико вниз (bhop)", "tag": "Движение", "default_key": "mwheeldown", "default_enabled": True, "command": 'bind "{key}" "+jump"', "description": "Стандарт про-сцены для стабильного распрыга."},
            {"id": "mwheelup_jump", "title": "Прыжок на колёсико вверх", "tag": "Движение", "default_key": "mwheelup", "default_enabled": True, "command": 'bind "{key}" "+jump"', "description": "Дублирующий прыжок при прокрутке вверх."},
            {"id": "switch_hands", "title": "Быстрая смена руки (Left/Right)", "tag": "Обзор", "default_key": "h", "default_enabled": True, "command": 'bind "{key}" "switchhands"', "description": "Освобождает обзор при пике углов."},
            {"id": "smoke_crosshair", "title": "Прицел на весь экран (под смоки)", "tag": "Гранаты", "default_key": "t", "default_enabled": True, "command": 'bind "{key}" "toggle cl_crosshairsize 2 1000"', "description": "Растягивает линии прицела для точных раскидок."},
            {"id": "nade_flash", "title": "Прямой бинд Флешки", "tag": "Гранаты", "default_key": "f", "default_enabled": True, "command": 'bind "{key}" "slot7"', "description": "Мгновенно достаёт флешку без перебора."},
            {"id": "nade_smoke", "title": "Прямой бинд Смока", "tag": "Гранаты", "default_key": "q", "default_enabled": False, "command": 'bind "{key}" "slot8"', "description": "Моментальный выбор дымовой гранаты."},
            {"id": "nade_molly", "title": "Прямой бинд Молотова", "tag": "Гранаты", "default_key": "x", "default_enabled": True, "command": 'bind "{key}" "slot10"', "description": "Быстрый выбор зажигательной гранаты."},
            {"id": "nade_he", "title": "Прямой бинд Осколочной (HE)", "tag": "Гранаты", "default_key": "4", "default_enabled": False, "command": 'bind "{key}" "slot6"', "description": "Сразу достаёт HE-гранату."},
            {"id": "radar_zoom", "title": "Увеличение радара по кнопке", "tag": "Инфа", "default_key": "z", "default_enabled": True, "command": 'bind "{key}" "toggle cl_radar_scale 0.35 0.75"', "description": "Приближает радар для поиска бомбы в смоку."},
            {"id": "drop_c4", "title": "Быстрый дроп бомбы без переключения", "tag": "Утилити", "default_key": "c", "default_enabled": True, "command": 'bind "{key}" "slot3; slot5; drop; lastinv"', "description": "Сбрасывает C4 и сразу возвращает оружие."},
            {"id": "clutch_mute", "title": "Клатч-мут голосового чата", "tag": "Клатч", "default_key": "v", "default_enabled": True, "command": 'bind "{key}" "toggle voice_modenable 0 1"', "description": "Вкл/выкл голоса тиммейтов одним нажатием."},
            {"id": "vol_toggle", "title": "Переключение громкости (Тихо/Бой)", "tag": "Аудио", "default_key": "j", "default_enabled": False, "command": 'bind "{key}" "toggle volume 0.15 0.65"', "description": "Приглушает звук в меню/разминке."},
            {"id": "quick_switch", "title": "Быстрый сброс зума AWP (Quick Switch)", "tag": "Бой", "default_key": "mouse4", "default_enabled": False, "command": 'alias +qsw "slot3"; alias -qsw "lastinv"; bind "{key}" "+qsw"', "description": "Убирает повторный зум после выстрела AWP."},
            {"id": "noclip_prac", "title": "Полёт (Noclip) для тренировок", "tag": "Тренировка", "default_key": "n", "default_enabled": False, "command": 'bind "{key}" "noclip"', "description": "Полезно на локальном сервере для раскидок."},
            {"id": "rethrow_nade", "title": "Повтор последней гранаты", "tag": "Тренировка", "default_key": "p", "default_enabled": False, "command": 'bind "{key}" "sv_rethrow_last_grenade"', "description": "Повторяет последний бросок при тренировке флешек."},
        ],
    },
    "valorant": {
        "game_id": "valorant",
        "title": "VALORANT",
        "native_binds": False,
        "has_sensitivity": False,
        "binds_note": "Графика и экран записываются напрямую в GameUserSettings.ini. Бинды VALORANT хранятся в облаке Riot, поэтому выбранные бинды добавляются аккуратным комментарием-памяткой в собранный файл.",
        "launch_options": "",
        "files_meta": [
            {"id": "ini", "filename": "GameUserSettings.ini", "label": "GameUserSettings.ini (Графика + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 85, "view_distance": "0", "aa": "0", "shadows": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0", "shading": "0", "vsync": False, "fps_limit": 0},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "view_distance": "1", "aa": "1", "shadows": "0", "post_process": "0", "textures": "1", "effects": "0", "foliage": "0", "shading": "1", "vsync": False, "fps_limit": 0},
            "high": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "view_distance": "2", "aa": "2", "shadows": "1", "post_process": "1", "textures": "2", "effects": "1", "foliage": "1", "shading": "2", "vsync": False, "fps_limit": 0},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "view_distance": "0", "aa": "0", "shadows": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0", "shading": "0", "vsync": False, "fps_limit": 0},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран и производительность",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {
                        "id": "window_mode", "label": "Режим окна", "type": "select", "default": "0",
                        "options": [
                            {"value": "0", "label": "Полноэкранный (Мин. Input Lag)"},
                            {"value": "1", "label": "Полноэкранный в окне"},
                            {"value": "2", "label": "Оконный"},
                        ],
                    },
                    {"id": "res_quality", "label": "Масштаб рендера (%)", "type": "range", "min": 65, "max": 100, "step": 5, "default": 100},
                    {"id": "fps_limit", "label": "Лимит FPS (0 = без лимита)", "type": "number", "min": 0, "max": 1000, "step": 10, "default": 0},
                    {"id": "vsync", "label": "Вертикальная синхронизация (V-Sync)", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Качество графики (ScalabilityGroups)",
                "fields": [
                    {"id": "textures", "label": "Качество текстур", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "view_distance", "label": "Качество деталей", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "shadows", "label": "Качество теней", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "effects", "label": "Качество эффектов", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "post_process", "label": "Постобработка / Bloom", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "foliage", "label": "Растительность", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "shading", "label": "Качество материалов", "type": "select", "default": "0", "options": UE_QUALITY_4},
                ],
            },
        ],
        "binds": [
            {"id": "val_jump_scroll", "title": "Прыжок на колёсико вниз", "tag": "Движение", "default_key": "MWheelDown", "default_enabled": True, "description": "Второй бинд прыжка для bhop и прыжков с верёвок."},
            {"id": "val_ability1", "title": "Способность 1 (флешка/дэш)", "tag": "Бой", "default_key": "Mouse4", "default_enabled": True, "description": "Применение ключевой абилки без отрыва от WASD."},
            {"id": "val_ability2", "title": "Способность 2 (смок/эскейп)", "tag": "Бой", "default_key": "Mouse5", "default_enabled": True, "description": "Быстрый каст второй способности с мыши."},
            {"id": "val_crouch", "title": "Приседание (Hold Crouch)", "tag": "Стрельба", "default_key": "Left Ctrl", "default_enabled": True, "description": "Удержание приседания для спрея и джиггл-пиков."},
            {"id": "val_ping", "title": "Пинг опасности", "tag": "Инфа", "default_key": "Z", "default_enabled": True, "description": "Моментальная метка врага на карте."},
            {"id": "val_ult", "title": "Ультимейт", "tag": "Способности", "default_key": "X", "default_enabled": True, "description": "Без случайных нажатий в файте."},
            {"id": "val_voice", "title": "Голосовой чат команды", "tag": "Инфа", "default_key": "V", "default_enabled": True, "description": "Удобный push-to-talk большим пальцем."},
            {"id": "val_drop", "title": "Сброс оружия / Спайка", "tag": "Утилити", "default_key": "G", "default_enabled": False, "description": "Быстрый дроп тиммейту."},
            {"id": "val_knife", "title": "Быстрое переключение на нож", "tag": "Бой", "default_key": "Q", "default_enabled": False, "description": "Сброс анимации после выстрела Operator."},
        ],
    },
    "apex": {
        "game_id": "apex",
        "title": "Apex Legends",
        "native_binds": True,
        "has_sensitivity": True,
        "binds_note": "Бинды (Tap-Strafe, Wallbounce, быстрые хилы, голосовой чат и др.) пишутся в настоящий autoexec.cfg в формате bind_US_standard, а графика — в videoconfig.txt.",
        "launch_options": "+exec autoexec.cfg -novid -high",
        "files_meta": [
            {"id": "autoexec", "filename": "autoexec.cfg", "label": "autoexec.cfg (Сенса + Бинды)", "format": "cfg"},
            {"id": "video", "filename": "videoconfig.txt", "label": "videoconfig.txt (Графика)", "format": "vdf"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "stream_memory": "160000", "aa": "0", "shadows": "0", "volumetric": "0", "ssao": "0", "lod_scale": 0.5, "ragdolls": "0", "vsync": False, "fps_max": 0},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "stream_memory": "600000", "aa": "12", "shadows": "1", "volumetric": "0", "ssao": "0", "lod_scale": 0.8, "ragdolls": "2", "vsync": False, "fps_max": 0},
            "high": {"resolution": "1920x1080", "window_mode": "0", "stream_memory": "1000000", "aa": "12", "shadows": "1", "volumetric": "1", "ssao": "1", "lod_scale": 1.0, "ragdolls": "4", "vsync": False, "fps_max": 0},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "stream_memory": "300000", "aa": "0", "shadows": "0", "volumetric": "0", "ssao": "0", "lod_scale": 0.6, "ragdolls": "0", "vsync": False, "fps_max": 0},
        },
        "sections": [
            {
                "id": "gameplay",
                "title": "Сенса, FOV и сеть (autoexec.cfg)",
                "fields": [
                    {"id": "sensitivity", "label": "mouse_sensitivity", "type": "number", "min": 0.1, "max": 20, "step": 0.01, "default": 1.4},
                    {"id": "fov", "label": "FOV (Поле зрения)", "type": "range", "min": 70, "max": 110, "step": 2, "default": 110},
                    {"id": "fps_max", "label": "fps_max (0 = без лимита)", "type": "number", "min": 0, "max": 300, "step": 10, "default": 0},
                    {"id": "show_fps", "label": "Показывать FPS / Ping HUD (cl_showfps)", "type": "toggle", "default": True},
                    {"id": "sprint_view_shake", "label": "Минимальная тряска камеры при беге", "type": "toggle", "default": True},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика (videoconfig.txt)",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {
                        "id": "window_mode", "label": "Режим экрана", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Окно без рамки"}],
                    },
                    {
                        "id": "stream_memory", "label": "Бюджет потоковой передачи текстур", "type": "select", "default": "300000",
                        "options": [
                            {"value": "0", "label": "Нет (Минимум VRAM)"},
                            {"value": "160000", "label": "Очень низкое (2 ГБ)"},
                            {"value": "300000", "label": "Низкое (3 ГБ · ALGS Pro)"},
                            {"value": "600000", "label": "Среднее (4 ГБ)"},
                            {"value": "1000000", "label": "Высокое (6–8 ГБ)"},
                        ],
                    },
                    {
                        "id": "aa", "label": "Сглаживание TSAA", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл (макс. чёткость)"}, {"value": "12", "label": "TSAA Вкл"}],
                    },
                    {
                        "id": "shadows", "label": "Тени от солнца (CSM)", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}],
                    },
                    {
                        "id": "volumetric", "label": "Объёмное освещение", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}],
                    },
                    {
                        "id": "ssao", "label": "Окружающее затенение (SSAO)", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}],
                    },
                    {"id": "lod_scale", "label": "Детализация моделей (LOD)", "type": "range", "min": 0.4, "max": 1.0, "step": 0.1, "default": 0.6},
                    {
                        "id": "ragdolls", "label": "Физика тел (Ragdolls)", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл (0)"}, {"value": "2", "label": "Среднее (2)"}, {"value": "4", "label": "Высокое (4)"}],
                    },
                    {"id": "vsync", "label": "Вертикальная синхронизация (V-Sync)", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "apex_tapstrafe", "title": "Tap-Strafe на колёсико вверх", "tag": "Движение", "default_key": "MWHEELUP", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "+forward" 0', "description": "Позволяет резко менять направление на 90–180° в воздухе."},
            {"id": "apex_scrolljump", "title": "Прыжок и Wallbounce на колёсико вниз", "tag": "Движение", "default_key": "MWHEELDOWN", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "+jump" 0', "description": "Идеальный тайминг отскока от стен и bhop."},
            {"id": "apex_crouch_hold", "title": "Удержание приседания (Hold Crouch)", "tag": "Движение", "default_key": "LCTRL", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "+duck" 0', "description": "Мгновенный слайд-джамп и стрейф-приседания."},
            {"id": "apex_holster", "title": "Быстро убрать оружие (Holster)", "tag": "Движение", "default_key": "3", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "weaponSelectPrimary2" 0', "description": "Максимальная скорость бега."},
            {"id": "apex_battery", "title": "Прямой бинд Батарейки щита", "tag": "Хил", "default_key": "4", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "use_consumable SHIELD_LARGE" 0', "description": "Юзает батарейку без колеса хилов."},
            {"id": "apex_cell", "title": "Прямой бинд Ячейки щита", "tag": "Хил", "default_key": "5", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "use_consumable SHIELD_SMALL" 0', "description": "Мгновенный дохил щита."},
            {"id": "apex_medkit", "title": "Прямой бинд Аптечки", "tag": "Хил", "default_key": "6", "default_enabled": False, "command": 'bind_US_standard "{KEY}" "use_consumable HEALTH_LARGE" 0', "description": "Прямой вызов большой аптечки."},
            {"id": "apex_syringe", "title": "Прямой бинд Шприца", "tag": "Хил", "default_key": "7", "default_enabled": False, "command": 'bind_US_standard "{KEY}" "use_consumable HEALTH_SMALL" 0', "description": "Прямой вызов шприца."},
            {"id": "apex_ping_enemy", "title": "Пинг врага", "tag": "Инфа", "default_key": "F", "default_enabled": True, "command": 'bind_US_standard "{KEY}" "ping_specific_type ENEMY" 0', "description": "Отдельная кнопка метки врага в одно нажатие."},
            {"id": "apex_tac", "title": "Тактическая способность", "tag": "Бой", "default_key": "Q", "default_enabled": False, "command": 'bind_US_standard "{KEY}" "+offhand1" 0', "description": "Удобный бинд Q-абилки."},
        ],
    },
    "overwatch2": {
        "game_id": "overwatch2",
        "title": "Overwatch 2",
        "native_binds": False,
        "has_sensitivity": False,
        "binds_note": "Графика пишется в реальный Settings_v0.ini ([Render.13]). Бинды Overwatch 2 хранятся в облаке Battle.net — выбранные бинды добавляются комментарием в собранный конфиг.",
        "launch_options": "",
        "files_meta": [
            {"id": "ini", "filename": "Settings_v0.ini", "label": "Settings_v0.ini (Графика + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"render_scale": 75, "models": "1", "effects": "1", "lighting": "0", "shadows": "0", "fog": "1", "reflections": "0", "refraction": "0", "reflex": "2", "reduce_buffering": True, "vsync": False, "fps_cap": 0},
            "medium": {"render_scale": 100, "models": "2", "effects": "2", "lighting": "1", "shadows": "1", "fog": "1", "reflections": "0", "refraction": "1", "reflex": "2", "reduce_buffering": True, "vsync": False, "fps_cap": 0},
            "high": {"render_scale": 100, "models": "3", "effects": "3", "lighting": "2", "shadows": "2", "fog": "2", "reflections": "1", "refraction": "2", "reflex": "2", "reduce_buffering": True, "vsync": False, "fps_cap": 0},
            "esports": {"render_scale": 100, "models": "1", "effects": "1", "lighting": "0", "shadows": "0", "fog": "1", "reflections": "0", "refraction": "0", "reflex": "2", "reduce_buffering": True, "vsync": False, "fps_cap": 0},
        },
        "sections": [
            {
                "id": "graphics",
                "title": "Графика и задержка (Render.13)",
                "fields": [
                    {"id": "render_scale", "label": "Render Scale (%)", "type": "range", "min": 50, "max": 150, "step": 5, "default": 100},
                    {"id": "fps_cap", "label": "Лимит FPS (0 = макс. 600)", "type": "number", "min": 0, "max": 600, "step": 10, "default": 0},
                    {
                        "id": "models", "label": "Детализация моделей", "type": "select", "default": "1",
                        "options": [{"value": "1", "label": "Низкое (меньше кустов)"}, {"value": "2", "label": "Среднее"}, {"value": "3", "label": "Высокое"}, {"value": "4", "label": "Ультра"}],
                    },
                    {
                        "id": "effects", "label": "Детализация эффектов", "type": "select", "default": "1",
                        "options": [{"value": "1", "label": "Низкое"}, {"value": "2", "label": "Среднее"}, {"value": "3", "label": "Высокое"}, {"value": "4", "label": "Ультра"}],
                    },
                    {
                        "id": "lighting", "label": "Качество освещения", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}, {"value": "3", "label": "Ультра"}],
                    },
                    {
                        "id": "shadows", "label": "Детализация теней", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Низкое"}, {"value": "2", "label": "Среднее"}, {"value": "3", "label": "Высокое"}],
                    },
                    {
                        "id": "fog", "label": "Локальный туман", "type": "select", "default": "1",
                        "options": [{"value": "1", "label": "Низкое"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "reflections", "label": "Локальные отражения", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}],
                    },
                    {
                        "id": "refraction", "label": "Качество преломления", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "reflex", "label": "NVIDIA Reflex", "type": "select", "default": "2",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}, {"value": "2", "label": "Вкл + Ускорение"}],
                    },
                    {"id": "reduce_buffering", "label": "Reduce Buffering (снижение Input Lag)", "type": "toggle", "default": True},
                    {"id": "vsync", "label": "Вертикальная синхронизация (V-Sync)", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "ow_melee", "title": "Быстрый ближний бой (Quick Melee)", "tag": "Бой", "default_key": "Mouse4", "default_enabled": True, "description": "Мгновенное добивание в комбо (Tracer, Genji, Kiriko)."},
            {"id": "ow_ping", "title": "Пинг врага / фланкера", "tag": "Инфа", "default_key": "Mouse5", "default_enabled": True, "description": "Помечает врага без снятия руки с WASD."},
            {"id": "ow_crouch", "title": "Удержание приседания (Hold Crouch)", "tag": "Движение", "default_key": "Left Ctrl", "default_enabled": True, "description": "Кроуч-спам в дуэлях против снайперов."},
            {"id": "ow_jump_scroll", "title": "Прыжок на колёсико (Lucio / bhop)", "tag": "Движение", "default_key": "MWheelDown", "default_enabled": True, "description": "Удобный воллрайд и распрыг."},
            {"id": "ow_heal", "title": "Команда «Нужно лечение»", "tag": "Инфа", "default_key": "X", "default_enabled": True, "description": "Быстрый запрос хила саппортам."},
            {"id": "ow_ult_status", "title": "Команда «Статус ультимейта»", "tag": "Инфа", "default_key": "Z", "default_enabled": False, "description": "Синхронизация комбо-ультов."},
            {"id": "ow_weapon", "title": "Быстрая смена оружия", "tag": "Бой", "default_key": "MWheelUp", "default_enabled": False, "description": "Для Mercy, Torbjorn, Lifeweaver."},
        ],
    },
    "fortnite": {
        "game_id": "fortnite",
        "title": "Fortnite",
        "native_binds": False,
        "has_sensitivity": False,
        "binds_note": "Графика, 3D-разрешение, DX11/DX12 и лимит FPS записываются напрямую в GameUserSettings.ini. Бинды Fortnite хранятся в облаке Epic — выбранные бинды добавляются комментарием-памяткой.",
        "launch_options": "-USEALLAVAILABLECORES -nosplash",
        "files_meta": [
            {"id": "ini", "filename": "GameUserSettings.ini", "label": "GameUserSettings.ini (Графика + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "render_api": "dx11", "res_quality": 75, "view_distance": "0", "aa": "0", "shadows": "0", "gi": "0", "reflections": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0", "show_grass": False, "motion_blur": False, "vsync": False, "fps_limit": 0},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "render_api": "dx12", "res_quality": 100, "view_distance": "1", "aa": "1", "shadows": "0", "gi": "0", "reflections": "0", "post_process": "1", "textures": "1", "effects": "1", "foliage": "0", "show_grass": False, "motion_blur": False, "vsync": False, "fps_limit": 165},
            "high": {"resolution": "1920x1080", "window_mode": "0", "render_api": "dx12", "res_quality": 100, "view_distance": "2", "aa": "2", "shadows": "2", "gi": "1", "reflections": "1", "post_process": "2", "textures": "2", "effects": "2", "foliage": "1", "show_grass": True, "motion_blur": False, "vsync": False, "fps_limit": 240},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "render_api": "dx11", "res_quality": 100, "view_distance": "1", "aa": "0", "shadows": "0", "gi": "0", "reflections": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0", "show_grass": False, "motion_blur": False, "vsync": False, "fps_limit": 240},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран и рендер",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {
                        "id": "window_mode", "label": "Режим экрана", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Окно без рамки"}],
                    },
                    {
                        "id": "render_api", "label": "Графический API", "type": "select", "default": "dx11",
                        "options": [
                            {"value": "dx11", "label": "DirectX 11 / Performance Mode"},
                            {"value": "dx12", "label": "DirectX 12 (современные GPU)"},
                        ],
                    },
                    {"id": "res_quality", "label": "3D-разрешение (%)", "type": "range", "min": 60, "max": 100, "step": 5, "default": 100},
                    {"id": "fps_limit", "label": "Лимит FPS (0 = без лимита)", "type": "number", "min": 0, "max": 360, "step": 10, "default": 240},
                    {"id": "show_grass", "label": "Отображать траву", "type": "toggle", "default": False},
                    {"id": "motion_blur", "label": "Размытие в движении (Motion Blur)", "type": "toggle", "default": False},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Качество графики UE5",
                "fields": [
                    {"id": "view_distance", "label": "Дальность прорисовки", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "textures", "label": "Текстуры", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "shadows", "label": "Тени", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "gi", "label": "Глобальное освещение (Lumen)", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "reflections", "label": "Отражения", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "effects", "label": "Эффекты", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "post_process", "label": "Постобработка", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "foliage", "label": "Растительность", "type": "select", "default": "0", "options": UE_QUALITY_4},
                ],
            },
        ],
        "binds": [
            {"id": "fn_scroll_reset", "title": "Scroll Wheel Reset (сброс редакта)", "tag": "Редакт", "default_key": "MWheelDown", "default_enabled": True, "description": "Мгновенный сброс любой постройки прокруткой колёсика."},
            {"id": "fn_wall", "title": "Постройка: Стена", "tag": "Стройка", "default_key": "Mouse4", "default_enabled": True, "description": "Самая частая постройка — на боковой кнопке мыши."},
            {"id": "fn_ramp", "title": "Постройка: Лестница", "tag": "Стройка", "default_key": "Mouse5", "default_enabled": True, "description": "Быстрый хайграунд без отрыва от WASD."},
            {"id": "fn_floor", "title": "Постройка: Пол", "tag": "Стройка", "default_key": "Q", "default_enabled": True, "description": "Подстраховка от падения и боксфайты."},
            {"id": "fn_cone", "title": "Постройка: Конус / Пирамида", "tag": "Стройка", "default_key": "Left Shift", "default_enabled": True, "description": "Писконтроль и защита сверху."},
            {"id": "fn_edit", "title": "Редактирование постройки", "tag": "Редакт", "default_key": "E", "default_enabled": True, "description": "Максимально быстрый редакт указательным пальцем."},
            {"id": "fn_loot", "title": "Быстрый подбор лута", "tag": "Лут", "default_key": "MWheelUp", "default_enabled": True, "description": "Забирать оружие из сундуков быстрее соперника."},
            {"id": "fn_shotgun", "title": "Слот 1 (Дробовик)", "tag": "Бой", "default_key": "1", "default_enabled": True, "description": "Мгновенное переключение на помпу после редакта."},
        ],
    },
    "r6s": {
        "game_id": "r6s",
        "title": "Rainbow Six Siege",
        "native_binds": False,
        "has_sensitivity": True,
        "binds_note": "Графика, FOV, соотношение сторон, NVIDIA Reflex и чувствительность мыши записываются напрямую в GameSettings.ini. Бинды Siege хранятся в облаке Ubisoft — выбранные бинды добавляются комментарием-памяткой.",
        "launch_options": "",
        "files_meta": [
            {"id": "ini", "filename": "GameSettings.ini", "label": "GameSettings.ini (Графика + Сенса + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "aspect_ratio": "0", "fov": 84, "shadows": "0", "lod": "0", "shading": "0", "reflections": "0", "ao": "0", "aa": "0", "reflex": "2", "lens_effects": False, "zoom_dof": False, "vsync": False},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "aspect_ratio": "0", "fov": 84, "shadows": "1", "lod": "2", "shading": "1", "reflections": "0", "ao": "0", "aa": "0", "reflex": "2", "lens_effects": False, "zoom_dof": False, "vsync": False},
            "high": {"resolution": "1920x1080", "window_mode": "0", "aspect_ratio": "0", "fov": 84, "shadows": "2", "lod": "3", "shading": "2", "reflections": "1", "ao": "1", "aa": "1", "reflex": "2", "lens_effects": False, "zoom_dof": False, "vsync": False},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "aspect_ratio": "2", "fov": 84, "shadows": "1", "lod": "3", "shading": "0", "reflections": "0", "ao": "0", "aa": "0", "reflex": "2", "lens_effects": False, "zoom_dof": False, "vsync": False},
        },
        "sections": [
            {
                "id": "input",
                "title": "Экран, FOV и сенса ([DISPLAY_SETTINGS] / [INPUT])",
                "fields": [
                    {"id": "resolution", "label": "Разрешение", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {
                        "id": "window_mode", "label": "Режим экрана", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "2", "label": "Без рамки"}],
                    },
                    {
                        "id": "aspect_ratio", "label": "Соотношение сторон", "type": "select", "default": "2",
                        "options": [
                            {"value": "0", "label": "Авто"},
                            {"value": "1", "label": "16:9"},
                            {"value": "2", "label": "16:10 (Pro стандарт)"},
                            {"value": "3", "label": "3:2"},
                            {"value": "4", "label": "4:3 (Stretch)"},
                        ],
                    },
                    {"id": "fov", "label": "Поле зрения (FOV)", "type": "range", "min": 60, "max": 90, "step": 1, "default": 84},
                    {"id": "sensitivity", "label": "MouseYaw / Pitch Sensitivity (1–100)", "type": "number", "min": 1, "max": 100, "step": 1, "default": 12},
                    {"id": "sens_multiplier", "label": "MouseSensitivityMultiplierUnit", "type": "number", "min": 0.001, "max": 0.05, "step": 0.001, "default": 0.02},
                ],
            },
            {
                "id": "graphics",
                "title": "Качество графики ([QUALITY_SETTINGS])",
                "fields": [
                    {
                        "id": "shadows", "label": "Качество теней", "type": "select", "default": "1",
                        "options": [{"value": "0", "label": "Низкое (без динам. теней)"}, {"value": "1", "label": "Среднее (видны тени врагов!)"}, {"value": "2", "label": "Высокое"}, {"value": "3", "label": "Очень высокое"}],
                    },
                    {
                        "id": "lod", "label": "LOD (Детализация объектов)", "type": "select", "default": "3",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}, {"value": "3", "label": "Ультра (Pro — чёткие пиксели)"}],
                    },
                    {
                        "id": "shading", "label": "Качество шейдеров", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "reflections", "label": "Отражения", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}],
                    },
                    {
                        "id": "ao", "label": "Ambient Occlusion", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "SSBC"}, {"value": "2", "label": "HBAO+"}],
                    },
                    {
                        "id": "aa", "label": "Сглаживание", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Выкл (макс. чёткость)"}, {"value": "1", "label": "T-AA"}],
                    },
                    {
                        "id": "reflex", "label": "NVIDIA Reflex", "type": "select", "default": "2",
                        "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}, {"value": "2", "label": "Вкл + Ускорение"}],
                    },
                    {"id": "lens_effects", "label": "Эффекты линз (Bloom/Lens Flare)", "type": "toggle", "default": False},
                    {"id": "zoom_dof", "label": "Глубина резкости в прицеле (DoF)", "type": "toggle", "default": False},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "r6_lean_l", "title": "Наклон влево (Lean Left)", "tag": "Пики", "default_key": "Q", "default_enabled": True, "description": "Режим Toggle для быстрого Quick Peek."},
            {"id": "r6_lean_r", "title": "Наклон вправо (Lean Right)", "tag": "Пики", "default_key": "E", "default_enabled": True, "description": "Режим Toggle для чистого контроля углов."},
            {"id": "r6_crouch", "title": "Приседание (Crouch)", "tag": "Движение", "default_key": "C", "default_enabled": True, "description": "Удобный кроуч под большой палец."},
            {"id": "r6_gadget1", "title": "Основной гаджет оперативника", "tag": "Гаджеты", "default_key": "Mouse4", "default_enabled": True, "description": "Быстрое применение способности с мыши."},
            {"id": "r6_gadget2", "title": "Второстепенный гаджет (граната/C4)", "tag": "Гаджеты", "default_key": "Mouse5", "default_enabled": True, "description": "Бросок C4 или флешки без снятия пальцев с WASD."},
            {"id": "r6_melee", "title": "Удар прикладом / пробитие", "tag": "Бой", "default_key": "V", "default_enabled": True, "description": "Быстрое пробитие баррикад и щитов."},
            {"id": "r6_ping", "title": "Жёлтый пинг", "tag": "Инфа", "default_key": "Z", "default_enabled": True, "description": "Точная метка для прострелов по инфе."},
        ],
    },
    "pubg": {
        "game_id": "pubg",
        "title": "PUBG: Battlegrounds",
        "native_binds": False,
        "has_sensitivity": True,
        "binds_note": "Графика, резкость, FOV и чувствительность мыши записываются в GameUserSettings.ini. Выбранные бинды добавляются чистым комментарием-памяткой.",
        "launch_options": "-KoreanRating",
        "files_meta": [
            {"id": "ini", "filename": "GameUserSettings.ini", "label": "GameUserSettings.ini (Графика + Сенса + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 90, "aa": "0", "textures": "0", "shadows": "0", "effects": "0", "foliage": "0", "view_distance": "0", "post_process": "0", "sharpen": True, "motion_blur": False, "vsync": False, "fov": 103},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "aa": "2", "textures": "2", "shadows": "1", "effects": "0", "foliage": "0", "view_distance": "1", "post_process": "0", "sharpen": True, "motion_blur": False, "vsync": False, "fov": 103},
            "high": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "aa": "3", "textures": "3", "shadows": "2", "effects": "1", "foliage": "1", "view_distance": "2", "post_process": "1", "sharpen": True, "motion_blur": False, "vsync": False, "fov": 103},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "aa": "2", "textures": "2", "shadows": "0", "effects": "0", "foliage": "0", "view_distance": "0", "post_process": "0", "sharpen": True, "motion_blur": False, "vsync": False, "fov": 103},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран, FOV и сенса",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {"id": "window_mode", "label": "Режим окна", "type": "select", "default": "0", "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Без рамки"}]},
                    {"id": "res_quality", "label": "Масштаб рендера (%)", "type": "range", "min": 70, "max": 120, "step": 5, "default": 100},
                    {"id": "fov", "label": "FPP Camera FOV", "type": "range", "min": 80, "max": 103, "step": 1, "default": 103},
                    {"id": "sensitivity", "label": "Общая чувствительность (Normal)", "type": "number", "min": 1, "max": 100, "step": 0.5, "default": 35},
                    {"id": "sharpen", "label": "Резкость (Sharpen)", "type": "toggle", "default": True},
                    {"id": "motion_blur", "label": "Размытие в движении", "type": "toggle", "default": False},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Качество графики (ScalabilityGroups)",
                "fields": [
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "2", "options": PUBG_QUALITY_5},
                    {"id": "textures", "label": "Текстуры", "type": "select", "default": "2", "options": PUBG_QUALITY_5},
                    {"id": "shadows", "label": "Тени", "type": "select", "default": "0", "options": PUBG_QUALITY_5},
                    {"id": "effects", "label": "Эффекты", "type": "select", "default": "0", "options": PUBG_QUALITY_5},
                    {"id": "foliage", "label": "Листва", "type": "select", "default": "0", "options": PUBG_QUALITY_5},
                    {"id": "view_distance", "label": "Дальность прорисовки", "type": "select", "default": "0", "options": PUBG_QUALITY_5},
                    {"id": "post_process", "label": "Постобработка", "type": "select", "default": "0", "options": PUBG_QUALITY_5},
                ],
            },
        ],
        "binds": [
            {"id": "pubg_ads", "title": "Отдельный прицел ADS (Hold)", "tag": "Стрельба", "default_key": "ПКМ", "default_enabled": True, "description": "Убирает задержку входа в прицел (отделить от Aim)."},
            {"id": "pubg_vault", "title": "Отдельный паркур (Vault Only)", "tag": "Движение", "default_key": "V", "default_enabled": True, "description": "Чтобы прыжок у окна не запускал случайный перелаз."},
            {"id": "pubg_smoke", "title": "Прямой бинд Смока", "tag": "Гранаты", "default_key": "Mouse4", "default_enabled": True, "description": "Моментальный дым для спасения тиммейта."},
            {"id": "pubg_frag", "title": "Прямой бинд Осколочной гранаты", "tag": "Гранаты", "default_key": "G", "default_enabled": True, "description": "Быстрый выбор гранаты в файте."},
            {"id": "pubg_firstaid", "title": "Прямой бинд Аптечки", "tag": "Хил", "default_key": "7", "default_enabled": True, "description": "Лечение без открытия инвентаря."},
            {"id": "pubg_boost", "title": "Прямой бинд Энергетика / Болеутоляющего", "tag": "Хил", "default_key": "8", "default_enabled": True, "description": "Быстрый буст перед зоной."},
            {"id": "pubg_seat1", "title": "Пересадка на водительское (Seat 1)", "tag": "Транспорт", "default_key": "Shift + W", "default_enabled": False, "description": "Мгновенный drive-by и возврат за руль."},
        ],
    },
    "warzone": {
        "game_id": "warzone",
        "title": "CoD: Warzone / BO6",
        "native_binds": False,
        "has_sensitivity": True,
        "binds_note": "Графика, VRAM Scale, NVIDIA Reflex, FOV и чувствительность записываются напрямую в файл options.4.cod24.cst. Выбранные бинды добавляются комментариями //.",
        "launch_options": "",
        "files_meta": [
            {"id": "cst", "filename": "options.4.cod24.cst", "label": "options.4.cod24.cst (Графика + Сенса + памятка биндов)", "format": "cod_cst"},
        ],
        "presets": {
            "low": {"vram_scale": 0.65, "sun_shadows": "Low (1 cascade)", "ss_shadows": "Off", "tessellation": "0_Off", "volumetric": "QUALITY_LOW", "reflex": "Enabled + boost", "vsync": False, "blur_world": False, "blur_weapon": False, "film_grain": 0.0, "fov": 120, "ads_fov": "Affected"},
            "medium": {"vram_scale": 0.75, "sun_shadows": "Normal (2 cascades)", "ss_shadows": "Low", "tessellation": "1_Near", "volumetric": "QUALITY_MEDIUM", "reflex": "Enabled + boost", "vsync": False, "blur_world": False, "blur_weapon": False, "film_grain": 0.0, "fov": 120, "ads_fov": "Affected"},
            "high": {"vram_scale": 0.85, "sun_shadows": "Normal (2 cascades)", "ss_shadows": "High", "tessellation": "2_All", "volumetric": "QUALITY_HIGH", "reflex": "Enabled + boost", "vsync": False, "blur_world": False, "blur_weapon": False, "film_grain": 0.0, "fov": 120, "ads_fov": "Affected"},
            "esports": {"vram_scale": 0.75, "sun_shadows": "Low (1 cascade)", "ss_shadows": "Off", "tessellation": "0_Off", "volumetric": "QUALITY_LOW", "reflex": "Enabled + boost", "vsync": False, "blur_world": False, "blur_weapon": False, "film_grain": 0.0, "fov": 120, "ads_fov": "Affected"},
        },
        "sections": [
            {
                "id": "gameplay",
                "title": "Сенса и FOV",
                "fields": [
                    {"id": "sensitivity", "label": "MouseHorizontalSensitivity", "type": "number", "min": 0.5, "max": 50, "step": 0.1, "default": 5.5},
                    {"id": "fov", "label": "Поле зрения (FOV)", "type": "range", "min": 80, "max": 120, "step": 1, "default": 120},
                    {
                        "id": "ads_fov", "label": "ADS Field of View", "type": "select", "default": "Affected",
                        "options": [{"value": "Affected", "label": "Affected (меньше визуальной отдачи)"}, {"value": "Independent", "label": "Independent (сильнее зум)"}],
                    },
                ],
            },
            {
                "id": "graphics",
                "title": "Графика и память (.cst)",
                "fields": [
                    {"id": "vram_scale", "label": "VRAM Scale Target", "type": "range", "min": 0.55, "max": 0.90, "step": 0.05, "default": 0.75},
                    {
                        "id": "sun_shadows", "label": "Каскады теней солнца", "type": "select", "default": "Low (1 cascade)",
                        "options": [{"value": "Low (1 cascade)", "label": "Low (1 cascade)"}, {"value": "Normal (2 cascades)", "label": "Normal (2 cascades)"}],
                    },
                    {
                        "id": "ss_shadows", "label": "Screen Space Shadows", "type": "select", "default": "Off",
                        "options": [{"value": "Off", "label": "Выкл"}, {"value": "Low", "label": "Низкое"}, {"value": "High", "label": "Высокое"}],
                    },
                    {
                        "id": "tessellation", "label": "Тесселяция", "type": "select", "default": "0_Off",
                        "options": [{"value": "0_Off", "label": "Выкл"}, {"value": "1_Near", "label": "Вблизи"}, {"value": "2_All", "label": "Все"}],
                    },
                    {
                        "id": "volumetric", "label": "Объёмный свет (Volumetric)", "type": "select", "default": "QUALITY_LOW",
                        "options": [{"value": "QUALITY_LOW", "label": "Низкое"}, {"value": "QUALITY_MEDIUM", "label": "Среднее"}, {"value": "QUALITY_HIGH", "label": "Высокое"}],
                    },
                    {
                        "id": "reflex", "label": "NVIDIA Reflex", "type": "select", "default": "Enabled + boost",
                        "options": [{"value": "Off", "label": "Выкл"}, {"value": "Enabled", "label": "Вкл"}, {"value": "Enabled + boost", "label": "Вкл + Ускорение"}],
                    },
                    {"id": "film_grain", "label": "Зернистость (Film Grain)", "type": "range", "min": 0.0, "max": 1.0, "step": 0.05, "default": 0.0},
                    {"id": "blur_world", "label": "World Motion Blur", "type": "toggle", "default": False},
                    {"id": "blur_weapon", "label": "Weapon Motion Blur", "type": "toggle", "default": False},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "wz_slide", "title": "Отдельный слайд (Slide Only)", "tag": "Движение", "default_key": "C", "default_enabled": True, "description": "Убирает задержку слайд-кансела (отделить от Dive)."},
            {"id": "wz_dive", "title": "Отдельный нырок (Dive Only)", "tag": "Движение", "default_key": "Left Alt", "default_enabled": True, "description": "Прыжок в укрытие и окна."},
            {"id": "wz_plates", "title": "Пластины брони (Apply All)", "tag": "Выживание", "default_key": "4", "default_enabled": True, "description": "Быстрая зарядка бронепластин."},
            {"id": "wz_ping", "title": "Быстрый пинг (Live Ping)", "tag": "Инфа", "default_key": "Mouse4", "default_enabled": True, "description": "Помечает врага прямо во время перестрелки."},
            {"id": "wz_melee", "title": "Ближний бой", "tag": "Бой", "default_key": "Mouse5", "default_enabled": True, "description": "Мгновенное добивание в упоре."},
            {"id": "wz_lethal", "title": "Летальное снаряжение (нож/семтекс)", "tag": "Бой", "default_key": "G", "default_enabled": True, "description": "Быстрое добивание ножом."},
        ],
    },
    "rust": {
        "game_id": "rust",
        "title": "Rust",
        "native_binds": True,
        "has_sensitivity": True,
        "binds_note": "Rust поддерживает полноценные консольные бинды! Графика и PvP-параметры собираются в client.cfg, а выбранные бинды — в keys.cfg (формат bind <ключ> <команда>).",
        "launch_options": "-gc.buffer 4096 -itemskins 1",
        "files_meta": [
            {"id": "client", "filename": "client.cfg", "label": "client.cfg (Графика + PvP + Сенса)", "format": "rust_cfg"},
            {"id": "keys", "filename": "keys.cfg", "label": "keys.cfg (Все выбранные бинды)", "format": "rust_keys"},
        ],
        "presets": {
            "low": {"quality": "1", "draw_distance": 1200, "shadow_cascades": "0", "shadow_lights": "0", "tree_quality": 0, "tree_meshes": 10, "max_gibs": 0, "fps_limit": 0, "fov": 90, "sss": False, "foot_ik": False, "dof": False, "motion_blur": False, "vsync": False, "strobe_off": True, "clamp_shake": True, "server_hitnotify": True, "quick_craft": True},
            "medium": {"quality": "3", "draw_distance": 1800, "shadow_cascades": "1", "shadow_lights": "1", "tree_quality": 50, "tree_meshes": 40, "max_gibs": 0, "fps_limit": 0, "fov": 90, "sss": False, "foot_ik": False, "dof": False, "motion_blur": False, "vsync": False, "strobe_off": True, "clamp_shake": True, "server_hitnotify": True, "quick_craft": True},
            "high": {"quality": "5", "draw_distance": 2500, "shadow_cascades": "2", "shadow_lights": "2", "tree_quality": 150, "tree_meshes": 80, "max_gibs": 250, "fps_limit": 0, "fov": 90, "sss": True, "foot_ik": True, "dof": False, "motion_blur": False, "vsync": False, "strobe_off": True, "clamp_shake": True, "server_hitnotify": True, "quick_craft": True},
            "esports": {"quality": "2", "draw_distance": 2000, "shadow_cascades": "0", "shadow_lights": "0", "tree_quality": 25, "tree_meshes": 20, "max_gibs": 0, "fps_limit": 0, "fov": 90, "sss": False, "foot_ik": False, "dof": False, "motion_blur": False, "vsync": False, "strobe_off": True, "clamp_shake": True, "server_hitnotify": True, "quick_craft": True},
        },
        "sections": [
            {
                "id": "gameplay",
                "title": "PvP, сенса и камера (client.cfg)",
                "fields": [
                    {"id": "sensitivity", "label": "input.sensitivity", "type": "number", "min": 0.05, "max": 5, "step": 0.01, "default": 0.4},
                    {"id": "fov", "label": "graphics.fov (70–90)", "type": "range", "min": 70, "max": 90, "step": 1, "default": 90},
                    {"id": "fps_limit", "label": "fps.limit (0 = без лимита)", "type": "number", "min": 0, "max": 400, "step": 10, "default": 0},
                    {"id": "server_hitnotify", "label": "Серверный хитмаркер (убирает фейковые хиты)", "type": "toggle", "default": True},
                    {"id": "quick_craft", "label": "Мгновенный быстрый крафт (quickcraftdelay 0)", "type": "toggle", "default": True},
                    {"id": "clamp_shake", "label": "Снизить тряску экрана от взрывов", "type": "toggle", "default": True},
                    {"id": "strobe_off", "label": "Отключить стробоскопы на базах", "type": "toggle", "default": True},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика (client.cfg)",
                "fields": [
                    {
                        "id": "quality", "label": "Graphics Quality (0–6)", "type": "select", "default": "2",
                        "options": [
                            {"value": "0", "label": "0 (Ультра-минимум)"},
                            {"value": "1", "label": "1 (Низкое)"},
                            {"value": "2", "label": "2 (PvP стандарт)"},
                            {"value": "3", "label": "3 (Среднее)"},
                            {"value": "4", "label": "4 (Выше среднего)"},
                            {"value": "5", "label": "5 (Высокое)"},
                            {"value": "6", "label": "6 (Максимум)"},
                        ],
                    },
                    {"id": "draw_distance", "label": "Дальность прорисовки (Draw Distance)", "type": "range", "min": 500, "max": 2500, "step": 100, "default": 2000},
                    {
                        "id": "shadow_cascades", "label": "Каскады теней", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Нет теней (FPS++)"}, {"value": "1", "label": "2 каскада"}, {"value": "2", "label": "4 каскада"}],
                    },
                    {
                        "id": "shadow_lights", "label": "Источники теней (shadowlights)", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "0 (Выкл)"}, {"value": "1", "label": "1"}, {"value": "2", "label": "2"}, {"value": "3", "label": "3"}],
                    },
                    {"id": "tree_quality", "label": "Качество деревьев (tree.quality)", "type": "range", "min": 0, "max": 200, "step": 25, "default": 25},
                    {"id": "tree_meshes", "label": "Сетки деревьев (tree.meshes)", "type": "range", "min": 10, "max": 100, "step": 10, "default": 20},
                    {"id": "max_gibs", "label": "Обломки при рейде (effects.maxgibs)", "type": "range", "min": 0, "max": 500, "step": 50, "default": 0},
                    {"id": "sss", "label": "Subsurface Scattering (SSS)", "type": "toggle", "default": False},
                    {"id": "foot_ik", "label": "Foot IK и ноги от 1-го лица", "type": "toggle", "default": False},
                    {"id": "dof", "label": "Глубина резкости (DoF)", "type": "toggle", "default": False},
                    {"id": "motion_blur", "label": "Motion Blur", "type": "toggle", "default": False},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "rust_combatlog", "title": "Консоль + Combatlog + Ping/FPS", "tag": "PvP", "default_key": "f1", "default_enabled": True, "command": "bind {key} consoletoggle;console.clear;combatlog;client.ping;client.fps", "description": "F1 сразу показывает урон по врагу, пинг и FPS."},
            {"id": "rust_hoverloot", "title": "Ховер-лут (быстрый лут наведением)", "tag": "Лут", "default_key": "mouse4", "default_enabled": True, "command": "bind {key} +buttons.hoverloot", "description": "Моментально переносит предметы из ящиков и трупов."},
            {"id": "rust_autorun", "title": "Автобег (Auto-Run)", "tag": "Движение", "default_key": "q", "default_enabled": True, "command": "bind {key} forward;sprint", "description": "Бег по карте без удержания Shift+W."},
            {"id": "rust_autoattack", "title": "Авто-фарм (Auto-Attack)", "tag": "Фарм", "default_key": "z", "default_enabled": True, "command": "bind {key} attack", "description": "Добыча дерева/камня или мягкой стороны без зажатия ЛКМ."},
            {"id": "rust_crouch_toggle", "title": "Переключаемый присед (Toggle Crouch)", "tag": "Движение", "default_key": "c", "default_enabled": True, "command": "bind {key} duck", "description": "Сидеть тихо без удержания Ctrl."},
            {"id": "rust_bandage", "title": "Быстрый крафт бинта", "tag": "Крафт", "default_key": "b", "default_enabled": True, "command": "bind {key} craft.add -2072273936 1", "description": "Моментально ставит бинт в очередь крафта."},
            {"id": "rust_zoom_fov", "title": "Зум камеры (FOV 70 ↔ 90)", "tag": "Обзор", "default_key": "mouse3", "default_enabled": True, "command": "bind {key} +graphics.fov 90;graphics.fov 70", "description": "Приближает картинку при удержании кнопки."},
            {"id": "rust_headlook", "title": "Мгновенный обзор головой (Alt-look)", "tag": "Обзор", "default_key": "leftalt", "default_enabled": False, "command": "bind {key} +altlook", "description": "Осмотр по сторонам на бегу."},
            {"id": "rust_kill", "title": "Быстрый суицид (Shift+Delete)", "tag": "Утилити", "default_key": "[leftshift+delete]", "default_enabled": True, "command": "bind {key} kill", "description": "Телепорт на спальник без случайного нажатия."},
            {"id": "rust_audio_mute", "title": "Приглушить звук (вертолёт/лодка)", "tag": "Аудио", "default_key": "m", "default_enabled": False, "command": "bind {key} ~audio.master 0.8;audio.master 0.15", "description": "Быстро снижает громкость, чтобы слышать Discord."},
        ],
    },
    "tarkov": {
        "game_id": "tarkov",
        "title": "Escape from Tarkov",
        "native_binds": False,
        "has_sensitivity": False,
        "binds_note": "Graphics.ini в Tarkov — строгий JSON, поэтому он собирается 100% валидным JSON без комментариев, а выбранные комбо-бинды собираются отдельным файлом tarkov_binds.txt.",
        "launch_options": "",
        "files_meta": [
            {"id": "graphics", "filename": "Graphics.ini", "label": "Graphics.ini (Чистый JSON графики)", "format": "json_file"},
            {"id": "binds_sheet", "filename": "tarkov_binds.txt", "label": "tarkov_binds.txt (Памятка комбо-биндов)", "format": "txt", "is_reference_only": True},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "fullscreen_mode": "0", "textures": "0", "shadows": "0", "visibility": 1000, "lod_bias": 2.0, "aa": "0", "hbao": "0", "ssr": "0", "reflex": "2", "streets_low": True, "zblur": False, "chroma": False, "noise": False, "hq_color": False, "vsync": False, "fps_limit": 144},
            "medium": {"resolution": "1920x1080", "fullscreen_mode": "0", "textures": "1", "shadows": "0", "visibility": 1500, "lod_bias": 2.5, "aa": "2", "hbao": "0", "ssr": "0", "reflex": "2", "streets_low": True, "zblur": False, "chroma": False, "noise": False, "hq_color": False, "vsync": False, "fps_limit": 144},
            "high": {"resolution": "1920x1080", "fullscreen_mode": "0", "textures": "2", "shadows": "1", "visibility": 2000, "lod_bias": 3.0, "aa": "2", "hbao": "1", "ssr": "0", "reflex": "2", "streets_low": False, "zblur": False, "chroma": False, "noise": False, "hq_color": True, "vsync": False, "fps_limit": 144},
            "esports": {"resolution": "1920x1080", "fullscreen_mode": "0", "textures": "1", "shadows": "0", "visibility": 1500, "lod_bias": 2.5, "aa": "2", "hbao": "0", "ssr": "0", "reflex": "2", "streets_low": True, "zblur": False, "chroma": False, "noise": False, "hq_color": False, "vsync": False, "fps_limit": 144},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран и производительность (Graphics.ini)",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {"id": "fullscreen_mode", "label": "Режим экрана", "type": "select", "default": "0", "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Без рамки"}]},
                    {"id": "visibility", "label": "Общая видимость (OverallVisibility)", "type": "range", "min": 400, "max": 3000, "step": 100, "default": 1500},
                    {"id": "lod_bias", "label": "Детализация объектов (LodBias)", "type": "range", "min": 2.0, "max": 4.0, "step": 0.5, "default": 2.5},
                    {"id": "fps_limit", "label": "Лимит FPS в рейде", "type": "number", "min": 30, "max": 144, "step": 1, "default": 144},
                    {"id": "streets_low", "label": "Режим низких текстур на Улицах Таркова", "type": "toggle", "default": True},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Качество графики и постэффекты",
                "fields": [
                    {"id": "textures", "label": "Качество текстур", "type": "select", "default": "1", "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Среднее (Pro)"}, {"value": "2", "label": "Высокое"}]},
                    {"id": "shadows", "label": "Качество теней", "type": "select", "default": "0", "options": [{"value": "0", "label": "Низкое (светлее в зданиях)"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}, {"value": "3", "label": "Ультра"}]},
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "2", "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "FXAA"}, {"value": "2", "label": "TAA"}, {"value": "3", "label": "TAA High"}]},
                    {"id": "hbao", "label": "HBAO", "type": "select", "default": "0", "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Max Performance"}, {"value": "2", "label": "High"}]},
                    {"id": "ssr", "label": "Отражения (SSR)", "type": "select", "default": "0", "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Низкое"}, {"value": "2", "label": "Высокое"}]},
                    {"id": "reflex", "label": "NVIDIA Reflex", "type": "select", "default": "2", "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}, {"value": "2", "label": "Вкл + Ускорение"}]},
                    {"id": "zblur", "label": "Z-Blur", "type": "toggle", "default": False},
                    {"id": "chroma", "label": "Хроматические аберрации", "type": "toggle", "default": False},
                    {"id": "noise", "label": "Шум (Noise)", "type": "toggle", "default": False},
                    {"id": "hq_color", "label": "High Quality Color", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "eft_breath", "title": "Задержка дыхания на отпускание ПКМ", "tag": "Стрельба", "default_key": "ПКМ (Release)", "default_enabled": True, "description": "Автоматическая стабилизация прицела при входе в ADS."},
            {"id": "eft_malfunction", "title": "Осмотр + Устранение клина одной кнопкой", "tag": "Обязательно", "default_key": "L (Press/Release)", "default_enabled": True, "description": "Press = Inspect Weapon, Release = Fix Malfunction."},
            {"id": "eft_combo_heal", "title": "Комбо-хил: Гемостатик + Аптечка", "tag": "Медицина", "default_key": "4 (Press/Release)", "default_enabled": True, "description": "Press = тяжёлое кровотечение, Release = аптечка."},
            {"id": "eft_drop_bag", "title": "Мгновенный сброс рюкзака перед боем", "tag": "PvP", "default_key": "Z", "default_enabled": True, "description": "Убирает перевес и шум в начале файта."},
            {"id": "eft_discard", "title": "Быстрый выброс предмета (Discard)", "tag": "Лут", "default_key": "U / Ctrl+ПКМ", "default_enabled": True, "description": "Моментальная очистка слотов при луте."},
            {"id": "eft_lean", "title": "Наклоны на боковые кнопки мыши", "tag": "Пики", "default_key": "Mouse4 / Mouse5", "default_enabled": True, "description": "Пики с полным контролем движения WASD."},
            {"id": "eft_scope_zoom", "title": "Смена кратности прицела", "tag": "Стрельба", "default_key": "Alt + ПКМ", "default_enabled": False, "description": "Удобное переключение 1× / 6× на оптике."},
        ],
    },
    "marvel_rivals": {
        "game_id": "marvel_rivals",
        "title": "Marvel Rivals",
        "native_binds": False,
        "has_sensitivity": False,
        "binds_note": "Графика Unreal Engine 5 (Lumen GI, отражения, тени, масштаб рендера) записывается напрямую в GameUserSettings.ini. Выбранные бинды добавляются комментарием-памяткой.",
        "launch_options": "",
        "files_meta": [
            {"id": "ini", "filename": "GameUserSettings.ini", "label": "GameUserSettings.ini (Графика UE5 + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 70, "gi": "0", "reflections": "0", "view_distance": "0", "aa": "0", "shadows": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0", "vsync": False, "fps_limit": 0},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 85, "gi": "0", "reflections": "0", "view_distance": "1", "aa": "1", "shadows": "0", "post_process": "1", "textures": "1", "effects": "1", "foliage": "0", "vsync": False, "fps_limit": 0},
            "high": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "gi": "1", "reflections": "1", "view_distance": "2", "aa": "2", "shadows": "2", "post_process": "2", "textures": "2", "effects": "2", "foliage": "1", "vsync": False, "fps_limit": 0},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 90, "gi": "0", "reflections": "0", "view_distance": "1", "aa": "0", "shadows": "0", "post_process": "0", "textures": "1", "effects": "0", "foliage": "0", "vsync": False, "fps_limit": 0},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран и производительность",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {"id": "window_mode", "label": "Режим окна", "type": "select", "default": "0", "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Без рамки"}]},
                    {"id": "res_quality", "label": "Масштаб рендера (%)", "type": "range", "min": 60, "max": 100, "step": 5, "default": 90},
                    {"id": "fps_limit", "label": "Лимит FPS (0 = без лимита)", "type": "number", "min": 0, "max": 500, "step": 10, "default": 0},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика Unreal Engine 5",
                "fields": [
                    {"id": "gi", "label": "Global Illumination (Lumen)", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "reflections", "label": "Отражения (Reflections)", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "shadows", "label": "Тени", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "textures", "label": "Текстуры", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "view_distance", "label": "Детализация моделей", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "effects", "label": "Эффекты способностей", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "post_process", "label": "Постобработка", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "foliage", "label": "Растительность", "type": "select", "default": "0", "options": UE_QUALITY_4},
                ],
            },
        ],
        "binds": [
            {"id": "mr_melee", "title": "Ближний бой (Quick Melee)", "tag": "Комбо", "default_key": "Mouse4", "default_enabled": True, "description": "Кансел анимаций и комбо вблизи (Spider-Man, Magik, Strange)."},
            {"id": "mr_ping", "title": "Пинг врага / дайвера", "tag": "Инфа", "default_key": "Mouse3", "default_enabled": True, "description": "Быстро подсвечивает фланкера команде."},
            {"id": "mr_teamup", "title": "Team-Up способность", "tag": "Способности", "default_key": "Mouse5", "default_enabled": True, "description": "Удобный каст командного скилла."},
            {"id": "mr_heal", "title": "Запрос лечения", "tag": "Инфа", "default_key": "X", "default_enabled": True, "description": "Мгновенный сигнал саппортам."},
            {"id": "mr_descend", "title": "Снижение высоты полёта", "tag": "Движение", "default_key": "Left Ctrl", "default_enabled": True, "description": "Для Iron Man, Storm, Human Torch."},
            {"id": "mr_jump", "title": "Прыжок на колёсико вниз", "tag": "Движение", "default_key": "MWheelDown", "default_enabled": False, "description": "Дополнительный бинд прыжка для мобильных героев."},
        ],
    },
    "the_finals": {
        "game_id": "the_finals",
        "title": "THE FINALS",
        "native_binds": False,
        "has_sensitivity": False,
        "binds_note": "Графика UE5 (RTX GI, дальность, тени, эффекты разрушений) записывается напрямую в GameUserSettings.ini. Выбранные бинды добавляются комментарием-памяткой.",
        "launch_options": "",
        "files_meta": [
            {"id": "ini", "filename": "GameUserSettings.ini", "label": "GameUserSettings.ini (Графика UE5 + памятка биндов)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 75, "gi": "0", "reflections": "0", "view_distance": "0", "aa": "0", "shadows": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0", "vsync": False, "fps_limit": 0},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 90, "gi": "0", "reflections": "0", "view_distance": "1", "aa": "1", "shadows": "0", "post_process": "0", "textures": "1", "effects": "0", "foliage": "0", "vsync": False, "fps_limit": 0},
            "high": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "gi": "1", "reflections": "1", "view_distance": "2", "aa": "2", "shadows": "2", "post_process": "1", "textures": "2", "effects": "2", "foliage": "1", "vsync": False, "fps_limit": 0},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 90, "gi": "0", "reflections": "0", "view_distance": "1", "aa": "0", "shadows": "0", "post_process": "0", "textures": "1", "effects": "0", "foliage": "0", "vsync": False, "fps_limit": 0},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран и производительность",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {"id": "window_mode", "label": "Режим окна", "type": "select", "default": "0", "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Без рамки"}]},
                    {"id": "res_quality", "label": "Масштаб рендера (%)", "type": "range", "min": 65, "max": 100, "step": 5, "default": 90},
                    {"id": "fps_limit", "label": "Лимит FPS (0 = без лимита)", "type": "number", "min": 0, "max": 500, "step": 10, "default": 0},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика (RTX GI и разрушения)",
                "fields": [
                    {
                        "id": "gi", "label": "RTX Global Illumination", "type": "select", "default": "0",
                        "options": [{"value": "0", "label": "Static (главный буст FPS)"}, {"value": "1", "label": "Dynamic Low"}, {"value": "2", "label": "Dynamic Medium"}, {"value": "3", "label": "Dynamic High"}],
                    },
                    {"id": "view_distance", "label": "Дальность прорисовки", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "textures", "label": "Текстуры", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "shadows", "label": "Тени", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "effects", "label": "Эффекты разрушений", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "reflections", "label": "Отражения", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "post_process", "label": "Постобработка", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "foliage", "label": "Листва", "type": "select", "default": "0", "options": UE_QUALITY_4},
                ],
            },
        ],
        "binds": [
            {"id": "tf_gadget1", "title": "Гаджет 1 (прямой выбор)", "tag": "Обязательно", "default_key": "2", "default_enabled": True, "description": "Быстрый выбор без колеса гаджетов."},
            {"id": "tf_gadget2", "title": "Гаджет 2 (дефиб / джамппад)", "tag": "Обязательно", "default_key": "Mouse4", "default_enabled": True, "description": "Мгновенный джамппад или дефибриллятор."},
            {"id": "tf_gadget3", "title": "Гаджет 3 (граната / зиплайн)", "tag": "Обязательно", "default_key": "Mouse5", "default_enabled": True, "description": "Быстрая активация третьего гаджета."},
            {"id": "tf_spec", "title": "Специализация класса", "tag": "Способности", "default_key": "Q", "default_enabled": True, "description": "Рывок, хил-бим, купол или крюк."},
            {"id": "tf_melee", "title": "Быстрый ближний бой", "tag": "Бой", "default_key": "F", "default_enabled": True, "description": "Добивание 40 HP вблизи."},
            {"id": "tf_crouch", "title": "Удержание приседания (Slide-Jump)", "tag": "Движение", "default_key": "Left Ctrl", "default_enabled": True, "description": "Подкаты по склонам и банихоп."},
            {"id": "tf_ping", "title": "Пинг врага", "tag": "Инфа", "default_key": "Mouse3", "default_enabled": True, "description": "Мгновенная метка цели."},
        ],
    },
    "deadlock": {
        "game_id": "deadlock",
        "title": "Deadlock",
        "native_binds": True,
        "has_sensitivity": True,
        "binds_note": "Source 2 поддерживает полноценный autoexec.cfg! Сенса и выбранные бинды собираются в autoexec.cfg, а графика — в video.txt.",
        "launch_options": "+exec autoexec.cfg -novid",
        "files_meta": [
            {"id": "autoexec", "filename": "autoexec.cfg", "label": "autoexec.cfg (Сенса + Бинды)", "format": "cfg"},
            {"id": "video", "filename": "video.txt", "label": "video.txt (Графика Source 2)", "format": "vdf"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "fullscreen", "particles": "0", "shaders": "0", "ao": "0", "fsr": "2", "reflex": "2", "vsync": False, "fps_max": 0},
            "medium": {"resolution": "1920x1080", "window_mode": "fullscreen", "particles": "1", "shaders": "0", "ao": "0", "fsr": "0", "reflex": "2", "vsync": False, "fps_max": 0},
            "high": {"resolution": "1920x1080", "window_mode": "fullscreen", "particles": "2", "shaders": "1", "ao": "1", "fsr": "0", "reflex": "2", "vsync": False, "fps_max": 0},
            "esports": {"resolution": "1920x1080", "window_mode": "fullscreen", "particles": "0", "shaders": "0", "ao": "0", "fsr": "0", "reflex": "2", "vsync": False, "fps_max": 0},
        },
        "sections": [
            {
                "id": "gameplay",
                "title": "Сенса и производительность (autoexec.cfg)",
                "fields": [
                    {"id": "sensitivity", "label": "sensitivity", "type": "number", "min": 0.05, "max": 20, "step": 0.01, "default": 1.2},
                    {"id": "fps_max", "label": "fps_max (0 = без лимита)", "type": "number", "min": 0, "max": 500, "step": 10, "default": 0},
                    {"id": "telemetry_hud", "label": "Телеметрия FPS / Ping", "type": "toggle", "default": True},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика Source 2 (video.txt)",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {"id": "window_mode", "label": "Режим экрана", "type": "select", "default": "fullscreen", "options": [{"value": "fullscreen", "label": "Полноэкранный"}, {"value": "borderless", "label": "Без рамки"}]},
                    {"id": "particles", "label": "Качество частиц", "type": "select", "default": "0", "options": [{"value": "0", "label": "Низкое (чистые 6v6 файты)"}, {"value": "1", "label": "Среднее"}, {"value": "2", "label": "Высокое"}]},
                    {"id": "shaders", "label": "Качество шейдеров", "type": "select", "default": "0", "options": [{"value": "0", "label": "Низкое"}, {"value": "1", "label": "Высокое"}]},
                    {"id": "ao", "label": "Ambient Occlusion", "type": "select", "default": "0", "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}]},
                    {"id": "fsr", "label": "FSR Upscaling", "type": "select", "default": "0", "options": [{"value": "0", "label": "Выкл (Натив — чёткие души)"}, {"value": "1", "label": "Качество"}, {"value": "2", "label": "Производительность"}]},
                    {"id": "reflex", "label": "NVIDIA Reflex", "type": "select", "default": "2", "options": [{"value": "0", "label": "Выкл"}, {"value": "1", "label": "Вкл"}, {"value": "2", "label": "Вкл + Ускорение"}]},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "dl_melee", "title": "Ближний бой (Melee)", "tag": "Бой", "default_key": "mouse4", "default_enabled": True, "command": 'bind "{key}" "+in_mantle"', "description": "Удобный быстрый/тяжёлый удар в файте."},
            {"id": "dl_parry", "title": "Парирование (Parry)", "tag": "Бой", "default_key": "f", "default_enabled": True, "command": 'bind "{key}" "+in_parry"', "description": "Мгновенная реакция на тяжёлый удар соперника."},
            {"id": "dl_item1", "title": "Активный предмет 1", "tag": "Предметы", "default_key": "z", "default_enabled": True, "command": 'bind "{key}" "+in_item1"', "description": "Слот активного предмета рядом с WASD."},
            {"id": "dl_item2", "title": "Активный предмет 2", "tag": "Предметы", "default_key": "x", "default_enabled": True, "command": 'bind "{key}" "+in_item2"', "description": "Второй активный предмет."},
            {"id": "dl_item3", "title": "Активный предмет 3", "tag": "Предметы", "default_key": "c", "default_enabled": True, "command": 'bind "{key}" "+in_item3"', "description": "Третий активный предмет."},
            {"id": "dl_item4", "title": "Активный предмет 4", "tag": "Предметы", "default_key": "v", "default_enabled": True, "command": 'bind "{key}" "+in_item4"', "description": "Четвёртый активный предмет."},
            {"id": "dl_dash", "title": "Рывок (Dash / Roll)", "tag": "Движение", "default_key": "shift", "default_enabled": True, "command": 'bind "{key}" "+in_move_sprint"', "description": "Для комбо Dash-Jump по карте."},
            {"id": "dl_quick_a1", "title": "Быстрый каст способности 1", "tag": "Способности", "default_key": "q", "default_enabled": False, "command": 'bind "{key}" "+in_ability1;+attack;-in_ability1;-attack"', "description": "Мгновенный каст способности 1 одним нажатием."},
        ],
    },
    "minecraft": {
        "game_id": "minecraft",
        "title": "Minecraft Java",
        "native_binds": True,
        "has_sensitivity": True,
        "binds_note": "И графика, и ВСЕ выбранные бинды (key_key.*) записываются напрямую в настоящий options.txt и сразу применяются в Minecraft Java!",
        "launch_options": "",
        "files_meta": [
            {"id": "options", "filename": "options.txt", "label": "options.txt (Графика + Сенса + Бинды)", "format": "colon_kv"},
        ],
        "presets": {
            "low": {"graphics_mode": "0", "render_distance": 6, "sim_distance": 5, "ao": False, "clouds": '"false"', "particles": "2", "entity_shadows": False, "vsync": False, "max_fps": 260, "fov": 90, "fov_effects": 0.0, "raw_input": True, "toggle_sprint": True, "toggle_crouch": False},
            "medium": {"graphics_mode": "0", "render_distance": 12, "sim_distance": 8, "ao": True, "clouds": '"fast"', "particles": "1", "entity_shadows": True, "vsync": False, "max_fps": 260, "fov": 90, "fov_effects": 0.5, "raw_input": True, "toggle_sprint": True, "toggle_crouch": False},
            "high": {"graphics_mode": "1", "render_distance": 18, "sim_distance": 12, "ao": True, "clouds": '"true"', "particles": "0", "entity_shadows": True, "vsync": False, "max_fps": 260, "fov": 90, "fov_effects": 1.0, "raw_input": True, "toggle_sprint": True, "toggle_crouch": False},
            "esports": {"graphics_mode": "0", "render_distance": 10, "sim_distance": 6, "ao": False, "clouds": '"false"', "particles": "1", "entity_shadows": False, "vsync": False, "max_fps": 260, "fov": 90, "fov_effects": 0.0, "raw_input": True, "toggle_sprint": True, "toggle_crouch": False},
        },
        "sections": [
            {
                "id": "gameplay",
                "title": "Управление, FOV и сенса (options.txt)",
                "fields": [
                    {"id": "sensitivity", "label": "Чувствительность мыши (% · 100 = стандарт)", "type": "number", "min": 1, "max": 200, "step": 1, "default": 100},
                    {"id": "fov", "label": "Поле зрения (FOV)", "type": "range", "min": 70, "max": 110, "step": 1, "default": 90},
                    {"id": "fov_effects", "label": "Эффекты FOV при спринте (0 = не сбивает аим)", "type": "range", "min": 0.0, "max": 1.0, "step": 0.1, "default": 0.0},
                    {"id": "raw_input", "label": "Raw Mouse Input (прямой ввод мыши)", "type": "toggle", "default": True},
                    {"id": "toggle_sprint", "label": "Постоянный спринт (Toggle Sprint)", "type": "toggle", "default": True},
                    {"id": "toggle_crouch", "label": "Переключаемое приседание (Toggle Sneak)", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика и производительность",
                "fields": [
                    {"id": "graphics_mode", "label": "Режим графики", "type": "select", "default": "0", "options": [{"value": "0", "label": "Быстрая (Fast)"}, {"value": "1", "label": "Детальная (Fancy)"}, {"value": "2", "label": "Потрясающая (Fabulous)"}]},
                    {"id": "render_distance", "label": "Дальность прорисовки (чанки)", "type": "range", "min": 4, "max": 32, "step": 1, "default": 10},
                    {"id": "sim_distance", "label": "Дальность симуляции (чанки)", "type": "range", "min": 5, "max": 16, "step": 1, "default": 6},
                    {"id": "max_fps", "label": "Макс. FPS (260 = без лимита)", "type": "range", "min": 60, "max": 260, "step": 10, "default": 260},
                    {"id": "clouds", "label": "Облака", "type": "select", "default": '"false"', "options": [{"value": '"false"', "label": "Выкл"}, {"value": '"fast"', "label": "Быстрые"}, {"value": '"true"', "label": "Детальные"}]},
                    {"id": "particles", "label": "Частицы", "type": "select", "default": "1", "options": [{"value": "0", "label": "Все"}, {"value": "1", "label": "Уменьшенные (PvP)"}, {"value": "2", "label": "Минимум"}]},
                    {"id": "ao", "label": "Мягкое освещение (Smooth Lighting)", "type": "toggle", "default": False},
                    {"id": "entity_shadows", "label": "Тени сущностей", "type": "toggle", "default": False},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
        ],
        "binds": [
            {"id": "mc_sprint", "title": "Спринт", "tag": "PvP", "default_key": "Left Ctrl", "default_enabled": True, "mc_key_id": "key_key.sprint", "description": "В связке с Toggle Sprint достаточно нажать один раз."},
            {"id": "mc_offhand", "title": "Смена второй руки (щит / тотем)", "tag": "PvP", "default_key": "F", "default_enabled": True, "mc_key_id": "key_key.swapOffhand", "description": "Моментальная смена щита или тотема бессмертия."},
            {"id": "mc_perspective", "title": "Смена камеры (F5 / 3-е лицо)", "tag": "Обзор", "default_key": "V", "default_enabled": True, "mc_key_id": "key_key.togglePerspective", "description": "Осмотр вокруг себя рядом с WASD."},
            {"id": "mc_hotbar5", "title": "Слот хотбара 5", "tag": "Хотбар", "default_key": "R", "default_enabled": True, "mc_key_id": "key_key.hotbar.5", "description": "Быстрый доступ к блокам/хилу без тягания пальцев."},
            {"id": "mc_hotbar6", "title": "Слот хотбара 6", "tag": "Хотбар", "default_key": "C", "default_enabled": True, "mc_key_id": "key_key.hotbar.6", "description": "Быстрый доступ к жемчугу/зельям."},
            {"id": "mc_hotbar7", "title": "Слот хотбара 7", "tag": "Хотбар", "default_key": "X", "default_enabled": True, "mc_key_id": "key_key.hotbar.7", "description": "Удобный хоткей для 7-го слота."},
            {"id": "mc_hotbar8", "title": "Слот хотбара 8", "tag": "Хотбар", "default_key": "Mouse4", "default_enabled": True, "mc_key_id": "key_key.hotbar.8", "description": "Боковая кнопка мыши для ведра воды или еды."},
            {"id": "mc_hotbar9", "title": "Слот хотбара 9", "tag": "Хотбар", "default_key": "Mouse5", "default_enabled": True, "mc_key_id": "key_key.hotbar.9", "description": "Боковая кнопка мыши для тотема или факелов."},
            {"id": "mc_sneak", "title": "Приседание (Sneak)", "tag": "Движение", "default_key": "Left Shift", "default_enabled": False, "mc_key_id": "key_key.sneak", "description": "Классический спидбриджинг."},
            {"id": "mc_drop", "title": "Выбросить предмет", "tag": "Инвентарь", "default_key": "Q", "default_enabled": False, "mc_key_id": "key_key.drop", "description": "Можно перенести на P, чтобы не ронять меч в PvP."},
        ],
    },
    "dbd": {
        "game_id": "dbd",
        "title": "Dead by Daylight",
        "native_binds": False,
        "has_sensitivity": True,
        "binds_note": "Графика UE5, лимит 120 FPS и чувствительность Killer/Survivor записываются напрямую в GameUserSettings.ini. Бинды сохраняются памяткой в конце файла.",
        "launch_options": "-dx12 -USEALLAVAILABLECORES",
        "files_meta": [
            {"id": "ini", "filename": "GameUserSettings.ini", "label": "GameUserSettings.ini (Графика UE5 + Сенса)", "format": "ini"},
        ],
        "presets": {
            "low": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 80, "fps_limit": 120, "vsync": False, "sensitivity": 50, "view_distance": "0", "aa": "0", "shadows": "0", "post_process": "0", "textures": "0", "effects": "0", "foliage": "0"},
            "medium": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "fps_limit": 120, "vsync": False, "sensitivity": 50, "view_distance": "1", "aa": "1", "shadows": "0", "post_process": "0", "textures": "1", "effects": "0", "foliage": "0"},
            "high": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "fps_limit": 120, "vsync": False, "sensitivity": 50, "view_distance": "2", "aa": "2", "shadows": "2", "post_process": "1", "textures": "2", "effects": "2", "foliage": "1"},
            "esports": {"resolution": "1920x1080", "window_mode": "0", "res_quality": 100, "fps_limit": 120, "vsync": False, "sensitivity": 50, "view_distance": "1", "aa": "0", "shadows": "0", "post_process": "0", "textures": "1", "effects": "0", "foliage": "0"},
        },
        "sections": [
            {
                "id": "display",
                "title": "Экран и мышь",
                "fields": [
                    {"id": "resolution", "label": "Разрешение экрана", "type": "select", "default": "1920x1080", "options": RESOLUTION_OPTIONS},
                    {"id": "window_mode", "label": "Режим окна", "type": "select", "default": "0", "options": [{"value": "0", "label": "Полноэкранный"}, {"value": "1", "label": "Без рамки"}]},
                    {"id": "res_quality", "label": "Масштаб рендера (%)", "type": "range", "min": 65, "max": 100, "step": 5, "default": 100},
                    {"id": "fps_limit", "label": "Лимит FPS (до 120)", "type": "number", "min": 60, "max": 120, "step": 10, "default": 120},
                    {"id": "sensitivity", "label": "Чувствительность мыши (0–100%)", "type": "number", "min": 0, "max": 100, "step": 1, "default": 50},
                    {"id": "vsync", "label": "V-Sync", "type": "toggle", "default": False},
                ],
            },
            {
                "id": "graphics",
                "title": "Графика Unreal Engine 5",
                "fields": [
                    {"id": "shadows", "label": "Тени (Low = светлее карты)", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "post_process", "label": "Постобработка (туман / темнота)", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "textures", "label": "Текстуры", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "view_distance", "label": "Дальность прорисовки", "type": "select", "default": "1", "options": UE_QUALITY_4},
                    {"id": "effects", "label": "Эффекты", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "aa", "label": "Сглаживание", "type": "select", "default": "0", "options": UE_QUALITY_4},
                    {"id": "foliage", "label": "Растительность", "type": "select", "default": "0", "options": UE_QUALITY_4},
                ],
            },
        ],
        "binds": [
            {"id": "dbd_skillcheck", "title": "Skill Check на боковую кнопку", "tag": "Выживший", "default_key": "Mouse4", "default_enabled": True, "description": "Точный Great Skill Check без отрыва от движения."},
            {"id": "dbd_action", "title": "Действия (паллеты / окна)", "tag": "Обязательно", "default_key": "Space", "default_enabled": True, "description": "Отделено от лечения и починки."},
            {"id": "dbd_interact", "title": "Взаимодействие (генератор / лечение)", "tag": "Обязательно", "default_key": "Mouse1", "default_enabled": True, "description": "Убирает случайное лечение возле паллеты."},
            {"id": "dbd_perk", "title": "Активация перка (Dead Hard)", "tag": "Выживший", "default_key": "E", "default_enabled": True, "description": "Мгновенный прожим в погоне."},
            {"id": "dbd_turn", "title": "Поворот камеры Q / E (Убийца)", "tag": "Убийца", "default_key": "Q / E", "default_enabled": True, "description": "Максимальный разворот на Билли, Они и Блайте."},
        ],
    },
}


# ==============================================================================
# Helpers to resolve values, compile selected binds, and serialize each format
# ==============================================================================


def get_builder_schema(game_id: str) -> dict[str, Any]:
    gid = str(game_id or "").strip().lower()
    schema = CONFIG_BUILDER_SCHEMAS.get(gid)
    if schema is None:
        raise KeyError(f"Сборщик конфига для игры '{game_id}' не поддерживается.")
    return {
        **schema,
        "preset_buttons": list(PRESET_BUTTONS),
    }


def list_builder_supported_games() -> list[str]:
    return list(CONFIG_BUILDER_SCHEMAS.keys())


def _resolve_values(schema: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    preset_id = str(payload.get("preset") or "esports").strip().lower()
    preset_defaults = schema["presets"].get(preset_id) or schema["presets"]["esports"]
    raw_values = payload.get("values") if isinstance(payload.get("values"), dict) else {}

    resolved: dict[str, Any] = {}
    for sec in schema["sections"]:
        for field in sec["fields"]:
            fid = field["id"]
            default_val = preset_defaults.get(fid, field.get("default"))
            raw = raw_values.get(fid, default_val)
            ftype = field["type"]
            if ftype == "toggle":
                resolved[fid] = _as_bool(raw, bool(default_val))
            elif ftype == "select":
                resolved[fid] = _as_choice(raw, field["options"], str(default_val))
            elif ftype in ("number", "range"):
                lo = float(field.get("min", 0))
                hi = float(field.get("max", 10000))
                step = float(field.get("step", 1))
                if step >= 1 and float(default_val).is_integer():
                    resolved[fid] = _as_int(raw, int(default_val), int(lo), int(hi))
                else:
                    resolved[fid] = _as_float(raw, float(default_val), lo, hi)
            else:
                resolved[fid] = str(raw if raw is not None else default_val)
    return resolved


def _resolve_binds(schema: dict[str, Any], payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Return (enabled_catalog_binds, custom_binds) with sanitized keys & commands."""
    raw_binds = payload.get("binds") if isinstance(payload.get("binds"), dict) else None
    enabled: list[dict[str, Any]] = []
    for item in schema.get("binds", []):
        bid = item["id"]
        if raw_binds is not None and bid in raw_binds and isinstance(raw_binds[bid], dict):
            entry = raw_binds[bid]
            is_on = _as_bool(entry.get("enabled"), item.get("default_enabled", False))
            key = _clean_key(entry.get("key"), fallback=item["default_key"])
        else:
            is_on = bool(item.get("default_enabled", False))
            key = item["default_key"]
        if not is_on:
            continue
        enabled.append({**item, "key": key})

    custom: list[dict[str, str]] = []
    raw_custom = payload.get("custom_binds")
    if isinstance(raw_custom, list):
        for row in raw_custom[:30]:
            if not isinstance(row, dict):
                continue
            k = _clean_key(row.get("key"))
            cmd = _clean_cmd(row.get("command") or row.get("action"))
            if k and cmd:
                custom.append({"key": k, "command": cmd})
    return enabled, custom


def _format_comment_binds(
    enabled: list[dict[str, Any]],
    custom: list[dict[str, str]],
    prefix: str = ";",
) -> list[str]:
    if not enabled and not custom:
        return []
    lines = [
        "",
        f"{prefix} ==========================================",
        f"{prefix}  GameEdit — Выбранные бинды (памятка)",
        f"{prefix} ==========================================",
    ]
    for b in enabled:
        lines.append(f"{prefix} [{b['key']}] {b['title']} — {b.get('description', '')}")
    for c in custom:
        lines.append(f"{prefix} [{c['key']}] {c['command']}")
    return lines


def _render_ini_standalone(
    title: str,
    sections: dict[str, dict[str, str]],
    comment_lines: list[str],
) -> str:
    out: list[str] = [
        "; ==========================================",
        f";  GameEdit Config Builder — {title}",
        "; ==========================================",
        "",
    ]
    for sec, kvs in sections.items():
        out.append(f"[{sec}]")
        for k, v in kvs.items():
            out.append(f"{k}={v}")
        out.append("")
    if comment_lines:
        out.extend(comment_lines)
        out.append("")
    return "\n".join(out)


def _render_vdf_standalone(root_name: str, kv: dict[str, str]) -> str:
    lines = [f'"{root_name}"', "{"]
    for k, v in kv.items():
        lines.append(f'\t"{k}"\t\t"{v}"')
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def _build_ue_ini_game(
    game_id: str,
    schema: dict[str, Any],
    vals: dict[str, Any],
    enabled_binds: list[dict[str, Any]],
    custom_binds: list[dict[str, str]],
) -> dict[str, Any]:
    w, h = _split_res(vals.get("resolution", "1920x1080"))
    sg: dict[str, str] = {
        "sg.ResolutionQuality": f"{float(vals.get('res_quality', 100)):.6f}",
        "sg.ViewDistanceQuality": str(vals.get("view_distance", "0")),
        "sg.AntiAliasingQuality": str(vals.get("aa", "0")),
        "sg.ShadowQuality": str(vals.get("shadows", "0")),
        "sg.PostProcessQuality": str(vals.get("post_process", "0")),
        "sg.TextureQuality": str(vals.get("textures", "0")),
        "sg.EffectsQuality": str(vals.get("effects", "0")),
        "sg.FoliageQuality": str(vals.get("foliage", "0")),
        "sg.ShadingQuality": str(vals.get("shading", vals.get("effects", "0"))),
    }
    if "gi" in vals:
        sg["sg.GlobalIlluminationQuality"] = str(vals["gi"])
    if "reflections" in vals:
        sg["sg.ReflectionQuality"] = str(vals["reflections"])

    section_map = {
        "valorant": "/Script/ShooterGame.ShooterGameUserSettings",
        "fortnite": "/Script/FortniteGame.FortGameUserSettings",
        "pubg": "/Script/TslGame.TslGameUserSettings",
        "marvel_rivals": "/Script/Marvel.MarvelGameUserSettings",
        "the_finals": "/Script/Discovery.DiscoveryGameUserSettings",
        "dbd": "/Script/DeadByDaylight.DBDGameUserSettings",
    }
    extra_sec = section_map[game_id]
    extra_kv: dict[str, str] = {
        "bUseVSync": "True" if vals.get("vsync") else "False",
        "ResolutionSizeX": str(w),
        "ResolutionSizeY": str(h),
        "LastUserConfirmedResolutionSizeX": str(w),
        "LastUserConfirmedResolutionSizeY": str(h),
        "FullscreenMode": str(vals.get("window_mode", "0")),
    }
    if "fps_limit" in vals:
        extra_kv["FrameRateLimit"] = f"{float(vals['fps_limit']):.6f}"
    if game_id == "valorant":
        extra_kv["bShouldLetterbox"] = "False"
    elif game_id == "fortnite":
        extra_kv["bMotionBlur"] = "True" if vals.get("motion_blur") else "False"
        extra_kv["bShowGrass"] = "True" if vals.get("show_grass") else "False"
        extra_kv["bPreferD3D12InGame"] = "True" if vals.get("render_api") == "dx12" else "False"
    elif game_id == "pubg":
        extra_kv["bMotionBlur"] = "True" if vals.get("motion_blur") else "False"
        extra_kv["Sharpen"] = "True" if vals.get("sharpen") else "False"
        extra_kv["FpsCameraFov"] = f"{float(vals.get('fov', 103)):.6f}"
        sens_v = float(vals.get("sensitivity", 35))
        last_conv = 0.02 * (10.0 ** ((sens_v - 50.0) / 50.0))
        extra_kv["NormalMouseSensitivity"] = f"{sens_v:.2f}"
        extra_kv["LastConvertedMouseSensitivity"] = f"{last_conv:.6f}"
    elif game_id == "dbd":
        sens_int = max(0, min(100, int(round(float(vals.get("sensitivity", 50))))))
        fps_int = max(60, min(120, int(round(float(vals.get("fps_limit", 120))))))
        extra_kv["FPSLimit"] = str(fps_int)
        extra_kv["AutoQuality"] = "False"
        extra_kv["KillerMouseSensitivity"] = str(sens_int)
        extra_kv["SurvivorMouseSensitivity"] = str(sens_int)

    ini_updates = {"ScalabilityGroups": sg, extra_sec: extra_kv}
    comments = _format_comment_binds(enabled_binds, custom_binds, prefix=";")
    content = _render_ini_standalone(schema["title"], ini_updates, comments)
    patch_ops_out: dict[str, Any] = {"ini": ini_updates}
    if game_id == "pubg":
        patch_ops_out["pubg_sens"] = float(vals.get("sensitivity", 35))
    return {
        "files": [
            {
                "id": "ini",
                "filename": "GameUserSettings.ini",
                "label": schema["files_meta"][0]["label"],
                "format": "ini",
                "content": content,
                "line_count": len(content.splitlines()),
                "is_reference_only": False,
            }
        ],
        "patch_ops": patch_ops_out,
    }


def build_game_config(game_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Assemble full game-accurate config file(s) from UI selections for any of the 14 games."""
    gid = str(game_id or "").strip().lower()
    schema = CONFIG_BUILDER_SCHEMAS.get(gid)
    if schema is None:
        raise KeyError(f"Сборщик конфига для игры '{game_id}' не поддерживается.")

    data = payload or {}
    vals = _resolve_values(schema, data)
    enabled_binds, custom_binds = _resolve_binds(schema, data)

    files: list[dict[str, Any]] = []
    patch_ops: dict[str, Any] = {}

    if gid == "cs2":
        w, h = _split_res(vals["resolution"])
        sens = float(vals["sensitivity"])
        zoom = float(vals["zoom_sensitivity_ratio"])
        myaw = float(vals["m_yaw"])
        fps_max = int(vals["fps_max"])
        vm = str(vals["viewmodel_preset"])
        radar = float(vals["radar_scale"])

        ae_lines = [
            "// ==========================================",
            "//  GameEdit Config Builder — Counter-Strike 2",
            "//  Путь: ...\\Counter-Strike Global Offensive\\game\\csgo\\cfg\\autoexec.cfg",
            "//  Параметр запуска Steam: +exec autoexec.cfg",
            "// ==========================================",
            "",
            "// --- Мышь и чувствительность ---",
            f"sensitivity {sens:.3f}",
            f"zoom_sensitivity_ratio {zoom:.4f}",
            f"m_yaw {myaw:.5f}".rstrip("0").rstrip(".") if abs(myaw - 0.022) > 1e-6 else "m_yaw 0.022",
            "",
            "// --- Производительность и сеть ---",
            f"fps_max {fps_max}",
            "rate 786432",
            "engine_low_latency_sleep_after_client_tick true",
        ]
        if vals.get("telemetry_hud"):
            ae_lines.extend(
                [
                    "cl_hud_telemetry_frametime_show 2",
                    "cl_hud_telemetry_ping_show 2",
                    "cl_hud_telemetry_net_misdelivery_show 2",
                ]
            )
        ae_lines.extend(
            [
                "",
                "// --- Радар и геймплей ---",
                f"cl_radar_scale {radar:.2f}",
                "cl_radar_always_centered 0",
                "cl_radar_rotate 1",
            ]
        )
        if vals.get("disable_silencer"):
            ae_lines.append("cl_silencer_mode 0")

        vm_map = {
            "classic": ("viewmodel_presetpos 3", "viewmodel_fov 68", "viewmodel_offset_x 2.5", "viewmodel_offset_y 0", "viewmodel_offset_z -1.5"),
            "desktop": ("viewmodel_presetpos 1", "viewmodel_fov 60", "viewmodel_offset_x 1", "viewmodel_offset_y 1", "viewmodel_offset_z -1"),
            "pro_compact": ("viewmodel_fov 68", "viewmodel_offset_x 2.5", "viewmodel_offset_y 2", "viewmodel_offset_z -2"),
        }
        ae_lines.extend(["", f"// --- Viewmodel ({vm}) ---", *vm_map.get(vm, vm_map["classic"])])

        if enabled_binds or custom_binds:
            ae_lines.extend(["", "// --- Выбранные бинды ---"])
            for b in enabled_binds:
                cmd = b["command"].format(key=b["key"].lower())
                ae_lines.append(f"{cmd} // {b['title']}")
            for c in custom_binds:
                raw_cmd = c["command"]
                if raw_cmd.lower().startswith(("bind ", "alias ")):
                    ae_lines.append(raw_cmd)
                else:
                    ae_lines.append(f'bind "{c["key"].lower()}" "{raw_cmd}"')

        crosshair_cmds = str(data.get("crosshair_commands") or "").strip()
        if vals.get("include_crosshair") and crosshair_cmds:
            ae_lines.extend(["", "// --- Прицел (из Crosshair Lab) ---", crosshair_cmds])

        ae_lines.extend(["", "host_writeconfig", 'echo "[GameEdit] CS2 autoexec.cfg загружен!"', ""])
        ae_text = "\n".join(ae_lines)

        vdf_kv = {
            "setting.defaultres": str(w),
            "setting.defaultresheight": str(h),
            "setting.fullscreen": "1" if vals["window_mode"] == "fullscreen" else "0",
            "setting.nowindowborder": "1" if vals["window_mode"] == "borderless" else "0",
            "setting.mat_vsync": "1" if vals["vsync"] else "0",
            "setting.r_low_latency": str(vals["reflex"]),
            "setting.msaa_samples": str(vals["msaa"]),
            "setting.r_csgo_cmaa_enable": "0",
            "setting.shaderquality": str(vals["shaders"]),
            "setting.r_texturefilteringquality": str(vals["tex_filter"]),
            "setting.videocfg_shadow_quality": str(vals["shadows"]),
            "setting.videocfg_dynamic_shadows": str(vals["dynamic_shadows"]),
            "setting.videocfg_texture_detail": str(vals["tex_detail"]),
            "setting.videocfg_particle_detail": str(vals["particles"]),
            "setting.videocfg_ao_detail": str(vals["ao"]),
            "setting.videocfg_hdr_detail": str(vals["hdr"]),
            "setting.videocfg_fsr_detail": str(vals["fsr"]),
            "setting.r_player_visibility_mode": "1" if vals["player_contrast"] else "0",
        }
        vdf_text = _render_vdf_standalone("video.cfg", vdf_kv)

        files = [
            {"id": "autoexec", "filename": "autoexec.cfg", "label": schema["files_meta"][0]["label"], "format": "cfg", "content": ae_text, "line_count": len(ae_text.splitlines()), "is_reference_only": False},
            {"id": "video", "filename": "cs2_video.txt", "label": schema["files_meta"][1]["label"], "format": "vdf", "content": vdf_text, "line_count": len(vdf_text.splitlines()), "is_reference_only": False},
        ]
        patch_ops = {"autoexec": ae_text, "video": vdf_kv}

    elif gid in ("valorant", "fortnite", "pubg", "marvel_rivals", "the_finals", "dbd"):
        built = _build_ue_ini_game(gid, schema, vals, enabled_binds, custom_binds)
        files = built["files"]
        patch_ops = built["patch_ops"]

    elif gid == "apex":
        w, h = _split_res(vals["resolution"])
        ae_lines = [
            "// ==========================================",
            "//  GameEdit Config Builder — Apex Legends",
            "//  Путь: ...\\Apex\\cfg\\autoexec.cfg",
            "//  Параметр запуска: +exec autoexec.cfg",
            "// ==========================================",
            "",
            f'mouse_sensitivity "{float(vals["sensitivity"]):.3f}"',
            f'fps_max "{int(vals["fps_max"])}"',
            f'cl_fovScale "{round(float(vals["fov"]) / 70.0, 5)}"',
            f'cl_showfps "{"4" if vals.get("show_fps") else "0"}"',
        ]
        if vals.get("sprint_view_shake"):
            ae_lines.append('sprint_view_shake_style "1"')
        if enabled_binds or custom_binds:
            ae_lines.extend(["", "// --- Выбранные бинды ---"])
            for b in enabled_binds:
                ae_lines.append(b["command"].format(KEY=b["key"].upper()))
            for c in custom_binds:
                raw_cmd = c["command"]
                if raw_cmd.lower().startswith("bind"):
                    ae_lines.append(raw_cmd)
                else:
                    ae_lines.append(f'bind_US_standard "{c["key"].upper()}" "{raw_cmd}" 0')
        ae_lines.append("")
        ae_text = "\n".join(ae_lines)

        vdf_kv = {
            "setting.defaultres": str(w),
            "setting.defaultresheight": str(h),
            "setting.fullscreen": "1" if vals["window_mode"] == "0" else "0",
            "setting.nowindowborder": "1" if vals["window_mode"] == "1" else "0",
            "setting.stream_memory": str(vals["stream_memory"]),
            "setting.mat_vsync_mode": "1" if vals["vsync"] else "0",
            "setting.mat_backbuffer_count": "0",
            "setting.mat_antialias_mode": str(vals["aa"]),
            "setting.csm_enabled": str(vals["shadows"]),
            "setting.volumetric_lighting": str(vals["volumetric"]),
            "setting.ssao_enabled": str(vals["ssao"]),
            "setting.r_lod_switch_scale": f"{float(vals['lod_scale']):.1f}",
            "setting.ragdoll_maxcount": str(vals["ragdolls"]),
            "setting.dvs_enable": "0",
        }
        vdf_text = _render_vdf_standalone("VideoConfig", vdf_kv)
        files = [
            {"id": "autoexec", "filename": "autoexec.cfg", "label": schema["files_meta"][0]["label"], "format": "cfg", "content": ae_text, "line_count": len(ae_text.splitlines()), "is_reference_only": False},
            {"id": "video", "filename": "videoconfig.txt", "label": schema["files_meta"][1]["label"], "format": "vdf", "content": vdf_text, "line_count": len(vdf_text.splitlines()), "is_reference_only": False},
        ]
        patch_ops = {"autoexec": ae_text, "video": vdf_kv}

    elif gid == "overwatch2":
        render_kv = {
            "HighQualityUpsampling": '"0"',
            "DynamicRenderScale": '"0"',
            "RenderScale": f'"{int(vals["render_scale"])}"',
            "EffectsQuality": f'"{vals["effects"]}"',
            "LightQuality": f'"{vals["lighting"]}"',
            "LocalFogDetail": f'"{vals["fog"]}"',
            "LocalReflections": f'"{vals["reflections"]}"',
            "ModelQuality": f'"{vals["models"]}"',
            "RefractionDetail": f'"{vals["refraction"]}"',
            "ShadowDetail": f'"{vals["shadows"]}"',
            "SimpleDirectionalShadows": '"0"',
            "ReflexMode": f'"{vals["reflex"]}"',
            "ReduceBuffering": '"1"' if vals["reduce_buffering"] else '"0"',
            "VSync": '"1"' if vals["vsync"] else '"0"',
            "FrameRateCap": f'"{int(vals["fps_cap"]) if int(vals["fps_cap"]) > 0 else 600}"',
        }
        ini_updates = {"Render.13": render_kv}
        content = _render_ini_standalone(schema["title"], ini_updates, _format_comment_binds(enabled_binds, custom_binds, prefix=";"))
        files = [{"id": "ini", "filename": "Settings_v0.ini", "label": schema["files_meta"][0]["label"], "format": "ini", "content": content, "line_count": len(content.splitlines()), "is_reference_only": False}]
        patch_ops = {"ini": ini_updates}

    elif gid == "r6s":
        w, h = _split_res(vals["resolution"])
        sens_int = int(vals["sensitivity"])
        ini_updates = {
            "DISPLAY_SETTINGS": {
                "ResolutionWidth": str(w),
                "ResolutionHeight": str(h),
                "WindowMode": str(vals["window_mode"]),
                "AspectRatio": str(vals["aspect_ratio"]),
                "DefaultFOV": f"{float(vals['fov']):.6f}",
                "VSync": "1" if vals["vsync"] else "0",
                "NvidiaReflex": str(vals["reflex"]),
            },
            "QUALITY_SETTINGS": {
                "Shadow": str(vals["shadows"]),
                "LOD": str(vals["lod"]),
                "Shading": str(vals["shading"]),
                "Reflection": str(vals["reflections"]),
                "AmbientOcclusion": str(vals["ao"]),
                "LensEffects": "1" if vals["lens_effects"] else "0",
                "ZoomInDepthOfField": "1" if vals["zoom_dof"] else "0",
                "AntiAliasingMethod": str(vals["aa"]),
            },
            "INPUT": {
                "MouseYawSensitivity": str(sens_int),
                "MousePitchSensitivity": str(sens_int),
                "MouseSensitivityMultiplierUnit": f"{float(vals['sens_multiplier']):.6f}",
            },
        }
        content = _render_ini_standalone(schema["title"], ini_updates, _format_comment_binds(enabled_binds, custom_binds, prefix=";"))
        files = [{"id": "ini", "filename": "GameSettings.ini", "label": schema["files_meta"][0]["label"], "format": "ini", "content": content, "line_count": len(content.splitlines()), "is_reference_only": False}]
        patch_ops = {"ini": ini_updates}

    elif gid == "warzone":
        cst_kv = {
            "VSync": '"true"' if vals["vsync"] else '"false"',
            "SunShadowCascades": f'"{vals["sun_shadows"]}"',
            "Tessellation": f'"{vals["tessellation"]}"',
            "ScreenSpaceShadowQuality": f'"{vals["ss_shadows"]}"',
            "VolumetricQuality": f'"{vals["volumetric"]}"',
            "NvidiaReflex": f'"{vals["reflex"]}"',
            "VideoMemoryScale": f'"{float(vals["vram_scale"]):.2f}"',
            "MotionBlurWorld": '"true"' if vals["blur_world"] else '"false"',
            "MotionBlurWeapon": '"true"' if vals["blur_weapon"] else '"false"',
            "FilmGrain": f'"{float(vals["film_grain"]):.6f}"',
            "FOV": f'"{float(vals["fov"]):.2f}"',
            "ADSFOV": f'"{vals["ads_fov"]}"',
            "MouseHorizontalSensitivity": f'"{float(vals["sensitivity"]):.4f}"',
        }
        lines = [
            "// ==========================================",
            "//  GameEdit Config Builder — CoD: Warzone / BO6",
            "// ==========================================",
            "",
        ]
        for k, v in cst_kv.items():
            lines.append(f"{k}:0.0 = {v}")
        lines.extend(_format_comment_binds(enabled_binds, custom_binds, prefix="//"))
        lines.append("")
        content = "\n".join(lines)
        files = [{"id": "cst", "filename": "options.4.cod24.cst", "label": schema["files_meta"][0]["label"], "format": "cod_cst", "content": content, "line_count": len(content.splitlines()), "is_reference_only": False}]
        patch_ops = {"cst": cst_kv}

    elif gid == "rust":
        client_kv = {
            "input.sensitivity": f"{float(vals['sensitivity']):.4f}".rstrip("0").rstrip("."),
            "graphics.fov": str(int(vals["fov"])),
            "fps.limit": str(int(vals["fps_limit"])),
            "graphics.quality": str(vals["quality"]),
            "graphics.drawdistance": str(int(vals["draw_distance"])),
            "graphics.shadowcascades": str(vals["shadow_cascades"]),
            "graphics.shadowlights": str(vals["shadow_lights"]),
            "tree.quality": str(int(vals["tree_quality"])),
            "tree.meshes": str(int(vals["tree_meshes"])),
            "effects.maxgibs": str(int(vals["max_gibs"])),
            "effects.maxgibdist": "0" if int(vals["max_gibs"]) == 0 else "200",
            "sss.enabled": "True" if vals["sss"] else "False",
            "player.footik": "True" if vals["foot_ik"] else "False",
            "legs.enablelegs": "True" if vals["foot_ik"] else "False",
            "strobelight.forceoff": "True" if vals["strobe_off"] else "False",
            "client.clampscreenshake": "True" if vals["clamp_shake"] else "False",
            "hitnotify.notification_level": "2" if vals["server_hitnotify"] else "1",
            "inventory.quickcraftdelay": "0" if vals["quick_craft"] else "0.5",
            "graphics.dof": "True" if vals["dof"] else "False",
            "effects.motionblur": "True" if vals["motion_blur"] else "False",
            "graphics.vsync": "1" if vals["vsync"] else "0",
        }
        client_lines = [f'{k} "{v}"' for k, v in client_kv.items()] + [""]
        client_text = "\n".join(client_lines)

        key_lines = [
            "// GameEdit Config Builder — Rust keys.cfg",
            "// Поместите в ...\\Rust\\cfg\\keys.cfg или вставьте в консоль F1",
            "",
        ]
        for b in enabled_binds:
            key_lines.append(b["command"].format(key=b["key"].lower()))
        for c in custom_binds:
            raw_cmd = c["command"]
            if raw_cmd.lower().startswith(("bind ", "input.bind ")):
                key_lines.append(raw_cmd)
            else:
                key_lines.append(f"bind {c['key'].lower()} {raw_cmd}")
        key_lines.append("")
        keys_text = "\n".join(key_lines)

        files = [
            {"id": "client", "filename": "client.cfg", "label": schema["files_meta"][0]["label"], "format": "rust_cfg", "content": client_text, "line_count": len(client_text.splitlines()), "is_reference_only": False},
            {"id": "keys", "filename": "keys.cfg", "label": schema["files_meta"][1]["label"], "format": "rust_keys", "content": keys_text, "line_count": len(keys_text.splitlines()), "is_reference_only": False},
        ]
        patch_ops = {"client": client_kv, "keys": keys_text}

    elif gid == "tarkov":
        w, h = _split_res(vals["resolution"])
        gfx_obj: dict[str, Any] = {
            "Version": 2,
            "DisplaySettings": {
                "Resolution": {"Width": w, "Height": h},
                "FullScreenMode": int(vals["fullscreen_mode"]),
            },
            "TexturesQuality": int(vals["textures"]),
            "ShadowsQuality": int(vals["shadows"]),
            "OverallVisibility": float(vals["visibility"]),
            "LodBias": float(vals["lod_bias"]),
            "AntiAliasing": int(vals["aa"]),
            "HBAO": int(vals["hbao"]),
            "SSR": int(vals["ssr"]),
            "NVidiaReflex": int(vals["reflex"]),
            "ZBlur": bool(vals["zblur"]),
            "ChromaticAberrations": bool(vals["chroma"]),
            "Noise": bool(vals["noise"]),
            "HighQualityColor": bool(vals["hq_color"]),
            "VSync": bool(vals["vsync"]),
            "StreetsLowerTextureResolution": bool(vals["streets_low"]),
            "GameFramerate": int(vals["fps_limit"]),
        }
        gfx_text = json.dumps(gfx_obj, ensure_ascii=False, indent=2) + "\n"

        sheet_lines = [
            "==========================================",
            " GameEdit — Escape from Tarkov: Памятка комбо-биндов",
            " (Настраивается в игре: Настройки → Управление)",
            "==========================================",
            "",
        ]
        for b in enabled_binds:
            sheet_lines.append(f"[{b['key']}] {b['title']}")
            if b.get("description"):
                sheet_lines.append(f"    {b['description']}")
        for c in custom_binds:
            sheet_lines.append(f"[{c['key']}] {c['command']}")
        sheet_lines.append("")
        sheet_text = "\n".join(sheet_lines)

        files = [
            {"id": "graphics", "filename": "Graphics.ini", "label": schema["files_meta"][0]["label"], "format": "json_file", "content": gfx_text, "line_count": len(gfx_text.splitlines()), "is_reference_only": False},
            {"id": "binds_sheet", "filename": "tarkov_binds.txt", "label": schema["files_meta"][1]["label"], "format": "txt", "content": sheet_text, "line_count": len(sheet_text.splitlines()), "is_reference_only": True},
        ]
        # Deep-merge patch for Tarkov Graphics.ini (preserves DisplayIndex / AspectRatio etc.)
        patch_ops = {
            "graphics": {
                "DisplaySettings": {
                    "Resolution": {"Width": w, "Height": h},
                    "FullScreenMode": int(vals["fullscreen_mode"]),
                },
                "TexturesQuality": int(vals["textures"]),
                "ShadowsQuality": int(vals["shadows"]),
                "OverallVisibility": float(vals["visibility"]),
                "LodBias": float(vals["lod_bias"]),
                "AntiAliasing": int(vals["aa"]),
                "HBAO": int(vals["hbao"]),
                "SSR": int(vals["ssr"]),
                "NVidiaReflex": int(vals["reflex"]),
                "ZBlur": bool(vals["zblur"]),
                "ChromaticAberrations": bool(vals["chroma"]),
                "Noise": bool(vals["noise"]),
                "HighQualityColor": bool(vals["hq_color"]),
                "VSync": bool(vals["vsync"]),
                "StreetsLowerTextureResolution": bool(vals["streets_low"]),
                "GameFramerate": int(vals["fps_limit"]),
            }
        }

    elif gid == "deadlock":
        w, h = _split_res(vals["resolution"])
        ae_lines = [
            "// ==========================================",
            "//  GameEdit Config Builder — Deadlock",
            "//  Путь: ...\\Deadlock\\game\\citadel\\cfg\\autoexec.cfg",
            "//  Параметр запуска Steam: +exec autoexec.cfg",
            "// ==========================================",
            "",
            f"sensitivity {float(vals['sensitivity']):.3f}",
            f"fps_max {int(vals['fps_max'])}",
            "rate 786432",
        ]
        if vals.get("telemetry_hud"):
            ae_lines.extend(["cl_hud_telemetry_frametime_show 2", "cl_hud_telemetry_ping_show 2"])
        if enabled_binds or custom_binds:
            ae_lines.extend(["", "// --- Выбранные бинды ---"])
            for b in enabled_binds:
                ae_lines.append(f"{b['command'].format(key=b['key'].lower())} // {b['title']}")
            for c in custom_binds:
                raw_cmd = c["command"]
                if raw_cmd.lower().startswith(("bind ", "alias ")):
                    ae_lines.append(raw_cmd)
                else:
                    ae_lines.append(f'bind "{c["key"].lower()}" "{raw_cmd}"')
        ae_lines.extend(["", "host_writeconfig", ""])
        ae_text = "\n".join(ae_lines)

        vdf_kv = {
            "setting.defaultres": str(w),
            "setting.defaultresheight": str(h),
            "setting.fullscreen": "1" if vals["window_mode"] == "fullscreen" else "0",
            "setting.nowindowborder": "1" if vals["window_mode"] == "borderless" else "0",
            "setting.mat_vsync": "1" if vals["vsync"] else "0",
            "setting.r_low_latency": str(vals["reflex"]),
            "setting.r_particle_global_quality": str(vals["particles"]),
            "setting.shaderquality": str(vals["shaders"]),
            "setting.r_aoproxy_enable": str(vals["ao"]),
            "setting.r_csgo_fsr_upsample": str(vals["fsr"]),
        }
        vdf_text = _render_vdf_standalone("video.cfg", vdf_kv)
        files = [
            {"id": "autoexec", "filename": "autoexec.cfg", "label": schema["files_meta"][0]["label"], "format": "cfg", "content": ae_text, "line_count": len(ae_text.splitlines()), "is_reference_only": False},
            {"id": "video", "filename": "video.txt", "label": schema["files_meta"][1]["label"], "format": "vdf", "content": vdf_text, "line_count": len(vdf_text.splitlines()), "is_reference_only": False},
        ]
        patch_ops = {"autoexec": ae_text, "video": vdf_kv}

    elif gid == "minecraft":
        mc_sens = max(0.0, min(1.0, float(vals["sensitivity"]) / 200.0))
        mc_fov = round((float(vals["fov"]) - 70.0) / 40.0, 4)
        mc_kv: dict[str, str] = {
            "mouseSensitivity": f"{mc_sens:.6f}",
            "fov": f"{mc_fov}",
            "fovEffectScale": f"{float(vals['fov_effects']):.2f}",
            "rawMouseInput": "true" if vals["raw_input"] else "false",
            "toggleSprint": "true" if vals["toggle_sprint"] else "false",
            "toggleCrouch": "true" if vals["toggle_crouch"] else "false",
            "graphicsMode": str(vals["graphics_mode"]),
            "renderDistance": str(int(vals["render_distance"])),
            "simulationDistance": str(int(vals["sim_distance"])),
            "maxFps": str(int(vals["max_fps"])),
            "renderClouds": str(vals["clouds"]),
            "particles": str(vals["particles"]),
            "ao": "true" if vals["ao"] else "false",
            "entityShadows": "true" if vals["entity_shadows"] else "false",
            "enableVsync": "true" if vals["vsync"] else "false",
        }
        for b in enabled_binds:
            if b.get("mc_key_id"):
                mc_kv[b["mc_key_id"]] = _to_minecraft_key(b["key"])
        for c in custom_binds:
            # Allow user to enter either `key_key.attack` or `attack` as action name
            act = c["command"].strip()
            if not act.startswith("key_"):
                act = f"key_key.{re.sub(r'[^a-zA-Z0-9._-]+', '', act)}"
            mc_kv[act] = _to_minecraft_key(c["key"])

        content = "\n".join(f"{k}:{v}" for k, v in mc_kv.items()) + "\n"
        files = [{"id": "options", "filename": "options.txt", "label": schema["files_meta"][0]["label"], "format": "colon_kv", "content": content, "line_count": len(content.splitlines()), "is_reference_only": False}]
        patch_ops = {"options": mc_kv}

    return {
        "game_id": gid,
        "title": schema["title"],
        "native_binds": bool(schema["native_binds"]),
        "binds_count": len(enabled_binds) + len(custom_binds),
        "launch_options": schema.get("launch_options", ""),
        "files": files,
        "patch_ops": patch_ops,
    }


# ==============================================================================
# Safe Installation + Backup / Restore Service
# ==============================================================================


class ConfigBuilderService:
    """Builds, safely installs/patches, and restores user-assembled game configs."""

    def __init__(
        self,
        *,
        optimizer: GameAutoOptimizer | None = None,
        backup_root: Path | None = None,
    ) -> None:
        self._optimizer = optimizer or GameAutoOptimizer()
        self._backup_root = Path(backup_root) if backup_root else (CONFIG.user_data_dir / "builder_backups")
        self._backup_root.mkdir(parents=True, exist_ok=True)

    def _game_backup_dir(self, game_id: str) -> Path:
        gid = str(game_id or "").strip().lower()
        if gid not in CONFIG_BUILDER_SCHEMAS:
            raise PermissionError(f"Недопустимый идентификатор игры для резервной копии: {game_id!r}")
        root = self._backup_root.resolve()
        bdir = (root / gid).resolve()
        if not bdir.is_relative_to(root):
            raise PermissionError("Недопустимый путь резервной копии.")
        return bdir

    def _manifest_path(self, game_id: str) -> Path:
        return self._game_backup_dir(game_id) / "manifest.json"

    def _load_manifest(self, game_id: str) -> dict[str, Any] | None:
        mf = self._manifest_path(game_id)
        if not mf.is_file():
            return None
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _backup_files(self, game_id: str, targets: list[Path]) -> None:
        existing = self._load_manifest(game_id)
        bdir = self._game_backup_dir(game_id)
        bdir.mkdir(parents=True, exist_ok=True)
        records: list[dict[str, Any]] = list(existing.get("files", [])) if existing else []
        already = {str(r["original_path"]).lower() for r in records}

        for idx, path in enumerate(targets):
            norm = str(path.resolve())
            if norm.lower() in already:
                continue
            existed = path.exists()
            bak_name = f"{len(records)}_{idx}_{path.name}.bak"
            if existed:
                shutil.copy2(path, bdir / bak_name)
            records.append(
                {
                    "original_path": norm,
                    "backup_file": bak_name if existed else None,
                    "existed": existed,
                }
            )
            already.add(norm.lower())

        manifest = {
            "game_id": game_id,
            "created_at": existing.get("created_at") if existing else datetime.now(timezone.utc).isoformat(),
            "files": records,
        }
        atomic_write_text(self._manifest_path(game_id), json.dumps(manifest, ensure_ascii=False, indent=2))

    def get_install_status(self, game_id: str, *, fallback_config_path: str = "") -> dict[str, Any]:
        gid = str(game_id or "").strip().lower()
        if gid not in CONFIG_BUILDER_SCHEMAS:
            raise KeyError(f"Сборщик конфига для игры '{game_id}' не поддерживается.")
        opt_status = self._optimizer.get_status(gid, fallback_config_path=fallback_config_path)
        manifest = self._load_manifest(gid)
        return {
            "game_id": gid,
            "config_dir": opt_status["config_dir"],
            "config_dir_exists": opt_status["config_dir_exists"],
            "config_dir_source": opt_status["config_dir_source"],
            "detected": opt_status["detected"],
            "files": opt_status["files"],
            "has_backup": manifest is not None and bool(manifest.get("files")),
            "backup_created_at": manifest.get("created_at") if manifest else None,
        }

    def _find_cfg_dir_for_autoexec(self, game_id: str, custom_dir: Path | None) -> Path | None:
        if custom_dir and custom_dir.is_dir():
            return custom_dir
        opt_custom = self._optimizer.get_custom_config_dir(game_id)
        if opt_custom and opt_custom.is_dir():
            low_parts = {p.lower() for p in opt_custom.parts}
            # Avoid installing Source autoexec.cfg into Steam userdata video-config dirs
            if game_id in ("cs2", "deadlock"):
                is_userdata_video = "userdata" in low_parts and (
                    (opt_custom / "cs2_video.txt").is_file() or (opt_custom / "video.txt").is_file()
                )
                if not is_userdata_video:
                    return opt_custom
            elif game_id == "apex":
                if "saved games" not in low_parts:
                    return opt_custom
            else:
                return opt_custom

        if game_id == "cs2":
            for inst in _find_steam_install_locations("cs2"):
                cand = inst / "game" / "csgo" / "cfg"
                if cand.is_dir():
                    return cand
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Counter-Strike Global Offensive" / "game" / "csgo" / "cfg"
                if cand.is_dir():
                    return cand
        elif game_id == "deadlock":
            for inst in _find_steam_install_locations("deadlock"):
                cand = inst / "game" / "citadel" / "cfg"
                if cand.is_dir():
                    return cand
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Deadlock" / "game" / "citadel" / "cfg"
                if cand.is_dir():
                    return cand
        elif game_id == "rust":
            for inst in _find_steam_install_locations("rust"):
                cand = inst / "cfg"
                if cand.is_dir():
                    return cand
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Rust" / "cfg"
                if cand.is_dir():
                    return cand
        elif game_id == "apex":
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Apex Legends" / "cfg"
                if cand.is_dir():
                    return cand
        return None

    def install(
        self,
        game_id: str,
        payload: dict[str, Any] | None = None,
        *,
        file_id: str | None = None,
        custom_dir: str | None = None,
    ) -> dict[str, Any]:
        """Build and safely install/patch the config file(s) into the game's directory with backup."""
        gid = str(game_id or "").strip().lower()
        built = build_game_config(gid, payload)
        patch_ops = built["patch_ops"]
        files_by_id = {f["id"]: f for f in built["files"]}

        cdir: Path | None = None
        if custom_dir and custom_dir.strip():
            cdir = validate_game_config_dir(Path(os.path.expandvars(custom_dir.strip())))

        # Build list of (target_path, write_mode, payload_or_text)
        operations: list[tuple[Path, str, Any]] = []

        def _want(fid: str) -> bool:
            return file_id is None or file_id == fid

        if gid in ("cs2", "deadlock"):
            if _want("autoexec"):
                cfg_dir = self._find_cfg_dir_for_autoexec(gid, cdir)
                if cfg_dir:
                    operations.append((cfg_dir / "autoexec.cfg", "write_text", files_by_id["autoexec"]["content"]))
            if _want("video"):
                vid_name = "cs2_video.txt" if gid == "cs2" else "video.txt"
                if cdir:
                    operations.append((cdir / vid_name, "patch_vdf", patch_ops["video"]))
                else:
                    discovered = [p for p in self._optimizer.discover_config_files(gid) if p.name.lower() == vid_name]
                    if discovered:
                        for p in discovered:
                            operations.append((p, "patch_vdf", patch_ops["video"]))
                    else:
                        auto_dirs = self._optimizer._discover_auto_config_dirs(gid)
                        if auto_dirs:
                            operations.append((auto_dirs[0] / vid_name, "patch_vdf", patch_ops["video"]))
        elif gid == "apex":
            if _want("autoexec"):
                cfg_dir = self._find_cfg_dir_for_autoexec("apex", cdir)
                if cfg_dir:
                    operations.append((cfg_dir / "autoexec.cfg", "write_text", files_by_id["autoexec"]["content"]))
            if _want("video"):
                if cdir:
                    operations.append((cdir / "videoconfig.txt", "patch_vdf", patch_ops["video"]))
                else:
                    for p in self._optimizer.discover_config_files("apex"):
                        operations.append((p, "patch_vdf", patch_ops["video"]))
        elif gid == "rust":
            cfg_dir = self._find_cfg_dir_for_autoexec("rust", cdir)
            if _want("client"):
                if cdir:
                    operations.append((cdir / "client.cfg", "patch_rust", patch_ops["client"]))
                else:
                    discovered = self._optimizer.discover_config_files("rust")
                    if discovered:
                        for p in discovered:
                            operations.append((p, "patch_rust", patch_ops["client"]))
                    elif cfg_dir:
                        operations.append((cfg_dir / "client.cfg", "patch_rust", patch_ops["client"]))
            if _want("keys") and cfg_dir:
                operations.append((cfg_dir / "keys.cfg", "write_text", files_by_id["keys"]["content"]))
        elif gid == "tarkov":
            if _want("graphics"):
                if cdir:
                    operations.append((cdir / "Graphics.ini", "patch_json", patch_ops["graphics"]))
                else:
                    discovered = self._optimizer.discover_config_files("tarkov")
                    if discovered:
                        for p in discovered:
                            operations.append((p, "patch_json", patch_ops["graphics"]))
                    else:
                        auto_dirs = self._optimizer._discover_auto_config_dirs("tarkov")
                        if auto_dirs:
                            operations.append((auto_dirs[0] / "Graphics.ini", "patch_json", patch_ops["graphics"]))
        elif gid == "minecraft":
            if _want("options"):
                if cdir:
                    operations.append((cdir / "options.txt", "patch_colon", patch_ops["options"]))
                else:
                    discovered = self._optimizer.discover_config_files("minecraft")
                    if discovered:
                        for p in discovered:
                            operations.append((p, "patch_colon", patch_ops["options"]))
                    else:
                        auto_dirs = self._optimizer._discover_auto_config_dirs("minecraft")
                        if auto_dirs:
                            operations.append((auto_dirs[0] / "options.txt", "patch_colon", patch_ops["options"]))
        elif gid == "warzone":
            if _want("cst"):
                if cdir:
                    csts = sorted(cdir.glob("options.*.cst"), key=lambda p: p.stat().st_mtime, reverse=True)
                    target = csts[0] if csts else (cdir / "options.4.cod24.cst")
                    operations.append((target, "patch_cst", patch_ops["cst"]))
                else:
                    discovered = self._optimizer.discover_config_files("warzone")
                    if discovered:
                        for p in discovered:
                            operations.append((p, "patch_cst", patch_ops["cst"]))
                    else:
                        auto_dirs = self._optimizer._discover_auto_config_dirs("warzone")
                        if auto_dirs:
                            operations.append((auto_dirs[0] / "options.4.cod24.cst", "patch_cst", patch_ops["cst"]))
        else:
            # INI games: valorant, overwatch2, fortnite, r6s, pubg, marvel_rivals, the_finals
            default_filename = files_by_id["ini"]["filename"]
            if _want("ini"):
                if cdir:
                    operations.append((cdir / default_filename, "patch_ini", patch_ops["ini"]))
                else:
                    discovered = self._optimizer.discover_config_files(gid)
                    if discovered:
                        for p in discovered:
                            operations.append((p, "patch_ini", patch_ops["ini"]))
                    else:
                        auto_dirs = self._optimizer._discover_auto_config_dirs(gid)
                        if auto_dirs:
                            operations.append((auto_dirs[0] / default_filename, "patch_ini", patch_ops["ini"]))

        if not operations:
            raise FileNotFoundError(
                f"Папка конфигов {built['title']} не найдена на этом ПК. "
                "Используйте «Сохранить файл...» или укажите папку конфига во вкладке «Оптимизация игры»."
            )

        validated_ops: list[tuple[Path, str, Any]] = [
            (validate_game_config_path(path), mode, data_obj) for path, mode, data_obj in operations
        ]
        self._backup_files(gid, [p for p, _, _ in validated_ops])

        installed_files: list[str] = []
        total_changes = 0
        for path, mode, data_obj in validated_ops:
            existing_text = _decode_config_bytes(path.read_bytes()) if path.exists() else ""
            if mode == "write_text":
                new_text = str(data_obj)
                count = len(new_text.splitlines())
            elif mode == "patch_vdf":
                new_text, count = patch_vdf_text(existing_text, data_obj)
            elif mode == "patch_ini":
                new_text, count = patch_ini_text(existing_text, data_obj)
                if gid == "pubg" and "pubg_sens" in patch_ops and 'MouseSensitiveName="Normal"' in new_text:
                    try:
                        new_text = _patch_pubg_sens(new_text, float(patch_ops["pubg_sens"]))
                    except ValueError:
                        pass
            elif mode == "patch_cst":
                new_text, count = patch_cod_cst_text(existing_text, data_obj)
            elif mode == "patch_rust":
                new_text, count = patch_rust_cfg_text(existing_text, data_obj)
            elif mode == "patch_json":
                new_text, count = patch_json_text(existing_text, data_obj)
            elif mode == "patch_colon":
                new_text, count = patch_colon_kv_text(existing_text, data_obj)
            else:  # pragma: no cover
                raise ValueError(f"Неизвестный режим записи: {mode}")

            path.parent.mkdir(parents=True, exist_ok=True)
            _ensure_writable(path)
            path.write_bytes(new_text.encode("utf-8"))
            installed_files.append(str(path))
            total_changes += count

        return {
            "game_id": gid,
            "installed_files": installed_files,
            "applied_changes": total_changes,
            "launch_options": built["launch_options"],
            "has_backup": True,
            "status": self.get_install_status(gid),
        }

    def restore(self, game_id: str) -> dict[str, Any]:
        gid = str(game_id or "").strip().lower()
        if gid not in CONFIG_BUILDER_SCHEMAS:
            raise PermissionError(f"Недопустимый идентификатор игры для отката: {game_id!r}")
        manifest = self._load_manifest(gid)
        if not manifest or not manifest.get("files"):
            raise FileNotFoundError("Резервная копия Сборщика конфига для этой игры не найдена.")

        bdir = self._game_backup_dir(gid)
        restored: list[str] = []
        for rec in manifest["files"]:
            orig = validate_game_config_path(Path(rec["original_path"]))
            if rec.get("existed") and rec.get("backup_file"):
                bak = (bdir / str(rec["backup_file"])).resolve()
                if not bak.is_relative_to(bdir):
                    raise PermissionError("Обнаружен недопустимый путь в резервной копии.")
                if bak.exists():
                    orig.parent.mkdir(parents=True, exist_ok=True)
                    _ensure_writable(orig)
                    shutil.copy2(bak, orig)
                    restored.append(str(orig))
            elif not rec.get("existed") and orig.exists():
                _ensure_writable(orig)
                orig.unlink()
                restored.append(str(orig))

        shutil.rmtree(bdir, ignore_errors=True)
        return {
            "game_id": gid,
            "restored_files": restored,
            "status": self.get_install_status(gid),
        }
