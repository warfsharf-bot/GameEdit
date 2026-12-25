"""Unit tests for real hardware profiler, SMBIOS RAM/timing diagnostics, and per-PC game recommendations."""

from __future__ import annotations

from pathlib import Path

from app.api.bridge import AppBridge
from app.core.game_optimizer import GameAutoOptimizer
from app.core.hardware_profiler import (
    GAME_HARDWARE_PROFILES,
    HardwareProfilerService,
    build_hardware_profile,
    recommend_for_game,
)
from app.storage.store import LocalStore


def test_ryzen_5500_rx580_4gb_mixed_2dpc_ram_profile_and_recommendations() -> None:
    hw = build_hardware_profile(
        smbios={
            "bios": {"vendor": "AMI", "version": "FG", "date": "10/29/2025"},
            "motherboard": {"manufacturer": "Gigabyte", "product": "B550M AORUS ELITE"},
            "cpu": {"socket_name": "AMD Ryzen 5 5500", "cores": 6, "threads": 12, "max_mhz": 4250, "current_mhz": 4600},
            "caches_kb": {"l1": 384, "l2": 3072, "l3": 16384},
            "total_slots": 4,
            "ram_sticks": [
                {"locator": "DIMM 0", "bank": "P0 CHANNEL A", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5143TB2-CTD"},
                {"locator": "DIMM 1", "bank": "P0 CHANNEL A", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5244CB0-CRC"},
                {"locator": "DIMM 0", "bank": "P0 CHANNEL B", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5244CB0-CRC"},
                {"locator": "DIMM 1", "bank": "P0 CHANNEL B", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5143TB2-CTD"},
            ],
        },
        cpu_reg={"name": "AMD Ryzen 5 5500", "mhz": 4591, "logical_threads": 12},
        gpus=[{"name": "Radeon RX 580 Series", "vendor": "AMD", "vram_gb": 4.0, "driver_version": "31.0.21927.6001", "is_integrated": False}],
        mem_status={"total_gb": 15.9, "avail_gb": 4.2, "used_pct": 74},
        timer_info={"current_ms": 1.0, "min_ms": 15.62, "max_ms": 0.5},
        display_info={"width": 1920, "height": 1080, "current_hz": 144, "max_hz": 144},
    )

    assert hw["summary"]["bottleneck"] == "vram"
    assert hw["ram"]["channel_mode"] == "dual"
    assert hw["ram"]["is_2dpc"] is True
    assert hw["ram"]["mixed_modules"] is True
    rec_ids = {r["id"] for r in hw["recommendations"]}
    assert "ram_timings_mixed" in rec_ids
    assert "gpu_vram_4gb" in rec_ids
    assert "cpu_l3_cache" in rec_ids

    # Mixed 2DPC Ryzen recommendation mentions FCLK 1600 MHz 1:1
    ram_rec = next(r for r in hw["recommendations"] if r["id"] == "ram_timings_mixed")
    assert "FCLK = 1600" in ram_rec["detail"]

    # Heavy game (PUBG) on 4GB RX 580 -> recommends "low" and marks "high" as heavy
    pubg_rec = recommend_for_game(hw, "pubg")
    assert pubg_rec["recommended_profile"] == "low"
    assert pubg_rec["tier_assessments"]["low"]["fit"] == "recommended"
    assert pubg_rec["tier_assessments"]["high"]["fit"] == "heavy"

    # CS2 recommends AMD Anti-Lag (not NVIDIA Reflex) and does not falsely complain about 15.9 GB < 16 GB
    cs2_rec = recommend_for_game(hw, "cs2")
    assert any("AMD Anti-Lag" in t for t in cs2_rec["game_tips"])
    assert not any("15.9" in t for t in cs2_rec["game_tips"])


def test_single_channel_and_disabled_xmp_detection() -> None:
    hw = build_hardware_profile(
        smbios={
            "bios": {"vendor": "MSI", "version": "1.0", "date": "01/01/2024"},
            "motherboard": {"manufacturer": "MSI", "product": "PRO B660M-A"},
            "cpu": {"socket_name": "Intel Core i5-12400F", "cores": 6, "threads": 12, "max_mhz": 4400, "current_mhz": 4000},
            "caches_kb": {"l1": 480, "l2": 7680, "l3": 18432},
            "total_slots": 4,
            "ram_sticks": [
                {"locator": "DIMM_A2", "bank": "CHANNEL A", "size_mb": 16384, "size_gb": 16.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 2133, "manufacturer": "Kingston", "part_number": "KF3200C16D4"},
            ],
        },
        cpu_reg={"name": "12th Gen Intel(R) Core(TM) i5-12400F", "mhz": 2500, "logical_threads": 12},
        gpus=[{"name": "NVIDIA GeForce RTX 4060", "vendor": "NVIDIA", "vram_gb": 8.0, "driver_version": "560.94", "is_integrated": False}],
        mem_status={"total_gb": 16.0, "avail_gb": 9.0, "used_pct": 44},
        timer_info={"current_ms": 15.62, "min_ms": 15.62, "max_ms": 0.5},
        display_info={"width": 1920, "height": 1080, "current_hz": 60, "max_hz": 165},
    )

    assert hw["ram"]["channel_mode"] == "single"
    assert hw["ram"]["xmp_status"] == "disabled"
    by_id = {r["id"]: r for r in hw["recommendations"]}
    assert by_id["ram_channel"]["severity"] == "critical"
    assert by_id["ram_xmp"]["severity"] == "critical"
    assert by_id["display_hz"]["severity"] == "critical"


def test_two_sticks_in_same_channel_detected_as_misplaced() -> None:
    hw = build_hardware_profile(
        smbios={
            "bios": {},
            "motherboard": {},
            "cpu": {"cores": 8, "threads": 16, "max_mhz": 5000, "current_mhz": 5000},
            "caches_kb": {"l1": 512, "l2": 8192, "l3": 98304},
            "total_slots": 4,
            "ram_sticks": [
                {"locator": "DIMM_A1", "bank": "CHANNEL A", "size_mb": 16384, "size_gb": 16.0, "ddr_type": "DDR5", "rated_mhz": 6000, "configured_mhz": 6000, "manufacturer": "G.Skill", "part_number": "F5-6000"},
                {"locator": "DIMM_A2", "bank": "CHANNEL A", "size_mb": 16384, "size_gb": 16.0, "ddr_type": "DDR5", "rated_mhz": 6000, "configured_mhz": 6000, "manufacturer": "G.Skill", "part_number": "F5-6000"},
            ],
        },
        cpu_reg={"name": "AMD Ryzen 7 7800X3D", "mhz": 5000, "logical_threads": 16},
        gpus=[{"name": "NVIDIA GeForce RTX 4080", "vendor": "NVIDIA", "vram_gb": 16.0, "driver_version": "565.00", "is_integrated": False}],
        mem_status={"total_gb": 32.0, "avail_gb": 22.0, "used_pct": 31},
        timer_info={"current_ms": 0.5, "min_ms": 15.62, "max_ms": 0.5},
        display_info={"width": 2560, "height": 1440, "current_hz": 240, "max_hz": 240},
    )

    assert hw["ram"]["channel_mode"] == "single_misplaced"
    assert any(r["id"] == "ram_channel" and r["severity"] == "critical" for r in hw["recommendations"])
    cs2_rec = recommend_for_game(hw, "cs2")
    assert cs2_rec["tier_assessments"]["low"]["fit"] == "overkill"
    assert cs2_rec["recommended_profile"] == "esports"


def test_bridge_exposes_hardware_profile_and_per_pc_optimizer_tags(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(store=store)
    try:
        hw_res = bridge.get_hardware_profile({"force_refresh": True})
        assert hw_res["ok"] is True
        assert "cpu" in hw_res["data"]
        assert "gpu" in hw_res["data"]
        assert "ram" in hw_res["data"]
        assert isinstance(hw_res["data"]["recommendations"], list)

        opt_res = bridge.get_game_opt_status({"game_id": "cs2"})
        assert opt_res["ok"] is True
        st = opt_res["data"]
        assert "hardware" in st
        assert "hardware_recommendation" in st
        assert st["hardware_recommendation"]["recommended_profile"] in {"low", "medium", "high", "esports"}
        # Ensure fake hardcoded "+35-55% FPS" tags are replaced by honest per-PC assessments
        for p in st["profiles"]:
            assert "+35–55% FPS" not in p["profit_tag"]
            assert "+18–30% FPS" not in p["profit_tag"]
            assert p["tier_fit"] in {"recommended", "good", "heavy", "overkill"}
        assert any(p["recommended"] for p in st["profiles"])
    finally:
        bridge.shutdown()


def test_all_15_games_have_hardware_demand_profile() -> None:
    from app.core.game_optimizer import GAME_OPT_SPECS

    for gid in GAME_OPT_SPECS:
        assert gid in GAME_HARDWARE_PROFILES


def test_upgrade_advisor_prioritizes_gpu_and_am4_cpu_for_rx580_ryzen_5500(tmp_path: Path) -> None:
    from app.core.hardware_profiler import detect_platform_socket, suggest_upgrades_for_game

    hw = build_hardware_profile(
        smbios={
            "bios": {"vendor": "AMI", "version": "FG", "date": "10/29/2025"},
            "motherboard": {"manufacturer": "Gigabyte", "product": "B550M AORUS ELITE"},
            "cpu": {"socket_name": "AMD Ryzen 5 5500", "cores": 6, "threads": 12, "max_mhz": 4250, "current_mhz": 4600},
            "caches_kb": {"l1": 384, "l2": 3072, "l3": 16384},
            "total_slots": 4,
            "ram_sticks": [
                {"locator": "DIMM 0", "bank": "P0 CHANNEL A", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5143TB2-CTD"},
                {"locator": "DIMM 1", "bank": "P0 CHANNEL A", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5244CB0-CRC"},
                {"locator": "DIMM 0", "bank": "P0 CHANNEL B", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5244CB0-CRC"},
                {"locator": "DIMM 1", "bank": "P0 CHANNEL B", "size_mb": 4096, "size_gb": 4.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "M378A5143TB2-CTD"},
            ],
        },
        cpu_reg={"name": "AMD Ryzen 5 5500", "mhz": 4591, "logical_threads": 12},
        gpus=[{"name": "Radeon RX 580 Series", "vendor": "AMD", "vram_gb": 4.0, "driver_version": "31.0.21927.6001", "is_integrated": False}],
        mem_status={"total_gb": 15.9, "avail_gb": 4.2, "used_pct": 74},
        timer_info={"current_ms": 1.0, "min_ms": 15.62, "max_ms": 0.5},
        display_info={"width": 1920, "height": 1080, "current_hz": 180, "max_hz": 200},
    )

    plat = detect_platform_socket(hw)
    assert plat["socket"] == "AM4"

    tarkov_plan = suggest_upgrades_for_game(hw, "tarkov")
    assert tarkov_plan["steps"][0]["component"] == "Видеокарта (GPU)"
    assert any("5700X3D" in opt for s in tarkov_plan["steps"] for opt in s["options"])
    assert any("32 ГБ" in opt for s in tarkov_plan["steps"] for opt in s["options"])
    assert "стопроцентного прироста" in tarkov_plan["disclaimer"].lower()

    # Bridge endpoint works end-to-end
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(store=store)
    try:
        res = bridge.get_upgrade_advisor({"game_id": "cs2"})
        assert res["ok"] is True
        assert res["data"]["game_id"] == "cs2"
        assert "steps" in res["data"]
        assert "disclaimer" in res["data"]
    finally:
        bridge.shutdown()


def test_fps_estimation_scales_with_pc_and_tracks_before_after_apply(tmp_path: Path) -> None:
    from app.core.game_optimizer import GameAutoOptimizer
    from app.core.hardware_profiler import HardwareProfilerService, estimate_fps_for_pc

    gpu_bound_hw = build_hardware_profile(
        smbios={
            "bios": {},
            "motherboard": {"manufacturer": "Gigabyte", "product": "B550M AORUS ELITE"},
            "cpu": {"socket_name": "AMD Ryzen 5 5500", "cores": 6, "threads": 12, "max_mhz": 4250, "current_mhz": 4600},
            "caches_kb": {"l1": 384, "l2": 3072, "l3": 16384},
            "total_slots": 4,
            "ram_sticks": [
                {"locator": "A2", "bank": "CHANNEL A", "size_mb": 8192, "size_gb": 8.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "A"},
                {"locator": "B2", "bank": "CHANNEL B", "size_mb": 8192, "size_gb": 8.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Samsung", "part_number": "A"},
            ],
        },
        cpu_reg={"name": "AMD Ryzen 5 5500", "mhz": 4591, "logical_threads": 12},
        gpus=[{"name": "Radeon RX 580 Series", "vendor": "AMD", "vram_gb": 4.0, "driver_version": "31.0", "is_integrated": False}],
        mem_status={"total_gb": 15.9, "avail_gb": 6.0, "used_pct": 62},
        timer_info={"current_ms": 1.0, "min_ms": 15.62, "max_ms": 0.5},
        display_info={"width": 1920, "height": 1080, "current_hz": 180, "max_hz": 180},
    )

    cpu_bound_hw = build_hardware_profile(
        smbios={
            "bios": {},
            "motherboard": {"manufacturer": "ASUS", "product": "Z790"},
            "cpu": {"socket_name": "Intel Core i5-9400F", "cores": 6, "threads": 6, "max_mhz": 4100, "current_mhz": 4100},
            "caches_kb": {"l1": 384, "l2": 1536, "l3": 9216},
            "total_slots": 2,
            "ram_sticks": [
                {"locator": "A2", "bank": "CHANNEL A", "size_mb": 16384, "size_gb": 16.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Crucial", "part_number": "B"},
                {"locator": "B2", "bank": "CHANNEL B", "size_mb": 16384, "size_gb": 16.0, "ddr_type": "DDR4", "rated_mhz": 3200, "configured_mhz": 3200, "manufacturer": "Crucial", "part_number": "B"},
            ],
        },
        cpu_reg={"name": "Intel Core i5-9400F", "mhz": 4100, "logical_threads": 6},
        gpus=[{"name": "NVIDIA GeForce RTX 4080", "vendor": "NVIDIA", "vram_gb": 16.0, "driver_version": "566.0", "is_integrated": False}],
        mem_status={"total_gb": 32.0, "avail_gb": 22.0, "used_pct": 31},
        timer_info={"current_ms": 0.5, "min_ms": 15.62, "max_ms": 0.5},
        display_info={"width": 1920, "height": 1080, "current_hz": 240, "max_hz": 240},
    )

    dirty_audit = {
        "has_config": True,
        "score": 35,
        "grade": "C",
        "issues_count": 3,
        "recommendations": [
            {"key": "sg.ShadowQuality", "label": "Качество теней", "current": "Ультра", "recommended": "Низкое (0)", "severity": "critical", "impact": "FPS++", "fps_min": 10, "fps_max": 20},
            {"key": "sg.PostProcessQuality", "label": "Постобработка", "current": "Ультра", "recommended": "Низкое (0)", "severity": "warn", "impact": "Видимость", "fps_min": 5, "fps_max": 10},
            {"key": "sg.EffectsQuality", "label": "Качество эффектов", "current": "Высокое", "recommended": "Низкое (0)", "severity": "warn", "impact": "FPS++", "fps_min": 6, "fps_max": 14},
        ],
    }
    clean_audit = {"has_config": True, "score": 100, "grade": "S", "issues_count": 0, "recommendations": []}

    gpu_est = estimate_fps_for_pc(gpu_bound_hw, "pubg", profile="low", before_audit=dirty_audit, after_audit=clean_audit, applied=True)
    cpu_est = estimate_fps_for_pc(cpu_bound_hw, "pubg", profile="low", before_audit=dirty_audit, after_audit=clean_audit, applied=True)

    # GPU-bound PC benefits more (%) from lowering GPU settings than a CPU-bound RTX 4080 PC
    assert gpu_est["delta_pct"] > cpu_est["delta_pct"]
    assert gpu_est["delta_fps"] > 0
    assert gpu_est["after_avg_fps"] < cpu_est["after_avg_fps"]
    assert gpu_est["fixed_count"] == 3

    # Already optimal config yields zero gain
    zero_est = estimate_fps_for_pc(gpu_bound_hw, "pubg", profile="low", before_audit=clean_audit, after_audit=clean_audit, applied=True)
    assert zero_est["delta_fps"] == 0
    assert zero_est["delta_pct"] == 0

    # End-to-end apply() captures before->after diff, persists last_apply_report, and restore() clears it
    cfg_dir = tmp_path / "pubg_cfg"
    cfg_dir.mkdir()
    ini = cfg_dir / "GameUserSettings.ini"
    ini.write_text(
        "[/Script/TslGame.TslGameUserSettings]\n"
        "bUseVSync=True\n"
        "[ScalabilityGroups]\n"
        "sg.ShadowQuality=3\n"
        "sg.PostProcessQuality=3\n"
        "sg.EffectsQuality=3\n"
        "sg.FoliageQuality=3\n"
        "sg.ShadingQuality=3\n",
        encoding="utf-8",
    )

    class _StubProfiler(HardwareProfilerService):
        def get_profile(self, *, force_refresh: bool = False) -> dict:
            return gpu_bound_hw

    opt = GameAutoOptimizer(
        backup_root=tmp_path / "backups",
        paths_file=tmp_path / "paths.json",
        hardware_profiler=_StubProfiler(),
    )
    opt.set_custom_config_dir("pubg", str(cfg_dir))
    res = opt.apply("pubg", profile="low")
    report = res["fps_report"]
    assert report["applied"] is True
    assert report["delta_fps"] > 0
    assert report["score_before"] < report["score_after"]
    assert report["fixed_count"] >= 4
    assert res["status"]["last_apply_report"]["delta_fps"] == report["delta_fps"]

    restored = opt.restore("pubg")
    assert restored["status"]["last_apply_report"] is None
