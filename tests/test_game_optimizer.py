"""Unit tests for GameAutoOptimizer config patchers, backup creation, and byte-for-byte restore."""

from __future__ import annotations

from pathlib import Path

from app.api.bridge import AppBridge
from app.core.game_optimizer import (
    GAME_OPT_SPECS,
    VALID_PROFILES,
    GameAutoOptimizer,
    patch_cod_cst_text,
    patch_colon_kv_text,
    patch_cs2_autoexec,
    patch_ini_text,
    patch_json_text,
    patch_rust_cfg_text,
    patch_vdf_text,
)
from app.storage.store import LocalStore


def test_patch_ini_preserves_unrelated_settings_and_updates_values() -> None:
    original = (
        "[ScalabilityGroups]\n"
        "sg.ShadowQuality=3\n"
        "sg.CustomUserKey=42\n"
        "\n"
        "[/Script/ShooterGame.ShooterGameUserSettings]\n"
        "bUseVSync=True\n"
        "MyBinding=Space\n"
    )
    updated, count = patch_ini_text(
        original,
        {
            "ScalabilityGroups": {"sg.ShadowQuality": "0", "sg.EffectsQuality": "0"},
            "/Script/ShooterGame.ShooterGameUserSettings": {"bUseVSync": "False"},
        },
    )
    assert count == 3
    assert "sg.ShadowQuality=0" in updated
    assert "sg.EffectsQuality=0" in updated
    assert "sg.CustomUserKey=42" in updated
    assert "bUseVSync=False" in updated
    assert "MyBinding=Space" in updated


def test_patch_vdf_updates_and_inserts_before_closing_brace() -> None:
    original = (
        '"video.cfg"\n'
        "{\n"
        '\t"setting.mat_vsync"\t\t"1"\n'
        '\t"setting.defaultres"\t\t"1280"\n'
        "}\n"
    )
    updated, count = patch_vdf_text(
        original,
        {"setting.mat_vsync": "0", "setting.r_low_latency": "2"},
    )
    assert count == 2
    assert '"setting.mat_vsync"\t\t"0"' in updated
    assert '"setting.defaultres"\t\t"1280"' in updated
    assert '"setting.r_low_latency"\t\t"2"' in updated
    assert updated.strip().endswith("}")


def test_patch_cod_cst_preserves_comments_and_version_suffix() -> None:
    original = (
        "// Call of Duty config\n"
        'VSync:0.0 = "true"\n'
        'VideoMemoryScale:0.0 = "0.90"\n'
        'MouseSensitivity:0.0 = "5.5"\n'
    )
    updated, count = patch_cod_cst_text(
        original,
        {"VSync": '"false"', "VideoMemoryScale": '"0.75"'},
    )
    assert count == 2
    assert "// Call of Duty config" in updated
    assert 'VSync:0.0 = "false"' in updated
    assert 'VideoMemoryScale:0.0 = "0.75"' in updated
    assert 'MouseSensitivity:0.0 = "5.5"' in updated


def test_patch_cs2_autoexec_is_idempotent() -> None:
    first, _ = patch_cs2_autoexec('bind "k" "say hi"\n')
    second, _ = patch_cs2_autoexec(first)
    assert first == second
    assert 'bind "k" "say hi"' in second
    assert "fps_max 0" in second


