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
    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(registry=reg, admin_override=True, enable_live_hooks=False)
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), tweaks_engine=engine)

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    mod_ids = [m["id"] for m in boot["data"]["modules"]]
    assert "windows_tweaks" in mod_ids
    mod_titles = {m["id"]: m["title"] for m in boot["data"]["modules"]}
    assert mod_titles["windows_tweaks"] == "Оптимизация"

    # Tweaks are completely free (no PRO activation required)
    res = bridge.set_tweak({"id": "mouse_no_accel", "enabled": True})
    assert res["ok"] is True
    assert res["data"]["tweak"]["enabled"] is True

    res_off = bridge.set_tweak({"id": "mouse_no_accel", "enabled": False})
    assert res_off["ok"] is True
    assert res_off["data"]["tweak"]["enabled"] is False


def test_directx_flag_preserves_existing_settings() -> None:
    reg = InMemoryRegistry()
    reg.write_value(
        "HKCU",
        r"Software\Microsoft\DirectX\UserGpuPreferences",
        "DirectXUserGlobalSettings",
        "REG_SZ",
        "VRROptimizeEnable=1;AutoHDREnable=1;",
    )
    engine = WindowsTweaksEngine(registry=reg, admin_override=True, enable_live_hooks=False)

    assert engine.set_tweak("windowed_game_opt", True)["enabled"] is True
    _, val = reg.read_value(
        "HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings"
    )
    assert "VRROptimizeEnable=1" in val
    assert "AutoHDREnable=1" in val
    assert "SwapEffectUpgradeEnable=1" in val

    assert engine.set_tweak("windowed_game_opt", False)["enabled"] is False
    _, val2 = reg.read_value(
        "HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings"
    )
    assert "VRROptimizeEnable=1" in val2
    assert "SwapEffectUpgradeEnable=0" in val2


