"""Modular feature registry for GameEdit."""

from app.modules.base import ModuleDescriptor
from app.modules.converter import ConverterModule
from app.modules.crosshair import CrosshairModule
from app.modules.fps_overlay import FpsOverlayModule
from app.modules.game_watcher import GameWatcherModule
from app.modules.games_hub import GamesHubModule
from app.modules.mouse_lab import MouseLabModule
from app.modules.pro_settings import ProSettingsModule
from app.modules.profiles import ProfilesModule
from app.modules.settings import SettingsModule
from app.modules.utilities import UtilitiesModule
from app.modules.windows_tweaks import WindowsTweaksModule

__all__ = [
    "ModuleDescriptor",
    "ConverterModule",
    "GamesHubModule",
    "CrosshairModule",
    "WindowsTweaksModule",
    "FpsOverlayModule",
    "MouseLabModule",
    "GameWatcherModule",
    "ProfilesModule",
    "SettingsModule",
    "UtilitiesModule",
    "ProSettingsModule",
]
