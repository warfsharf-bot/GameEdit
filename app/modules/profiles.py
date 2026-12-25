"""Personal Profiles & Presets module with full CRUD and JSON export/import."""

from __future__ import annotations

import json
from typing import Any

from app.core.security import validate_json_import_size
from app.core.sensitivity import calculate_cm_per_360
from app.data.registry import GameRegistry
from app.modules.base import ModuleDescriptor
from app.storage.store import LocalStore


class ProfilesModule:
    descriptor = ModuleDescriptor(
        id="profiles",
        title="Профили и пресеты",
        short_title="Профили",
        description="Управление личными профилями мыши, коврика и чувствительности с экспортом и импортом.",
        icon="bookmark",
        status="active",
        badge="",
        order=90,
        capabilities=(
            "Создание и хранение профилей (игра, сенса, DPI, FOV, мышь, коврик)",
            "Загрузка любого профиля в конвертер в один клик",
            "Экспорт и импорт всех пресетов в JSON",
        ),
    )

    def __init__(self, registry: GameRegistry, store: LocalStore) -> None:
        self._registry = registry
        self._store = store

    def list_presets(self) -> list[dict[str, Any]]:
        return self._store.list_presets()

    def save_preset(
        self,
        *,
        name: str,
        game_id: str,
        sensitivity: float,
        dpi: int,
        fov: float | None = None,
        mouse: str = "",
        mousepad: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        game = self._registry.get(game_id)
        effective_fov = float(fov) if fov is not None else game.default_fov
        cm_360 = calculate_cm_per_360(game, float(sensitivity), int(dpi), effective_fov)
        return self._store.add_preset(
            name=name,
            game_id=game.id,
            game_name=game.name,
            sensitivity=float(sensitivity),
            dpi=int(dpi),
            fov=effective_fov,
            cm_per_360=cm_360,
            mouse=mouse,
            mousepad=mousepad,
            notes=notes,
        )

    def delete_preset(self, preset_id: str) -> bool:
        return self._store.delete_preset(preset_id)

    def export_presets_json(self) -> str:
        payload = {
            "app": "GameEdit",
            "format_version": 1,
            "presets": self._store.list_presets(),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def import_presets_json(self, raw_json: str, *, max_total: int | None = None) -> dict[str, Any]:
        validate_json_import_size(raw_json)
        parsed = json.loads(raw_json)
        items = parsed.get("presets", []) if isinstance(parsed, dict) else parsed
        if not isinstance(items, list):
            raise ValueError("Некорректный формат JSON для импорта пресетов.")
        added = self._store.import_presets(items, max_total=max_total)
        return {"added": added, "presets": self._store.list_presets()}
