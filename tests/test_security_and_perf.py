"""Security hardening and performance regression tests for GameEdit."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.game_optimizer import GameAutoOptimizer
from app.core.security import (
    resolve_system_binary,
    sanitize_export_filename,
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


def test_no_oauth_or_secret_blobs_in_open_source_repo() -> None:
    # No Google OAuth binaries, client secrets, or legacy licensing/ad modules remain in the repo
    assert not (CONFIG.base_dir / "app" / "data" / "google_oauth.json").exists()
    assert not (CONFIG.base_dir / "app" / "data" / "oauth.dat").exists()
    assert not (CONFIG.base_dir / "app" / "data" / "monetization.json").exists()
    assert not (CONFIG.base_dir / "app" / "core" / "google_auth.py").exists()
    assert not (CONFIG.base_dir / "app" / "core" / "licensing.py").exists()
    assert not (CONFIG.base_dir / "app" / "core" / "monetization.py").exists()
    assert not (CONFIG.ui_dir / "js" / "ads.js").exists()
    assert not (CONFIG.ui_dir / "js" / "modules" / "admin.js").exists()

    # CSP must not whitelist external Google avatar hosts anymore
    index_html = (CONFIG.ui_dir / "index.html").read_text(encoding="utf-8")
    main_py = (CONFIG.base_dir / "main.py").read_text(encoding="utf-8")
    assert "googleusercontent.com" not in index_html
    assert "googleusercontent.com" not in main_py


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
    assert "script-src 'self' 'unsafe-eval'" in index_html
    assert "object-src 'none'" in index_html

    app_js = (CONFIG.ui_dir / "js" / "app.js").read_text(encoding="utf-8")
    assert "escapeHtml(err.message)" in app_js


def test_bridge_js_appbridge_and_web_server_endpoint_parity() -> None:
    import re

    bridge_js = (CONFIG.ui_dir / "js" / "bridge.js").read_text(encoding="utf-8")
    main_py = (CONFIG.base_dir / "main.py").read_text(encoding="utf-8")

    # Guard against PyWebView cold-start HTTP 405 race
    assert 'typeof window.pywebview.api[method] === "function"' in bridge_js

    invoked_methods = set(re.findall(r'invoke\("([a-z0-9_]+)"', bridge_js))
    assert len(invoked_methods) >= 40

    missing_on_bridge = [m for m in sorted(invoked_methods) if not hasattr(AppBridge, m)]
    assert missing_on_bridge == [], f"Methods missing on AppBridge: {missing_on_bridge}"

    missing_in_web = [m for m in sorted(invoked_methods) if f'"{m}":' not in main_py]
    assert missing_in_web == [], f"Methods missing in main.py --web allowed_methods: {missing_in_web}"


def test_restore_game_id_traversal_blocked_across_all_config_services(tmp_path: Path) -> None:
    from app.core.config_builder import ConfigBuilderService
    from app.core.config_sens import ConfigSensitivityService

    opt = GameAutoOptimizer(backup_root=tmp_path / "opt_bak")
    sens = ConfigSensitivityService(optimizer=opt, backup_root=tmp_path / "sens_bak")
    builder = ConfigBuilderService(optimizer=opt, backup_root=tmp_path / "bld_bak")

    for svc_fn in (opt.restore, sens.restore_sensitivity, builder.restore):
        with pytest.raises(PermissionError):
            svc_fn("../../outside")


def test_updater_blocks_unsigned_release_traversal_and_verifies_prerelease(tmp_path: Path) -> None:
    from app.core.updater import AppUpdaterService, UpdateError, build_swap_script, is_newer_version, validate_version_str

    assert is_newer_version("1.2.0-beta.10", "1.2.0-beta.2") is True
    assert is_newer_version("1.2.0-beta.2", "1.2.0-beta.10") is False

    with pytest.raises(UpdateError):
        validate_version_str("1.2.0/../../evil")

    fake_unsigned_release = {
        "tag_name": "v1.2.0",
        "body": "Unsigned release",
        "assets": [
            {
                "name": "GameEdit_Update_v1.2.0.zip",
                "size": 1024,
                "digest": "sha256:" + ("a" * 64),
                "browser_download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.2.0/GameEdit_Update_v1.2.0.zip",
            }
        ],
    }
    install_dir = tmp_path / "install"
    install_dir.mkdir()
    svc = AppUpdaterService(
        current_version="1.1.0",
        updates_dir=tmp_path / "updates",
        install_dir=install_dir,
        is_frozen=True,
        http_get_text=lambda _url: json.dumps(fake_unsigned_release),
    )
    st = svc.check_for_updates()
    assert st["update_available"] is True
    assert st["verified_signature"] is False
    with pytest.raises(PermissionError, match="Ed25519"):
        svc.start_update(sync=True)

    script = build_swap_script(
        parent_pid=42,
        install_dir=tmp_path / "install",
        payload_dir=tmp_path / "payload",
        staging_dir=tmp_path / "stage",
        new_version="1.2.0",
        log_path=tmp_path / "u.log",
        expected_exe_sha256="b" * 64,
    )
    assert "Move-WithRetry" in script
    assert "Get-FileHash" in script
    assert "b" * 64 in script


def test_game_watcher_persists_across_store_reload_and_exits_cleanly(tmp_path: Path) -> None:
    from app.core.game_watcher import GameWatcherService

    store1 = LocalStore(data_dir=tmp_path)
    store1.update_game_watcher_config(
        {
            "enabled": True,
            "poll_interval_sec": 4.0,
            "rules": {"cs2": {"enabled": True, "auto_overlay": True, "crosshair_id": "ch1"}},
        }
    )
    store2 = LocalStore(data_dir=tmp_path)
    loaded = store2.get_game_watcher_config()
    assert loaded["enabled"] is True
    assert loaded["rules"]["cs2"]["auto_overlay"] is True

    exited_calls: list[tuple[str, bool]] = []
    procs = {"cs2.exe", "javaw.exe"}
    watcher = GameWatcherService(
        initial_config=loaded,
        on_game_entered=lambda gid, _r: f"in:{gid}",
        on_game_exited=lambda gid, stop_ov: (exited_calls.append((gid, stop_ov)), f"out:{gid}")[1],
        process_lister=lambda: set(procs),
    )
    watcher.scan_once(trigger_actions=True)
    # CS2 closes while unruled Minecraft (javaw.exe) remains open -> overlay MUST still stop
    procs.remove("cs2.exe")
    watcher.scan_once(trigger_actions=True)
    assert exited_calls == [("cs2", True)]


def test_tarkov_bom_json_patch_and_free_import_cap_and_secret_packaging_guard(tmp_path: Path) -> None:
    from app.core.config_builder import ConfigBuilderService
    from owner_tools.package_update import package_update

    # 1. Tarkov Graphics.ini with UTF-8 BOM preserves DisplayIndex and updates Resolution
    eft_dir = tmp_path / "eft"
    eft_dir.mkdir()
    gfx = eft_dir / "Graphics.ini"
    gfx.write_bytes(
        b"\xef\xbb\xbf"
        + json.dumps(
            {
                "Version": 2,
                "DisplaySettings": {"DisplayIndex": 1, "AspectRatio": 0, "Resolution": {"Width": 1920, "Height": 1080}},
            }
        ).encode("utf-8")
    )
    builder = ConfigBuilderService(
        optimizer=GameAutoOptimizer(backup_root=tmp_path / "opt"),
        backup_root=tmp_path / "bld",
    )
    builder.install("tarkov", {"values": {"resolution": "2560x1440", "fullscreen_mode": "0"}}, custom_dir=str(eft_dir))
    patched = json.loads(gfx.read_text(encoding="utf-8"))
    assert patched["DisplaySettings"]["DisplayIndex"] == 1
    assert patched["DisplaySettings"]["Resolution"] == {"Width": 2560, "Height": 1440}

    # 2. Batch import allows full preset storage (no arbitrary 3-preset cap)
    bridge = AppBridge(store=LocalStore(data_dir=tmp_path / "store"))
    try:
        items = [{"name": f"P{i}", "game_id": "cs2", "sensitivity": 1.0 + i * 0.1, "dpi": 800} for i in range(10)]
        res = bridge.import_presets({"content": json.dumps({"presets": items})})
        assert res["ok"] is True
        assert len(res["data"]["presets"]) == 10
    finally:
        bridge.shutdown()

    # 3. package_update refuses to pack if any secret file is inside dist/
    bad_dist = tmp_path / "dist_bad"
    (bad_dist / "_internal").mkdir(parents=True)
    (bad_dist / "GameEdit.exe").write_bytes(b"MZ")
    (bad_dist / "_internal" / "oauth.dat").write_bytes(b"SECRET")
    with pytest.raises(PermissionError):
        package_update(dist_dir=bad_dist, out_dir=tmp_path / "out", version="1.1.0")


def test_pyinstaller_spec_keeps_all_pywebview_edgechromium_runtimes() -> None:
    """pywebview's edgechromium.py calls interop_dll_path() for win-arm64, win-x64, and win-x86."""
    spec_text = (CONFIG.base_dir / "GameEdit.spec").read_text(encoding="utf-8")
    for arch in ("win-arm64", "win-x64", "win-x86"):
        assert f"runtimes/{arch}/" not in spec_text
        assert f"runtimes\\\\{arch}\\\\" not in spec_text


