"""Unit tests for precision crosshair settings, fun randomizer, and global hotkey service."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.api.bridge import AppBridge
from app.core.crosshair_hotkeys import (
    CrosshairHotkeyService,
    crosshair_settings_to_overlay_payload,
    generate_random_crosshair,
    normalize_kb_combo,
    parse_kb_combo,
    sanitize_hotkey_config,
)
from app.core.crosshair_overlay import OverlayConfig
from app.storage.store import LocalStore


class FakeOverlay:
    """In-memory mock of CrosshairOverlayManager for deterministic hotkey state-machine tests."""

    def __init__(self) -> None:
        self.active = False
        self.config: dict[str, Any] = {}
        self.effect: dict[str, Any] = {
            "hidden": False,
            "alpha_scale": 1.0,
            "gap_delta": 0.0,
            "override_rgb": None,
        }

    def get_state(self) -> dict[str, Any]:
        return {"active": self.active, "config": dict(self.config)}

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self.active = True
        if payload:
            self.config = dict(payload)
        return self.get_state()

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.config = dict(payload)
        return self.get_state()

    def stop(self) -> dict[str, Any]:
        self.active = False
        self.clear_runtime_effect()
        return self.get_state()

    def toggle(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.stop() if self.active else self.start(payload)

    def set_runtime_effect(
        self,
        *,
        hidden: bool = False,
        alpha_scale: float = 1.0,
        gap_delta: float = 0.0,
        override_rgb: tuple[int, int, int] | None = None,
    ) -> None:
        self.effect = {
            "hidden": hidden,
            "alpha_scale": alpha_scale,
            "gap_delta": gap_delta,
            "override_rgb": override_rgb,
        }

    def clear_runtime_effect(self) -> None:
        self.set_runtime_effect()


def test_precision_crosshair_settings_and_randomizer(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path)
    saved = store.save_crosshair(
        name="Precision X-Ring",
        settings={
            "length": 3.4,
            "thickness": 1.2,
            "gap": -1.5,
            "outline": True,
            "outlineThickness": 1.8,
            "outlineColor": "#112233",
            "dot": True,
            "dotSize": 2.4,
            "tStyle": False,
            "rotation": 45,
            "ring": True,
            "ringRadius": 14.5,
            "ringThickness": 1.5,
            "alpha": 230,
            "colorIdx": 0,
            "customColor": "#ff00aa",
        },
    )
    st = saved["settings"]
    assert st["customColor"] == "#ff00aa"
    assert st["outlineColor"] == "#112233"
    assert st["dotSize"] == 2.4
    assert st["rotation"] == 45.0
    assert st["ring"] is True
    assert st["ringRadius"] == 14.5

    payload = crosshair_settings_to_overlay_payload(st)
    cfg = OverlayConfig.from_payload(payload)
    assert (cfg.r, cfg.g, cfg.b) == (255, 0, 170)
    assert (cfg.outline_r, cfg.outline_g, cfg.outline_b) == (17, 34, 51)
    assert cfg.dot_size == 2.4
    assert cfg.rotation == 45.0
    assert cfg.ring is True

    # Both randomizer modes produce valid, in-range configs
    for mode in ("playable", "chaos"):
        for _ in range(10):
            rnd = generate_random_crosshair(mode)
            ov = OverlayConfig.from_payload(crosshair_settings_to_overlay_payload(rnd))
            assert 0.0 <= ov.length <= 20.0
            assert 0.5 <= ov.thickness <= 6.0
            assert 0.0 <= ov.rotation <= 90.0


def test_combo_normalization_and_global_hotkey_state_machine() -> None:
    assert normalize_kb_combo("alt + shift + z") == "Shift+Alt+Z"
    assert normalize_kb_combo("rmb") == "RightClick"
    assert normalize_kb_combo("ctrl+numpad1") == "Ctrl+Numpad1"
    assert parse_kb_combo("Shift+Alt+Z") == frozenset({0x10, 0x12, ord("Z")})

    overlay = FakeOverlay()
    current: dict[str, Any] = {
        "length": 4.0,
        "thickness": 1.0,
        "gap": -2.0,
        "customColor": "#22ff55",
    }

    def on_switch(new_cfg: dict[str, Any]) -> None:
        current.update(new_cfg)

    cfg = sanitize_hotkey_config(
        {
            "enabled": True,
            "toggle_overlay": {"kb": "Shift+Alt+Z", "pad": ""},
            "aim": {"action": "dim_hold", "kb": "RightClick", "pad": "LT"},
            "fire": {"action": "expand_hold", "kb": "LeftClick", "pad": "RT"},
            "reload": {"action": "hide_2s", "kb": "R", "pad": "X"},
            "randomize": {"action": "chaos", "kb": "F8", "pad": ""},
            "quick_slots": [
                {
                    "id": "slot1",
                    "crosshair_id": "saved:1",
                    "crosshair_name": "Red Dot",
                    "settings": {"length": 0, "dot": True, "dotSize": 2.5, "customColor": "#ff3333"},
                    "kb": "Mouse4",
                    "pad": "DPADUP",
                }
            ],
        }
    )

    svc = CrosshairHotkeyService(
        overlay,  # type: ignore[arg-type]
        get_current_crosshair=lambda: dict(current),
        on_crosshair_switched=on_switch,
        initial_config=cfg,
    )

    # Plain Z must NOT trigger Shift+Alt+Z
    assert svc.poll_once({ord("Z")}, set(), now=1.0) == []
    assert overlay.active is False

    # Shift+Alt+Z turns overlay ON
    ev = svc.poll_once({0x10, 0x12, ord("Z")}, set(), now=1.5)
    assert "toggle_overlay" in ev
    assert overlay.active is True

    # Holding RightClick (or Gamepad LT) dims alpha to 30%
    svc.poll_once({0x02}, set(), now=2.0)
    assert overlay.effect["alpha_scale"] == 0.30
    svc.poll_once(set(), {"LT"}, now=2.1)
    assert overlay.effect["alpha_scale"] == 0.30

    # Holding LeftClick (or RT) expands gap by +3.0
    svc.poll_once({0x01}, set(), now=2.2)
    assert overlay.effect["gap_delta"] == 3.0
    assert overlay.effect["alpha_scale"] == 1.0

    # Pressing R (or Gamepad X) hides overlay for 2 seconds
    ev_reload = svc.poll_once(set(), {"X"}, now=3.0)
    assert "reload_hide_2s" in ev_reload
    assert overlay.effect["hidden"] is True
    svc.poll_once(set(), set(), now=4.5)
    assert overlay.effect["hidden"] is True
    svc.poll_once(set(), set(), now=5.1)
    assert overlay.effect["hidden"] is False

    # Quick-access slot via Mouse4 switches crosshair immediately
    ev_slot = svc.poll_once({0x05}, set(), now=6.0)
    assert "slot:slot1" in ev_slot
    assert current["customColor"] == "#ff3333"
    assert overlay.config["r"] == 255 and overlay.config["g"] == 51 and overlay.config["b"] == 51

    # Randomizer hotkey (F8) changes crosshair
    ev_rand = svc.poll_once({0x77}, set(), now=7.0)
    assert "randomize" in ev_rand

    # Paused state suppresses hotkeys during UI key capture
    svc.set_paused(True)
    assert svc.poll_once({0x10, 0x12, ord("Z")}, set(), now=8.0) == []
    assert overlay.active is True


def test_bridge_hotkeys_persistence_and_shutdown(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True
        assert boot["data"]["crosshair_hotkeys"]["toggle_overlay"]["kb"] == "Shift+Alt+Z"

        upd = bridge.update_crosshair_hotkeys(
            {
                "enabled": True,
                "toggle_overlay": {"kb": "Ctrl+F6", "pad": "LB"},
                "aim": {"action": "hide_hold", "kb": "RightClick", "pad": "LT"},
            }
        )
        assert upd["ok"] is True
        assert upd["data"]["toggle_overlay"]["kb"] == "Ctrl+F6"
        assert upd["data"]["aim"]["action"] == "hide_hold"

        paused = bridge.set_hotkeys_paused({"paused": True})
        assert paused["ok"] is True and paused["data"]["paused"] is True

        cap = bridge.start_hotkey_capture()
        assert cap["ok"] is True and cap["data"]["capturing"] is True
        polled = bridge.poll_hotkey_capture()
        assert polled["ok"] is True
        stopped = bridge.stop_hotkey_capture()
        assert stopped["ok"] is True and stopped["data"]["capturing"] is False

        status = bridge.get_hotkeys_status()
        assert status["ok"] is True
        assert status["data"]["enabled"] is True
    finally:
        bridge.shutdown()


def test_single_key_and_fn_hotkeys_work_while_sprinting_or_crouching() -> None:
    overlay = FakeOverlay()
    current: dict[str, Any] = {"length": 4.0, "thickness": 1.0, "gap": -2.0, "customColor": "#22ff55"}
    cfg = sanitize_hotkey_config(
        {
            "enabled": True,
            "toggle_overlay": {"kb": "F8", "pad": ""},
            "randomize": {"action": "playable", "kb": "V", "pad": ""},
        }
    )
    svc = CrosshairHotkeyService(
        overlay,  # type: ignore[arg-type]
        get_current_crosshair=lambda: dict(current),
        on_crosshair_switched=lambda c: current.update(c),
        initial_config=cfg,
    )

    # F8 toggles overlay even while Shift (sprint) + Ctrl (crouch) are held
    ev_f8 = svc.poll_once({0x10, 0x11, 0x77}, set(), now=1.0)
    assert "toggle_overlay" in ev_f8
    assert overlay.active is True
    assert svc.get_status()["last_event"] == "toggle_overlay"

    # Plain V works while holding Shift (walking/sprinting), but NOT on Ctrl+V (paste)
    assert svc.poll_once({0x11, ord("V")}, set(), now=2.0) == []
    ev_shift_v = svc.poll_once({0x10, ord("V")}, set(), now=2.5)
    assert "randomize" in ev_shift_v


def test_converter_and_hotkeys_survive_unwritable_store(tmp_path: Path, monkeypatch: Any) -> None:
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(store=store)
    try:
        def _deny_save() -> None:
            raise PermissionError("Simulated Low Integrity write denial")

        monkeypatch.setattr(store, "_save", _deny_save)

        # Pure sensitivity conversion must still succeed even if state.json cannot be written
        conv = bridge.convert(
            {
                "source_game_id": "pubg",
                "target_game_id": "cs2",
                "sensitivity": 39,
                "source_dpi": 800,
                "target_dpi": 800,
                "source_fov": 90,
            }
        )
        assert conv["ok"] is True
        assert conv["data"]["target_sensitivity_formatted"] == "1.369"

        # Hotkey updates still apply in memory even if state.json cannot be persisted
        upd = bridge.update_crosshair_hotkeys({"enabled": True, "toggle_overlay": {"kb": "F8", "pad": ""}})
        assert upd["ok"] is True
        assert upd["data"]["toggle_overlay"]["kb"] == "F8"
        assert bridge._hotkeys.get_config()["toggle_overlay"]["kb"] == "F8"

        st = bridge.get_hotkeys_status()
        assert st["ok"] is True
        assert "integrity_level" in st["data"]
        assert "is_low_integrity" in st["data"]
    finally:
        bridge.shutdown()