def test_apply_backup_and_restore_roundtrip(tmp_path: Path) -> None:
    fake_ini = tmp_path / "GameUserSettings.ini"
    original_bytes = (
        "[ScalabilityGroups]\r\n"
        "sg.ShadowQuality=3\r\n"
        "sg.FoliageQuality=3\r\n"
        "[/Script/FortniteGame.FortGameUserSettings]\r\n"
        "bUseVSync=True\r\n"
    ).encode("utf-8")
    fake_ini.write_bytes(original_bytes)

    from app.core import ed25519
    from app.core.licensing import LicenseManager, issue_license_key

    seed, pub = ed25519.generate_keypair()
    lic = LicenseManager(data_dir=tmp_path / "store", public_key_hex=pub.hex())
    optimizer = GameAutoOptimizer(backup_root=tmp_path / "backups")
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path / "store"), game_optimizer=optimizer, licensing=lic)

    # Blocked on Free tier
    blocked = bridge.auto_optimize_game({"game_id": "fortnite", "custom_file": str(fake_ini)})
    assert blocked["ok"] is False
    assert blocked["code"] == "PRO_REQUIRED"

    # Activate PRO key -> auto-optimization succeeds
    act = bridge.activate_license({"key": issue_license_key(seed, plan="pro_lifetime")})
    assert act["ok"] is True

    res = bridge.auto_optimize_game({"game_id": "fortnite", "custom_file": str(fake_ini)})
    assert res["ok"] is True
    assert res["data"]["applied_settings"] >= 10
    assert res["data"]["status"]["has_backup"] is True

    patched_text = fake_ini.read_text(encoding="utf-8")
    assert "sg.ShadowQuality=0" in patched_text
    assert "bUseVSync=False" in patched_text

    # Re-running apply must NOT overwrite the original pristine backup
    bridge.auto_optimize_game({"game_id": "fortnite", "custom_file": str(fake_ini)})

    restored = bridge.restore_game_optimization({"game_id": "fortnite"})
    assert restored["ok"] is True
    assert restored["data"]["status"]["has_backup"] is False
    assert fake_ini.read_bytes() == original_bytes


def test_new_formats_rust_tarkov_minecraft_and_all_14_games_4_tiers(tmp_path: Path) -> None:
    # Rust client.cfg
    rust_out, rust_cnt = patch_rust_cfg_text(
        'graphics.quality "5"\ninput.sensitivity "0.25"\n',
        {"graphics.quality": "2", "graphics.vsync": "0"},
    )
    assert rust_cnt == 2
    assert 'graphics.quality "2"' in rust_out
    assert 'input.sensitivity "0.25"' in rust_out
    assert 'graphics.vsync "0"' in rust_out

    # Tarkov Graphics.ini (JSON)
    tarkov_out, tarkov_cnt = patch_json_text(
        '{"TexturesQuality": 2, "CustomUserFlag": true}',
        {"TexturesQuality": 1, "ShadowsQuality": 0},
    )
    assert tarkov_cnt == 2
    assert '"TexturesQuality": 1' in tarkov_out
    assert '"CustomUserFlag": true' in tarkov_out

    # Minecraft options.txt
    mc_out, mc_cnt = patch_colon_kv_text(
        "renderDistance:16\nmouseSensitivity:0.45\n",
        {"renderDistance": "10", "rawMouseInput": "true"},
    )
    assert mc_cnt == 2
    assert "renderDistance:10" in mc_out
    assert "mouseSensitivity:0.45" in mc_out
    assert "rawMouseInput:true" in mc_out

    # Verify all 14 games × 4 tiers apply & restore cleanly
    assert len(GAME_OPT_SPECS) == 14
    optimizer = GameAutoOptimizer(backup_root=tmp_path / "backups")
    for game_id in GAME_OPT_SPECS:
        st = optimizer.get_status(game_id)
        assert len(st["profiles"]) == 4
        assert {p["id"] for p in st["profiles"]} == VALID_PROFILES
        for profile in ("low", "medium", "high", "esports"):
            dummy = tmp_path / f"{game_id}_{profile}.cfg"
            dummy.write_bytes(b"{}" if game_id == "tarkov" else b"")
            applied = optimizer.apply(game_id, profile=profile, custom_file=str(dummy))
            assert applied["profile"] == profile
            assert applied["applied_settings"] >= 5
        optimizer.restore(game_id)


