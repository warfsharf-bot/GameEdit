"""JSON-backed local storage for Google-authenticated accounts, presets, crosshairs, history, and themes."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import CONFIG, get_roaming_data_dir
from app.core.crosshair_hotkeys import default_hotkey_config, sanitize_hotkey_config
from app.core.game_watcher import default_watcher_config, sanitize_watcher_config
from app.core.security import atomic_write_text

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


def _default_preferences() -> dict[str, Any]:
    return {
        "last_source_game": "cs2",
        "last_target_game": "valorant",
        "last_sensitivity": 1.25,
        "last_source_dpi": 800,
        "last_target_dpi": 800,
        "sync_dpi": True,
        "minimize_to_tray": False,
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
    name: str = "Гость",
    tag: str = "GUEST",
    auth_provider: str = "guest",
    google_sub: str = "",
    email: str = "",
    email_verified: bool = False,
    picture: str = "",
    picture_data: str = "",
    last_login_at: str = "",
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
) -> dict[str, Any]:
    prefs = _default_preferences()
    if preferences:
        prefs.update(preferences)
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
    provider = "google" if auth_provider == "google" and google_sub.strip() else "guest"
    return {
        "id": account_id or (f"google_{google_sub.strip()}" if provider == "google" else uuid.uuid4().hex[:10]),
        "name": name.strip() or ("Google User" if provider == "google" else "Гость"),
        "tag": tag.strip()[:12].upper() or ("GOOGLE" if provider == "google" else "GUEST"),
        "auth_provider": provider,
        "google_sub": google_sub.strip() if provider == "google" else "",
        "email": email.strip() if provider == "google" else "",
        "email_verified": bool(email_verified) if provider == "google" else False,
        "picture": picture.strip() if provider == "google" else "",
        "picture_data": picture_data if provider == "google" and picture_data.startswith("data:image/") else "",
        "avatar_color": _sanitize_hex_color(avatar_color, "#38bdf8"),
        "theme": theme if theme in VALID_THEMES else "cyber_cyan",
        "custom_theme": sanitize_custom_theme(custom_theme),
        "logo": logo if logo in VALID_LOGOS else "logo_reticle",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_login_at": last_login_at or (datetime.now(timezone.utc).isoformat() if provider == "google" else ""),
        "preferences": prefs,
        "presets": list(presets or []),
        "history": list(history or []),
        "crosshair": ch,
        "saved_crosshairs": clean_saved_ch,
        "crosshair_hotkeys": sanitize_hotkey_config(crosshair_hotkeys),
        "game_watcher": sanitize_watcher_config(game_watcher),
    }


class LocalStore:
    """Multi-account JSON repository stored in %APPDATA%/GameEdit/state.json."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._explicit_dir = data_dir is not None
        self._dir = data_dir or CONFIG.user_data_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._file = self._dir / "state.json"
        self._lock = threading.RLock()
        self._state = self._load()

    def _default_state(self) -> dict[str, Any]:
        guest_acc = _make_account(account_id="guest", name="Гость", tag="GUEST", auth_provider="guest")
        return {
            "version": 3,
            "active_account_id": guest_acc["id"],
            "accounts": [guest_acc],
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

        # Migrate v1 single-user state transparently into the guest workspace
        if "accounts" not in loaded or not isinstance(loaded.get("accounts"), list) or not loaded["accounts"]:
            migrated = _make_account(
                account_id="guest",
                name="Гость",
                tag="GUEST",
                auth_provider="guest",
                preferences=loaded.get("preferences") if isinstance(loaded.get("preferences"), dict) else None,
                presets=loaded.get("presets") if isinstance(loaded.get("presets"), list) else [],
                history=loaded.get("history") if isinstance(loaded.get("history"), list) else [],
            )
            return {
                "version": 3,
                "active_account_id": migrated["id"],
                "accounts": [migrated],
            }

        sanitized_accounts: list[dict[str, Any]] = []
        for raw in loaded["accounts"]:
            if not isinstance(raw, dict):
                continue
            raw_id = str(raw.get("id") or uuid.uuid4().hex[:10])
            raw_provider = str(raw.get("auth_provider") or "guest")
            raw_sub = str(raw.get("google_sub") or "")
            is_google = raw_provider == "google" and bool(raw_sub)
            acc = _make_account(
                account_id=raw_id,
                name=str(raw.get("name") or ("Google User" if is_google else "Гость")),
                tag=str(raw.get("tag") or ("GOOGLE" if is_google else "GUEST")),
                auth_provider="google" if is_google else "guest",
                google_sub=raw_sub,
                email=str(raw.get("email") or ""),
                email_verified=bool(raw.get("email_verified", False)),
                picture=str(raw.get("picture") or ""),
                picture_data=str(raw.get("picture_data") or ""),
                last_login_at=str(raw.get("last_login_at") or ""),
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
            "version": 3,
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
        is_google = acc.get("auth_provider") == "google" and bool(acc.get("google_sub"))
        return {
            "id": acc["id"],
            "name": acc["name"],
            "tag": acc["tag"],
            "email": acc.get("email", ""),
            "email_verified": bool(acc.get("email_verified", False)),
            "google_sub": acc.get("google_sub", ""),
            "picture": acc.get("picture", ""),
            "picture_data": acc.get("picture_data", ""),
            "auth_provider": "google" if is_google else "guest",
            "is_google": is_google,
            "is_guest": not is_google,
            "avatar_color": acc["avatar_color"],
            "theme": acc["theme"],
            "custom_theme": sanitize_custom_theme(acc.get("custom_theme")),
            "logo": acc["logo"],
            "created_at": acc["created_at"],
            "last_login_at": acc.get("last_login_at", ""),
            "presets_count": len(acc.get("presets", [])),
            "crosshairs_count": len(acc.get("saved_crosshairs", [])),
            "history_count": len(acc.get("history", [])),
            "is_active": acc["id"] == self._state.get("active_account_id"),
        }

    # --- Accounts & appearance ---

    def list_accounts(self) -> list[dict[str, Any]]:
        """Return authenticated Google accounts (real users only)."""
        return [
            self._summarize_account(acc)
            for acc in self._state["accounts"]
            if acc.get("auth_provider") == "google" and acc.get("google_sub")
        ]

    def get_active_account(self) -> dict[str, Any]:
        return self._summarize_account(self._active())

    def upsert_google_account(
        self,
        profile: dict[str, Any],
        *,
        migrate_guest: bool = True,
    ) -> dict[str, Any]:
        """Sign in or register a real Google account identified by OpenID `sub`."""
        google_sub = str(profile.get("google_sub") or "").strip()
        email = str(profile.get("email") or "").strip()
        if not google_sub or not email:
            raise ValueError("Отсутствуют обязательные данные профиля Google (sub/email).")

        now = datetime.now(timezone.utc).isoformat()
        existing = next(
            (a for a in self._state["accounts"] if a.get("google_sub") == google_sub),
            None,
        )
        if existing is not None:
            existing["name"] = str(profile.get("name") or existing["name"]).strip()[:48] or existing["name"]
            existing["email"] = email
            existing["email_verified"] = bool(profile.get("email_verified", existing.get("email_verified", False)))
            if profile.get("picture"):
                existing["picture"] = str(profile["picture"])
            if profile.get("picture_data"):
                existing["picture_data"] = str(profile["picture_data"])
            existing["last_login_at"] = now
            self._state["active_account_id"] = existing["id"]
            self._save()
            return self._summarize_account(existing)

        # First-time registration for this Google account
        current = self._active()
        has_any_google = any(a.get("auth_provider") == "google" for a in self._state["accounts"])

        inherited_theme = current["theme"]
        inherited_custom_theme = sanitize_custom_theme(current.get("custom_theme"))
        inherited_prefs = None
        inherited_presets: list[dict[str, Any]] = []
        inherited_history: list[dict[str, Any]] = []
        inherited_crosshair = None
        inherited_saved_ch: list[dict[str, Any]] = []
        inherited_hotkeys = None
        inherited_watcher = None

        # Seamlessly carry over guest workspace data on first Google registration
        if migrate_guest and not has_any_google and current.get("auth_provider") != "google":
            inherited_prefs = dict(current.get("preferences") or {})
            inherited_presets = list(current.get("presets") or [])
            inherited_history = list(current.get("history") or [])
            inherited_crosshair = dict(current.get("crosshair") or {})
            inherited_saved_ch = list(current.get("saved_crosshairs") or [])
            inherited_hotkeys = dict(current.get("crosshair_hotkeys") or default_hotkey_config())
            inherited_watcher = sanitize_watcher_config(current.get("game_watcher"))
            # Reset guest workspace so items aren't duplicated if user later signs out
            current["presets"] = []
            current["history"] = []
            current["saved_crosshairs"] = []

        acc = _make_account(
            account_id=f"google_{google_sub}",
            name=str(profile.get("name") or email.split("@")[0])[:48],
            tag="GOOGLE",
            auth_provider="google",
            google_sub=google_sub,
            email=email,
            email_verified=bool(profile.get("email_verified", False)),
            picture=str(profile.get("picture") or ""),
            picture_data=str(profile.get("picture_data") or ""),
            last_login_at=now,
            theme=inherited_theme,
            custom_theme=inherited_custom_theme,
            logo=current["logo"],
            preferences=inherited_prefs,
            presets=inherited_presets,
            history=inherited_history,
            crosshair=inherited_crosshair,
            saved_crosshairs=inherited_saved_ch,
            crosshair_hotkeys=inherited_hotkeys,
            game_watcher=inherited_watcher,
        )
        self._state["accounts"].append(acc)
        self._state["active_account_id"] = acc["id"]
        self._save()
        return self._summarize_account(acc)

    def sign_out_google_account(self, account_id: str) -> str:
        """Sign out a Google account, returning its google_sub for token revocation."""
        target = next(
            (a for a in self._state["accounts"] if a["id"] == account_id and a.get("auth_provider") == "google"),
            None,
        )
        if target is None:
            raise KeyError("Google-аккаунт не найден.")

        google_sub = str(target.get("google_sub") or "")
        last_theme = target.get("theme", "cyber_cyan")
        last_custom_theme = sanitize_custom_theme(target.get("custom_theme"))
        self._state["accounts"] = [a for a in self._state["accounts"] if a["id"] != account_id]

        # Switch to another Google account if available, otherwise fall back to Guest mode
        remaining_google = [a for a in self._state["accounts"] if a.get("auth_provider") == "google"]
        if remaining_google:
            if self._state["active_account_id"] == account_id:
                self._state["active_account_id"] = remaining_google[0]["id"]
        else:
            guest = next((a for a in self._state["accounts"] if a.get("auth_provider") != "google"), None)
            if guest is None:
                guest = _make_account(
                    account_id="guest",
                    name="Гость",
                    tag="GUEST",
                    auth_provider="guest",
                    theme=last_theme,
                    custom_theme=last_custom_theme,
                )
                self._state["accounts"].append(guest)
            else:
                guest["theme"] = last_theme
                guest["custom_theme"] = last_custom_theme
            self._state["active_account_id"] = guest["id"]

        self._save()
        return google_sub

    def switch_account(self, account_id: str) -> dict[str, Any]:
        target = next(
            (a for a in self._state["accounts"] if a["id"] == account_id and a.get("auth_provider") == "google"),
            None,
        )
        if target is None:
            raise KeyError("Аккаунт Google не найден.")
        self._state["active_account_id"] = target["id"]
        self._save()
        return self._summarize_account(target)

    def update_account(
        self,
        *,
        account_id: str | None = None,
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
                raise KeyError("Аккаунт не найден.")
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

    # --- Per-account preferences, crosshair, presets & history ---

    def get_preferences(self) -> dict[str, Any]:
        return dict(self._active()["preferences"])

    def update_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            prefs = self._active()["preferences"]
            changed = any(prefs.get(k) != v for k, v in updates.items())
            if changed:
                prefs.update(updates)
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
