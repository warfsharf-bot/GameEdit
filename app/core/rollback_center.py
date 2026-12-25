"""Unified Rollback Center: lists and restores all Windows tweaks and game config backups in one place."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config_builder import ConfigBuilderService
from app.core.config_sens import ConfigSensitivityService
from app.core.game_optimizer import GameAutoOptimizer
from app.core.tweaks_engine import WindowsTweaksEngine
from app.data.registry import GameRegistry


class RollbackCenterService:
    """Aggregates every reversible change made by GameEdit with 1-click individual or full rollback."""

    def __init__(
        self,
        *,
        tweaks_engine: WindowsTweaksEngine,
        game_optimizer: GameAutoOptimizer,
        config_builder: ConfigBuilderService,
        config_sens: ConfigSensitivityService,
        registry: GameRegistry,
    ) -> None:
        self._tweaks = tweaks_engine
        self._optimizer = game_optimizer
        self._builder = config_builder
        self._sens = config_sens
        self._registry = registry

    def _game_label(self, game_id: str) -> str:
        g = self._registry.get(game_id)
        return g.name if g else game_id.upper()

    @staticmethod
    def _scan_manifest_root(root: Path) -> list[tuple[str, dict[str, Any]]]:
        items: list[tuple[str, dict[str, Any]]] = []
        if not root.is_dir():
            return items
        try:
            for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir() or child.is_symlink():
                    continue
                mf = child / "manifest.json"
                if not mf.is_file() or mf.is_symlink():
                    continue
                try:
                    data = json.loads(mf.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict):
                    items.append((child.name, data))
        except OSError:
            pass
        return items

    def get_overview(self) -> dict[str, Any]:
        """Return all active Windows tweaks and all saved game config backups."""
        all_tweaks = self._tweaks.list_tweaks()
        active_tweaks = [
            {
                "id": t["id"],
                "kind": "tweak",
                "title": t["title"],
                "category": t.get("category_label") or t.get("category") or "Windows",
                "description": t.get("description", ""),
                "requires_admin": bool(t.get("requires_admin")),
                "locked": bool(t.get("locked")),
            }
            for t in all_tweaks
            if t.get("enabled")
        ]

        game_opt_backups: list[dict[str, Any]] = []
        for gid, mf in self._scan_manifest_root(self._optimizer._backup_root):
            files = mf.get("files") if isinstance(mf.get("files"), list) else []
            game_opt_backups.append(
                {
                    "id": gid,
                    "kind": "game_opt",
                    "game_id": gid,
                    "game_name": self._game_label(gid),
                    "profile": str(mf.get("profile") or "esports"),
                    "created_at": str(mf.get("created_at") or ""),
                    "files_count": len(files),
                    "files": [str(f.get("original_path") or "") for f in files if isinstance(f, dict)],
                }
            )

        config_builder_backups: list[dict[str, Any]] = []
        for gid, mf in self._scan_manifest_root(self._builder._backup_root):
            files = mf.get("files") if isinstance(mf.get("files"), list) else []
            config_builder_backups.append(
                {
                    "id": gid,
                    "kind": "config_builder",
                    "game_id": gid,
                    "game_name": self._game_label(gid),
                    "created_at": str(mf.get("created_at") or ""),
                    "files_count": len(files),
                    "files": [str(f.get("original_path") or "") for f in files if isinstance(f, dict)],
                }
            )

        sens_backups: list[dict[str, Any]] = []
        for gid, mf in self._scan_manifest_root(self._sens._backup_root):
            sens_backups.append(
                {
                    "id": gid,
                    "kind": "sens",
                    "game_id": gid,
                    "game_name": self._game_label(gid),
                    "created_at": str(mf.get("created_at") or ""),
                    "original_path": str(mf.get("original_path") or ""),
                }
            )

        total_game_backups = len(game_opt_backups) + len(config_builder_backups) + len(sens_backups)
        return {
            "is_admin": self._tweaks.is_admin,
            "total_active_tweaks": len(active_tweaks),
            "total_game_backups": total_game_backups,
            "total_changes": len(active_tweaks) + total_game_backups,
            "active_tweaks": active_tweaks,
            "game_opt_backups": game_opt_backups,
            "config_builder_backups": config_builder_backups,
            "sens_backups": sens_backups,
        }

    def rollback_item(self, kind: str, target_id: str) -> dict[str, Any]:
        """Revert one specific change (tweak, game_opt, config_builder, or sens)."""
        clean_kind = str(kind or "").strip().lower()
        clean_id = str(target_id or "").strip()
        if not clean_id:
            raise ValueError("Не указан идентификатор объекта для отката.")

        if clean_kind == "tweak":
            self._tweaks.set_tweak(clean_id, False)
            msg = f"Твик «{clean_id}» возвращён к значению Windows по умолчанию."
        elif clean_kind == "game_opt":
            self._optimizer.restore(clean_id)
            msg = f"Оптимизация конфига «{self._game_label(clean_id)}» откачена из бэкапа."
        elif clean_kind == "config_builder":
            self._builder.restore(clean_id)
            msg = f"Конфиг конструктора «{self._game_label(clean_id)}» восстановлен из бэкапа."
        elif clean_kind == "sens":
            self._sens.restore_sensitivity(clean_id)
            msg = f"Файл чувствительности «{self._game_label(clean_id)}» восстановлен из бэкапа."
        else:
            raise ValueError(f"Неизвестный тип отката: '{clean_kind}'.")

        return {
            "reverted": True,
            "kind": clean_kind,
            "id": clean_id,
            "message": msg,
            "overview": self.get_overview(),
        }

    def rollback_all(self) -> dict[str, Any]:
        """Restore all game backups and revert all accessible Windows tweaks."""
        overview_before = self.get_overview()
        restored_games = 0
        errors: list[str] = []

        for item in overview_before["game_opt_backups"]:
            try:
                self._optimizer.restore(item["game_id"])
                restored_games += 1
            except Exception as exc:
                errors.append(f"Оптимизация {item['game_name']}: {exc}")

        for item in overview_before["config_builder_backups"]:
            try:
                self._builder.restore(item["game_id"])
                restored_games += 1
            except Exception as exc:
                errors.append(f"Конструктор {item['game_name']}: {exc}")

        for item in overview_before["sens_backups"]:
            try:
                self._sens.restore_sensitivity(item["game_id"])
                restored_games += 1
            except Exception as exc:
                errors.append(f"Сенса {item['game_name']}: {exc}")

        tweaks_res = self._tweaks.revert_all()
        reverted_tweaks = int(tweaks_res.get("reverted_count") or 0)
        skipped_admin = int(tweaks_res.get("skipped_admin_count") or 0)
        errors.extend(tweaks_res.get("errors") or [])

        parts: list[str] = []
        if restored_games:
            parts.append(f"бэкапов игр: {restored_games}")
        if reverted_tweaks:
            parts.append(f"твиков Windows: {reverted_tweaks}")
        if skipped_admin:
            parts.append(f"пропущено без прав админа: {skipped_admin}")
        msg = (
            "Полный откат выполнен (" + ", ".join(parts) + ")."
            if parts
            else "Активных изменений для отката не найдено."
        )

        return {
            "restored_games": restored_games,
            "reverted_tweaks": reverted_tweaks,
            "skipped_admin_count": skipped_admin,
            "errors": errors,
            "message": msg,
            "overview": self.get_overview(),
        }
