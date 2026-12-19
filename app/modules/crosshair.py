"""Dedicated Crosshair Lab, Saved Collection & Curated Catalog feature module."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core.security import validate_json_import_size
from app.modules.base import ModuleDescriptor
from app.storage.store import LocalStore


class CrosshairModule:
    descriptor = ModuleDescriptor(
        id="crosshair",
        title="Прицелы и оверлей",
        short_title="Прицелы",
        description="Редактор прицелов с живым превью, личная коллекция, каталог про-прицелов и нативный экранный оверлей.",
        icon="target",
        status="active",
        badge="",
        order=3,
        position="main",
        capabilities=(
            "Интерактивный редактор прицелов с экспортом в CS2 и VALORANT",
            "Сохранение личной коллекции прицелов в аккаунт с экспортом/импортом",
            "Каталог 18 готовых прицелов про-игроков и тактических оверлеев",
            "Экранный оверлей прицела поверх окон на выбранный монитор",
        ),
    )

    def __init__(self, store: LocalStore, catalog_path: Path | None = None) -> None:
        self._store = store
        self._catalog_path = catalog_path or CONFIG.crosshair_catalog_file
        self._catalog: list[dict[str, Any]] = self._load_catalog()

    def _load_catalog(self) -> list[dict[str, Any]]:
        if not self._catalog_path.exists():
            return []
        raw = json.loads(self._catalog_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []

    def list_catalog(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._catalog]

    def list_saved(self) -> list[dict[str, Any]]:
        return self._store.list_saved_crosshairs()

    def save_crosshair(self, payload: dict[str, Any]) -> dict[str, Any]:
        settings = payload.get("settings")
        if not isinstance(settings, dict):
            settings = {
                k: payload[k]
                for k in (
                    "length",
                    "thickness",
                    "gap",
                    "outline",
                    "outlineThickness",
                    "outlineColor",
                    "dot",
                    "dotSize",
                    "tStyle",
                    "rotation",
                    "ring",
                    "ringRadius",
                    "ringThickness",
                    "alpha",
                    "colorIdx",
                    "customColor",
                )
                if k in payload
            }
        return self._store.save_crosshair(
            name=str(payload.get("name", "")),
            settings=settings,
            game=str(payload.get("game", "CS2 / VALORANT")),
            tag=str(payload.get("tag", "Свой")),
            notes=str(payload.get("notes", "")),
            crosshair_id=str(payload["id"]) if payload.get("id") else None,
        )

    def delete_crosshair(self, crosshair_id: str) -> bool:
        return self._store.delete_saved_crosshair(crosshair_id)

    def export_saved_json(self) -> str:
        payload = {
            "app": CONFIG.app_name,
            "version": CONFIG.version,
            "type": "crosshairs",
            "crosshairs": self.list_saved(),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def import_saved_json(self, raw_json: str, *, max_total: int | None = None) -> dict[str, Any]:
        validate_json_import_size(raw_json)
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Некорректный JSON файл: {exc}") from exc

        items = data.get("crosshairs") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError("Файл должен содержать список прицелов (crosshairs).")
        added = self._store.import_saved_crosshairs(items, max_total=max_total)
        return {"added": added, "crosshairs": self.list_saved()}
