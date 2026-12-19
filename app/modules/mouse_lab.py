"""Mouse Lab & Game Watcher module descriptor."""

from __future__ import annotations

from app.modules.base import ModuleDescriptor


class MouseLabModule:
    descriptor = ModuleDescriptor(
        id="mouse_lab",
        title="Mouse Lab и Game Watcher",
        short_title="Mouse Lab",
        description="Тестер частоты опроса мыши (Hz), 15-секундный Aim Mini-Test, проверка дабл-клика свитчей, тест реакции, реальный DPI и Game Watcher.",
        icon="mouse",
        status="active",
        badge="",
        order=6,
        capabilities=(
            "Тестер реальной частоты опроса мыши (125–8000 Hz) с графиком стабильности",
            "15-секундный Aim Mini-Test (флики Gridshot и AD-трекинг) для разминки и проверки сенсы",
            "Детектор дабл-клика и износа микриков (ЛКМ / ПКМ / СКМ)",
            "5-раундовый тест скорости реакции (мс) и калибровка реального DPI",
            "Game Watcher — авто-детектор запущенных игр и авто-переключение оверлея прицела",
        ),
    )
