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

import ctypes
import json
import os
import re
import shutil
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from app.config import CONFIG
from app.core.game_audit import audit_game_config, get_game_profit_profile
from app.core.hardware_profiler import HardwareProfilerService, estimate_fps_for_pc, recommend_for_game
from app.core.security import atomic_write_text, validate_game_config_dir, validate_game_config_path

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
        "description": "Высокая чёткость и детализация без V-Sync и с режимом низкой задержки GPU.",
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
        key_out = orig_k if ":" in orig_k else f"{orig_k}:0.0"
        out.append(f"{key_out} = {val}{eol}")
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


def _deep_merge_json(target: dict[str, Any], updates: dict[str, Any]) -> int:
    applied = 0
    for k, v in updates.items():
        if isinstance(v, dict) and isinstance(target.get(k), dict):
            applied += _deep_merge_json(target[k], v)
        else:
            target[k] = v
            applied += 1
    return applied


def patch_json_text(content: str, updates: dict[str, Any]) -> tuple[str, int]:
    """Patch JSON settings files such as Escape from Tarkov Graphics.ini (deep-merging nested objects)."""
    clean = content.lstrip("\ufeff")
    data = json.loads(clean) if clean.strip() else {}
    if not isinstance(data, dict):
        data = {}
    applied = _deep_merge_json(data, updates)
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
                    "setting.r_csgo_cmaa_enable": "0",
                    "setting.shaderquality": "0",
                    "setting.r_texturefilteringquality": "0",
                    "setting.videocfg_shadow_quality": "0",
                    "setting.videocfg_dynamic_shadows": "0",
                    "setting.videocfg_texture_detail": "0",
                    "setting.videocfg_particle_detail": "0",
                    "setting.videocfg_ao_detail": "0",
                    "setting.videocfg_hdr_detail": "3",
                    "setting.videocfg_fsr_detail": "4",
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
                    "setting.r_csgo_cmaa_enable": "0",
                    "setting.shaderquality": "0",
                    "setting.r_texturefilteringquality": "2",
                    "setting.videocfg_shadow_quality": "1",
                    "setting.videocfg_dynamic_shadows": "1",
                    "setting.videocfg_texture_detail": "1",
                    "setting.videocfg_particle_detail": "1",
                    "setting.videocfg_ao_detail": "0",
                    "setting.videocfg_hdr_detail": "3",
                    "setting.videocfg_fsr_detail": "0",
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
                    "setting.r_csgo_cmaa_enable": "0",
                    "setting.shaderquality": "1",
                    "setting.r_texturefilteringquality": "4",
                    "setting.videocfg_shadow_quality": "2",
                    "setting.videocfg_dynamic_shadows": "1",
                    "setting.videocfg_texture_detail": "2",
                    "setting.videocfg_particle_detail": "2",
                    "setting.videocfg_ao_detail": "1",
                    "setting.videocfg_hdr_detail": "-1",
                    "setting.videocfg_fsr_detail": "0",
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
                    "setting.r_csgo_cmaa_enable": "0",
                    "setting.shaderquality": "0",
                    "setting.r_texturefilteringquality": "1",
                    "setting.videocfg_shadow_quality": "2",
                    "setting.videocfg_dynamic_shadows": "1",
                    "setting.videocfg_texture_detail": "0",
                    "setting.videocfg_particle_detail": "0",
                    "setting.videocfg_ao_detail": "0",
                    "setting.videocfg_hdr_detail": "3",
                    "setting.videocfg_fsr_detail": "0",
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
    "dbd": {
        "format": "ini",
        "profiles": {
            "low": {
                "summary": "Слабый ПК: рендер 80%, все группы UE5 на 0 (максимальная яркость и видимость следов), 120 FPS, V-Sync выкл.",
                "preview": [("Масштаб рендера", "80%", "FPS++"), ("Тени / Постобработка / Эффекты", "Низкое (0)", "Видимость"), ("FPS Limit / V-Sync", "120 / Выкл", "Input Lag")],
                "data": _ue_scalability("80.000000", "0", "0", "0", "0", "0", "0", "0", "0", "0", "0", "/Script/DeadByDaylight.DBDGameUserSettings", {"bUseVSync": "False", "FrameRateLimit": "120.000000", "FPSLimit": "120", "AutoQuality": "False"}),
            },
            "medium": {
                "summary": "Средний ПК: 100% рендер, средние текстуры и дальность, низкие тени и эффекты, 120 FPS, V-Sync выкл.",
                "preview": [("Масштаб рендера", "100%", "Чёткость"), ("Текстуры / Дальность", "Среднее", "Баланс"), ("Тени / Постобработка", "Низкое", "Видимость"), ("FPS Limit / V-Sync", "120 / Выкл", "Input Lag")],
                "data": _ue_scalability("100.000000", "1", "1", "0", "0", "0", "0", "1", "0", "0", "1", "/Script/DeadByDaylight.DBDGameUserSettings", {"bUseVSync": "False", "FrameRateLimit": "120.000000", "FPSLimit": "120", "AutoQuality": "False"}),
            },
            "high": {
                "summary": "Мощный ПК: 100% натив, высокие текстуры/модели/свет, 120 FPS без V-Sync.",
                "preview": [("Масштаб рендера", "100%", "Качество"), ("Текстуры / Дальность / Эффекты", "Высокое", "Качество"), ("FPS Limit / V-Sync", "120 / Выкл", "Input Lag")],
                "data": _ue_scalability("100.000000", "2", "2", "2", "1", "1", "1", "2", "2", "1", "2", "/Script/DeadByDaylight.DBDGameUserSettings", {"bUseVSync": "False", "FrameRateLimit": "120.000000", "FPSLimit": "120", "AutoQuality": "False"}),
            },
            "esports": {
                "summary": "Турнирный стандарт DbD: Low-тени и Low-постобработка (светлые карты и чёткие следы), 100% натив, 120 FPS, V-Sync выкл.",
                "preview": [("Тени / Постобработка / Листва", "Низкое (светлее карты)", "Видимость"), ("Масштаб / Текстуры", "100% / Среднее", "Чёткость"), ("FPS Limit / V-Sync", "120 / Выкл", "Input Lag")],
                "data": _ue_scalability("100.000000", "1", "0", "0", "0", "0", "0", "1", "0", "0", "0", "/Script/DeadByDaylight.DBDGameUserSettings", {"bUseVSync": "False", "FrameRateLimit": "120.000000", "FPSLimit": "120", "AutoQuality": "False"}),
            },
        },
    },
}