def test_clean_shader_cache_and_preflight_diagnostics(tmp_path: Path) -> None:
    reg = InMemoryRegistry()
    engine = WindowsTweaksEngine(registry=reg, admin_override=True, enable_live_hooks=False)

    nv_cache = tmp_path / "DXCache"
    nv_cache.mkdir()
    (nv_cache / "shader1.bin").write_bytes(b"x" * 2048)
    sub = nv_cache / "sub"
    sub.mkdir()
    (sub / "shader2.bin").write_bytes(b"y" * 4096)

    clean_res = engine.clean_shader_cache(roots=[nv_cache, tmp_path / "nonexistent"])
    assert clean_res["removed_items"] == 2
    assert clean_res["cleaned_dirs"] == ["DXCache"]
    assert clean_res["freed_mb"] >= 0.0

    # clean_temp_files handles read-only files and nested subdirectories file-by-file
    fake_temp = tmp_path / "Temp"
    fake_temp.mkdir()
    nested = fake_temp / "nested"
    nested.mkdir()
    ro_file = nested / "readonly.tmp"
    ro_file.write_bytes(b"z" * 4096)
    import stat as _stat
    ro_file.chmod(_stat.S_IREAD)
    (nested / "regular.tmp").write_bytes(b"a" * 4096)

    t_res = engine.clean_temp_files(roots=[fake_temp])
    assert t_res["removed_items"] == 2
    assert not ro_file.exists()
    assert "удалено файлов: 2" in t_res["message"]

    # Second run reports already clean
    t_res2 = engine.clean_temp_files(roots=[fake_temp])
    assert t_res2["removed_items"] == 0
    assert t_res2["message"] == "Папка TEMP уже чиста."

    # Pre-Flight detects warnings: 60Hz on 144Hz monitor, 85% RAM, low disk, missing tweaks
    warn_diag = engine.get_preflight_diagnostics(
        display_info={"width": 1920, "height": 1080, "current_hz": 60, "max_hz": 144},
        ram_info={"total_gb": 16.0, "avail_gb": 2.1, "used_pct": 87},
        disk_info={"drive": "C:", "total_gb": 256.0, "free_gb": 12.0, "free_pct": 4.7},
    )
    assert warn_diag["warn_count"] == 4
    assert warn_diag["score"] == 0
    by_id = {c["id"]: c for c in warn_diag["checks"]}
    assert by_id["display_hz"]["status"] == "warn"
    assert by_id["ram_usage"]["fix_action"] == "open_boost"
    assert by_id["disk_space"]["fix_action"] == "clean_temp"
    assert by_id["core_tweaks"]["fix_action"] == "apply_preset"

    # Pre-Flight RAM check recognizes currently running game (no false "before launching a game" warning)
    in_game_diag = engine.get_preflight_diagnostics(
        display_info={"width": 1920, "height": 1080, "current_hz": 144, "max_hz": 144},
        ram_info={"total_gb": 15.9, "avail_gb": 1.3, "used_pct": 91},
        disk_info={"drive": "C:", "total_gb": 256.0, "free_gb": 80.0, "free_pct": 31.2},
        running_games=["pubg"],
    )
    assert in_game_diag["running_games"] == [{"id": "pubg", "name": "PUBG: BATTLEGROUNDS"}]
    in_game_ram = {c["id"]: c for c in in_game_diag["checks"]}["ram_usage"]
    assert in_game_ram["status"] == "ok"
    assert "PUBG: BATTLEGROUNDS" in in_game_ram["detail"]
    assert "перед запуском игры" not in in_game_ram["detail"]

    # Critical RAM pressure while in-game (< 0.8 GB free) still warns gently
    crit_diag = engine.get_preflight_diagnostics(
        display_info={"width": 1920, "height": 1080, "current_hz": 144, "max_hz": 144},
        ram_info={"total_gb": 15.9, "avail_gb": 0.5, "used_pct": 97},
        disk_info={"drive": "C:", "total_gb": 256.0, "free_gb": 80.0, "free_pct": 31.2},
        running_games=["pubg"],
    )
    crit_ram = {c["id"]: c for c in crit_diag["checks"]}["ram_usage"]
    assert crit_ram["status"] == "warn"
    assert crit_ram["fix_action"] == "open_boost"


def test_dns_benchmark_and_apply_switcher() -> None:
    from app.core.network_boost import apply_dns_provider, benchmark_dns_providers

    fake_latencies = {
        "1.1.1.1": 8.0,
        "8.8.8.8": 15.0,
        "9.9.9.9": 25.0,
        "94.140.14.14": 30.0,
        "208.67.222.222": 40.0,
        "77.88.8.8": 12.0,
    }
    bench = benchmark_dns_providers(
        samples=3,
        probe_fn=lambda ip, _t: fake_latencies.get(ip),
        adapter_fn=lambda: {
            "interface": "Ethernet",
            "current_dns": ["8.8.8.8", "8.8.4.4"],
            "active_provider_id": "google",
        },
    )
    assert bench["best_provider"]["id"] == "cloudflare"
    assert bench["best_provider"]["avg_ms"] == 8.0
    assert bench["active_provider_id"] == "google"
    google_row = next(p for p in bench["providers"] if p["id"] == "google")
    assert google_row["active"] is True

    with pytest.raises(PermissionError):
        apply_dns_provider("cloudflare", is_admin=False)

    with pytest.raises(ValueError):
        apply_dns_provider("evil_custom_ip", is_admin=True)

    executed: list[list[str]] = []
    flushed = []
    res = apply_dns_provider(
        "cloudflare",
        is_admin=True,
        adapter_fn=lambda: {"interface": "Ethernet", "current_dns": [], "active_provider_id": None},
        runner_fn=lambda cmd: (executed.append(cmd), 0)[1],
        dns_flush_fn=lambda: (flushed.append(True), True)[1],
    )
    assert res["provider_id"] == "cloudflare"
    assert res["current_dns"] == ["1.1.1.1", "1.0.0.1"]
    assert len(executed) == 2
    assert len(flushed) == 1

    dhcp_cmds: list[list[str]] = []
    res_dhcp = apply_dns_provider(
        "dhcp",
        is_admin=True,
        adapter_fn=lambda: {"interface": "Ethernet", "current_dns": ["1.1.1.1"], "active_provider_id": "cloudflare"},
        runner_fn=lambda cmd: (dhcp_cmds.append(cmd), 0)[1],
        dns_flush_fn=lambda: True,
    )
    assert res_dhcp["provider_id"] == "dhcp"
    assert "source=dhcp" in dhcp_cmds[0]


