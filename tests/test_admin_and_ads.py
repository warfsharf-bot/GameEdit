"""Tests for Owner Admin Panel access control, Ad Banner slots, and per-plan checkout URLs."""

from __future__ import annotations

import shutil
from pathlib import Path

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core import ed25519
from app.core.licensing import LicenseManager
from app.core.monetization import MonetizationService
from app.storage.store import LocalStore


def _make_monetization_bridge(tmp_path: Path) -> tuple[AppBridge, list[str]]:
    opened_urls: list[str] = []
    seed, pub = ed25519.generate_keypair()
    priv_file = tmp_path / "owner_ed25519.key"
    priv_file.write_text(seed.hex(), encoding="utf-8")

    # Copy bundled monetization.json into tmp_path so tests never mutate repo app/data/monetization.json
    tmp_bundled = tmp_path / "monetization.json"
    shutil.copy2(CONFIG.base_dir / "app" / "data" / "monetization.json", tmp_bundled)

    store = LocalStore(data_dir=tmp_path)
    lic = LicenseManager(data_dir=tmp_path, public_key_hex=pub.hex())
    mon = MonetizationService(
        data_dir=tmp_path,
        bundled_file=tmp_bundled,
        private_key_file=priv_file,
        admin_emails=frozenset({"owner@example.com"}),
        open_browser=lambda url: (opened_urls.append(url), True)[1],
    )
    bridge = AppBridge(store=store, licensing=lic, monetization=mon)
    return bridge, opened_urls


def test_admin_access_denied_for_guest_and_regular_google_users(tmp_path: Path) -> None:
    bridge, _ = _make_monetization_bridge(tmp_path)

    # Guest mode -> no admin tab, admin calls rejected, ads visible
    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    assert boot["data"]["is_admin"] is False
    assert all(m["id"] != "admin" for m in boot["data"]["modules"])
    assert "sidebar_compact" in boot["data"]["ads"]["slots"]

    assert bridge.get_admin_dashboard()["ok"] is False
    assert bridge.admin_mint_keys({"plan": "pro_lifetime"})["ok"] is False
    assert bridge.admin_grant_self_pro()["ok"] is False

    # Regular Google user -> still denied admin access
    bridge._store.upsert_google_account(
        {"google_sub": "user-123", "email": "random.buyer@gmail.com", "email_verified": True, "name": "Buyer"}
    )
    bridge._google_auth._store_tokens(
        "user-123",
        {"access_token": "tok-buyer"},
        verified_email="random.buyer@gmail.com",
        email_verified=True,
    )
    boot2 = bridge.get_bootstrap()
    assert boot2["data"]["is_admin"] is False
    assert all(m["id"] != "admin" for m in boot2["data"]["modules"])
    assert bridge.get_admin_dashboard()["ok"] is False

    # Spoofing state.json with owner email WITHOUT a real DPAPI Google OAuth token -> MUST BE DENIED!
    bridge._store.upsert_google_account(
        {"google_sub": "spoofed-sub", "email": "owner@example.com", "email_verified": True, "name": "Fake Owner"}
    )
    boot_spoof = bridge.get_bootstrap()
    assert boot_spoof["data"]["is_admin"] is False
    assert all(m["id"] != "admin" for m in boot_spoof["data"]["modules"])
    assert bridge.get_admin_dashboard()["ok"] is False
    assert bridge.admin_mint_keys({"plan": "pro_lifetime"})["ok"] is False


