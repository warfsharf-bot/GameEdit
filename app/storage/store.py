"""JSON-backed local storage for GameEdit profiles, presets, crosshairs, history, and themes."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import CONFIG, get_roaming_data_dir
from app.core.crosshair_hotkeys import default_hotkey_config, sanitize_hotkey_config
from app.core.fps_overlay import default_fps_overlay_config, sanitize_fps_overlay_config
from app.core.game_watcher import default_watcher_config, sanitize_watcher_config
from app.core.security import atomic_write_text, validate_json_import_size

MAX_HISTORY_ITEMS = 25
MAX_PRESETS = 200
MAX_SAVED_CROSSHAIRS = 200

VALID_THEMES = (
    "cyber_cyan",
    "obsidian_dark",
    "crimson_esports",
    "hyper_violet",
    "emerald_tactical",
    "solar_amber",
    "arctic_frost",
    "custom",
)

VALID_THEME_FONTS = ("system", "geometric", "mono")

VALID_LOGOS = (
    "logo_reticle",
    "logo_monogram",
    "logo_shield",
    "logo_prism",
    "logo_pulse",
)

# Active interface languages (other locale files are preserved in ui/locales/ for future activation)
VALID_LANGUAGES = (
    "ru",
    "en",
)


def _default_preferences() -> dict[str, Any]:
    return {
        "last_source_game": "cs2",
        "last_target_game": "valorant",
        "last_sensitivity": 1.25,
        "last_source_dpi": 800,
        "last_target_dpi": 800,
        "sync_dpi": True,
        "minimize_to_tray": False,
        "language": "ru",
    }


def _sanitize_hex_color(raw: Any, fallback: str = "") -> str:
    clean = str(raw or "").strip().lower()
    if len(clean) == 7 and clean.startswith("#"):
        try:
            int(clean[1:], 16)
            return clean
        except ValueError:
            pass
    return fallback


def _default_custom_theme() -> dict[str, Any]:
    return {
        "name": "Моя тема",
        "bg_app": "#090a0f",
        "bg_sidebar": "#0e1017",
        "bg_surface": "#151822",
        "bg_input": "#0f121a",
        "accent": "#38bdf8",
        "accent_secondary": "#818cf8",
        "text_primary": "#f8fafc",
        "text_secondary": "#94a3b8",
        "border_color": "#94a3b8",
        "banner_auto": True,
        "banner_bg_1": "#0b1120",
        "banner_bg_2": "#172033",
        "banner_art_opacity": 95,
        "glow_intensity": 100,
        "border_strength": 100,
        "radius": 18,
        "font_preset": "system",
    }


def _clamp_int(raw: Any, low: int, high: int, fallback: int) -> int:
    try:
        return max(low, min(high, int(round(float(raw)))))
    except (TypeError, ValueError):
        return fallback


def sanitize_custom_theme(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = _default_custom_theme()
    if not isinstance(raw, dict):
        return base
    out = dict(base)
    out.update(raw)
    name = str(out.get("name") or base["name"]).strip()[:32] or base["name"]
    font = str(out.get("font_preset") or "system").strip().lower()
    if font not in VALID_THEME_FONTS:
        font = "system"
    return {
        "name": name,
        "bg_app": _sanitize_hex_color(out.get("bg_app"), base["bg_app"]),
        "bg_sidebar": _sanitize_hex_color(out.get("bg_sidebar"), base["bg_sidebar"]),
        "bg_surface": _sanitize_hex_color(out.get("bg_surface"), base["bg_surface"]),
        "bg_input": _sanitize_hex_color(out.get("bg_input"), base["bg_input"]),
        "accent": _sanitize_hex_color(out.get("accent"), base["accent"]),
        "accent_secondary": _sanitize_hex_color(out.get("accent_secondary"), base["accent_secondary"]),
        "text_primary": _sanitize_hex_color(out.get("text_primary"), base["text_primary"]),
        "text_secondary": _sanitize_hex_color(out.get("text_secondary"), base["text_secondary"]),
        "border_color": _sanitize_hex_color(out.get("border_color"), base["border_color"]),
        "banner_auto": bool(out.get("banner_auto", True)),
        "banner_bg_1": _sanitize_hex_color(out.get("banner_bg_1"), base["banner_bg_1"]),
        "banner_bg_2": _sanitize_hex_color(out.get("banner_bg_2"), base["banner_bg_2"]),
        "banner_art_opacity": _clamp_int(out.get("banner_art_opacity"), 0, 100, base["banner_art_opacity"]),
        "glow_intensity": _clamp_int(out.get("glow_intensity"), 0, 150, base["glow_intensity"]),
        "border_strength": _clamp_int(out.get("border_strength"), 40, 220, base["border_strength"]),
        "radius": _clamp_int(out.get("radius"), 4, 24, base["radius"]),
        "font_preset": font,
    }


def _default_crosshair() -> dict[str, Any]:
    return {
        "length": 4,
        "thickness": 1,
        "gap": -2,
        "outline": True,
        "outlineThickness": 1,
        "outlineColor": "#000000",
        "dot": False,
        "dotSize": 0,
        "tStyle": False,
        "rotation": 0,
        "ring": False,
        "ringRadius": 10,
        "ringThickness": 1,
        "alpha": 255,
        "colorIdx": 0,
        "customColor": "",
        "bg": "dust",
        "overlayScale": 1.0,
        "offsetX": 0,
        "offsetY": 0,
        "monitorIndex": 0,
    }


def _sanitize_crosshair_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = _default_crosshair()
    if not isinstance(raw, dict):
        return base
    out = dict(base)
    out.update(raw)
    return {
        "length": max(0.0, min(20.0, round(float(out.get("length", 4.0)), 2))),
        "thickness": max(0.5, min(6.0, round(float(out.get("thickness", 1.0)), 2))),
        "gap": max(-6.0, min(15.0, round(float(out.get("gap", -2.0)), 2))),
        "outline": bool(out.get("outline", True)),
        "outlineThickness": max(0.5, min(4.0, round(float(out.get("outlineThickness", 1.0)), 2))),
        "outlineColor": _sanitize_hex_color(out.get("outlineColor"), "#000000"),
        "dot": bool(out.get("dot", False)),
        "dotSize": max(0.0, min(6.0, round(float(out.get("dotSize", 0.0)), 2))),
        "tStyle": bool(out.get("tStyle", False)),
        "rotation": max(0.0, min(90.0, round(float(out.get("rotation", 0.0)), 1))),
        "ring": bool(out.get("ring", False)),
        "ringRadius": max(3.0, min(36.0, round(float(out.get("ringRadius", 10.0)), 1))),
        "ringThickness": max(0.5, min(4.0, round(float(out.get("ringThickness", 1.0)), 2))),
        "alpha": max(20, min(255, int(out.get("alpha", 255)))),
        "colorIdx": max(0, min(5, int(out.get("colorIdx", 0)))),
        "customColor": _sanitize_hex_color(out.get("customColor"), ""),
    }


def _make_account(
    *,
    account_id: str | None = None,
    name: str = "Локальный профиль",
    tag: str = "LOCAL",
    avatar_color: str = "#38bdf8",
    theme: str = "cyber_cyan",
    custom_theme: dict[str, Any] | None = None,
    logo: str = "logo_reticle",
    preferences: dict[str, Any] | None = None,
    presets: list[dict[str, Any]] | None = None,
    history: list[dict[str, Any]] | None = None,
    crosshair: dict[str, Any] | None = None,
    saved_crosshairs: list[dict[str, Any]] | None = None,
    crosshair_hotkeys: dict[str, Any] | None = None,
    game_watcher: dict[str, Any] | None = None,
    fps_overlay: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prefs = _default_preferences()
    if preferences:
        prefs.update(preferences)
    if str(prefs.get("language") or "ru").strip().lower() not in VALID_LANGUAGES:
        prefs["language"] = "ru"
    ch = _default_crosshair()
    if crosshair:
        ch.update(crosshair)
    clean_saved_ch: list[dict[str, Any]] = []
    for item in saved_crosshairs or []:
        if not isinstance(item, dict):
            continue
        clean_saved_ch.append(
            {
                "id": str(item.get("id") or uuid.uuid4().hex[:10]),
                "name": str(item.get("name") or "Мой прицел").strip()[:48] or "Мой прицел",
                "game": str(item.get("game") or "CS2 / VALORANT").strip()[:28] or "CS2 / VALORANT",
                "tag": str(item.get("tag") or "Свой").strip()[:20] or "Свой",
                "notes": str(item.get("notes") or "").strip()[:160],
                "settings": _sanitize_crosshair_settings(item.get("settings")),
                "created_at": str(item.get("created_at") or datetime.now(timezone.utc).isoformat()),
            }
        )
    return {
        "id": account_id or "local",
        "name": name.strip()[:48] or "Локальный профиль",
        "tag": tag.strip()[:12].upper() or "LOCAL",
        "avatar_color": _sanitize_hex_color(avatar_color, "#38bdf8"),
        "theme": theme if theme in VALID_THEMES else "cyber_cyan",
        "custom_theme": sanitize_custom_theme(custom_theme),
        "logo": logo if logo in VALID_LOGOS else "logo_reticle",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "preferences": prefs,
        "presets": list(presets or []),
        "history": list(history or []),
        "crosshair": ch,
        "saved_crosshairs": clean_saved_ch,
        "crosshair_hotkeys": sanitize_hotkey_config(crosshair_hotkeys),
        "game_watcher": sanitize_watcher_config(game_watcher),
        "fps_overlay": sanitize_fps_overlay_config(fps_overlay),
    }


class LocalStore:
    """Local JSON repository stored in %APPDATA%/GameEdit/state.json."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._explicit_dir = data_dir is not None
        self._dir = data_dir or CONFIG.user_data_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._file = self._dir / "state.json"
        self._lock = threading.RLock()
        self._state = self._load()

    def _default_state(self) -> dict[str, Any]:
        local_acc = _make_account(account_id="local", name="Локальный профиль", tag="LOCAL")
        return {
            "version": 4,
            "active_account_id": local_acc["id"],
            "accounts": [local_acc],
        }

    def _load(self) -> dict[str, Any]:
        source_file = self._file
        if not source_file.exists() and not self._explicit_dir:
            # When falling back to AppData\LocalLow under Low Integrity, seed from Roaming state.json if present
            roaming_file = get_roaming_data_dir() / "state.json"
            if roaming_file != self._file and roaming_file.exists():
                source_file = roaming_file
        if not source_file.exists():
            return self._default_state()
        try:
            loaded = json.loads(source_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self._default_state()

        if not isinstance(loaded, dict):
            return self._default_state()

        # Migrate v1 single-user state transparently
        if "accounts" not in loaded or not isinstance(loaded.get("accounts"), list) or not loaded["accounts"]:
            migrated = _make_account(
                account_id="local",
                name="Локальный профиль",
                tag="LOCAL",
                preferences=loaded.get("preferences") if isinstance(loaded.get("preferences"), dict) else None,
                presets=loaded.get("presets") if isinstance(loaded.get("presets"), list) else [],
                history=loaded.get("history") if isinstance(loaded.get("history"), list) else [],
            )
            return {
                "version": 4,
                "active_account_id": migrated["id"],
                "accounts": [migrated],
            }

        sanitized_accounts: list[dict[str, Any]] = []
        for raw in loaded["accounts"]:
            if not isinstance(raw, dict):
                continue
            raw_id = str(raw.get("id") or uuid.uuid4().hex[:10])
            raw_name = str(raw.get("name") or "Локальный профиль")
            if raw_name in ("Гость", "Google User"):
                raw_name = "Локальный профиль"
            acc = _make_account(
                account_id=raw_id,
                name=raw_name,
                tag="LOCAL",
                avatar_color=str(raw.get("avatar_color") or "#38bdf8"),
                theme=str(raw.get("theme") or "cyber_cyan"),
                custom_theme=raw.get("custom_theme") if isinstance(raw.get("custom_theme"), dict) else None,
                logo=str(raw.get("logo") or "logo_reticle"),
                preferences=raw.get("preferences") if isinstance(raw.get("preferences"), dict) else None,
                presets=raw.get("presets") if isinstance(raw.get("presets"), list) else [],
                history=raw.get("history") if isinstance(raw.get("history"), list) else [],
                crosshair=raw.get("crosshair") if isinstance(raw.get("crosshair"), dict) else None,
                saved_crosshairs=raw.get("saved_crosshairs") if isinstance(raw.get("saved_crosshairs"), list) else [],
                crosshair_hotkeys=raw.get("crosshair_hotkeys") if isinstance(raw.get("crosshair_hotkeys"), dict) else None,
                game_watcher=raw.get("game_watcher") if isinstance(raw.get("game_watcher"), dict) else None,
                fps_overlay=raw.get("fps_overlay") if isinstance(raw.get("fps_overlay"), dict) else None,
            )
            if raw.get("created_at"):
                acc["created_at"] = str(raw["created_at"])
            sanitized_accounts.append(acc)

        if not sanitized_accounts:
            return self._default_state()

        active_id = str(loaded.get("active_account_id") or sanitized_accounts[0]["id"])
        if not any(a["id"] == active_id for a in sanitized_accounts):
            active_id = sanitized_accounts[0]["id"]

        return {
            "version": 4,
            "active_account_id": active_id,
            "accounts": sanitized_accounts,
        }

    def _save(self) -> None:
        with self._lock:
            atomic_write_text(
                self._file,
                json.dumps(self._state, ensure_ascii=False, indent=2),
                restrict_acl=True,
            )

    def _active(self) -> dict[str, Any]:
        active_id = self._state.get("active_account_id")
        for acc in self._state["accounts"]:
            if acc["id"] == active_id:
                return acc
        acc = self._state["accounts"][0]
        self._state["active_account_id"] = acc["id"]
        return acc

    def _summarize_account(self, acc: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": acc["id"],
            "name": acc["name"],
            "tag": acc["tag"],
            "avatar_color": acc["avatar_color"],
            "theme": acc["theme"],
            "custom_theme": sanitize_custom_theme(acc.get("custom_theme")),
            "logo": acc["logo"],
            "created_at": acc["created_at"],
            "presets_count": len(acc.get("presets", [])),
            "crosshairs_count": len(acc.get("saved_crosshairs", [])),
            "history_count": len(acc.get("history", [])),
            "is_active": acc["id"] == self._state.get("active_account_id"),
        }

    # --- Local workspace profile & appearance ---

    def get_active_account(self) -> dict[str, Any]:
        return self._summarize_account(self._active())

    def update_account(
        self,
        *,
        account_id: str | None = None,
        name: str | None = None,
        theme: str | None = None,
        custom_theme: dict[str, Any] | None = None,
        logo: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            target = (
                next((a for a in self._state["accounts"] if a["id"] == account_id), None)
                if account_id
                else self._active()
            )
            if target is None:
                raise KeyError("Профиль не найден.")
            if name is not None:
                clean_name = str(name).strip()[:48]
                if clean_name:
                    target["name"] = clean_name
            if theme is not None:
                if theme not in VALID_THEMES:
                    raise ValueError(f"Неизвестная тема: {theme}")
                target["theme"] = theme
            if custom_theme is not None:
                if not isinstance(custom_theme, dict):
                    raise ValueError("Некорректные настройки пользовательской темы.")
                merged = dict(sanitize_custom_theme(target.get("custom_theme")))
                merged.update(custom_theme)
                target["custom_theme"] = sanitize_custom_theme(merged)
            if logo is not None:
                if logo not in VALID_LOGOS:
                    raise ValueError(f"Неизвестный логотип: {logo}")
                target["logo"] = logo
            self._save()
            return self._summarize_account(target)

    def export_workspace_json(self) -> str:
        """Export the complete portable GameEdit workspace (presets, crosshairs, hotkeys, watcher, theme)."""
        with self._lock:
            acc = self._active()
            bundle = {
                "app": "GameEdit",
                "format": "gameedit_workspace_v1",
                "version": CONFIG.version,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "profile": {
                    "name": acc.get("name", "Локальный профиль"),
                    "theme": acc.get("theme", "cyber_cyan"),
                    "custom_theme": sanitize_custom_theme(acc.get("custom_theme")),
                    "logo": acc.get("logo", "logo_reticle"),
                },
                "preferences": dict(acc.get("preferences") or _default_preferences()),
                "presets": list(acc.get("presets") or []),
                "crosshair": dict(acc.get("crosshair") or _default_crosshair()),
                "saved_crosshairs": list(acc.get("saved_crosshairs") or []),
                "crosshair_hotkeys": sanitize_hotkey_config(acc.get("crosshair_hotkeys")),
                "game_watcher": sanitize_watcher_config(acc.get("game_watcher")),
                "fps_overlay": sanitize_fps_overlay_config(acc.get("fps_overlay")),
            }
            return json.dumps(bundle, ensure_ascii=False, indent=2)

    def import_workspace_json(self, raw_json: str) -> dict[str, Any]:
        """Validate and merge/restore a portable .gameedit workspace backup JSON."""
        validate_json_import_size(raw_json)
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError("Некорректный JSON-файл резервной копии GameEdit.") from exc
        if not isinstance(data, dict) or data.get("format") != "gameedit_workspace_v1":
            raise ValueError("Неподдерживаемый формат файла. Ожидается экспорт GameEdit (.gameedit / JSON).")

        with self._lock:
            acc = self._active()
            prof = data.get("profile")
            if isinstance(prof, dict):
                if prof.get("theme") in VALID_THEMES:
                    acc["theme"] = prof["theme"]
                if isinstance(prof.get("custom_theme"), dict):
                    acc["custom_theme"] = sanitize_custom_theme(prof["custom_theme"])
                if prof.get("logo") in VALID_LOGOS:
                    acc["logo"] = prof["logo"]
                clean_name = str(prof.get("name") or "").strip()[:48]
                if clean_name:
                    acc["name"] = clean_name

            prefs = data.get("preferences")
            if isinstance(prefs, dict):
                base_prefs = _default_preferences()
                for key in base_prefs:
                    if key in prefs:
                        if key == "language":
                            lang = str(prefs[key] or "ru").strip().lower()
                            if lang in VALID_LANGUAGES:
                                acc["preferences"][key] = lang
                        else:
                            acc["preferences"][key] = prefs[key]

            if isinstance(data.get("crosshair"), dict):
                acc["crosshair"].update(_sanitize_crosshair_settings(data["crosshair"]))
            if isinstance(data.get("crosshair_hotkeys"), dict):
                acc["crosshair_hotkeys"] = sanitize_hotkey_config(data["crosshair_hotkeys"])
            if isinstance(data.get("game_watcher"), dict):
                acc["game_watcher"] = sanitize_watcher_config(data["game_watcher"])
            if isinstance(data.get("fps_overlay"), dict):
                acc["fps_overlay"] = sanitize_fps_overlay_config(data["fps_overlay"])

            added_presets = 0
            if isinstance(data.get("presets"), list):
                added_presets = self.import_presets(data["presets"])
            added_crosshairs = 0
            if isinstance(data.get("saved_crosshairs"), list):
                added_crosshairs = self.import_saved_crosshairs(data["saved_crosshairs"])

            self._save()
            return {
                "imported": True,
                "added_presets": added_presets,
                "added_crosshairs": added_crosshairs,
                "theme": acc["theme"],
            }

    # --- Per-account preferences, crosshair, presets & history ---

    def get_preferences(self) -> dict[str, Any]:
        return dict(self._active()["preferences"])

    def update_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            clean = dict(updates)
            if "language" in clean:
                lang = str(clean["language"] or "ru").strip().lower()
                if lang not in VALID_LANGUAGES:
                    raise ValueError(f"Неподдерживаемый язык: {lang}")
                clean["language"] = lang
            prefs = self._active()["preferences"]
            changed = any(prefs.get(k) != v for k, v in clean.items())
            if changed:
                prefs.update(clean)
                self._save()
            return dict(prefs)

    def get_crosshair_settings(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._active()["crosshair"])

    def update_crosshair_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ch = self._active()["crosshair"]
            changed = any(ch.get(k) != v for k, v in updates.items())
            if changed:
                ch.update(updates)
                self._save()
            return dict(ch)

    def get_crosshair_hotkeys(self) -> dict[str, Any]:
        with self._lock:
            return sanitize_hotkey_config(self._active().get("crosshair_hotkeys"))

    def update_crosshair_hotkeys(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            clean = sanitize_hotkey_config(updates)
            self._active()["crosshair_hotkeys"] = clean
            self._save()
            return clean

    def list_saved_crosshairs(self) -> list[dict[str, Any]]:
        return list(self._active().get("saved_crosshairs", []))

    def save_crosshair(
        self,
        *,
        name: str,
        settings: dict[str, Any],
        game: str = "CS2 / VALORANT",
        tag: str = "Свой",
        notes: str = "",
        crosshair_id: str | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()[:48]
        if not clean_name:
            raise ValueError("Введите название прицела.")
        clean_settings = _sanitize_crosshair_settings(settings)
        items = self._active().setdefault("saved_crosshairs", [])

        if crosshair_id:
            for existing in items:
                if existing.get("id") == crosshair_id:
                    existing["name"] = clean_name
                    existing["game"] = game.strip()[:28] or "CS2 / VALORANT"
                    existing["tag"] = tag.strip()[:20] or "Свой"
                    existing["notes"] = notes.strip()[:160]
                    existing["settings"] = clean_settings
                    self._save()
                    return dict(existing)

        if len(items) >= MAX_SAVED_CROSSHAIRS:
            raise ValueError(f"Достигнут лимит сохранённых прицелов ({MAX_SAVED_CROSSHAIRS}).")
        entry = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "game": game.strip()[:28] or "CS2 / VALORANT",
            "tag": tag.strip()[:20] or "Свой",
            "notes": notes.strip()[:160],
            "settings": clean_settings,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        items.insert(0, entry)
        self._save()
        return dict(entry)

    def delete_saved_crosshair(self, crosshair_id: str) -> bool:
        acc = self._active()
        items = acc.get("saved_crosshairs", [])
        before = len(items)
        acc["saved_crosshairs"] = [c for c in items if c.get("id") != crosshair_id]
        changed = len(acc["saved_crosshairs"]) != before
        if changed:
            self._save()
        return changed

    def import_saved_crosshairs(self, items: list[dict[str, Any]], *, max_total: int | None = None) -> int:
        added = 0
        limit = min(MAX_SAVED_CROSSHAIRS, max_total) if max_total is not None else MAX_SAVED_CROSSHAIRS
        saved = self._active().setdefault("saved_crosshairs", [])
        existing_sigs = {
            (
                c.get("name"),
                c.get("settings", {}).get("length"),
                c.get("settings", {}).get("thickness"),
                c.get("settings", {}).get("gap"),
                c.get("settings", {}).get("colorIdx"),
                c.get("settings", {}).get("dot"),
                c.get("settings", {}).get("tStyle"),
            )
            for c in saved
        }
        for raw in items:
            if len(saved) >= limit:
                break
            if not isinstance(raw, dict) or not isinstance(raw.get("settings"), dict):
                continue
            name = str(raw.get("name") or "Импортированный прицел").strip()[:48] or "Импортированный прицел"
            st = _sanitize_crosshair_settings(raw["settings"])
            sig = (name, st["length"], st["thickness"], st["gap"], st["colorIdx"], st["dot"], st["tStyle"])
            if sig in existing_sigs:
                continue
            saved.insert(
                0,
                {
                    "id": uuid.uuid4().hex[:10],
                    "name": name,
                    "game": str(raw.get("game") or "CS2 / VALORANT").strip()[:28] or "CS2 / VALORANT",
                    "tag": str(raw.get("tag") or "Импорт").strip()[:20] or "Импорт",
                    "notes": str(raw.get("notes") or "").strip()[:160],
                    "settings": st,
                    "created_at": str(raw.get("created_at") or datetime.now(timezone.utc).isoformat()),
                },
            )
            existing_sigs.add(sig)
            added += 1
        if added:
            self._save()
        return added

    def list_presets(self) -> list[dict[str, Any]]:
        return list(self._active()["presets"])

    def add_preset(
        self,
        *,
        name: str,
        game_id: str,
        game_name: str,
        sensitivity: float,
        dpi: int,
        fov: float,
        cm_per_360: float,
        mouse: str = "",
        mousepad: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        if len(self._active()["presets"]) >= MAX_PRESETS:
            raise ValueError(f"Достигнут лимит сохранённых профилей ({MAX_PRESETS}).")
        preset = {
            "id": uuid.uuid4().hex[:10],
            "name": name.strip() or f"{game_name} ({dpi} DPI)",
            "game_id": game_id,
            "game_name": game_name,
            "sensitivity": round(float(sensitivity), 4),
            "dpi": int(dpi),
            "fov": round(float(fov), 1),
            "cm_per_360": round(float(cm_per_360), 2),
            "mouse": mouse.strip(),
            "mousepad": mousepad.strip(),
            "notes": notes.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._active()["presets"].insert(0, preset)
        self._save()
        return preset

    def import_presets(self, items: list[dict[str, Any]], *, max_total: int | None = None) -> int:
        added = 0
        limit = min(MAX_PRESETS, max_total) if max_total is not None else MAX_PRESETS
        presets = self._active()["presets"]
        existing_sigs = {
            (p.get("name"), p.get("game_id"), p.get("sensitivity"), p.get("dpi"))
            for p in presets
        }
        for item in items:
            if len(presets) >= limit:
                break
            if not isinstance(item, dict) or not item.get("game_id"):
                continue
            sig = (item.get("name"), item.get("game_id"), item.get("sensitivity"), item.get("dpi"))
            if sig in existing_sigs:
                continue
            preset = {
                "id": uuid.uuid4().hex[:10],
                "name": str(item.get("name", "Импортированный пресет")).strip(),
                "game_id": str(item["game_id"]),
                "game_name": str(item.get("game_name", item["game_id"])),
                "sensitivity": round(float(item.get("sensitivity", 1.0)), 4),
                "dpi": int(item.get("dpi", 800)),
                "fov": round(float(item.get("fov", 90.0)), 1),
                "cm_per_360": round(float(item.get("cm_per_360", 0.0)), 2),
                "mouse": str(item.get("mouse", "")).strip(),
                "mousepad": str(item.get("mousepad", "")).strip(),
                "notes": str(item.get("notes", "")).strip(),
                "created_at": str(item.get("created_at") or datetime.now(timezone.utc).isoformat()),
            }
            presets.insert(0, preset)
            existing_sigs.add(sig)
            added += 1
        if added:
            self._save()
        return added

    def delete_preset(self, preset_id: str) -> bool:
        acc = self._active()
        before = len(acc["presets"])
        acc["presets"] = [p for p in acc["presets"] if p.get("id") != preset_id]
        changed = len(acc["presets"]) != before
        if changed:
            self._save()
        return changed

    def list_history(self) -> list[dict[str, Any]]:
        return list(self._active()["history"])

    def push_history(self, entry: dict[str, Any], *, preferences_updates: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            acc = self._active()
            if preferences_updates:
                acc["preferences"].update(preferences_updates)
            signature = (
                entry.get("source_game_id"),
                entry.get("target_game_id"),
                entry.get("source_sensitivity"),
                entry.get("source_dpi"),
                entry.get("target_dpi"),
            )
            history = [
                item
                for item in acc["history"]
                if (
                    item.get("source_game_id"),
                    item.get("target_game_id"),
                    item.get("source_sensitivity"),
                    item.get("source_dpi"),
                    item.get("target_dpi"),
                )
                != signature
            ]
            stamped = {
                **entry,
                "id": uuid.uuid4().hex[:10],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            history.insert(0, stamped)
            acc["history"] = history[:MAX_HISTORY_ITEMS]
            self._save()
            return self.list_history()

    def clear_history(self) -> None:
        self._active()["history"] = []
        self._save()

    def get_game_watcher_config(self) -> dict[str, Any]:
        acc = self._active()
        return sanitize_watcher_config(acc.get("game_watcher"))

    def update_game_watcher_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        acc = self._active()
        current = sanitize_watcher_config(acc.get("game_watcher"))
        merged = dict(current)
        if "enabled" in updates:
            merged["enabled"] = bool(updates["enabled"])
        if "poll_interval_sec" in updates:
            merged["poll_interval_sec"] = updates["poll_interval_sec"]
        if "auto_stop_overlay_on_exit" in updates:
            merged["auto_stop_overlay_on_exit"] = bool(updates["auto_stop_overlay_on_exit"])
        if "rules" in updates and isinstance(updates["rules"], dict):
            merged["rules"] = updates["rules"]
        clean = sanitize_watcher_config(merged)
        acc["game_watcher"] = clean
        self._save()
        return clean

    def get_fps_overlay_config(self) -> dict[str, Any]:
        acc = self._active()
        return sanitize_fps_overlay_config(acc.get("fps_overlay"))

    def update_fps_overlay_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            acc = self._active()
            current = sanitize_fps_overlay_config(acc.get("fps_overlay"))
            merged = dict(current)
            if isinstance(updates, dict):
                merged.update(updates)
            clean = sanitize_fps_overlay_config(merged)
            acc["fps_overlay"] = clean
            self._save()
            return clean