_STEAM_ROOTS_CACHE: tuple[float, list[Path]] | None = None

_STEAM_APP_IDS: dict[str, tuple[str, ...]] = {
    "cs2": ("730",),
    "rust": ("252490",),
    "deadlock": ("1422450",),
    "dbd": ("381210",),
}

# If a user selects the game's root installation folder instead of the exact config subfolder,
# automatically descend into the matching subfolder when it exists.
_GAME_SUBDIR_HINTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "cs2": (("game", "csgo", "cfg"), ("csgo", "cfg")),
    "rust": (("cfg",),),
    "deadlock": (("game", "citadel", "cfg"), ("citadel", "cfg")),
    "valorant": (("Saved", "Config"),),
    "fortnite": (("Saved", "Config", "WindowsClient"),),
    "pubg": (("Saved", "Config", "WindowsNoEditor"),),
    "marvel_rivals": (("Saved", "Config", "Windows"), ("Saved", "Config", "WindowsClient")),
    "the_finals": (("Saved", "Config", "WindowsClient"), ("Saved", "Config", "Windows")),
    "overwatch2": (("Settings",),),
    "warzone": (("players",),),
    "apex": (("local",),),
    "tarkov": (("Settings",),),
    "dbd": (("Saved", "Config", "WindowsClient"), ("Saved", "Config", "WindowsNoEditor")),
}


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    out: list[Path] = []
    for p in paths:
        try:
            canon = p.resolve() if p.exists() else p
        except OSError:
            canon = p
        key = str(canon).lower()
        if key not in seen:
            seen.add(key)
            out.append(canon)
    return out


def _find_fixed_drives() -> list[Path]:
    """Return mounted local fixed drive roots (C:\\, D:\\, ...) on Windows without touching network/CD drives."""
    if sys.platform != "win32":
        return []
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        drives: list[Path] = []
        for idx in range(26):
            if bitmask & (1 << idx):
                letter = chr(ord("A") + idx)
                root_str = f"{letter}:\\"
                # DRIVE_FIXED = 3
                if ctypes.windll.kernel32.GetDriveTypeW(root_str) == 3:
                    drives.append(Path(root_str))
        return drives
    except Exception:
        return [Path("C:\\")]


def _read_reg_str(hkey: Any, subkey: str, value_name: str) -> str:
    if winreg is None:
        return ""
    try:
        with winreg.OpenKey(hkey, subkey) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return str(val or "").strip()
    except OSError:
        return ""


