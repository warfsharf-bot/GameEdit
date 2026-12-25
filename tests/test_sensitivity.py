"""Unit tests for GameEdit sensitivity engine, game registry, storage, and API bridge."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.api.bridge import AppBridge
from app.core.models import ConversionRequest
from app.core.sensitivity import SensitivityError, convert_sensitivity
from app.data.registry import GameRegistry
from app.storage.store import LocalStore


@pytest.fixture
def registry() -> GameRegistry:
    return GameRegistry()


def test_cs2_to_valorant_reference(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    val = registry.get("valorant")
    res = convert_sensitivity(
        cs2,
        val,
        ConversionRequest("cs2", "valorant", sensitivity=1.0, source_dpi=800, target_dpi=800),
    )
    # Standard CS2 -> Valorant ratio: 0.022 / 0.07 = 0.3142857...
    assert math.isclose(res.target_sensitivity, 0.022 / 0.07, rel_tol=1e-5)
    assert res.target_sensitivity_formatted == "0.314"
    # 800 DPI, CS2 1.0 -> 51.95 cm/360
    assert math.isclose(res.cm_per_360, 51.95, abs_tol=0.02)
    assert res.source_edpi == 800.0


def test_cs2_to_overwatch2_and_fortnite_reference(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    ow2 = registry.get("overwatch2")
    fn = registry.get("fortnite")

    res_ow = convert_sensitivity(
        cs2, ow2, ConversionRequest("cs2", "overwatch2", sensitivity=1.2, source_dpi=800, target_dpi=800)
    )
    # 1.2 * (0.022 / 0.0066) = 4.0 exactly
    assert math.isclose(res_ow.target_sensitivity, 4.0, rel_tol=1e-5)

    res_fn = convert_sensitivity(
        cs2, fn, ConversionRequest("cs2", "fortnite", sensitivity=1.0, source_dpi=800, target_dpi=800)
    )
    assert math.isclose(res_fn.target_sensitivity, 3.9604, abs_tol=0.01)


def test_different_dpi_preserves_cm_per_360(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    res = convert_sensitivity(
        cs2, cs2, ConversionRequest("cs2", "cs2", sensitivity=2.0, source_dpi=400, target_dpi=1600)
    )
    assert math.isclose(res.target_sensitivity, 0.5, rel_tol=1e-6)
    assert res.source_edpi == res.target_edpi == 800.0


@pytest.mark.parametrize("target_id", ["valorant", "overwatch2", "fortnite", "r6s", "pubg", "rust", "minecraft", "deadlock"])
def test_roundtrip_all_formula_families(registry: GameRegistry, target_id: str) -> None:
    cs2 = registry.get("cs2")
    other = registry.get(target_id)

    forward = convert_sensitivity(
        cs2,
        other,
        ConversionRequest("cs2", target_id, sensitivity=1.5, source_dpi=800, target_dpi=800),
    )
    backward = convert_sensitivity(
        other,
        cs2,
        ConversionRequest(target_id, "cs2", sensitivity=forward.target_sensitivity, source_dpi=800, target_dpi=800),
    )
    assert math.isclose(backward.target_sensitivity, 1.5, rel_tol=1e-4)
    assert math.isclose(forward.cm_per_360, backward.cm_per_360, abs_tol=0.02)


def test_pubg_and_minecraft_extras(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    pubg = registry.get("pubg")
    mc = registry.get("minecraft")

    res_pubg = convert_sensitivity(
        cs2, pubg, ConversionRequest("cs2", "pubg", sensitivity=1.0, source_dpi=800, target_dpi=800, target_fov=90)
    )
    assert "pubg_ini_value" in res_pubg.extras

    res_mc = convert_sensitivity(
        cs2, mc, ConversionRequest("cs2", "minecraft", sensitivity=1.5, source_dpi=800, target_dpi=800)
    )
    assert "minecraft_menu_percent" in res_mc.extras


def test_invalid_inputs_raise_sensitivity_error(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    with pytest.raises(SensitivityError):
        convert_sensitivity(cs2, cs2, ConversionRequest("cs2", "cs2", sensitivity=0.0, source_dpi=800, target_dpi=800))
    with pytest.raises(SensitivityError):
        convert_sensitivity(cs2, cs2, ConversionRequest("cs2", "cs2", sensitivity=1.0, source_dpi=0, target_dpi=800))


def test_bridge_and_local_store(tmp_path: Path, registry: GameRegistry) -> None:
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(registry=registry, store=store)

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    assert len(boot["data"]["games"]) >= 20
    assert len(boot["data"]["modules"]) == 8

    conv = bridge.convert(
        {
            "source_game_id": "cs2",
            "target_game_id": "valorant",
            "sensitivity": 1.25,
            "source_dpi": 800,
            "record_history": True,
        }
    )
    assert conv["ok"] is True
    assert conv["data"]["target_sensitivity_formatted"] == "0.393"

    saved = bridge.save_preset(
        {
            "name": "Мой CS2",
            "game_id": "cs2",
            "sensitivity": 1.25,
            "dpi": 800,
            "notes": "Тест",
        }
    )
    assert saved["ok"] is True
    preset_id = saved["data"]["id"]

    presets = bridge.list_presets()
    assert len(presets["data"]) == 1

    deleted = bridge.delete_preset(preset_id)
    assert deleted["data"]["deleted"] is True
    assert len(bridge.list_presets()["data"]) == 0


def test_marvel_rivals_and_the_finals_yaw_accuracy(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    val = registry.get("valorant")
    mr = registry.get("marvel_rivals")
    finals = registry.get("the_finals")

    # Valorant -> Marvel Rivals is exactly 4x (0.07 / 0.0175 = 4.0)
    res_mr = convert_sensitivity(
        val, mr, ConversionRequest("valorant", "marvel_rivals", sensitivity=0.4, source_dpi=800, target_dpi=800)
    )
    assert math.isclose(res_mr.target_sensitivity, 1.6, rel_tol=1e-5)

    # CS2 -> THE FINALS is exactly 22x (0.022 / 0.001 = 22.0)
    res_fin = convert_sensitivity(
        cs2, finals, ConversionRequest("cs2", "the_finals", sensitivity=1.5, source_dpi=800, target_dpi=800)
    )
    assert math.isclose(res_fin.target_sensitivity, 33.0, rel_tol=1e-5)


def test_zero_sensitivity_allowed_for_minecraft_and_pubg(registry: GameRegistry) -> None:
    cs2 = registry.get("cs2")
    mc = registry.get("minecraft")
    pubg = registry.get("pubg")

    res_mc = convert_sensitivity(
        mc, cs2, ConversionRequest("minecraft", "cs2", sensitivity=0.0, source_dpi=800, target_dpi=800)
    )
    assert res_mc.target_sensitivity > 0 and res_mc.cm_per_360 > 0

    res_pubg = convert_sensitivity(
        pubg, cs2, ConversionRequest("pubg", "cs2", sensitivity=0.0, source_dpi=800, target_dpi=800)
    )
    assert res_pubg.target_sensitivity > 0 and res_pubg.cm_per_360 > 0


def test_converter_persists_fov_in_prefs_and_history_and_survives_readonly_prefs(
    tmp_path: Path, registry: GameRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(registry=registry, store=store)
    try:
        conv = bridge.convert(
            {
                "source_game_id": "rust",
                "target_game_id": "pubg",
                "sensitivity": 0.5,
                "source_dpi": 800,
                "target_dpi": 800,
                "source_fov": 75,
                "target_fov": 103,
                "record_history": True,
            }
        )
        assert conv["ok"] is True
        prefs = store.get_preferences()
        assert prefs["last_source_fov"] == 75.0
        assert prefs["last_target_fov"] == 103.0

        hist = bridge.list_history()["data"]
        assert hist[0]["source_fov"] == 75.0
        assert hist[0]["target_fov"] == 103.0

        def _deny() -> None:
            raise PermissionError("Read-only store")

        monkeypatch.setattr(store, "_save", _deny)
        upd = bridge.update_preferences({"sync_dpi": False})
        assert upd["ok"] is True
        assert upd["data"]["sync_dpi"] is False
    finally:
        bridge.shutdown()
