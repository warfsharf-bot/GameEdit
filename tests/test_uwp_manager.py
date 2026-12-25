"""Unit tests for UwpAppManager and AppBridge UWP endpoints using an in-memory backend."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.api.bridge import AppBridge
from app.core.uwp_manager import (
    UWP_CATALOG,
    InstalledAppx,
    UwpAppManager,
    is_protected_package,
)
from app.storage.store import LocalStore


class FakeUwpBackend:
    """In-memory Appx backend for deterministic UWP scan/removal tests."""

    def __init__(self, packages: list[InstalledAppx]) -> None:
        self.packages: list[InstalledAppx] = list(packages)
        self.removed_calls: list[tuple[str, str | None]] = []
        self.fail_packages: dict[str, str] = {}

    def list_installed_packages(self) -> list[InstalledAppx]:
        return list(self.packages)

    def remove_package(self, package_full_name: str, *, deprovision_name: str | None = None) -> tuple[bool, str]:
        self.removed_calls.append((package_full_name, deprovision_name))
        if package_full_name in self.fail_packages:
            return False, self.fail_packages[package_full_name]
        before = len(self.packages)
        self.packages = [p for p in self.packages if p.package_full_name != package_full_name]
        return len(self.packages) < before, ""


def _sample_packages() -> list[InstalledAppx]:
    return [
        InstalledAppx("Microsoft.Windows.DevHome", "Microsoft.Windows.DevHome_0.2100.858.0_x64__8wekyb3d8bbwe", "0.2100.858.0"),
        InstalledAppx("Microsoft.WindowsAlarms", "Microsoft.WindowsAlarms_11.2409.1.0_x64__8wekyb3d8bbwe", "11.2409.1.0"),
        InstalledAppx("Microsoft.OutlookForWindows", "Microsoft.OutlookForWindows_1.2024.10.0_x64__8wekyb3d8bbwe", "1.2024.10.0"),
        InstalledAppx("Microsoft.WindowsCalculator", "Microsoft.WindowsCalculator_11.2405.2.0_x64__8wekyb3d8bbwe", "11.2405.2.0"),
        InstalledAppx("Contoso.CustomWidget", "Contoso.CustomWidget_2.0.0.0_x64__abc123", "2.0.0.0"),
        # Protected OS packages that must NEVER appear or be removed
        InstalledAppx("Microsoft.WindowsStore", "Microsoft.WindowsStore_22408.1401.0.0_x64__8wekyb3d8bbwe", "22408.1401.0.0"),
        InstalledAppx("Microsoft.VCLibs.140.00", "Microsoft.VCLibs.140.00_14.0.33519.0_x64__8wekyb3d8bbwe", "14.0.33519.0"),
        InstalledAppx("Microsoft.AV1VideoExtension", "Microsoft.AV1VideoExtension_2.0.35.0_x64__8wekyb3d8bbwe", "2.0.35.0"),
        InstalledAppx("NVIDIACorp.NVIDIAControlPanel", "NVIDIACorp.NVIDIAControlPanel_8.1.966.0_x64__56jybvy8sckqj", "8.1.966.0"),
    ]


def test_list_apps_detects_installed_catalog_and_hides_protected() -> None:
    backend = FakeUwpBackend(_sample_packages())
    mgr = UwpAppManager(backend=backend, admin_override=True, integrity_override="high")

    state = mgr.list_apps()
    by_id = {it["id"]: it for it in state["items"]}

    assert state["installed_bloat_count"] == 3
    assert by_id["dev_home"]["installed"] is True
    assert by_id["alarms_clock"]["installed"] is True
    assert by_id["outlook"]["installed"] is True
    assert by_id["cortana"]["installed"] is False
    assert by_id["skype"]["installed"] is False
    assert by_id["calculator"]["installed"] is True
    assert by_id["calculator"]["tier"] == "standard"
    assert "pkg:Contoso.CustomWidget" in by_id
    assert by_id["pkg:Contoso.CustomWidget"]["tier"] == "other"

    # Protected OS/codec/GPU apps are completely excluded
    assert "pkg:Microsoft.WindowsStore" not in by_id
    assert "pkg:Microsoft.VCLibs.140.00" not in by_id
    assert "pkg:Microsoft.AV1VideoExtension" not in by_id
    assert "pkg:NVIDIACorp.NVIDIAControlPanel" not in by_id


def test_remove_apps_removes_selected_and_respects_deprovision_flag() -> None:
    backend = FakeUwpBackend(_sample_packages())
    mgr = UwpAppManager(backend=backend, admin_override=False, integrity_override="medium")

    # Even if deprovision=True is passed without admin, deprovision_name stays None
    res = mgr.remove_apps(["dev_home", "outlook"], deprovision=True)
    assert res["removed_count"] == 2
    assert res["failed_count"] == 0
    assert res["deprovisioned"] is False
    assert backend.removed_calls == [
        ("Microsoft.Windows.DevHome_0.2100.858.0_x64__8wekyb3d8bbwe", None),
        ("Microsoft.OutlookForWindows_1.2024.10.0_x64__8wekyb3d8bbwe", None),
    ]
    assert res["state"]["installed_bloat_count"] == 1

    # With admin, deprovision passes base DisplayName
    mgr_admin = UwpAppManager(backend=backend, admin_override=True, integrity_override="high")
    res2 = mgr_admin.remove_apps(["alarms_clock"], deprovision=True)
    assert res2["removed_count"] == 1
    assert res2["deprovisioned"] is True
    assert backend.removed_calls[-1] == (
        "Microsoft.WindowsAlarms_11.2409.1.0_x64__8wekyb3d8bbwe",
        "Microsoft.WindowsAlarms",
    )


def test_remove_apps_blocks_protected_and_low_integrity() -> None:
    assert is_protected_package("Microsoft.WindowsStore") is True
    assert is_protected_package("Microsoft.SecHealthUI") is True
    assert is_protected_package("Microsoft.Windows.DevHome") is False

    backend = FakeUwpBackend(_sample_packages())
    mgr = UwpAppManager(backend=backend, admin_override=True, integrity_override="high")
    res = mgr.remove_apps(["pkg:Microsoft.WindowsStore"])
    assert res["removed_count"] == 0
    assert res["failed_count"] == 1
    assert backend.removed_calls == []

    low_mgr = UwpAppManager(backend=backend, admin_override=False, integrity_override="low")
    with pytest.raises(PermissionError, match="Low Integrity"):
        low_mgr.remove_apps(["dev_home"])

    with pytest.raises(ValueError):
        mgr.remove_apps([])


def test_bridge_uwp_endpoints_respect_pro_gate(tmp_path: Path) -> None:
    backend = FakeUwpBackend(_sample_packages())
    uwp_mgr = UwpAppManager(backend=backend, admin_override=True, integrity_override="high")
    store = LocalStore(data_dir=tmp_path)
    bridge = AppBridge(store=store, uwp_manager=uwp_mgr)
    try:
        listed = bridge.list_uwp_apps()
        assert listed["ok"] is True
        assert listed["data"]["installed_bloat_count"] == 3

        # UWP removal is completely free (no PRO gate)
        removed = bridge.remove_uwp_apps({"app_ids": ["dev_home"]})
        assert removed["ok"] is True
        assert removed["data"]["removed_count"] == 1
    finally:
        bridge.shutdown()


def test_catalog_contains_all_expected_bloatware_entries() -> None:
    ids = {e.id for e in UWP_CATALOG}
    expected = {
        "windows_mixed_reality",
        "cortana",
        "skype",
        "dev_home",
        "3d_builder_paint3d",
        "get_help",
        "feedback_hub",
        "maps",
        "onenote",
        "messaging",
        "power_automate",
        "people",
        "get_started_tips",
        "mail_calendar",
        "solitaire",
        "clipchamp",
        "sticky_notes",
        "news",
        "weather",
        "sound_recorder",
        "alarms_clock",
        "outlook",
    }
    assert expected.issubset(ids)
