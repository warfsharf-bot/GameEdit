"""Windows tweaks feature module (Gaming + Basic System tweaks)."""

from __future__ import annotations

from typing import Any

from app.core.tweaks_engine import WindowsTweaksEngine
from app.modules.base import ModuleDescriptor


class WindowsTweaksModule:
    descriptor = ModuleDescriptor(
        id="windows_tweaks",
        title="Оптимизация",
        short_title="Оптимизация",
        description="Безопасная оптимизация Windows: 24 твика, диагностика ПК, Ping & DNS Benchmark, Автозагрузка, удаление UWP и Игровой буст.",
        icon="zap",
        status="active",
        badge="",
        order=4,
        capabilities=(
            "Мышь и ввод: отключение акселерации, 1:1 скорость 6/11, быстрый отклик клавиатуры, отключение залипания",
            "Игровая производительность: Game Mode, отключение Game DVR, HAGS, Win 11 Flip Model, MMCSS Games, Power Throttling",
            "Сеть и звук: сетевой троттлинг, P2P-обновления, отключение приглушения звука, Ping Checker и Gaming DNS Benchmark",
            "Обслуживание, UWP и автозагрузка: кэш шейдеров GPU, TEMP, удаление UWP Bloatware, менеджер автозагрузки и Игровой буст",
        ),
    )

    def __init__(self, engine: WindowsTweaksEngine | None = None) -> None:
        self._engine = engine or WindowsTweaksEngine()

    def get_state(self) -> dict[str, Any]:
        tweaks = self._engine.list_tweaks()
        enabled_count = sum(1 for t in tweaks if t["enabled"])
        return {
            "is_admin": self._engine.is_admin,
            "integrity_level": self._engine.integrity_level,
            "is_low_integrity": self._engine.is_low_integrity,
            "total_count": len(tweaks),
            "enabled_count": enabled_count,
            "tweaks": tweaks,
        }

    def set_tweak(self, tweak_id: str, enabled: bool) -> dict[str, Any]:
        updated = self._engine.set_tweak(tweak_id, enabled)
        return {
            "tweak": updated,
            "state": self.get_state(),
        }

    def apply_gaming_preset(self) -> dict[str, Any]:
        result = self._engine.apply_gaming_preset()
        result["state"] = self.get_state()
        return result

    def revert_all(self) -> dict[str, Any]:
        result = self._engine.revert_all()
        result["state"] = self.get_state()
        return result

    def get_preflight_diagnostics(self) -> dict[str, Any]:
        return self._engine.get_preflight_diagnostics()

    def run_action(self, action_id: str) -> dict[str, Any]:
        actions = {
            "clean_temp": self._engine.clean_temp_files,
            "clean_shader_cache": self._engine.clean_shader_cache,
            "flush_dns": self._engine.flush_dns,
            "reset_network_stack": self._engine.reset_network_stack,
            "restart_explorer": self._engine.restart_explorer,
            "restore_point": self._engine.create_restore_point,
            "elevate_admin": self._engine.elevate_self,
        }
        fn = actions.get(action_id)
        if fn is None:
            raise KeyError(f"Неизвестное действие: {action_id}")
        return fn()