def test_owner_admin_panel_keys_ads_checkout_and_pro_hides_ads(tmp_path: Path) -> None:
    bridge, opened_urls = _make_monetization_bridge(tmp_path)

    # Sign in as verified owner account (with real DPAPI OAuth token)
    bridge._store.upsert_google_account(
        {"google_sub": "owner-001", "email": "owner@example.com", "email_verified": True, "name": "Owner"}
    )
    bridge._google_auth._store_tokens(
        "owner-001",
        {"access_token": "tok-owner"},
        verified_email="owner@example.com",
        email_verified=True,
    )

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    assert boot["data"]["is_admin"] is True
    assert any(m["id"] == "admin" for m in boot["data"]["modules"])

    dash = bridge.get_admin_dashboard()
    assert dash["ok"] is True
    assert dash["data"]["can_mint_keys"] is True
    assert len(dash["data"]["plans"]) == 3
    assert len(dash["data"]["ad_slots"]) == 3

    # Update checkout URL & ad slot from Admin Panel (rejects insecure http:// URL)
    bad_plans = [dict(p) for p in dash["data"]["plans"]]
    bad_plans[0]["payment_url"] = "http://insecure.example.com"
    assert bridge.admin_save_config({"plans": bad_plans})["ok"] is False

    good_plans = [dict(p) for p in dash["data"]["plans"]]
    good_plans[0]["payment_url"] = "https://t.me/gameedit_pay_bot?start=monthly"
    good_plans[1]["payment_url"] = "https://t.me/gameedit_pay_bot?start=yearly"
    good_plans[2]["payment_url"] = "https://t.me/gameedit_pay_bot"
    good_slots = [dict(s) for s in dash["data"]["ad_slots"]]
    good_slots[0]["title"] = "HyperX Sponsor"
    good_slots[0]["url"] = "https://hyperx.com"

    saved = bridge.admin_save_config(
        {"hide_ads_for_pro": True, "plans": good_plans, "ad_slots": good_slots}
    )
    assert saved["ok"] is True
    assert saved["data"]["bundle"]["ads"]["slots"]["sidebar_compact"]["title"] == "HyperX Sponsor"

    # Clicking ad slot opens validated HTTPS URL
    ad_res = bridge.open_ad_url({"slot_id": "sidebar_compact"})
    assert ad_res["ok"] is True
    assert opened_urls[-1] == "https://hyperx.com"

    # Clicking per-plan checkout opens that exact plan's URL (and auto-adds ?start=<plan_id> for bare t.me links)
    pay_res = bridge.open_pro_payment({"plan_id": "pro_yearly"})
    assert pay_res["ok"] is True
    assert opened_urls[-1] == "https://t.me/gameedit_pay_bot?start=yearly"

    pay_auto = bridge.open_pro_payment({"plan_id": "pro_lifetime"})
    assert pay_auto["ok"] is True
    assert opened_urls[-1] == "https://t.me/gameedit_pay_bot?start=pro_lifetime"

    # Mint 2 keys from Admin Panel
    minted = bridge.admin_mint_keys({"plan": "pro_monthly", "count": 2, "note": "Test batch"})
    assert minted["ok"] is True
    assert len(minted["data"]["created"]) == 2
    assert minted["data"]["created"][0]["key"].startswith("GEPRO-")

    # Grant self PRO -> ads automatically hide!
    granted = bridge.admin_grant_self_pro()
    assert granted["ok"] is True
    assert granted["data"]["bundle"]["license"]["is_pro"] is True
    assert granted["data"]["bundle"]["ads"]["slots"] == {}

    # Deactivate PRO -> Free preview restores ad banners immediately
    deact = bridge.deactivate_license()
    assert deact["ok"] is True
    assert deact["data"]["license"]["is_pro"] is False
    assert "sidebar_compact" in deact["data"]["ads"]["slots"]


def test_signed_remote_config_publish_sync_and_tamper_rejection(tmp_path: Path) -> None:
    import json
    from app.core.monetization import REMOTE_CONFIG_FILENAME, sign_remote_config, verify_remote_config

    seed, pub = ed25519.generate_keypair()
    wrong_seed, _ = ed25519.generate_keypair()

    # Owner side setup
    owner_dir = tmp_path / "owner"
    owner_dir.mkdir()
    priv_file = owner_dir / "owner.key"
    priv_file.write_text(seed.hex(), encoding="utf-8")
    owner_bundled = owner_dir / "monetization.json"
    shutil.copy2(CONFIG.base_dir / "app" / "data" / "monetization.json", owner_bundled)

    hosted_files: dict[str, str] = {}

    def fake_github(method: str, url: str, token: str, body: dict) -> dict:
        assert token == "ghp_owner_secret_token"
        assert method in ("POST", "PATCH")
        content = body["files"][REMOTE_CONFIG_FILENAME]["content"]
        raw_url = f"https://gist.githubusercontent.com/warfsharf/abc123gist/raw/{REMOTE_CONFIG_FILENAME}"
        hosted_files[raw_url] = content
        return {
            "id": "abc123gist",
            "owner": {"login": "warfsharf"},
            "files": {REMOTE_CONFIG_FILENAME: {"raw_url": raw_url}},
        }

    owner_mon = MonetizationService(
        data_dir=owner_dir,
        bundled_file=owner_bundled,
        private_key_file=priv_file,
        public_key_hex=pub.hex(),
        admin_emails=frozenset({"owner@example.com"}),
        github_request=fake_github,
    )
    owner_bridge = AppBridge(
        store=LocalStore(data_dir=owner_dir),
        licensing=LicenseManager(data_dir=owner_dir, public_key_hex=pub.hex()),
        monetization=owner_mon,
    )
    owner_bridge._store.upsert_google_account(
        {"google_sub": "owner-001", "email": "owner@example.com", "email_verified": True, "name": "Owner"}
    )
    owner_bridge._google_auth._store_tokens(
        "owner-001",
        {"access_token": "tok-owner"},
        verified_email="owner@example.com",
        email_verified=True,
    )

    # Owner updates ad banner & price, then publishes to GitHub Gist in 1 click
    dash = owner_bridge.get_admin_dashboard()["data"]
    plans = [dict(p) for p in dash["plans"]]
    plans[0]["price"] = "349 ₽"
    plans[0]["payment_url"] = "https://t.me/gameedit_shop_bot"
    slots = [dict(s) for s in dash["ad_slots"]]
    slots[1]["enabled"] = True
    slots[1]["title"] = "LIVE CLOUD BANNER"
    slots[1]["url"] = "https://partner.gg"
    assert owner_bridge.admin_save_config({"plans": plans, "ad_slots": slots})["ok"] is True

    pub_res = owner_bridge.admin_publish_gist({"github_token": "ghp_owner_secret_token"})
    assert pub_res["ok"] is True
    remote_url = pub_res["data"]["remote_config_url"]
    assert remote_url == f"https://gist.githubusercontent.com/warfsharf/abc123gist/raw/{REMOTE_CONFIG_FILENAME}"
    # GitHub token must be encrypted via DPAPI on disk, never plaintext
    assert "ghp_owner_secret_token" not in (owner_dir / "admin_publish.dat").read_text(encoding="utf-8")

    # Customer side (NO private key, starts with old bundled config pointing to remote_url)
    cust_dir = tmp_path / "customer"
    cust_dir.mkdir()
    cust_bundled = cust_dir / "monetization.json"
    bundled_data = json.loads((CONFIG.base_dir / "app" / "data" / "monetization.json").read_text(encoding="utf-8"))
    bundled_data["remote_config_url"] = remote_url
    cust_bundled.write_text(json.dumps(bundled_data, ensure_ascii=False), encoding="utf-8")

    cust_mon = MonetizationService(
        data_dir=cust_dir,
        bundled_file=cust_bundled,
        private_key_file=cust_dir / "nonexistent.key",
        public_key_hex=pub.hex(),
        http_get_text=lambda u: hosted_files[u],
    )
    cust_bridge = AppBridge(
        store=LocalStore(data_dir=cust_dir),
        licensing=LicenseManager(data_dir=cust_dir, public_key_hex=pub.hex()),
        monetization=cust_mon,
    )

    # Customer syncs Remote Config -> verifies Ed25519 signature & updates live banner + price!
    sync_res = cust_bridge.sync_remote_config()
    assert sync_res["ok"] is True
    assert sync_res["data"]["updated"] is True
    assert sync_res["data"]["bundle"]["ads"]["slots"]["main_leaderboard"]["title"] == "LIVE CLOUD BANNER"
    assert sync_res["data"]["bundle"]["license"]["plans"][0]["price"] == "349 ₽"

    # Tampered remote JSON (MITM tries to hijack payment_url!) -> REJECTED!
    tampered_env = json.loads(hosted_files[remote_url])
    tampered_env["payload"]["plans"][0]["payment_url"] = "https://attacker.evil/steal"
    hosted_files[remote_url] = json.dumps(tampered_env)
    bad_sync = cust_bridge.sync_remote_config()
    assert bad_sync["ok"] is True
    assert bad_sync["data"]["updated"] is False
    assert "недействительна" in bad_sync["data"]["error"]

    # Forged signature with attacker's key -> REJECTED!
    forged_env = sign_remote_config(wrong_seed, tampered_env["payload"])
    try:
        verify_remote_config(forged_env, public_key=pub)
        raise AssertionError("Forged remote config must be rejected")
    except PermissionError:
        pass


