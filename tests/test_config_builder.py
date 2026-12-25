"""Tests for Per-Game Interactive Config Builder across all 14 Games Hub titles."""

from __future__ import annotations

import json
from pathlib import Path

from app.api.bridge import AppBridge
from app.core.config_builder import (
    CONFIG_BUILDER_SCHEMAS,
    ConfigBuilderService,
    build_game_config,
    get_builder_schema,
)
from app.core.game_optimizer import GAME_OPT_SPECS, GameAutoOptimizer
from app.core.security import sanitize_export_filename
from app.storage.store import LocalStore


def test_all_15_games_have_builder_schemas_and_build_cleanly() -> None:
    assert set(CONFIG_BUILDER_SCHEMAS.keys()) == set(GAME_OPT_SPECS.keys())
    assert len(CONFIG_BUILDER_SCHEMAS) == 15

    for gid in CONFIG_BUILDER_SCHEMAS:
        schema = get_builder_schema(gid)
        assert schema["game_id"] == gid
        assert len(schema["sections"]) >= 1
        assert len(schema["binds"]) >= 5
        assert set(schema["presets"].keys()) == {"low", "medium", "high", "esports"}

        for preset_id in ("low", "medium", "high", "esports"):
            built = build_game_config(gid, {"preset": preset_id})
            assert built["game_id"] == gid
            assert len(built["files"]) >= 1
            for f in built["files"]:
                assert f["filename"]
                assert f["content"].strip()
                assert f["line_count"] >= 3


def test_cs2_builder_custom_keys_crosshair_and_video_vdf() -> None:
    built = build_game_config(
        "cs2",
        {
            "preset": "esports",
            "values": {
                "sensitivity": 1.65,
                "m_yaw": 0.0165,
                "resolution": "1440x1080",
                "msaa": "4",
                "include_crosshair": True,
            },
            "binds": {
                "switch_hands": {"enabled": True, "key": "mouse5"},
                "clutch_mute": {"enabled": False, "key": "v"},
            },
            "custom_binds": [{"key": "k", "command": "say glhf"}],
            "crosshair_commands": "cl_crosshairsize 3\ncl_crosshairdot 1",
        },
    )
    files = {f["id"]: f for f in built["files"]}
    ae = files["autoexec"]["content"]
    vid = files["video"]["content"]

    assert "sensitivity 1.650" in ae
    assert "m_yaw 0.0165" in ae
    assert 'bind "mouse5" "switchhands"' in ae
    assert "voice_modenable" not in ae
    assert 'bind "k" "say glhf"' in ae
    assert "cl_crosshairsize 3" in ae

    assert '"setting.defaultres"\t\t"1440"' in vid
    assert '"setting.defaultresheight"\t\t"1080"' in vid
    assert '"setting.msaa_samples"\t\t"4"' in vid


def test_minecraft_builder_writes_real_keybinds_and_options() -> None:
    built = build_game_config(
        "minecraft",
        {
            "preset": "esports",
            "values": {"render_distance": 14, "sensitivity": 80, "fov": 95},
            "binds": {
                "mc_offhand": {"enabled": True, "key": "Mouse5"},
                "mc_sprint": {"enabled": True, "key": "Left Ctrl"},
                "mc_hotbar5": {"enabled": True, "key": "R"},
            },
            "custom_binds": [{"key": "P", "command": "drop"}],
        },
    )
    content = built["files"][0]["content"]
    assert "renderDistance:14" in content
    assert "mouseSensitivity:0.400000" in content
    assert "key_key.swapOffhand:key.mouse.5" in content
    assert "key_key.sprint:key.keyboard.left.control" in content
    assert "key_key.hotbar.5:key.keyboard.r" in content
    assert "key_key.drop:key.keyboard.p" in content


def test_tarkov_graphics_ini_is_strict_valid_json_and_binds_separate() -> None:
    built = build_game_config(
        "tarkov",
        {
            "preset": "high",
            "values": {"textures": "2", "shadows": "1", "visibility": 2000, "streets_low": False},
            "binds": {"eft_drop_bag": {"enabled": True, "key": "X"}},
        },
    )
    files = {f["id"]: f for f in built["files"]}
    parsed = json.loads(files["graphics"]["content"])
    assert parsed["TexturesQuality"] == 2
    assert parsed["ShadowsQuality"] == 1
    assert parsed["OverallVisibility"] == 2000.0
    assert parsed["StreetsLowerTextureResolution"] is False
    assert "[X] Мгновенный сброс рюкзака перед боем" in files["binds_sheet"]["content"]