def test_single_instance_guard_blocks_second_launch_and_signals_primary() -> None:
    import threading
    import uuid

    from app.core.single_instance import SingleInstanceGuard

    uid = uuid.uuid4().hex
    mutex = rf"Local\GameEdit_Test_Mutex_{uid}"
    event = rf"Local\GameEdit_Test_Event_{uid}"

    activated = threading.Event()
    primary = SingleInstanceGuard(mutex_name=mutex, event_name=event)
    secondary = SingleInstanceGuard(mutex_name=mutex, event_name=event)
    try:
        assert primary.acquire() is True
        primary.start_activation_listener(activated.set)

        if sys.platform == "win32":
            assert secondary.acquire() is False
            assert secondary.signal_existing_instance("GameEdit_NonExistent_TestTitle") is True
            assert activated.wait(timeout=2.0) is True
    finally:
        secondary.release()
        primary.release()

    reacquired = SingleInstanceGuard(mutex_name=mutex, event_name=event)
    try:
        assert reacquired.acquire() is True
    finally:
        reacquired.release()


def test_ui_labels_and_installer_clean_of_removed_badges_and_legacy_copy() -> None:
    from app.core.fps_overlay import normalize_target_process

    settings_js = (CONFIG.ui_dir / "js" / "modules" / "settings.js").read_text(encoding="utf-8")
    pro_ui_js = (CONFIG.ui_dir / "js" / "pro-ui.js").read_text(encoding="utf-8")
    index_html = (CONFIG.ui_dir / "index.html").read_text(encoding="utf-8")
    fps_overlay_py = (CONFIG.base_dir / "app" / "core" / "fps_overlay.py").read_text(encoding="utf-8")
    iss_text = (CONFIG.base_dir / "installer" / "GameEdit.iss").read_text(encoding="utf-8")

    # No "Open Source", "100% локально", or awkward "без сетапа" UI labels remain
    updater_ui_js = (CONFIG.ui_dir / "js" / "updater-ui.js").read_text(encoding="utf-8")
    for content in (settings_js, pro_ui_js, index_html, updater_ui_js):
        assert "Open Source" not in content
        assert "100% локально" not in content
        assert "без сетапа" not in content.lower()

    # Installer upgrade copy has no stale Google/PRO references
    assert "Google" not in iss_text
    assert "PRO-лицензия" not in iss_text
    assert "PRO licenses" not in iss_text

    # FPS autostart resolves schtasks via System32 (never raw PATH) and sanitizes target process names
    assert 'resolve_system_binary("schtasks.exe")' in fps_overlay_py
    assert '["schtasks"' not in fps_overlay_py
    assert normalize_target_process('..\\..\\CS2.exe"\x00') == "cs2.exe"
    assert normalize_target_process("valorant") == "valorant.exe"