def _find_steam_roots(*, force_refresh: bool = False) -> list[Path]:
    """Discover Steam installation & all SteamLibrary folders on Windows (30s TTL cache)."""
    global _STEAM_ROOTS_CACHE
    now = time.monotonic()
    if not force_refresh and _STEAM_ROOTS_CACHE is not None and (now - _STEAM_ROOTS_CACHE[0]) < 30.0:
        return list(_STEAM_ROOTS_CACHE[1])

    candidates: list[Path] = []
    if winreg is not None:
        for hkey, subkey, val_name in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            raw = _read_reg_str(hkey, subkey, val_name)
            if raw:
                p = Path(raw)
                if val_name == "SteamExe":
                    p = p.parent
                if p.exists():
                    candidates.append(p)

    # Scan common Steam / SteamLibrary folders across all fixed local drives
    common_rel = (
        Path("Program Files (x86)") / "Steam",
        Path("Program Files") / "Steam",
        Path("Steam"),
        Path("SteamLibrary"),
        Path("Games") / "Steam",
        Path("Games") / "SteamLibrary",
    )
    drives = _find_fixed_drives() or [Path("C:\\")]
    for drive in drives:
        for rel in common_rel:
            cand = drive / rel
            if cand.exists():
                candidates.append(cand)

    roots = _dedupe_paths(candidates)

    extra: list[Path] = []
    path_re = re.compile(r'"path"\s+"([^"]+)"', re.IGNORECASE)
    for root in list(roots):
        for vdf in (root / "steamapps" / "libraryfolders.vdf", root / "config" / "libraryfolders.vdf"):
            if vdf.is_file():
                try:
                    text = vdf.read_text(encoding="utf-8", errors="ignore")
                    for m in path_re.finditer(text):
                        lib = Path(m.group(1).replace("\\\\", "\\"))
                        if lib.exists():
                            extra.append(lib)
                except OSError:
                    pass
    result = _dedupe_paths(roots + extra)
    _STEAM_ROOTS_CACHE = (now, result)
    return list(result)


def _find_steam_install_locations(game_id: str) -> list[Path]:
    """Read Steam App Uninstall InstallLocation from Windows Registry for exact game install paths."""
    if winreg is None:
        return []
    app_ids = _STEAM_APP_IDS.get(game_id, ())
    found: list[Path] = []
    for app_id in app_ids:
        for subkey in (
            rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App {app_id}",
            rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App {app_id}",
        ):
            raw = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, subkey, "InstallLocation")
            if raw:
                p = Path(raw)
                if p.is_dir():
                    found.append(p)
    return _dedupe_paths(found)


def _find_documents_dirs() -> list[Path]:
    """Discover real Windows Documents directories (including Registry Shell Folders & OneDrive)."""
    user_prof = Path(os.environ.get("USERPROFILE", str(Path.home())))
    candidates: list[Path] = []
    if winreg is not None:
        raw = _read_reg_str(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            "Personal",
        )
        if raw:
            p = Path(os.path.expandvars(raw))
            if p.is_dir():
                candidates.append(p)
    for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        od = os.environ.get(env_key, "").strip()
        if od:
            p = Path(od) / "Documents"
            if p.is_dir():
                candidates.append(p)
    for fallback in (user_prof / "Documents", user_prof / "OneDrive" / "Documents"):
        if fallback.is_dir():
            candidates.append(fallback)
    return _dedupe_paths(candidates) or [user_prof / "Documents"]


def _find_saved_games_dirs() -> list[Path]:
    """Discover real Windows Saved Games directories (including moved Known Folders)."""
    user_prof = Path(os.environ.get("USERPROFILE", str(Path.home())))
    candidates: list[Path] = []
    if winreg is not None:
        raw = _read_reg_str(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            "{4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}",
        )
        if raw:
            p = Path(os.path.expandvars(raw))
            if p.is_dir():
                candidates.append(p)
    fallback = user_prof / "Saved Games"
    if fallback.is_dir():
        candidates.append(fallback)
    return _dedupe_paths(candidates) or [fallback]


def _resolve_chosen_dir(game_id: str, chosen_dir: Path) -> Path:
    """If user picked a game's root install folder, descend into its config subfolder when present."""
    for parts in _GAME_SUBDIR_HINTS.get(game_id, ()):
        sub = chosen_dir.joinpath(*parts)
        if sub.is_dir():
            return sub
    return chosen_dir


def _adapt_text_for_gpu_vendor(text: str, gpu_vendor: str) -> str:
    if gpu_vendor == "AMD":
        text = text.replace("NVIDIA Reflex On+Boost", "AMD Anti-Lag (в Adrenalin)")
        text = text.replace("Reflex On+Boost", "AMD Anti-Lag (в Adrenalin)")
        text = text.replace("NVIDIA Reflex", "AMD Anti-Lag (в драйвере)")
        text = text.replace("Reflex", "AMD Anti-Lag")
        text = text.replace("Вкл+Ускорение", "Вкл (в Adrenalin)")
        text = text.replace("On+Boost", "Вкл (в Adrenalin)")
    elif gpu_vendor == "Intel":
        text = text.replace("NVIDIA Reflex On+Boost", "Intel Low Latency")
        text = text.replace("Reflex On+Boost", "Intel Low Latency")
        text = text.replace("NVIDIA Reflex", "Intel Low Latency")
        text = text.replace("Reflex", "Low Latency")
    return text