def test_rust_builder_outputs_client_and_keys_cfg() -> None:
    built = build_game_config(
        "rust",
        {
            "preset": "esports",
            "values": {"draw_distance": 2200, "quality": "3"},
            "binds": {"rust_hoverloot": {"enabled": True, "key": "h"}},
            "custom_binds": [{"key": "f2", "command": "combatlog"}],
        },
    )
    files = {f["id"]: f for f in built["files"]}
    assert 'graphics.drawdistance "2200"' in files["client"]["content"]
    assert 'graphics.quality "3"' in files["client"]["content"]
    assert "bind h +buttons.hoverloot" in files["keys"]["content"]
    assert "bind f2 combatlog" in files["keys"]["content"]


def test_warzone_cst_extension_allowed_for_export() -> None:
    assert sanitize_export_filename("options.4.cod24.cst") == "options.4.cod24.cst"


def test_install_preserves_untouched_ini_keys_and_restores_backup(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "fortnite_cfg"
    cfg_dir.mkdir()
    ini_path = cfg_dir / "GameUserSettings.ini"
    original_bytes = (
        "[ScalabilityGroups]\r\n"
        "sg.ShadowQuality=3\r\n"
        "sg.CustomUntouched=99\r\n"
        "\r\n"
        "[/Script/FortniteGame.FortGameUserSettings]\r\n"
        "bUseVSync=True\r\n"
        "MySpecialFlag=KeepMe\r\n"
    ).encode("utf-8")
    ini_path.write_bytes(original_bytes)

    optimizer = GameAutoOptimizer(backup_root=tmp_path / "opt_bak", paths_file=tmp_path / "paths.json")
    service = ConfigBuilderService(optimizer=optimizer, backup_root=tmp_path / "builder_bak")

    res = service.install(
        "fortnite",
        {
            "preset": "esports",
            "values": {"shadows": "0", "res_quality": 95, "vsync": False},
        },
        custom_dir=str(cfg_dir),
    )
    assert res["has_backup"] is True
    assert str(ini_path.resolve()) in [str(Path(p).resolve()) for p in res["installed_files"]]

    patched_text = ini_path.read_text(encoding="utf-8")
    assert "sg.ShadowQuality=0" in patched_text
    assert "sg.ResolutionQuality=95.000000" in patched_text
    assert "bUseVSync=False" in patched_text
    assert "sg.CustomUntouched=99" in patched_text
    assert "MySpecialFlag=KeepMe" in patched_text

    restored = service.restore("fortnite")
    assert len(restored["restored_files"]) == 1
    assert ini_path.read_bytes() == original_bytes


def test_bridge_config_builder_endpoints_end_to_end(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path / "store")
    opt = GameAutoOptimizer(backup_root=tmp_path / "opt_bak", paths_file=tmp_path / "paths.json")
    bridge = AppBridge(store=store, game_optimizer=opt)

    schema_res = bridge.get_config_builder_schema({"game_id": "apex"})
    assert schema_res["ok"] is True
    assert schema_res["data"]["game_id"] == "apex"
    assert schema_res["data"]["native_binds"] is True

    # Config Builder is completely free (no PRO activation required)
    build_res = bridge.build_game_config(
        {
            "game_id": "apex",
            "preset": "esports",
            "values": {"sensitivity": 1.8, "fov": 108},
            "binds": {"apex_tapstrafe": {"enabled": True, "key": "MWHEELUP"}},
        }
    )
    assert build_res["ok"] is True
    files = {f["id"]: f["content"] for f in build_res["data"]["files"]}
    assert 'mouse_sensitivity "1.800"' in files["autoexec"]
    assert 'bind_US_standard "MWHEELUP" "+forward" 0' in files["autoexec"]

    apex_dir = tmp_path / "apex_dir"
    apex_dir.mkdir()
    (apex_dir / "videoconfig.txt").write_text('"VideoConfig"\n{\n\t"setting.stream_memory"\t\t"600000"\n}\n', encoding="utf-8")

    inst = bridge.install_game_config(
        {
            "game_id": "apex",
            "preset": "esports",
            "values": {"stream_memory": "300000"},
            "custom_dir": str(apex_dir),
        }
    )
    assert inst["ok"] is True
    assert (apex_dir / "autoexec.cfg").is_file()
    assert '"300000"' in (apex_dir / "videoconfig.txt").read_text(encoding="utf-8")

    rest = bridge.restore_game_config({"game_id": "apex"})
    assert rest["ok"] is True
    assert not (apex_dir / "autoexec.cfg").exists()
    assert '"600000"' in (apex_dir / "videoconfig.txt").read_text(encoding="utf-8")
