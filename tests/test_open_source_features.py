"""Tests for new open-source features: Unified Rollback Center, PC Checklist, Shader Cache Cleaner, Real FPS Log Comparator, and Security Hardening."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.disk_analyzer import clean_shader_caches, scan_shader_caches
from app.core.fps_benchmark import compare_fps_logs, parse_fps_log
from app.core.game_optimizer import GameAutoOptimizer
from app.core.network_boost import apply_dns_provider
from app.core.system_checklist import run_system_checklist
from app.core.tweaks_engine import WindowsTweaksEngine
from app.storage.store import LocalStore
from tests.test_tweaks import InMemoryRegistry


def test_unified_rollback_center_lists_and_reverts_tweaks_and_game_backups(tmp_path: Path) -> None:
    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(
        registry=reg,
        admin_override=True,
        enable_live_hooks=False,
    )
    opt = GameAutoOptimizer(backup_root=tmp_path / "opt_bak")
    bridge = AppBridge(
        store=LocalStore(data_dir=tmp_path / "store"),
        tweaks_engine=engine,
        game_optimizer=opt,
    )
    try:
        # Apply a tweak + optimize a mock game config file
        bridge.set_tweak({"id": "mouse_no_accel", "enabled": True})
        cfg_file = tmp_path / "GameUserSettings.ini"
        original_text = "[ScalabilityGroups]\nsg.ShadowQuality=3\n"
        cfg_file.write_text(original_text, encoding="utf-8")
        opt_res = bridge.auto_optimize_game({"game_id": "pubg", "profile": "esports", "custom_file": str(cfg_file)})
        assert opt_res["ok"] is True

        ov = bridge.get_rollback_overview()
        assert ov["ok"] is True
        data = ov["data"]
        assert data["total_active_tweaks"] >= 1
        assert data["total_game_backups"] == 1
        assert data["game_opt_backups"][0]["game_id"] == "pubg"

        # Rollback everything in 1 call
        rb_all = bridge.rollback_all()
        assert rb_all["ok"] is True
        assert rb_all["data"]["restored_games"] == 1
        assert rb_all["data"]["reverted_tweaks"] >= 1
        assert cfg_file.read_text(encoding="utf-8") == original_text
        assert rb_all["data"]["overview"]["total_game_backups"] == 0
    finally:
        bridge.shutdown()


def test_system_checklist_detects_xmp_hz_mouse_and_overlays() -> None:
    fake_hw = {
        "ram": {
            "total_gb": 16.0,
            "channel_mode": "Dual Channel",
            "speed_mhz": 2133,
            "memory_type": "DDR4",
            "xmp_likely_disabled": True,
        }
    }
    reg_vals = {
        ("HKCU", r"Control Panel\Mouse", "MouseSpeed"): "1",
        ("HKCU", r"Control Panel\Mouse", "MouseSensitivity"): "12",
        ("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled"): 0,
        ("HKCU", r"System\GameConfigStore", "GameDVR_Enabled"): 1,
        ("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode"): 2,
        ("HKLM", r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity", "Enabled"): 1,
    }
    res = run_system_checklist(
        hardware_profile=fake_hw,
        reg_reader=lambda h, k, v: reg_vals.get((h, k, v)),
        process_lister=lambda: {"overwolf.exe", "discord.exe"},
        display_info={"width": 1920, "height": 1080, "current_hz": 60, "max_hz": 144},
    )
    assert res["total"] == 7
    by_id = {c["id"]: c for c in res["checks"]}
    assert by_id["ram_channel"]["status"] == "warn"
    assert by_id["monitor_hz"]["status"] == "warn"
    assert by_id["mouse_precision"]["status"] == "warn"
    assert by_id["game_mode_dvr"]["status"] == "warn"
    assert by_id["hags"]["status"] == "ok"
    assert by_id["vbs_hvci"]["status"] == "info"
    assert by_id["overlays"]["status"] == "warn"
    assert res["warn_count"] == 5


def test_shader_cache_scan_and_clean(tmp_path: Path) -> None:
    nv_dir = tmp_path / "nv_cache"
    amd_dir = tmp_path / "amd_cache"
    nv_dir.mkdir()
    amd_dir.mkdir()
    (nv_dir / "shader1.bin").write_bytes(b"A" * 1024 * 512)
    (amd_dir / "shader2.bin").write_bytes(b"B" * 1024 * 256)

    groups = [
        {"id": "nvidia", "name": "NVIDIA Shader Cache", "description": "test", "paths": [nv_dir]},
        {"id": "amd", "name": "AMD Shader Cache", "description": "test", "paths": [amd_dir]},
    ]
    scan = scan_shader_caches(cache_groups=groups)
    assert scan["total_files"] == 2
    assert scan["total_bytes"] == 1024 * 768

    cleaned = clean_shader_caches(["nvidia"], cache_groups=groups)
    assert cleaned["removed_items"] == 1
    assert not (nv_dir / "shader1.bin").exists()
    assert (amd_dir / "shader2.bin").exists()
    assert cleaned["scan"]["total_files"] == 1


def test_real_fps_log_parser_and_before_after_comparator() -> None:
    presentmon_before = (
        "Application,MsBetweenPresents\n"
        + "\n".join(["cs2.exe,10.0"] * 80 + ["cs2.exe,25.0"] * 15 + ["cs2.exe,50.0"] * 5)
    )
    capframex_after = json.dumps(
        {
            "Runs": [
                {
                    "CaptureData": {
                        "MsBetweenPresents": [6.5] * 95 + [12.0] * 5,
                    }
                }
            ]
        }
    )

    p_before = parse_fps_log(presentmon_before, filename="before.csv")
    assert p_before["format"] == "PresentMon CSV"
    assert p_before["sample_count"] == 100
    assert p_before["stutter_count"] == 5

    cmp = compare_fps_logs(presentmon_before, capframex_after)
    assert cmp["after"]["format"] == "CapFrameX JSON"
    assert cmp["delta"]["avg_fps_diff"] > 50.0
    assert cmp["delta"]["p1_low_diff"] > 50.0
    assert cmp["delta"]["stutter_diff"] == -5
    assert cmp["delta"]["verdict"] == "improved"

    with pytest.raises(ValueError):
        parse_fps_log("not a valid fps log at all")


def test_security_hardening_and_open_source_files() -> None:
    # DNS switcher rejects unsafe adapter names containing control/quote chars
    with pytest.raises(ValueError):
        apply_dns_provider(
            "cloudflare",
            is_admin=True,
            adapter_fn=lambda: {"interface": 'Ethernet" & calc.exe'},
        )

    # Open-source compliance files exist
    assert (CONFIG.base_dir / "LICENSE").is_file()
    assert "MIT License" in (CONFIG.base_dir / "LICENSE").read_text(encoding="utf-8")
    assert (CONFIG.base_dir / "SECURITY.md").is_file()
    assert (CONFIG.base_dir / "CONTRIBUTING.md").is_file()
    assert (CONFIG.base_dir / "README.md").is_file()