def test_startup_manager_lossless_toggle_and_security_protection(tmp_path: Path) -> None:
    from app.core.startup_manager import StartupManager

    class InMemoryStartupReg:
        def __init__(self) -> None:
            self.runs: dict[tuple[str, str], list[tuple[str, str]]] = {
                ("HKCU", r"software\microsoft\windows\currentversion\run"): [
                    ("Steam", r'"C:\Program Files (x86)\Steam\steam.exe" -silent'),
                    ("Discord", r'"C:\Users\User\AppData\Local\Discord\Update.exe" --processStart Discord.exe'),
                ],
                ("HKLM", r"software\microsoft\windows\currentversion\run"): [
                    ("SecurityHealth", r"%windir%\system32\SecurityHealthSystray.exe"),
                ],
            }
            self.approved: dict[tuple[str, str, str], bytes] = {}

        def enum_string_values(self, hive: str, subkey: str) -> list[tuple[str, str]]:
            return list(self.runs.get((hive, subkey.lower()), []))

        def read_binary_value(self, hive: str, subkey: str, name: str) -> bytes | None:
            return self.approved.get((hive, subkey.lower(), name.lower()))

        def write_binary_value(self, hive: str, subkey: str, name: str, data: bytes) -> None:
            self.approved[(hive, subkey.lower(), name.lower())] = data

    sreg = InMemoryStartupReg()
    mgr = StartupManager(registry=sreg, admin_override=True)
    listed = mgr.list_items()
    assert listed["total_count"] == 3
    assert listed["safe_enabled_count"] == 2

    sec_item = next(x for x in listed["items"] if x["name"] == "SecurityHealth")
    assert sec_item["protected"] is True
    assert sec_item["locked"] is True

    # Protected OS security item cannot be disabled
    with pytest.raises(PermissionError):
        mgr.set_item_enabled("hklm_run", "SecurityHealth", False)

    # Toggle Steam off and back on losslessly
    off = mgr.set_item_enabled("hkcu_run", "Steam", False)
    assert off["item"]["enabled"] is False
    assert off["state"]["enabled_count"] == 2

    on = mgr.set_item_enabled("hkcu_run", "Steam", True)
    assert on["item"]["enabled"] is True
    assert on["state"]["enabled_count"] == 3

    # Startup Manager works directly through AppBridge
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), startup_manager=mgr)
    assert bridge.list_startup_items()["ok"] is True
    allowed = bridge.set_startup_item({"scope": "hkcu_run", "name": "Steam", "enabled": False})
    assert allowed["ok"] is True
    assert allowed["data"]["item"]["enabled"] is False


def test_game_boost_with_ram_trim() -> None:
    from app.core.network_boost import run_game_boost

    snap = {"chrome.exe": {"count": 4, "ram_mb": 420.5}}
    res = run_game_boost(
        ["chrome.exe"],
        flush_dns=True,
        trim_ram=True,
        snapshot_fn=lambda: snap,
        kill_fn=lambda _exe: True,
        dns_fn=lambda: True,
        trim_fn=lambda: {"trimmed_processes": 18, "freed_ram_mb": 310.2},
    )
    assert res["closed_count"] == 1
    assert res["ram_trimmed_mb"] == 310.2
    assert res["ram_trimmed_processes"] == 18
    assert res["freed_ram_mb"] == 730.7
    assert res["dns_flushed"] is True
