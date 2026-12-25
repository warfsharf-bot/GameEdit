"""Games Hub module: game banners, themed game pages, binds, game optimization, and per-game pro profiles."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core.config_builder import ConfigBuilderService, build_game_config, get_builder_schema
from app.core.game_audit import get_game_profit_profile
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
        builder_backup_root: Path | None = None,
    ) -> None:
        self._registry = registry
        self._pro_settings = pro_settings
        self._data_path = data_path or CONFIG.game_hubs_file
        self._optimizer = optimizer or GameAutoOptimizer()
        self._config_builder = ConfigBuilderService(
            optimizer=self._optimizer,
            backup_root=builder_backup_root,
        )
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
                    "profit": get_game_profit_profile(game.id),
                }
            )
        self._hubs = enriched

    def list_hubs(self) -> list[dict[str, Any]]:
        return list(self._hubs)

    def _hub_default_config_path(self, game_id: str) -> str:
        for hub in self._hubs:
            if hub.get("id") == game_id:
                return str(hub.get("config_path") or "")
        return ""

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
        for custom_raw in self._optimizer.list_custom_config_dirs().values():
            try:
                roots.append(Path(os.path.expandvars(custom_raw)).resolve())
            except OSError:
                continue
        return roots

    def open_config_folder(self, raw_path: str, *, game_id: str | None = None) -> dict[str, Any]:
        cleaned = raw_path.strip()
        if not cleaned and game_id:
            dir_info = self._optimizer.resolve_config_dir(
                game_id,
                fallback_template=self._hub_default_config_path(game_id),
            )
            cleaned = str(dir_info.get("config_dir") or "").strip()
        if not cleaned:
            raise ValueError("Не указан путь к папке конфигурации.")
        expanded = Path(os.path.expandvars(cleaned))
        if expanded.is_symlink():
            raise PermissionError("Открытие символических ссылок запрещено.")
        resolved = expanded.resolve()

        allowed_roots = self._allowed_config_roots()
        is_allowed = any(resolved == root or resolved.is_relative_to(root) for root in allowed_roots)
        if not is_allowed:
            # Also allow folders containing auto-discovered configs/dirs on alternate SteamLibrary drives or Known Folders
            for hub in self._hubs:
                try:
                    for auto_dir in self._optimizer._discover_auto_config_dirs(hub["id"]):
                        parent = auto_dir.resolve()
                        if resolved == parent or resolved.is_relative_to(parent):
                            is_allowed = True
                            break
                    if not is_allowed:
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
            f"Папка конфига не найдена на этом ПК ({resolved}). Нажмите «Выбрать» чтобы указать папку вручную, или запустите игру один раз."
        )

    def get_opt_status(self, game_id: str) -> dict[str, Any]:
        return self._optimizer.get_status(
            game_id,
            fallback_config_path=self._hub_default_config_path(game_id),
        )

    def set_config_folder(self, game_id: str, raw_dir: str) -> dict[str, Any]:
        self._optimizer.set_custom_config_dir(game_id, raw_dir)
        return self.get_opt_status(game_id)

    def reset_config_folder(self, game_id: str) -> dict[str, Any]:
        self._optimizer.clear_custom_config_dir(game_id)
        return self.get_opt_status(game_id)

    def auto_optimize(
        self,
        game_id: str,
        profile: str = "esports",
        custom_file: str | None = None,
    ) -> dict[str, Any]:
        res = self._optimizer.apply(game_id, profile=profile, custom_file=custom_file)
        res["status"] = self.get_opt_status(game_id)
        return res

    def restore_optimization(self, game_id: str) -> dict[str, Any]:
        res = self._optimizer.restore(game_id)
        res["status"] = self.get_opt_status(game_id)
        return res

    # --- Per-Game Interactive Config Builder ---

    def get_config_builder_schema(self, game_id: str) -> dict[str, Any]:
        schema = get_builder_schema(game_id)
        status = self._config_builder.get_install_status(
            game_id,
            fallback_config_path=self._hub_default_config_path(game_id),
        )
        return {**schema, "install_status": status}

    def build_game_config(self, game_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return build_game_config(game_id, payload)

    def install_game_config(
        self,
        game_id: str,
        payload: dict[str, Any] | None = None,
        *,
        file_id: str | None = None,
        custom_dir: str | None = None,
    ) -> dict[str, Any]:
        res = self._config_builder.install(
            game_id,
            payload,
            file_id=file_id,
            custom_dir=custom_dir,
        )
        res["status"] = self._config_builder.get_install_status(
            game_id,
            fallback_config_path=self._hub_default_config_path(game_id),
        )
        return res

    def restore_game_config(self, game_id: str) -> dict[str, Any]:
        res = self._config_builder.restore(game_id)
        res["status"] = self._config_builder.get_install_status(
            game_id,
            fallback_config_path=self._hub_default_config_path(game_id),
        )
        return res
