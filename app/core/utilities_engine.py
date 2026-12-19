"""Mathematical engines for Gaming Utilities:
- ADS / Scope sensitivity calculator (Monitor Distance / Focal Length)
- Stretched resolution & m_yaw calculator
- CS2 autoexec.cfg generator
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ScopeProfile:
    id: str
    game_id: str
    game_name: str
    scope_name: str
    hipfire_fov: float  # Horizontal FOV in degrees (or consistent FOV basis)
    ads_fov: float
    native_scaling: str  # "linear_fov" (e.g. CS2/Apex zoom ratio 1.0 = fov_ads/fov_hip) or "direct" (multiplier on hipfire)
    setting_name: str
    decimals: int = 3
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SCOPE_PROFILES: tuple[ScopeProfile, ...] = (
    ScopeProfile(
        id="cs2_awp_1",
        game_id="cs2",
        game_name="Counter-Strike 2",
        scope_name="AWP / SSG 08 (1-й зум)",
        hipfire_fov=90.0,
        ads_fov=40.0,
        native_scaling="linear_fov",
        setting_name="zoom_sensitivity_ratio",
        decimals=4,
        notes="При 0% Monitor Distance даёт классическое значение 0.8189.",
    ),
    ScopeProfile(
        id="cs2_awp_2",
        game_id="cs2",
        game_name="Counter-Strike 2",
        scope_name="AWP / SSG 08 (2-й зум)",
        hipfire_fov=90.0,
        ads_fov=15.0,
        native_scaling="linear_fov",
        setting_name="zoom_sensitivity_ratio",
        decimals=4,
        notes="Второе приближение снайперских винтовок.",
    ),
    ScopeProfile(
        id="cs2_aug",
        game_id="cs2",
        game_name="Counter-Strike 2",
        scope_name="AUG / SG 553",
        hipfire_fov=90.0,
        ads_fov=45.0,
        native_scaling="linear_fov",
        setting_name="zoom_sensitivity_ratio",
        decimals=4,
    ),
    ScopeProfile(
        id="val_ads",
        game_id="valorant",
        game_name="VALORANT",
        scope_name="Vandal / Phantom ADS (1.25x)",
        hipfire_fov=103.0,
        ads_fov=89.56,
        native_scaling="linear_fov",
        setting_name="Scoped Sensitivity Multiplier",
        decimals=3,
    ),
    ScopeProfile(
        id="val_op_1",
        game_id="valorant",
        game_name="VALORANT",
        scope_name="Operator (2.5x) / Marshal",
        hipfire_fov=103.0,
        ads_fov=50.53,
        native_scaling="linear_fov",
        setting_name="Scoped Sensitivity Multiplier",
        decimals=3,
        notes="VALORANT автоматически масштабирует сенсу по FOV; множитель 1.0 = 100% MD.",
    ),
    ScopeProfile(
        id="apex_1x",
        game_id="apex",
        game_name="Apex Legends",
        scope_name="1x HCOG / Holo (при FOV 110)",
        hipfire_fov=110.0,
        ads_fov=94.2,
        native_scaling="linear_fov",
        setting_name="ADS Mouse Sensitivity Multiplier",
        decimals=3,
    ),
    ScopeProfile(
        id="apex_2x",
        game_id="apex",
        game_name="Apex Legends",
        scope_name="2x Bruiser (при FOV 110)",
        hipfire_fov=110.0,
        ads_fov=65.4,
        native_scaling="linear_fov",
        setting_name="ADS Mouse Sensitivity Multiplier",
        decimals=3,
    ),
    ScopeProfile(
        id="ow2_widow",
        game_id="overwatch2",
        game_name="Overwatch 2",
        scope_name="Widowmaker / Ana (Zoom)",
        hipfire_fov=103.0,
        ads_fov=51.0,
        native_scaling="direct",
        setting_name="Relative Aim Sensitivity While Zoomed (%)",
        decimals=2,
        notes="Для Overwatch значение задаётся в процентах (например, 37.89% для 0% MD).",
    ),
    ScopeProfile(
        id="ow2_ashe",
        game_id="overwatch2",
        game_name="Overwatch 2",
        scope_name="Ashe (ADS)",
        hipfire_fov=103.0,
        ads_fov=65.8,
        native_scaling="direct",
        setting_name="Relative Aim Sensitivity While Zoomed (%)",
        decimals=2,
        notes="Классическое значение для Ashe при 0% MD ≈ 51.47%.",
    ),
    ScopeProfile(
        id="r6s_1x",
        game_id="r6s",
        game_name="Rainbow Six Siege",
        scope_name="1.0x Holo / Reflex (FOV 84)",
        hipfire_fov=84.0,
        ads_fov=75.6,
        native_scaling="direct",
        setting_name="1.0x ADS Sensitivity",
        decimals=1,
    ),
    ScopeProfile(
        id="r6s_acog",
        game_id="r6s",
        game_name="Rainbow Six Siege",
        scope_name="2.5x ACOG (FOV 84)",
        hipfire_fov=84.0,
        ads_fov=35.3,
        native_scaling="direct",
        setting_name="2.5x ADS Sensitivity",
        decimals=1,
    ),
)

SCOPES_BY_ID = {s.id: s for s in SCOPE_PROFILES}


def calculate_ads_sensitivity(
    *,
    scope_id: str,
    hipfire_cm_360: float,
    monitor_distance_pct: float = 0.0,
    custom_hipfire_fov: float | None = None,
    custom_ads_fov: float | None = None,
) -> dict[str, Any]:
    """Calculate exact ADS / Scope multiplier using Monitor Distance / Focal Length math."""
    if scope_id not in SCOPES_BY_ID:
        raise KeyError(f"Профиль прицела '{scope_id}' не найден.")
    if hipfire_cm_360 <= 0:
        raise ValueError("cm/360° должно быть больше 0.")
    if monitor_distance_pct < 0 or monitor_distance_pct > 200:
        raise ValueError("Monitor Distance должен быть от 0% до 200%.")

    profile = SCOPES_BY_ID[scope_id]
    fov_h = float(custom_hipfire_fov) if custom_hipfire_fov else profile.hipfire_fov
    fov_a = float(custom_ads_fov) if custom_ads_fov else profile.ads_fov
    if fov_h <= 0 or fov_a <= 0 or fov_h >= 179 or fov_a >= 179:
        raise ValueError("FOV должен быть в диапазоне от 1° до 178°.")

    rad_h = math.radians(fov_h / 2.0)
    rad_a = math.radians(fov_a / 2.0)

    # Ideal physical turn-rate ratio (zoomed deg/count divided by hipfire deg/count)
    if monitor_distance_pct == 0.0:
        # 0% Monitor Distance = Focal Length Scaling
        ideal_ratio = math.tan(rad_a) / math.tan(rad_h)
    else:
        p = monitor_distance_pct / 100.0
        ideal_ratio = math.atan(p * math.tan(rad_a)) / math.atan(p * math.tan(rad_h))

    if profile.native_scaling == "linear_fov":
        # Game already multiplies turn speed by (fov_a / fov_h) when setting = 1.0
        engine_base_ratio = fov_a / fov_h
        setting_value = ideal_ratio / engine_base_ratio
        unit = ""
    else:
        # Direct percentage/scalar relative to hipfire
        if profile.game_id in ("overwatch2", "r6s"):
            setting_value = ideal_ratio * 100.0
            unit = "%" if profile.game_id == "overwatch2" else ""
        else:
            setting_value = ideal_ratio
            unit = ""

    ads_cm_360 = hipfire_cm_360 / ideal_ratio
    formatted = f"{setting_value:.{profile.decimals}f}"

    return {
        "scope_id": profile.id,
        "game_name": profile.game_name,
        "scope_name": profile.scope_name,
        "setting_name": profile.setting_name,
        "setting_value": round(setting_value, 6),
        "setting_formatted": formatted,
        "unit": unit,
        "monitor_distance_pct": monitor_distance_pct,
        "hipfire_fov": round(fov_h, 2),
        "ads_fov": round(fov_a, 2),
        "hipfire_cm_360": round(hipfire_cm_360, 2),
        "ads_cm_360": round(ads_cm_360, 2),
        "slowdown_factor": round(1.0 / ideal_ratio, 2),
        "notes": profile.notes,
    }


def calculate_stretch_resolution(
    *,
    native_width: int,
    native_height: int,
    game_width: int,
    game_height: int,
    base_vfov: float = 73.74,
) -> dict[str, Any]:
    """Compare native monitor aspect ratio vs in-game stretched resolution."""
    if min(native_width, native_height, game_width, game_height) <= 0:
        raise ValueError("Ширина и высота разрешения должны быть больше 0.")

    native_ar = native_width / native_height
    game_ar = game_width / game_height
    stretch_factor = native_ar / game_ar

    # Compute actual horizontal FOV from vertical FOV (CS2 default vFOV = 73.74° -> 90° at 4:3, 106.26° at 16:9)
    vfov_rad = math.radians(base_vfov)
    native_hfov = math.degrees(2.0 * math.atan(math.tan(vfov_rad / 2.0) * native_ar))
    game_hfov = math.degrees(2.0 * math.atan(math.tan(vfov_rad / 2.0) * game_ar))

    # Matching visual horizontal speed on stretched screen vs vertical
    matched_m_yaw = 0.022 / stretch_factor
    pixel_ratio = (game_width * game_height) / (native_width * native_height)

    def _ar_label(w: int, h: int) -> str:
        g = math.gcd(w, h)
        rw, rh = w // g, h // g
        if rw == 8 and rh == 5:
            return "16:10"
        return f"{rw}:{rh}"

    return {
        "native_label": f"{native_width}×{native_height} ({_ar_label(native_width, native_height)})",
        "game_label": f"{game_width}×{game_height} ({_ar_label(game_width, game_height)})",
        "native_ar": round(native_ar, 4),
        "game_ar": round(game_ar, 4),
        "stretch_factor": round(stretch_factor, 3),
        "stretch_percent": round((stretch_factor - 1.0) * 100.0, 1),
        "native_hfov": round(native_hfov, 2),
        "game_hfov": round(game_hfov, 2),
        "fov_diff": round(game_hfov - native_hfov, 2),
        "standard_m_yaw": 0.022,
        "matched_m_yaw": round(matched_m_yaw, 5),
        "gpu_pixel_load_pct": round(pixel_ratio * 100.0, 1),
        "recommendation": (
            "Большинство про-игроков оставляют m_yaw 0.022, чтобы сохранить физический cm/360° "
            "и мышечную память при переходе между играми. Менять m_yaw имеет смысл только если "
            "ощущение горизонтальной скорости кажется слишком резким."
            if stretch_factor > 1.02
            else "Растяжения нет — соотношения сторон совпадают (1:1)."
        ),
    }


def build_cs2_autoexec(options: dict[str, Any]) -> str:
    """Generate a clean, well-commented CS2 autoexec.cfg from UI options."""
    sens = float(options.get("sensitivity", 1.25))
    zoom_ratio = float(options.get("zoom_sensitivity_ratio", 1.0))
    m_yaw = float(options.get("m_yaw", 0.022))
    fps_max = int(options.get("fps_max", 0))
    viewmodel = str(options.get("viewmodel_preset", "classic"))
    radar_scale = float(options.get("radar_scale", 0.4))

    lines: list[str] = [
        "// ==========================================",
        "//  GameEdit — Counter-Strike 2 autoexec.cfg",
        "//  Путь: ...\\Counter-Strike Global Offensive\\game\\csgo\\cfg\\autoexec.cfg",
        "//  Параметр запуска Steam: +exec autoexec.cfg",
        "// ==========================================",
        "",
        "// --- Мышь и чувствительность ---",
        f"sensitivity {sens:.3f}",
        f"zoom_sensitivity_ratio {zoom_ratio:.4f}",
        f"m_yaw {m_yaw:.5f}".rstrip("0").rstrip(".") if abs(m_yaw - 0.022) > 1e-6 else "m_yaw 0.022",
        "",
        "// --- Производительность и сеть ---",
        f"fps_max {fps_max}",
        "rate 786432",
    ]

    if options.get("telemetry_hud", True):
        lines.extend(
            [
                "cl_hud_telemetry_frametime_show 2",
                "cl_hud_telemetry_ping_show 2",
                "cl_hud_telemetry_net_misdelivery_show 2",
            ]
        )

    lines.extend(["", "// --- Интерфейс и радар ---"])
    lines.append(f"cl_radar_scale {radar_scale:.2f}")
    lines.append("cl_radar_always_centered 0")
    lines.append("cl_radar_rotate 1")

    vm_map = {
        "classic": ("viewmodel_presetpos 3", "viewmodel_fov 68", "viewmodel_offset_x 2.5", "viewmodel_offset_y 0", "viewmodel_offset_z -1.5"),
        "desktop": ("viewmodel_presetpos 1", "viewmodel_fov 60", "viewmodel_offset_x 1", "viewmodel_offset_y 1", "viewmodel_offset_z -1"),
        "pro_compact": ("viewmodel_fov 68", "viewmodel_offset_x 2.5", "viewmodel_offset_y 2", "viewmodel_offset_z -2"),
    }
    lines.extend(["", f"// --- Viewmodel ({viewmodel}) ---"])
    lines.extend(vm_map.get(viewmodel, vm_map["classic"]))

    lines.extend(["", "// --- Удобные бинды ---"])
    if options.get("mwheel_jump", True):
        lines.append('bind "mwheeldown" "+jump"')
        lines.append('bind "mwheelup" "+jump"')
    if options.get("switch_hands", True):
        lines.append('bind "h" "switchhands"')
    if options.get("mute_clutch", False):
        lines.append('bind "v" "toggle voice_modenable 0 1"')
    if options.get("disable_auto_switch", True):
        lines.append("cl_silencer_mode 0")

    crosshair_cmds = str(options.get("crosshair_commands", "")).strip()
    if crosshair_cmds:
        lines.extend(["", "// --- Прицел (из Crosshair Lab) ---", crosshair_cmds])

    lines.extend(
        [
            "",
            "host_writeconfig",
            'echo "[GameEdit] autoexec.cfg успешно загружен!"',
            "",
        ]
    )
    return "\n".join(lines)


# Standard 7-iteration Perfect Sensitivity Approximation (PSA) Method multipliers
PSA_MULTIPLIERS: tuple[tuple[float, float], ...] = (
    (0.50, 1.50),
    (0.60, 1.40),
    (0.70, 1.30),
    (0.80, 1.20),
    (0.85, 1.15),
    (0.90, 1.10),
    (0.95, 1.05),
)


def calculate_psa_step(
    *,
    base_sensitivity: float,
    iteration: int = 1,
    choice: str | None = None,
    decimals: int = 4,
) -> dict[str, Any]:
    """Compute current PSA low/high pair and advance base sensitivity when a choice is given."""
    base = float(base_sensitivity)
    if base <= 0 or base > 10000:
        raise ValueError("Базовая чувствительность должна быть больше 0.")
    step = int(iteration)
    if step < 1 or step > len(PSA_MULTIPLIERS):
        raise ValueError(f"Номер итерации PSA должен быть от 1 до {len(PSA_MULTIPLIERS)}.")

    low_mult, high_mult = PSA_MULTIPLIERS[step - 1]
    low_val = round(base * low_mult, decimals)
    high_val = round(base * high_mult, decimals)

    if choice is None:
        return {
            "iteration": step,
            "total_iterations": len(PSA_MULTIPLIERS),
            "base": round(base, decimals),
            "low": low_val,
            "high": high_val,
            "low_mult": low_mult,
            "high_mult": high_mult,
            "done": False,
            "final_sensitivity": None,
        }

    pick = str(choice).strip().lower()
    if pick not in ("low", "high"):
        raise ValueError("Выбор PSA должен быть 'low' или 'high'.")

    chosen_val = low_val if pick == "low" else high_val
    next_base = round((base + chosen_val) / 2.0, decimals)
    is_done = step >= len(PSA_MULTIPLIERS)

    if is_done:
        return {
            "iteration": step,
            "total_iterations": len(PSA_MULTIPLIERS),
            "base": next_base,
            "chosen": pick,
            "chosen_value": chosen_val,
            "low": low_val,
            "high": high_val,
            "done": True,
            "final_sensitivity": next_base,
        }

    next_step = step + 1
    next_low_m, next_high_m = PSA_MULTIPLIERS[next_step - 1]
    return {
        "iteration": next_step,
        "total_iterations": len(PSA_MULTIPLIERS),
        "base": next_base,
        "chosen": pick,
        "chosen_value": chosen_val,
        "low": round(next_base * next_low_m, decimals),
        "high": round(next_base * next_high_m, decimals),
        "low_mult": next_low_m,
        "high_mult": next_high_m,
        "done": False,
        "final_sensitivity": None,
    }
