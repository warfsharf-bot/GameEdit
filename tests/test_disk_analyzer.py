"""Unit tests for the disk space analyzer used in Optimization."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.disk_analyzer import (
    analyze_disk_space,
    clean_app_caches,
    is_safe_to_recycle,
    open_disk_path,
    recycle_disk_item,
)


def test_analyze_disk_space_drills_into_users_and_programs(tmp_path: Path) -> None:
    downloads = tmp_path / "Users" / "Player" / "Downloads"
    downloads.mkdir(parents=True)
    (downloads / "movie.mp4").write_bytes(b"x" * (3 * 1024 * 1024))

    appdata_app = tmp_path / "Users" / "Player" / "AppData" / "Local" / "Discord"
    appdata_app.mkdir(parents=True)
    (appdata_app / "cache.bin").write_bytes(b"y" * (2 * 1024 * 1024))

    steam = tmp_path / "Program Files (x86)" / "Steam"
    steam.mkdir(parents=True)
    (steam / "game.pak").write_bytes(b"z" * (5 * 1024 * 1024))

    (tmp_path / "hiberfil.sys").write_bytes(b"h" * (4 * 1024 * 1024))

    res = analyze_disk_space(
        root_path=tmp_path,
        min_large_file_bytes=1 * 1024 * 1024,
        time_budget_sec=5.0,
    )

    assert res["scanned_bytes"] >= 14 * 1024 * 1024
    assert res["timed_out"] is False

    top_names = [f["name"] for f in res["top_folders"]]
    assert any("Steam" in name for name in top_names)
    assert any("Downloads" in name for name in top_names)
    assert any("Discord" in name for name in top_names)

    # Steam (5 MB) should be the heaviest scanned folder
    assert res["top_folders"][0]["category_id"] == "games"
    assert res["top_folders"][0]["size_bytes"] == 5 * 1024 * 1024

    # Largest files should include game.pak (5 MB) and hiberfil.sys (4 MB)
    file_names = [f["name"] for f in res["largest_files"]]
    assert file_names[0] == "game.pak"
    assert "hiberfil.sys" in file_names
    hiber_entry = next(f for f in res["largest_files"] if f["name"] == "hiberfil.sys")
    assert hiber_entry["is_system"] is True

    # Categories should aggregate games, system, downloads, appdata
    cat_ids = {c["id"] for c in res["categories"]}
    assert {"games", "system", "downloads", "appdata"}.issubset(cat_ids)


def test_open_disk_path_validation(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        open_disk_path("")
    with pytest.raises(ValueError):
        open_disk_path("relative/folder")
    with pytest.raises(PermissionError):
        open_disk_path(r"\\evil-server\share\file.exe")
    with pytest.raises(PermissionError):
        open_disk_path("https://example.com/file")
    with pytest.raises(FileNotFoundError):
        open_disk_path(str(tmp_path / "does_not_exist"))


def test_recycle_safety_and_mocked_execution(tmp_path: Path) -> None:
    # Protected OS & Known Folders must be rejected
    win_dir = tmp_path / "Windows" / "System32"
    win_dir.mkdir(parents=True)
    prog_dir = tmp_path / "Program Files" / "Steam"
    prog_dir.mkdir(parents=True)
    downloads = tmp_path / "Users" / "Player" / "Downloads"
    downloads.mkdir(parents=True)
    appdata_app = tmp_path / "Users" / "Player" / "AppData" / "Local" / "Discord"
    appdata_app.mkdir(parents=True)
    hiber = tmp_path / "hiberfil.sys"
    hiber.write_bytes(b"h" * 1024)

    assert is_safe_to_recycle(win_dir, scan_root=tmp_path) is False
    assert is_safe_to_recycle(prog_dir, scan_root=tmp_path) is False
    assert is_safe_to_recycle(downloads, scan_root=tmp_path) is False
    assert is_safe_to_recycle(appdata_app, scan_root=tmp_path) is False
    assert is_safe_to_recycle(hiber, scan_root=tmp_path) is False

    # User file inside Downloads and custom folder on drive ARE safe to recycle
    user_video = downloads / "clip.mp4"
    user_video.write_bytes(b"v" * (2 * 1024 * 1024))
    extra_dir = tmp_path / "OldBackups"
    extra_dir.mkdir()
    (extra_dir / "dump.bin").write_bytes(b"b" * 1024)

    assert is_safe_to_recycle(user_video, scan_root=tmp_path) is True
    assert is_safe_to_recycle(extra_dir, scan_root=tmp_path) is True

    # Calling recycle_disk_item on protected file raises PermissionError
    with pytest.raises(PermissionError):
        recycle_disk_item(str(hiber), scan_root=tmp_path, _recycle_fn=lambda _p: None)

    # Calling recycle_disk_item on user file invokes recycle callback and returns freed_mb
    recycled: list[Path] = []
    res = recycle_disk_item(
        str(user_video),
        scan_root=tmp_path,
        _recycle_fn=lambda p: recycled.append(p),
    )
    assert recycled == [user_video.resolve()]
    assert res["name"] == "clip.mp4"
    assert res["freed_mb"] == 2.0


def test_clean_app_caches_removes_cache_files_and_readonly(tmp_path: Path) -> None:
    cache_dir = tmp_path / "BrowserCache"
    nested = cache_dir / "sub"
    nested.mkdir(parents=True)
    f1 = cache_dir / "a.dat"
    f2 = nested / "b.dat"
    f1.write_bytes(b"a" * (1024 * 1024))
    f2.write_bytes(b"b" * (512 * 1024))

    res = clean_app_caches(cache_dirs=[cache_dir])
    assert res["removed_items"] == 2
    assert res["freed_mb"] == 1.5
    assert res["cleaned_targets"] == 1
    assert not f1.exists()
    assert not f2.exists()
    assert cache_dir.exists()  # Root cache folder itself is preserved

    # Running again on empty cache returns clean message
    res2 = clean_app_caches(cache_dirs=[cache_dir])
    assert res2["removed_items"] == 0
    assert "чист" in res2["message"]
