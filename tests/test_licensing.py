"""Tests for RFC 8032 Ed25519 cryptography, PRO license keys, anti-tamper, and Free tier limits."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import pytest

from app.api.bridge import AppBridge
from app.core import ed25519
from app.core.licensing import (
    FREE_MAX_PRESETS,
    FREE_MAX_SAVED_CROSSHAIRS,
    LicenseError,
    LicenseManager,
    PRO_PUBLIC_KEY_HEX,
    issue_license_key,
    verify_license_key,
)
from app.storage.store import LocalStore


def test_ed25519_rfc8032_official_vectors() -> None:
    # RFC 8032 Section 7.1 TEST 1 (empty message)
    seed1 = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pub1 = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig1 = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    assert ed25519.public_key_from_seed(seed1) == pub1
    assert ed25519.sign(seed1, b"") == sig1
    assert ed25519.verify(pub1, b"", sig1) is True
    assert ed25519.verify(pub1, b"tampered", sig1) is False

    # RFC 8032 Section 7.1 TEST 2 (1-byte message 0x72)
    seed2 = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    pub2 = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
    sig2 = bytes.fromhex(
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"
    )
    assert ed25519.public_key_from_seed(seed2) == pub2
    assert ed25519.sign(seed2, b"\x72") == sig2
    assert ed25519.verify(pub2, b"\x72", sig2) is True


def test_license_key_tampering_expiration_and_email_binding() -> None:
    seed, pub = ed25519.generate_keypair()
    wrong_seed, _ = ed25519.generate_keypair()

    # Valid lifetime key
    key = issue_license_key(seed, plan="pro_lifetime")
    claims = verify_license_key(key, public_key=pub)
    assert claims["plan"] == "pro_lifetime"
    assert claims["is_lifetime"] is True

    # Forged with a different private key -> rejected!
    forged = issue_license_key(wrong_seed, plan="pro_lifetime")
    with pytest.raises(LicenseError):
        verify_license_key(forged, public_key=pub)

    # Tampered payload (trying to extend monthly -> lifetime) -> rejected!
    monthly = issue_license_key(seed, plan="pro_monthly", days=30)
    body = monthly.removeprefix("GEPRO-")
    p_b64, s_b64 = body.split(".", 1)
    tampered_payload = json.loads(base64.urlsafe_b64decode(p_b64 + "===").decode("utf-8"))
    tampered_payload["plan"] = "pro_lifetime"
    tampered_payload["exp"] = None
    new_p = base64.urlsafe_b64encode(json.dumps(tampered_payload).encode("utf-8")).rstrip(b"=").decode("ascii")
    with pytest.raises(LicenseError):
        verify_license_key(f"GEPRO-{new_p}.{s_b64}", public_key=pub)

    # Expired key -> rejected!
    past_ts = int(time.time()) - 40 * 86400
    expired = issue_license_key(seed, plan="pro_monthly", days=30, issued_at=past_ts)
    with pytest.raises(LicenseError):
        verify_license_key(expired, public_key=pub)

    # Email-bound key -> rejected for Guest or wrong email, accepted for matching email
    bound = issue_license_key(seed, plan="pro_yearly", email="Buyer@Gmail.com")
    with pytest.raises(LicenseError):
        verify_license_key(bound, public_key=pub, active_email="")
    with pytest.raises(LicenseError):
        verify_license_key(bound, public_key=pub, active_email="other@gmail.com")
    ok_claims = verify_license_key(bound, public_key=pub, active_email="buyer@gmail.com")
    assert ok_claims["bound_email"] == "buyer@gmail.com"


def test_free_limits_and_pro_unlock_end_to_end(tmp_path: Path) -> None:
    seed, pub = ed25519.generate_keypair()
    lic = LicenseManager(data_dir=tmp_path, public_key_hex=pub.hex())
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), licensing=lic)

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    assert boot["data"]["license"]["is_pro"] is False

    # Free allows up to FREE_MAX_PRESETS (3), blocks 4th with PRO_REQUIRED
    for idx in range(FREE_MAX_PRESETS):
        r = bridge.save_preset({"name": f"P{idx}", "game_id": "cs2", "sensitivity": 1.2 + idx * 0.1, "dpi": 800})
        assert r["ok"] is True
    r4 = bridge.save_preset({"name": "P4", "game_id": "cs2", "sensitivity": 2.0, "dpi": 800})
    assert r4["ok"] is False
    assert r4["code"] == "PRO_REQUIRED"

    # Free allows up to FREE_MAX_SAVED_CROSSHAIRS (3), blocks 4th AND blocks catalog save
    for idx in range(FREE_MAX_SAVED_CROSSHAIRS):
        c = bridge.save_crosshair({"name": f"CH{idx}", "settings": {"length": 3 + idx}})
        assert c["ok"] is True
    c4 = bridge.save_crosshair({"name": "CH4", "settings": {"length": 7}})
    assert c4["ok"] is False
    assert c4["code"] == "PRO_REQUIRED"

    cat_blocked = bridge.save_crosshair({"name": "donk", "settings": {"length": 2}, "from_catalog": True})
    assert cat_blocked["ok"] is False
    assert cat_blocked["code"] == "PRO_REQUIRED"

    # Activate PRO license -> stored DPAPI-encrypted on disk, unlocks 4th preset/crosshair & catalog
    key = issue_license_key(seed, plan="pro_lifetime")
    act = bridge.activate_license({"key": key})
    assert act["ok"] is True
    assert act["data"]["license"]["is_pro"] is True
    assert act["data"]["license"]["plan"] == "pro_lifetime"

    raw_lic_file = (tmp_path / "license.dat").read_text(encoding="utf-8")
    assert "GEPRO-" not in raw_lic_file  # DPAPI encrypted on disk

    assert bridge.save_preset({"name": "P4", "game_id": "cs2", "sensitivity": 2.0, "dpi": 800})["ok"] is True
    assert bridge.save_crosshair({"name": "CH4", "settings": {"length": 7}})["ok"] is True
    assert bridge.save_crosshair({"name": "donk", "settings": {"length": 2}, "from_catalog": True})["ok"] is True

    # Deactivate -> cleanly returns to Free
    deact = bridge.deactivate_license()
    assert deact["ok"] is True
    assert deact["data"]["license"]["is_pro"] is False


def test_win32_overlay_is_available_in_free_tier(tmp_path: Path) -> None:
    _, pub = ed25519.generate_keypair()
    lic = LicenseManager(data_dir=tmp_path, public_key_hex=pub.hex())
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path), licensing=lic)

    assert "crosshair_overlay" not in bridge.get_bootstrap()["data"]["license"]["features"]

    # Overlay start/update must NOT return PRO_REQUIRED for Free users
    called: list[str] = []
    bridge._utilities.start_overlay = lambda payload=None: (called.append("start"), {"active": True})[1]
    bridge._utilities.update_overlay = lambda payload: (called.append("update"), {"active": True})[1]
    assert bridge.start_overlay({"color": "#00ff88"})["ok"] is True
    assert bridge.update_overlay({"color": "#ff0044"})["ok"] is True
    assert called == ["start", "update"]


def test_owner_private_key_matches_embedded_public_key() -> None:
    priv_file = Path(__file__).resolve().parent.parent / "owner_tools" / "ed25519_private.key"
    if priv_file.exists():
        seed = bytes.fromhex(priv_file.read_text(encoding="utf-8").strip())
        assert ed25519.public_key_from_seed(seed).hex() == PRO_PUBLIC_KEY_HEX
