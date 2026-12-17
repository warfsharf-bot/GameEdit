"""Game catalog registry backed by games.json."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import CONFIG
from app.core.models import GameDefinition


class GameRegistry:
    """Loads, indexes, and searches supported game definitions."""

    def __init__(self, data_path: Path | None = None) -> None:
        self._data_path = data_path or CONFIG.data_file
        self._games: list[GameDefinition] = []
        self._by_id: dict[str, GameDefinition] = {}
        self.reload()

    def reload(self) -> None:
        raw_items = json.loads(self._data_path.read_text(encoding="utf-8"))
        games: list[GameDefinition] = []
        for item in raw_items:
            game = GameDefinition(
                id=item["id"],
                name=item["name"],
                short_name=item["short_name"],
                category=item["category"],
                engine=item["engine"],
                formula=item["formula"],
                yaw=float(item["yaw"]),
                min_sens=float(item["min_sens"]),
                max_sens=float(item["max_sens"]),
                default_sens=float(item["default_sens"]),
                decimals=int(item.get("decimals", 3)),
                unit=item.get("unit", ""),
                default_fov=float(item.get("default_fov", 90.0)),
                fov_min=float(item.get("fov_min", 60.0)),
                fov_max=float(item.get("fov_max", 120.0)),
                fov_dependent=bool(item.get("fov_dependent", False)),
                reference_fov=float(item.get("reference_fov", 90.0)),
                ads_supported=bool(item.get("ads_supported", True)),
                color=item.get("color", "#6366f1"),
                popular=bool(item.get("popular", False)),
                notes=item.get("notes", ""),
                aliases=tuple(item.get("aliases", [])),
            )
            games.append(game)
        self._games = games
        self._by_id = {g.id: g for g in games}

    def list_all(self) -> list[GameDefinition]:
        return list(self._games)

    def get(self, game_id: str) -> GameDefinition:
        if game_id not in self._by_id:
            raise KeyError(f"Игра с идентификатором '{game_id}' не найдена.")
        return self._by_id[game_id]

    def search(self, query: str) -> list[GameDefinition]:
        q = query.strip().lower()
        if not q:
            return self.list_all()
        results: list[GameDefinition] = []
        for game in self._games:
            haystack = " ".join(
                [game.name, game.short_name, game.category, game.engine, *game.aliases]
            ).lower()
            if q in haystack:
                results.append(game)
        return results
