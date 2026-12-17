"""Application Settings module: Google Account Sign-In & Visual Themes."""

from __future__ import annotations

from app.modules.base import ModuleDescriptor


class SettingsModule:
    descriptor = ModuleDescriptor(
        id="settings",
        title="Настройки",
        short_title="Настройки",
        description="Вход через аккаунт Google и переключение тем оформления GameEdit.",
        icon="settings",
        status="active",
        badge="",
        order=99,
        position="bottom",
        capabilities=(
            "Вход и регистрация через аккаунт Google с отдельными профилями, прицелами и историей",
            "6 стильных тем оформления с мгновенным переключением",
        ),
    )
