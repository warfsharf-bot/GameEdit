"""Domain models for games, sensitivity conversion, presets, and modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

FormulaType = Literal["linear", "fov_linear", "pubg_exp", "minecraft_cubic"]


@dataclass(frozen=True)
class GameDefinition:
    id: str
    name: str
    short_name: str
    category: str
    engine: str
    formula: FormulaType
    yaw: float
    min_sens: float
    max_sens: float
    default_sens: float
    decimals: int = 3
    unit: str = ""
    default_fov: float = 90.0
    fov_min: float = 60.0
    fov_max: float = 120.0
    fov_dependent: bool = False
    reference_fov: float = 90.0
    ads_supported: bool = True
    color: str = "#6366f1"
    popular: bool = False
    notes: str = ""
    aliases: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["aliases"] = list(self.aliases)
        return data


@dataclass(frozen=True)
class ConversionRequest:
    source_game_id: str
    target_game_id: str
    sensitivity: float
    source_dpi: int = 800
    target_dpi: int = 800
    source_fov: float | None = None
    target_fov: float | None = None


@dataclass(frozen=True)
class ConversionResult:
    source_game_id: str
    source_game_name: str
    target_game_id: str
    target_game_name: str
    source_sensitivity: float
    target_sensitivity: float
    target_sensitivity_formatted: str
    target_unit: str
    source_dpi: int
    target_dpi: int
    source_fov: float
    target_fov: float
    source_edpi: float
    target_edpi: float
    cm_per_360: float
    in_per_360: float
    counts_per_360: float
    deg_per_count_source: float
    deg_per_count_target: float
    feel_label: str
    feel_tier: str
    out_of_range: bool
    range_warning: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SavedPreset:
    id: str
    name: str
    game_id: str
    game_name: str
    sensitivity: float
    dpi: int
    fov: float
    cm_per_360: float
    notes: str = ""
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