def test_custom_config_folder_auto_descends_persists_and_resets(tmp_path: Path) -> None:
    # Simulate CS2 installed on a custom drive/folder (user selects game root folder)
    cs2_root = tmp_path / "Games" / "Counter-Strike Global Offensive"
    cs2_cfg = cs2_root / "game" / "csgo" / "cfg"
    cs2_cfg.mkdir(parents=True)

    # Simulate Rust on custom folder with client.cfg
    rust_root = tmp_path / "Games" / "Rust"
    rust_cfg = rust_root / "cfg"
    rust_cfg.mkdir(parents=True)
    (rust_cfg / "client.cfg").write_text('graphics.quality "5"\n', encoding="utf-8")

    picked_target: list[str | None] = [str(cs2_root)]

    def fake_folder_dialog(_initial: str) -> str | None:
        return picked_target[0]

    optimizer = GameAutoOptimizer(backup_root=tmp_path / "backups")
    bridge = AppBridge(
        store=LocalStore(data_dir=tmp_path / "store"),
        game_optimizer=optimizer,
        open_folder_dialog_handler=fake_folder_dialog,
    )

    # 1. Pick CS2 root folder -> auto-descends to game/csgo/cfg and detects autoexec.cfg
    pick_res = bridge.pick_game_config_folder({"game_id": "cs2"})
    assert pick_res["ok"] is True
    assert pick_res["data"]["cancelled"] is False
    assert Path(pick_res["data"]["path"]).resolve() == cs2_cfg.resolve()
    assert pick_res["data"]["status"]["config_dir_source"] == "custom"
    assert pick_res["data"]["status"]["config_dir_exists"] is True
    assert any(p.endswith("autoexec.cfg") for p in pick_res["data"]["status"]["files"])

    # 2. Persistence across new optimizer instance
    optimizer2 = GameAutoOptimizer(backup_root=tmp_path / "backups")
    st2 = optimizer2.get_status("cs2")
    assert Path(st2["config_dir"]).resolve() == cs2_cfg.resolve()
    assert st2["config_dir_source"] == "custom"

    # 3. Direct set_game_config_folder for Rust -> descends into cfg/ and finds client.cfg
    rust_res = bridge.set_game_config_folder({"game_id": "rust", "path": str(rust_root)})
    assert rust_res["ok"] is True
    assert Path(rust_res["data"]["path"]).resolve() == rust_cfg.resolve()
    assert rust_res["data"]["status"]["detected"] is True
    assert any(p.endswith("client.cfg") for p in rust_res["data"]["status"]["files"])

    # 4. Cancellation returns cancelled=True cleanly
    picked_target[0] = None
    cancel_res = bridge.pick_game_config_folder({"game_id": "cs2"})
    assert cancel_res["ok"] is True
    assert cancel_res["data"]["cancelled"] is True

    # 5. Reset clears custom folder override
    reset_res = bridge.reset_game_config_folder({"game_id": "rust"})
    assert reset_res["ok"] is True
    assert reset_res["data"]["status"]["config_dir_source"] != "custom"

    # 6. Security: rejects system folder and non-existent path
    bad_missing = bridge.set_game_config_folder({"game_id": "cs2", "path": str(tmp_path / "nope")})
    assert bad_missing["ok"] is False
    bad_sys = bridge.set_game_config_folder({"game_id": "cs2", "path": r"C:\Windows"})
    assert bad_sys["ok"] is False


def test_cs2_v16_videocfg_keys_are_patched_for_all_profiles(tmp_path: Path) -> None:
    video_txt = tmp_path / "cs2_video.txt"
    video_txt.write_text(
        '"video.cfg"\n'
        "{\n"
        '\t"Version"\t\t"16"\n'
        '\t"setting.mat_vsync"\t\t"1"\n'
        '\t"setting.msaa_samples"\t\t"8"\n'
        '\t"setting.videocfg_shadow_quality"\t\t"3"\n'
        '\t"setting.videocfg_texture_detail"\t\t"2"\n'
        '\t"setting.videocfg_particle_detail"\t\t"3"\n'
        '\t"setting.videocfg_ao_detail"\t\t"2"\n'
        '\t"setting.videocfg_fsr_detail"\t\t"0"\n'
        "}\n",
        encoding="utf-8",
    )
    optimizer = GameAutoOptimizer(backup_root=tmp_path / "backups")

    res_low = optimizer.apply("cs2", profile="low", custom_file=str(video_txt))
    assert res_low["applied_settings"] >= 12
    low_txt = video_txt.read_text(encoding="utf-8")
    assert '"setting.videocfg_shadow_quality"\t\t"0"' in low_txt
    assert '"setting.videocfg_fsr_detail"\t\t"4"' in low_txt
    assert '"setting.msaa_samples"\t\t"0"' in low_txt

    optimizer.apply("cs2", profile="high", custom_file=str(video_txt))
    high_txt = video_txt.read_text(encoding="utf-8")
    assert '"setting.msaa_samples"\t\t"4"' in high_txt
    assert '"setting.videocfg_shadow_quality"\t\t"2"' in high_txt
    assert '"setting.videocfg_texture_detail"\t\t"2"' in high_txt
    assert '"setting.videocfg_ao_detail"\t\t"1"' in high_txt
    assert '"setting.videocfg_fsr_detail"\t\t"0"' in high_txt
