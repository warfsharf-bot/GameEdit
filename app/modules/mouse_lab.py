"""Mouse Lab module descriptor."""

from __future__ import annotations

from app.modules.base import ModuleDescriptor


class MouseLabModule:
    descriptor = ModuleDescriptor(
        id="mouse_lab",
        title="Mouse Lab",
        short_title="Mouse Lab",
        description="Тестер частоты опроса мыши (Hz), полноэкранный 3D Aim Mini-Test, проверка дабл-клика свитчей, тест реакции и калибровка реального DPI.",
        icon="mouse",
        status="active",
        badge="",
        order=5,
        capabilities=(
            "Тестер реальной частоты опроса мыши (125–8000 Hz) с графиком стабильности",
            "3D Aim Mini-Test (Raw Input, 360° камера, полный экран) для разминки и проверки сенсы",
            "Детектор дабл-клика и износа микриков (ЛКМ / ПКМ / СКМ)",
            "5-раундовый тест скорости реакции (мс) и калибровка реального DPI",
        ),
    )
