"""Automatic per-game config optimizer with 4 PC tiers (Low / Medium / High / Esports),
config auto-discovery, safe patching across 7 config formats, and 1-click backup restore.

Supported formats:
- INI (VALORANT, Fortnite, PUBG, Overwatch 2, Rainbow Six Siege, Marvel Rivals, THE FINALS)
- Valve KeyValues VDF (CS2 cs2_video.txt, Apex videoconfig.txt, Deadlock video.txt)
- CS2 hybrid (cs2_video.txt + autoexec.cfg managed block)
- Call of Duty .cst (Warzone / BO6 options.*.cst)
- Rust client.cfg (key "value")
- Escape from Tarkov Graphics.ini (JSON)
- Minecraft Java options.txt (key:value)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from app.config import CONFIG
from app.core.security import atomic_write_text, validate_game_config_path

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

OptProfile = Literal["low", "medium", "high", "esports"]

PROFILE_META: tuple[dict[str, str], ...] = (
    {
        "id": "low",
        "label": "Слабый ПК",
        "badge": "Макс. FPS",
        "description": "Выжимает максимум кадров: тени, эффекты, отражения и сглаживание на минимум.",
    },
    {
        "id": "medium",
        "label": "Средний ПК",
        "badge": "Баланс",
        "description": "Стабильные 144+ FPS с чистыми текстурами и комфортной картинкой.",
    },
    {
        "id": "high",
        "label": "Мощный ПК",
        "badge": "Качество + 0 Lag",
        "description": "Высокая чёткость и детализация без V-Sync и с включённым NVIDIA Reflex.",
    },
    {
        "id": "esports",
        "label": "Киберспорт",
        "badge": "Pro стандарт",
        "description": "Турнирные настройки про-игроков: видимость врагов, тени врагов там где важно и минимум Input Lag.",
    },
)

VALID_PROFILES = {p["id"] for p in PROFILE_META}


# --- File Format Patchers (preserve all untouched user settings & comments) ---


def patch_ini_text(content: str, updates: dict[str, dict[str, str]]) -> tuple[str, int]:
    """Patch section->key=value pairs in an INI file while preserving all untouched lines."""
    lines = content.splitlines(keepends=True) if content else []
    eol = "\r\n" if "\r\n" in content else "\n"
    section_re = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    kv_re = re.compile(r"^(\s*)([^=;#\r\n]+?)(\s*=\s*)(.*?)(\r?\n?)$")

    pending: dict[str, dict[str, str]] = {sec: dict(kvs) for sec, kvs in updates.items()}
    applied = 0
    out: list[str] = []
    current_section: str | None = None
    seen_in_section: dict[str, set[str]] = {}

    def flush_missing_for_section(sec: str | None) -> None:
        nonlocal applied
        if sec is None:
            return
        matched_key = next((k for k in pending if k.lower() == sec.lower()), None)
        if not matched_key:
            return
        done_keys = seen_in_section.setdefault(matched_key, set())
        for k, v in pending[matched_key].items():
            if k.lower() not in done_keys:
                if out and not out[-1].endswith(("\n", "\r")):
                    out[-1] = out[-1] + eol
                out.append(f"{k}={v}{eol}")
                done_keys.add(k.lower())
                applied += 1

    for line in lines:
        m_sec = section_re.match(line)
        if m_sec:
            flush_missing_for_section(current_section)
            current_section = m_sec.group(1).strip()
            out.append(line)
            continue

        if current_section is not None:
            matched_sec = next((k for k in pending if k.lower() == current_section.lower()), None)
            if matched_sec:
                m_kv = kv_re.match(line)
                if m_kv:
                    indent, key_raw, eq_part, _old_val, line_end = m_kv.groups()
                    key_clean = key_raw.strip()
                    matched_k = next(
                        (k for k in pending[matched_sec] if k.lower() == key_clean.lower()),
                        None,
                    )
                    if matched_k is not None:
                        new_val = pending[matched_sec][matched_k]
                        seen_in_section.setdefault(matched_sec, set()).add(matched_k.lower())
                        out.append(f"{indent}{key_clean}{eq_part}{new_val}{line_end or eol}")
                        applied += 1
                        continue
        out.append(line)

    flush_missing_for_section(current_section)

    existing_secs_lower = {
        m.group(1).strip().lower() for line in lines if (m := section_re.match(line))
    }
    for sec, kvs in pending.items():
        if sec.lower() not in existing_secs_lower:
            if out and not out[-1].endswith(("\n", "\r")):
                out[-1] = out[-1] + eol
            if out and out[-1].strip() != "":
                out.append(eol)
            out.append(f"[{sec}]{eol}")
            for k, v in kvs.items():
                out.append(f"{k}={v}{eol}")
                applied += 1

    return "".join(out), applied


def patch_vdf_text(content: str, updates: dict[str, str]) -> tuple[str, int]:
    """Patch Valve KeyValues ("key" "value") files such as cs2_video.txt and videoconfig.txt."""
    lines = content.splitlines(keepends=True) if content else ['"video.cfg"\n', "{\n", "}\n"]
    eol = "\r\n" if "\r\n" in content else "\n"
    kv_re = re.compile(r'^(\s*"([^"]+)"\s+")([^"]*)(".*)$')

    remaining = {k.lower(): (k, v) for k, v in updates.items()}
    applied = 0
    out: list[str] = []

    for line in lines:
        m = kv_re.match(line)
        if m:
            prefix, key_raw, _old_val, suffix = m.groups()
            k_low = key_raw.lower()
            if k_low in remaining:
                _, new_val = remaining.pop(k_low)
                line_text = f"{prefix}{new_val}{suffix}"
                if not line_text.endswith(("\n", "\r")):
                    line_text += eol
                out.append(line_text)
                applied += 1
                continue
        out.append(line)

    if remaining:
        insert_idx = len(out)
        for idx in range(len(out) - 1, -1, -1):
            if out[idx].strip() == "}":
                insert_idx = idx
                break
        extra_lines = [f'\t"{orig_k}"\t\t"{val}"{eol}' for orig_k, val in remaining.values()]
        out[insert_idx:insert_idx] = extra_lines
        applied += len(extra_lines)

    return "".join(out), applied


def patch_cod_cst_text(content: str, updates: dict[str, str]) -> tuple[str, int]:
    """Patch Call of Duty options.*.cst files (Key:0.0 = "value")."""
    lines = content.splitlines(keepends=True) if content else []
    eol = "\r\n" if "\r\n" in content else "\n"
    kv_re = re.compile(r"^(\s*)([A-Za-z0-9_.:-]+)(\s*=\s*)(.*?)(\r?\n?)$")

    remaining = {k.lower(): (k, v) for k, v in updates.items()}
    applied = 0
    out: list[str] = []

    for line in lines:
        m = kv_re.match(line)
        if m:
            indent, key_raw, eq_part, _old, line_end = m.groups()
            base_key = key_raw.split(":")[0].lower()
            hit = (
                key_raw.lower()
                if key_raw.lower() in remaining
                else (base_key if base_key in remaining else None)
            )
            if hit is not None:
                _, new_val = remaining.pop(hit)
                out.append(f"{indent}{key_raw}{eq_part}{new_val}{line_end or eol}")
                applied += 1
                continue
        out.append(line)

    for orig_k, val in remaining.values():
        if out and not out[-1].endswith(("\n", "\r")):
            out[-1] = out[-1] + eol
        out.append(f"{orig_k} = {val}{eol}")
        applied += 1

    return "".join(out), applied


def patch_rust_cfg_text(content: str, updates: dict[str, str]) -> tuple[str, int]:
    """Patch Rust client.cfg files (key "value")."""
    lines = content.splitlines(keepends=True) if content else []
    eol = "\r\n" if "\r\n" in content else "\n"
    kv_re = re.compile(r'^(\s*)([A-Za-z0-9_.]+)(\s+)(.*?)(\r?\n?)$')

    remaining = {k.lower(): (k, v) for k, v in updates.items()}
    applied = 0
    out: list[str] = []

    for line in lines:
        m = kv_re.match(line)
        if m:
            indent, key_raw, sep, _old, line_end = m.groups()
            k_low = key_raw.lower()
            if k_low in remaining:
                _, new_val = remaining.pop(k_low)
                out.append(f'{indent}{key_raw}{sep}"{new_val}"{line_end or eol}')
                applied += 1
                continue
        out.append(line)

    for orig_k, val in remaining.values():
        if out and not out[-1].endswith(("\n", "\r")):
            out[-1] = out[-1] + eol
        out.append(f'{orig_k} "{val}"{eol}')
        applied += 1

    return "".join(out), applied


def patch_colon_kv_text(content: str, updates: dict[str, str]) -> tuple[str, int]:
    """Patch Minecraft options.txt files (key:value)."""
    lines = content.splitlines(keepends=True) if content else []
    eol = "\r\n" if "\r\n" in content else "\n"
    remaining = {k.lower(): (k, v) for k, v in updates.items()}
    applied = 0
    out: list[str] = []

    for line in lines:
        if ":" in line:
            key_raw, _rest = line.split(":", 1)
            k_low = key_raw.strip().lower()
            if k_low in remaining:
                _, new_val = remaining.pop(k_low)
                line_end = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else eol)
                out.append(f"{key_raw.strip()}:{new_val}{line_end}")
                applied += 1
                continue
        out.append(line)

    for orig_k, val in remaining.values():
        if out and not out[-1].endswith(("\n", "\r")):
            out[-1] = out[-1] + eol
        out.append(f"{orig_k}:{val}{eol}")
        applied += 1

    return "".join(out), applied


def patch_json_text(content: str, updates: dict[str, Any]) -> tuple[str, int]:
    """Patch JSON settings files such as Escape from Tarkov Graphics.ini."""
    data = json.loads(content) if content.strip() else {}
    if not isinstance(data, dict):
        data = {}
    applied = 0
    for k, v in updates.items():
        data[k] = v
        applied += 1
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n", applied


def patch_cs2_autoexec(content: str, profile: str = "esports") -> tuple[str, int]:
    """Insert or replace a clean GameEdit optimization block inside CS2 autoexec.cfg."""
    start_marker = "// >>> GameEdit Auto-Optimization START"
    end_marker = "// <<< GameEdit Auto-Optimization END"
    fps_cap = "0" if profile in ("high", "esports") else ("165" if profile == "medium" else "120")
    block_lines = [
        start_marker,
        f"// Профиль: {profile}",
        f"fps_max {fps_cap}",
        "rate 786432",
        "engine_low_latency_sleep_after_client_tick true",
        "cl_hud_telemetry_frametime_show 2",
        "cl_hud_telemetry_ping_show 2",
        "cl_hud_telemetry_net_misdelivery_show 2",
        "r_fullscreen_gamma 2.2",
        "host_writeconfig",
        end_marker,
    ]
    block = "\n".join(block_lines)
    pattern = re.compile(re.escape(start_marker) + r".*?" + re.escape(end_marker), re.DOTALL)
    if pattern.search(content):
        new_content = pattern.sub(block, content)
    else:
        sep = "\n\n" if content.strip() else ""
        new_content = f"{content.rstrip()}{sep}{block}\n"
    return new_content, 8


# --- Helper for Unreal Engine 4/5 INI 4-tier Scalability specs ---


def _ue_scalability(
    res_q: str,
    view: str,
    aa: str,
    shadow: str,
    gi: str | None,
    refl: str | None,
    pp: str,
    tex: str,
    fx: str,
    fol: str,
    shad: str,
    extra_section: str,
    extra_kv: dict[str, str],
) -> dict[str, dict[str, str]]:
    sg: dict[str, str] = {
        "sg.ResolutionQuality": res_q,
        "sg.ViewDistanceQuality": view,
        "sg.AntiAliasingQuality": aa,
        "sg.ShadowQuality": shadow,
        "sg.PostProcessQuality": pp,
        "sg.TextureQuality": tex,
        "sg.EffectsQuality": fx,
        "sg.FoliageQuality": fol,
        "sg.ShadingQuality": shad,
    }
    if gi is not None:
        sg["sg.GlobalIlluminationQuality"] = gi
    if refl is not None:
        sg["sg.ReflectionQuality"] = refl
    return {"ScalabilityGroups": sg, extra_section: extra_kv}


# --- Per-game 4-Tier Optimization Specifications (14 games × 4 tiers) ---

GAME_OPT_SPECS: dict[str, dict[str, Any]] = {
    "cs2": {
        "format": "cs2_hybrid",
        "profiles": {
            "low": {
                "summary": "Максимум FPS для слабых ПК: FSR Performance, MSAA выкл, все тени/шейдеры/частицы на минимум, V-Sync выкл.",
                "preview": [
                    ("Сглаживание (MSAA)", "Выкл", "FPS++"),
                    ("FSR Upscaling", "Производительность", "FPS++"),
                    ("Тени и шейдеры", "Низкое", "FPS++"),
                    ("NVIDIA Reflex / V-Sync", "Вкл+Ускорение / Выкл", "Input Lag"),
                ],
                "data": {
                    "setting.mat_vsync": "0",
                    "setting.r_low_latency": "2",
                    "setting.msaa_samples": "0",
                    "setting.r_csgo_fsr_upsample": "2",
                    "setting.shaderquality": "0",
                    "setting.r_particle_global_quality": "0",
                    "setting.r_aoproxy_enable": "0",
                    "setting.csm_max_shadow_dist_override": "120",
                    "setting.r_player_visibility_mode": "1",
                },
            },
            "medium": {
                "summary": "Баланс для среднего ПК: натив без FSR, MSAA 2×, средние тени, низкие частицы, контраст игроков Вкл.",
                "preview": [
                    ("Сглаживание (MSAA)", "2× MSAA", "Чёткость"),
                    ("FSR Upscaling", "Выкл (Натив)", "Чёткость"),
                    ("Тени / Шейдеры", "Среднее / Низкое", "Баланс"),
                    ("Контраст игроков / Reflex", "Вкл / Вкл+Ускорение", "Видимость"),
                ],
                "data": {
                    "setting.mat_vsync": "0",
                    "setting.r_low_latency": "2",
                    "setting.msaa_samples": "2",
                    "setting.r_csgo_fsr_upsample": "0",
                    "setting.shaderquality": "0",
                    "setting.r_particle_global_quality": "1",
                    "setting.r_aoproxy_enable": "0",
                    "setting.csm_max_shadow_dist_override": "200",
                    "setting.r_player_visibility_mode": "1",
                },
            },
            "high": {
                "summary": "Мощный ПК: MSAA 4×, высокие тени и текстуры, Ambient Occlusion Среднее, V-Sync выкл и Reflex On+Boost.",
                "preview": [
                    ("Сглаживание (MSAA)", "4× MSAA", "Качество"),
                    ("Тени и Ambient Occlusion", "Высокое / Среднее", "Качество"),
                    ("Шейдеры и частицы", "Высокое", "Качество"),
                    ("NVIDIA Reflex / V-Sync", "Вкл+Ускорение / Выкл", "Input Lag"),
                ],
                "data": {
                    "setting.mat_vsync": "0",
                    "setting.r_low_latency": "2",
                    "setting.msaa_samples": "4",
                    "setting.r_csgo_fsr_upsample": "0",
                    "setting.shaderquality": "1",
                    "setting.r_particle_global_quality": "2",
                    "setting.r_aoproxy_enable": "1",
                    "setting.csm_max_shadow_dist_override": "240",
                    "setting.r_player_visibility_mode": "1",
                },
            },
            "esports": {
                "summary": "Стандарт про-сцены CS2: Высокие тени (видны силуэты врагов), MSAA 2×, Контраст игроков Вкл, шейдеры/частицы/AO/FSR выкл, Reflex On+Boost.",
                "preview": [
                    ("Тени", "Высокое (тени врагов)", "Видимость"),
                    ("Сглаживание (MSAA)", "2× MSAA · без FSR", "Чёткость"),
                    ("Шейдеры / Частицы / AO", "Низкое / Выкл", "FPS++"),
                    ("Контраст игроков / Reflex", "Вкл / Вкл+Ускорение", "Input Lag"),
                ],
                "data": {
                    "setting.mat_vsync": "0",
                    "setting.r_low_latency": "2",
                    "setting.msaa_samples": "2",
                    "setting.r_csgo_fsr_upsample": "0",
                    "setting.shaderquality": "0",
                    "setting.r_particle_global_quality": "0",
                    "setting.r_aoproxy_enable": "0",
                    "setting.csm_max_shadow_dist_override": "240",
                    "setting.r_player_visibility_mode": "1",
                },
            },
        },
    },
    "valorant": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: все ползунки графики на 0, масштаб рендера 85%, V-Sync выкл.",
                "preview": [
                    ("Масштаб рендера", "85%", "FPS++"),
                    ("Материалы / Текстуры / Детали", "Низкое", "FPS++"),
                    ("Тени и сглаживание", "Выкл", "FPS++"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": _ue_scalability("85.000000", "0", "0", "0", None, None, "0", "0", "0", "0", "0", "/Script/ShooterGame.ShooterGameUserSettings", {"bUseVSync": "False", "bShouldLetterbox": "False"}),
            },
            "medium": {
                "summary": "Средний ПК: нативное разрешение 100%, средние текстуры, низкие тени и эффекты, V-Sync выкл.",
                "preview": [
                    ("Масштаб рендера", "100% (Натив)", "Чёткость"),
                    ("Текстуры / Детали", "Среднее / Низкое", "Баланс"),
                    ("Сглаживание", "Среднее (MSAA 2×)", "Чёткость"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": _ue_scalability("100.000000", "1", "1", "0", None, None, "0", "1", "0", "0", "1", "/Script/ShooterGame.ShooterGameUserSettings", {"bUseVSync": "False", "bShouldLetterbox": "False"}),
            },
            "high": {
                "summary": "Мощный ПК: высокие текстуры, детали и сглаживание MSAA 4× при отключённом V-Sync.",
                "preview": [
                    ("Масштаб рендера", "100% (Натив)", "Качество"),
                    ("Текстуры / Материалы / Детали", "Высокое", "Качество"),
                    ("Сглаживание", "Высокое (MSAA 4×)", "Качество"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": _ue_scalability("100.000000", "2", "2", "1", None, None, "1", "2", "1", "1", "2", "/Script/ShooterGame.ShooterGameUserSettings", {"bUseVSync": "False", "bShouldLetterbox": "False"}),
            },
            "esports": {
                "summary": "Киберспорт: 100% натив, минимум визуального шума (все детали/листва/эффекты Low), V-Sync выкл.",
                "preview": [
                    ("Масштаб рендера", "100% (Натив)", "Чёткость"),
                    ("Материалы / Текстуры / Детали", "Низкое (минимум шума)", "Видимость"),
                    ("Тени / Постобработка", "Выкл", "FPS++"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": _ue_scalability("100.000000", "0", "0", "0", None, None, "0", "0", "0", "0", "0", "/Script/ShooterGame.ShooterGameUserSettings", {"bUseVSync": "False", "bShouldLetterbox": "False"}),
            },
        },
    },
    "apex": {
        "format": "vdf",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: бюджет текстур Low (2 ГБ), тени/TSAA/SSAO/объёмный свет выкл, LOD 0.5, динамическое разрешение.",
                "preview": [
                    ("Бюджет текстур", "2 ГБ (Очень низкое)", "FPS++"),
                    ("TSAA / Тени / SSAO", "Выкл", "FPS++"),
                    ("LOD моделей / Ragdolls", "0.5 / Выкл", "FPS++"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": {"setting.stream_memory": "160000", "setting.mat_vsync_mode": "0", "setting.mat_backbuffer_count": "0", "setting.mat_antialias_mode": "0", "setting.csm_enabled": "0", "setting.volumetric_lighting": "0", "setting.ssao_enabled": "0", "setting.r_lod_switch_scale": "0.5", "setting.ragdoll_maxcount": "0", "setting.dvs_enable": "0"},
            },
            "medium": {
                "summary": "Средний ПК: бюджет текстур 4 ГБ, умеренный LOD 0.8, мягкие тени Low, без объёмного света и V-Sync.",
                "preview": [
                    ("Бюджет текстур", "4 ГБ (Среднее)", "Баланс"),
                    ("LOD моделей", "0.8", "Баланс"),
                    ("Объёмный свет / SSAO", "Выкл", "FPS++"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": {"setting.stream_memory": "600000", "setting.mat_vsync_mode": "0", "setting.mat_backbuffer_count": "0", "setting.mat_antialias_mode": "12", "setting.csm_enabled": "1", "setting.volumetric_lighting": "0", "setting.ssao_enabled": "0", "setting.r_lod_switch_scale": "0.8", "setting.ragdoll_maxcount": "2", "setting.dvs_enable": "0"},
            },
            "high": {
                "summary": "Мощный ПК: бюджет текстур 6–8 ГБ, высокий LOD 1.0, TSAA и тени Вкл, V-Sync выкл.",
                "preview": [
                    ("Бюджет текстур", "6–8 ГБ (Высокое)", "Качество"),
                    ("LOD моделей", "1.0 (Макс.)", "Качество"),
                    ("Тени и сглаживание", "Высокое / TSAA", "Качество"),
                    ("V-Sync", "Выкл", "Input Lag"),
                ],
                "data": {"setting.stream_memory": "1000000", "setting.mat_vsync_mode": "0", "setting.mat_backbuffer_count": "0", "setting.mat_antialias_mode": "12", "setting.csm_enabled": "1", "setting.volumetric_lighting": "1", "setting.ssao_enabled": "1", "setting.r_lod_switch_scale": "1.0", "setting.ragdoll_maxcount": "4", "setting.dvs_enable": "0"},
            },
            "esports": {
                "summary": "Киберспорт ALGS: TSAA выкл (макс. чёткость), тени/SSAO/объёмный свет выкл, текстуры 3 ГБ, LOD 0.6, Ragdolls 0.",
                "preview": [
                    ("Сглаживание TSAA", "Выкл (чёткие цели)", "Чёткость"),
                    ("Бюджет текстур", "3 ГБ (Низкое)", "FPS++"),
                    ("Тени / SSAO / Ragdolls", "Выкл / 0", "FPS++"),
                    ("V-Sync / Backbuffer", "Выкл / 0", "Input Lag"),
                ],
                "data": {"setting.stream_memory": "300000", "setting.mat_vsync_mode": "0", "setting.mat_backbuffer_count": "0", "setting.mat_antialias_mode": "0", "setting.csm_enabled": "0", "setting.volumetric_lighting": "0", "setting.ssao_enabled": "0", "setting.r_lod_switch_scale": "0.6", "setting.ragdoll_maxcount": "0", "setting.dvs_enable": "0"},
            },
        },
    },
    "overwatch2": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: Render Scale 75%, все эффекты/тени/отражения на минимум, Reflex On+Boost.",
                "preview": [("Render Scale", "75%", "FPS++"), ("Тени / Свет / Отражения", "Выкл / Низкое", "FPS++"), ("Reduce Buffering / Reflex", "Вкл / On+Boost", "Input Lag")],
                "data": {"Render.13": {"HighQualityUpsampling": '"0"', "DynamicRenderScale": '"0"', "RenderScale": '"75"', "EffectsQuality": '"1"', "LightQuality": '"0"', "LocalFogDetail": '"1"', "LocalReflections": '"0"', "ModelQuality": '"1"', "RefractionDetail": '"0"', "ShadowDetail": '"0"', "SimpleDirectionalShadows": '"0"', "ReflexMode": '"2"', "ReduceBuffering": '"1"', "VSync": '"0"'}},
            },
            "medium": {
                "summary": "Средний ПК: Render Scale 100%, средние модели и эффекты, низкие тени, Reflex On+Boost.",
                "preview": [("Render Scale", "100%", "Чёткость"), ("Модели / Эффекты", "Среднее", "Баланс"), ("Тени / Туман", "Низкое", "FPS++"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"Render.13": {"HighQualityUpsampling": '"0"', "DynamicRenderScale": '"0"', "RenderScale": '"100"', "EffectsQuality": '"2"', "LightQuality": '"1"', "LocalFogDetail": '"1"', "LocalReflections": '"0"', "ModelQuality": '"2"', "RefractionDetail": '"1"', "ShadowDetail": '"1"', "SimpleDirectionalShadows": '"0"', "ReflexMode": '"2"', "ReduceBuffering": '"1"', "VSync": '"0"'}},
            },
            "high": {
                "summary": "Мощный ПК: Render Scale 100%, высокие модели/освещение/тени с отключённым V-Sync и Reflex On+Boost.",
                "preview": [("Render Scale", "100%", "Качество"), ("Модели / Свет / Эффекты", "Высокое", "Качество"), ("Тени и отражения", "Высокое", "Качество"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"Render.13": {"HighQualityUpsampling": '"0"', "DynamicRenderScale": '"0"', "RenderScale": '"100"', "EffectsQuality": '"3"', "LightQuality": '"2"', "LocalFogDetail": '"2"', "LocalReflections": '"1"', "ModelQuality": '"3"', "RefractionDetail": '"2"', "ShadowDetail": '"2"', "SimpleDirectionalShadows": '"0"', "ReflexMode": '"2"', "ReduceBuffering": '"1"', "VSync": '"0"'}},
            },
            "esports": {
                "summary": "Киберспорт OWCS: 100% масштаб без апскейла, минимум визуального мусора, низкие модели (меньше кустов), Reflex On+Boost.",
                "preview": [("Render Scale", "100% фикс.", "Чёткость"), ("Модели / Эффекты", "Низкое (чистый обзор)", "Видимость"), ("Тени / Отражения", "Выкл", "FPS++"), ("Reflex / Reduce Buffering", "On+Boost / Вкл", "Input Lag")],
                "data": {"Render.13": {"HighQualityUpsampling": '"0"', "DynamicRenderScale": '"0"', "RenderScale": '"100"', "EffectsQuality": '"1"', "LightQuality": '"0"', "LocalFogDetail": '"1"', "LocalReflections": '"0"', "ModelQuality": '"1"', "RefractionDetail": '"0"', "ShadowDetail": '"0"', "SimpleDirectionalShadows": '"0"', "ReflexMode": '"2"', "ReduceBuffering": '"1"', "VSync": '"0"'}},
            },
        },
    },
    "fortnite": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: 3D-разрешение 75%, все настройки Low, трава/тени/Lumen/V-Sync выкл.",
                "preview": [("3D-разрешение", "75%", "FPS++"), ("Дальность / Текстуры / Сетки", "Низкое", "FPS++"), ("Lumen / Тени / Трава", "Выкл", "FPS++")],
                "data": _ue_scalability("75.000000", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "/Script/FortniteGame.FortGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "bShowGrass": "False", "bPreferD3D12InGame": "False"}),
            },
            "medium": {
                "summary": "Средний ПК: 100% 3D-разрешение, средняя дальность и текстуры, без теней и Lumen для стабильных 144 FPS.",
                "preview": [("3D-разрешение", "100%", "Чёткость"), ("Дальность / Текстуры", "Среднее", "Баланс"), ("Тени / Lumen", "Выкл", "FPS++")],
                "data": _ue_scalability("100.000000", "1", "1", "0", "0", "0", "1", "1", "1", "0", "1", "/Script/FortniteGame.FortGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "bShowGrass": "False", "bPreferD3D12InGame": "True"}),
            },
            "high": {
                "summary": "Мощный ПК: DX12, 100% 3D-разрешение, высокие текстуры и дальность, умеренные тени, V-Sync и Motion Blur выкл.",
                "preview": [("Рендер / 3D-разрешение", "DX12 · 100%", "Качество"), ("Дальность / Текстуры / Эффекты", "Высокое", "Качество"), ("Motion Blur / V-Sync", "Выкл", "Input Lag")],
                "data": _ue_scalability("100.000000", "2", "2", "2", "1", "1", "2", "2", "2", "1", "2", "/Script/FortniteGame.FortGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "bShowGrass": "True", "bPreferD3D12InGame": "True"}),
            },
            "esports": {
                "summary": "Киберспорт FNCS: 100% 3D, Средняя дальность, все тени/Lumen/отражения/эффекты/трава выкл для 240+ FPS в эндгейме.",
                "preview": [("3D-разрешение / Дальность", "100% / Среднее", "Видимость"), ("Тени / Lumen / Отражения", "Выкл", "FPS++"), ("Текстуры / Эффекты / Трава", "Низкое / Выкл", "FPS++"), ("V-Sync / Motion Blur", "Выкл", "Input Lag")],
                "data": _ue_scalability("100.000000", "1", "0", "0", "0", "0", "0", "0", "0", "0", "0", "/Script/FortniteGame.FortGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "bShowGrass": "False", "bPreferD3D12InGame": "False"}),
            },
        },
    },
    "r6s": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: всё на минимум (включая тени Low и LOD Low), AA/AO/V-Sync выкл, Reflex On+Boost.",
                "preview": [("Тени / LOD / Шейдеры", "Низкое", "FPS++"), ("Сглаживание / AO / Блики", "Выкл", "FPS++"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"DISPLAY_SETTINGS": {"VSync": "0", "NvidiaReflex": "2"}, "QUALITY_SETTINGS": {"Shadow": "0", "LOD": "0", "Shading": "0", "Reflection": "0", "AmbientOcclusion": "0", "LensEffects": "0", "ZoomInDepthOfField": "0", "AntiAliasingMethod": "0"}},
            },
            "medium": {
                "summary": "Средний ПК: Средние тени (видны оперативники!), Высокий LOD, средние шейдеры, V-Sync выкл.",
                "preview": [("Тени / LOD", "Среднее / Высокое", "Видимость"), ("Шейдеры / Отражения", "Среднее / Низкое", "Баланс"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"DISPLAY_SETTINGS": {"VSync": "0", "NvidiaReflex": "2"}, "QUALITY_SETTINGS": {"Shadow": "1", "LOD": "2", "Shading": "1", "Reflection": "0", "AmbientOcclusion": "0", "LensEffects": "0", "ZoomInDepthOfField": "0", "AntiAliasingMethod": "0"}},
            },
            "high": {
                "summary": "Мощный ПК: Высокие тени, Ультра LOD, высокие шейдеры и T-AA, но без бликов, DoF и V-Sync.",
                "preview": [("Тени / LOD / Шейдеры", "Высокое / Ультра", "Качество"), ("Блики / DoF / V-Sync", "Выкл", "Видимость"), ("Reflex", "On+Boost", "Input Lag")],
                "data": {"DISPLAY_SETTINGS": {"VSync": "0", "NvidiaReflex": "2"}, "QUALITY_SETTINGS": {"Shadow": "2", "LOD": "3", "Shading": "2", "Reflection": "1", "AmbientOcclusion": "1", "LensEffects": "0", "ZoomInDepthOfField": "0", "AntiAliasingMethod": "1"}},
            },
            "esports": {
                "summary": "Киберспорт Siege: Средние тени (минимум для теней врагов), Ультра LOD (чёткие пиксели), всё лишнее выкл, Reflex On+Boost.",
                "preview": [("Тени", "Среднее (тени врагов)", "Видимость"), ("LOD объектов", "Ультра (пиксельные щели)", "Видимость"), ("AO / Блики / DoF / AA", "Выкл", "FPS++"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"DISPLAY_SETTINGS": {"VSync": "0", "NvidiaReflex": "2"}, "QUALITY_SETTINGS": {"Shadow": "1", "LOD": "3", "Shading": "0", "Reflection": "0", "AmbientOcclusion": "0", "LensEffects": "0", "ZoomInDepthOfField": "0", "AntiAliasingMethod": "0"}},
            },
        },
    },
    "pubg": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: все ползунки на Очень низкое (0), масштаб рендера 90%, V-Sync и Motion Blur выкл.",
                "preview": [("Масштаб рендера", "90%", "FPS++"), ("Все параметры графики", "Очень низкое", "FPS++"), ("V-Sync / Motion Blur", "Выкл", "Input Lag")],
                "data": _ue_scalability("90.000000", "0", "0", "0", None, None, "0", "0", "0", "0", "0", "/Script/TslGame.TslGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "Sharpen": "True"}),
            },
            "medium": {
                "summary": "Средний ПК: Средние текстуры и сглаживание, низкие тени и листва, Резкость Вкл.",
                "preview": [("Текстуры / Сглаживание", "Среднее", "Баланс"), ("Тени / Листва / Эффекты", "Очень низкое", "FPS++"), ("Резкость / V-Sync", "Вкл / Выкл", "Видимость")],
                "data": _ue_scalability("100.000000", "1", "2", "1", None, None, "0", "2", "0", "0", "1", "/Script/TslGame.TslGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "Sharpen": "True"}),
            },
            "high": {
                "summary": "Мощный ПК: Высокие текстуры, сглаживание и дальность, средние тени, Резкость Вкл, V-Sync выкл.",
                "preview": [("Текстуры / Сглаживание / Дальность", "Высокое", "Качество"), ("Тени / Листва", "Среднее / Низкое", "Баланс"), ("Резкость / V-Sync", "Вкл / Выкл", "Видимость")],
                "data": _ue_scalability("100.000000", "2", "3", "2", None, None, "1", "3", "1", "1", "2", "/Script/TslGame.TslGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "Sharpen": "True"}),
            },
            "esports": {
                "summary": "Киберспорт PUBG: Сглаживание и Текстуры Среднее, Тени/Листва/Эффекты/Постобработка/Дальность Очень низкое, Резкость Вкл.",
                "preview": [("Сглаживание / Текстуры", "Среднее (читаемость)", "Чёткость"), ("Тени / Листва / Эффекты", "Очень низкое", "FPS++"), ("Дальность прорисовки", "Очень низкое (враги видны)", "FPS++"), ("Резкость / V-Sync", "Вкл / Выкл", "Видимость")],
                "data": _ue_scalability("100.000000", "0", "2", "0", None, None, "0", "2", "0", "0", "0", "/Script/TslGame.TslGameUserSettings", {"bUseVSync": "False", "bMotionBlur": "False", "Sharpen": "True"}),
            },
        },
    },
    "warzone": {
        "format": "cod_cst",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: всё на Low/Off, VRAM Scale 65%, V-Sync/Motion Blur/Film Grain выкл, Reflex On+Boost.",
                "preview": [("VRAM Scale Target", "65%", "Стабильность"), ("Тени / Объёмный свет / Тесселяция", "Выкл / Низкое", "FPS++"), ("Reflex / Motion Blur", "On+Boost / Выкл", "Input Lag")],
                "data": {"VSync": '"false"', "SunShadowCascades": '"Low (1 cascade)"', "Tessellation": '"0_Off"', "ScreenSpaceShadowQuality": '"Off"', "VolumetricQuality": '"QUALITY_LOW"', "NvidiaReflex": '"Enabled + boost"', "VideoMemoryScale": '"0.65"', "MotionBlurWorld": '"false"', "MotionBlurWeapon": '"false"', "FilmGrain": '"0.000000"'},
            },
            "medium": {
                "summary": "Средний ПК: VRAM Scale 75%, умеренные тени, без Motion Blur и Film Grain, Reflex On+Boost.",
                "preview": [("VRAM Scale Target", "75%", "Баланс"), ("Тесселяция / Объёмный свет", "Near / Среднее", "Баланс"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"VSync": '"false"', "SunShadowCascades": '"Normal (2 cascades)"', "Tessellation": '"1_Near"', "ScreenSpaceShadowQuality": '"Low"', "VolumetricQuality": '"QUALITY_MEDIUM"', "NvidiaReflex": '"Enabled + boost"', "VideoMemoryScale": '"0.75"', "MotionBlurWorld": '"false"', "MotionBlurWeapon": '"false"', "FilmGrain": '"0.000000"'},
            },
            "high": {
                "summary": "Мощный ПК: VRAM Scale 85%, высокие тени и объёмный свет, но без Motion Blur, зернистости и V-Sync.",
                "preview": [("VRAM Scale Target", "85%", "Качество"), ("Тени / Объёмный свет / Тесселяция", "Высокое", "Качество"), ("Motion Blur / Film Grain / V-Sync", "Выкл", "Видимость")],
                "data": {"VSync": '"false"', "SunShadowCascades": '"Normal (2 cascades)"', "Tessellation": '"2_All"', "ScreenSpaceShadowQuality": '"High"', "VolumetricQuality": '"QUALITY_HIGH"', "NvidiaReflex": '"Enabled + boost"', "VideoMemoryScale": '"0.85"', "MotionBlurWorld": '"false"', "MotionBlurWeapon": '"false"', "FilmGrain": '"0.000000"'},
            },
            "esports": {
                "summary": "Киберспорт Warzone: VRAM 75%, Reflex On+Boost, все тени/тесселяция/объёмный свет Low/Off, Motion Blur и Film Grain 0.",
                "preview": [("VRAM Scale Target", "75%", "Стабильность"), ("Тени / Тесселяция / Объёмный свет", "Низкое / Выкл", "FPS++"), ("Motion Blur / Film Grain", "Выкл (0)", "Видимость"), ("NVIDIA Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"VSync": '"false"', "SunShadowCascades": '"Low (1 cascade)"', "Tessellation": '"0_Off"', "ScreenSpaceShadowQuality": '"Off"', "VolumetricQuality": '"QUALITY_LOW"', "NvidiaReflex": '"Enabled + boost"', "VideoMemoryScale": '"0.75"', "MotionBlurWorld": '"false"', "MotionBlurWeapon": '"false"', "FilmGrain": '"0.000000"'},
            },
        },
    },
    "rust": {
        "format": "rust_cfg",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: Graphics Quality 1, тени/огни/обломки/SSS/FootIK выкл, дальность 1200, минимум деревьев и V-Sync выкл.",
                "preview": [("Graphics Quality", "1 (Минимум)", "FPS++"), ("Тени / Огни / Обломки", "0 / 0 / 0", "FPS++"), ("SSS / FootIK / Стробоскопы", "Выкл", "FPS++"), ("DoF / Motion Blur / V-Sync", "Выкл", "Input Lag")],
                "data": {"graphics.quality": "1", "graphics.shadowcascades": "0", "graphics.shadowlights": "0", "graphics.drawdistance": "1200", "tree.quality": "0", "tree.meshes": "10", "effects.maxgibs": "0", "effects.maxgibdist": "0", "sss.enabled": "False", "player.footik": "False", "legs.enablelegs": "False", "strobelight.forceoff": "True", "client.clampscreenshake": "True", "graphics.dof": "False", "graphics.vm_fov_scale": "False", "effects.motionblur": "False", "graphics.vsync": "0"},
            },
            "medium": {
                "summary": "Средний ПК: Graphics Quality 3, Draw Distance 1800, средние деревья, без обломков, тряски, SSS, DoF и V-Sync.",
                "preview": [("Graphics Quality", "3 (Среднее)", "Баланс"), ("Draw Distance", "1800", "Видимость"), ("Обломки / SSS / Тряска", "Выкл / Сниж.", "FPS++"), ("V-Sync / Motion Blur", "Выкл", "Input Lag")],
                "data": {"graphics.quality": "3", "graphics.shadowcascades": "1", "graphics.shadowlights": "1", "graphics.drawdistance": "1800", "tree.quality": "50", "tree.meshes": "40", "effects.maxgibs": "0", "effects.maxgibdist": "0", "sss.enabled": "False", "strobelight.forceoff": "True", "client.clampscreenshake": "True", "graphics.dof": "False", "effects.motionblur": "False", "graphics.vsync": "0"},
            },
            "high": {
                "summary": "Мощный ПК: Graphics Quality 5, Draw Distance 2500, высокие деревья и тени, без Motion Blur, стробоскопов и V-Sync.",
                "preview": [("Graphics Quality", "5 (Высокое)", "Качество"), ("Draw Distance", "2500 (Макс.)", "Видимость"), ("Тени / Деревья", "2 каскада / 150", "Качество"), ("V-Sync / Motion Blur", "Выкл", "Input Lag")],
                "data": {"graphics.quality": "5", "graphics.shadowcascades": "2", "graphics.shadowlights": "2", "graphics.drawdistance": "2500", "tree.quality": "150", "tree.meshes": "80", "effects.maxgibs": "250", "strobelight.forceoff": "True", "client.clampscreenshake": "True", "graphics.dof": "False", "effects.motionblur": "False", "graphics.vsync": "0"},
            },
            "esports": {
                "summary": "PvP / Киберспорт Rust: Quality 2, Draw Distance 2000, без теней/обломков/SSS/FootIK/стробоскопов, серверный хитмаркер, быстрый крафт 0.",
                "preview": [("Graphics Quality / Дальность", "2 / 2000", "Видимость"), ("Тени / Обломки / SSS / FootIK", "Выкл (0)", "FPS++"), ("Хитмаркер / Тряска / Стробы", "Серверный / Выкл", "PvP"), ("Крафт / Спальники / V-Sync", "0 задержки / Выкл", "Input Lag")],
                "data": {"graphics.quality": "2", "graphics.shadowcascades": "0", "graphics.shadowlights": "0", "graphics.drawdistance": "2000", "tree.quality": "25", "tree.meshes": "20", "effects.maxgibs": "0", "effects.maxgibdist": "0", "sss.enabled": "False", "player.footik": "False", "legs.enablelegs": "False", "strobelight.forceoff": "True", "client.clampscreenshake": "True", "hitnotify.notification_level": "2", "inventory.quickcraftdelay": "0", "client.bag_unclaim_duration": "0", "graphics.dof": "False", "graphics.vm_fov_scale": "False", "effects.motionblur": "False", "graphics.vsync": "0"},
            },
        },
    },
    "tarkov": {
        "format": "json_file",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: Низкие текстуры и тени, видимость 1000, HBAO/SSR/ZBlur/Noise/V-Sync выкл, Streets Low Texture Вкл.",
                "preview": [("Текстуры / Тени", "Низкое / Низкое", "FPS++"), ("Дальность видимости", "1000", "FPS++"), ("HBAO / SSR / Шум / ZBlur", "Выкл", "FPS++"), ("Streets Low Texture / Reflex", "Вкл / On+Boost", "Стабильность")],
                "data": {"TexturesQuality": 0, "ShadowsQuality": 0, "OverallVisibility": 1000.0, "LodBias": 2.0, "HBAO": 0, "SSR": 0, "ZBlur": False, "ChromaticAberrations": False, "Noise": False, "VSync": False, "HighQualityColor": False, "NVidiaReflex": 2, "StreetsLowerTextureResolution": True},
            },
            "medium": {
                "summary": "Средний ПК: Средние текстуры, низкие тени, видимость 1500, TAA, Streets Low Texture Вкл, Reflex On+Boost.",
                "preview": [("Текстуры / Тени", "Среднее / Низкое", "Баланс"), ("Дальность видимости", "1500", "Видимость"), ("HBAO / SSR / Пост-эффекты", "Выкл", "FPS++"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"TexturesQuality": 1, "ShadowsQuality": 0, "OverallVisibility": 1500.0, "LodBias": 2.5, "HBAO": 0, "SSR": 0, "ZBlur": False, "ChromaticAberrations": False, "Noise": False, "VSync": False, "NVidiaReflex": 2, "StreetsLowerTextureResolution": True},
            },
            "high": {
                "summary": "Мощный ПК: Высокие текстуры, средние тени, видимость 2000, HBAO Max Performance, без мыла (ZBlur/Noise выкл) и Reflex On+Boost.",
                "preview": [("Текстуры / Тени", "Высокое / Среднее", "Качество"), ("Дальность видимости", "2000", "Видимость"), ("ZBlur / Шум / Аберрации", "Выкл", "Чёткость"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"TexturesQuality": 2, "ShadowsQuality": 1, "OverallVisibility": 2000.0, "LodBias": 3.0, "HBAO": 1, "SSR": 0, "ZBlur": False, "ChromaticAberrations": False, "Noise": False, "VSync": False, "NVidiaReflex": 2, "StreetsLowerTextureResolution": False},
            },
            "esports": {
                "summary": "PvP стандарт Tarkov: Средние текстуры (не забивают VRAM на Улицах), Низкие тени (светлее в зданиях), видимость 1500, HBAO/SSR/Noise выкл, Reflex On+Boost.",
                "preview": [("Текстуры / Тени", "Среднее / Низкое", "Видимость"), ("Видимость / LOD", "1500 / 2.5", "FPS++"), ("HBAO / SSR / Шум / ZBlur", "Выкл", "Видимость"), ("Streets Low Tex / Reflex", "Вкл / On+Boost", "Input Lag")],
                "data": {"TexturesQuality": 1, "ShadowsQuality": 0, "OverallVisibility": 1500.0, "LodBias": 2.5, "HBAO": 0, "SSR": 0, "ZBlur": False, "ChromaticAberrations": False, "Noise": False, "VSync": False, "NVidiaReflex": 2, "StreetsLowerTextureResolution": True},
            },
        },
    },
    "marvel_rivals": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: рендер 70%, Lumen/Отражения/Тени/Эффекты/Листва на 0, V-Sync выкл.",
                "preview": [("Масштаб рендера", "70%", "FPS++"), ("Lumen GI / Отражения", "Выкл (0)", "FPS++"), ("Тени / Эффекты / Листва", "Низкое (0)", "FPS++")],
                "data": _ue_scalability("70.000000", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "/Script/Marvel.MarvelGameUserSettings", {"bUseVSync": "False"}),
            },
            "medium": {
                "summary": "Средний ПК: рендер 85%, средние текстуры и модели, Lumen и отражения выкл для стабильных 144 FPS.",
                "preview": [("Масштаб рендера", "85%", "Баланс"), ("Текстуры / Дальность", "Среднее", "Баланс"), ("Lumen GI / Отражения", "Выкл", "FPS++")],
                "data": _ue_scalability("85.000000", "1", "1", "0", "0", "0", "1", "1", "1", "0", "1", "/Script/Marvel.MarvelGameUserSettings", {"bUseVSync": "False"}),
            },
            "high": {
                "summary": "Мощный ПК: 100% масштаб, высокие текстуры и модели, умеренный свет, V-Sync выкл.",
                "preview": [("Масштаб рендера", "100%", "Качество"), ("Текстуры / Эффекты / Дальность", "Высокое", "Качество"), ("V-Sync", "Выкл", "Input Lag")],
                "data": _ue_scalability("100.000000", "2", "2", "2", "1", "1", "2", "2", "2", "1", "2", "/Script/Marvel.MarvelGameUserSettings", {"bUseVSync": "False"}),
            },
            "esports": {
                "summary": "Киберспорт Marvel Rivals: Lumen GI и Отражения выкл (+35% FPS), все эффекты/тени Low, рендер 85–100%, V-Sync выкл.",
                "preview": [("Lumen GI / Отражения", "Выкл (+35% FPS)", "FPS++"), ("Тени / Эффекты / Листва", "Низкое (чистый тимфайт)", "Видимость"), ("Текстуры / Дальность", "Среднее / Низкое", "FPS++"), ("V-Sync", "Выкл", "Input Lag")],
                "data": _ue_scalability("90.000000", "1", "0", "0", "0", "0", "0", "1", "0", "0", "0", "/Script/Marvel.MarvelGameUserSettings", {"bUseVSync": "False"}),
            },
        },
    },
    "the_finals": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: масштаб 75%, все параметры UE5 и GI на минимум (0), V-Sync выкл.",
                "preview": [("Масштаб рендера", "75%", "FPS++"), ("RTX GI / Отражения / Тени", "Static / Низкое", "FPS++"), ("Эффекты / Постобработка", "Низкое", "FPS++")],
                "data": _ue_scalability("75.000000", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "/Script/Discovery.DiscoveryGameUserSettings", {"bUseVSync": "False"}),
            },
            "medium": {
                "summary": "Средний ПК: масштаб 90%, средняя дальность и текстуры, Static GI, низкие тени.",
                "preview": [("Масштаб рендера", "90%", "Баланс"), ("Дальность / Текстуры", "Среднее", "Видимость"), ("RTX GI / Тени", "Static / Низкое", "FPS++")],
                "data": _ue_scalability("90.000000", "1", "1", "0", "0", "0", "0", "1", "0", "0", "1", "/Script/Discovery.DiscoveryGameUserSettings", {"bUseVSync": "False"}),
            },
            "high": {
                "summary": "Мощный ПК: 100% натив, высокая дальность и текстуры, Static GI для стабильности при разрушениях, V-Sync выкл.",
                "preview": [("Масштаб рендера", "100%", "Качество"), ("Дальность / Текстуры / Эффекты", "Высокое", "Качество"), ("RTX GI / V-Sync", "Static / Выкл", "FPS++")],
                "data": _ue_scalability("100.000000", "2", "2", "2", "1", "1", "1", "2", "2", "1", "2", "/Script/Discovery.DiscoveryGameUserSettings", {"bUseVSync": "False"}),
            },
            "esports": {
                "summary": "Киберспорт THE FINALS: Static GI (0), Средняя дальность (видны враги на крышах), тени/эффекты/листва 0, V-Sync выкл.",
                "preview": [("RTX Global Illumination", "Static (главный буст FPS)", "FPS++"), ("Дальность прорисовки", "Среднее", "Видимость"), ("Тени / Эффекты / Листва", "Низкое", "FPS++"), ("V-Sync", "Выкл", "Input Lag")],
                "data": _ue_scalability("90.000000", "1", "0", "0", "0", "0", "0", "1", "0", "0", "0", "/Script/Discovery.DiscoveryGameUserSettings", {"bUseVSync": "False"}),
            },
        },
    },
    "deadlock": {
        "format": "vdf",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: FSR Performance, тени/частицы/AO/отражения выкл, V-Sync выкл, Reflex On+Boost.",
                "preview": [("FSR / Масштаб", "Производительность", "FPS++"), ("Тени / Частицы / AO", "Низкое / Выкл", "FPS++"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"setting.mat_vsync": "0", "setting.r_low_latency": "2", "setting.r_particle_global_quality": "0", "setting.shaderquality": "0", "setting.r_aoproxy_enable": "0", "setting.r_csgo_fsr_upsample": "2"},
            },
            "medium": {
                "summary": "Средний ПК: нативное разрешение, средние частицы, низкие шейдеры/AO, Reflex On+Boost.",
                "preview": [("Масштаб", "100% Натив", "Чёткость"), ("Частицы / Шейдеры", "Среднее / Низкое", "Баланс"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"setting.mat_vsync": "0", "setting.r_low_latency": "2", "setting.r_particle_global_quality": "1", "setting.shaderquality": "0", "setting.r_aoproxy_enable": "0", "setting.r_csgo_fsr_upsample": "0"},
            },
            "high": {
                "summary": "Мощный ПК: 100% натив, высокие шейдеры/частицы/AO, V-Sync выкл и Reflex On+Boost.",
                "preview": [("Масштаб", "100% Натив", "Качество"), ("Шейдеры / Частицы / AO", "Высокое", "Качество"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"setting.mat_vsync": "0", "setting.r_low_latency": "2", "setting.r_particle_global_quality": "2", "setting.shaderquality": "1", "setting.r_aoproxy_enable": "1", "setting.r_csgo_fsr_upsample": "0"},
            },
            "esports": {
                "summary": "Киберспорт Deadlock: 100% натив (чёткие души на линии), минимум частиц/AO в 6v6 файтах, Reflex On+Boost.",
                "preview": [("Масштаб рендера", "100% (чёткие души)", "Чёткость"), ("Частицы / Шейдеры / AO", "Низкое / Выкл", "FPS++"), ("Reflex / V-Sync", "On+Boost / Выкл", "Input Lag")],
                "data": {"setting.mat_vsync": "0", "setting.r_low_latency": "2", "setting.r_particle_global_quality": "0", "setting.shaderquality": "0", "setting.r_aoproxy_enable": "0", "setting.r_csgo_fsr_upsample": "0"},
            },
        },
    },
    "minecraft": {
        "format": "colon_kv",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: графика Fast, 6 чанков, симуляция 5, облака/тени/мягкий свет выкл, V-Sync выкл, Raw Input Вкл.",
                "preview": [("Графика / Облака", "Fast / Выкл", "FPS++"), ("Чанки / Симуляция", "6 / 5", "FPS++"), ("Частицы / Тени сущностей", "Минимум / Выкл", "FPS++"), ("V-Sync / Raw Input", "Выкл / Вкл", "Input Lag")],
                "data": {"graphicsMode": "0", "renderDistance": "6", "simulationDistance": "5", "ao": "false", "renderClouds": '"false"', "particles": "2", "entityShadows": "false", "enableVsync": "false", "maxFps": "260", "rawMouseInput": "true", "fovEffectScale": "0.0"},
            },
            "medium": {
                "summary": "Средний ПК: 12 чанков, мягкое освещение Вкл, уменьшенные частицы, V-Sync выкл, Raw Input Вкл.",
                "preview": [("Графика / Мягкий свет", "Fast / Вкл", "Баланс"), ("Чанки / Симуляция", "12 / 8", "Видимость"), ("Частицы", "Уменьшенные", "Баланс"), ("V-Sync / Raw Input", "Выкл / Вкл", "Input Lag")],
                "data": {"graphicsMode": "0", "renderDistance": "12", "simulationDistance": "8", "ao": "true", "renderClouds": '"fast"', "particles": "1", "entityShadows": "true", "enableVsync": "false", "maxFps": "260", "rawMouseInput": "true", "fovEffectScale": "0.5"},
            },
            "high": {
                "summary": "Мощный ПК: графика Fancy, 18 чанков, все эффекты и мягкое освещение Вкл, V-Sync выкл, Raw Input Вкл.",
                "preview": [("Графика / Облака", "Fancy / Fancy", "Качество"), ("Чанки / Симуляция", "18 / 12", "Качество"), ("Мягкий свет / Частицы", "Вкл / Все", "Качество"), ("V-Sync / Raw Input", "Выкл / Вкл", "Input Lag")],
                "data": {"graphicsMode": "1", "renderDistance": "18", "simulationDistance": "12", "ao": "true", "renderClouds": '"true"', "particles": "0", "entityShadows": "true", "enableVsync": "false", "maxFps": "260", "rawMouseInput": "true", "fovEffectScale": "1.0"},
            },
            "esports": {
                "summary": "PvP / Speedrun стандарт: Fast графика, 10 чанков, FOV-эффекты 0% (не сбивают аим!), Raw Mouse Input Вкл, V-Sync выкл, уменьшенные частицы.",
                "preview": [("Графика / Облака", "Fast / Выкл", "FPS++"), ("Чанки / Симуляция", "10 / 6", "FPS++"), ("FOV Effects / Raw Input", "0% / Вкл", "Точность"), ("Частицы / V-Sync", "Уменьшенные / Выкл", "Видимость")],
                "data": {"graphicsMode": "0", "renderDistance": "10", "simulationDistance": "6", "ao": "false", "renderClouds": '"false"', "particles": "1", "entityShadows": "false", "enableVsync": "false", "maxFps": "260", "rawMouseInput": "true", "fovEffectScale": "0.0"},
            },
        },
    },
}


_STEAM_ROOTS_CACHE: tuple[float, list[Path]] | None = None


def _find_steam_roots() -> list[Path]:
    """Discover Steam installation & additional SteamLibrary folders on Windows (30s TTL cache)."""
    global _STEAM_ROOTS_CACHE
    now = time.monotonic()
    if _STEAM_ROOTS_CACHE is not None and (now - _STEAM_ROOTS_CACHE[0]) < 30.0:
        return list(_STEAM_ROOTS_CACHE[1])

    roots: list[Path] = []
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                steam_path, _ = winreg.QueryValueEx(key, "SteamPath")
                p = Path(steam_path)
                if p.exists():
                    roots.append(p)
        except OSError:
            pass

    for fallback in (Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam")):
        if fallback.exists() and fallback not in roots:
            roots.append(fallback)

    extra: list[Path] = []
    path_re = re.compile(r'"path"\s+"([^"]+)"')
    for root in list(roots):
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in path_re.finditer(text):
                    lib = Path(m.group(1).replace("\\\\", "\\"))
                    if lib.exists() and lib not in roots and lib not in extra:
                        extra.append(lib)
            except OSError:
                pass
    result = roots + extra
    _STEAM_ROOTS_CACHE = (now, result)
    return list(result)


class GameAutoOptimizer:
    """Detects game config files, applies 4-tier optimizations, and manages backups."""

    def __init__(self, backup_root: Path | None = None) -> None:
        self._backup_root = backup_root or (CONFIG.user_data_dir / "backups")
        self._backup_root.mkdir(parents=True, exist_ok=True)

    def _game_backup_dir(self, game_id: str) -> Path:
        return self._backup_root / game_id

    def _manifest_path(self, game_id: str) -> Path:
        return self._game_backup_dir(game_id) / "manifest.json"

    def _load_manifest(self, game_id: str) -> dict[str, Any] | None:
        mf = self._manifest_path(game_id)
        if not mf.exists():
            return None
        try:
            return json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def discover_config_files(self, game_id: str) -> list[Path]:
        """Auto-discover real config file(s) for a game on this Windows PC."""
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        roaming_app = Path(os.environ.get("APPDATA", ""))
        user_prof = Path(os.environ.get("USERPROFILE", str(Path.home())))
        docs = user_prof / "Documents"
        found: list[Path] = []

        if game_id == "cs2":
            for root in _find_steam_roots():
                userdata = root / "userdata"
                if userdata.exists():
                    for vid in userdata.glob("*/730/local/cfg/cs2_video.txt"):
                        if vid.is_file() and vid not in found:
                            found.append(vid)
                cfg_dir = root / "steamapps" / "common" / "Counter-Strike Global Offensive" / "game" / "csgo" / "cfg"
                if cfg_dir.is_dir():
                    autoexec = cfg_dir / "autoexec.cfg"
                    if autoexec not in found:
                        found.append(autoexec)
            return found

        if game_id == "valorant":
            cfg_root = local_app / "VALORANT" / "Saved" / "Config"
            if cfg_root.exists():
                for ini in cfg_root.glob("*/Windows/GameUserSettings.ini"):
                    if ini.is_file():
                        found.append(ini)
            return found

        if game_id == "apex":
            cand = user_prof / "Saved Games" / "Respawn" / "Apex" / "local" / "videoconfig.txt"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "overwatch2":
            cand = docs / "Overwatch" / "Settings" / "Settings_v0.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "fortnite":
            cand = local_app / "FortniteGame" / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "r6s":
            r6_root = docs / "My Games" / "Rainbow Six - Siege"
            if r6_root.exists():
                for ini in r6_root.glob("*/GameSettings.ini"):
                    if ini.is_file():
                        found.append(ini)
            return found

        if game_id == "pubg":
            cand = local_app / "TslGame" / "Saved" / "Config" / "WindowsNoEditor" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "warzone":
            players_dir = docs / "Call of Duty" / "players"
            if players_dir.exists():
                csts = sorted(
                    players_dir.glob("options.*.cst"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if csts:
                    found.append(csts[0])
            return found

        if game_id == "rust":
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Rust" / "cfg" / "client.cfg"
                if cand.is_file() and cand not in found:
                    found.append(cand)
            return found

        if game_id == "tarkov":
            cand = roaming_app / "Battlestate Games" / "Escape from Tarkov" / "Settings" / "Graphics.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "marvel_rivals":
            cand = local_app / "Marvel" / "Saved" / "Config" / "Windows" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "the_finals":
            cand = local_app / "Discovery" / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "deadlock":
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Deadlock" / "game" / "citadel" / "cfg" / "video.txt"
                if cand.is_file() and cand not in found:
                    found.append(cand)
            return found

        if game_id == "minecraft":
            cand = roaming_app / ".minecraft" / "options.txt"
            if cand.is_file():
                found.append(cand)
            return found

        return found

    def get_status(self, game_id: str) -> dict[str, Any]:
        spec = GAME_OPT_SPECS.get(game_id)
        if spec is None:
            raise KeyError(f"Авто-оптимизация для игры '{game_id}' не поддерживается.")
        files = self.discover_config_files(game_id)
        manifest = self._load_manifest(game_id)

        profiles_payload: list[dict[str, Any]] = []
        for meta in PROFILE_META:
            pid = meta["id"]
            p_spec = spec["profiles"][pid]
            profiles_payload.append(
                {
                    **meta,
                    "summary": p_spec["summary"],
                    "preview": [
                        {"setting": s, "value": v, "impact": imp}
                        for (s, v, imp) in p_spec["preview"]
                    ],
                }
            )

        return {
            "game_id": game_id,
            "supported": True,
            "detected": len(files) > 0,
            "files": [str(p) for p in files],
            "has_backup": manifest is not None and bool(manifest.get("files")),
            "backup_created_at": manifest.get("created_at") if manifest else None,
            "last_applied_profile": manifest.get("last_profile") if manifest else None,
            "profiles": profiles_payload,
            "summary": spec["profiles"]["esports"]["summary"],
        }

    def _backup_files(self, game_id: str, targets: list[Path], profile: str) -> None:
        existing_manifest = self._load_manifest(game_id)
        bdir = self._game_backup_dir(game_id)
        bdir.mkdir(parents=True, exist_ok=True)

        records: list[dict[str, Any]] = (
            list(existing_manifest.get("files", [])) if existing_manifest else []
        )
        already_backed = {r["original_path"].lower() for r in records}

        for idx, path in enumerate(targets):
            norm = str(path.resolve())
            if norm.lower() in already_backed:
                continue
            existed = path.exists()
            backup_name = f"{len(records)}_{idx}_{path.name}.bak"
            backup_path = bdir / backup_name
            if existed:
                shutil.copy2(path, backup_path)
            records.append(
                {
                    "original_path": norm,
                    "backup_file": backup_name if existed else None,
                    "existed": existed,
                }
            )
            already_backed.add(norm.lower())

        manifest = {
            "game_id": game_id,
            "created_at": (
                existing_manifest.get("created_at")
                if existing_manifest
                else datetime.now(timezone.utc).isoformat()
            ),
            "last_profile": profile,
            "files": records,
        }
        atomic_write_text(
            self._manifest_path(game_id),
            json.dumps(manifest, ensure_ascii=False, indent=2),
        )

    @staticmethod
    def _ensure_writable(path: Path) -> None:
        if path.exists():
            try:
                mode = path.stat().st_mode
                if not (mode & stat.S_IWRITE):
                    os.chmod(path, mode | stat.S_IWRITE)
            except OSError:
                pass

    def _apply_to_file(self, game_id: str, path: Path, profile: str) -> int:
        spec = GAME_OPT_SPECS[game_id]
        fmt = spec["format"]
        p_data = spec["profiles"][profile]["data"]
        existing_text = (
            path.read_bytes().decode("utf-8", errors="ignore") if path.exists() else ""
        )

        if fmt == "cs2_hybrid":
            if path.name.lower().endswith(".cfg"):
                new_text, count = patch_cs2_autoexec(existing_text, profile=profile)
            else:
                new_text, count = patch_vdf_text(existing_text, p_data)
        elif fmt == "ini":
            new_text, count = patch_ini_text(existing_text, p_data)
        elif fmt == "vdf":
            new_text, count = patch_vdf_text(existing_text, p_data)
        elif fmt == "cod_cst":
            new_text, count = patch_cod_cst_text(existing_text, p_data)
        elif fmt == "rust_cfg":
            new_text, count = patch_rust_cfg_text(existing_text, p_data)
        elif fmt == "json_file":
            new_text, count = patch_json_text(existing_text, p_data)
        elif fmt == "colon_kv":
            new_text, count = patch_colon_kv_text(existing_text, p_data)
        else:
            raise ValueError(f"Неизвестный формат конфига: {fmt}")

        path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_writable(path)
        path.write_bytes(new_text.encode("utf-8"))
        return count

    def apply(
        self,
        game_id: str,
        *,
        profile: str = "esports",
        custom_file: str | None = None,
    ) -> dict[str, Any]:
        if game_id not in GAME_OPT_SPECS:
            raise KeyError(f"Авто-оптимизация для игры '{game_id}' не поддерживается.")
        if profile not in VALID_PROFILES:
            raise ValueError(f"Неизвестный профиль оптимизации: '{profile}'.")

        if custom_file:
            targets = [validate_game_config_path(Path(custom_file))]
        else:
            targets = self.discover_config_files(game_id)
        if not targets:
            raise FileNotFoundError(
                "Файлы конфигурации игры не найдены автоматически. "
                "Убедитесь, что игра установлена и запускалась хотя бы раз, или выберите файл конфига вручную."
            )

        self._backup_files(game_id, targets, profile=profile)

        total_changes = 0
        touched: list[str] = []
        for target in targets:
            changes = self._apply_to_file(game_id, target, profile=profile)
            total_changes += changes
            touched.append(str(target))

        status = self.get_status(game_id)
        profile_label = next(m["label"] for m in PROFILE_META if m["id"] == profile)
        return {
            "game_id": game_id,
            "profile": profile,
            "profile_label": profile_label,
            "applied_settings": total_changes,
            "modified_files": touched,
            "summary": GAME_OPT_SPECS[game_id]["profiles"][profile]["summary"],
            "status": status,
        }

    def restore(self, game_id: str) -> dict[str, Any]:
        manifest = self._load_manifest(game_id)
        if not manifest or not manifest.get("files"):
            raise FileNotFoundError("Резервная копия для этой игры не найдена.")

        bdir = self._game_backup_dir(game_id).resolve()
        restored: list[str] = []

        for rec in manifest["files"]:
            orig = validate_game_config_path(Path(rec["original_path"]))
            if rec.get("existed") and rec.get("backup_file"):
                bak = (bdir / str(rec["backup_file"])).resolve()
                if not bak.is_relative_to(bdir):
                    raise PermissionError("Обнаружен недопустимый путь в резервной копии.")
                if bak.exists():
                    orig.parent.mkdir(parents=True, exist_ok=True)
                    self._ensure_writable(orig)
                    shutil.copy2(bak, orig)
                    restored.append(str(orig))
            elif not rec.get("existed") and orig.exists():
                self._ensure_writable(orig)
                orig.unlink()
                restored.append(str(orig))

        shutil.rmtree(bdir, ignore_errors=True)
        return {
            "game_id": game_id,
            "restored_files": restored,
            "status": self.get_status(game_id),
        }
