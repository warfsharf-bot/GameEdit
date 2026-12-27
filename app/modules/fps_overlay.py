"""Standalone FPS Overlay & Benchmark module descriptor (RTSS SharedMemoryV2)."""

from __future__ import annotations

from app.modules.base import ModuleDescriptor


class FpsOverlayModule:
    descriptor = ModuleDescriptor(
        id="fps_overlay",
        title="FPS Оверлей и Замер",
        short_title="FPS Оверлей",
        description="Счётчик FPS, 1% / 0.1% Low, frametime и датчики GPU/CPU/RAM поверх полноэкранных игр через RTSS + честное сравнение замеров До / После.",
        icon="activity",
        status="active",
        badge="RTSS",
        order=5,
        capabilities=(
            "Вывод мониторинга напрямую через подписанный RTSS в Exclusive Fullscreen (PUBG, DX11, DX12, Vulkan)",
            "Автозапуск RTSS вместе с GameEdit и глобальные хоткеи Shift+Alt+F / Shift+Alt+B",
            "Запись реальных frametime в CSV и честное сравнение До / После (Avg, 1% Low, 0.1% Low, P99)",
        ),
    )
