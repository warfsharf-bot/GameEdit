"""Unit tests for automatic game config sensitivity read/write/restore and CS2 autoexec install."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config_sens import ConfigSensitivityService
from app.core.game_optimizer import GameAutoOptimizer


def _make_svc(tmp_path: Path) -> ConfigSensitivityService:
    opt = GameAutoOptimizer(backup_root=tmp_path / "opt_backups")
    return ConfigSensitivityService(optimizer=opt, backup_root=tmp_path / "sens_backups")


def test_cs2_cfg_and_vcfg_read_write_restore(tmp_path: Path) -> None:
    svc = _make_svc(tmp_path)

    # 1. autoexec.cfg
    cfg = tmp_path / "autoexec.cfg"
    cfg.write_text('// user cfg\nsensitivity "1.45"\ncl_radar_scale 0.4\n', encoding="utf-8")

    read_res = svc.read_sensitivity("cs2", custom_file=str(cfg))
    assert read_res["sensitivity"] == pytest.approx(1.45)

    write_res = svc.write_sensitivity("cs2", 1.825, custom_file=str(cfg))
    assert write_res["has_backup"] is True
    assert svc.read_sensitivity("cs2", custom_file=str(cfg))["sensitivity"] == pytest.approx(1.825)
    assert "cl_radar_scale 0.4" in cfg.read_text(encoding="utf-8")

    # Restore original
    rest = svc.restore_sensitivity("cs2")
    assert rest["has_backup"] is False
    assert svc.read_sensitivity("cs2", custom_file=str(cfg))["sensitivity"] == pytest.approx(1.45)

    # 2. cs2_user_convars_0_slot0.vcfg
    vcfg = tmp_path / "cs2_user_convars_0_slot0.vcfg"
    vcfg.write_text('"config"\n{\n\t"convars"\n\t{\n\t\t"sensitivity"\t\t"2.100000"\n\t}\n}\n', encoding="utf-8")
    assert svc.read_sensitivity("cs2", custom_file=str(vcfg))["sensitivity"] == pytest.approx(2.1)
    svc.write_sensitivity("cs2", 0.95, custom_file=str(vcfg))
    assert svc.read_sensitivity("cs2", custom_file=str(vcfg))["sensitivity"] == pytest.approx(0.95)


def test_multi_game_formats_read_write(tmp_path: Path) -> None:
    svc = _make_svc(tmp_path)

    # Apex settings.cfg
    apex = tmp_path / "settings.cfg"
    apex.write_text('mouse_sensitivity "1.6"\n', encoding="utf-8")
    assert svc.read_sensitivity("apex", custom_file=str(apex))["sensitivity"] == pytest.approx(1.6)
    svc.write_sensitivity("apex", 2.25, custom_file=str(apex))
    assert svc.read_sensitivity("apex", custom_file=str(apex))["sensitivity"] == pytest.approx(2.25)

    # Rust client.cfg
    rust = tmp_path / "client.cfg"
    rust.write_text('input.sensitivity "0.45"\ngraphics.fov "90"\n', encoding="utf-8")
    assert svc.read_sensitivity("rust", custom_file=str(rust))["sensitivity"] == pytest.approx(0.45)
    svc.write_sensitivity("rust", 0.32, custom_file=str(rust))
    assert svc.read_sensitivity("rust", custom_file=str(rust))["sensitivity"] == pytest.approx(0.32)

    # R6S GameSettings.ini
    r6s = tmp_path / "GameSettings.ini"
    r6s.write_text("[INPUT]\nMouseYawSensitivity=12\nMousePitchSensitivity=12\nMouseSensitivityMultiplierUnit=0.020000\n", encoding="utf-8")
    assert svc.read_sensitivity("r6s", custom_file=str(r6s))["sensitivity"] == pytest.approx(12.0)
    svc.write_sensitivity("r6s", 16.0, custom_file=str(r6s))
    assert svc.read_sensitivity("r6s", custom_file=str(r6s))["sensitivity"] == pytest.approx(16.0)

    # PUBG GameUserSettings.ini
    pubg = tmp_path / "GameUserSettings.ini"
    pubg.write_text(
        'CustomInputSettins=(MouseSensitiveList=((MouseSensitiveName="Normal",MouseSensitivity=38.000000,LastConvertedMouseSensitivity=0.011508)))\n',
        encoding="utf-8",
    )
    assert svc.read_sensitivity("pubg", custom_file=str(pubg))["sensitivity"] == pytest.approx(38.0)
    svc.write_sensitivity("pubg", 50.0, custom_file=str(pubg))
    assert svc.read_sensitivity("pubg", custom_file=str(pubg))["sensitivity"] == pytest.approx(50.0)
    assert "LastConvertedMouseSensitivity=0.020000" in pubg.read_text(encoding="utf-8")

    # Warzone options.cst
    cod = tmp_path / "options.3.cod23.cst"
    cod.write_text('MouseHorizontalSensitivity:0.0 = "5.500000"\n', encoding="utf-8")
    assert svc.read_sensitivity("warzone", custom_file=str(cod))["sensitivity"] == pytest.approx(5.5)
    svc.write_sensitivity("warzone", 7.25, custom_file=str(cod))
    assert svc.read_sensitivity("warzone", custom_file=str(cod))["sensitivity"] == pytest.approx(7.25)

    # Minecraft options.txt (raw 0.0..1.0 scale matching Converter)
    mc = tmp_path / "options.txt"
    mc.write_text("fov:0.5\nmouseSensitivity:0.5\n", encoding="utf-8")
    assert svc.read_sensitivity("minecraft", custom_file=str(mc))["sensitivity"] == pytest.approx(0.5)
    svc.write_sensitivity("minecraft", 0.375, custom_file=str(mc))
    assert svc.read_sensitivity("minecraft", custom_file=str(mc))["sensitivity"] == pytest.approx(0.375)

    # Escape from Tarkov Control.ini (JSON)
    eft = tmp_path / "Control.ini"
    eft.write_text(json.dumps({"MouseSensitivity": 0.42, "MouseAimingSensitivity": 0.35}), encoding="utf-8")
    assert svc.read_sensitivity("tarkov", custom_file=str(eft))["sensitivity"] == pytest.approx(0.42)
    svc.write_sensitivity("tarkov", 0.55, custom_file=str(eft))
    assert svc.read_sensitivity("tarkov", custom_file=str(eft))["sensitivity"] == pytest.approx(0.55)


def test_cloud_only_game_reports_clear_reason_and_autoexec_install(tmp_path: Path) -> None:
    svc = _make_svc(tmp_path)
    with pytest.raises(ValueError, match="облаке Riot"):
        svc.read_sensitivity("valorant")

    cs2_cfg_dir = tmp_path / "csgo_cfg"
    cs2_cfg_dir.mkdir()
    existing = cs2_cfg_dir / "autoexec.cfg"
    existing.write_text("// old autoexec\n", encoding="utf-8")

    res = svc.install_cs2_autoexec("sensitivity 1.33\nhost_writeconfig\n", custom_dir=str(cs2_cfg_dir))
    assert Path(res["file"]).read_text(encoding="utf-8").startswith("sensitivity 1.33")
    assert res["has_backup"] is True
    assert res["launch_option"] == "+exec autoexec.cfg"

    svc.restore_sensitivity("cs2_autoexec")
    assert existing.read_text(encoding="utf-8") == "// old autoexec\n"
