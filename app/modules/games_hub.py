"""Games Hub module: game banners, themed game pages, binds, game optimization, and per-game pro profiles."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core.game_optimizer import GameAutoOptimizer
from app.core.security import resolve_system_binary
from app.data.registry import GameRegistry
from app.modules.base import ModuleDescriptor
from app.modules.pro_settings import ProSettingsModule


class GamesHubModule:
    descriptor = ModuleDescriptor(
        id="games",
        title="Игры",
        short_title="Игры",
        description="Выберите игру: полезные бинды, оптимальные настройки графики и профили киберспортсменов по каждой игре отдельно.",
        icon="gamepad",
        status="active",
        badge="",
        order=2,
        capabilities=(
            "Витрина игр баннерами с индивидуальным фоном внутри каждой игры",
            "Полезные бинды и консольные команды под конкретную игру",
            "Оптимизация графики, параметры запуска и пути к конфигам",
            "Отдельные профили про-игроков для каждой игры со сравнением cm/360°",
        ),
    )

    def __init__(
        self,
        registry: GameRegistry,
        pro_settings: ProSettingsModule,
        data_path: Path | None = None,
        optimizer: GameAutoOptimizer | None = None,
    ) -> None:
        self._registry = registry
        self._pro_settings = pro_settings
        self._data_path = data_path or CONFIG.game_hubs_file
        self._optimizer = optimizer or GameAutoOptimizer()
        self._hubs: list[dict[str, Any]] = []
        self.reload()

    def reload(self) -> None:
        raw_hubs = json.loads(self._data_path.read_text(encoding="utf-8"))
        pros_by_game: dict[str, list[dict[str, Any]]] = {}
        for pro in self._pro_settings.list_players():
            pros_by_game.setdefault(pro["game_id"], []).append(pro)

        enriched: list[dict[str, Any]] = []
        for hub in raw_hubs:
            game = self._registry.get(hub["id"])
            pros = pros_by_game.get(game.id, [])
            enriched.append(
                {
                    **hub,
                    "name": game.name,
                    "short_name": game.short_name,
                    "category": game.category,
                    "engine": game.engine,
                    "color": hub.get("accent") or game.color,
                    "pro_players": pros,
                    "pro_count": len(pros),
                    "binds_count": len(hub.get("binds", [])),
                    "settings_count": len(hub.get("graphics_settings", [])),
                }
            )
        self._hubs = enriched

    def list_hubs(self) -> list[dict[str, Any]]:
        return list(self._hubs)

    def _allowed_config_roots(self) -> list[Path]:
        roots: list[Path] = []
        for hub in self._hubs:
            for key in ("config_path", "config_paths"):
                val = hub.get(key)
                candidates = [val] if isinstance(val, str) else (val if isinstance(val, list) else [])
                for raw in candidates:
                    if not isinstance(raw, str) or not raw.strip():
                        continue
                    try:
                        p = Path(os.path.expandvars(raw.strip())).resolve()
                        roots.append(p)
                    except OSError:
                        continue
        return roots

    def open_config_folder(self, raw_path: str) -> dict[str, Any]:
        cleaned = raw_path.strip()
        if not cleaned:
            raise ValueError("Не указан путь к папке конфигурации.")
        expanded = Path(os.path.expandvars(cleaned))
        if expanded.is_symlink():
            raise PermissionError("Открытие символических ссылок запрещено.")
        resolved = expanded.resolve()

        allowed_roots = self._allowed_config_roots()
        is_allowed = any(resolved == root or resolved.is_relative_to(root) for root in allowed_roots)
        if not is_allowed:
            # Also allow folders containing auto-discovered configs on alternate SteamLibrary drives
            for hub in self._hubs:
                try:
                    for cfg in self._optimizer.discover_config_files(hub["id"]):
                        parent = cfg.parent.resolve()
                        if resolved == parent or resolved.is_relative_to(parent):
                            is_allowed = True
                            break
                except Exception:
                    continue
                if is_allowed:
                    break
        if not is_allowed:
            raise PermissionError("Открывать можно только каталоги конфигураций поддерживаемых игр.")

        if resolved.exists() and resolved.is_dir():
            if sys.platform == "win32":
                subprocess.Popen([resolve_system_binary("explorer.exe"), str(resolved)])
            else:
                os.startfile(str(resolved))  # type: ignore[attr-defined]
            return {"opened": True, "path": str(resolved)}
        raise FileNotFoundError(
            f"Папка конфига не найдена на этом ПК ({resolved}). Убедитесь, что игра установлена и запускалась хотя бы раз."
        )

    def get_opt_status(self, game_id: str) -> dict[str, Any]:
        return self._optimizer.get_status(game_id)

    def auto_optimize(
        self,
        game_id: str,
        profile: str = "esports",
        custom_file: str | None = None,
    ) -> dict[str, Any]:
        return self._optimizer.apply(game_id, profile=profile, custom_file=custom_file)

    def restore_optimization(self, game_id: str) -> dict[str, Any]:
        return self._optimizer.restore(game_id)
