"""PyWebView JS-Python API bridge exposing all modular GameEdit capabilities."""

from __future__ import annotations

import base64
import threading
from pathlib import Path
from typing import Any, Callable

from app.config import CONFIG
from app.core.config_sens import ConfigSensitivityService
from app.core.crosshair_codes import decode_any_crosshair_code, encode_crosshair_codes
from app.core.crosshair_hotkeys import CrosshairHotkeyService, crosshair_settings_to_overlay_payload
from app.core.game_optimizer import GameAutoOptimizer
from app.core.game_watcher import GameWatcherService
from app.core.google_auth import GoogleAuthError, GoogleAuthService
from app.core.licensing import (
    FREE_MAX_PRESETS,
    FREE_MAX_SAVED_CROSSHAIRS,
    LicenseError,
    LicenseManager,
    ProRequiredError,
)
from app.core.monetization import MonetizationService
from app.core.network_boost import list_boostable_processes, ping_game_servers, run_game_boost
from app.core.security import (
    MAX_EXPORT_BYTES,
    atomic_write_bytes,
    atomic_write_text,
    sanitize_export_filename,
    sanitize_png_filename,
)
from app.core.sensitivity import SensitivityError
from app.core.setup_card import decode_setup_code, encode_setup_code
from app.core.tweaks_engine import WindowsTweaksEngine
from app.core.updater import AppUpdaterService, UpdateError
from app.data.registry import GameRegistry
from app.modules import (
    AdminModule,
    ConverterModule,
    CrosshairModule,
    GamesHubModule,
    MouseLabModule,
    ProSettingsModule,
    ProfilesModule,
    SettingsModule,
    UtilitiesModule,
    WindowsTweaksModule,
)
from app.storage.store import LocalStore


