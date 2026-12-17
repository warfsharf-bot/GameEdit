"""Application configuration and cross-mode path resolution (dev & PyInstaller)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from app import __app_name__, __version__


def get_base_dir() -> Path:
    """Return root directory for bundled resources (supports PyInstaller frozen builds)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_user_data_dir() -> Path:
    """Return persistent directory for user profiles, presets, and history."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        path = Path(appdata) / __app_name__
    else:
        path = get_base_dir() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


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
