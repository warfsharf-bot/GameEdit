"""Pro Players Settings Directory module backed by pro_players.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core.sensitivity import calculate_cm_per_360
from app.data.registry import GameRegistry
from app.modules.base import ModuleDescriptor


class ProSettingsModule:
    descriptor = ModuleDescriptor(
        id="pro_settings",
        title="Настройки про-игроков",
        short_title="Про-игроки",
        description="Каталог настроек 30+ киберспортсменов со сравнением с вашим cm/360° и переносом в конвертер.",
        icon="trophy",
        status="active",
        badge="",
        order=5,
        capabilities=(
            "База про-игроков CS2, VALORANT, Apex Legends, Overwatch 2, Fortnite, R6S, PUBG, Warzone",
            "Автоматическое сравнение с вашей текущей сенсой в % и см",
            "Перенос настроек любого игрока в конвертер в один клик",
        ),
    )

    def __init__(self, registry: GameRegistry, data_path: Path | None = None) -> None:
        self._registry = registry
        self._data_path = data_path or CONFIG.pro_players_file
        self._entries: list[dict[str, Any]] = []
        self.reload()

    def reload(self) -> None:
        raw = json.loads(self._data_path.read_text(encoding="utf-8"))
        enriched: list[dict[str, Any]] = []
        for item in raw:
            game = self._registry.get(item["game_id"])
            dpi = int(item["dpi"])
            sens = float(item["sensitivity"])
            cm_360 = calculate_cm_per_360(game, sens, dpi)
            enriched.append(
                {
                    "player": item["player"],
                    "team": item["team"],
                    "game_id": game.id,
                    "game_name": game.name,
                    "game_short": game.short_name,
                    "game_color": game.color,
                    "role": item.get("role", ""),
                    "dpi": dpi,
                    "sensitivity": sens,
                    "unit": game.unit,
                    "edpi": round(dpi * sens, 1),
                    "cm_per_360": cm_360,
                    "mouse": item.get("mouse", ""),
                    "resolution": item.get("resolution", ""),
                }
            )
        self._entries = enriched

    def list_players(self) -> list[dict[str, Any]]:
        return list(self._entries)
