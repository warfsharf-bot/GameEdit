"""Tests for real Google OAuth 2.0 (PKCE) accounts, guest migration, themes, crosshairs, and UI assets."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.google_auth import (
    GOOGLE_REVOKE_URL,
    GOOGLE_TOKEN_URL,
    GOOGLE_USERINFO_URL,
    GoogleAuthService,
    generate_pkce_pair,
    parse_google_oauth_json,
)
from app.storage.store import LocalStore, VALID_LOGOS, VALID_THEMES


def _make_mock_google_bridge(tmp_path: Path) -> tuple[AppBridge, dict[str, Any]]:
    """Build an AppBridge backed by a real loopback HTTP OAuth server with mocked Google HTTP endpoints."""
    state: dict[str, Any] = {
        "opened_urls": [],
        "token_requests": [],
        "revoked_tokens": [],
        "current_user": {
            "sub": "108492001122334455",
            "email": "pro.player@gmail.com",
            "email_verified": True,
            "name": "Alex Pro",
            "picture": "https://lh3.googleusercontent.com/a/fake-avatar=s96-c",
        },
    }

    def fake_post(url: str, form: dict[str, str]) -> dict[str, Any]:
        if url == GOOGLE_TOKEN_URL:
            state["token_requests"].append(dict(form))
            return {
                "access_token": f"ya29.mock-{state['current_user']['sub']}",
                "refresh_token": f"1//mock-refresh-{state['current_user']['sub']}",
                "expires_in": 3600,
                "scope": "openid email profile",
            }
        if url == GOOGLE_REVOKE_URL:
            state["revoked_tokens"].append(form.get("token", ""))
            return {}
        raise AssertionError(f"Unexpected POST url: {url}")

    def fake_get(url: str, headers: dict[str, str]) -> dict[str, Any]:
        if url == GOOGLE_USERINFO_URL:
            assert headers.get("Authorization", "").startswith("Bearer ya29.mock-")
            return dict(state["current_user"])
        raise AssertionError(f"Unexpected GET url: {url}")

    def fake_avatar(_url: str) -> str:
        return "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="

    def fake_browser(url: str) -> bool:
        state["opened_urls"].append(url)
        return True

    store = LocalStore(data_dir=tmp_path)
    google_auth = GoogleAuthService(
        data_dir=tmp_path,
        bundled_config_file=tmp_path / "nonexistent_bundled.json",
        http_post_form=fake_post,
        http_get_json=fake_get,
        fetch_avatar_data_url=fake_avatar,
        open_browser=fake_browser,
    )
    bridge = AppBridge(store=store, google_auth=google_auth)
    return bridge, state


def _complete_loopback_login(bridge: AppBridge, opened_urls: list[str]) -> dict[str, Any]:
    """Start OAuth flow, simulate Google redirecting to loopback callback, and poll completed status."""
    started = bridge.start_google_auth()
    assert started["ok"] is True
    assert started["data"]["status"] == "pending"

    auth_url = started["data"]["auth_url"]
    assert opened_urls[-1] == auth_url
    parsed = urllib.parse.urlparse(auth_url)
    qs = urllib.parse.parse_qs(parsed.query)
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["response_type"] == ["code"]
    assert "openid" in qs["scope"][0]

    redirect_uri = qs["redirect_uri"][0]
    oauth_state = qs["state"][0]
    callback_url = f"{redirect_uri}?code=4/mock-auth-code&state={urllib.parse.quote(oauth_state)}"

    with urllib.request.urlopen(callback_url, timeout=5) as resp:
        assert resp.status == 200
        body = resp.read().decode("utf-8")
        assert "GameEdit" in body

    status = bridge.get_google_auth_status()
    assert status["ok"] is True
    assert status["data"]["status"] == "completed"
    return status["data"]


def test_pkce_and_google_oauth_json_parsing() -> None:
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert len(challenge) >= 43
    assert verifier != challenge

    installed_json = json.dumps(
        {
            "installed": {
                "client_id": "1234567890-abc123.apps.googleusercontent.com",
                "client_secret": "GOCSPX-testsecret",
            }
        }
    )
    cid, secret = parse_google_oauth_json(installed_json)
    assert cid == "1234567890-abc123.apps.googleusercontent.com"
    assert secret == "GOCSPX-testsecret"


def test_google_oauth_full_lifecycle_guest_migration_and_isolation(tmp_path: Path) -> None:
    # Seed legacy v1 state to ensure seamless migration into guest, then into first Google account
    v1_state = {
        "version": 1,
        "preferences": {"last_source_game": "rust", "last_sensitivity": 0.42},
        "presets": [
            {
                "id": "p1",
                "name": "Legacy Rust",
                "game_id": "rust",
                "game_name": "Rust",
                "sensitivity": 0.42,
                "dpi": 800,
                "fov": 90.0,
                "cm_per_360": 35.0,
            }
        ],
        "history": [],
    }
    (tmp_path / "state.json").write_text(json.dumps(v1_state), encoding="utf-8")

    bridge, mock_state = _make_mock_google_bridge(tmp_path)
    boot = bridge.get_bootstrap()
    assert boot["ok"] is True
    assert boot["data"]["accounts"] == []  # No fake local accounts!
    assert boot["data"]["active_account"]["is_guest"] is True
    assert boot["data"]["google_auth"]["configured"] is False
    assert len(boot["data"]["presets"]) == 1

    # Starting Google Auth before configuring Client ID fails cleanly with helpful message
    unconfigured = bridge.start_google_auth()
    assert unconfigured["ok"] is False

    # Configure via official Google Cloud client_secret JSON format
    cfg_res = bridge.save_google_oauth_config(
        {
            "json_content": json.dumps(
                {
                    "installed": {
                        "client_id": "999999999-gameedit.apps.googleusercontent.com",
                        "client_secret": "GOCSPX-gameedit-secret",
                    }
                }
            )
        }
    )
    assert cfg_res["ok"] is True
    assert cfg_res["data"]["configured"] is True

    # Set theme while in Guest mode before registering with Google
    upd = bridge.update_account({"theme": "crimson_esports"})
    assert upd["ok"] is True
    assert upd["data"]["active_account"]["theme"] == "crimson_esports"

    # 1. Register / Sign in with first Google account -> inherits guest preset & theme!
    completed1 = _complete_loopback_login(bridge, mock_state["opened_urls"])
    acc1 = completed1["bundle"]["active_account"]
    assert acc1["is_google"] is True
    assert acc1["email"] == "pro.player@gmail.com"
    assert acc1["name"] == "Alex Pro"
    assert acc1["theme"] == "crimson_esports"
    assert acc1["picture_data"].startswith("data:image/png;base64,")
    assert len(completed1["bundle"]["presets"]) == 1
    assert completed1["bundle"]["presets"][0]["name"] == "Legacy Rust"
    assert len(completed1["bundle"]["accounts"]) == 1

    # Verify token was exchanged with PKCE code_verifier & stored encrypted on disk
    assert mock_state["token_requests"][-1]["grant_type"] == "authorization_code"
    assert len(mock_state["token_requests"][-1]["code_verifier"]) >= 43
    raw_token_file = (tmp_path / "google_tokens.json").read_text(encoding="utf-8")
    assert "ya29.mock-" not in raw_token_file  # Never stored in plaintext!

    # 2. Add a second Google account -> isolated presets & crosshairs
    mock_state["current_user"] = {
        "sub": "999888777666555444",
        "email": "smurf.fps@gmail.com",
        "email_verified": True,
        "name": "Smurf FPS",
        "picture": "",
    }
    completed2 = _complete_loopback_login(bridge, mock_state["opened_urls"])
    acc2 = completed2["bundle"]["active_account"]
    assert acc2["email"] == "smurf.fps@gmail.com"
    assert completed2["bundle"]["presets"] == []
    assert len(completed2["bundle"]["accounts"]) == 2

    # Update crosshair settings on second Google account
    ch = bridge.update_crosshair_settings({"length": 6, "colorIdx": 2})
    assert ch["ok"] is True
    assert ch["data"]["length"] == 6

    # Switch back to first Google account -> Legacy Rust preset returns, crosshair stays isolated
    sw = bridge.switch_account({"account_id": acc1["id"]})
    assert sw["ok"] is True
    assert sw["data"]["active_account"]["email"] == "pro.player@gmail.com"
    assert len(sw["data"]["presets"]) == 1
    assert sw["data"]["crosshair_settings"]["length"] == 4

    # Refresh profile from Google (name updated on Google side)
    mock_state["current_user"] = {
        "sub": "108492001122334455",
        "email": "pro.player@gmail.com",
        "email_verified": True,
        "name": "Alex Pro Updated",
        "picture": "https://lh3.googleusercontent.com/a/fake-avatar=s96-c",
    }
    refreshed = bridge.refresh_google_account({"account_id": acc1["id"]})
    assert refreshed["ok"] is True
    assert refreshed["data"]["active_account"]["name"] == "Alex Pro Updated"

    # Sign out both Google accounts -> revokes tokens & cleanly returns to Guest mode
    out1 = bridge.sign_out_google_account({"account_id": acc1["id"]})
    assert out1["ok"] is True
    assert len(out1["data"]["accounts"]) == 1
    assert out1["data"]["active_account"]["email"] == "smurf.fps@gmail.com"
    assert "1//mock-refresh-108492001122334455" in mock_state["revoked_tokens"]

    out2 = bridge.sign_out_google_account({"account_id": acc2["id"]})
    assert out2["ok"] is True
    assert out2["data"]["accounts"] == []
    assert out2["data"]["active_account"]["is_guest"] is True
    assert "1//mock-refresh-999888777666555444" in mock_state["revoked_tokens"]

    bridge.shutdown()


def test_navigation_structure_and_visual_assets_exist(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    boot = bridge.get_bootstrap()
    assert boot["ok"] is True

    modules = boot["data"]["modules"]
    mod_ids = [m["id"] for m in modules]
    assert "utilities" not in mod_ids
    assert mod_ids == ["converter", "games", "crosshair", "windows_tweaks", "profiles", "mouse_lab", "settings"]

    settings_mod = next(m for m in modules if m["id"] == "settings")
    assert settings_mod["position"] == "bottom"

    for logo_id in VALID_LOGOS:
        assert (CONFIG.ui_dir / "assets" / "logos" / f"{logo_id}.svg").exists()
    assert len(VALID_THEMES) == 8
    assert "obsidian_dark" in VALID_THEMES
    assert "custom" in VALID_THEMES
    for banner in ("converter", "games", "crosshair", "tweaks", "profiles", "settings"):
        assert (CONFIG.ui_dir / "assets" / "banners" / f"{banner}.svg").exists()
    assert (CONFIG.ui_dir / "js" / "banners.js").exists()
    tokens_css = (CONFIG.ui_dir / "css" / "tokens.css").read_text(encoding="utf-8")
    assert 'data-theme="obsidian_dark"' in tokens_css
    assert "--banner-bg-1" in tokens_css

    # Verify Windows .ico app icon exists with valid ICO header
    assert CONFIG.icon_file.exists()
    ico_bytes = CONFIG.icon_file.read_bytes()
    assert ico_bytes[:4] == b"\x00\x00\x01\x00"

    # Verify logo selector, fake local account creation, and developer OAuth modals are absent from Settings UI
    settings_js = (CONFIG.ui_dir / "js" / "modules" / "settings.js").read_text(encoding="utf-8")
    assert "data-select-logo" not in settings_js
    assert "logo-grid" not in settings_js
    assert "createAccount" not in settings_js
    assert "client_secret" not in settings_js
    assert "startGoogleAuth" in settings_js

    # Verify every game in games.json has an official logo icon in ui/assets/game_icons/
    icons_dir = CONFIG.ui_dir / "assets" / "game_icons"
    for game in boot["data"]["games"]:
        gid = game["id"]
        icon_file = icons_dir / f"{gid}.png"
        assert icon_file.exists() and icon_file.stat().st_size > 1000, f"Missing logo for {gid}"


def test_saved_crosshairs_catalog_export_import_and_google_account_isolation(tmp_path: Path) -> None:
    bridge, mock_state = _make_mock_google_bridge(tmp_path)
    bridge.save_google_oauth_config(
        {"client_id": "111222333-test.apps.googleusercontent.com", "client_secret": "GOCSPX-secret"}
    )
    first = _complete_loopback_login(bridge, mock_state["opened_urls"])
    acc1_id = first["bundle"]["active_account"]["id"]

    boot = bridge.get_bootstrap()
    assert boot["ok"] is True

    catalog = boot["data"]["crosshair_catalog"]
    assert len(catalog) >= 18
    assert any(item["id"] == "pro_donk" for item in catalog)
    assert any(item["id"] == "val_tenz" for item in catalog)
    assert boot["data"]["saved_crosshairs"] == []

    # Save a custom crosshair on first Google account
    saved = bridge.save_crosshair(
        {
            "name": "Мой CS2 Rifle",
            "game": "CS2",
            "tag": "Rifle",
            "notes": "4:3 1280x960",
            "settings": {
                "length": 3,
                "thickness": 1,
                "gap": -2,
                "outline": True,
                "dot": False,
                "tStyle": False,
                "alpha": 255,
                "colorIdx": 1,
            },
        }
    )
    assert saved["ok"] is True
    ch_id = saved["data"]["id"]
    assert saved["data"]["name"] == "Мой CS2 Rifle"
    assert saved["data"]["settings"]["colorIdx"] == 1

    # Update the same crosshair in-place by ID
    updated = bridge.save_crosshair(
        {
            "id": ch_id,
            "name": "Мой CS2 Rifle v2",
            "game": "CS2",
            "tag": "Main",
            "settings": {"length": 2.5, "thickness": 0.5, "gap": -3, "colorIdx": 0},
        }
    )
    assert updated["ok"] is True
    assert updated["data"]["id"] == ch_id
    listed = bridge.list_saved_crosshairs()
    assert listed["ok"] is True
    assert len(listed["data"]) == 1
    assert listed["data"][0]["name"] == "Мой CS2 Rifle v2"

    # Export JSON
    exported = bridge.export_crosshairs()
    assert exported["ok"] is True
    export_json = exported["data"]["content"]

    # Sign in with a second Google account -> saved crosshairs should be isolated (empty)
    mock_state["current_user"] = {
        "sub": "200000000000000002",
        "email": "alt.account@gmail.com",
        "email_verified": True,
        "name": "Alt Player",
        "picture": "",
    }
    second = _complete_loopback_login(bridge, mock_state["opened_urls"])
    assert second["bundle"]["saved_crosshairs"] == []

    # Import exported JSON into second Google account, then verify deduplication on second import
    imp1 = bridge.import_crosshairs({"content": export_json})
    assert imp1["ok"] is True
    assert imp1["data"]["added"] == 1
    assert len(imp1["data"]["crosshairs"]) == 1

    imp2 = bridge.import_crosshairs({"content": export_json})
    assert imp2["ok"] is True
    assert imp2["data"]["added"] == 0

    # Delete on second account, verify first Google account still has its saved crosshair
    alt_ch_id = imp1["data"]["crosshairs"][0]["id"]
    deleted = bridge.delete_saved_crosshair({"id": alt_ch_id})
    assert deleted["ok"] is True
    assert deleted["data"]["deleted"] is True
    assert bridge.list_saved_crosshairs()["data"] == []

    sw = bridge.switch_account({"account_id": acc1_id})
    assert sw["ok"] is True
    assert len(sw["data"]["saved_crosshairs"]) == 1
    assert sw["data"]["active_account"]["crosshairs_count"] == 1

    bridge.shutdown()


def test_google_oauth_rejects_csrf_state_mismatch_and_handles_cancel(tmp_path: Path) -> None:
    bridge, mock_state = _make_mock_google_bridge(tmp_path)
    bridge.save_google_oauth_config(
        {"client_id": "111222333-csrf.apps.googleusercontent.com", "client_secret": "GOCSPX-secret"}
    )

    started = bridge.start_google_auth()
    assert started["ok"] is True
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(started["data"]["auth_url"]).query)
    redirect_uri = qs["redirect_uri"][0]

    # Send tampered state -> server rejects with 400 and records security error
    tampered_url = f"{redirect_uri}?code=4/fake&state=wrong_state"
    try:
        urllib.request.urlopen(tampered_url, timeout=5)
        raise AssertionError("Expected HTTP 400 on state mismatch")
    except urllib.error.HTTPError as exc:
        assert exc.code == 400

    st = bridge.get_google_auth_status()
    assert st["ok"] is True
    assert st["data"]["status"] == "error"
    assert "state" in st["data"]["error"].lower()

    # Start again and cancel cleanly from UI
    started2 = bridge.start_google_auth()
    assert started2["ok"] is True
    cancelled = bridge.cancel_google_auth()
    assert cancelled["ok"] is True
    assert cancelled["data"]["status"] == "cancelled"
    assert bridge.list_accounts()["data"] == []

    bridge.shutdown()


def test_obsidian_dark_and_custom_theme_persistence_and_sanitization(tmp_path: Path) -> None:
    bridge, mock_state = _make_mock_google_bridge(tmp_path)
    bridge.save_google_oauth_config(
        {"client_id": "111222333-theme.apps.googleusercontent.com", "client_secret": "GOCSPX-secret"}
    )

    # 1. Switch to the new pure Obsidian Dark theme
    dark_res = bridge.update_account({"theme": "obsidian_dark"})
    assert dark_res["ok"] is True
    assert dark_res["data"]["active_account"]["theme"] == "obsidian_dark"

    # 2. Configure a full custom theme with both valid and out-of-range/malformed inputs
    custom_res = bridge.update_account(
        {
            "theme": "custom",
            "custom_theme": {
                "name": "  OLED Neon Lime  ",
                "bg_app": "#050507",
                "bg_sidebar": "#0A0A0D",
                "bg_surface": "#121218",
                "bg_input": "not-a-color",
                "accent": "#22FF66",
                "accent_secondary": "#00D4FF",
                "text_primary": "#FAFAFA",
                "text_secondary": "#A1A1AA",
                "border_color": "#22FF66",
                "banner_auto": False,
                "banner_bg_1": "#08120B",
                "banner_bg_2": "#091820",
                "banner_art_opacity": 140,
                "glow_intensity": -25,
                "border_strength": 150,
                "radius": 99,
                "font_preset": "mono",
            },
        }
    )
    assert custom_res["ok"] is True
    ct = custom_res["data"]["active_account"]["custom_theme"]
    assert custom_res["data"]["active_account"]["theme"] == "custom"
    assert ct["name"] == "OLED Neon Lime"
    assert ct["bg_app"] == "#050507"
    assert ct["bg_sidebar"] == "#0a0a0d"
    assert ct["bg_input"] == "#0f121a"  # sanitized fallback
    assert ct["accent"] == "#22ff66"
    assert ct["banner_auto"] is False
    assert ct["banner_bg_1"] == "#08120b"
    assert ct["banner_art_opacity"] == 100  # clamped
    assert ct["glow_intensity"] == 0  # clamped
    assert ct["border_strength"] == 150
    assert ct["radius"] == 24  # clamped
    assert ct["font_preset"] == "mono"

    # 3. Verify persistence across fresh LocalStore reload
    reloaded = LocalStore(data_dir=tmp_path)
    reloaded_acc = reloaded.get_active_account()
    assert reloaded_acc["theme"] == "custom"
    assert reloaded_acc["custom_theme"]["name"] == "OLED Neon Lime"
    assert reloaded_acc["custom_theme"]["accent"] == "#22ff66"
    assert reloaded_acc["custom_theme"]["banner_auto"] is False

    # 4. Verify guest -> Google migration inherits custom theme too
    completed = _complete_loopback_login(bridge, mock_state["opened_urls"])
    google_acc = completed["bundle"]["active_account"]
    assert google_acc["theme"] == "custom"
    assert google_acc["custom_theme"]["name"] == "OLED Neon Lime"
    assert google_acc["custom_theme"]["font_preset"] == "mono"

    bridge.shutdown()
