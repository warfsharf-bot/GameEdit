"""Unit tests for per-game optimization profit ratings, live config auditor, and window controls."""

from __future__ import annotations

import json
from pathlib import Path

from app.api.bridge import AppBridge
from app.core.game_audit import (
    GAME_AUDIT_RULES,
    GAME_PROFIT_PROFILES,
    audit_game_config,
    get_game_profit_profile,
)
from app.core.game_optimizer import GAME_OPT_SPECS, GameAutoOptimizer
from app.storage.store import LocalStore


def test_all_15_games_have_profit_profile_and_audit_rules() -> None:
    for game_id in GAME_OPT_SPECS:
        assert game_id in GAME_PROFIT_PROFILES, f"Missing profit profile for {game_id}"
        assert game_id in GAME_AUDIT_RULES, f"Missing audit rules for {game_id}"
        prof = get_game_profit_profile(game_id)
        assert 1.0 <= prof["profit_score"] <= 10.0
        assert prof["fps_gain"]
        assert prof["latency_gain"]
        assert len(prof["top_wins"]) >= 3
        assert set(prof["tier_gains"].keys()) == {"low", "medium", "high", "esports"}


def test_audit_detects_bad_settings_and_improves_to_100_after_esports_apply(tmp_path: Path) -> None:
    opt = GameAutoOptimizer(backup_root=tmp_path / "backups")

    # 1. CS2 VDF config with bad settings
    cs2_cfg = tmp_path / "cs2_video.txt"
    cs2_cfg.write_text(
        '"video.cfg"\n{\n'
        '\t"setting.mat_vsync"\t"1"\n'
        '\t"setting.r_low_latency"\t"0"\n'
        '\t"setting.videocfg_ao_detail"\t"2"\n'
        '\t"setting.videocfg_fsr_detail"\t"3"\n'
        '\t"setting.videocfg_particle_detail"\t"3"\n'
        '\t"setting.shaderquality"\t"1"\n'
        '\t"setting.r_player_visibility_mode"\t"0"\n'
        '\t"setting.videocfg_dynamic_shadows"\t"0"\n'
        "}\n",
        encoding="utf-8",
    )

    before = audit_game_config("cs2", "cs2_hybrid", [cs2_cfg])
    assert before["has_config"] is True
    assert before["score"] == 0
    assert before["grade"] == "D"
    assert before["critical_count"] >= 2
    assert before["issues_count"] == 8
    assert "+%" not in before["potential_fps_gain"] and "FPS" in before["potential_fps_gain"]
    # Critical recommendations (V-Sync / Reflex) come first
    assert before["recommendations"][0]["severity"] == "critical"

    # Apply esports preset and re-audit -> should reach 100% Grade S
    opt.apply("cs2", profile="esports", custom_file=str(cs2_cfg))
    after = audit_game_config("cs2", "cs2_hybrid", [cs2_cfg])
    assert after["has_config"] is True
    assert after["score"] == 100
    assert after["grade"] == "S"
    assert after["issues_count"] == 0
    assert after["ok_count"] == 8


def test_audit_handles_ini_json_and_colon_formats(tmp_path: Path) -> None:
    # UE5 INI (Fortnite)
    fn_ini = tmp_path / "GameUserSettings.ini"
    fn_ini.write_text(
        "[ScalabilityGroups]\n"
        "sg.ShadowQuality=3\n"
        "sg.GlobalIlluminationQuality=3\n"
        "sg.ReflectionQuality=3\n"
        "sg.PostProcessQuality=2\n"
        "sg.EffectsQuality=3\n"
        "sg.FoliageQuality=3\n"
        "sg.ShadingQuality=2\n\n"
        "[/Script/FortniteGame.FortGameUserSettings]\n"
        "bUseVSync=True\n"
        "bMotionBlur=True\n"
        "bShowGrass=True\n",
        encoding="utf-8",
    )
    fn_res = audit_game_config("fortnite", "ini", [fn_ini])
    assert fn_res["has_config"] is True
    assert fn_res["score"] == 0
    assert fn_res["critical_count"] >= 4

    # Tarkov JSON
    eft_json = tmp_path / "Graphics.ini"
    eft_json.write_text(
        json.dumps(
            {
                "VSync": False,
                "NVidiaReflex": 2,
                "HBAO": 0,
                "SSR": 0,
                "ShadowsQuality": 0,
                "StreetsLowerTextureResolution": True,
                "Noise": False,
                "ZBlur": False,
            }
        ),
        encoding="utf-8",
    )
    eft_res = audit_game_config("tarkov", "json_file", [eft_json])
    assert eft_res["has_config"] is True
    assert eft_res["score"] == 100
    assert eft_res["grade"] == "S"

    # Minecraft colon KV
    mc_txt = tmp_path / "options.txt"
    mc_txt.write_text(
        "enableVsync:true\nrawMouseInput:false\ngraphicsMode:2\nrenderDistance:24\nao:true\nentityShadows:true\nfovEffectScale:1.0\n",
        encoding="utf-8",
    )
    mc_res = audit_game_config("minecraft", "colon_kv", [mc_txt])
    assert mc_res["has_config"] is True
    assert mc_res["score"] == 0
    assert mc_res["critical_count"] == 2

    # Missing config file
    miss = audit_game_config("valorant", "ini", [])
    assert miss["has_config"] is False
    assert miss["score"] is None


def test_bridge_hubs_profit_and_window_control_endpoints(tmp_path: Path) -> None:
    events: list[str] = []
    bridge = AppBridge(
        store=LocalStore(data_dir=tmp_path / "appdata"),
        window_minimize_handler=lambda: (events.append("min"), {"minimized": True})[1],
        window_toggle_maximize_handler=lambda: (events.append("max"), {"maximized": True})[1],
        window_close_handler=lambda: (events.append("close"), {"action": "closed"})[1],
        window_state_handler=lambda: {"frameless": True, "maximized": False, "rect": [0, 0, 1280, 820]},
        window_set_bounds_handler=lambda x, y, w, h: (events.append(f"bounds:{x},{y},{w},{h}"), {"ok": True})[1],
    )
    try:
        hubs_res = bridge.list_game_hubs()
        assert hubs_res["ok"] is True
        assert len(hubs_res["data"]) == 15
        assert all("profit" in h and h["profit"]["profit_score"] >= 8.0 for h in hubs_res["data"])

        assert bridge.window_minimize()["data"]["minimized"] is True
        assert bridge.window_toggle_maximize()["data"]["maximized"] is True
        assert bridge.window_get_state()["data"]["frameless"] is True
        assert bridge.window_set_bounds({"x": 10, "y": 20, "w": 1200, "h": 800})["data"]["ok"] is True
        assert bridge.window_close()["data"]["action"] == "closed"
        assert events == ["min", "max", "bounds:10,20,1200,800", "close"]
    finally:
        bridge.shutdown()
