"""Unit tests for WindowsTweaksEngine using an in-memory RegistryBackend (never touches host OS)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.api.bridge import AppBridge
from app.core.tweaks_engine import (
    TWEAKS_CATALOG,
    RegValueType,
    RootHive,
    WindowsTweaksEngine,
)
from app.storage.store import LocalStore


class InMemoryRegistry:
    """Isolated fake Windows Registry for deterministic unit testing."""

    def __init__(self) -> None:
        self.keys: set[tuple[str, str]] = set()
        self.values: dict[tuple[str, str, str], Any] = {}

    def read_value(self, hive: RootHive, subkey: str, name: str) -> tuple[bool, Any]:
        k = (hive, subkey.lower(), name.lower())
        if k in self.values:
            return True, self.values[k]
        return False, None

    def key_exists(self, hive: RootHive, subkey: str) -> bool:
        return (hive, subkey.lower()) in self.keys

    def write_value(
        self, hive: RootHive, subkey: str, name: str, value_type: RegValueType, value: Any
    ) -> None:
        norm_sub = subkey.lower()
        self.keys.add((hive, norm_sub))
        self.values[(hive, norm_sub, name.lower())] = value

    def delete_value(self, hive: RootHive, subkey: str, name: str) -> None:
        self.values.pop((hive, subkey.lower(), name.lower()), None)

    def delete_tree(self, hive: RootHive, subkey: str) -> None:
        prefix = subkey.lower()
        self.keys = {
            (h, s)
            for (h, s) in self.keys
            if not (h == hive and (s == prefix or s.startswith(prefix + "\\")))
        }
        self.values = {
            (h, s, n): v
            for (h, s, n), v in self.values.items()
            if not (h == hive and (s == prefix or s.startswith(prefix + "\\")))
        }


def test_registry_tweaks_apply_and_revert_cleanly() -> None:
    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(registry=reg, admin_override=True, enable_live_hooks=False)

    for tweak in TWEAKS_CATALOG:
        if tweak.kind != "registry":
            continue
        assert engine.is_enabled(tweak) is False
        applied = engine.set_tweak(tweak.id, True)
        assert applied["enabled"] is True

        reverted = engine.set_tweak(tweak.id, False)
        if tweak.id == "mouse_sensitivity_1_1":
            # 10 (6/11) is the Windows default itself
            assert reverted["enabled"] is True
        else:
            assert reverted["enabled"] is False


def test_admin_tweak_blocked_without_elevation() -> None:
    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(registry=reg, admin_override=False, enable_live_hooks=False)

    items = {t["id"]: t for t in engine.list_tweaks()}
    assert items["hags_enable"]["locked"] is True
    assert items["mouse_no_accel"]["locked"] is False

    with pytest.raises(PermissionError):
        engine.set_tweak("hags_enable", True)


def test_classic_context_menu_deletes_clsid_tree_on_revert() -> None:
    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(registry=reg, admin_override=False, enable_live_hooks=False)

    assert engine.set_tweak("classic_context_menu", True)["enabled"] is True
    assert any("86ca1aa0-34aa-4e8b-a509-50c905bae2a2" in s for _, s in reg.keys)

    assert engine.set_tweak("classic_context_menu", False)["enabled"] is False
    assert not any("86ca1aa0-34aa-4e8b-a509-50c905bae2a2" in s for _, s in reg.keys)


def test_bridge_windows_tweaks_flow(tmp_path: Path) -> None:
    from app.core import ed25519
    from app.core.licensing import LicenseManager, issue_license_key

    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(registry=reg, admin_override=True, enable_live_hooks=False)
    seed, pub = ed25519.generate_keypair()
    lic = LicenseManager(data_dir=tmp_path, public_key_hex=pub.hex())
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), tweaks_engine=engine, licensing=lic)

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    mod_ids = [m["id"] for m in boot["data"]["modules"]]
    assert "windows_tweaks" in mod_ids
    mod_titles = {m["id"]: m["title"] for m in boot["data"]["modules"]}
    assert mod_titles["windows_tweaks"] == "Windows tweaks"

    # Free tier blocks applying tweaks
    blocked = bridge.set_tweak({"id": "mouse_no_accel", "enabled": True})
    assert blocked["ok"] is False
    assert blocked["code"] == "PRO_REQUIRED"

    # Activating PRO unlocks tweaks
    act = bridge.activate_license({"key": issue_license_key(seed, plan="pro_yearly")})
    assert act["ok"] is True

    res = bridge.set_tweak({"id": "mouse_no_accel", "enabled": True})
    assert res["ok"] is True
    assert res["data"]["tweak"]["enabled"] is True

    res_off = bridge.set_tweak({"id": "mouse_no_accel", "enabled": False})
    assert res_off["ok"] is True
    assert res_off["data"]["tweak"]["enabled"] is False
