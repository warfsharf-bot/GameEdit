"""Unit tests for Utilities engines (ADS, Stretch, Autoexec), Profiles export/import, and Pro Players DB."""

from __future__ import annotations

import math
from pathlib import Path

from app.api.bridge import AppBridge
from app.core.utilities_engine import (
    build_cs2_autoexec,
    calculate_ads_sensitivity,
    calculate_stretch_resolution,
)
from app.storage.store import LocalStore


def test_cs2_awp_focal_length_and_100_md() -> None:
    res_0 = calculate_ads_sensitivity(scope_id="cs2_awp_1", hipfire_cm_360=41.56, monitor_distance_pct=0.0)
    assert math.isclose(res_0["setting_value"], 0.818933, abs_tol=1e-4)
    assert res_0["setting_formatted"] == "0.8189"

    res_100 = calculate_ads_sensitivity(scope_id="cs2_awp_1", hipfire_cm_360=41.56, monitor_distance_pct=100.0)
    assert math.isclose(res_100["setting_value"], 1.0, abs_tol=1e-5)


def test_overwatch_widowmaker_focal_length() -> None:
    res = calculate_ads_sensitivity(scope_id="ow2_widow", hipfire_cm_360=35.0, monitor_distance_pct=0.0)
    # Classic Widowmaker 0% MD at 103->51 FOV is ~37.89%
    assert math.isclose(res["setting_value"], 37.89, abs_tol=0.15)
    assert res["unit"] == "%"


def test_stretch_4_3_on_16_9() -> None:
    res = calculate_stretch_resolution(
        native_width=1920,
        native_height=1080,
        game_width=1280,
        game_height=960,
    )
    assert math.isclose(res["stretch_factor"], 1.333, abs_tol=0.002)
    assert math.isclose(res["matched_m_yaw"], 0.0165, abs_tol=0.0001)
    assert math.isclose(res["game_hfov"], 90.0, abs_tol=0.05)


def test_autoexec_builder_contains_expected_commands() -> None:
    cfg = build_cs2_autoexec(
        {
            "sensitivity": 1.25,
            "zoom_sensitivity_ratio": 0.8189,
            "fps_max": 400,
            "mwheel_jump": True,
            "switch_hands": True,
            "crosshair_commands": "cl_crosshairsize 3",
        }
    )
    assert "sensitivity 1.250" in cfg
    assert "zoom_sensitivity_ratio 0.8189" in cfg
    assert "fps_max 400" in cfg
    assert 'bind "mwheeldown" "+jump"' in cfg
    assert "cl_crosshairsize 3" in cfg
    assert "host_writeconfig" in cfg
    assert "m_yaw 0.022" in cfg

    stretched_cfg = build_cs2_autoexec({"sensitivity": 1.25, "m_yaw": 0.0165})
    assert "m_yaw 0.0165" in stretched_cfg


def test_profiles_export_import_and_pro_players(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    assert len(boot["data"]["pro_players"]) >= 30
    assert all(p["cm_per_360"] > 0 for p in boot["data"]["pro_players"])
    assert all(m["status"] == "active" for m in boot["data"]["modules"])

    saved = bridge.save_preset(
        {
            "name": "Основная",
            "game_id": "cs2",
            "sensitivity": 1.25,
            "dpi": 800,
            "mouse": "Superlight 2",
            "mousepad": "Artisan Zero",
        }
    )
    assert saved["ok"] is True
    exported = bridge.export_presets()
    assert exported["ok"] is True

    # Import into a fresh store
    bridge2 = AppBridge(store=LocalStore(data_dir=tmp_path / "other"))
    imp = bridge2.import_presets({"content": exported["data"]["content"]})
    assert imp["ok"] is True
    assert imp["data"]["added"] == 1
    assert imp["data"]["presets"][0]["mouse"] == "Superlight 2"


def test_crosshair_overlay_lifecycle(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        initial = bridge.get_overlay_state()
        assert initial["ok"] is True
        assert initial["data"]["active"] is False
        assert len(initial["data"]["monitors"]) >= 1

        # Win32 overlay is available directly in the Free tier (no PRO key needed)
        started = bridge.start_overlay({"length": 5, "thickness": 1.5, "r": 0, "g": 240, "b": 255})
        assert started["ok"] is True
        assert started["data"]["active"] is True
        assert started["data"]["config"]["length"] == 5.0

        updated = bridge.update_overlay({"gap": -1.5, "offset_x": 4, "scale": 1.5})
        assert updated["ok"] is True
        assert updated["data"]["active"] is True
        assert updated["data"]["config"]["offset_x"] == 4
        assert updated["data"]["config"]["scale"] == 1.5

        stopped = bridge.stop_overlay()
        assert stopped["ok"] is True
        assert stopped["data"]["active"] is False

        # Regression test: restarting overlay after stop + GC must never crash (immortal WNDPROC)
        import gc

        gc.collect()
        restarted = bridge.start_overlay({"length": 3, "dot": True, "t_style": True})
        assert restarted["ok"] is True
        assert restarted["data"]["active"] is True
        assert bridge.stop_overlay()["data"]["active"] is False
    finally:
        bridge.shutdown()


def test_games_hub_banners_binds_optimization_and_isolated_pros(tmp_path: Path) -> None:
    from app.config import CONFIG

    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    boot = bridge.get_bootstrap()
    assert boot["ok"] is True

    mod_ids = [m["id"] for m in boot["data"]["modules"]]
    assert "games" in mod_ids
    assert "pro_settings" not in mod_ids  # Pro players now live inside each game hub

    hubs = boot["data"]["game_hubs"]
    assert len(hubs) == 14
    for hub in hubs:
        banner_path = CONFIG.ui_dir / hub["banner"]
        assert banner_path.exists(), f"Missing banner file: {banner_path}"
        assert len(hub["binds"]) >= 10
        assert len(hub["graphics_settings"]) >= 5
        assert len(hub["optimization_tips"]) >= 3
        assert len(hub["pro_players"]) >= 3
        assert all(p["game_id"] == hub["id"] for p in hub["pro_players"])
