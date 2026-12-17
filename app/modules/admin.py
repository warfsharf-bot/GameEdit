"""Owner Admin Panel module descriptor (dynamically exposed only to verified admin Google accounts)."""

from __future__ import annotations

from app.modules.base import ModuleDescriptor


class AdminModule:
    descriptor = ModuleDescriptor(
        id="admin",
        title="Админ-панель",
        short_title="Админка",
        description="Панель владельца: генерация PRO-ключей Ed25519, управление рекламными баннерами и ссылками оплаты.",
        icon="shield",
        status="active",
        badge="ADMIN",
        order=98,
        position="bottom",
        capabilities=(
            "Генерация подписанных PRO-ключей (Месяц / Год / Навсегда) с привязкой к Gmail и журналом выдачи",
            "Редактирование рекламных баннеров и включение/отключение слотов в реальном времени",
            "Настройка цен и ссылок оплаты для каждого тарифа GameEdit PRO",
        ),
    )
