"""PyWebView JS-Python API bridge exposing all modular GameEdit capabilities."""

from __future__ import annotations

import base64
import concurrent.futures
import os
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable

from app.config import CONFIG
from app.core.ads_service import AdsService
from app.core.config_sens import ConfigSensitivityService
from app.core.crosshair_codes import decode_any_crosshair_code, encode_crosshair_codes
from app.core.crosshair_hotkeys import CrosshairHotkeyService, crosshair_settings_to_overlay_payload
from app.core.disk_analyzer import (
    analyze_disk_space,
    clean_app_caches,
    clean_shader_caches,
    empty_recycle_bin,
    open_disk_path,
    open_windows_storage_settings,
    recycle_disk_item,
    scan_shader_caches,
)
from app.core.fps_benchmark import compare_fps_logs, parse_fps_log
from app.core.fps_overlay import (
    FpsOverlayManager,
    list_attachable_windows,
    set_windows_autostart_enabled,
)
from app.core.fps_telemetry import enable_fullscreen_overlay_compatibility
from app.core.rtss_osd import ensure_rtss_profiles, get_rtss_status, launch_rtss as launch_rtss_server
from app.core.game_optimizer import GameAutoOptimizer
from app.core.game_watcher import GameWatcherService
from app.core.hardware_profiler import HardwareProfilerService
from app.core.network_boost import (
    apply_dns_provider,
    benchmark_dns_providers,
    list_boostable_processes,
    ping_game_servers,
    run_game_boost,
)
from app.core.rollback_center import RollbackCenterService
from app.core.startup_manager import StartupManager
from app.core.system_checklist import run_system_checklist
from app.core.uwp_manager import UwpAppManager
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
from app.core.updater import AppUpdaterService, DEFAULT_GITHUB_REPO, UpdateError
from app.data.registry import GameRegistry
from app.modules import (
    ConverterModule,
    CrosshairModule,
    FpsOverlayModule,
    GameWatcherModule,
    GamesHubModule,
    MouseLabModule,
    ProSettingsModule,
    ProfilesModule,
    SettingsModule,
    UtilitiesModule,
    WindowsTweaksModule,
)
from app.storage.store import LocalStore

_GITHUB_REPO_URL = f"https://github.com/{DEFAULT_GITHUB_REPO}"
_TELEGRAM_SUPPORT_URL = "https://t.me/GameEdit_Bot"
_ALLOWED_SUPPORT_TIERS = frozenset({"coffee", "boost", "legend"})


