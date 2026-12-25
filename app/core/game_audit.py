"""Per-game optimization profit ratings and live user config auditor for Games Hub.

Evaluates:
1. Expected optimization profit for every supported game (FPS gain, Input Lag reduction,
   clarity impact, overall 1-10 score, and per-tier gain tags).
2. Live audit of the user's real installed game config file across all 7 config formats
   (INI, Valve VDF, CS2 hybrid, CoD .cst, Rust client.cfg, Tarkov JSON, Minecraft options.txt),
   returning a 0-100 health score, grade (S/A/B/C/D), passed checks, and prioritized
   recommendations on what to fix.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# --- 1. Per-Game Optimization Profit Profiles (all 15 Games Hub titles) ---

GAME_PROFIT_PROFILES: dict[str, dict[str, Any]] = {
    "cs2": {
        "profit_score": 9.6,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+20–40% FPS",
        "latency_gain": "−25–40% Input Lag",
        "clarity_gain": "+Тени врагов и контраст",
        "summary": "В Source 2 правильный баланс теней (Высокие), отключение AO/FSR и NVIDIA Reflex On+Boost резко снижают фризы и дают тактическое преимущество.",
        "top_wins": [
            "NVIDIA Reflex → On+Boost и V-Sync → Выкл (−Input Lag)",
            "AO, частицы и FSR → Выкл / Низкое (+20–35% FPS и без мыла)",
            "Динамические тени + Контраст игроков → Вкл (видны тени врагов)",
        ],
        "tier_gains": {
            "low": "+35–55% FPS",
            "medium": "+18–30% FPS",
            "high": "+8–15% FPS · 0 Lag",
            "esports": "+20–40% FPS · Pro",
        },
    },
    "valorant": {
        "profit_score": 8.4,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+15–30% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Чистый обзор без шума",
        "summary": "VALORANT упирается в CPU и задержку вывода: минимум эффектов и отключение V-Sync стабилизируют 1% Low FPS в перестрелках.",
        "top_wins": [
            "V-Sync → Выкл (убирает задержку мыши)",
            "Тени, детали и постобработка → Низкое (+15–25% FPS)",
            "Нативный 100% рендер без мыла для точных хедшотов",
        ],
        "tier_gains": {
            "low": "+25–40% FPS",
            "medium": "+12–22% FPS",
            "high": "+5–12% FPS · 0 Lag",
            "esports": "+15–30% FPS · Pro",
        },
    },
    "apex": {
        "profit_score": 9.1,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+25–45% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Чёткость в дыму и бою",
        "summary": "В Apex Legends отключение объёмного освещения, теней CSM, SSAO и TSAA даёт огромный прирост FPS и убирает мыло при трекинге.",
        "top_wins": [
            "Объёмное освещение, CSM-тени и SSAO → Выкл (+25–40% FPS)",
            "TSAA и динамическое разрешение → Выкл (резкие силуэты)",
            "V-Sync и Backbuffer → 0 (минимальный Input Lag)",
        ],
        "tier_gains": {
            "low": "+35–55% FPS",
            "medium": "+18–30% FPS",
            "high": "+8–15% FPS · 0 Lag",
            "esports": "+25–45% FPS · Pro",
        },
    },
    "overwatch2": {
        "profit_score": 8.6,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+20–35% FPS",
        "latency_gain": "−25–40% Input Lag",
        "clarity_gain": "+Меньше визуального шума",
        "summary": "Reduce Buffering + NVIDIA Reflex On+Boost и снижение эффектов/отражений критически важны для стабильного фреймтайма в хаотичных файтах.",
        "top_wins": [
            "Reflex On+Boost + Reduce Buffering → Вкл (−Input Lag)",
            "Тени, отражения и преломления → Выкл (+20–30% FPS)",
            "Фиксированный 100% Render Scale без авто-мыла",
        ],
        "tier_gains": {
            "low": "+30–45% FPS",
            "medium": "+15–25% FPS",
            "high": "+8–14% FPS · 0 Lag",
            "esports": "+20–35% FPS · Pro",
        },
    },
    "fortnite": {
        "profit_score": 9.3,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+30–55% FPS",
        "latency_gain": "−25–40% Input Lag",
        "clarity_gain": "+Чистые стройки без травы",
        "summary": "Отключение Lumen GI, отражений, травы и теней в UE5 превращает Fortnite из тяжёлой игры в стабильные 240+ FPS в эндгейме.",
        "top_wins": [
            "Lumen GI и отражения → Выкл (+30–45% FPS)",
            "Трава, тени и Motion Blur → Выкл (врагов видно сразу)",
            "V-Sync → Выкл (быстрые эдиты без задержки)",
        ],
        "tier_gains": {
            "low": "+40–65% FPS",
            "medium": "+20–35% FPS",
            "high": "+10–20% FPS · 0 Lag",
            "esports": "+30–55% FPS · Pro",
        },
    },
    "r6s": {
        "profit_score": 8.7,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+15–30% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Пиксель-пики и тени врагов",
        "summary": "Правильная комбинация LOD Ультра + Тени Средние + отключение AO/DoF/бликов даёт максимальную видимость в прострелах и высокий FPS.",
        "top_wins": [
            "Тени → Средние (динамические тени врагов), LOD → Ультра",
            "AO, блики линз и DoF в прицеле → Выкл (+15–25% FPS)",
            "NVIDIA Reflex → On+Boost, V-Sync → Выкл",
        ],
        "tier_gains": {
            "low": "+25–40% FPS",
            "medium": "+15–25% FPS",
            "high": "+8–15% FPS · 0 Lag",
            "esports": "+15–30% FPS · Pro",
        },
    },
    "pubg": {
        "profit_score": 8.9,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+20–38% FPS",
        "latency_gain": "−15–30% Input Lag",
        "clarity_gain": "+Видно врагов в траве",
        "summary": "Снижение листвы, теней, эффектов и постобработки в PUBG одновременно даёт сильный буст FPS и убирает лишнюю растительность.",
        "top_wins": [
            "Листва, тени и постобработка → Очень низкое (+20–35% FPS)",
            "Motion Blur и V-Sync → Выкл, Резкость (Sharpen) → Вкл",
            "Сглаживание + Текстуры → Средние (читаемость на дистанции)",
        ],
        "tier_gains": {
            "low": "+30–50% FPS",
            "medium": "+18–28% FPS",
            "high": "+8–15% FPS · 0 Lag",
            "esports": "+20–38% FPS · Pro",
        },
    },
    "warzone": {
        "profit_score": 9.0,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+20–40% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Без зернистости и блюра",
        "summary": "В Warzone правильный лимит VRAM (0.75), отключение тесселяции, объёмного света и размытия избавляют от микрофризов и мыла.",
        "top_wins": [
            "Объёмное качество, тени и тесселяция → Выкл/Низкое (+20–35% FPS)",
            "VideoMemoryScale → 0.75 (убирает статтеры VRAM)",
            "Motion Blur, Film Grain → Выкл, Reflex → On+Boost",
        ],
        "tier_gains": {
            "low": "+30–50% FPS",
            "medium": "+15–28% FPS",
            "high": "+10–18% FPS · 0 Lag",
            "esports": "+20–40% FPS · Pro",
        },
    },
    "rust": {
        "profit_score": 9.2,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+20–45% FPS",
        "latency_gain": "−15–30% Input Lag",
        "clarity_gain": "+PvP преимущество (гибсы/тряска)",
        "summary": "Конфиг Rust даёт не только +20–45% FPS (тени, гибсы, FootIK, SSS), но и реальные PvP-преимущества: ноль обломков, нет тряски и мгновенный крафт.",
        "top_wins": [
            "Каскады теней, SSS, FootIK и гибсы → 0 / Выкл (+25–40% FPS)",
            "Тряска экрана, DoF и Motion Blur → Выкл (+Видимость в PvP)",
            "Серверные хитмаркеры и быстрый крафт → Вкл",
        ],
        "tier_gains": {
            "low": "+35–55% FPS",
            "medium": "+20–35% FPS",
            "high": "+10–18% FPS · PvP",
            "esports": "+20–45% FPS · PvP",
        },
    },
    "tarkov": {
        "profit_score": 9.4,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+25–45% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Чистая картинка без шума",
        "summary": "В Escape from Tarkov отключение HBAO/SSR/шума, режим Streets Low Textures и правильный LOD спасают FPS на тяжёлых картах вроде Улиц Таркова.",
        "top_wins": [
            "HBAO, SSR, ZBlur, шум и хроматика → Выкл (+20–35% FPS)",
            "Streets Lower Texture Resolution → Вкл (без фризов на Улицах)",
            "NVIDIA Reflex → On+Boost, V-Sync → Выкл",
        ],
        "tier_gains": {
            "low": "+35–55% FPS",
            "medium": "+20–32% FPS",
            "high": "+10–18% FPS · 0 Lag",
            "esports": "+25–45% FPS · Pro",
        },
    },
    "marvel_rivals": {
        "profit_score": 9.5,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+30–55% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Чистые тимфайты в UE5",
        "summary": "Marvel Rivals на Unreal Engine 5 крайне тяжёл по умолчанию — отключение Lumen GI, отражений и эффектов даёт один из самых больших приростов FPS.",
        "top_wins": [
            "Lumen GI и отражения → Выкл (+30–40% FPS сразу)",
            "Тени, эффекты и листва → Низкое (без просадок в ультах)",
            "V-Sync → Выкл (минимальная задержка ввода)",
        ],
        "tier_gains": {
            "low": "+40–65% FPS",
            "medium": "+22–38% FPS",
            "high": "+10–20% FPS · 0 Lag",
            "esports": "+30–55% FPS · Pro",
        },
    },
    "the_finals": {
        "profit_score": 9.3,
        "profit_tier": "max",
        "profit_tier_label": "Максимальный профит",
        "fps_gain": "+25–50% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Стабильность при разрушениях",
        "summary": "Перевод RTX Global Illumination в Static и снижение теней/эффектов удерживают высокий FPS даже при полном обрушении зданий.",
        "top_wins": [
            "Global Illumination и отражения → Низкое/Static (+25–40% FPS)",
            "Тени, эффекты и листва → Низкое (стабильный 1% Low)",
            "V-Sync → Выкл (минимальный Input Lag)",
        ],
        "tier_gains": {
            "low": "+35–60% FPS",
            "medium": "+20–32% FPS",
            "high": "+10–18% FPS · 0 Lag",
            "esports": "+25–50% FPS · Pro",
        },
    },
    "deadlock": {
        "profit_score": 8.8,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+20–38% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Чёткие души и способности",
        "summary": "Снижение частиц, шейдеров и AO в Source 2 избавляет от просадок в замесах 6v6, а отключение FSR делает сферы душ идеально резкими.",
        "top_wins": [
            "Частицы, шейдеры и AO → Низкое/Выкл (+20–35% FPS)",
            "FSR апскейл → Выкл (резкие цели без мыла)",
            "NVIDIA Reflex → On+Boost, V-Sync → Выкл",
        ],
        "tier_gains": {
            "low": "+30–48% FPS",
            "medium": "+16–28% FPS",
            "high": "+8–15% FPS · 0 Lag",
            "esports": "+20–38% FPS · Pro",
        },
    },
    "minecraft": {
        "profit_score": 8.5,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+25–60% FPS",
        "latency_gain": "−15–30% Input Lag",
        "clarity_gain": "+Raw Input и стабильный FOV",
        "summary": "Оптимальная дальность чанков/симуляции, Fast-графика, Raw Input и отключение V-Sync многократно поднимают FPS и убирают рывки мыши.",
        "top_wins": [
            "Графика Fast, облака и AO → Выкл (+25–50% FPS)",
            "Чанки 10 / Симуляция 6 (убирает лаги CPU)",
            "Raw Mouse Input → Вкл, FOV Effects → 0%, V-Sync → Выкл",
        ],
        "tier_gains": {
            "low": "+40–80% FPS",
            "medium": "+20–40% FPS",
            "high": "+10–25% FPS · 0 Lag",
            "esports": "+25–60% FPS · PvP",
        },
    },
    "dbd": {
        "profit_score": 8.3,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+20–40% FPS",
        "latency_gain": "−20–35% Input Lag",
        "clarity_gain": "+Светлее карты и 120 FPS",
        "summary": "Разблокировка лимита до 120 FPS, отключение V-Sync и минимальные тени/листва делают тёмные карты заметно читаемее, а скиллчеки — плавнее.",
        "top_wins": [
            "FPS Limit → 120 и V-Sync → Выкл (плавные скиллчеки)",
            "Тени, постобработка и листва → Низкое (светлее карты)",
            "AutoQuality → Выкл (стабильное разрешение без мыла)",
        ],
        "tier_gains": {
            "low": "+30–50% FPS",
            "medium": "+18–30% FPS",
            "high": "+10–18% FPS · 120 FPS",
            "esports": "+20–40% FPS · 120 FPS",
        },
    },
}


def get_game_profit_profile(game_id: str) -> dict[str, Any]:
    """Return the profit rating profile for a game (always returns a complete dict)."""
    prof = GAME_PROFIT_PROFILES.get(game_id)
    if prof is not None:
        return dict(prof)
    return {
        "profit_score": 8.0,
        "profit_tier": "high",
        "profit_tier_label": "Высокий профит",
        "fps_gain": "+15–30% FPS",
        "latency_gain": "−15–25% Input Lag",
        "clarity_gain": "+Чёткость картинки",
        "summary": "Оптимизация конфига снижает нагрузку на GPU/CPU и убирает лишнюю задержку ввода.",
        "top_wins": [
            "V-Sync → Выкл (−Input Lag)",
            "Тени и эффекты → Низкое (+FPS)",
            "Стабильный 1% Low FPS",
        ],
        "tier_gains": {
            "low": "+25–40% FPS",
            "medium": "+12–22% FPS",
            "high": "+5–12% FPS · 0 Lag",
            "esports": "+15–30% FPS · Pro",
        },
    }


# --- 2. Config Parsers for All 7 Supported Formats ---


def parse_ini_text(content: str) -> dict[str, dict[str, str]]:
    """Parse INI file into `{section_lower: {key_lower: raw_value}}`."""
    data: dict[str, dict[str, str]] = {}
    section = ""
    sec_re = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    kv_re = re.compile(r"^\s*([^=;#\r\n]+?)\s*=\s*(.*?)\s*$")
    for line in content.splitlines():
        m_sec = sec_re.match(line)
        if m_sec:
            section = m_sec.group(1).strip().lower()
            data.setdefault(section, {})
            continue
        m_kv = kv_re.match(line)
        if m_kv:
            k, v = m_kv.group(1).strip().lower(), m_kv.group(2).strip()
            data.setdefault(section, {})[k] = v
    return data


def parse_vdf_text(content: str) -> dict[str, str]:
    """Parse Valve KeyValues ("key" "value") into `{key_lower: value}`."""
    out: dict[str, str] = {}
    kv_re = re.compile(r'^\s*"([^"]+)"\s+"([^"]*)"')
    for line in content.splitlines():
        m = kv_re.match(line)
        if m:
            out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def parse_cod_cst_text(content: str) -> dict[str, str]:
    """Parse Call of Duty options.*.cst (`Key:0.0 = "value"`) into `{base_key_lower: clean_value}`."""
    out: dict[str, str] = {}
    kv_re = re.compile(r"^\s*([A-Za-z0-9_.:-]+)\s*=\s*(.*?)\s*$")
    for line in content.splitlines():
        m = kv_re.match(line)
        if m:
            raw_k = m.group(1).strip()
            val = m.group(2).strip().strip('"')
            out[raw_k.lower()] = val
            base_k = raw_k.split(":")[0].lower()
            out[base_k] = val
    return out


def parse_rust_cfg_text(content: str) -> dict[str, str]:
    """Parse Rust client.cfg (`key "value"`) into `{key_lower: clean_value}`."""
    out: dict[str, str] = {}
    kv_re = re.compile(r'^\s*([A-Za-z0-9_.]+)\s+(.*?)\s*$')
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("//", "#")):
            continue
        m = kv_re.match(stripped)
        if m:
            out[m.group(1).lower()] = m.group(2).strip().strip('"')
    return out


def parse_json_text(content: str) -> dict[str, Any]:
    """Parse JSON config (e.g. Tarkov Graphics.ini) into `{key_lower: value}`."""
    try:
        raw = json.loads(content)
    except (ValueError, TypeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k).lower(): v for k, v in raw.items()}


def parse_colon_kv_text(content: str) -> dict[str, str]:
    """Parse Minecraft options.txt (`key:value`) into `{key_lower: clean_value}`."""
    out: dict[str, str] = {}
    for line in content.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip().lower()] = v.strip().strip('"')
    return out


# --- 3. Semantic Audit Rules per Game ---


@dataclass(frozen=True)
class AuditRule:
    key: str
    label: str
    recommended: str
    mode: str  # bool_false | bool_true | num_le | num_ge | num_eq | contains_any | equals_any
    target: Any
    impact: str  # Input Lag | FPS++ | Видимость | Точность
    severity: str  # critical | warn
    estimated_gain: str
    reason: str
    section: str = ""  # INI section (optional; if empty searches all sections)
    weight: int = 2
    fps_min: int = 0
    fps_max: int = 0
    value_labels: tuple[tuple[str, str], ...] = ()
    flag_if_missing: bool = False


_QUALITY_0_3 = (("0", "Низкое"), ("1", "Среднее"), ("2", "Высокое"), ("3", "Ультра"))
_QUALITY_0_4 = (("0", "Очень низкое"), ("1", "Низкое"), ("2", "Среднее"), ("3", "Высокое"), ("4", "Ультра"))
_BOOL_LABELS = (("0", "Выкл"), ("false", "Выкл"), ("off", "Выкл"), ("1", "Вкл"), ("true", "Вкл"), ("on", "Вкл"))
_REFLEX_LABELS = (("0", "Выкл"), ("1", "Вкл"), ("2", "On+Boost"))


def _ue_scalability_rules(
    *,
    settings_section: str,
    has_lumen: bool = False,
    has_motion_blur: bool = False,
    has_grass: bool = False,
    shadow_max: int = 0,
    foliage_max: int = 0,
    fps_limit_key: str = "",
    fps_limit_min: int = 120,
    extra_rules: tuple[AuditRule, ...] = (),
) -> tuple[AuditRule, ...]:
    rules: list[AuditRule] = [
        AuditRule(
            key="bUseVSync",
            section=settings_section,
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync — он добавляет сильную задержку мыши и режет отзывчивость стрельбы.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="sg.ShadowQuality",
            section="ScalabilityGroups",
            label="Качество теней",
            recommended="Низкое (0)" if shadow_max == 0 else "Среднее или ниже",
            mode="num_le",
            target=shadow_max,
            impact="FPS++",
            severity="critical",
            estimated_gain="+12–22% FPS",
            reason="Высокие тени — один из главных пожирателей видеокарты. Снизьте до минимума для стабильного FPS.",
            weight=3,
            fps_min=10,
            fps_max=20,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="sg.PostProcessQuality",
            section="ScalabilityGroups",
            label="Постобработка",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="Видимость",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Постобработка добавляет свечение и размытие, мешая быстро замечать врагов.",
            weight=2,
            fps_min=5,
            fps_max=10,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="sg.EffectsQuality",
            section="ScalabilityGroups",
            label="Качество эффектов",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+8–15% FPS",
            reason="Высокие эффекты вызывают резкие просадки FPS во время взрывов и способностей.",
            weight=2,
            fps_min=6,
            fps_max=14,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="sg.FoliageQuality",
            section="ScalabilityGroups",
            label="Качество листвы / растительности",
            recommended="Низкое (0)",
            mode="num_le",
            target=foliage_max,
            impact="Видимость",
            severity="warn",
            estimated_gain="+5–10% FPS",
            reason="Меньше лишней листвы — проще замечать противников и выше стабильный FPS.",
            weight=2,
            fps_min=4,
            fps_max=9,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="sg.ShadingQuality",
            section="ScalabilityGroups",
            label="Качество шейдеров",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+5–10% FPS",
            reason="Снижение шейдеров разгружает видеокарту и стабилизирует 1% Low FPS.",
            weight=1,
            fps_min=4,
            fps_max=8,
            value_labels=_QUALITY_0_3,
        ),
    ]
    if has_lumen:
        rules.insert(
            1,
            AuditRule(
                key="sg.GlobalIlluminationQuality",
                section="ScalabilityGroups",
                label="Глобальное освещение (Lumen / GI)",
                recommended="Выкл / Низкое (0)",
                mode="num_le",
                target=0,
                impact="FPS++",
                severity="critical",
                estimated_gain="+20–35% FPS",
                reason="Lumen Global Illumination потребляет огромные ресурсы GPU — отключение даёт максимальный буст FPS.",
                weight=3,
                fps_min=18,
                fps_max=32,
                value_labels=_QUALITY_0_3,
            ),
        )
        rules.insert(
            2,
            AuditRule(
                key="sg.ReflectionQuality",
                section="ScalabilityGroups",
                label="Качество отражений",
                recommended="Выкл / Низкое (0)",
                mode="num_le",
                target=0,
                impact="FPS++",
                severity="critical",
                estimated_gain="+10–18% FPS",
                reason="Динамические отражения сильно нагружают GPU и создают лишние блики.",
                weight=2,
                fps_min=8,
                fps_max=15,
                value_labels=_QUALITY_0_3,
            ),
        )
    if has_motion_blur:
        rules.append(
            AuditRule(
                key="bMotionBlur",
                section=settings_section,
                label="Размытие в движении (Motion Blur)",
                recommended="Выкл",
                mode="bool_false",
                target=False,
                impact="Видимость",
                severity="critical",
                estimated_gain="+Чёткость при фликах",
                reason="Отключите Motion Blur — при резких разворотах картинка смазывается и вы теряете цель.",
                weight=2,
                value_labels=_BOOL_LABELS,
            )
        )
    if has_grass:
        rules.append(
            AuditRule(
                key="bShowGrass",
                section=settings_section,
                label="Отображение травы",
                recommended="Выкл",
                mode="bool_false",
                target=False,
                impact="Видимость",
                severity="warn",
                estimated_gain="+5–8% FPS",
                reason="Отключение травы освобождает GPU и делает силуэты противников заметнее.",
                weight=2,
                fps_min=4,
                fps_max=7,
                value_labels=_BOOL_LABELS,
            )
        )
    if fps_limit_key:
        rules.append(
            AuditRule(
                key=fps_limit_key,
                section=settings_section,
                label="Лимит FPS",
                recommended=f"{fps_limit_min}+ FPS",
                mode="num_ge",
                target=fps_limit_min,
                impact="Input Lag",
                severity="warn",
                estimated_gain="Плавнее 120 FPS",
                reason=f"Повысьте лимит кадров до {fps_limit_min} FPS для снижения задержки и плавных скиллчеков.",
                weight=2,
            )
        )
    rules.extend(extra_rules)
    return tuple(rules)


GAME_AUDIT_RULES: dict[str, tuple[AuditRule, ...]] = {
    "cs2": (
        AuditRule(
            key="setting.mat_vsync",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="V-Sync создаёт заметную задержку мыши в CS2. Обязательно отключите.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.r_low_latency",
            label="NVIDIA Reflex Low Latency",
            recommended="On+Boost (2)",
            mode="num_ge",
            target=1,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−10–25% Input Lag",
            reason="Включите NVIDIA Reflex (Вкл или On+Boost), чтобы сократить очередь кадров и ускорить отклик.",
            weight=3,
            value_labels=_REFLEX_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="setting.videocfg_ao_detail",
            label="Ambient Occlusion (Глобальное затенение)",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+10–18% FPS",
            reason="AO заметно снижает FPS в Source 2 и затемняет углы карты.",
            weight=2,
            fps_min=8,
            fps_max=16,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="setting.videocfg_fsr_detail",
            label="FidelityFX Super Resolution (FSR)",
            recommended="Выкл (Натив)",
            mode="num_le",
            target=0,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Резкие модели врагов",
            reason="FSR сильно мылит головы на дальних дистанциях. Отключите для максимальной чёткости.",
            weight=2,
            value_labels=(("0", "Выкл"), ("1", "Ультра-качество"), ("2", "Качество"), ("3", "Баланс"), ("4", "Производ.")),
        ),
        AuditRule(
            key="setting.videocfg_particle_detail",
            label="Детализация частиц",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+8–15% FPS в смоках",
            reason="Высокие частицы вызывают просадки FPS рядом с молотовыми и дымами.",
            weight=2,
            fps_min=6,
            fps_max=12,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="setting.shaderquality",
            label="Детализация шейдеров",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Низкие шейдеры разгружают видеокарту без потери информативности.",
            weight=2,
            fps_min=5,
            fps_max=10,
            value_labels=(("0", "Низкое"), ("1", "Высокое")),
        ),
        AuditRule(
            key="setting.r_player_visibility_mode",
            label="Повышенный контраст игроков",
            recommended="Вкл",
            mode="bool_true",
            target=True,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Контраст врагов",
            reason="Включите повышенный контраст, чтобы модели противников выделялись на тёмном фоне.",
            weight=2,
            value_labels=_BOOL_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="setting.videocfg_dynamic_shadows",
            label="Динамические тени (Все)",
            recommended="Вкл (Все)",
            mode="num_ge",
            target=1,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Видно тени врагов",
            reason="Включите динамические тени от всех источников — это позволяет видеть тень врага до его выхода.",
            weight=2,
            value_labels=(("0", "Только солнце"), ("1", "Все")),
        ),
    ),
    "valorant": _ue_scalability_rules(
        settings_section="/Script/ShooterGame.ShooterGameUserSettings",
        has_lumen=False,
        shadow_max=0,
        foliage_max=0,
    ),
    "apex": (
        AuditRule(
            key="setting.mat_vsync_mode",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="V-Sync добавляет задержку при трекинге в Apex. Установите 0.",
            weight=3,
            value_labels=(("0", "Выкл"), ("1", "Тройная буф."), ("2", "Адаптивный"), ("3", "Адапт. 1/2")),
        ),
        AuditRule(
            key="setting.volumetric_lighting",
            label="Объёмное освещение",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="critical",
            estimated_gain="+12–20% FPS",
            reason="Объёмный свет тяжело грузит GPU и ухудшает видимость на солнце.",
            weight=3,
            fps_min=10,
            fps_max=18,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.csm_enabled",
            label="Солнечные тени (CSM)",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="critical",
            estimated_gain="+10–18% FPS",
            reason="Отключение каскадных теней даёт стабильный буст FPS на открытых локациях.",
            weight=3,
            fps_min=8,
            fps_max=15,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.ssao_enabled",
            label="Ambient Occlusion (SSAO)",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="warn",
            estimated_gain="+8–14% FPS",
            reason="SSAO затемняет углы и заметно снижает FPS.",
            weight=2,
            fps_min=6,
            fps_max=12,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.mat_antialias_mode",
            label="Сглаживание TSAA",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Резкие цели",
            reason="TSAA размывает движущиеся цели на средней и дальней дистанции.",
            weight=2,
            fps_min=3,
            fps_max=6,
            value_labels=(("0", "Выкл"), ("12", "TSAA")),
        ),
        AuditRule(
            key="setting.dvs_enable",
            label="Динамическое разрешение (Adaptive FPS)",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Стабильная резкость",
            reason="Отключите динамическое разрешение, чтобы картинка не мылилась в бою.",
            weight=2,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.ragdoll_maxcount",
            label="Физика тел (Ragdolls)",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+4–8% FPS",
            reason="Уменьшите количество физических тел для стабильного 1% Low FPS.",
            weight=1,
            fps_min=3,
            fps_max=6,
        ),
    ),
    "overwatch2": (
        AuditRule(
            key="VSync",
            section="Render.13",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync для минимального отклика мыши.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="ReflexMode",
            section="Render.13",
            label="NVIDIA Reflex",
            recommended="On+Boost (2)",
            mode="num_ge",
            target=1,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–25% Input Lag",
            reason="Включите NVIDIA Reflex (On+Boost) для минимальной задержки в тимфайтах.",
            weight=3,
            value_labels=_REFLEX_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="ReduceBuffering",
            section="Render.13",
            label="Сокращение буферизации (Reduce Buffering)",
            recommended="Вкл (1)",
            mode="bool_true",
            target=True,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−1 кадр задержки",
            reason="Включите Reduce Buffering — это ключевая настройка Overwatch 2 против задержки ввода.",
            weight=3,
            value_labels=_BOOL_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="ShadowDetail",
            section="Render.13",
            label="Детализация теней",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+10–18% FPS",
            reason="Снижение теней даёт заметный прирост FPS без потери читаемости.",
            weight=2,
            fps_min=8,
            fps_max=16,
            value_labels=_QUALITY_0_4,
        ),
        AuditRule(
            key="LocalReflections",
            section="Render.13",
            label="Локальные отражения",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Отражения нагружают GPU и создают лишние блики на полу.",
            weight=2,
            fps_min=5,
            fps_max=10,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="DynamicRenderScale",
            section="Render.13",
            label="Динамический масштаб рендера",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Постоянная чёткость",
            reason="Отключите динамический масштаб и зафиксируйте 100%, чтобы картинка не мылилась.",
            weight=2,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="EffectsQuality",
            section="Render.13",
            label="Качество эффектов",
            recommended="Низкое (1)",
            mode="num_le",
            target=1,
            impact="Видимость",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Низкие эффекты уменьшают визуальный шум от ультимейтов.",
            weight=2,
            fps_min=5,
            fps_max=10,
            value_labels=_QUALITY_0_4,
        ),
    ),
    "fortnite": _ue_scalability_rules(
        settings_section="/Script/FortniteGame.FortGameUserSettings",
        has_lumen=True,
        has_motion_blur=True,
        has_grass=True,
        shadow_max=0,
        foliage_max=0,
    ),
    "r6s": (
        AuditRule(
            key="VSync",
            section="DISPLAY_SETTINGS",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync для максимально резких фликов в R6 Siege.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="NvidiaReflex",
            section="DISPLAY_SETTINGS",
            label="NVIDIA Reflex",
            recommended="On+Boost (2)",
            mode="num_ge",
            target=1,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−10–25% Input Lag",
            reason="Включите NVIDIA Reflex (On+Boost) для минимальной задержки ввода.",
            weight=3,
            value_labels=_REFLEX_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="Shadow",
            section="QUALITY_SETTINGS",
            label="Качество теней",
            recommended="Среднее (1)",
            mode="num_eq",
            target=1,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Тени врагов и FPS",
            reason="На «Среднем» видны динамические тени врагов без лишней нагрузки «Высокого/Ультра».",
            weight=2,
            fps_min=5,
            fps_max=12,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="LOD",
            section="QUALITY_SETTINGS",
            label="Детализация объектов (LOD)",
            recommended="Ультра (3)",
            mode="num_ge",
            target=2,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Пиксельные прострелы",
            reason="Повысьте LOD до Высокого/Ультра, чтобы модели врагов не исчезали на дистанции.",
            weight=2,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="AmbientOcclusion",
            section="QUALITY_SETTINGS",
            label="Ambient Occlusion",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+8–15% FPS",
            reason="Отключите AO — углы станут светлее, а FPS вырастет.",
            weight=2,
            fps_min=6,
            fps_max=14,
            value_labels=(("0", "Выкл"), ("1", "SSBC"), ("2", "HBAO+")),
        ),
        AuditRule(
            key="LensEffects",
            section="QUALITY_SETTINGS",
            label="Блики и эффекты линз",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чище обзор",
            reason="Отключите эффекты линз, чтобы вспышки и свет не слепили в перестрелке.",
            weight=1,
            value_labels=(("0", "Выкл"), ("1", "Bloom"), ("2", "Bloom+Lens")),
        ),
        AuditRule(
            key="ZoomInDepthOfField",
            section="QUALITY_SETTINGS",
            label="Глубина резкости в прицеле (DoF)",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чистый ADS",
            reason="Отключите DoF, чтобы фон вокруг прицела оставался резким.",
            weight=2,
            value_labels=_BOOL_LABELS,
        ),
    ),
    "pubg": _ue_scalability_rules(
        settings_section="/Script/TslGame.TslGameUserSettings",
        has_lumen=False,
        has_motion_blur=True,
        shadow_max=0,
        foliage_max=0,
        extra_rules=(
            AuditRule(
                key="Sharpen",
                section="/Script/TslGame.TslGameUserSettings",
                label="Резкость (Sharpen)",
                recommended="Вкл",
                mode="bool_true",
                target=True,
                impact="Видимость",
                severity="warn",
                estimated_gain="+Читаемость вдали",
                reason="Включите Sharpen — враги на дальних дистанциях становятся заметно чётче.",
                weight=1,
                value_labels=_BOOL_LABELS,
            ),
        ),
    ),
    "warzone": (
        AuditRule(
            key="VSync",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync — он резко увеличивает задержку управления в Warzone.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="NvidiaReflex",
            label="NVIDIA Reflex Low Latency",
            recommended="Enabled + boost",
            mode="contains_any",
            target=("enabled", "boost", "on", "1", "2"),
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–25% Input Lag",
            reason="Включите NVIDIA Reflex (Enabled + boost) для быстрого отклика.",
            weight=3,
            flag_if_missing=True,
        ),
        AuditRule(
            key="VolumetricQuality",
            label="Качество объёмного освещения",
            recommended="Низкое (LOW)",
            mode="contains_any",
            target=("low", "off", "0"),
            impact="FPS++",
            severity="critical",
            estimated_gain="+10–18% FPS",
            reason="Высокое объёмное освещение сильно сажает FPS в Warzone.",
            weight=3,
            fps_min=8,
            fps_max=16,
        ),
        AuditRule(
            key="Tessellation",
            label="Тесселяция",
            recommended="Выкл (Off)",
            mode="contains_any",
            target=("off", "0"),
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Отключите тесселяцию для стабильного фреймтайма без потери видимости.",
            weight=2,
            fps_min=5,
            fps_max=10,
        ),
        AuditRule(
            key="ScreenSpaceShadowQuality",
            label="Тени экранного пространства",
            recommended="Выкл (Off)",
            mode="contains_any",
            target=("off", "low", "0"),
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–10% FPS",
            reason="Отключите Screen Space Shadows для прироста FPS и светлых помещений.",
            weight=2,
            fps_min=5,
            fps_max=9,
        ),
        AuditRule(
            key="MotionBlurWorld",
            label="Размытие мира (Motion Blur)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="critical",
            estimated_gain="+Чёткие развороты",
            reason="Отключите World Motion Blur — смазывание мешает замечать врагов при развороте.",
            weight=2,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="FilmGrain",
            label="Зернистость (Film Grain)",
            recommended="0.0",
            mode="num_le",
            target=0.01,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чистая картинка",
            reason="Уберите Film Grain в 0 — шум ухудшает видимость на дальних дистанциях.",
            weight=1,
        ),
    ),
    "rust": (
        AuditRule(
            key="graphics.vsync",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync для резкой стрельбы без задержки.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="graphics.shadowcascades",
            label="Каскады теней",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="critical",
            estimated_gain="+12–22% FPS",
            reason="Каскадные тени — главный потребитель GPU в Rust. Выставите 0.",
            weight=3,
            fps_min=10,
            fps_max=20,
        ),
        AuditRule(
            key="effects.maxgibs",
            label="Обломки построек (Max Gibs)",
            recommended="0 (Мгновенно исчезают)",
            mode="num_le",
            target=0,
            impact="Видимость",
            severity="critical",
            estimated_gain="+10% FPS · PvP преимущество",
            reason="При maxgibs 0 разрушенные стены исчезают мгновенно — видно врага при рейде и нет лагов.",
            weight=3,
            fps_min=6,
            fps_max=12,
        ),
        AuditRule(
            key="effects.motionblur",
            label="Размытие в движении (Motion Blur)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чёткость в PvP",
            reason="Отключите Motion Blur для чёткого обзора при поворотах.",
            weight=2,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="graphics.dof",
            label="Глубина резкости (Depth of Field)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+4–8% FPS",
            reason="Отключите DoF, чтобы дальние объекты не размывались.",
            weight=2,
            fps_min=3,
            fps_max=7,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="sss.enabled",
            label="Подповерхностное рассеивание (SSS)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="warn",
            estimated_gain="+5–10% FPS",
            reason="Отключение SSS разгружает GPU без заметной потери качества.",
            weight=2,
            fps_min=4,
            fps_max=9,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="client.clampscreenshake",
            label="Отключение тряски экрана",
            recommended="Вкл (True)",
            mode="bool_true",
            target=True,
            impact="Точность",
            severity="warn",
            estimated_gain="+Точность при взрывах",
            reason="Включите clampscreenshake — взрывы и выстрелы перестанут сбивать прицел.",
            weight=2,
            value_labels=_BOOL_LABELS,
            flag_if_missing=True,
        ),
    ),
    "tarkov": (
        AuditRule(
            key="VSync",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync в Tarkov для снижения задержки мыши.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="NVidiaReflex",
            label="NVIDIA Reflex",
            recommended="On+Boost (2)",
            mode="num_ge",
            target=1,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–25% Input Lag",
            reason="Включите NVIDIA Reflex (On или On+Boost) для уменьшения задержки.",
            weight=3,
            value_labels=_REFLEX_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="HBAO",
            label="HBAO (Глобальное затенение)",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="critical",
            estimated_gain="+12–20% FPS",
            reason="HBAO сильно сажает FPS в Таркове и затемняет тёмные углы на Развязке/Улицах.",
            weight=3,
            fps_min=10,
            fps_max=18,
            value_labels=(("0", "Выкл"), ("1", "Макс. произв."), ("2", "Высокое"), ("3", "Макс. кач.")),
        ),
        AuditRule(
            key="SSR",
            label="SSR (Отражения экранного пространства)",
            recommended="Выкл (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="critical",
            estimated_gain="+10–18% FPS",
            reason="SSR сильно нагружает GPU, особенно в дождь. Отключите.",
            weight=3,
            fps_min=8,
            fps_max=16,
            value_labels=(("0", "Выкл"), ("1", "Низкое"), ("2", "Высокое"), ("3", "Ультра")),
        ),
        AuditRule(
            key="ShadowsQuality",
            label="Качество теней",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+8–15% FPS",
            reason="Низкие тени снижают нагрузку на CPU и GPU.",
            weight=2,
            fps_min=7,
            fps_max=13,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="StreetsLowerTextureResolution",
            label="Низкое разрешение текстур для Улиц Таркова",
            recommended="Вкл",
            mode="bool_true",
            target=True,
            impact="FPS++",
            severity="warn",
            estimated_gain="+Меньше фризов VRAM",
            reason="Включите эту опцию — она избавляет от жёстких фризов памяти на Улицах Таркова.",
            weight=2,
            fps_min=5,
            fps_max=12,
            value_labels=_BOOL_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="Noise",
            label="Шум (Noise)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чистая картинка",
            reason="Отключите искусственный шум — силуэты ЧВК станут заметнее.",
            weight=1,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="ZBlur",
            label="Z-Blur (Размытие)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чёткость",
            reason="Отключите Z-Blur, чтобы не терять чёткость на дистанции.",
            weight=1,
            value_labels=_BOOL_LABELS,
        ),
    ),
    "marvel_rivals": _ue_scalability_rules(
        settings_section="/Script/Marvel.MarvelGameUserSettings",
        has_lumen=True,
        shadow_max=0,
        foliage_max=0,
    ),
    "the_finals": _ue_scalability_rules(
        settings_section="/Script/Discovery.DiscoveryGameUserSettings",
        has_lumen=True,
        shadow_max=0,
        foliage_max=0,
    ),
    "deadlock": (
        AuditRule(
            key="setting.mat_vsync",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–30 мс задержки",
            reason="Отключите V-Sync для быстрого деная душ без задержки.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.r_low_latency",
            label="NVIDIA Reflex Low Latency",
            recommended="On+Boost (2)",
            mode="num_ge",
            target=1,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−10–25% Input Lag",
            reason="Включите NVIDIA Reflex для минимального отклика.",
            weight=3,
            value_labels=_REFLEX_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="setting.r_particle_global_quality",
            label="Качество частиц",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="critical",
            estimated_gain="+12–20% FPS в замесах",
            reason="В массовых файтах 6v6 частицы сильнее всего роняют FPS.",
            weight=3,
            fps_min=10,
            fps_max=18,
            value_labels=_QUALITY_0_3,
        ),
        AuditRule(
            key="setting.shaderquality",
            label="Качество шейдеров",
            recommended="Низкое (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Снижение шейдеров разгружает видеокарту.",
            weight=2,
            fps_min=5,
            fps_max=10,
            value_labels=(("0", "Низкое"), ("1", "Высокое")),
        ),
        AuditRule(
            key="setting.r_aoproxy_enable",
            label="Ambient Occlusion (AO)",
            recommended="Выкл (0)",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Отключение AO повышает FPS без потери читаемости.",
            weight=2,
            fps_min=5,
            fps_max=10,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="setting.r_csgo_fsr_upsample",
            label="FSR Апскейлинг",
            recommended="Выкл (Натив)",
            mode="num_le",
            target=0,
            impact="Видимость",
            severity="warn",
            estimated_gain="+Чёткие души",
            reason="Отключите FSR для чётких сфер душ на линии.",
            weight=2,
            value_labels=_BOOL_LABELS,
        ),
    ),
    "minecraft": (
        AuditRule(
            key="enableVsync",
            label="Вертикальная синхронизация (V-Sync)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="Input Lag",
            severity="critical",
            estimated_gain="−15–25 мс задержки",
            reason="Отключите V-Sync — без него мышь и PvP-удары ощущаются намного резче.",
            weight=3,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="rawMouseInput",
            label="Прямой ввод мыши (Raw Input)",
            recommended="Вкл",
            mode="bool_true",
            target=True,
            impact="Точность",
            severity="critical",
            estimated_gain="+Точный аим 1:1",
            reason="Включите Raw Mouse Input, чтобы Windows не искажала движения мыши.",
            weight=3,
            value_labels=_BOOL_LABELS,
            flag_if_missing=True,
        ),
        AuditRule(
            key="graphicsMode",
            label="Режим графики",
            recommended="Fast (0)",
            mode="num_le",
            target=0,
            impact="FPS++",
            severity="warn",
            estimated_gain="+15–30% FPS",
            reason="Режим Fast (0) вместо Fancy/Fabulous даёт сильный прирост FPS.",
            weight=2,
            fps_min=12,
            fps_max=26,
            value_labels=(("0", "Fast"), ("1", "Fancy"), ("2", "Fabulous")),
        ),
        AuditRule(
            key="renderDistance",
            label="Дальность прорисовки (чанки)",
            recommended="≤ 12 чанков",
            mode="num_le",
            target=12,
            impact="FPS++",
            severity="warn",
            estimated_gain="+15–30% FPS",
            reason="Слишком высокая прорисовка резко грузит CPU и память. Для PvP оптимально 8–12 чанков.",
            weight=2,
            fps_min=10,
            fps_max=24,
        ),
        AuditRule(
            key="ao",
            label="Мягкое освещение (Smooth Lighting)",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="warn",
            estimated_gain="+6–12% FPS",
            reason="Отключение мягкого освещения ускоряет рендер чанков.",
            weight=1,
            fps_min=5,
            fps_max=10,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="entityShadows",
            label="Тени сущностей",
            recommended="Выкл",
            mode="bool_false",
            target=False,
            impact="FPS++",
            severity="warn",
            estimated_gain="+5–10% FPS",
            reason="Отключение теней мобов и игроков повышает FPS в людных лобби.",
            weight=1,
            fps_min=4,
            fps_max=8,
            value_labels=_BOOL_LABELS,
        ),
        AuditRule(
            key="fovEffectScale",
            label="Эффекты искажения FOV",
            recommended="0% (0.0)",
            mode="num_le",
            target=0.1,
            impact="Точность",
            severity="warn",
            estimated_gain="+Стабильный прицел",
            reason="Уменьшите FOV Effect Scale к 0, чтобы спринт и зелья скорости не сбивали мышечную память.",
            weight=2,
        ),
    ),
    "dbd": _ue_scalability_rules(
        settings_section="/Script/DeadByDaylight.DBDGameUserSettings",
        has_lumen=False,
        shadow_max=0,
        foliage_max=0,
        fps_limit_key="FrameRateLimit",
        fps_limit_min=120,
        extra_rules=(
            AuditRule(
                key="AutoQuality",
                section="/Script/DeadByDaylight.DBDGameUserSettings",
                label="Авто-качество (AutoQuality)",
                recommended="Выкл",
                mode="bool_false",
                target=False,
                impact="Видимость",
                severity="warn",
                estimated_gain="+Без авто-мыла",
                reason="Отключите AutoQuality, чтобы игра сама не сбрасывала ваши настройки.",
                weight=1,
                value_labels=_BOOL_LABELS,
            ),
        ),
    ),
}


def _norm_str(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val).strip().strip('"').strip().lower()


def _to_float(val: Any) -> float | None:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = _norm_str(val)
    try:
        return float(cleaned)
    except ValueError:
        return None


def _format_value(raw: Any, rule: AuditRule) -> str:
    if raw is None:
        return "Не задано"
    norm = _norm_str(raw)
    for k, lbl in rule.value_labels:
        if k.lower() == norm:
            return lbl
    # Handle float-formatted ints like "0.000000" or "120.000000"
    num = _to_float(raw)
    if num is not None and abs(num - round(num)) < 1e-6:
        int_str = str(int(round(num)))
        for k, lbl in rule.value_labels:
            if k.lower() == int_str:
                return lbl
        return int_str
    return str(raw).strip().strip('"')


def _evaluate_rule(rule: AuditRule, raw_val: Any) -> bool:
    norm = _norm_str(raw_val)
    if rule.mode == "bool_false":
        return norm in ("0", "false", "off", "0_off", "no", "0.0")
    if rule.mode == "bool_true":
        return norm in ("1", "true", "on", "yes", "1.0")
    if rule.mode == "num_le":
        num = _to_float(raw_val)
        return num is not None and num <= float(rule.target) + 1e-6
    if rule.mode == "num_ge":
        num = _to_float(raw_val)
        return num is not None and num >= float(rule.target) - 1e-6
    if rule.mode == "num_eq":
        num = _to_float(raw_val)
        return num is not None and abs(num - float(rule.target)) < 1e-5
    if rule.mode == "contains_any":
        tokens = rule.target if isinstance(rule.target, (tuple, list, set)) else (str(rule.target),)
        return any(str(tok).lower() in norm for tok in tokens)
    if rule.mode == "equals_any":
        tokens = {str(tok).lower() for tok in rule.target}
        return norm in tokens
    return True


def _pick_primary_config_file(game_id: str, fmt: str, files: list[Path]) -> Path | None:
    existing = [p for p in files if p.is_file()]
    if not existing:
        return None
    if fmt == "cs2_hybrid":
        for p in existing:
            if p.name.lower().endswith(".txt"):
                return p
    return existing[0]


def _lookup_value(fmt: str, parsed: dict[str, Any], rule: AuditRule) -> tuple[bool, Any]:
    key_l = rule.key.lower()
    if fmt == "ini":
        if rule.section:
            sec_map = parsed.get(rule.section.lower())
            if isinstance(sec_map, dict) and key_l in sec_map:
                return True, sec_map[key_l]
        for sec_map in parsed.values():
            if isinstance(sec_map, dict) and key_l in sec_map:
                return True, sec_map[key_l]
        return False, None
    if key_l in parsed:
        return True, parsed[key_l]
    return False, None


def _parse_config_file(fmt: str, content: str) -> dict[str, Any]:
    if fmt == "ini":
        return parse_ini_text(content)
    if fmt in ("vdf", "cs2_hybrid"):
        return parse_vdf_text(content)
    if fmt == "cod_cst":
        return parse_cod_cst_text(content)
    if fmt == "rust_cfg":
        return parse_rust_cfg_text(content)
    if fmt == "json_file":
        return parse_json_text(content)
    if fmt == "colon_kv":
        return parse_colon_kv_text(content)
    return {}


def audit_game_config(game_id: str, fmt: str, files: list[Path]) -> dict[str, Any]:
    """Audit the user's actual installed game config and generate concrete fix recommendations."""
    rules = GAME_AUDIT_RULES.get(game_id, ())
    primary = _pick_primary_config_file(game_id, fmt, files)

    if primary is None or not rules:
        return {
            "has_config": False,
            "audited_file": "",
            "score": None,
            "grade": None,
            "status": "missing",
            "verdict": "Конфиг игры пока не найден на этом ПК — укажите папку конфига или запустите игру один раз, чтобы оценить ваши настройки.",
            "ok_count": 0,
            "issues_count": 0,
            "critical_count": 0,
            "total_checks": len(rules),
            "potential_fps_gain": "",
            "recommendations": [],
            "passed_checks": [],
        }

    try:
        raw_text = primary.read_bytes().decode("utf-8", errors="ignore")
    except OSError:
        return {
            "has_config": False,
            "audited_file": str(primary),
            "score": None,
            "grade": None,
            "status": "error",
            "verdict": "Не удалось прочитать файл конфигурации игры.",
            "ok_count": 0,
            "issues_count": 0,
            "critical_count": 0,
            "total_checks": len(rules),
            "potential_fps_gain": "",
            "recommendations": [],
            "passed_checks": [],
        }

    parsed = _parse_config_file(fmt, raw_text)
    if not parsed:
        return {
            "has_config": False,
            "audited_file": str(primary),
            "score": None,
            "grade": None,
            "status": "empty",
            "verdict": "Файл конфигурации пуст или ещё не заполнен игрой. Запустите игру или примените пресет GameEdit.",
            "ok_count": 0,
            "issues_count": 0,
            "critical_count": 0,
            "total_checks": len(rules),
            "potential_fps_gain": "",
            "recommendations": [],
            "passed_checks": [],
        }

    passed_checks: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []
    total_weight = 0
    ok_weight = 0
    fps_min_sum = 0
    fps_max_sum = 0

    for rule in rules:
        found, raw_val = _lookup_value(fmt, parsed, rule)
        if not found:
            if not rule.flag_if_missing:
                continue
            total_weight += rule.weight
            recommendations.append(
                {
                    "key": rule.key,
                    "label": rule.label,
                    "current": "Не задано",
                    "recommended": rule.recommended,
                    "severity": "warn",
                    "impact": rule.impact,
                    "estimated_gain": rule.estimated_gain,
                    "reason": rule.reason,
                    "weight": rule.weight,
                    "fps_min": rule.fps_min,
                    "fps_max": rule.fps_max,
                }
            )
            fps_min_sum += rule.fps_min
            fps_max_sum += rule.fps_max
            continue

        total_weight += rule.weight
        cur_label = _format_value(raw_val, rule)
        if _evaluate_rule(rule, raw_val):
            ok_weight += rule.weight
            passed_checks.append(
                {
                    "key": rule.key,
                    "label": rule.label,
                    "current": cur_label,
                    "impact": rule.impact,
                }
            )
        else:
            recommendations.append(
                {
                    "key": rule.key,
                    "label": rule.label,
                    "current": cur_label,
                    "recommended": rule.recommended,
                    "severity": rule.severity,
                    "impact": rule.impact,
                    "estimated_gain": rule.estimated_gain,
                    "reason": rule.reason,
                    "weight": rule.weight,
                    "fps_min": rule.fps_min,
                    "fps_max": rule.fps_max,
                }
            )
            fps_min_sum += rule.fps_min
            fps_max_sum += rule.fps_max

    if total_weight == 0:
        return {
            "has_config": False,
            "audited_file": str(primary),
            "score": None,
            "grade": None,
            "status": "unrecognized",
            "verdict": "В найденном файле пока нет графических параметров для оценки — примените пресет или сохраните настройки в игре.",
            "ok_count": 0,
            "issues_count": 0,
            "critical_count": 0,
            "total_checks": len(rules),
            "potential_fps_gain": "",
            "recommendations": [],
            "passed_checks": [],
        }

    recommendations.sort(key=lambda r: (0 if r["severity"] == "critical" else 1, -int(r["weight"])))
    score = round((ok_weight / total_weight) * 100)
    critical_count = sum(1 for r in recommendations if r["severity"] == "critical")

    if score >= 90 and critical_count == 0:
        grade = "S"
        status = "ok"
        verdict = "Отличные киберспортивные настройки — критичных просадок и лишней задержки не найдено."
    elif score >= 75:
        grade = "A"
        status = "ok"
        verdict = "Хорошая база, но есть пара настроек, которые можно дожать ради дополнительного FPS и отклика."
    elif score >= 55:
        grade = "B"
        status = "warn"
        verdict = "Настройки средние — несколько параметров режут FPS или добавляют задержку ввода."
    elif score >= 35:
        grade = "C"
        status = "warn"
        verdict = "Обнаружены тяжёлые настройки графики и задержки — оптимизация даст заметный прирост."
    else:
        grade = "D"
        status = "bad"
        verdict = "Текущий конфиг сильно тормозит игру и добавляет Input Lag — рекомендуем применить пресет GameEdit."

    if fps_max_sum > 0:
        capped_min = min(45, max(3, int(round(fps_min_sum * 0.85))))
        capped_max = min(65, max(capped_min + 5, int(round(fps_max_sum * 0.85))))
        potential_fps_gain = f"+{capped_min}–{capped_max}% FPS"
    elif recommendations:
        potential_fps_gain = "−Input Lag / +Видимость"
    else:
        potential_fps_gain = "Максимум уже достигнут"

    return {
        "has_config": True,
        "audited_file": str(primary),
        "score": score,
        "grade": grade,
        "status": status,
        "verdict": verdict,
        "ok_count": len(passed_checks),
        "issues_count": len(recommendations),
        "critical_count": critical_count,
        "total_checks": len(passed_checks) + len(recommendations),
        "potential_fps_gain": potential_fps_gain,
        "raw_fps_min_sum": fps_min_sum,
        "raw_fps_max_sum": fps_max_sum,
        "recommendations": [
            {k: v for k, v in rec.items() if k != "weight"} for rec in recommendations
        ],
        "passed_checks": passed_checks,
    }
