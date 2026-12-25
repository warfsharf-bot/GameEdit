"""Unit tests for the GameEdit in-place (no-Setup) app updater."""

from __future__ import annotations

import hashlib
import json
import urllib.error
import zipfile
from pathlib import Path

import pytest

from app.api.bridge import AppBridge
from app.core import ed25519
from app.core.updater import (
    AppUpdaterService,
    UpdateError,
    build_swap_script,
    is_newer_version,
    safe_extract_update_zip,
    sign_update_manifest,
    verify_update_manifest,
)
from owner_tools.package_update import package_update


def _make_valid_update_zip(zip_path: Path, *, nested: bool = False) -> tuple[int, str]:
    prefix = "GameEdit/" if nested else ""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{prefix}GameEdit.exe", b"MZ-FAKE-EXE-v1.1.0")
        zf.writestr(f"{prefix}GameEdit.exe.config", b"<configuration/>")
        zf.writestr(f"{prefix}_internal/ui/index.html", b"<html>v1.1.0</html>")
        zf.writestr(f"{prefix}_internal/python312.dll", b"FAKE-DLL")
    raw = zip_path.read_bytes()
    return len(raw), hashlib.sha256(raw).hexdigest()


def test_version_comparison() -> None:
    assert is_newer_version("1.0.1", "1.0.0") is True
    assert is_newer_version("v1.2.0", "1.0.9") is True
    assert is_newer_version("2.0.0", "1.9.9") is True
    assert is_newer_version("1.0.0", "1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False
    assert is_newer_version("1.0.0", "1.0.0-beta.1") is True
    assert is_newer_version("1.0.0-beta.1", "1.0.0") is False


def test_signed_manifest_roundtrip_and_tamper_rejection() -> None:
    seed = bytes(range(1, 33))
    pub = ed25519.public_key_from_seed(seed)
    sha = "a" * 64
    env = sign_update_manifest(
        seed,
        {
            "version": "v1.2.0",
            "download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.2.0/GameEdit_Update_v1.2.0.zip",
            "sha256": sha,
            "size_bytes": 123456,
            "release_notes": "New updater!",
        },
    )
    verified = verify_update_manifest(env, public_key=pub)
    assert verified["version"] == "1.2.0"
    assert verified["sha256"] == sha
    assert verified["verified_signature"] is True

    # Tamper with download_url -> must fail Ed25519 verification
    tampered = json.loads(json.dumps(env))
    tampered["payload"]["download_url"] = "https://evil.example.com/fake.zip"
    with pytest.raises(PermissionError):
        verify_update_manifest(tampered, public_key=pub)

    # HTTP URL rejected during signing
    with pytest.raises(UpdateError):
        sign_update_manifest(
            seed,
            {"version": "1.2.0", "download_url": "http://insecure.example/a.zip", "sha256": sha},
        )


def test_safe_extract_zip_flat_nested_and_zipslip(tmp_path: Path) -> None:
    flat_zip = tmp_path / "flat.zip"
    _make_valid_update_zip(flat_zip, nested=False)
    payload_flat = safe_extract_update_zip(flat_zip, tmp_path / "out_flat")
    assert (payload_flat / "GameEdit.exe").is_file()
    assert (payload_flat / "_internal" / "ui" / "index.html").is_file()

    nested_zip = tmp_path / "nested.zip"
    _make_valid_update_zip(nested_zip, nested=True)
    payload_nested = safe_extract_update_zip(nested_zip, tmp_path / "out_nested")
    assert (payload_nested / "GameEdit.exe").is_file()
    assert (payload_nested / "_internal" / "python312.dll").is_file()

    # Zip-slip traversal must be blocked
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escaped.txt", b"pwned")
    with pytest.raises(PermissionError):
        safe_extract_update_zip(evil_zip, tmp_path / "out_evil")

    # Archive missing GameEdit.exe / _internal must fail validation
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("readme.txt", b"hello")
    with pytest.raises(UpdateError):
        safe_extract_update_zip(bad_zip, tmp_path / "out_bad")


def test_check_for_updates_github_release_and_404(tmp_path: Path) -> None:
    fake_release = {
        "tag_name": "v1.1.0",
        "body": "Улучшен оверлей и добавлен автоапдейтер.",
        "published_at": "2026-12-19T12:00:00Z",
        "assets": [
            {
                "name": "GameEdit_Setup_v1.1.0.exe",
                "size": 16_000_000,
                "browser_download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.1.0/GameEdit_Setup_v1.1.0.exe",
            },
            {
                "name": "GameEdit_Update_v1.1.0.zip",
                "size": 15_200_000,
                "digest": "sha256:" + ("b" * 64),
                "browser_download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.1.0/GameEdit_Update_v1.1.0.zip",
            },
        ],
    }

    svc = AppUpdaterService(
        current_version="1.0.0",
        updates_dir=tmp_path / "updates",
        install_dir=tmp_path / "install",
        is_frozen=True,
        http_get_text=lambda _url: json.dumps(fake_release),
    )
    st = svc.check_for_updates()
    assert st["status"] == "available"
    assert st["update_available"] is True
    assert st["latest_version"] == "1.1.0"
    assert st["asset_name"] == "GameEdit_Update_v1.1.0.zip"
    assert st["has_checksum"] is True

    # GitHub 404 (no releases yet) -> friendly up_to_date without error
    def _raise_404(url: str) -> str:
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    svc_404 = AppUpdaterService(
        current_version="1.0.0",
        updates_dir=tmp_path / "updates2",
        install_dir=tmp_path / "install",
        is_frozen=True,
        http_get_text=_raise_404,
    )
    st_404 = svc_404.check_for_updates()
    assert st_404["status"] == "up_to_date"
    assert st_404["update_available"] is False
    assert st_404["error"] == ""


def test_start_update_end_to_end_and_sha_mismatch(tmp_path: Path) -> None:
    seed = bytes(range(10, 42))
    pub_hex = ed25519.public_key_from_seed(seed).hex()

    src_zip = tmp_path / "source_update.zip"
    zip_size, zip_sha = _make_valid_update_zip(src_zip, nested=False)

    manifest_env = sign_update_manifest(
        seed,
        {
            "version": "1.1.0",
            "download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.1.0/GameEdit_Update_v1.1.0.zip",
            "sha256": zip_sha,
            "size_bytes": zip_size,
            "release_notes": "Fast in-place update!",
        },
    )

    install_dir = tmp_path / "install"
    install_dir.mkdir()
    (install_dir / "GameEdit.exe").write_bytes(b"OLD-EXE")
    (install_dir / "_internal").mkdir()

    spawned: list[tuple[Path, bool]] = []
    restarted: list[bool] = []

    def _fake_download(_url: str, dest: Path, cb, _hosts) -> tuple[int, str]:
        data = src_zip.read_bytes()
        dest.write_bytes(data)
        if cb:
            cb(len(data), len(data))
        return len(data), hashlib.sha256(data).hexdigest()

    svc = AppUpdaterService(
        current_version="1.0.0",
        manifest_url="https://example.com/update_manifest.json",
        public_key_hex=pub_hex,
        updates_dir=tmp_path / "updates",
        install_dir=install_dir,
        is_frozen=True,
        http_get_text=lambda _url: json.dumps(manifest_env),
        http_download=_fake_download,
        spawn_helper=lambda script, elev: (spawned.append((script, elev)), True)[1],
    )

    st = svc.check_for_updates()
    assert st["update_available"] is True
    assert st["verified_signature"] is True

    final_st = svc.start_update(on_ready_to_restart=lambda: restarted.append(True), sync=True)
    assert final_st["status"] == "applying"
    assert len(spawned) == 1
    script_path, need_elev = spawned[0]
    assert script_path.is_file()
    assert need_elev is False  # install_dir is writable
    script_text = script_path.read_text(encoding="utf-8-sig")
    assert "GameEdit.exe.ge_bak" in script_text
    assert "1.1.0" in script_text

    # SHA-256 mismatch must fail safely and clean up
    bad_manifest = sign_update_manifest(
        seed,
        {
            "version": "1.1.0",
            "download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.1.0/GameEdit_Update_v1.1.0.zip",
            "sha256": "0" * 64,
            "size_bytes": zip_size,
        },
    )
    svc_bad = AppUpdaterService(
        current_version="1.0.0",
        manifest_url="https://example.com/update_manifest.json",
        public_key_hex=pub_hex,
        updates_dir=tmp_path / "updates_bad",
        install_dir=install_dir,
        is_frozen=True,
        http_get_text=lambda _url: json.dumps(bad_manifest),
        http_download=_fake_download,
        spawn_helper=lambda _script, _elev: True,
    )
    svc_bad.check_for_updates()
    err_st = svc_bad.start_update(sync=True)
    assert err_st["status"] == "error"
    assert "SHA-256" in err_st["error"]


def test_dev_mode_blocks_self_replace_gracefully(tmp_path: Path) -> None:
    svc = AppUpdaterService(
        current_version="1.0.0",
        updates_dir=tmp_path / "updates",
        install_dir=tmp_path,
        is_frozen=False,
    )
    assert svc.get_status()["can_self_update"] is False
    with pytest.raises(UpdateError):
        svc.start_update(sync=True)


def test_package_update_creates_verifiable_archive_and_manifest(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist" / "GameEdit"
    (dist_dir / "_internal" / "ui").mkdir(parents=True)
    (dist_dir / "GameEdit.exe").write_bytes(b"FAKE-EXE")
    (dist_dir / "GameEdit.exe.config").write_bytes(b"<configuration/>")
    (dist_dir / "_internal" / "ui" / "index.html").write_text("<html>ok</html>", encoding="utf-8")

    seed = bytes(range(20, 52))
    key_file = tmp_path / "private.key"
    key_file.write_text(seed.hex(), encoding="utf-8")

    res = package_update(
        dist_dir=dist_dir,
        out_dir=tmp_path / "out",
        version="1.2.3",
        release_notes="No-setup release!",
        private_key_path=key_file,
    )
    assert res["zip_path"].is_file()
    assert res["manifest_path"].is_file()
    assert res["checksums_path"].is_file()

    env = json.loads(res["manifest_path"].read_text(encoding="utf-8"))
    verified = verify_update_manifest(env, public_key=ed25519.public_key_from_seed(seed))
    assert verified["version"] == "1.2.3"
    assert verified["sha256"] == res["sha256"]

    extracted = safe_extract_update_zip(res["zip_path"], tmp_path / "extracted")
    assert (extracted / "GameEdit.exe").is_file()
    assert (extracted / "GameEdit.exe.config").is_file()
    assert (extracted / "_internal" / "ui" / "index.html").is_file()


def test_bridge_exposes_updater_endpoints(tmp_path: Path) -> None:
    fake_release = {
        "tag_name": "v1.0.5",
        "body": "Patch notes",
        "assets": [
            {
                "name": "GameEdit_Update_v1.0.5.zip",
                "size": 1024,
                "browser_download_url": "https://github.com/warfsharf-bot/GameEdit/releases/download/v1.0.5/GameEdit_Update_v1.0.5.zip",
            }
        ],
    }
    updater = AppUpdaterService(
        current_version="1.0.0",
        updates_dir=tmp_path / "updates",
        install_dir=tmp_path / "install",
        is_frozen=False,
        http_get_text=lambda _url: json.dumps(fake_release),
    )
    from app.storage.store import LocalStore

    bridge = AppBridge(store=LocalStore(data_dir=tmp_path / "appdata"), updater=updater)
    try:
        boot = bridge.get_bootstrap()
        assert boot["ok"] is True
        assert boot["data"]["update"]["current_version"] == "1.0.0"

        chk = bridge.check_for_updates()
        assert chk["ok"] is True
        assert chk["data"]["update_available"] is True
        assert chk["data"]["latest_version"] == "1.0.5"

        st = bridge.get_update_status()
        assert st["ok"] is True
        assert st["data"]["status"] == "available"

        # Dev mode returns clean ok=False error
        inst = bridge.install_app_update()
        assert inst["ok"] is False
        assert "GameEdit.exe" in inst["error"]
    finally:
        bridge.shutdown()


def test_swap_script_escapes_single_quotes(tmp_path: Path) -> None:
    script = build_swap_script(
        parent_pid=12345,
        install_dir=Path(r"C:\Program Files\O'Reilly\GameEdit"),
        payload_dir=tmp_path / "payload",
        staging_dir=tmp_path / "stage",
        new_version="1.3.0",
        log_path=tmp_path / "update.log",
    )
    assert "O''Reilly" in script
    assert "$ParentPid = 12345" in script


def test_up_to_date_ahead_of_release_hides_stale_notes(tmp_path: Path) -> None:
    older_release = {
        "tag_name": "v1.0.0",
        "body": "## GameEdit 1.0.0\nПервая публичная версия.",
        "published_at": "2026-12-01T12:00:00Z",
        "assets": [],
    }
    svc = AppUpdaterService(
        current_version="1.1.0",
        updates_dir=tmp_path / "updates",
        install_dir=tmp_path / "install",
        is_frozen=True,
        http_get_text=lambda _url: json.dumps(older_release),
    )
    st = svc.check_for_updates()
    assert st["status"] == "up_to_date"
    assert st["update_available"] is False
    assert st["latest_version"] == "1.1.0"
    assert st["release_notes"] == ""
