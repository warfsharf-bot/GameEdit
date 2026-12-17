"""Security hardening and performance regression tests for GameEdit."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.game_optimizer import GameAutoOptimizer
from app.core.google_auth import GoogleAuthService, _default_fetch_avatar_data_url
from app.core.security import (
    resolve_system_binary,
    sanitize_export_filename,
    seal_oauth_payload,
    unseal_oauth_payload,
    validate_game_config_path,
)
from app.storage.store import LocalStore


def test_export_filename_sanitization_blocks_traversal_and_executables() -> None:
    assert sanitize_export_filename("../../Startup/evil.bat") == "evil.txt"
    assert sanitize_export_filename(r"C:\Windows\System32\cmd.exe") == "cmd.txt"
    assert sanitize_export_filename("autoexec.cfg") == "autoexec.cfg"
    assert sanitize_export_filename("gameedit-crosshairs.json") == "gameedit-crosshairs.json"
    assert sanitize_export_filename("...hidden") == "hidden.txt"
    assert sanitize_export_filename("") == "export.txt"


def test_game_config_path_validation_blocks_system_paths_and_executables(tmp_path: Path) -> None:
    exe_file = tmp_path / "malware.exe"
    exe_file.write_bytes(b"MZ")
    with pytest.raises(ValueError):
        validate_game_config_path(exe_file)

    bat_file = tmp_path / "payload.bat"
    bat_file.write_text("echo hi", encoding="utf-8")
    with pytest.raises(ValueError):
        validate_game_config_path(bat_file)

    if sys.platform == "win32":
        with pytest.raises(PermissionError):
            validate_game_config_path(Path(r"C:\Windows\win.ini"))

    good_cfg = tmp_path / "GameUserSettings.ini"
    good_cfg.write_text("[ScalabilityGroups]\n", encoding="utf-8")
    assert validate_game_config_path(good_cfg) == good_cfg.resolve()


def test_open_config_folder_blocks_arbitrary_system_directories(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    target = r"C:\Windows\System32" if sys.platform == "win32" else "/etc"
    res = bridge.open_config_folder({"path": target})
    assert res["ok"] is False
    assert "поддерживаемых игр" in res["error"]


def test_backup_restore_blocks_manifest_path_traversal(tmp_path: Path) -> None:
    opt = GameAutoOptimizer(backup_root=tmp_path / "backups")
    bdir = tmp_path / "backups" / "valorant"
    bdir.mkdir(parents=True, exist_ok=True)
    evil_target = tmp_path / "target.ini"
    evil_target.write_text("clean", encoding="utf-8")
    (bdir / "manifest.json").write_text(
        json.dumps(
            {
                "game_id": "valorant",
                "files": [
                    {
                        "original_path": str(evil_target),
                        "backup_file": "../../outside.ini",
                        "existed": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(PermissionError):
        opt.restore("valorant")


def test_sealed_oauth_payload_and_no_plaintext_bundled_secret() -> None:
    blob = seal_oauth_payload("12345-test.apps.googleusercontent.com", "GOCSPX-secret-value")
    assert b"GOCSPX-secret-value" not in blob
    assert b"12345-test" not in blob
    cid, secret = unseal_oauth_payload(blob)
    assert cid == "12345-test.apps.googleusercontent.com"
    assert secret == "GOCSPX-secret-value"

    with pytest.raises(ValueError):
        unseal_oauth_payload(b"BAD_HEADER_DATA")

    # Plaintext bundled OAuth JSON must not sit in app/data/
    assert not (CONFIG.base_dir / "app" / "data" / "google_oauth.json").exists()
    if (CONFIG.base_dir / "app" / "data" / "oauth.dat").exists():
        svc = GoogleAuthService(data_dir=CONFIG.user_data_dir)
        cfg = svc.load_config()
        assert cfg.is_configured is True


def test_avatar_download_ssrf_guard() -> None:
    assert _default_fetch_avatar_data_url("http://127.0.0.1:8765/secret") == ""
    assert _default_fetch_avatar_data_url("https://evil.example.com/avatar.png") == ""
    assert _default_fetch_avatar_data_url("file:///C:/Windows/win.ini") == ""


def test_import_size_limits_prevent_dos(tmp_path: Path) -> None:
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path))
    oversized = '{"presets": [' + (" " * (1024 * 1024 + 100)) + "]}"
    res1 = bridge.import_presets({"content": oversized})
    assert res1["ok"] is False
    res2 = bridge.import_crosshairs({"content": oversized})
    assert res2["ok"] is False


def test_local_store_skips_redundant_writes_on_unchanged_updates(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path)
    store.update_preferences({"last_sensitivity": 1.5})
    state_file = tmp_path / "state.json"
    assert state_file.exists()

    writes = 0
    orig_save = store._save

    def counting_save() -> None:
        nonlocal writes
        writes += 1
        orig_save()

    store._save = counting_save  # type: ignore[method-assign]

    # Updating with identical value should NOT touch disk
    store.update_preferences({"last_sensitivity": 1.5})
    store.update_crosshair_settings({"length": 4})
    assert writes == 0

    # Updating with a new value writes once
    store.update_preferences({"last_sensitivity": 2.0})
    assert writes == 1


def test_system_binary_resolution_and_frontend_csp() -> None:
    if sys.platform == "win32":
        resolved = resolve_system_binary("powercfg")
        assert resolved.lower().endswith(r"\system32\powercfg.exe")

    index_html = (CONFIG.ui_dir / "index.html").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in index_html
    assert "script-src 'self'" in index_html
    assert "object-src 'none'" in index_html

    app_js = (CONFIG.ui_dir / "js" / "app.js").read_text(encoding="utf-8")
    assert "escapeHtml(err.message)" in app_js
