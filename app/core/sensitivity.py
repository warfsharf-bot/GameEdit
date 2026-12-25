"""Pure mathematical engine for cross-game mouse sensitivity conversion.

Supports linear yaw scaling, FOV-dependent linear scaling (Rust),
exponential scaling (PUBG), and cubic scaling (Minecraft Java).
Designed for future extension with ADS / Focal-Length / Monitor-Distance math.
"""

from __future__ import annotations

import math
from typing import Any

from app.core.models import ConversionRequest, ConversionResult, GameDefinition

CM_PER_INCH = 2.54
DEGREES_FULL_TURN = 360.0


class SensitivityError(ValueError):
    """Raised when conversion parameters are mathematically invalid."""


def degrees_per_count(game: GameDefinition, sensitivity: float, fov: float | None = None) -> float:
    """Calculate horizontal rotation in degrees produced by a single mouse count."""
    effective_fov = fov if fov is not None else game.default_fov
    if effective_fov <= 0:
        raise SensitivityError("FOV должен быть больше 0.")

    if game.formula == "linear":
        if sensitivity <= 0:
            raise SensitivityError("Чувствительность должна быть больше 0.")
        return sensitivity * game.yaw

    if game.formula == "fov_linear":
        if sensitivity <= 0:
            raise SensitivityError("Чувствительность должна быть больше 0.")
        return sensitivity * game.yaw * (effective_fov / game.reference_fov)

    if game.formula == "pubg_exp":
        if sensitivity < 0:
            raise SensitivityError("Чувствительность в PUBG не может быть отрицательной.")
        return (effective_fov / 18000.0) * (10.0 ** (sensitivity / 50.0))

    if game.formula == "minecraft_cubic":
        inner = 0.6 * sensitivity + 0.2
        if inner <= 0:
            raise SensitivityError("Значение чувствительности для Minecraft слишком мало.")
        return 1.2 * (inner ** 3)

    raise SensitivityError(f"Неизвестная формула игры: {game.formula}")


def sensitivity_from_degrees_per_count(
    game: GameDefinition, deg_per_count: float, fov: float | None = None
) -> float:
    """Invert the game's sensitivity formula from target degrees per count."""
    if deg_per_count <= 0:
        raise SensitivityError("Целевой угол поворота должен быть больше 0.")

    effective_fov = fov if fov is not None else game.default_fov
    if effective_fov <= 0:
        raise SensitivityError("FOV должен быть больше 0.")

    if game.formula == "linear":
        return deg_per_count / game.yaw

    if game.formula == "fov_linear":
        return deg_per_count / (game.yaw * (effective_fov / game.reference_fov))

    if game.formula == "pubg_exp":
        ratio = deg_per_count / (effective_fov / 18000.0)
        if ratio <= 0:
            raise SensitivityError("Невозможно вычислить чувствительность для PUBG.")
        return 50.0 * math.log10(ratio)

    if game.formula == "minecraft_cubic":
        cube_root = (deg_per_count / 1.2) ** (1.0 / 3.0)
        return (cube_root - 0.2) / 0.6

    raise SensitivityError(f"Неизвестная формула игры: {game.formula}")


def classify_cm_per_360(cm_360: float) -> tuple[str, str]:
    """Return human-readable feel label and tier key based on cm/360."""
    if cm_360 >= 60.0:
        return ("Очень низкая · максимальный контроль", "very-low")
    if cm_360 >= 40.0:
        return ("Низкая · тактический стандарт", "low")
    if cm_360 >= 25.0:
        return ("Средняя · универсальный баланс", "medium")
    if cm_360 >= 15.0:
        return ("Высокая · быстрые развороты", "high")
    return ("Очень высокая · игра кистью", "very-high")


