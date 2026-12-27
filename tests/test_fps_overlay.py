"""Tests for the built-in anti-cheat-safe transparent FPS Counter, ETW telemetry, and GDI+ OSD Overlay."""

from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

from app.api.bridge import AppBridge
from app.core.fps_benchmark import compare_fps_logs, parse_fps_log
from app.core.fps_overlay import (
    FpsOverlayConfig,
    _is_likely_game_process,
    build_osd_lines,
    list_attachable_windows,
    normalize_target_process,
    resolve_osd_palette,
)
from app.core.fps_telemetry import (
    FpsTelemetryEngine,
    compute_fps_metrics,
    export_presentmon_csv,
    get_fullscreen_compatibility,
)
from app.storage.store import LocalStore


def test_compute_fps_metrics_and_lows() -> None:
    # 990 frames at ~6.944ms (144 FPS) + 10 slow frames at 25ms (40 FPS) -> 1% Low = 40 FPS
    frames = [6.944] * 990 + [25.0] * 10
    m = compute_fps_metrics(frames)
    assert m["sample_count"] == 1000
    assert 130.0 <= m["avg_fps"] <= 145.0
    assert abs(m["p1_low_fps"] - 40.0) < 0.5
    assert abs(m["p01_low_fps"] - 40.0) < 0.5
    assert abs(m["min_fps"] - 40.0) < 0.5
    assert abs(m["max_fps"] - 144.0) < 0.5
    assert m["frametime_ms"] == 25.0

    # Empty & out-of-range values handled gracefully
    empty = compute_fps_metrics([0.0, -5.0, 9999.0])
    assert empty["fps"] == 0.0
    assert empty["sample_count"] == 0


def test_presentmon_csv_export_integrates_with_before_after_comparator() -> None:
    before_csv = export_presentmon_csv([10.0] * 120, app_name="cs2.exe")
    after_csv = export_presentmon_csv([6.944] * 120, app_name="cs2.exe")

    parsed = parse_fps_log(after_csv, filename="cs2.csv")
    assert parsed["format"] == "PresentMon CSV"
    assert abs(parsed["avg_fps"] - 144.0) < 0.5

    cmp = compare_fps_logs(before_csv, after_csv, before_name="До", after_name="После")
    assert cmp["delta"]["verdict"] == "improved"
    assert cmp["delta"]["avg_fps_diff"] > 40.0