class AppBridge:
    """Unified API exposed to the frontend via window.pywebview.api (or HTTP in --web mode)."""

    def __init__(
        self,
        registry: GameRegistry | None = None,
        store: LocalStore | None = None,
        tweaks_engine: WindowsTweaksEngine | None = None,
        startup_manager: StartupManager | None = None,
        uwp_manager: UwpAppManager | None = None,
        game_optimizer: GameAutoOptimizer | None = None,
        updater: AppUpdaterService | None = None,
        open_browser: Callable[[str], bool] | None = None,
        on_close_request: Callable[[], None] | None = None,
        save_dialog_handler: Callable[[str, str], str | None] | None = None,
        save_png_dialog_handler: Callable[[str, bytes], str | None] | None = None,
        open_file_dialog_handler: Callable[[], str | None] | None = None,
        open_folder_dialog_handler: Callable[[str], str | None] | None = None,
        hide_to_tray_handler: Callable[[], bool] | None = None,
        window_minimize_handler: Callable[[], dict[str, Any]] | None = None,
        window_toggle_maximize_handler: Callable[[], dict[str, Any]] | None = None,
        window_close_handler: Callable[[], dict[str, Any]] | None = None,
        window_state_handler: Callable[[], dict[str, Any]] | None = None,
        window_set_bounds_handler: Callable[[int, int, int, int], dict[str, Any]] | None = None,
    ) -> None:
        self._registry = registry or GameRegistry()
        self._store = store or LocalStore()
        self._converter = ConverterModule(self._registry, self._store)
        self._windows_tweaks = WindowsTweaksModule(tweaks_engine)
        self._startup_manager = startup_manager or StartupManager(
            admin_override=tweaks_engine._admin_override if tweaks_engine is not None else None
        )
        self._uwp_manager = uwp_manager or UwpAppManager(
            admin_override=tweaks_engine._admin_override if tweaks_engine is not None else None
        )
        self._profiles = ProfilesModule(self._registry, self._store)
        self._utilities = UtilitiesModule()
        self._pro_settings = ProSettingsModule(self._registry)
        self._hardware = HardwareProfilerService()
        self._games_hub = GamesHubModule(
            self._registry,
            self._pro_settings,
            optimizer=game_optimizer,
            builder_backup_root=self._store._dir / "builder_backups",
        )
        self._games_hub._optimizer._hw_profiler = self._hardware
        self._config_sens = ConfigSensitivityService(
            optimizer=self._games_hub._optimizer,
            backup_root=self._store._dir / "sens_backups",
        )
        self._rollback_center = RollbackCenterService(
            tweaks_engine=self._windows_tweaks._engine,
            game_optimizer=self._games_hub._optimizer,
            config_builder=self._games_hub._config_builder,
            config_sens=self._config_sens,
            registry=self._registry,
        )
        self._crosshair = CrosshairModule(self._store)
        self._fps_overlay_module = FpsOverlayModule()
        self._mouse_lab = MouseLabModule()
        self._game_watcher = GameWatcherModule()
        self._settings = SettingsModule()
        self._ads = AdsService(
            override_path=None
            if getattr(self._store, "_explicit_dir", False)
            else (self._store._dir / "ads_override.json")
        )
        self._updater = updater or AppUpdaterService(
            updates_dir=(self._store._dir / "updates") if getattr(self._store, "_explicit_dir", False) else None
        )
        self._open_browser = open_browser or webbrowser.open
        self._on_close_request = on_close_request
        self._save_dialog_handler = save_dialog_handler
        self._save_png_dialog_handler = save_png_dialog_handler
        self._open_file_dialog_handler = open_file_dialog_handler
        self._open_folder_dialog_handler = open_folder_dialog_handler
        self._hide_to_tray_handler = hide_to_tray_handler
        self._window_minimize_handler = window_minimize_handler
        self._window_toggle_maximize_handler = window_toggle_maximize_handler
        self._window_close_handler = window_close_handler
        self._window_state_handler = window_state_handler
        self._window_set_bounds_handler = window_set_bounds_handler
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
        fps_cfg = self._store.get_fps_overlay_config()
        self._fps_overlay = FpsOverlayManager(
            initial_config=fps_cfg,
        )
        self._fps_overlay.start_hotkey_listener()
        if sys.platform == "win32" and not getattr(self._store, "_explicit_dir", False):
            # Launch installed RTSS alongside GameEdit in the background so Fullscreen OSD is ready immediately
            def _auto_launch_rtss_bg() -> None:
                try:
                    st = get_rtss_status()
                    if st["installed"]:
                        ensure_rtss_profiles(install_exe=st["install_path"], reload_now=st["running"])
                        if not st["running"]:
                            launch_rtss_server(wait_sec=4.0)
                except Exception:
                    pass

            threading.Thread(
                target=_auto_launch_rtss_bg,
                name="GameEditRtssAutoLaunch",
                daemon=True,
            ).start()
        if sys.platform == "win32" and fps_cfg.get("auto_start"):
            try:
                self._fps_overlay.start(fps_cfg)
            except Exception:
                pass
        self._modules = [
            self._converter.descriptor,
            self._games_hub.descriptor,
            self._crosshair.descriptor,
            self._windows_tweaks.descriptor,
            self._fps_overlay_module.descriptor,
            self._mouse_lab.descriptor,
            self._game_watcher.descriptor,
            self._profiles.descriptor,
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

    def _visible_modules(self) -> list[dict[str, Any]]:
        ordered = sorted(
            self._modules,
            key=lambda x: (
                1 if x.position == "bottom" else 0,
                1 if (x.position != "bottom" and x.id == "profiles") else 0,
                x.order,
            ),
        )
        return [m.to_dict() for m in ordered]

    @staticmethod
    def _support_info() -> dict[str, str]:
        da_url = str(os.environ.get("GAMEEDIT_DONATIONALERTS_URL") or "").strip()
        if da_url:
            parsed = urllib.parse.urlparse(da_url)
            if parsed.scheme != "https" or not parsed.netloc:
                da_url = ""
        return {
            "github_url": _GITHUB_REPO_URL,
            "telegram_url": _TELEGRAM_SUPPORT_URL,
            "donation_alerts_url": da_url,
            "license": "MIT",
        }

    @staticmethod
    def _wrap(fn: Callable[[], Any]) -> dict[str, Any]:
        try:
            return {"ok": True, "data": fn()}
        except (
            SensitivityError,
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
        """Return initial state needed to boot the UI in one round-trip (parallelized probes)."""
        def _build() -> dict[str, Any]:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                fut_tweaks = pool.submit(self._windows_tweaks.get_state)
                fut_hw = pool.submit(self._hardware.get_profile)
                fut_watcher = pool.submit(self._watcher.scan_once, trigger_actions=False)
                tweaks_state = fut_tweaks.result()
                hw_profile = fut_hw.result()
                watcher_state = fut_watcher.result()

            return {
                "app": {
                    "name": CONFIG.app_name,
                    "version": CONFIG.version,
                    "license": "MIT",
                    "github_url": _GITHUB_REPO_URL,
                },
                "support": self._support_info(),
                "ads": self._ads.get_public_ads(),
                "update": self._updater.get_status(),
                "modules": self._visible_modules(),
                "games": [g.to_dict() for g in self._registry.list_all()],
                "active_account": self._store.get_active_account(),
                "preferences": self._store.get_preferences(),
                "crosshair_settings": self._store.get_crosshair_settings(),
                "crosshair_hotkeys": self._store.get_crosshair_hotkeys(),
                "saved_crosshairs": self._crosshair.list_saved(),
                "crosshair_catalog": self._crosshair.list_catalog(),
                "presets": self._profiles.list_presets(),
                "history": self._store.list_history(),
                "windows_tweaks": tweaks_state,
                "hardware": hw_profile,
                "scope_profiles": self._utilities.list_scope_profiles(),
                "overlay": self._utilities.get_overlay_state(),
                "fps_overlay": self._fps_overlay.get_state(include_live=False),
                "game_hubs": self._games_hub.list_hubs(),
                "pro_players": self._pro_settings.list_players(),
                "config_sens_support": self._config_sens.get_support_map(),
                "game_watcher": watcher_state,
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
            return self._profiles.import_presets_json(
                str(payload["content"]),
                max_total=None,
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
            return self._crosshair.import_saved_json(
                str(payload["content"]),
                max_total=None,
            )

        return self._wrap(_import)

    def list_crosshair_catalog(self) -> dict[str, Any]:
        return self._wrap(self._crosshair.list_catalog)

    # --- Local workspace profile, themes & portable backup ---

    def _workspace_bundle(self) -> dict[str, Any]:
        return {
            "modules": self._visible_modules(),
            "active_account": self._store.get_active_account(),
            "preferences": self._store.get_preferences(),
            "crosshair_settings": self._store.get_crosshair_settings(),
            "crosshair_hotkeys": self._store.get_crosshair_hotkeys(),
            "saved_crosshairs": self._crosshair.list_saved(),
            "presets": self._profiles.list_presets(),
            "history": self._store.list_history(),
            "game_watcher": self._watcher.get_status(),
        }

    def open_ad_url(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _open() -> dict[str, Any]:
            slot_id = str((payload or {}).get("slot_id") or "").strip()
            url = self._ads.get_slot_url(slot_id)
            return {"opened": bool(self._open_browser(url)), "slot_id": slot_id, "url": url}

        return self._wrap(_open)

    def open_support_url(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _open() -> dict[str, Any]:
            data = payload or {}
            target = str(data.get("target") or "github").strip().lower()
            tier = str(data.get("tier") or "").strip().lower()
            info = self._support_info()
            if target == "github":
                url = info["github_url"]
            elif target == "telegram":
                url = info["telegram_url"]
                if tier in _ALLOWED_SUPPORT_TIERS:
                    url = f"{url}?start={tier}"
            elif target == "donationalerts":
                url = info["donation_alerts_url"]
                if not url:
                    raise ValueError("Страница DonationAlerts пока не настроена.")
            else:
                raise ValueError(f"Неизвестный адрес поддержки: '{target}'.")
            return {"opened": bool(self._open_browser(url)), "url": url}

        return self._wrap(_open)

    def export_workspace(self) -> dict[str, Any]:
        return self._wrap(
            lambda: {
                "filename": "gameedit-backup.gameedit",
                "content": self._store.export_workspace_json(),
            }
        )

    def import_workspace(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _imp() -> dict[str, Any]:
            res = self._store.import_workspace_json(str((payload or {}).get("content") or ""))
            self._hotkeys.update_config(self._store.get_crosshair_hotkeys())
            self._watcher.update_config(self._store.get_game_watcher_config())
            res["bundle"] = self._workspace_bundle()
            return res

        return self._wrap(_imp)

    # --- In-place App Updater (no Setup wizard) ---

    def get_update_status(self) -> dict[str, Any]:
        return self._wrap(self._updater.get_status)

    def check_for_updates(self) -> dict[str, Any]:
        return self._wrap(self._updater.check_for_updates)

    def install_app_update(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._updater.start_update(on_ready_to_restart=self._on_close_request)
        )

    def update_account(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _update() -> dict[str, Any]:
            custom_theme = payload.get("custom_theme")
            self._store.update_account(
                account_id=str(payload["account_id"]) if payload.get("account_id") else None,
                name=str(payload["name"]) if payload.get("name") is not None else None,
                theme=str(payload["theme"]) if payload.get("theme") is not None else None,
                custom_theme=custom_theme if isinstance(custom_theme, dict) else None,
                logo=str(payload["logo"]) if payload.get("logo") is not None else None,
            )
            return self._workspace_bundle()

        return self._wrap(_update)

    # --- Windows tweaks endpoints ---

    def get_tweaks_state(self) -> dict[str, Any]:
        return self._wrap(self._windows_tweaks.get_state)

    def get_preflight_diagnostics(self) -> dict[str, Any]:
        return self._wrap(self._windows_tweaks.get_preflight_diagnostics)

    def get_hardware_profile(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        force = bool((payload or {}).get("force_refresh", False))
        return self._wrap(lambda: self._hardware.get_profile(force_refresh=force))

    def get_upgrade_advisor(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        game_id = str(data.get("game_id") or "cs2").strip().lower()
        force = bool(data.get("force_refresh", False))
        return self._wrap(lambda: self._hardware.get_upgrade_advisor(game_id, force_refresh=force))

    def analyze_disk_space(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            drive = str((payload or {}).get("drive") or "").strip() or None
            return analyze_disk_space(drive=drive)

        return self._wrap(_exec)

    def open_disk_path(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: open_disk_path(str((payload or {}).get("path") or "")))

    def open_windows_storage(self) -> dict[str, Any]:
        return self._wrap(open_windows_storage_settings)

    def clean_app_caches(self) -> dict[str, Any]:
        return self._wrap(clean_app_caches)

    def scan_shader_caches(self) -> dict[str, Any]:
        return self._wrap(scan_shader_caches)

    def clean_shader_caches(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        raw_ids = (payload or {}).get("group_ids")
        group_ids = list(raw_ids) if isinstance(raw_ids, list) and raw_ids else None
        return self._wrap(lambda: clean_shader_caches(group_ids))

    def get_system_checklist(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        force = bool((payload or {}).get("force_refresh", False))
        return self._wrap(
            lambda: run_system_checklist(
                hardware_profile=self._hardware.get_profile(force_refresh=force),
                tweaks_engine=self._windows_tweaks._engine,
            )
        )

    def get_rollback_overview(self) -> dict[str, Any]:
        return self._wrap(self._rollback_center.get_overview)

    def rollback_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload or {}
        return self._wrap(
            lambda: self._rollback_center.rollback_item(
                str(data.get("kind") or ""),
                str(data.get("id") or ""),
            )
        )

    def rollback_all(self) -> dict[str, Any]:
        return self._wrap(self._rollback_center.rollback_all)

    def parse_fps_log(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload or {}
        return self._wrap(
            lambda: parse_fps_log(
                str(data.get("content") or ""),
                filename=str(data.get("filename") or ""),
            )
        )

    def compare_fps_logs(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload or {}
        return self._wrap(
            lambda: compare_fps_logs(
                str(data.get("before_content") or ""),
                str(data.get("after_content") or ""),
                before_name=str(data.get("before_name") or "До настройки"),
                after_name=str(data.get("after_name") or "После настройки"),
            )
        )

    # --- Live FPS & Hardware OSD Overlay endpoints ---

    def get_fps_overlay_state(self) -> dict[str, Any]:
        return self._wrap(self._fps_overlay.get_state)

    def start_fps_overlay(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            saved_cfg = (
                self._store.update_fps_overlay_config(payload)
                if isinstance(payload, dict) and payload
                else self._store.get_fps_overlay_config()
            )
            return self._fps_overlay.start(saved_cfg)

        return self._wrap(_exec)

    def update_fps_overlay(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            saved_cfg = self._store.update_fps_overlay_config(payload or {})
            return self._fps_overlay.update(saved_cfg)

        return self._wrap(_exec)

    def stop_fps_overlay(self) -> dict[str, Any]:
        return self._wrap(self._fps_overlay.stop)

    def get_fps_telemetry(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        ensure = bool((payload or {}).get("ensure_telemetry", False))
        return self._wrap(lambda: self._fps_overlay.get_live_snapshot(ensure_telemetry=ensure))

    def start_fps_recording(self) -> dict[str, Any]:
        return self._wrap(self._fps_overlay.telemetry.start_benchmark)

    def stop_fps_recording(self) -> dict[str, Any]:
        return self._wrap(self._fps_overlay.telemetry.stop_benchmark)

    def enable_fps_fullscreen_compat(self) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            res = enable_fullscreen_overlay_compatibility()
            state = self._fps_overlay.get_state()
            return {**res, "state": state}

        return self._wrap(_exec)

    def launch_rtss(self) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            res = launch_rtss_server(wait_sec=4.0)
            state = self._fps_overlay.get_state()
            return {**res, "state": state}

        return self._wrap(_exec)

    def list_fps_attachable_apps(self) -> dict[str, Any]:
        return self._wrap(list_attachable_windows)

    def set_windows_autostart(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            enabled = bool((payload or {}).get("enabled", False))
            res = set_windows_autostart_enabled(enabled)
            return {**res, "state": self._fps_overlay.get_state(include_live=False)}

        return self._wrap(_exec)

    def empty_recycle_bin(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            drive = str((payload or {}).get("drive") or "").strip() or None
            return empty_recycle_bin(drive=drive)

        return self._wrap(_exec)

    def recycle_disk_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._wrap(lambda: recycle_disk_item(str((payload or {}).get("path") or "")))

    def list_startup_items(self) -> dict[str, Any]:
        return self._wrap(self._startup_manager.list_items)

    def set_startup_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            return self._startup_manager.set_item_enabled(
                scope=str(payload["scope"]),
                name=str(payload["name"]),
                enabled=bool(payload["enabled"]),
            )

        return self._wrap(_exec)

    def list_uwp_apps(self) -> dict[str, Any]:
        return self._wrap(self._uwp_manager.list_apps)

    def remove_uwp_apps(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            raw_ids = (payload or {}).get("app_ids")
            app_ids = list(raw_ids) if isinstance(raw_ids, list) else []
            deprovision = bool((payload or {}).get("deprovision", False))
            return self._uwp_manager.remove_apps(app_ids, deprovision=deprovision)

        return self._wrap(_exec)

    def benchmark_dns(self) -> dict[str, Any]:
        return self._wrap(benchmark_dns_providers)

    def apply_dns_provider(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            provider_id = str((payload or {}).get("provider_id") or "").strip().lower()
            return apply_dns_provider(provider_id, is_admin=self._windows_tweaks._engine.is_admin)

        return self._wrap(_exec)

    def set_tweak(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            return self._windows_tweaks.set_tweak(
                tweak_id=str(payload["id"]),
                enabled=bool(payload["enabled"]),
            )

        return self._wrap(_exec)

    def apply_gaming_tweaks(self) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            return self._windows_tweaks.apply_gaming_preset()

        return self._wrap(_exec)

    def revert_all_tweaks(self) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            return self._windows_tweaks.revert_all()

        return self._wrap(_exec)

    def run_tweak_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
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
        trim_ram = bool(data.get("trim_ram", False))
        return self._wrap(lambda: run_game_boost(exes, flush_dns=flush_dns, trim_ram=trim_ram))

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

    def window_minimize(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._window_minimize_handler() if self._window_minimize_handler else {"minimized": False}
        )

    def window_toggle_maximize(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._window_toggle_maximize_handler() if self._window_toggle_maximize_handler else {"maximized": False}
        )

    def window_close(self) -> dict[str, Any]:
        return self._wrap(lambda: self._window_close_handler() if self._window_close_handler else {"action": "none"})

    def window_get_state(self) -> dict[str, Any]:
        return self._wrap(
            lambda: self._window_state_handler()
            if self._window_state_handler
            else {"frameless": False, "maximized": False, "rect": None}
        )

    def window_set_bounds(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            if not self._window_set_bounds_handler:
                return {"ok": False}
            return self._window_set_bounds_handler(
                int(payload["x"]),
                int(payload["y"]),
                int(payload["w"]),
                int(payload["h"]),
            )

        return self._wrap(_exec)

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
        return self._wrap(lambda: self._watcher.get_status_fresh(max_age_sec=1.5))

    def scan_running_games(self) -> dict[str, Any]:
        return self._wrap(lambda: self._watcher.scan_once())

    def update_watcher_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _upd() -> dict[str, Any]:
            raw = dict(payload or {})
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
            self._fps_overlay.shutdown()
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
            return self._games_hub.auto_optimize(
                game_id=str(payload["game_id"]),
                profile=str(payload.get("profile", "esports")),
                custom_file=str(payload["custom_file"]) if payload.get("custom_file") else None,
            )

        return self._wrap(_exec)

    def restore_game_optimization(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            return self._games_hub.restore_optimization(str(payload["game_id"]))

        return self._wrap(_exec)

    def pick_and_optimize_game(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _pick() -> dict[str, Any]:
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
        def _build() -> dict[str, Any]:
            return self._games_hub.build_game_config(
                str(payload["game_id"]),
                dict(payload),
            )

        return self._wrap(_build)

    def install_game_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _install() -> dict[str, Any]:
            return self._games_hub.install_game_config(
                str(payload["game_id"]),
                dict(payload),
                file_id=str(payload["file_id"]) if payload.get("file_id") else None,
                custom_dir=str(payload["custom_dir"]) if payload.get("custom_dir") else None,
            )

        return self._wrap(_install)

    def restore_game_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        def _restore() -> dict[str, Any]:
            return self._games_hub.restore_game_config(str(payload["game_id"]))

        return self._wrap(_restore)
