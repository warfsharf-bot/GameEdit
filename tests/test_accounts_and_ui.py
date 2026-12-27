"""Tests for local workspace storage, portable backup (.gameedit), themes, crosshairs, and UI assets."""

from __future__ import annotations

import json
from pathlib import Path

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.storage.store import LocalStore, VALID_LOGOS, VALID_THEMES


def test_local_workspace_legacy_migration_and_portable_backup(tmp_path: Path) -> None:
    # Seed legacy v1 state to ensure seamless migration into the local profile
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

    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True
        assert boot["data"]["app"]["license"] == "MIT"
        assert len(boot["data"]["presets"]) == 1
        assert boot["data"]["presets"][0]["name"] == "Legacy Rust"

        upd = bridge.update_account({"theme": "crimson_esports", "name": "Pro Profile"})
        assert upd["ok"] is True
        assert upd["data"]["active_account"]["theme"] == "crimson_esports"
        assert upd["data"]["active_account"]["name"] == "Pro Profile"

        # Export full portable workspace (.gameedit)
        exp = bridge.export_workspace()
        assert exp["ok"] is True
        assert exp["data"]["filename"].endswith(".gameedit")
        bundle_json = exp["data"]["content"]

        # Import into a brand new empty store -> restores preset, theme, and name
        fresh_dir = tmp_path / "fresh_pc"
        bridge2 = AppBridge(store=LocalStore(data_dir=fresh_dir))
        try:
            imp = bridge2.import_workspace({"content": bundle_json})
            assert imp["ok"] is True
            assert imp["data"]["added_presets"] == 1
            assert imp["data"]["theme"] == "crimson_esports"
            assert imp["data"]["bundle"]["active_account"]["name"] == "Pro Profile"
        finally:
            bridge2.shutdown()
    finally:
        bridge.shutdown()


def test_navigation_structure_and_visual_assets_exist(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True

        modules = boot["data"]["modules"]
        mod_ids = [m["id"] for m in modules]
        assert "utilities" not in mod_ids
        assert "admin" not in mod_ids
        assert mod_ids == [
            "converter",
            "games",
            "crosshair",
            "windows_tweaks",
            "fps_overlay",
            "mouse_lab",
            "game_watcher",
            "profiles",
            "settings",
        ]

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

        # Verify Google OAuth and legacy ad/account widgets are completely absent from Settings UI
        settings_js = (CONFIG.ui_dir / "js" / "modules" / "settings.js").read_text(encoding="utf-8")
        assert "data-select-logo" not in settings_js
        assert "client_secret" not in settings_js
        assert "startGoogleAuth" not in settings_js
        assert "exportWorkspace" in settings_js

        # Verify every game in games.json has an official logo icon in ui/assets/game_icons/
        icons_dir = CONFIG.ui_dir / "assets" / "game_icons"
        for game in boot["data"]["games"]:
            gid = game["id"]
            icon_file = icons_dir / f"{gid}.png"
            assert icon_file.exists() and icon_file.stat().st_size > 1000, f"Missing logo for {gid}"
    finally:
        bridge.shutdown()


def test_saved_crosshairs_catalog_export_and_import_dedup(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True

        catalog = boot["data"]["crosshair_catalog"]
        assert len(catalog) >= 18
        assert any(item["id"] == "pro_donk" for item in catalog)
        assert any(item["id"] == "val_tenz" for item in catalog)
        assert boot["data"]["saved_crosshairs"] == []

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

        exported = bridge.export_crosshairs()
        assert exported["ok"] is True
        export_json = exported["data"]["content"]

        # Import into same store deduplicates cleanly
        imp_dup = bridge.import_crosshairs({"content": export_json})
        assert imp_dup["ok"] is True
        assert imp_dup["data"]["added"] == 0

        # Delete and re-import restores it
        deleted = bridge.delete_saved_crosshair({"id": ch_id})
        assert deleted["ok"] is True and deleted["data"]["deleted"] is True
        imp_new = bridge.import_crosshairs({"content": export_json})
        assert imp_new["ok"] is True
        assert imp_new["data"]["added"] == 1
    finally:
        bridge.shutdown()


def test_obsidian_dark_and_custom_theme_persistence_and_sanitization(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    try:
        dark_res = bridge.update_account({"theme": "obsidian_dark"})
        assert dark_res["ok"] is True
        assert dark_res["data"]["active_account"]["theme"] == "obsidian_dark"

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
        assert ct["bg_input"] == "#0f121a"
        assert ct["accent"] == "#22ff66"
        assert ct["banner_auto"] is False
        assert ct["banner_art_opacity"] == 100
        assert ct["glow_intensity"] == 0
        assert ct["border_strength"] == 150
        assert ct["radius"] == 24
        assert ct["font_preset"] == "mono"

        reloaded = LocalStore(data_dir=tmp_path)
        reloaded_acc = reloaded.get_active_account()
        assert reloaded_acc["theme"] == "custom"
        assert reloaded_acc["custom_theme"]["name"] == "OLED Neon Lime"
        assert reloaded_acc["custom_theme"]["accent"] == "#22ff66"
    finally:
        bridge.shutdown()