def test_fps_overlay_transparent_defaults_migration_and_rich_hardware_lines() -> None:
    # Default config is pure transparent text bound to games (never hangs on desktop)
    default_cfg = FpsOverlayConfig()
    assert default_cfg.preset == "default"
    assert default_cfg.attach_mode == "games"
    assert default_cfg.target_process == ""
    assert default_cfg.auto_start is False
    assert default_cfg.show_bg is False
    assert default_cfg.show_graph is False
    assert default_cfg.show_gpu_extra is True

    # Target process normalization & game detection
    assert normalize_target_process("cs2") == "cs2.exe"
    assert normalize_target_process(r"C:\Games\ELDEN RING\eldenring.exe") == "eldenring.exe"
    assert _is_likely_game_process("cs2.exe", "", "sdl_app") is True
    assert _is_likely_game_process("game-win64-shipping.exe", "", "unrealwindow") is True
    assert _is_likely_game_process("witcher3.exe", r"d:\steamlibrary\steamapps\common\witcher 3\bin\witcher3.exe", "w2viewportclass") is True
    assert _is_likely_game_process("custom3d.exe", "", "mygamewnd", has_3d_etw=True) is True
    assert _is_likely_game_process("chrome.exe", "", "chrome_widgetwin_1", has_3d_etw=True) is False
    assert _is_likely_game_process("explorer.exe", "", "progman", has_3d_etw=True) is False
    assert _is_likely_game_process("discord.exe", "", "chrome_widgetwin_1", has_3d_etw=True) is False

    # Legacy v1 config with opaque box + old theme migrates cleanly to transparent default
    migrated = FpsOverlayConfig.from_payload(
        {
            "preset": "afterburner",
            "show_bg": True,
            "show_graph": True,
            "layout": "compact",
            "position": "bottom_right",
            "scale": 9.9,
            "opacity": 12,
            "refresh_ms": 50,
            "hotkey_toggle": "shift + alt + f",
        }
    )
    assert migrated.preset == "default"
    assert migrated.show_bg is False
    assert migrated.show_graph is False
    assert migrated.layout == "compact"
    assert migrated.position == "bottom_right"
    assert migrated.scale == 1.8
    assert migrated.opacity == 80
    assert migrated.refresh_ms == 250
    assert migrated.hotkey_toggle == "Shift+Alt+F"

    # Rich hardware lines: GPU temp/load/clock/power, GPU+ fan/RPM/voltage, VRAM total+MHz, CPU max-core+GHz, RAM %, DISK
    full_cfg = FpsOverlayConfig(layout="vertical", show_clock=True, show_disk=True, show_process=True)
    snap = {
        "fps": 240.2,
        "frametime_ms": 4.16,
        "p1_low_fps": 182.4,
        "p01_low_fps": 145.0,
        "api_name": "DXGI",
        "process_name": "cs2.exe",
        "gpu_temp_c": 64.0,
        "gpu_load_pct": 94.0,
        "gpu_clock_mhz": 2650,
        "gpu_mem_clock_mhz": 2000,
        "gpu_power_w": 165.4,
        "gpu_fan_pct": 48,
        "gpu_fan_rpm": 1420,
        "gpu_voltage_mv": 1050,
        "vram_used_mb": 4120.0,
        "vram_total_mb": 8192.0,
        "cpu_load_pct": 47.0,
        "cpu_max_core_pct": 82.0,
        "cpu_clock_mhz": 4600,
        "ram_used_gb": 13.4,
        "ram_total_gb": 32.0,
        "ram_pct": 42.0,
        "disk_load_pct": 5.0,
        "recording": True,
        "record_duration_sec": 12.3,
        "record_samples": 1800,
        "clock_str": "12:00:00",
    }
    lines = build_osd_lines(full_cfg, snap)
    by_label = {lbl: val for lbl, val, _ in lines}
    assert "● REC" in by_label
    assert by_label["APP"] == "cs2"
    assert by_label["DXGI"] == "240 FPS"
    assert by_label["FT"] == "4.2 ms"
    assert by_label["1%/0.1%"] == "182 / 145"
    assert "64°C" in by_label["GPU"] and "94%" in by_label["GPU"] and "165W" in by_label["GPU"]
    assert "Fan 48%" in by_label["GPU+"] and "1420" in by_label["GPU+"] and "1.05V" in by_label["GPU+"]
    assert "4120/8192 MB" in by_label["VRAM"] and "2000MHz" in by_label["VRAM"]
    assert "47%" in by_label["CPU"] and "max 82%" in by_label["CPU"] and "4.60GHz" in by_label["CPU"]
    assert "13.4/32 GB (42%)" == by_label["RAM"]
    assert by_label["DISK"] == "5%"
    assert by_label["TIME"] == "12:00:00"

    # Single clean palette
    pal = resolve_osd_palette(full_cfg)
    assert "fps" in pal and "gpu" in pal and "cpu" in pal and "ram" in pal


def test_dwm_timing_info_packing_and_fullscreen_compat() -> None:
    if sys.platform == "win32":
        from app.core.fps_telemetry import _DWM_TIMING_INFO

        # Official packed Windows DWM_TIMING_INFO structure size is exactly 292 bytes
        assert ctypes.sizeof(_DWM_TIMING_INFO) == 292
    compat = get_fullscreen_compatibility()
    assert isinstance(compat["fso_disabled_globally"], bool)
    assert isinstance(compat["exclusive_fullscreen_active"], bool)


def test_fps_overlay_persistence_in_store_and_workspace_backup(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path)
    updated = store.update_fps_overlay_config(
        {"layout": "horizontal", "show_bg": True, "show_disk": True, "scale": 1.25}
    )
    assert updated["preset"] == "default"
    assert updated["layout"] == "horizontal"
    assert updated["show_bg"] is True
    assert updated["show_disk"] is True
    assert updated["scale"] == 1.25

    # Reload from disk
    reloaded = LocalStore(data_dir=tmp_path).get_fps_overlay_config()
    assert reloaded["preset"] == "default"
    assert reloaded["layout"] == "horizontal"
    assert reloaded["show_bg"] is True
    assert reloaded["show_disk"] is True

    # Portable .gameedit workspace round-trip
    bundle = store.export_workspace_json()
    store2 = LocalStore(data_dir=tmp_path / "pc2")
    store2.import_workspace_json(bundle)
    assert store2.get_fps_overlay_config()["layout"] == "horizontal"
    assert store2.get_fps_overlay_config()["scale"] == 1.25


