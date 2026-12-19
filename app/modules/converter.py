"""Sensitivity Converter feature module (primary active module)."""

from __future__ import annotations

from typing import Any

from app.core.models import ConversionRequest
from app.core.sensitivity import convert_sensitivity
from app.data.registry import GameRegistry
from app.modules.base import ModuleDescriptor
from app.storage.store import LocalStore


class ConverterModule:
    descriptor = ModuleDescriptor(
        id="converter",
        title="Конвертер сенсы",
        short_title="Конвертер",
        description="Точный перенос чувствительности мыши между играми (cm/360°, eDPI, FOV) и калькулятор ADS / прицелов.",
        icon="crosshair",
        status="active",
        order=1,
        capabilities=(
            "Перевод между 20+ играми (линейные, экспоненциальные, кубические и FOV-формулы)",
            "Независимый или синхронный DPI, расчёт eDPI и cm/360°",
            "Мгновенная таблица перевода сразу во все популярные игры",
            "Подготовлено для ADS / Scope и Monitor Distance",
        ),
    )

    def __init__(self, registry: GameRegistry, store: LocalStore) -> None:
        self._registry = registry
        self._store = store

    def convert(
        self,
        *,
        source_game_id: str,
        target_game_id: str,
        sensitivity: float,
        source_dpi: int = 800,
        target_dpi: int | None = None,
        source_fov: float | None = None,
        target_fov: float | None = None,
        record_history: bool = False,
        persist_preferences: bool = True,
    ) -> dict[str, Any]:
        source_game = self._registry.get(source_game_id)
        target_game = self._registry.get(target_game_id)
        resolved_target_dpi = target_dpi if target_dpi is not None else source_dpi

        req = ConversionRequest(
            source_game_id=source_game_id,
            target_game_id=target_game_id,
            sensitivity=float(sensitivity),
            source_dpi=int(source_dpi),
            target_dpi=int(resolved_target_dpi),
            source_fov=float(source_fov) if source_fov is not None else None,
            target_fov=float(target_fov) if target_fov is not None else None,
        )
        result = convert_sensitivity(source_game, target_game, req)
        payload = result.to_dict()

        prefs_updates = {
            "last_source_game": source_game_id,
            "last_target_game": target_game_id,
            "last_sensitivity": float(sensitivity),
            "last_source_dpi": int(source_dpi),
            "last_target_dpi": int(resolved_target_dpi),
            "last_source_fov": float(source_fov) if source_fov is not None else None,
            "last_target_fov": float(target_fov) if target_fov is not None else None,
        }

        if record_history:
            try:
                self._store.push_history(
                    {
                        "source_game_id": result.source_game_id,
                        "source_game_name": result.source_game_name,
                        "target_game_id": result.target_game_id,
                        "target_game_name": result.target_game_name,
                        "source_sensitivity": result.source_sensitivity,
                        "target_sensitivity_formatted": result.target_sensitivity_formatted,
                        "target_unit": result.target_unit,
                        "source_dpi": result.source_dpi,
                        "target_dpi": result.target_dpi,
                        "source_fov": result.source_fov if source_game.fov_dependent else None,
                        "target_fov": result.target_fov if target_game.fov_dependent else None,
                        "cm_per_360": result.cm_per_360,
                    },
                    preferences_updates=prefs_updates if persist_preferences else None,
                )
            except OSError:
                pass
        elif persist_preferences:
            try:
                self._store.update_preferences(prefs_updates)
            except OSError:
                # Never break pure sensitivity calculation if state.json is temporarily unwritable
                pass

        return payload

    def convert_to_all(
        self,
        *,
        source_game_id: str,
        sensitivity: float,
        source_dpi: int = 800,
        target_dpi: int | None = None,
        source_fov: float | None = None,
        popular_only: bool = True,
    ) -> list[dict[str, Any]]:
        """Batch-convert one sensitivity into multiple games at once."""
        source_game = self._registry.get(source_game_id)
        resolved_target_dpi = target_dpi if target_dpi is not None else source_dpi
        rows: list[dict[str, Any]] = []
        for target_game in self._registry.list_all():
            if popular_only and not target_game.popular:
                continue
            if target_game.id == source_game.id:
                continue
            req = ConversionRequest(
                source_game_id=source_game.id,
                target_game_id=target_game.id,
                sensitivity=float(sensitivity),
                source_dpi=int(source_dpi),
                target_dpi=int(resolved_target_dpi),
                source_fov=float(source_fov) if source_fov is not None else None,
            )
            res = convert_sensitivity(source_game, target_game, req)
            rows.append(
                {
                    "game_id": target_game.id,
                    "game_name": target_game.name,
                    "short_name": target_game.short_name,
                    "color": target_game.color,
                    "sensitivity_formatted": res.target_sensitivity_formatted,
                    "unit": target_game.unit,
                    "edpi": res.target_edpi,
                    "out_of_range": res.out_of_range,
                }
            )
        return rows
