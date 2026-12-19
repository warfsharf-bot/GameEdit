"""Gaming Utilities module: ADS/Scope calculator, Crosshair Lab, Config Builder, Stretch calculator."""

from __future__ import annotations

from typing import Any

from app.core.crosshair_overlay import CrosshairOverlayManager
from app.core.utilities_engine import (
    SCOPE_PROFILES,
    build_cs2_autoexec,
    calculate_ads_sensitivity,
    calculate_psa_step,
    calculate_stretch_resolution,
)
from app.modules.base import ModuleDescriptor


class UtilitiesModule:
    descriptor = ModuleDescriptor(
        id="utilities",
        title="Игровые утилиты",
        short_title="Утилиты",
        description="Калькулятор прицелов (ADS / Scope), редактор прицела, генератор autoexec.cfg и калькулятор 4:3 Stretch.",
        icon="sliders",
        status="active",
        badge="",
        order=5,
        capabilities=(
            "Калькулятор ADS / прицелов (Monitor Distance и Focal Length)",
            "Интерактивный генератор прицелов с превью и экспортом в CS2 / VALORANT",
            "Генератор autoexec.cfg для CS2 с сохранением файла",
            "Калькулятор растянутого разрешения 4:3 / 16:10 и m_yaw",
        ),
    )

    def __init__(self, overlay: CrosshairOverlayManager | None = None) -> None:
        self._overlay = overlay or CrosshairOverlayManager()

    def list_scope_profiles(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in SCOPE_PROFILES]

    def calculate_ads(self, payload: dict[str, Any]) -> dict[str, Any]:
        return calculate_ads_sensitivity(
            scope_id=str(payload["scope_id"]),
            hipfire_cm_360=float(payload["hipfire_cm_360"]),
            monitor_distance_pct=float(payload.get("monitor_distance_pct", 0.0)),
            custom_hipfire_fov=(
                float(payload["custom_hipfire_fov"])
                if payload.get("custom_hipfire_fov") not in (None, "")
                else None
            ),
            custom_ads_fov=(
                float(payload["custom_ads_fov"])
                if payload.get("custom_ads_fov") not in (None, "")
                else None
            ),
        )

    def calculate_stretch(self, payload: dict[str, Any]) -> dict[str, Any]:
        return calculate_stretch_resolution(
            native_width=int(payload["native_width"]),
            native_height=int(payload["native_height"]),
            game_width=int(payload["game_width"]),
            game_height=int(payload["game_height"]),
            base_vfov=float(payload.get("base_vfov", 73.74)),
        )

    def generate_autoexec(self, payload: dict[str, Any]) -> dict[str, Any]:
        content = build_cs2_autoexec(payload)
        return {"filename": "autoexec.cfg", "content": content}

    def calculate_psa(self, payload: dict[str, Any]) -> dict[str, Any]:
        return calculate_psa_step(
            base_sensitivity=float(payload["base_sensitivity"]),
            iteration=int(payload.get("iteration", 1)),
            choice=(str(payload["choice"]) if payload.get("choice") not in (None, "") else None),
            decimals=int(payload.get("decimals", 4)),
        )

    def get_overlay_state(self) -> dict[str, Any]:
        return self._overlay.get_state()

    def start_overlay(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._overlay.start(payload)

    def update_overlay(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._overlay.update(payload)

    def stop_overlay(self) -> dict[str, Any]:
        return self._overlay.stop()
