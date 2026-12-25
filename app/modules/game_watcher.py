"""Game Watcher standalone module descriptor."""

from __future__ import annotations

from app.modules.base import ModuleDescriptor


class GameWatcherModule:
    descriptor = ModuleDescriptor(
        id="game_watcher",
        title="Game Watcher",
        short_title="Game Watcher",
        description="Фоновый авто-детектор запущенных игр: автоматическое переключение прицела и запуск оверлея при старте игры.",
        icon="radar",
        status="active",
        badge="",
        order=6,
        capabilities=(
            "Фоновое определение запущенных игр без нагрузки на процессор",
            "Автоматическое переключение сохранённого прицела под каждую игру",
            "Авто-включение и выключение оверлея прицела при входе и выходе из игры",
            "Сворачивание GameEdit в системный трей для фоновой работы",
        ),
    )