def test_bridge_fps_overlay_and_recording_lifecycle(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True
        assert "fps_overlay" in boot["data"]
        assert boot["data"]["fps_overlay"]["active"] is False
        assert "fullscreen_compat" in boot["data"]["fps_overlay"]

        upd = bridge.update_fps_overlay({"position": "top_right", "refresh_ms": 250, "show_disk": True})
        assert upd["ok"] is True
        assert upd["data"]["config"]["preset"] == "default"
        assert upd["data"]["config"]["position"] == "top_right"
        assert upd["data"]["config"]["show_disk"] is True

        if sys.platform == "win32":
            st = bridge.start_fps_overlay()
            assert st["ok"] is True
            assert st["data"]["active"] is True
            assert st["data"]["telemetry_running"] is True

            rec_start = bridge.start_fps_recording()
            assert rec_start["ok"] is True
            assert rec_start["data"]["recording"] is True

            # Inject deterministic frametimes directly into active recording buffer to verify export
            eng: FpsTelemetryEngine = bridge._fps_overlay.telemetry
            with eng._lock:
                eng._record_app = "valorant.exe"
                eng._record_frames.extend([4.0] * 30)

            rec_stop = bridge.stop_fps_recording()
            assert rec_stop["ok"] is True
            assert rec_stop["data"]["captured"] is True
            assert rec_stop["data"]["summary"]["avg_fps"] > 200.0
            assert "MsBetweenPresents" in rec_stop["data"]["csv"]

            time.sleep(0.15)
            stopped = bridge.stop_fps_overlay()
            assert stopped["ok"] is True
            assert stopped["data"]["active"] is False

            apps = list_attachable_windows()
            assert isinstance(apps, list)
    finally:
        bridge.shutdown()


def test_bridge_fps_overlay_auto_start_on_init(tmp_path: Path) -> None:
    if sys.platform != "win32":
        return
    store = LocalStore(data_dir=tmp_path)
    store.update_fps_overlay_config({"auto_start": True, "attach_mode": "app", "target_process": "cs2"})
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        st = bridge.get_fps_overlay_state()
        assert st["ok"] is True
        assert st["data"]["active"] is True
        assert st["data"]["config"]["auto_start"] is True
        assert st["data"]["config"]["attach_mode"] == "app"
        assert st["data"]["config"]["target_process"] == "cs2.exe"
        # Not hanging visibly on desktop while cs2.exe isn't focused
        assert st["data"]["visible_now"] is False
    finally:
        bridge.shutdown()


def test_fullscreen_compatibility_reports_blockers_list() -> None:
    from app.core.fps_telemetry import get_fullscreen_compatibility

    compat = get_fullscreen_compatibility()
    assert isinstance(compat["fso_disabled_globally"], bool)
    assert isinstance(compat["blockers"], list)
    assert isinstance(compat["exclusive_fullscreen_active"], bool)
    assert isinstance(compat["notification_state"], int)
    assert compat["fso_disabled_globally"] == bool(compat["blockers"])


def test_rtss_osd_formatting_graph_packing_and_backend_config(tmp_path: Path) -> None:
    import struct
    from app.core.fps_overlay import FpsOverlayManager, OSD_PALETTE
    from app.core.rtss_osd import (
        RTSS_GRAPH_SIGNATURE,
        encode_rtss_bytes,
        format_rtss_osd_text,
        get_rtss_status,
        pack_rtss_graph_object,
    )

    # RTSS-only backend: all legacy/invalid values normalize to "rtss", "monitor" migrates to "games"
    assert FpsOverlayConfig().render_backend == "rtss"
    assert FpsOverlayConfig.from_payload({"render_backend": "rtss"}).render_backend == "rtss"
    assert FpsOverlayConfig.from_payload({"render_backend": "native"}).render_backend == "rtss"
    assert FpsOverlayConfig.from_payload({"render_backend": "auto"}).render_backend == "rtss"
    assert FpsOverlayConfig.from_payload({"attach_mode": "monitor"}).attach_mode == "games"

    store = LocalStore(data_dir=tmp_path)
    saved = store.update_fps_overlay_config({"render_backend": "native"})
    assert saved["render_backend"] == "rtss"
    assert LocalStore(data_dir=tmp_path).get_fps_overlay_config()["render_backend"] == "rtss"

    # Rich RTSS v2.11+ hypertext formatting (vertical + sticky corner + scale + graph + CP1252)
    lines = [
        ("● REC", "5.2s (300)", "spike"),
        ("DX11", "165 FPS", "fps"),
        ("GPU", "62°C 95%", "gpu"),
        ("CPU", "44%", "cpu"),
    ]
    vert = format_rtss_osd_text(
        lines,
        OSD_PALETTE,
        layout="vertical",
        position="bottom_right",
        scale=1.25,
        use_format_tags=True,
        use_sticky_position=True,
        embed_graph_offset=0,
    )
    assert vert.startswith("<P8><L0>")
    assert "<C0=F59E0B>" in vert
    assert "<S0=125>" in vert and "<S0>" in vert and "<S>" in vert
    assert "* REC" in vert  # bullet safely converted for ANSI bitmap font
    assert "62°C 95%" in vert
    assert "<OBJ=00000000>" in vert

    encoded = encode_rtss_bytes(vert, 4096)
    assert encoded.endswith(b"\x00")
    assert b"62\xb0C" in encoded  # CP1252 degree sign

    # Horizontal & plain fallback
    horiz = format_rtss_osd_text(lines, OSD_PALETTE, layout="horizontal", use_sticky_position=False)
    assert "<P" not in horiz and " | " in horiz
    plain = format_rtss_osd_text(lines, OSD_PALETTE, layout="vertical", use_format_tags=False)
    assert "<C" not in plain and "165 FPS" in plain

    # Embedded frametime graph binary packing
    graph_blob = pack_rtss_graph_object([6.2, 7.1, 6.8, 12.5])
    assert len(graph_blob) == 36 + 4 * 4
    sig, total_sz, w, h, margin, flags, flt_min, flt_max, cnt = struct.unpack("<IIiiiIffI", graph_blob[:36])
    assert sig == RTSS_GRAPH_SIGNATURE
    assert total_sz == len(graph_blob)
    assert w < 0 and h < 0 and cnt == 4 and flt_min == 0.0 and flt_max >= 35.0
    assert pack_rtss_graph_object([6.0]) == b""

    # RTSS app telemetry merge enriches DWM/idle snapshots without overriding active ETW FPS
    merged_idle = FpsOverlayManager._merge_rtss_telemetry(
        {"fps": 0.0, "frametime_ms": 0.0, "source_mode": "dwm", "api_name": "IDLE", "process_name": ""},
        {"fps": 144.0, "frametime_ms": 6.94, "api_name": "DX11", "process_name": "TslGame.exe"},
    )
    assert merged_idle["fps"] == 144.0
    assert merged_idle["api_name"] == "DX11"
    assert merged_idle["process_name"] == "TslGame.exe"
    assert merged_idle["source_mode"] == "rtss"

    merged_etw = FpsOverlayManager._merge_rtss_telemetry(
        {"fps": 142.5, "frametime_ms": 7.01, "source_mode": "etw", "api_name": "DXGI", "process_name": "TslGame.exe"},
        {"fps": 144.0, "frametime_ms": 6.94, "api_name": "DX11", "process_name": "TslGame.exe"},
    )
    assert merged_etw["fps"] == 142.5
    assert merged_etw["source_mode"] == "etw"

    # Status contract & RTSS VPN exclusion / PUBG DX11 profile definitions
    from app.core.rtss_osd import RTSS_EXCLUDED_NON_GAME_EXES, RTSS_GAME_PROFILE_OVERRIDES

    st = get_rtss_status()
    assert isinstance(st["installed"], bool)
    assert isinstance(st["running"], bool)
    assert "Hiddify.exe" in RTSS_EXCLUDED_NON_GAME_EXES
    assert "Happ.exe" in RTSS_EXCLUDED_NON_GAME_EXES
    assert "TslGame.exe" in RTSS_GAME_PROFILE_OVERRIDES
    assert "[RendererDirect3D10]" in RTSS_GAME_PROFILE_OVERRIDES["TslGame.exe"]
    assert _is_likely_game_process("hiddify.exe", "", "flutterview", has_3d_etw=True) is False


def test_standalone_fps_module_and_ads_service(tmp_path: Path) -> None:
    opened_urls: list[str] = []
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), open_browser=lambda u: opened_urls.append(u) or True)
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True
        mod_ids = [m["id"] for m in boot["data"]["modules"]]
        assert "fps_overlay" in mod_ids
        assert mod_ids.index("fps_overlay") == mod_ids.index("windows_tweaks") + 1

        ads = boot["data"]["ads"]
        assert ads["enabled"] is True
        assert "sidebar_compact" in ads["slots"]
        assert "main_leaderboard" in ads["slots"]
        assert "tools_banner" in ads["slots"]

        res = bridge.open_ad_url({"slot_id": "sidebar_compact"})
        assert res["ok"] is True
        assert res["data"]["opened"] is True
        assert opened_urls and opened_urls[0].startswith("https://")

        bad = bridge.open_ad_url({"slot_id": "nonexistent_slot"})
        assert bad["ok"] is False
    finally:
        bridge.shutdown()



