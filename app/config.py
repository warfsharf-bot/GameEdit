"""Application configuration and cross-mode path resolution (dev & PyInstaller)."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from app import __app_name__, __version__


def get_base_dir() -> Path:
    """Return root directory for bundled resources (supports PyInstaller frozen builds)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _is_low_integrity_windows() -> bool:
    """Return True if the Windows process cannot write to Medium-MIC %APPDATA% (Low Integrity).

    Used strictly to pick the writable AppData\\LocalLow\\GameEdit directory for WebView2
    and local state storage — does NOT enable any Low Integrity UI warnings or feature blocks.
    """
    if sys.platform != "win32":
        return False
    try:
        from app.core.tweaks_engine import get_process_integrity_level

        return get_process_integrity_level() in ("low", "untrusted")
    except Exception:
        return False


def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_probe_{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_roaming_data_dir() -> Path:
    """Return the standard %APPDATA%/GameEdit directory."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / __app_name__
    return get_base_dir() / "data"


_LOW_INTEGRITY_SEED_FILES: tuple[str, ...] = ("state.json",)


def _seed_low_integrity_dir(low_dir: Path, roaming_dir: Path) -> None:
    """Copy missing user state files from Roaming to LocalLow."""
    if low_dir == roaming_dir or not roaming_dir.is_dir():
        return
    for name in _LOW_INTEGRITY_SEED_FILES:
        src = roaming_dir / name
        dst = low_dir / name
        if src.is_file() and not dst.exists():
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass


def get_user_data_dir() -> Path:
    """Return persistent writable directory for user profiles, presets, and history.

    In normal Medium/High integrity uses %APPDATA%/GameEdit.
    In Windows Low Integrity (e.g. launching from a Low-MIC folder), uses the
    OS-designated %USERPROFILE%/AppData/LocalLow/GameEdit so writes never stall or fail.
    """
    roaming = get_roaming_data_dir()
    if _is_low_integrity_windows() or (sys.platform == "win32" and not _is_dir_writable(roaming)):
        profile = os.environ.get("USERPROFILE")
        if profile:
            low_dir = Path(profile) / "AppData" / "LocalLow" / __app_name__
            try:
                low_dir.mkdir(parents=True, exist_ok=True)
                _seed_low_integrity_dir(low_dir, roaming)
                return low_dir
            except OSError:
                pass
    try:
        roaming.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return roaming


@dataclass(frozen=True)
class AppConfig:
    app_name: str = __app_name__
    version: str = __version__
    window_title: str = f"{__app_name__} — Gaming Sensitivity & Config Suite"
    window_width: int = 1220
    window_height: int = 800
    min_width: int = 960
    min_height: int = 660
    base_dir: Path = get_base_dir()
    ui_dir: Path = get_base_dir() / "ui"
    icon_file: Path = get_base_dir() / "ui" / "assets" / "app_icon.ico"
    data_file: Path = get_base_dir() / "app" / "data" / "games.json"
    game_hubs_file: Path = get_base_dir() / "app" / "data" / "game_hubs.json"
    pro_players_file: Path = get_base_dir() / "app" / "data" / "pro_players.json"
    crosshair_catalog_file: Path = get_base_dir() / "app" / "data" / "crosshair_catalog.json"
    user_data_dir: Path = get_user_data_dir()


CONFIG = AppConfig()