class GameAutoOptimizer:
    """Detects game config files, supports custom per-game config folders, applies 4-tier optimizations, and manages backups."""

    def __init__(
        self,
        backup_root: Path | None = None,
        paths_file: Path | None = None,
        hardware_profiler: HardwareProfilerService | None = None,
    ) -> None:
        self._backup_root = backup_root or (CONFIG.user_data_dir / "backups")
        self._backup_root.mkdir(parents=True, exist_ok=True)
        self._paths_file = paths_file or (self._backup_root.parent / "game_paths.json")
        self._hw_profiler = hardware_profiler or HardwareProfilerService()

    def _load_custom_paths(self) -> dict[str, str]:
        if not self._paths_file.is_file():
            return {}
        try:
            raw = json.loads(self._paths_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    str(k): str(v).strip()
                    for k, v in raw.items()
                    if isinstance(k, str) and isinstance(v, str) and v.strip()
                }
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    def _save_custom_paths(self, mapping: dict[str, str]) -> None:
        atomic_write_text(
            self._paths_file,
            json.dumps(mapping, ensure_ascii=False, indent=2),
            restrict_acl=True,
        )

    def list_custom_config_dirs(self) -> dict[str, str]:
        return self._load_custom_paths()

    def get_custom_config_dir(self, game_id: str) -> Path | None:
        raw = self._load_custom_paths().get(game_id, "").strip()
        if not raw:
            return None
        return Path(raw)

    def set_custom_config_dir(self, game_id: str, raw_dir: str) -> dict[str, Any]:
        if game_id not in GAME_OPT_SPECS:
            raise KeyError(f"Игра '{game_id}' не поддерживается.")
        cleaned = str(raw_dir or "").strip()
        if not cleaned:
            raise ValueError("Не указан путь к папке конфига.")
        validated = validate_game_config_dir(Path(os.path.expandvars(cleaned)))
        resolved = validate_game_config_dir(_resolve_chosen_dir(game_id, validated))
        paths = self._load_custom_paths()
        paths[game_id] = str(resolved)
        self._save_custom_paths(paths)
        return self.get_status(game_id)

    def clear_custom_config_dir(self, game_id: str) -> dict[str, Any]:
        if game_id not in GAME_OPT_SPECS:
            raise KeyError(f"Игра '{game_id}' не поддерживается.")
        paths = self._load_custom_paths()
        if game_id in paths:
            del paths[game_id]
            self._save_custom_paths(paths)
        # Invalidate Steam cache so newly moved/installed libraries are immediately picked up
        _find_steam_roots(force_refresh=True)
        return self.get_status(game_id)

    def _game_backup_dir(self, game_id: str) -> Path:
        clean = str(game_id or "").strip().lower()
        if clean not in GAME_OPT_SPECS:
            raise PermissionError(f"Недопустимый идентификатор игры для резервной копии: {game_id!r}")
        root = self._backup_root.resolve()
        bdir = (root / clean).resolve()
        if not bdir.is_relative_to(root):
            raise PermissionError("Недопустимый путь резервной копии.")
        return bdir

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

    def _discover_in_dir(self, game_id: str, base_dir: Path) -> list[Path]:
        """Discover matching config files inside a specific user-chosen directory."""
        if not base_dir.is_dir():
            return []
        found: list[Path] = []

        if game_id == "cs2":
            direct_vid = base_dir / "cs2_video.txt"
            if direct_vid.is_file():
                found.append(direct_vid)
            for vid in base_dir.glob("*/730/local/cfg/cs2_video.txt"):
                if vid.is_file():
                    found.append(vid)
            # Include Steam userdata cs2_video.txt if available alongside custom cfg folder
            for root in _find_steam_roots():
                userdata = root / "userdata"
                if userdata.is_dir():
                    for vid in userdata.glob("*/730/local/cfg/cs2_video.txt"):
                        if vid.is_file():
                            found.append(vid)
            cfg_target = base_dir / "game" / "csgo" / "cfg"
            autoexec_dir = cfg_target if cfg_target.is_dir() else base_dir
            found.append(autoexec_dir / "autoexec.cfg")
            return _dedupe_paths(found)

        if game_id == "valorant":
            for cand in (
                base_dir / "GameUserSettings.ini",
                base_dir / "Windows" / "GameUserSettings.ini",
            ):
                if cand.is_file():
                    found.append(cand)
            for ini in base_dir.glob("*/Windows/GameUserSettings.ini"):
                if ini.is_file():
                    found.append(ini)
            return _dedupe_paths(found)

        if game_id == "apex":
            for cand in (base_dir / "videoconfig.txt", base_dir / "local" / "videoconfig.txt"):
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "overwatch2":
            for cand in (base_dir / "Settings_v0.ini", base_dir / "Settings" / "Settings_v0.ini"):
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id in ("fortnite", "pubg", "marvel_rivals", "the_finals", "dbd"):
            for cand in (
                base_dir / "GameUserSettings.ini",
                base_dir / "WindowsClient" / "GameUserSettings.ini",
                base_dir / "Windows" / "GameUserSettings.ini",
                base_dir / "WindowsNoEditor" / "GameUserSettings.ini",
            ):
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "r6s":
            direct = base_dir / "GameSettings.ini"
            if direct.is_file():
                found.append(direct)
            for ini in base_dir.glob("*/GameSettings.ini"):
                if ini.is_file():
                    found.append(ini)
            return _dedupe_paths(found)

        if game_id == "warzone":
            csts: list[Path] = []
            for search_dir in (base_dir, base_dir / "players"):
                if search_dir.is_dir():
                    csts.extend(p for p in search_dir.glob("options.*.cst") if p.is_file())
            csts.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            if csts:
                found.append(csts[0])
            return _dedupe_paths(found)

        if game_id == "rust":
            for cand in (base_dir / "client.cfg", base_dir / "cfg" / "client.cfg"):
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "tarkov":
            for cand in (base_dir / "Graphics.ini", base_dir / "Settings" / "Graphics.ini"):
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "deadlock":
            for cand in (
                base_dir / "video.txt",
                base_dir / "game" / "citadel" / "cfg" / "video.txt",
            ):
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "minecraft":
            cand = base_dir / "options.txt"
            if cand.is_file():
                found.append(cand)
            return _dedupe_paths(found)

        return found

    def _discover_auto_config_dirs(self, game_id: str) -> list[Path]:
        """Auto-discover existing config directories for a game even before config files are created."""
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        roaming_app = Path(os.environ.get("APPDATA", ""))
        docs_dirs = _find_documents_dirs()
        saved_dirs = _find_saved_games_dirs()
        dirs: list[Path] = []

        if game_id == "cs2":
            for inst in _find_steam_install_locations("cs2"):
                cfg_dir = inst / "game" / "csgo" / "cfg"
                if cfg_dir.is_dir():
                    dirs.append(cfg_dir)
            for root in _find_steam_roots():
                cfg_dir = root / "steamapps" / "common" / "Counter-Strike Global Offensive" / "game" / "csgo" / "cfg"
                if cfg_dir.is_dir():
                    dirs.append(cfg_dir)
                userdata = root / "userdata"
                if userdata.is_dir():
                    for vid in userdata.glob("*/730/local/cfg"):
                        if vid.is_dir():
                            dirs.append(vid)
            return _dedupe_paths(dirs)

        if game_id == "valorant":
            cfg_root = local_app / "VALORANT" / "Saved" / "Config"
            if cfg_root.is_dir():
                win_dirs = sorted(
                    (p for p in cfg_root.glob("*/Windows") if p.is_dir()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                dirs.extend(win_dirs)
                dirs.append(cfg_root)
            return _dedupe_paths(dirs)

        if game_id == "apex":
            for sg in saved_dirs:
                cand = sg / "Respawn" / "Apex" / "local"
                if cand.is_dir():
                    dirs.append(cand)
            return _dedupe_paths(dirs)

        if game_id == "overwatch2":
            for docs in docs_dirs:
                cand = docs / "Overwatch" / "Settings"
                if cand.is_dir():
                    dirs.append(cand)
            return _dedupe_paths(dirs)

        if game_id == "fortnite":
            cand = local_app / "FortniteGame" / "Saved" / "Config" / "WindowsClient"
            if cand.is_dir():
                dirs.append(cand)
            return dirs

        if game_id == "r6s":
            for docs in docs_dirs:
                r6_root = docs / "My Games" / "Rainbow Six - Siege"
                if r6_root.is_dir():
                    sub_dirs = sorted(
                        (p.parent for p in r6_root.glob("*/GameSettings.ini") if p.is_file()),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    dirs.extend(sub_dirs)
                    dirs.append(r6_root)
            return _dedupe_paths(dirs)

        if game_id == "pubg":
            cand = local_app / "TslGame" / "Saved" / "Config" / "WindowsNoEditor"
            if cand.is_dir():
                dirs.append(cand)
            return dirs

        if game_id == "warzone":
            for docs in docs_dirs:
                cand = docs / "Call of Duty" / "players"
                if cand.is_dir():
                    dirs.append(cand)
            return _dedupe_paths(dirs)

        if game_id == "rust":
            for inst in _find_steam_install_locations("rust"):
                cfg_dir = inst / "cfg"
                if cfg_dir.is_dir():
                    dirs.append(cfg_dir)
            for root in _find_steam_roots():
                cfg_dir = root / "steamapps" / "common" / "Rust" / "cfg"
                if cfg_dir.is_dir():
                    dirs.append(cfg_dir)
            return _dedupe_paths(dirs)

        if game_id == "tarkov":
            cand = roaming_app / "Battlestate Games" / "Escape from Tarkov" / "Settings"
            if cand.is_dir():
                dirs.append(cand)
            for docs in docs_dirs:
                alt = docs / "Escape from Tarkov"
                if alt.is_dir():
                    dirs.append(alt)
            return _dedupe_paths(dirs)

        if game_id == "marvel_rivals":
            for sub in ("Windows", "WindowsClient"):
                cand = local_app / "Marvel" / "Saved" / "Config" / sub
                if cand.is_dir():
                    dirs.append(cand)
            return _dedupe_paths(dirs)

        if game_id == "the_finals":
            for sub in ("WindowsClient", "Windows"):
                cand = local_app / "Discovery" / "Saved" / "Config" / sub
                if cand.is_dir():
                    dirs.append(cand)
            return _dedupe_paths(dirs)

        if game_id == "dbd":
            for sub in ("WindowsClient", "WindowsNoEditor", "EGS"):
                cand = local_app / "DeadByDaylight" / "Saved" / "Config" / sub
                if cand.is_dir():
                    dirs.append(cand)
            return _dedupe_paths(dirs)

        if game_id == "deadlock":
            for inst in _find_steam_install_locations("deadlock"):
                cfg_dir = inst / "game" / "citadel" / "cfg"
                if cfg_dir.is_dir():
                    dirs.append(cfg_dir)
            for root in _find_steam_roots():
                cfg_dir = root / "steamapps" / "common" / "Deadlock" / "game" / "citadel" / "cfg"
                if cfg_dir.is_dir():
                    dirs.append(cfg_dir)
                userdata = root / "userdata"
                if userdata.is_dir():
                    for vid in userdata.glob("*/1422450/local/cfg"):
                        if vid.is_dir():
                            dirs.append(vid)
            return _dedupe_paths(dirs)

        if game_id == "minecraft":
            cand = roaming_app / ".minecraft"
            if cand.is_dir():
                dirs.append(cand)
            return dirs

        return dirs

    def discover_config_files(self, game_id: str) -> list[Path]:
        """Auto-discover real config file(s) for a game (respecting custom per-game config folder)."""
        custom_dir = self.get_custom_config_dir(game_id)
        if custom_dir is not None and custom_dir.is_dir():
            return self._discover_in_dir(game_id, custom_dir)

        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        roaming_app = Path(os.environ.get("APPDATA", ""))
        docs_dirs = _find_documents_dirs()
        saved_dirs = _find_saved_games_dirs()
        found: list[Path] = []

        if game_id == "cs2":
            for inst in _find_steam_install_locations("cs2"):
                cfg_dir = inst / "game" / "csgo" / "cfg"
                if cfg_dir.is_dir():
                    found.append(cfg_dir / "autoexec.cfg")
            for root in _find_steam_roots():
                userdata = root / "userdata"
                if userdata.exists():
                    for vid in userdata.glob("*/730/local/cfg/cs2_video.txt"):
                        if vid.is_file():
                            found.append(vid)
                cfg_dir = root / "steamapps" / "common" / "Counter-Strike Global Offensive" / "game" / "csgo" / "cfg"
                if cfg_dir.is_dir():
                    found.append(cfg_dir / "autoexec.cfg")
            return _dedupe_paths(found)

        if game_id == "valorant":
            cfg_root = local_app / "VALORANT" / "Saved" / "Config"
            if cfg_root.exists():
                for ini in cfg_root.glob("*/Windows/GameUserSettings.ini"):
                    if ini.is_file():
                        found.append(ini)
            return _dedupe_paths(found)

        if game_id == "apex":
            for sg in saved_dirs:
                cand = sg / "Respawn" / "Apex" / "local" / "videoconfig.txt"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "overwatch2":
            for docs in docs_dirs:
                cand = docs / "Overwatch" / "Settings" / "Settings_v0.ini"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "fortnite":
            cand = local_app / "FortniteGame" / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "r6s":
            for docs in docs_dirs:
                r6_root = docs / "My Games" / "Rainbow Six - Siege"
                if r6_root.exists():
                    for ini in r6_root.glob("*/GameSettings.ini"):
                        if ini.is_file():
                            found.append(ini)
            return _dedupe_paths(found)

        if game_id == "pubg":
            cand = local_app / "TslGame" / "Saved" / "Config" / "WindowsNoEditor" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "warzone":
            csts: list[Path] = []
            for docs in docs_dirs:
                players_dir = docs / "Call of Duty" / "players"
                if players_dir.exists():
                    csts.extend(p for p in players_dir.glob("options.*.cst") if p.is_file())
            csts.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            if csts:
                found.append(csts[0])
            return _dedupe_paths(found)

        if game_id == "rust":
            for inst in _find_steam_install_locations("rust"):
                cand = inst / "cfg" / "client.cfg"
                if cand.is_file():
                    found.append(cand)
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Rust" / "cfg" / "client.cfg"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "tarkov":
            cand = roaming_app / "Battlestate Games" / "Escape from Tarkov" / "Settings" / "Graphics.ini"
            if cand.is_file():
                found.append(cand)
            return found

        if game_id == "marvel_rivals":
            for sub in ("Windows", "WindowsClient"):
                cand = local_app / "Marvel" / "Saved" / "Config" / sub / "GameUserSettings.ini"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "the_finals":
            for sub in ("WindowsClient", "Windows"):
                cand = local_app / "Discovery" / "Saved" / "Config" / sub / "GameUserSettings.ini"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "dbd":
            for sub in ("WindowsClient", "WindowsNoEditor", "EGS"):
                cand = local_app / "DeadByDaylight" / "Saved" / "Config" / sub / "GameUserSettings.ini"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "deadlock":
            for inst in _find_steam_install_locations("deadlock"):
                cand = inst / "game" / "citadel" / "cfg" / "video.txt"
                if cand.is_file():
                    found.append(cand)
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Deadlock" / "game" / "citadel" / "cfg" / "video.txt"
                if cand.is_file():
                    found.append(cand)
                userdata = root / "userdata"
                if userdata.is_dir():
                    for vid in userdata.glob("*/1422450/local/cfg/video.txt"):
                        if vid.is_file():
                            found.append(vid)
            return _dedupe_paths(found)

        if game_id == "minecraft":
            cand = roaming_app / ".minecraft" / "options.txt"
            if cand.is_file():
                found.append(cand)
            return found

        return found

    def resolve_config_dir(
        self,
        game_id: str,
        *,
        fallback_template: str = "",
        discovered_files: list[Path] | None = None,
    ) -> dict[str, Any]:
        """Resolve the best config directory to display and open for a game."""
        custom_dir = self.get_custom_config_dir(game_id)
        if custom_dir is not None:
            return {
                "config_dir": str(custom_dir),
                "config_dir_exists": custom_dir.is_dir(),
                "config_dir_source": "custom",
                "custom_config_dir": str(custom_dir),
            }

        auto_dirs = self._discover_auto_config_dirs(game_id)
        if auto_dirs:
            return {
                "config_dir": str(auto_dirs[0]),
                "config_dir_exists": True,
                "config_dir_source": "auto",
                "custom_config_dir": "",
            }

        files = discovered_files if discovered_files is not None else self.discover_config_files(game_id)
        if files:
            parent = files[0].parent
            return {
                "config_dir": str(parent),
                "config_dir_exists": parent.is_dir(),
                "config_dir_source": "auto",
                "custom_config_dir": "",
            }

        expanded_fallback = os.path.expandvars(fallback_template.strip()) if fallback_template else ""
        exists = bool(expanded_fallback) and Path(expanded_fallback).is_dir()
        return {
            "config_dir": expanded_fallback or fallback_template,
            "config_dir_exists": exists,
            "config_dir_source": "auto" if exists else "default",
            "custom_config_dir": "",
        }

    def get_status(self, game_id: str, *, fallback_config_path: str = "") -> dict[str, Any]:
        spec = GAME_OPT_SPECS.get(game_id)
        if spec is None:
            raise KeyError(f"Авто-оптимизация для игры '{game_id}' не поддерживается.")
        files = self.discover_config_files(game_id)
        dir_info = self.resolve_config_dir(
            game_id,
            fallback_template=fallback_config_path,
            discovered_files=files,
        )
        manifest = self._load_manifest(game_id)

        profit = get_game_profit_profile(game_id)
        audit = audit_game_config(game_id, spec["format"], files)
        hw = self._hw_profiler.get_profile()
        hw_rec = recommend_for_game(hw, game_id, audit=audit)
        gpu_vendor = str((hw.get("gpu") or {}).get("vendor") or "Other")
        tier_assessments = hw_rec.get("tier_assessments") or {}
        fps_est = hw_rec.get("fps_estimate") or {}
        tier_fps_map = fps_est.get("tier_fps") or {}

        # Replace generic audit gain string with PC-calibrated FPS gain estimate
        if audit.get("has_config") and fps_est:
            d_fps = int(fps_est.get("delta_fps") or 0)
            d_pct = int(fps_est.get("delta_pct") or 0)
            if d_fps > 2 and d_pct > 0:
                audit["potential_fps_gain"] = f"+{d_fps} FPS (+{d_pct}%)"
            elif int(audit.get("issues_count") or 0) > 0:
                audit["potential_fps_gain"] = "−Input Lag / +Видимость"
            else:
                audit["potential_fps_gain"] = "Максимум для вашего ПК"

        profiles_payload: list[dict[str, Any]] = []
        for meta in PROFILE_META:
            pid = meta["id"]
            p_spec = spec["profiles"][pid]
            assess = tier_assessments.get(pid) or {}
            tfps = tier_fps_map.get(pid) or {}
            profiles_payload.append(
                {
                    **meta,
                    "summary": _adapt_text_for_gpu_vendor(p_spec["summary"], gpu_vendor),
                    "profit_tag": assess.get("tag", ""),
                    "tier_fit": assess.get("fit", "good"),
                    "tier_note": assess.get("note", ""),
                    "recommended": pid == hw_rec.get("recommended_profile"),
                    "fps_avg": tfps.get("avg_fps"),
                    "fps_1low": tfps.get("low1_fps"),
                    "fps_delta": tfps.get("delta_fps"),
                    "fps_delta_pct": tfps.get("delta_pct"),
                    "fps_label": tfps.get("label", ""),
                    "preview": [
                        {
                            "setting": _adapt_text_for_gpu_vendor(s, gpu_vendor),
                            "value": _adapt_text_for_gpu_vendor(v, gpu_vendor),
                            "impact": imp,
                        }
                        for (s, v, imp) in p_spec["preview"]
                    ],
                }
            )

        return {
            "game_id": game_id,
            "supported": True,
            "detected": len(files) > 0,
            "files": [str(p) for p in files],
            "config_dir": dir_info["config_dir"],
            "config_dir_exists": dir_info["config_dir_exists"],
            "config_dir_source": dir_info["config_dir_source"],
            "custom_config_dir": dir_info["custom_config_dir"],
            "has_backup": manifest is not None and bool(manifest.get("files")),
            "backup_created_at": manifest.get("created_at") if manifest else None,
            "last_applied_profile": manifest.get("last_profile") if manifest else None,
            "last_apply_report": manifest.get("last_apply_report") if manifest else None,
            "profiles": profiles_payload,
            "summary": _adapt_text_for_gpu_vendor(spec["profiles"]["esports"]["summary"], gpu_vendor),
            "profit": profit,
            "audit": audit,
            "hardware": hw,
            "hardware_recommendation": hw_rec,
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
        if existing_manifest and isinstance(existing_manifest.get("last_apply_report"), dict):
            manifest["last_apply_report"] = existing_manifest["last_apply_report"]
        atomic_write_text(
            self._manifest_path(game_id),
            json.dumps(manifest, ensure_ascii=False, indent=2),
        )

    def _save_apply_report(self, game_id: str, report: dict[str, Any]) -> None:
        manifest = self._load_manifest(game_id)
        if not manifest:
            return
        manifest["last_apply_report"] = report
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

        spec = GAME_OPT_SPECS[game_id]
        before_audit = audit_game_config(game_id, spec["format"], targets)

        try:
            self._backup_files(game_id, targets, profile=profile)
        except PermissionError as exc:
            raise PermissionError(
                "Нет прав на сохранение резервной копии конфига (%APPDATA%\\GameEdit\\backups). "
                "Если GameEdit запущен из защищённой папки (Low Integrity), установите его через установщик в Program Files "
                "или перенесите сборку в обычную папку на диске."
            ) from exc

        total_changes = 0
        touched: list[str] = []
        for target in targets:
            try:
                changes = self._apply_to_file(game_id, target, profile=profile)
            except PermissionError as exc:
                raise PermissionError(
                    f"Нет доступа на запись в файл конфига ({target}). "
                    "Закройте игру, снимите атрибут «Только чтение» и убедитесь, что GameEdit запущен не из папки с Low Integrity."
                ) from exc
            total_changes += changes
            touched.append(str(target))

        after_audit = audit_game_config(game_id, spec["format"], targets)
        hw = self._hw_profiler.get_profile()
        profile_label = next(m["label"] for m in PROFILE_META if m["id"] == profile)
        fps_report = estimate_fps_for_pc(
            hw,
            game_id,
            profile=profile,
            before_audit=before_audit,
            after_audit=after_audit,
            applied=True,
        )
        fps_report["profile_label"] = profile_label
        fps_report["applied_settings"] = total_changes
        fps_report["applied_at"] = datetime.now(timezone.utc).isoformat()
        try:
            self._save_apply_report(game_id, fps_report)
        except OSError:
            pass

        status = self.get_status(game_id)
        return {
            "game_id": game_id,
            "profile": profile,
            "profile_label": profile_label,
            "applied_settings": total_changes,
            "modified_files": touched,
            "summary": spec["profiles"][profile]["summary"],
            "fps_report": fps_report,
            "status": status,
        }

    def restore(self, game_id: str) -> dict[str, Any]:
        clean = str(game_id or "").strip().lower()
        if clean not in GAME_OPT_SPECS:
            raise PermissionError(f"Недопустимый идентификатор игры для отката: {game_id!r}")
        manifest = self._load_manifest(clean)
        if not manifest or not manifest.get("files"):
            raise FileNotFoundError("Резервная копия для этой игры не найдена.")

        bdir = self._game_backup_dir(clean)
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
            "game_id": clean,
            "restored_files": restored,
            "status": self.get_status(clean),
        }
