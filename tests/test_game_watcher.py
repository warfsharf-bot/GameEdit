"""Unit tests for Game Watcher process detection, per-game rules, and bridge integration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.api.bridge import AppBridge
from app.core.game_watcher import GameWatcherService, sanitize_watcher_config
from app.storage.store import LocalStore


def test_watcher_sanitization_and_transitions() -> None:
    cfg = sanitize_watcher_config(
        {
            "enabled": True,
            "poll_interval_sec": 0.2,  # clamped to >= 1.5
            "rules": {
                "cs2": {"enabled": True, "crosshair_id": "ch1", "auto_overlay": True},
                "invalid_game_xyz": {"enabled": True, "auto_overlay": True},
            },
        }
    )
    assert cfg["poll_interval_sec"] == 1.5
    assert "cs2" in cfg["rules"]
    assert "invalid_game_xyz" not in cfg["rules"]

    procs: set[str] = set()
    events: list[tuple[str, str, Any]] = []

    watcher = GameWatcherService(
        initial_config=cfg,
        on_game_entered=lambda gid, rule: (events.append(("enter", gid, rule)) or f"Entered {gid}"),
        on_game_exited=lambda gid, stop_ov: (events.append(("exit", gid, stop_ov)) or f"Exited {gid}"),
        process_lister=lambda: set(procs),
    )

    # Idle scan
    st0 = watcher.scan_once()
    assert st0["active_game"] is None
    assert events == []

    # Game launches
    procs.add("cs2.exe")
    st1 = watcher.scan_once()
    assert st1["active_game"] == "cs2"
    assert st1["running_games"] == ["cs2"]
    assert len(events) == 1
    assert events[0][0] == "enter" and events[0][1] == "cs2"

    # Second scan while still running does NOT double-trigger
    watcher.scan_once()
    assert len(events) == 1

    # Game exits -> triggers exit with stop_overlay=True
    procs.clear()
    st2 = watcher.scan_once()
    assert st2["active_game"] is None
    assert len(events) == 2
    assert events[1] == ("exit", "cs2", True)


def test_bridge_watcher_rules_and_auto_crosshair_switch(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(store=store)
    try:
        # Save a custom crosshair preset
        ch = bridge.save_crosshair(
            {
                "name": "CS2 Green Dot",
                "settings": {"length": 2, "thickness": 1.5, "gap": -3, "dot": True, "dotSize": 2},
            }
        )
        assert ch["ok"] is True
        ch_id = ch["data"]["id"]

        # Enable watcher & attach rule for CS2 (without launching real Win32 window in headless test)
        upd = bridge.update_watcher_config({"enabled": True, "poll_interval_sec": 2.5})
        assert upd["ok"] is True
        assert upd["data"]["config"]["enabled"] is True

        rule_res = bridge.set_watcher_rule(
            {"game_id": "cs2", "enabled": True, "crosshair_id": ch_id, "auto_overlay": False}
        )
        assert rule_res["ok"] is True
        assert rule_res["data"]["config"]["rules"]["cs2"]["crosshair_id"] == ch_id

        # Simulate CS2 launching via injected process_lister
        bridge._watcher._process_lister = lambda: {"explorer.exe", "cs2.exe"}
        scan = bridge.scan_running_games()
        assert scan["ok"] is True
        assert scan["data"]["active_game"] == "cs2"

        # Active crosshair settings should have switched to CS2 Green Dot!
        active_ch = bridge.get_crosshair_settings()["data"]
        assert active_ch["length"] == 2.0
        assert active_ch["dot"] is True

        # Delete rule
        del_res = bridge.delete_watcher_rule({"game_id": "cs2"})
        assert del_res["ok"] is True
        assert "cs2" not in del_res["data"]["config"]["rules"]

        # Bootstrap includes mouse_lab module and config_sens_support + game_watcher
        boot = bridge.get_bootstrap()["data"]
        mod_ids = [m["id"] for m in boot["modules"]]
        assert "mouse_lab" in mod_ids
        assert boot["config_sens_support"]["cs2"]["supported"] is True
        assert boot["config_sens_support"]["valorant"]["supported"] is False
    finally:
        bridge.shutdown()