def test_owner_dpapi_key_import_and_clear_on_any_pc(tmp_path: Path) -> None:
    seed, pub = ed25519.generate_keypair()
    wrong_seed, _ = ed25519.generate_keypair()
    tmp_bundled = tmp_path / "monetization.json"
    shutil.copy2(CONFIG.base_dir / "app" / "data" / "monetization.json", tmp_bundled)

    mon = MonetizationService(
        data_dir=tmp_path,
        bundled_file=tmp_bundled,
        private_key_file=tmp_path / "missing.key",
        public_key_hex=pub.hex(),
        admin_emails=frozenset({"owner@example.com"}),
    )
    bridge = AppBridge(
        store=LocalStore(data_dir=tmp_path),
        licensing=LicenseManager(data_dir=tmp_path, public_key_hex=pub.hex()),
        monetization=mon,
    )
    bridge._store.upsert_google_account(
        {"google_sub": "owner-001", "email": "owner@example.com", "email_verified": True, "name": "Owner"}
    )
    bridge._google_auth._store_tokens(
        "owner-001",
        {"access_token": "tok-owner"},
        verified_email="owner@example.com",
        email_verified=True,
    )

    # Fresh PC: admin panel opens, key not connected yet
    dash = bridge.get_admin_dashboard()
    assert dash["ok"] is True
    assert dash["data"]["can_mint_keys"] is False

    # Wrong private key -> rejected!
    assert bridge.admin_import_owner_key({"hex_seed": wrong_seed.hex()})["ok"] is False

    # Real owner key -> encrypted via DPAPI, immediately unlocks minting
    imp = bridge.admin_import_owner_key({"hex_seed": seed.hex()})
    assert imp["ok"] is True
    assert imp["data"]["can_mint_keys"] is True
    assert imp["data"]["key_stored_dpapi"] is True
    assert seed.hex() not in (tmp_path / "owner_key.dat").read_text(encoding="utf-8")
    assert bridge.admin_mint_keys({"plan": "pro_lifetime"})["ok"] is True

    # Unlink from temporary PC -> cleanly disables minting again
    cleared = bridge.admin_clear_owner_key()
    assert cleared["ok"] is True
    assert cleared["data"]["can_mint_keys"] is False