class AppBridge:
    """Unified API exposed to the frontend via window.pywebview.api (or HTTP in --web mode)."""

    def __init__(
        self,
        registry: GameRegistry | None = None,
        store: LocalStore | None = None,
        tweaks_engine: WindowsTweaksEngine | None = None,
        game_optimizer: GameAutoOptimizer | None = None,
        google_auth: GoogleAuthService | None = None,
        licensing: LicenseManager | None = None,
        monetization: MonetizationService | None = None,
        updater: AppUpdaterService | None = None,
        on_close_request: Callable[[], None] | None = None,
        save_dialog_handler: Callable[[str, str], str | None] | None = None,
        save_png_dialog_handler: Callable[[str, bytes], str | None] | None = None,
        open_file_dialog_handler: Callable[[], str | None] | None = None,
        open_folder_dialog_handler: Callable[[str], str | None] | None = None,
        hide_to_tray_handler: Callable[[], bool] | None = None,
    ) -> None:
        self._registry = registry or GameRegistry()
        self._store = store or LocalStore()
        self._converter = ConverterModule(self._registry, self._store)
        self._windows_tweaks = WindowsTweaksModule(tweaks_engine)
        self._profiles = ProfilesModule(self._registry, self._store)
        self._utilities = UtilitiesModule()
        self._pro_settings = ProSettingsModule(self._registry)
        self._games_hub = GamesHubModule(
            self._registry,
            self._pro_settings,
            optimizer=game_optimizer,
            builder_backup_root=self._store._dir / "builder_backups",
        )
        self._config_sens = ConfigSensitivityService(
            optimizer=self._games_hub._optimizer,
            backup_root=self._store._dir / "sens_backups",
        )
        self._crosshair = CrosshairModule(self._store)
        self._mouse_lab = MouseLabModule()
        self._settings = SettingsModule()
        self._admin = AdminModule()
        self._licensing = licensing or LicenseManager(data_dir=self._store._dir)
        self._monetization = monetization or MonetizationService(data_dir=self._store._dir)
        self._updater = updater or AppUpdaterService(
            updates_dir=(self._store._dir / "updates") if getattr(self._store, "_explicit_dir", False) else None
        )
        if google_auth is not None:
            self._google_auth = google_auth
            self._google_auth._on_authenticated = self._handle_google_authenticated
        else:
            self._google_auth = GoogleAuthService(
                data_dir=self._store._dir,
                on_authenticated=self._handle_google_authenticated,
            )
        self._on_close_request = on_close_request
        self._save_dialog_handler = save_dialog_handler
        self._save_png_dialog_handler = save_png_dialog_handler
        self._open_file_dialog_handler = open_file_dialog_handler
        self._open_folder_dialog_handler = open_folder_dialog_handler
        self._hide_to_tray_handler = hide_to_tray_handler
        self._hotkeys = CrosshairHotkeyService(
            self._utilities._overlay,
            get_current_crosshair=self._store.get_crosshair_settings,
            on_crosshair_switched=self._store.update_crosshair_settings,
            initial_config=self._store.get_crosshair_hotkeys(),
        )
        self._hotkeys.start()
        self._watcher = GameWatcherService(
            initial_config=self._store.get_game_watcher_config(),
            on_game_entered=self._handle_watcher_game_entered,
            on_game_exited=self._handle_watcher_game_exited,
        )
        self._watcher.start()
        self._modules = [
            self._converter.descriptor,
            self._games_hub.descriptor,
            self._crosshair.descriptor,
            self._windows_tweaks.descriptor,
            self._profiles.descriptor,
            self._mouse_lab.descriptor,
            self._settings.descriptor,
        ]

    def _handle_watcher_game_entered(self, game_id: str, rule: dict[str, Any]) -> str:
        actions: list[str] = []
        crosshair_id = str(rule.get("crosshair_id") or "").strip()
        active_cfg = self._store.get_crosshair_settings()
        if crosshair_id:
            saved = next(
                (c for c in self._crosshair.list_saved() if c.get("id") == crosshair_id),
                None,
            )
            saved_cfg = (saved.get("settings") or saved.get("config")) if saved else None
            if saved and isinstance(saved_cfg, dict):
                merged = dict(active_cfg)
                merged.update(saved_cfg)
                try:
                    active_cfg = self._store.update_crosshair_settings(merged)
                except OSError:
                    active_cfg = merged
                actions.append(f"прицел «{saved.get('name', crosshair_id)}»")
        if rule.get("auto_overlay"):
            try:
                ov_payload = crosshair_settings_to_overlay_payload(active_cfg)
                if self._utilities._overlay.is_active:
                    self._utilities.update_overlay(ov_payload)
                else:
                    self._utilities.start_overlay(ov_payload)
                actions.append("оверлей прицела включён")
            except Exception:
                pass
        elif crosshair_id and self._utilities._overlay.is_active:
            try:
                self._utilities.update_overlay(crosshair_settings_to_overlay_payload(active_cfg))
            except Exception:
                pass
        game_obj = self._registry.get(game_id)
        label = game_obj.short_name if game_obj else game_id
        return f"Запущена {label}: {', '.join(actions)}" if actions else f"Обнаружена игра {label}"

    def _handle_watcher_game_exited(self, game_id: str, stop_overlay: bool) -> str:
        if stop_overlay:
            try:
                self._utilities.stop_overlay()
            except Exception:
                pass
        game_obj = self._registry.get(game_id)
        label = game_obj.short_name if game_obj else game_id
        return f"Игра {label} закрыта · оверлей выключен" if stop_overlay else f"Игра {label} закрыта"

    def _active_email(self) -> str:
        return str(self._store.get_active_account().get("email") or "")

    def _is_pro(self) -> bool:
        return self._licensing.is_pro(active_email=self._active_email())

    def _is_admin(self) -> bool:
        active = self._store.get_active_account()
        if not self._monetization.is_admin_account(active):
            return False
        return self._google_auth.has_verified_session(
            str(active.get("google_sub") or ""),
            str(active.get("email") or ""),
        )

    def _require_admin_account(self) -> dict[str, Any]:
        active = self._store.get_active_account()
        if not self._is_admin():
            raise PermissionError(
                "Доступ к Админ-панели разрешён только подтверждённому Google-аккаунту владельца."
            )
        return active

    def _visible_modules(self) -> list[dict[str, Any]]:
        mods = list(self._modules)
        if self._is_admin():
            mods.append(self._admin.descriptor)
        return [m.to_dict() for m in sorted(mods, key=lambda x: x.order)]

    def _license_payload(self) -> dict[str, Any]:
        status = self._licensing.get_status(active_email=self._active_email())
        plans = self._monetization.get_plans()
        if plans:
            status["plans"] = plans
            status["payment_url"] = plans[0].get("payment_url") or status.get("payment_url")
        return status

    def _ads_payload(self, *, is_pro: bool | None = None) -> dict[str, Any]:
        return self._monetization.get_public_ads(is_pro=self._is_pro() if is_pro is None else bool(is_pro))

    def _require_pro(self, feature_id: str) -> None:
        self._licensing.require_pro(feature_id, active_email=self._active_email())

    @staticmethod
    def _wrap(fn: Callable[[], Any]) -> dict[str, Any]:
        try:
            return {"ok": True, "data": fn()}
        except ProRequiredError as exc:
            return {
                "ok": False,
                "error": str(exc),
                "code": "PRO_REQUIRED",
                "feature": exc.feature_id,
            }
        except (
            SensitivityError,
            GoogleAuthError,
            LicenseError,
            UpdateError,
            KeyError,
            ValueError,
            TypeError,
            PermissionError,
            RuntimeError,
            FileNotFoundError,
        ) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # pragma: no cover - defensive boundary
            return {"ok": False, "error": f"Внутренняя ошибка: {exc}"}

    def get_bootstrap(self) -> dict[str, Any]:
        """Return initial state needed to boot the UI in one round-trip."""
        def _build() -> dict[str, Any]:
            lic = self._license_payload()
            return {
                "app": {
                    "name": CONFIG.app_name,
                    "version": CONFIG.version,
                },
                "update": self._updater.get_status(),
                "modules": self._visible_modules(),
                "games": [g.to_dict() for g in self._registry.list_all()],
                "accounts": self._store.list_accounts(),
                "active_account": self._store.get_active_account(),
                "is_admin": self._is_admin(),
                "google_auth": self._google_auth.get_config_status(),
                "license": lic,
                "ads": self._ads_payload(is_pro=bool(lic.get("is_pro"))),
                "preferences": self._store.get_preferences(),
                "crosshair_settings": self._store.get_crosshair_settings(),
                "crosshair_hotkeys": self._store.get_crosshair_hotkeys(),
                "saved_crosshairs": self._crosshair.list_saved(),
                "crosshair_catalog": self._crosshair.list_catalog(),
                "presets": self._profiles.list_presets(),
                "history": self._store.list_history(),
                "windows_tweaks": self._windows_tweaks.get_state(),
                "scope_profiles": self._utilities.list_scope_profiles(),
                "overlay": self._utilities.get_overlay_state(),
                "game_hubs": self._games_hub.list_hubs(),
                "pro_players": self._pro_settings.list_players(),
                "config_sens_support": self._config_sens.get_support_map(),
                "game_watcher": self._watcher.get_status(),
                "game_watcher_pro_only": self._monetization.is_game_watcher_pro_only(),
                "tray_available": self._hide_to_tray_handler is not None,
            }

        return self._wrap(_build)

    def convert(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._converter.convert(
                source_game_id=str(payload["source_game_id"]),
                target_game_id=str(payload["target_game_id"]),
                sensitivity=float(payload["sensitivity"]),
                source_dpi=int(payload.get("source_dpi", 800)),
                target_dpi=(
                    int(payload["target_dpi"])
                    if payload.get("target_dpi") is not None
                    else None
                ),
                source_fov=(
                    float(payload["source_fov"])
                    if payload.get("source_fov") not in (None, "")
                    else None
                ),
                target_fov=(
                    float(payload["target_fov"])
                    if payload.get("target_fov") not in (None, "")
                    else None
                ),
                record_history=bool(payload.get("record_history", False)),
                persist_preferences=bool(payload.get("persist_preferences", True)),
            )
        )

    def convert_to_all(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._converter.convert_to_all(
                source_game_id=str(payload["source_game_id"]),
                sensitivity=float(payload["sensitivity"]),
                source_dpi=int(payload.get("source_dpi", 800)),
                target_dpi=(
                    int(payload["target_dpi"])
                    if payload.get("target_dpi") is not None
                    else None
                ),
                source_fov=(
                    float(payload["source_fov"])
                    if payload.get("source_fov") not in (None, "")
                    else None
                ),
                popular_only=bool(payload.get("popular_only", True)),
            )
        )

    # --- Profiles & presets endpoints ---

    def save_preset(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _save() -> dict[str, Any]:
            if not self._is_pro() and len(self._profiles.list_presets()) >= FREE_MAX_PRESETS:
                raise ProRequiredError(
                    "unlimited_storage",
                    f"В бесплатной версии можно сохранить до {FREE_MAX_PRESETS} профилей сенсы. Откройте GameEdit PRO для безлимита.",
                )
            return self._profiles.save_preset(
                name=str(payload.get("name", "")),
                game_id=str(payload["game_id"]),
                sensitivity=float(payload["sensitivity"]),
                dpi=int(payload.get("dpi", 800)),
                fov=(
                    float(payload["fov"])
                    if payload.get("fov") not in (None, "")
                    else None
                ),
                mouse=str(payload.get("mouse", "")),
                mousepad=str(payload.get("mousepad", "")),
                notes=str(payload.get("notes", "")),
            )

        return self._wrap(_save)

    def list_presets(self) -> dict[str, Any]:
        return self._wrap(self._profiles.list_presets)

    def delete_preset(self, preset_id: str) -> dict[str, Any]:
        return self._wrap(lambda: {"deleted": self._profiles.delete_preset(str(preset_id))})

    def export_presets(self) -> dict[str, Any]:
        return self._wrap(lambda: {"filename": "gameedit-presets.json", "content": self._profiles.export_presets_json()})

    def import_presets(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _import() -> dict[str, Any]:
            is_pro = self._is_pro()
            if not is_pro and len(self._profiles.list_presets()) >= FREE_MAX_PRESETS:
                raise ProRequiredError(
                    "unlimited_storage",
                    f"Достигнут лимит Free ({FREE_MAX_PRESETS} профиля). Импорт дополнительных профилей доступен в GameEdit PRO.",
                )
            return self._profiles.import_presets_json(
                str(payload["content"]),
                max_total=None if is_pro else FREE_MAX_PRESETS,
            )

        return self._wrap(_import)

    # --- History & preferences ---

    def list_history(self) -> dict[str, Any]:
        return self._wrap(self._store.list_history)

    def clear_history(self) -> dict[str, Any]:
        def _clear() -> dict[str, bool]:
            self._store.clear_history()
            return {"cleared": True}

        return self._wrap(_clear)

    def update_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        def _upd() -> dict[str, Any]:
            try:
                return self._store.update_preferences(dict(updates))
            except OSError:
                return self._store.get_preferences()

        return self._wrap(_upd)

    def get_crosshair_settings(self) -> dict[str, Any]:
        return self._wrap(self._store.get_crosshair_settings)

    def update_crosshair_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._store.update_crosshair_settings(dict(updates)))

    def get_crosshair_hotkeys(self) -> dict[str, Any]:
        return self._wrap(self._store.get_crosshair_hotkeys)

    def update_crosshair_hotkeys(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _update() -> dict[str, Any]:
            raw = dict(payload or {})
            try:
                saved = self._store.update_crosshair_hotkeys(raw)
            except OSError:
                # Apply hotkeys in memory even if state.json is temporarily unwritable (e.g. Low Integrity)
                saved = self._hotkeys.update_config(raw)
                return saved
            self._hotkeys.update_config(saved)
            return saved

        return self._wrap(_update)

    def set_hotkeys_paused(self, payload: dict[str, Any]) -> dict[str, Any]:
        paused = bool((payload or {}).get("paused", False))
        self._hotkeys.set_paused(paused)
        return self._wrap(lambda: {"paused": paused})

    def start_hotkey_capture(self) -> dict[str, Any]:
        return self._wrap(self._hotkeys.start_capture)

    def poll_hotkey_capture(self) -> dict[str, Any]:
        return self._wrap(self._hotkeys.poll_capture)

    def stop_hotkey_capture(self) -> dict[str, Any]:
        return self._wrap(self._hotkeys.stop_capture)

    def get_hotkeys_status(self) -> dict[str, Any]:
        return self._wrap(self._hotkeys.get_status)

    def list_saved_crosshairs(self) -> dict[str, Any]:
        return self._wrap(self._crosshair.list_saved)

    def save_crosshair(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _save() -> dict[str, Any]:
            if payload.get("from_catalog"):
                self._require_pro("pro_crosshairs_catalog")
            is_update = bool(payload.get("id"))
            if (
                not is_update
                and not self._is_pro()
                and len(self._crosshair.list_saved()) >= FREE_MAX_SAVED_CROSSHAIRS
            ):
                raise ProRequiredError(
                    "unlimited_storage",
                    f"В бесплатной версии можно сохранить до {FREE_MAX_SAVED_CROSSHAIRS} прицелов. Откройте GameEdit PRO для безлимита.",
                )
            return self._crosshair.save_crosshair(dict(payload))

        return self._wrap(_save)

    def delete_saved_crosshair(self, payload: Any) -> dict[str, Any]:
        crosshair_id = payload.get("id", "") if isinstance(payload, dict) else str(payload)
        return self._wrap(lambda: {"deleted": self._crosshair.delete_crosshair(str(crosshair_id))})

    def export_crosshairs(self) -> dict[str, Any]:
        return self._wrap(
            lambda: {
                "filename": "gameedit-crosshairs.json",
                "content": self._crosshair.export_saved_json(),
            }
        )

    def import_crosshairs(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _import() -> dict[str, Any]:
            is_pro = self._is_pro()
            if not is_pro and len(self._crosshair.list_saved()) >= FREE_MAX_SAVED_CROSSHAIRS:
                raise ProRequiredError(
                    "unlimited_storage",
                    f"Достигнут лимит Free ({FREE_MAX_SAVED_CROSSHAIRS} прицела). Импорт дополнительных прицелов доступен в GameEdit PRO.",
                )
            return self._crosshair.import_saved_json(
                str(payload["content"]),
                max_total=None if is_pro else FREE_MAX_SAVED_CROSSHAIRS,
            )

        return self._wrap(_import)

    def list_crosshair_catalog(self) -> dict[str, Any]:
        return self._wrap(self._crosshair.list_catalog)

    # --- Google OAuth Accounts & themes ---

    def _handle_google_authenticated(self, profile: dict[str, Any]) -> dict[str, Any]:
        self._store.upsert_google_account(profile)
        self._hotkeys.update_config(self._store.get_crosshair_hotkeys())
        self._watcher.update_config(self._store.get_game_watcher_config())
        return self._account_bundle()

    def _account_bundle(self) -> dict[str, Any]:
        lic = self._license_payload()
        return {
            "modules": self._visible_modules(),
            "active_account": self._store.get_active_account(),
            "accounts": self._store.list_accounts(),
            "is_admin": self._is_admin(),
            "google_auth": self._google_auth.get_config_status(),
            "license": lic,
            "ads": self._ads_payload(is_pro=bool(lic.get("is_pro"))),
            "preferences": self._store.get_preferences(),
            "crosshair_settings": self._store.get_crosshair_settings(),
            "crosshair_hotkeys": self._store.get_crosshair_hotkeys(),
            "saved_crosshairs": self._crosshair.list_saved(),
            "presets": self._profiles.list_presets(),
            "history": self._store.list_history(),
            "game_watcher": self._watcher.get_status(),
            "game_watcher_pro_only": self._monetization.is_game_watcher_pro_only(),
        }

    # --- PRO Licensing, Checkout, Ads & Owner Admin endpoints ---

    def get_license_status(self) -> dict[str, Any]:
        return self._wrap(self._license_payload)

    def activate_license(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _activate() -> dict[str, Any]:
            key = str(payload.get("key") or "").strip()
            self._licensing.activate(
                key,
                active_email=self._active_email(),
            )
            self._monetization.mark_key_used(key)
            return self._account_bundle()

        return self._wrap(_activate)

    def deactivate_license(self) -> dict[str, Any]:
        def _deactivate() -> dict[str, Any]:
            self._licensing.deactivate(active_email=self._active_email())
            return self._account_bundle()

        return self._wrap(_deactivate)

    def open_pro_payment(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        plan_id = str((payload or {}).get("plan_id") or "pro_yearly").strip()
        return self._wrap(
            lambda: self._monetization.open_plan_payment(
                plan_id,
                user_email=self._active_email(),
            )
        )

    def open_ad_url(self, payload: dict[str, Any]) -> dict[str, Any]:
        slot_id = str(payload.get("slot_id") or "").strip()
        return self._wrap(lambda: self._monetization.open_ad_url(slot_id))

    def get_admin_dashboard(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._monetization.get_admin_dashboard(self._require_admin_account())
        )

    def admin_import_owner_key(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._monetization.import_owner_private_key(
                self._require_admin_account(),
                hex_seed=str((payload or {}).get("hex_seed") or ""),
            )
        )

    def admin_clear_owner_key(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._monetization.clear_owner_private_key(self._require_admin_account())
        )

    def admin_save_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _save() -> dict[str, Any]:
            dashboard = self._monetization.update_admin_config(
                self._require_admin_account(),
                dict(payload or {}),
            )
            return {"dashboard": dashboard, "bundle": self._account_bundle()}

        return self._wrap(_save)

    def admin_mint_keys(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _mint() -> dict[str, Any]:
            days_raw = payload.get("days")
            days_val = int(days_raw) if days_raw not in (None, "", 0, "0") else None
            return self._monetization.mint_keys(
                self._require_admin_account(),
                plan=str(payload.get("plan") or "pro_lifetime"),
                days=days_val,
                email=str(payload.get("email") or ""),
                count=int(payload.get("count") or 1),
                note=str(payload.get("note") or ""),
            )

        return self._wrap(_mint)

    def admin_delete_issued_key(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: {
                "issued_keys": self._monetization.delete_issued_key(
                    self._require_admin_account(),
                    str(payload.get("key") or ""),
                )
            }
        )

    def admin_clear_issued_keys(self) -> dict[str, Any]:
        return self._wrap(
            lambda: {
                "issued_keys": self._monetization.clear_issued_keys(
                    self._require_admin_account()
                )
            }
        )

    def admin_grant_self_pro(self) -> dict[str, Any]:
        def _grant() -> dict[str, Any]:
            active = self._require_admin_account()
            res = self._monetization.mint_keys(
                active,
                plan="pro_lifetime",
                email=str(active.get("email") or ""),
                count=1,
                note="Owner self-activation",
                record_in_log=False,
            )
            key = res["created"][0]["key"]
            self._licensing.activate(key, active_email=self._active_email())
            return {"bundle": self._account_bundle(), "key": key}

        return self._wrap(_grant)

    def sync_remote_config(self) -> dict[str, Any]:
        def _sync() -> dict[str, Any]:
            res = self._monetization.sync_remote_config()
            if res.get("updated"):
                res["bundle"] = self._account_bundle()
            return res

        return self._wrap(_sync)

    # --- In-place App Updater (no Setup wizard) ---

    def get_update_status(self) -> dict[str, Any]:
        return self._wrap(self._updater.get_status)

    def check_for_updates(self) -> dict[str, Any]:
        return self._wrap(self._updater.check_for_updates)

    def install_app_update(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._updater.start_update(on_ready_to_restart=self._on_close_request)
        )

    def admin_export_signed_config(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._monetization.export_signed_remote_config(self._require_admin_account())
        )

    def admin_publish_gist(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _publish() -> dict[str, Any]:
            data = payload or {}
            res = self._monetization.publish_to_github_gist(
                self._require_admin_account(),
                github_token=str(data.get("github_token") or ""),
                gist_id=str(data.get("gist_id") or ""),
            )
            res["bundle"] = self._account_bundle()
            return res

        return self._wrap(_publish)

    def list_accounts(self) -> dict[str, Any]:
        return self._wrap(self._store.list_accounts)

    def get_google_auth_config(self) -> dict[str, Any]:
        return self._wrap(self._google_auth.get_config_status)

    def save_google_oauth_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _save() -> dict[str, Any]:
            raw_json = str(payload.get("json_content") or "").strip()
            if raw_json:
                return self._google_auth.import_config_json(raw_json)
            return self._google_auth.save_config(
                client_id=str(payload.get("client_id") or ""),
                client_secret=str(payload.get("client_secret") or ""),
            )

        return self._wrap(_save)

    def clear_google_oauth_config(self) -> dict[str, Any]:
        return self._wrap(self._google_auth.clear_config)

    def start_google_auth(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        login_hint = str((payload or {}).get("login_hint") or "").strip() or None
        return self._wrap(lambda: self._google_auth.start_auth(login_hint=login_hint))

    def get_google_auth_status(self) -> dict[str, Any]:
        return self._wrap(self._google_auth.get_auth_status)

    def cancel_google_auth(self) -> dict[str, Any]:
        return self._wrap(self._google_auth.cancel_auth)

    def refresh_google_account(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _refresh() -> dict[str, Any]:
            target_id = str((payload or {}).get("account_id") or "").strip()
            accounts = self._store.list_accounts()
            target = (
                next((a for a in accounts if a["id"] == target_id), None)
                if target_id
                else self._store.get_active_account()
            )
            if not target or not target.get("google_sub"):
                raise ValueError("Нет активного аккаунта Google для обновления.")
            profile = self._google_auth.refresh_profile(str(target["google_sub"]))
            self._store.upsert_google_account(profile)
            return self._account_bundle()

        return self._wrap(_refresh)

    def sign_out_google_account(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _sign_out() -> dict[str, Any]:
            account_id = str(payload.get("account_id") or "").strip()
            if not account_id:
                active = self._store.get_active_account()
                account_id = str(active["id"])
            google_sub = self._store.sign_out_google_account(account_id)
            if google_sub:
                self._google_auth.revoke_and_sign_out(google_sub)
            self._hotkeys.update_config(self._store.get_crosshair_hotkeys())
            self._watcher.update_config(self._store.get_game_watcher_config())
            return self._account_bundle()

        return self._wrap(_sign_out)

    def open_google_url(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = str(payload.get("url") or "").strip()
        return self._wrap(lambda: {"opened": self._google_auth.open_external_url(url)})

    def switch_account(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _switch() -> dict[str, Any]:
            self._store.switch_account(str(payload["account_id"]))
            self._hotkeys.update_config(self._store.get_crosshair_hotkeys())
            self._watcher.update_config(self._store.get_game_watcher_config())
            return self._account_bundle()

        return self._wrap(_switch)

    def update_account(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _update() -> dict[str, Any]:
            custom_theme = payload.get("custom_theme")
            self._store.update_account(
                account_id=str(payload["account_id"]) if payload.get("account_id") else None,
                theme=str(payload["theme"]) if payload.get("theme") is not None else None,
                custom_theme=custom_theme if isinstance(custom_theme, dict) else None,
                logo=str(payload["logo"]) if payload.get("logo") is not None else None,
            )
            return self._account_bundle()

        return self._wrap(_update)

    # --- Windows tweaks endpoints ---

    def get_tweaks_state(self) -> dict[str, Any]:
        return self._wrap(self._windows_tweaks.get_state)

    def set_tweak(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            self._require_pro("windows_tweaks")
            return self._windows_tweaks.set_tweak(
                tweak_id=str(payload["id"]),
                enabled=bool(payload["enabled"]),
            )

        return self._wrap(_exec)

    def apply_gaming_tweaks(self) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            self._require_pro("windows_tweaks")
            return self._windows_tweaks.apply_gaming_preset()

        return self._wrap(_exec)

    def revert_all_tweaks(self) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            self._require_pro("windows_tweaks")
            return self._windows_tweaks.revert_all()

        return self._wrap(_exec)

    def run_tweak_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            self._require_pro("windows_tweaks")
            action_id = str(payload["action"])
            res = self._windows_tweaks.run_action(action_id)
            if action_id == "elevate_admin" and res.get("elevated") and self._on_close_request:
                threading.Timer(0.4, self._on_close_request).start()
            return res

        return self._wrap(_exec)

    # --- Gaming utilities endpoints ---

    def calculate_ads(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._utilities.calculate_ads(payload))

    def calculate_stretch(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._utilities.calculate_stretch(payload))

    def generate_autoexec(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._utilities.generate_autoexec(payload))

    def calculate_psa(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._utilities.calculate_psa(payload))

    # --- Crosshair Share Codes (CS2 CSGO-... & VALORANT 0;P;...) ---

    def encode_crosshair_codes(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: encode_crosshair_codes(dict(payload or {})))

    def decode_crosshair_code(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: decode_any_crosshair_code(str((payload or {}).get("code") or "")))

    # --- Portable Setup Card (GESETUP-... & PNG export) ---

    def encode_setup_card(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: encode_setup_code(dict(payload or {})))

    def decode_setup_card(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: decode_setup_code(str((payload or {}).get("code") or "")))

    def save_png_file(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _save_png() -> dict[str, Any]:
            filename = sanitize_png_filename(str((payload or {}).get("filename") or "gameedit-setup.png"))
            data_url = str((payload or {}).get("data_url") or "").strip()
            if data_url.startswith("data:image/png;base64,"):
                b64_part = data_url.split(",", 1)[1]
            else:
                b64_part = data_url
            if not b64_part:
                raise ValueError("Пустые данные PNG изображения.")
            try:
                raw_bytes = base64.b64decode(b64_part, validate=True)
            except Exception as exc:
                raise ValueError("Некорректные base64 данные PNG.") from exc
            if len(raw_bytes) > 6 * 1024 * 1024:
                raise ValueError("Размер PNG превышает 6 МБ.")
            if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Переданный файл не является корректным PNG.")
            if self._save_png_dialog_handler:
                chosen = self._save_png_dialog_handler(filename, raw_bytes)
                if not chosen:
                    return {"saved": False, "cancelled": True}
                return {"saved": True, "path": chosen}
            target_dir = (Path.home() / "Downloads").resolve()
            target_dir.mkdir(parents=True, exist_ok=True)
            out_path = (target_dir / filename).resolve()
            if not out_path.is_relative_to(target_dir):
                raise PermissionError("Недопустимый путь для сохранения PNG.")
            atomic_write_bytes(out_path, raw_bytes)
            return {"saved": True, "path": str(out_path)}

        return self._wrap(_save_png)

    # --- Ping Checker & Pre-Match Game Boost ---

    def ping_game_servers(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        game_id = str((payload or {}).get("game_id") or "cs2").strip().lower()
        return self._wrap(lambda: ping_game_servers(game_id))

    def list_boostable_processes(self) -> dict[str, Any]:
        return self._wrap(list_boostable_processes)

    def run_game_boost(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        exes = data.get("processes") if isinstance(data.get("processes"), list) else []
        flush_dns = bool(data.get("flush_dns", False))
        return self._wrap(lambda: run_game_boost(exes, flush_dns=flush_dns))

    # --- System Tray helpers ---

    def should_minimize_to_tray(self) -> bool:
        try:
            return bool(self._store.get_preferences().get("minimize_to_tray", False))
        except Exception:
            return False

    def hide_to_tray(self) -> dict[str, Any]:
        def _hide() -> dict[str, Any]:
            if not self._hide_to_tray_handler:
                return {"hidden": False, "tray_available": False}
            ok = bool(self._hide_to_tray_handler())
            return {"hidden": ok, "tray_available": True}

        return self._wrap(_hide)

    def toggle_overlay_from_tray(self) -> bool:
        try:
            if self._utilities._overlay.is_active:
                self._utilities.stop_overlay()
                return False
            cfg = self._store.get_crosshair_settings()
            self._utilities.start_overlay(crosshair_settings_to_overlay_payload(cfg))
            return True
        except Exception:
            return False

    def get_config_sens_support(self) -> dict[str, Any]:
        return self._wrap(self._config_sens.get_support_map)

    def read_game_sensitivity(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._config_sens.read_sensitivity(
                str(payload["game_id"]),
                custom_file=str(payload["custom_file"]) if payload.get("custom_file") else None,
            )
        )

    def write_game_sensitivity(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._config_sens.write_sensitivity(
                str(payload["game_id"]),
                float(payload["sensitivity"]),
                custom_file=str(payload["custom_file"]) if payload.get("custom_file") else None,
            )
        )

    def restore_game_sensitivity(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._config_sens.restore_sensitivity(str(payload["game_id"])))

    def install_cs2_autoexec(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._config_sens.install_cs2_autoexec(
                str(payload.get("content") or ""),
                custom_dir=str(payload["custom_dir"]) if payload.get("custom_dir") else None,
            )
        )

    # --- Game Watcher endpoints ---

    def get_watcher_status(self) -> dict[str, Any]:
        return self._wrap(self._watcher.get_status)

    def scan_running_games(self) -> dict[str, Any]:
        return self._wrap(lambda: self._watcher.scan_once())

    def update_watcher_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _upd() -> dict[str, Any]:
            raw = dict(payload or {})
            if self._monetization.is_game_watcher_pro_only() and raw.get("enabled", True):
                self._require_pro("game_watcher")
            try:
                saved = self._store.update_game_watcher_config(raw)
            except OSError:
                saved = self._watcher.update_config(raw)
                return self._watcher.get_status()
            self._watcher.update_config(saved)
            return self._watcher.get_status()

        return self._wrap(_upd)

    def set_watcher_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _set() -> dict[str, Any]:
            if self._monetization.is_game_watcher_pro_only():
                self._require_pro("game_watcher")
            game_id = str(payload["game_id"]).strip().lower()
            cfg = self._store.get_game_watcher_config()
            rules = dict(cfg.get("rules") or {})
            rules[game_id] = {
                "enabled": bool(payload.get("enabled", True)),
                "crosshair_id": str(payload.get("crosshair_id") or "").strip(),
                "auto_overlay": bool(payload.get("auto_overlay", False)),
                "preset_id": str(payload.get("preset_id") or "").strip(),
            }
            saved = self._store.update_game_watcher_config({"rules": rules})
            self._watcher.update_config(saved)
            return self._watcher.get_status()

        return self._wrap(_set)

    def delete_watcher_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _del() -> dict[str, Any]:
            game_id = str(payload["game_id"]).strip().lower()
            cfg = self._store.get_game_watcher_config()
            rules = dict(cfg.get("rules") or {})
            rules.pop(game_id, None)
            saved = self._store.update_game_watcher_config({"rules": rules})
            self._watcher.update_config(saved)
            return self._watcher.get_status()

        return self._wrap(_del)

    def get_overlay_state(self) -> dict[str, Any]:
        return self._wrap(self._utilities.get_overlay_state)

    def start_overlay(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._wrap(lambda: self._utilities.start_overlay(payload))

    def update_overlay(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._utilities.update_overlay(payload))

    def stop_overlay(self) -> dict[str, Any]:
        return self._wrap(self._utilities.stop_overlay)

    def shutdown(self) -> None:
        try:
            self._watcher.stop()
        except Exception:
            pass
        try:
            self._hotkeys.stop()
        except Exception:
            pass
        try:
            self._utilities.stop_overlay()
        except Exception:
            pass
        try:
            self._google_auth.shutdown()
        except Exception:
            pass

    def save_text_file(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _save() -> dict[str, Any]:
            filename = sanitize_export_filename(str(payload.get("filename") or "export.txt"))
            content = str(payload.get("content") or "")
            if len(content.encode("utf-8", errors="ignore")) > MAX_EXPORT_BYTES:
                raise ValueError("Размер экспортируемого файла превышает 2 МБ.")
            if self._save_dialog_handler:
                chosen = self._save_dialog_handler(filename, content)
                if not chosen:
                    return {"saved": False, "cancelled": True}
                return {"saved": True, "path": chosen}
            target_dir = (Path.home() / "Downloads").resolve()
            target_dir.mkdir(parents=True, exist_ok=True)
            out_path = (target_dir / filename).resolve()
            if not out_path.is_relative_to(target_dir):
                raise PermissionError("Недопустимый путь для сохранения файла.")
            atomic_write_text(out_path, content)
            return {"saved": True, "path": str(out_path)}

        return self._wrap(_save)

    # --- Games Hub & Pro players endpoints ---

    def list_game_hubs(self) -> dict[str, Any]:
        return self._wrap(self._games_hub.list_hubs)

    def open_config_folder(self, payload: dict[str, Any]) -> dict[str, Any]:
        game_id = str(payload.get("game_id") or "").strip() or None
        return self._wrap(
            lambda: self._games_hub.open_config_folder(str(payload.get("path", "")), game_id=game_id)
        )

    def get_game_opt_status(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: self._games_hub.get_opt_status(str(payload["game_id"])))

    def pick_game_config_folder(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _pick() -> dict[str, Any]:
            game_id = str(payload["game_id"])
            if not self._open_folder_dialog_handler:
                raise RuntimeError("Выбор папки через проводник доступен в десктопном окне GameEdit.")
            current = self._games_hub.get_opt_status(game_id)
            initial_dir = str(current.get("config_dir") or "")
            chosen = self._open_folder_dialog_handler(initial_dir)
            if not chosen:
                return {"cancelled": True}
            status = self._games_hub.set_config_folder(game_id, chosen)
            return {
                "cancelled": False,
                "path": status["config_dir"],
                "status": status,
            }

        return self._wrap(_pick)

    def set_game_config_folder(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _set() -> dict[str, Any]:
            game_id = str(payload["game_id"])
            raw_dir = str(payload.get("path") or "")
            status = self._games_hub.set_config_folder(game_id, raw_dir)
            return {
                "path": status["config_dir"],
                "status": status,
            }

        return self._wrap(_set)

    def reset_game_config_folder(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _reset() -> dict[str, Any]:
            game_id = str(payload["game_id"])
            status = self._games_hub.reset_config_folder(game_id)
            return {
                "path": status["config_dir"],
                "status": status,
            }

        return self._wrap(_reset)

    def auto_optimize_game(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            self._require_pro("game_optimizer")
            return self._games_hub.auto_optimize(
                game_id=str(payload["game_id"]),
                profile=str(payload.get("profile", "esports")),
                custom_file=str(payload["custom_file"]) if payload.get("custom_file") else None,
            )

        return self._wrap(_exec)

    def restore_game_optimization(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            self._require_pro("game_optimizer")
            return self._games_hub.restore_optimization(str(payload["game_id"]))

        return self._wrap(_exec)

    def pick_and_optimize_game(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _pick() -> dict[str, Any]:
            self._require_pro("game_optimizer")
            if not self._open_file_dialog_handler:
                raise RuntimeError("Выбор файла вручную доступен в десктопном окне GameEdit.")
            chosen = self._open_file_dialog_handler()
            if not chosen:
                return {"cancelled": True}
            return self._games_hub.auto_optimize(
                game_id=str(payload["game_id"]),
                profile=str(payload.get("profile", "esports")),
                custom_file=chosen,
            )

        return self._wrap(_pick)

    def list_pro_players(self) -> dict[str, Any]:
        return self._wrap(self._pro_settings.list_players)

    # --- Per-Game Interactive Config Builder endpoints ---

    def get_config_builder_schema(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._games_hub.get_config_builder_schema(str(payload["game_id"]))
        )

    def build_game_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._games_hub.build_game_config(
                str(payload["game_id"]),
                dict(payload),
            )
        )

    def install_game_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._games_hub.install_game_config(
                str(payload["game_id"]),
                dict(payload),
                file_id=str(payload["file_id"]) if payload.get("file_id") else None,
                custom_dir=str(payload["custom_dir"]) if payload.get("custom_dir") else None,
            )
        )

    def restore_game_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(
            lambda: self._games_hub.restore_game_config(str(payload["game_id"]))
        )