def _build_game_extras(game: GameDefinition, sensitivity: float) -> dict[str, Any]:
    """Return game-specific supplementary values (e.g. config values, slider %)."""
    extras: dict[str, Any] = {}
    if game.formula == "pubg_exp":
        converted = 0.02 * (10.0 ** ((sensitivity - 50.0) / 50.0))
        extras["pubg_ini_value"] = round(converted, 6)
        extras["hint"] = f"GameUserSettings.ini → LastConvertedMouseSensitivity={converted:.6f}"
    elif game.formula == "minecraft_cubic":
        menu_pct = sensitivity * 200.0
        extras["minecraft_menu_percent"] = round(menu_pct, 1)
        extras["hint"] = f"В меню Minecraft ≈ {menu_pct:.1f}% (в options.txt: mouseSensitivity:{sensitivity:.4f})"
    elif game.id == "cs2":
        extras["console_cmd"] = f"sensitivity {sensitivity:.{game.decimals}f}"
        extras["hint"] = f"Консоль CS2: sensitivity {sensitivity:.{game.decimals}f}"
    elif game.id == "r6s":
        extras["hint"] = "При стандартном MouseSensitivityMultiplierUnit = 0.02"
    elif game.id == "dbd":
        rounded = max(0, min(100, int(round(sensitivity))))
        extras["hint"] = f"GameUserSettings.ini → KillerMouseSensitivity={rounded} / SurvivorMouseSensitivity={rounded}"
    return extras


def convert_sensitivity(
    source_game: GameDefinition,
    target_game: GameDefinition,
    request: ConversionRequest,
) -> ConversionResult:
    """Convert sensitivity between two games preserving physical cm/360°."""
    if request.source_dpi <= 0 or request.target_dpi <= 0:
        raise SensitivityError("DPI должен быть положительным целым числом.")

    source_fov = request.source_fov if request.source_fov is not None else source_game.default_fov
    target_fov = request.target_fov if request.target_fov is not None else target_game.default_fov

    deg_src = degrees_per_count(source_game, request.sensitivity, source_fov)
    counts_360_src = DEGREES_FULL_TURN / deg_src
    in_360 = counts_360_src / request.source_dpi
    cm_360 = in_360 * CM_PER_INCH

    # Preserve physical cm/360 when target DPI differs from source DPI:
    # deg_src * source_dpi == deg_tgt * target_dpi
    deg_tgt = deg_src * (request.source_dpi / request.target_dpi)
    counts_360_tgt = DEGREES_FULL_TURN / deg_tgt
    target_sens = sensitivity_from_degrees_per_count(target_game, deg_tgt, target_fov)

    out_of_range = target_sens < target_game.min_sens or target_sens > target_game.max_sens
    range_warning: str | None = None
    if target_sens < target_game.min_sens:
        range_warning = (
            f"Ниже минимального значения игры ({target_game.min_sens}{target_game.unit}). "
            "Попробуйте уменьшить DPI для этой игры."
        )
    elif target_sens > target_game.max_sens:
        range_warning = (
            f"Выше максимального значения игры ({target_game.max_sens}{target_game.unit}). "
            "Попробуйте увеличить DPI для этой игры."
        )

    formatted = f"{target_sens:.{target_game.decimals}f}"
    feel_label, feel_tier = classify_cm_per_360(cm_360)

    return ConversionResult(
        source_game_id=source_game.id,
        source_game_name=source_game.name,
        target_game_id=target_game.id,
        target_game_name=target_game.name,
        source_sensitivity=request.sensitivity,
        target_sensitivity=round(target_sens, 6),
        target_sensitivity_formatted=formatted,
        target_unit=target_game.unit,
        source_dpi=request.source_dpi,
        target_dpi=request.target_dpi,
        source_fov=source_fov,
        target_fov=target_fov,
        source_edpi=round(request.source_dpi * request.sensitivity, 2),
        target_edpi=round(request.target_dpi * target_sens, 2),
        cm_per_360=round(cm_360, 2),
        in_per_360=round(in_360, 2),
        counts_per_360=round(counts_360_tgt, 1),
        deg_per_count_source=round(deg_src, 6),
        deg_per_count_target=round(deg_tgt, 6),
        feel_label=feel_label,
        feel_tier=feel_tier,
        out_of_range=out_of_range,
        range_warning=range_warning,
        extras=_build_game_extras(target_game, target_sens),
    )


def calculate_cm_per_360(
    game: GameDefinition, sensitivity: float, dpi: int, fov: float | None = None
) -> float:
    """Helper to compute cm/360 for a single game configuration (used by profiles/presets)."""
    if dpi <= 0:
        raise SensitivityError("DPI должен быть положительным.")
    deg = degrees_per_count(game, sensitivity, fov)
    return round((DEGREES_FULL_TURN / (deg * dpi)) * CM_PER_INCH, 2)
