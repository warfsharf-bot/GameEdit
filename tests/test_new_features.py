"""Comprehensive tests for the 6 new GameEdit features:
1. Bidirectional CS2 (CSGO-...) & VALORANT (0;P;...) crosshair codecs
2. PSA Method 7-iteration sensitivity finder
3. Portable Setup Card (GESETUP-...) & PNG save security
4. Ping / Server Latency Checker & Safe Game Boost
5. System Tray preference & bridge handlers
6. Optional Game Watcher PRO gate
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pytest

from app.api.bridge import AppBridge
from app.core import ed25519
from app.core.crosshair_codes import (
    decode_any_crosshair_code,
    decode_cs2_code,
    decode_valorant_code,
    encode_cs2_code,
    encode_valorant_code,
)
from app.core.licensing import LicenseManager, issue_license_key
from app.core.monetization import MonetizationService
from app.core.network_boost import list_boostable_processes, ping_game_servers, run_game_boost
from app.core.setup_card import decode_setup_code, encode_setup_code
from app.core.utilities_engine import PSA_MULTIPLIERS, calculate_psa_step
from app.storage.store import LocalStore


# ---------------------------------------------------------------------------
# 1. CS2 & VALORANT Crosshair Share Codes
# ---------------------------------------------------------------------------


def test_decode_real_valve_cs2_share_codes() -> None:
    # Real Valve CS2 donk crosshair codes verified against CS2 client
    res1 = decode_cs2_code("CSGO-kM6Tw-TY67b-6dF3W-Hutjm-Sr8rN")
    assert res1["source"] == "cs2_code"
    assert res1["raw"]["gap"] == -4.5
    assert res1["raw"]["length"] == 1.0
    assert res1["raw"]["thickness"] == 1.0
    assert res1["raw"]["outline"] is False
    assert res1["settings"]["colorIdx"] == 0  # Green

    res2 = decode_cs2_code("CSGO-HRUtd-7NxSn-DxZ6w-M4OPW-wjA6Q")
    assert res2["raw"]["gap"] == -3.2
    assert res2["raw"]["length"] == 1.0
    assert res2["raw"]["use_alpha"] is True


def test_cs2_crosshair_share_code_roundtrip() -> None:
    original = {
        "length": 3.5,
        "thickness": 1.0,
        "gap": -2.5,
        "outline": True,
        "outlineThickness": 1.5,
        "dot": True,
        "tStyle": True,
        "alpha": 220,
        "colorIdx": 1,
        "customColor": "#ff8800",
    }
    code = encode_cs2_code(original)
    assert code.startswith("CSGO-")
    assert len(code.split("-")) == 6

    decoded = decode_cs2_code(code)
    s = decoded["settings"]
    assert s["length"] == pytest.approx(3.5, abs=0.1)
    assert s["thickness"] == pytest.approx(1.0, abs=0.1)
    assert s["gap"] == pytest.approx(-2.5, abs=0.1)
    assert s["outline"] is True
    assert s["outlineThickness"] == pytest.approx(1.5, abs=0.5)
    assert s["dot"] is True
    assert s["tStyle"] is True
    assert s["alpha"] == 220
    assert s["customColor"] == "#ff8800"


def test_cs2_crosshair_code_rejects_bad_checksum() -> None:
    good = encode_cs2_code({"length": 3, "thickness": 1, "gap": -2})
    # Mutate last character to break checksum
    bad = good[:-1] + ("A" if good[-1] != "A" else "B")
    with pytest.raises(ValueError, match="Контрольная сумма"):
        decode_cs2_code(bad)


def test_valorant_and_console_crosshair_decoding() -> None:
    val_code = encode_valorant_code(
        {
            "length": 4.0,
            "thickness": 1.0,
            "gap": -1.0,
            "outline": False,
            "dot": True,
            "dotSize": 2.0,
            "alpha": 255,
            "colorIdx": 1,
            "customColor": "",
        }
    )
    assert val_code.startswith("0;P;")
    dec = decode_valorant_code(val_code)
    assert dec["source"] == "valorant_code"
    assert dec["settings"]["outline"] is False
    assert dec["settings"]["dot"] is True
    assert dec["settings"]["colorIdx"] == 1  # Cyan

    # Real TenZ-style VALORANT code via auto-detector
    auto_val = decode_any_crosshair_code("0;s;1;P;c;5;h;0;0l;4;0o;2;0a;1;0f;0;1b;0")
    assert auto_val["source"] == "valorant_code"
    assert auto_val["cs2_code"].startswith("CSGO-")
    assert auto_val["settings"]["outline"] is False
    assert auto_val["settings"]["colorIdx"] == 1

    # Console command auto-detection
    auto_cmd = decode_any_crosshair_code(
        "cl_crosshairsize 2.5; cl_crosshairgap -3; cl_crosshairthickness 0.5; cl_crosshairdot 1;"
    )
    assert auto_cmd["source"] == "cs2_console"
    assert auto_cmd["settings"]["length"] == 2.5
    assert auto_cmd["settings"]["gap"] == -3.0
    assert auto_cmd["settings"]["dot"] is True


# ---------------------------------------------------------------------------
# 2. PSA Method 7-Iteration Sensitivity Finder
# ---------------------------------------------------------------------------


def test_psa_method_full_seven_iterations() -> None:
    base = 2.0
    step1 = calculate_psa_step(base_sensitivity=base, iteration=1)
    assert step1["low"] == pytest.approx(1.0, abs=1e-4)
    assert step1["high"] == pytest.approx(3.0, abs=1e-4)
    assert step1["done"] is False

    # Run all 7 iterations alternating low/high
    choices = ["low", "high", "low", "low", "high", "low", "high"]
    cur_base = base
    last = None
    for idx, ch in enumerate(choices, start=1):
        last = calculate_psa_step(base_sensitivity=cur_base, iteration=idx, choice=ch)
        cur_base = last["base"]

    assert last is not None
    assert last["done"] is True
    assert last["final_sensitivity"] == cur_base
    assert 1.0 < last["final_sensitivity"] < 2.2
    assert len(PSA_MULTIPLIERS) == 7

    with pytest.raises(ValueError):
        calculate_psa_step(base_sensitivity=-1.0, iteration=1)
    with pytest.raises(ValueError):
        calculate_psa_step(base_sensitivity=1.0, iteration=9)


# ---------------------------------------------------------------------------
# 3. Portable Setup Share Card (GESETUP-...) & PNG Save
# ---------------------------------------------------------------------------


def test_setup_card_encode_decode_and_png_save(tmp_path: Path) -> None:
    enc = encode_setup_code(
        {
            "player": "s1mple_fan",
            "game_id": "cs2",
            "game_name": "Counter-Strike 2",
            "sensitivity": 1.25,
            "dpi": 800,
            "cm_per_360": 41.56,
            "mouse": "G Pro X Superlight 2",
            "resolution": "1280×960 4:3",
            "crosshair": {"length": 2.5, "thickness": 0.5, "gap": -3, "outline": False, "colorIdx": 1},
        }
    )
    assert enc["code"].startswith("GESETUP-")
    dec = decode_setup_code(enc["code"])
    assert dec["setup"]["player"] == "s1mple_fan"
    assert dec["setup"]["sensitivity"] == 1.25
    assert dec["setup"]["dpi"] == 800
    assert dec["setup"]["crosshair"]["gap"] == -3.0

    with pytest.raises(ValueError):
        decode_setup_code("BADPREFIX-12345")

    saved_files: list[tuple[str, bytes]] = []

    def fake_png_dialog(fname: str, data: bytes) -> str:
        saved_files.append((fname, data))
        out = tmp_path / fname
        out.write_bytes(data)
        return str(out)

    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), save_png_dialog_handler=fake_png_dialog)
    try:
        # Minimal valid PNG header
        valid_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        data_url = "data:image/png;base64," + base64.b64encode(valid_png).decode("ascii")
        res = bridge.save_png_file({"filename": "../../evil.exe", "data_url": data_url})
        assert res["ok"] is True
        assert res["data"]["saved"] is True
        assert saved_files[0][0] == "evil.png"
        assert saved_files[0][1] == valid_png

        # Reject non-PNG payloads
        bad_url = "data:image/png;base64," + base64.b64encode(b"NOT_A_PNG").decode("ascii")
        bad_res = bridge.save_png_file({"filename": "card.png", "data_url": bad_url})
        assert bad_res["ok"] is False
    finally:
        bridge.shutdown()


# ---------------------------------------------------------------------------
# 4. Ping Checker & Safe Game Boost
# ---------------------------------------------------------------------------


def test_ping_game_servers_sorting_and_metrics() -> None:
    latencies = {
        "dynamodb.eu-north-1.amazonaws.com": 18.0,
        "dynamodb.eu-central-1.amazonaws.com": 31.5,
        "dynamodb.ap-northeast-1.amazonaws.com": 185.0,
    }

    def fake_probe(host: str, port: int, timeout: float) -> float | None:
        return latencies.get(host, 55.0)

    res = ping_game_servers("cs2", samples=4, probe_fn=fake_probe)
    assert res["game_id"] == "cs2"
    assert res["best_server"]["city"] == "Стокгольм"
    assert res["best_server"]["avg_ms"] == 18.0
    assert res["best_server"]["status"] == "excellent"
    assert len(res["servers"]) >= 7
    assert len(res["games"]) == 12

    for gid in (
        "faceit",
        "valorant",
        "apex",
        "fortnite",
        "pubg",
        "overwatch2",
        "r6s",
        "warzone",
        "tarkov",
        "rust",
        "marvel_rivals",
    ):
        g_res = ping_game_servers(gid, samples=2, probe_fn=lambda h, p, t: 42.0)
        assert g_res["best_server"]["avg_ms"] == 42.0


def test_game_boost_strict_allowlist_and_ram_calculation() -> None:
    snap = {
        "chrome.exe": {"count": 6, "ram_mb": 640.5},
        "onedrive.exe": {"count": 1, "ram_mb": 120.0},
        "discord.exe": {"count": 3, "ram_mb": 210.0},
    }
    scan = list_boostable_processes(snapshot_fn=lambda: snap)
    assert len(scan["running"]) == 3
    assert scan["total_ram_mb"] == pytest.approx(970.5, abs=0.1)

    killed: list[str] = []
    dns_called = [False]

    def fake_kill(exe: str) -> bool:
        killed.append(exe)
        return True

    def fake_dns() -> bool:
        dns_called[0] = True
        return True

    # Attempt to pass forbidden system process + allowlisted processes
    boost_res = run_game_boost(
        ["chrome.exe", "lsass.exe", "csrss.exe", "explorer.exe", "onedrive.exe"],
        flush_dns=True,
        snapshot_fn=lambda: snap,
        kill_fn=fake_kill,
        dns_fn=fake_dns,
    )
    assert killed == ["chrome.exe", "onedrive.exe"]
    assert boost_res["closed_count"] == 2
    assert boost_res["closed_processes"] == 7
    assert boost_res["freed_ram_mb"] == pytest.approx(760.5, abs=0.1)
    assert boost_res["dns_flushed"] is True
    assert dns_called[0] is True


# ---------------------------------------------------------------------------
# 5 & 6. System Tray preference & Optional Game Watcher PRO gate
# ---------------------------------------------------------------------------


def test_tray_preference_and_optional_game_watcher_pro_gate(tmp_path: Path) -> None:
    seed = bytes.fromhex("33" * 32)
    pub_hex = ed25519.public_key_from_seed(seed).hex()
    priv_file = tmp_path / "ed25519_private.key"
    priv_file.write_text(seed.hex(), encoding="utf-8")

    admin_email = "owner@example.com"
    mon = MonetizationService(
        data_dir=tmp_path,
        bundled_file=tmp_path / "bundled_monetization.json",
        private_key_file=priv_file,
        public_key_hex=pub_hex,
        admin_emails=frozenset({admin_email}),
    )
    lic = LicenseManager(data_dir=tmp_path, public_key_hex=pub_hex)
    tray_hidden = [False]

    bridge = AppBridge(
        store=LocalStore(data_dir=tmp_path),
        licensing=lic,
        monetization=mon,
        hide_to_tray_handler=lambda: tray_hidden.__setitem__(0, True) or True,
    )
    try:
        # Tray preference & hide handler
        assert bridge.should_minimize_to_tray() is False
        bridge.update_preferences({"minimize_to_tray": True})
        assert bridge.should_minimize_to_tray() is True
        hide_res = bridge.hide_to_tray()
        assert hide_res["ok"] is True and hide_res["data"]["hidden"] is True
        assert tray_hidden[0] is True

        # By default game_watcher_pro_only is False -> Free user can enable watcher
        r_free_ok = bridge.update_watcher_config({"enabled": True})
        assert r_free_ok["ok"] is True

        # Admin turns on game_watcher_pro_only = True
        admin_acc: dict[str, Any] = {
            "auth_provider": "google",
            "is_google": True,
            "google_sub": "sub-owner-1",
            "email": admin_email,
            "email_verified": True,
        }
        mon.update_admin_config(admin_acc, {"game_watcher_pro_only": True})
        assert mon.is_game_watcher_pro_only() is True

        # Now Free user is gated with PRO_REQUIRED
        r_gated = bridge.update_watcher_config({"enabled": True})
        assert r_gated["ok"] is False
        assert r_gated["code"] == "PRO_REQUIRED"
        assert r_gated["feature"] == "game_watcher"

        r_rule_gated = bridge.set_watcher_rule({"game_id": "cs2", "auto_overlay": True})
        assert r_rule_gated["ok"] is False
        assert r_rule_gated["code"] == "PRO_REQUIRED"

        # Activate PRO license -> Game Watcher succeeds!
        key = issue_license_key(seed, plan="pro_lifetime")
        act = bridge.activate_license({"key": key})
        assert act["ok"] is True
        r_pro_ok = bridge.update_watcher_config({"enabled": True})
        assert r_pro_ok["ok"] is True
        r_rule_ok = bridge.set_watcher_rule({"game_id": "cs2", "auto_overlay": True})
        assert r_rule_ok["ok"] is True
    finally:
        bridge.shutdown()


def test_unused_keys_only_and_key_deletion(tmp_path: Path) -> None:
    seed = bytes.fromhex("44" * 32)
    pub_hex = ed25519.public_key_from_seed(seed).hex()
    priv_file = tmp_path / "ed25519_private.key"
    priv_file.write_text(seed.hex(), encoding="utf-8")

    admin_email = "owner@example.com"
    mon = MonetizationService(
        data_dir=tmp_path,
        bundled_file=tmp_path / "bundled_monetization.json",
        private_key_file=priv_file,
        public_key_hex=pub_hex,
        admin_emails=frozenset({admin_email}),
    )
    lic = LicenseManager(data_dir=tmp_path, public_key_hex=pub_hex)
    store = LocalStore(data_dir=tmp_path)
    store.upsert_google_account(
        {
            "google_sub": "sub-owner-keys",
            "email": admin_email,
            "name": "Owner",
            "email_verified": True,
        }
    )

    bridge = AppBridge(store=store, licensing=lic, monetization=mon)
    bridge._google_auth._store_tokens(
        "sub-owner-keys",
        {"access_token": "tok-owner"},
        verified_email=admin_email,
        email_verified=True,
    )
    try:
        # Owner self-activation must NOT clutter unused keys log
        grant1 = bridge.admin_grant_self_pro()
        assert grant1["ok"] is True
        bridge.deactivate_license()
        grant2 = bridge.admin_grant_self_pro()
        assert grant2["ok"] is True

        dash = bridge.get_admin_dashboard()
        assert dash["ok"] is True
        assert dash["data"]["issued_keys"] == []

        # Mint 3 buyer keys -> all 3 appear as unused
        minted = bridge.admin_mint_keys({"plan": "pro_lifetime", "count": 3, "note": "Buyer batch"})
        assert minted["ok"] is True
        keys = [item["key"] for item in minted["data"]["created"]]
        assert len(minted["data"]["issued_keys"]) == 3

        # Activating key[0] removes it automatically from unused list
        bridge.deactivate_license()
        act = bridge.activate_license({"key": keys[0]})
        assert act["ok"] is True
        dash_after_act = bridge.get_admin_dashboard()
        remaining_keys = [item["key"] for item in dash_after_act["data"]["issued_keys"]]
        assert keys[0] not in remaining_keys
        assert len(remaining_keys) == 2

        # Deleting key[1] removes only key[1]
        del_res = bridge.admin_delete_issued_key({"key": keys[1]})
        assert del_res["ok"] is True
        assert [item["key"] for item in del_res["data"]["issued_keys"]] == [keys[2]]

        # Clearing removes all remaining unused keys
        clr_res = bridge.admin_clear_issued_keys()
        assert clr_res["ok"] is True
        assert clr_res["data"]["issued_keys"] == []
    finally:
        bridge.shutdown()
