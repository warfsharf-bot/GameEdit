"""Monetization, Ad Banner Slots, Checkout URLs, Signed Remote Config, and Owner Admin service.

Security:
- Admin access is restricted to verified Google accounts in ADMIN_EMAILS, which is loaded
  from local owner settings (never hardcoded in the public build): the comma-separated
  `GAMEEDIT_ADMIN_EMAILS` environment variable and/or `%APPDATA%\\GameEdit\\admin_emails.json`.
- Ed25519 license key minting AND Remote Config signing require the owner's local private seed
  (`owner_tools/ed25519_private.key`), which is NEVER bundled in customer builds.
- Customer clients verify every fetched Remote Config against the embedded Ed25519 PUBLIC key
  (`PRO_PUBLIC_KEY_HEX`) and enforce anti-rollback revision checks + HTTPS-only URLs.
- Owner GitHub Gist publish token is encrypted locally with Windows DPAPI.
"""

from __future__ import annotations

import base64
import json
import os
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.config import CONFIG, get_roaming_data_dir
from app.core import ed25519
from app.core.google_auth import _protect_bytes, _unprotect_bytes
from app.core.licensing import PLAN_LABELS, PRO_PUBLIC_KEY_HEX, issue_license_key
from app.core.security import atomic_write_text

# Verified owner Google email(s) allowed to access the in-app Admin Panel.
# Kept out of the public repository/build on purpose: configure locally via
# the GAMEEDIT_ADMIN_EMAILS env var and/or %APPDATA%\GameEdit\admin_emails.json.
ADMIN_EMAILS_FILENAME = "admin_emails.json"


def _collect_admin_emails(values: Any) -> set[str]:
    if isinstance(values, str):
        values = values.split(",")
    if not isinstance(values, (list, tuple, set, frozenset)):
        return set()
    emails: set[str] = set()
    for value in values:
        email = str(value or "").strip().lower()
        if email:
            emails.add(email)
    return emails


def load_admin_emails() -> frozenset[str]:
    """Read owner admin emails from the local environment and user/roaming data dirs."""
    emails = _collect_admin_emails(os.environ.get("GAMEEDIT_ADMIN_EMAILS", ""))
    candidate_dirs = [CONFIG.user_data_dir]
    roaming = get_roaming_data_dir()
    if roaming != CONFIG.user_data_dir:
        candidate_dirs.append(roaming)
    for d in candidate_dirs:
        try:
            raw = (d / ADMIN_EMAILS_FILENAME).read_text(encoding="utf-8-sig")
            payload = json.loads(raw)
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, dict):
            payload = payload.get("emails", [])
        emails |= _collect_admin_emails(payload)
    return frozenset(emails)


ADMIN_EMAILS: frozenset[str] = load_admin_emails()

MAX_KEY_LOG_ITEMS = 100
MAX_REMOTE_CONFIG_BYTES = 128 * 1024  # 128 KB max remote config JSON
REMOTE_CONFIG_FILENAME = "gameedit_remote_config.json"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _validate_https_url(url: str) -> str:
    clean = str(url or "").strip()
    if not clean:
        return ""
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Разрешены только безопасные ссылки, начинающиеся с https://")
    return clean


def _sanitize_hex_color(color: str, fallback: str = "#38bdf8") -> str:
    clean = str(color or "").strip()
    if len(clean) == 7 and clean.startswith("#"):
        try:
            int(clean[1:], 16)
            return clean
        except ValueError:
            pass
    return fallback


def _canonical_payload_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def sign_remote_config(private_seed: bytes, payload: dict[str, Any]) -> dict[str, Any]:
    """Create an Ed25519-signed Remote Config envelope."""
    clean_payload = {
        "version": 1,
        "revision": int(payload.get("revision") or 1),
        "updated_at": str(payload.get("updated_at") or datetime.now(timezone.utc).isoformat()),
        "hide_ads_for_pro": bool(payload.get("hide_ads_for_pro", True)),
        "game_watcher_pro_only": bool(payload.get("game_watcher_pro_only", False)),
        "plans": list(payload.get("plans") or []),
        "ad_slots": list(payload.get("ad_slots") or []),
    }
    raw = _canonical_payload_bytes(clean_payload)
    sig = ed25519.sign(private_seed, raw)
    return {
        "app": "GameEdit",
        "format": "signed_remote_config_v1",
        "payload": clean_payload,
        "signature": _b64url_encode(sig),
    }


def verify_remote_config(envelope: dict[str, Any], *, public_key: bytes) -> dict[str, Any]:
    """Verify Ed25519 signature and sanitize all fields of a Remote Config envelope."""
    if not isinstance(envelope, dict):
        raise ValueError("Некорректный формат удалённой конфигурации.")
    payload = envelope.get("payload")
    sig_b64 = str(envelope.get("signature") or "").strip()
    if not isinstance(payload, dict) or not sig_b64:
        raise ValueError("Отсутствует цифровая подпись удалённой конфигурации.")

    try:
        sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise ValueError("Повреждённая подпись удалённой конфигурации.") from exc

    raw = _canonical_payload_bytes(payload)
    if not ed25519.verify(public_key, raw, sig):
        raise PermissionError("Подпись удалённой конфигурации недействительна — обновление отклонено.")

    # Sanitize every plan & ad slot strictly (enforce HTTPS URLs)
    clean_plans: list[dict[str, Any]] = []
    for item in payload.get("plans") or []:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "")
        if pid not in PLAN_LABELS:
            continue
        clean_plans.append(
            {
                "id": pid,
                "name": str(item.get("name") or PLAN_LABELS[pid]).strip()[:40] or PLAN_LABELS[pid],
                "price": str(item.get("price") or "299 ₽").strip()[:24],
                "period": str(item.get("period") or "").strip()[:24],
                "badge": str(item.get("badge") or "").strip()[:32],
                "popular": bool(item.get("popular", False)),
                "description": str(item.get("description") or "").strip()[:180],
                "payment_url": _validate_https_url(str(item.get("payment_url") or "")),
            }
        )

    clean_slots: list[dict[str, Any]] = []
    for item in payload.get("ad_slots") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        clean_slots.append(
            {
                "id": str(item["id"]).strip()[:32],
                "placement": str(item.get("placement") or "").strip()[:80],
                "enabled": bool(item.get("enabled", True)),
                "badge": str(item.get("badge") or "Реклама").strip()[:28],
                "title": str(item.get("title") or "").strip()[:100],
                "subtitle": str(item.get("subtitle") or "").strip()[:240],
                "cta_text": str(item.get("cta_text") or "Подробнее ↗").strip()[:32],
                "url": _validate_https_url(str(item.get("url") or "")),
                "accent": _sanitize_hex_color(str(item.get("accent") or "#38bdf8")),
            }
        )

    return {
        "version": 1,
        "revision": max(1, int(payload.get("revision") or 1)),
        "updated_at": str(payload.get("updated_at") or ""),
        "hide_ads_for_pro": bool(payload.get("hide_ads_for_pro", True)),
        "game_watcher_pro_only": bool(payload.get("game_watcher_pro_only", False)),
        "plans": clean_plans,
        "ad_slots": clean_slots,
    }


def _default_http_get_text(url: str, timeout: float = 6.0) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("URL удалённой конфигурации должен использовать HTTPS.")
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": f"GameEdit/{CONFIG.version}",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        final_parsed = urllib.parse.urlparse(resp.geturl())
        if final_parsed.scheme != "https":
            raise PermissionError("Редирект на небезопасный HTTP запрещён.")
        raw = resp.read(MAX_REMOTE_CONFIG_BYTES + 1)
        if len(raw) > MAX_REMOTE_CONFIG_BYTES:
            raise ValueError("Удалённый конфиг превышает лимит 128 КБ.")
        return raw.decode("utf-8")


def _default_github_gist_request(
    method: str,
    url: str,
    token: str,
    body: dict[str, Any],
    timeout: float = 15.0,
) -> dict[str, Any]:
    encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"GameEdit/{CONFIG.version}",
        },
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read(256 * 1024).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err_json = json.loads(exc.read(4096).decode("utf-8", errors="replace"))
            detail = err_json.get("message") or ""
        except Exception:
            pass
        raise RuntimeError(f"GitHub API вернул ошибку ({exc.code}): {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Нет связи с GitHub API: {exc.reason}") from exc


class MonetizationService:
    """Loads/persists ad banners, checkout links, signed Remote Config, and owner admin actions."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        bundled_file: Path | None = None,
        private_key_file: Path | None = None,
        public_key_hex: str = PRO_PUBLIC_KEY_HEX,
        admin_emails: frozenset[str] = ADMIN_EMAILS,
        open_browser: Callable[[str], bool] | None = None,
        http_get_text: Callable[[str], str] | None = None,
        github_request: Callable[[str, str, str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self._dir = data_dir or CONFIG.user_data_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._bundled_file = bundled_file or (CONFIG.base_dir / "app" / "data" / "monetization.json")
        self._override_file = self._dir / "monetization_override.json"
        self._remote_cache_file = self._dir / "monetization_remote_cache.json"
        self._keys_log_file = self._dir / "admin_issued_keys.json"
        self._publish_creds_file = self._dir / "admin_publish.dat"
        self._encrypted_key_file = self._dir / "owner_key.dat"
        self._public_key = bytes.fromhex(public_key_hex)
        self._admin_emails = frozenset(e.strip().lower() for e in admin_emails if e.strip())
        self._open_browser = open_browser or webbrowser.open
        self._http_get_text = http_get_text or _default_http_get_text
        self._github_request = github_request or _default_github_gist_request
        self._lock = threading.RLock()
        self._last_sync_info: dict[str, Any] = {"synced": False, "source": "bundled", "error": ""}

        # Locate owner private key (present only on owner's dev machine, never in dist/)
        if private_key_file is not None:
            self._private_key_file = private_key_file
        else:
            dev_root = Path(__file__).resolve().parent.parent.parent
            exe_root = Path(sys.executable).resolve().parent.parent.parent
            if getattr(sys, "frozen", False):
                candidates = [
                    exe_root / "owner_tools" / "ed25519_private.key",
                    self._dir / "owner_private.key",
                ]
            else:
                candidates = [
                    dev_root / "owner_tools" / "ed25519_private.key",
                    exe_root / "owner_tools" / "ed25519_private.key",
                    Path.cwd() / "owner_tools" / "ed25519_private.key",
                    self._dir / "owner_private.key",
                ]
            self._private_key_file = next((c for c in candidates if c.exists()), candidates[0])

        self._config = self._load_config()

    def is_admin_account(self, account: dict[str, Any] | None) -> bool:
        if not isinstance(account, dict):
            return False
        if not account.get("is_google") or not account.get("email_verified"):
            return False
        email = str(account.get("email") or "").strip().lower()
        return bool(email) and email in self._admin_emails

    def require_admin(self, account: dict[str, Any] | None) -> None:
        if not self.is_admin_account(account):
            raise PermissionError("Доступ к Админ-панели разрешён только владельцу приложения.")

    def _read_json_dict(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _load_config(self) -> dict[str, Any]:
        bundled = self._read_json_dict(self._bundled_file) or {
            "version": 1,
            "revision": 1,
            "remote_config_url": "",
            "hide_ads_for_pro": True,
            "plans": [],
            "ad_slots": [],
        }
        override = self._read_json_dict(self._override_file)
        active = dict(override) if (override and isinstance(override.get("plans"), list)) else dict(bundled)
        if not active.get("remote_config_url") and bundled.get("remote_config_url"):
            active["remote_config_url"] = bundled["remote_config_url"]

        # Load verified signed remote cache if its revision is >= current active revision
        cached_env = self._read_json_dict(self._remote_cache_file)
        if cached_env:
            try:
                verified = verify_remote_config(cached_env, public_key=self._public_key)
                if verified["revision"] >= int(active.get("revision") or 1):
                    active.update(verified)
                    self._last_sync_info = {
                        "synced": True,
                        "source": "remote_cache",
                        "revision": verified["revision"],
                        "updated_at": verified["updated_at"],
                        "error": "",
                    }
            except Exception:
                pass
        return active

    def _save_config(self, cfg: dict[str, Any]) -> None:
        encoded = json.dumps(cfg, ensure_ascii=False, indent=2)
        atomic_write_text(self._override_file, encoded, restrict_acl=True)
        # Keep source repo app/data/monetization.json synced on owner's dev PC for next Setup build
        if not getattr(sys, "frozen", False) and self._bundled_file.parent.exists():
            try:
                atomic_write_text(self._bundled_file, encoded)
            except OSError:
                pass
        else:
            # Also sync repo app/data/monetization.json if running dist/GameEdit/GameEdit.exe inside repo
            repo_mon = Path(sys.executable).resolve().parent.parent.parent / "app" / "data" / "monetization.json"
            if repo_mon.exists():
                try:
                    atomic_write_text(repo_mon, encoded)
                except OSError:
                    pass
        self._config = cfg

    # --- Signed Remote Config Sync (runs on all customer PCs) ---

    def sync_remote_config(self) -> dict[str, Any]:
        """Fetch and cryptographically verify signed Remote Config from configured HTTPS URL."""
        with self._lock:
            url = str(self._config.get("remote_config_url") or "").strip()
            current_rev = int(self._config.get("revision") or 1)

        if not url:
            return {"updated": False, "configured": False, "revision": current_rev}

        try:
            raw_text = self._http_get_text(url)
            envelope = json.loads(raw_text)
            verified = verify_remote_config(envelope, public_key=self._public_key)
        except Exception as exc:
            with self._lock:
                self._last_sync_info = {
                    "synced": False,
                    "source": "remote_error",
                    "revision": current_rev,
                    "error": str(exc),
                }
            return {"updated": False, "configured": True, "revision": current_rev, "error": str(exc)}

        with self._lock:
            if verified["revision"] < current_rev:
                return {
                    "updated": False,
                    "configured": True,
                    "revision": current_rev,
                    "error": "Отклонена устаревшая ревизия конфига (anti-rollback).",
                }

            atomic_write_text(
                self._remote_cache_file,
                json.dumps(envelope, ensure_ascii=False, indent=2),
                restrict_acl=True,
            )
            changed = (
                verified["revision"] > current_rev
                or verified["plans"] != self._config.get("plans")
                or verified["ad_slots"] != self._config.get("ad_slots")
                or verified["hide_ads_for_pro"] != self._config.get("hide_ads_for_pro")
                or verified.get("game_watcher_pro_only", False) != self._config.get("game_watcher_pro_only", False)
            )
            self._config = {
                **self._config,
                **verified,
            }
            self._last_sync_info = {
                "synced": True,
                "source": "remote_live",
                "revision": verified["revision"],
                "updated_at": verified["updated_at"],
                "error": "",
            }
            return {
                "updated": changed,
                "configured": True,
                "revision": verified["revision"],
                "updated_at": verified["updated_at"],
            }

    # --- Public read & click handlers ---

    def is_game_watcher_pro_only(self) -> bool:
        with self._lock:
            return bool(self._config.get("game_watcher_pro_only", False))

    def get_plans(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(p) for p in self._config.get("plans", [])]

    def get_public_ads(self, *, is_pro: bool) -> dict[str, Any]:
        with self._lock:
            hide_for_pro = bool(self._config.get("hide_ads_for_pro", True))
            slots = [dict(s) for s in self._config.get("ad_slots", [])]
            visible = [] if (is_pro and hide_for_pro) else [s for s in slots if s.get("enabled")]
            return {
                "hide_ads_for_pro": hide_for_pro,
                "slots": {s["id"]: s for s in visible},
            }

    def open_ad_url(self, slot_id: str) -> dict[str, Any]:
        with self._lock:
            slot = next((s for s in self._config.get("ad_slots", []) if s.get("id") == slot_id), None)
            if not slot or not slot.get("enabled"):
                raise KeyError("Рекламный блок не найден или отключён.")
            url = _validate_https_url(str(slot.get("url") or ""))
            if not url:
                raise ValueError("Ссылка для этого рекламного блока не настроена.")
        return {"opened": bool(self._open_browser(url)), "url": url}

    def open_plan_payment(self, plan_id: str, *, user_email: str = "") -> dict[str, Any]:
        with self._lock:
            plans = self._config.get("plans", [])
            plan = next((p for p in plans if p.get("id") == plan_id), None)
            if plan is None and plans:
                plan = plans[0]
            if not plan:
                raise ValueError("Тариф не найден.")
            base_url = _validate_https_url(str(plan.get("payment_url") or ""))
            if not base_url:
                raise ValueError("Ссылка на оплату для этого тарифа ещё не настроена.")
        parsed = urllib.parse.urlparse(base_url)
        if parsed.netloc.lower() in {"t.me", "telegram.me"} and parsed.path.strip("/") and not parsed.query:
            base_url = f"{base_url}?start={urllib.parse.quote(str(plan['id']))}"
        return {
            "opened": bool(self._open_browser(base_url)),
            "url": base_url,
            "plan_id": plan["id"],
            "plan_name": plan.get("name", plan["id"]),
        }

    # --- Owner DPAPI Publish Credentials (GitHub Gist) ---

    def _read_publish_creds(self) -> dict[str, str]:
        if not self._publish_creds_file.exists():
            return {}
        try:
            blob = self._publish_creds_file.read_text(encoding="utf-8").strip()
            if not blob:
                return {}
            data = json.loads(_unprotect_bytes(blob).decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_publish_creds(self, creds: dict[str, str]) -> None:
        raw = json.dumps(creds, ensure_ascii=False).encode("utf-8")
        atomic_write_text(self._publish_creds_file, _protect_bytes(raw), restrict_acl=True)

    # --- Owner Admin Panel methods ---

    def _write_key_log(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        trimmed = entries[:MAX_KEY_LOG_ITEMS]
        atomic_write_text(
            self._keys_log_file,
            json.dumps(trimmed, ensure_ascii=False, indent=2),
            restrict_acl=True,
        )
        return trimmed

    def _read_key_log(self) -> list[dict[str, Any]]:
        if not self._keys_log_file.exists():
            return []
        try:
            data = json.loads(self._keys_log_file.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                return []
            # Keep only unused keys (purge legacy Owner self-activation spam and used keys)
            cleaned = [
                item
                for item in data
                if isinstance(item, dict)
                and str(item.get("key") or "").strip()
                and not item.get("used")
                and str(item.get("note") or "").strip().lower() != "owner self-activation"
            ]
            if len(cleaned) != len(data):
                try:
                    self._write_key_log(cleaned)
                except OSError:
                    pass
            return cleaned
        except (OSError, json.JSONDecodeError):
            return []

    def _append_key_log(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        existing = self._read_key_log()
        merged = (entries + existing)[:MAX_KEY_LOG_ITEMS]
        return self._write_key_log(merged)

    def mark_key_used(self, key: str) -> list[dict[str, Any]]:
        clean = str(key or "").strip()
        if not clean:
            return self._read_key_log()
        with self._lock:
            existing = self._read_key_log()
            remaining = [item for item in existing if str(item.get("key") or "").strip() != clean]
            if len(remaining) != len(existing):
                return self._write_key_log(remaining)
            return existing

    def delete_issued_key(self, account: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
        self.require_admin(account)
        clean = str(key or "").strip()
        with self._lock:
            existing = self._read_key_log()
            remaining = [item for item in existing if str(item.get("key") or "").strip() != clean]
            return self._write_key_log(remaining)

    def clear_issued_keys(self, account: dict[str, Any] | None) -> list[dict[str, Any]]:
        self.require_admin(account)
        with self._lock:
            return self._write_key_log([])

    def _read_dpapi_seed(self) -> bytes | None:
        if not self._encrypted_key_file.is_file():
            return None
        try:
            blob = self._encrypted_key_file.read_text(encoding="utf-8").strip()
            if not blob:
                return None
            seed = bytes.fromhex(_unprotect_bytes(blob).decode("utf-8").strip())
            if len(seed) == 32 and ed25519.public_key_from_seed(seed) == self._public_key:
                return seed
        except Exception:
            return None
        return None

    def can_mint_keys(self) -> bool:
        return self._read_dpapi_seed() is not None or self._private_key_file.is_file()

    def _read_private_seed(self) -> bytes:
        dpapi_seed = self._read_dpapi_seed()
        if dpapi_seed is not None:
            return dpapi_seed
        if not self._private_key_file.is_file():
            raise FileNotFoundError(
                "Приватный ключ Ed25519 ещё не подключён на этом ПК. "
                "Вставьте ключ владельца в блоке «Ключ владельца (Ed25519)» в Админ-панели."
            )
        seed = bytes.fromhex(self._private_key_file.read_text(encoding="utf-8").strip())
        # Auto-migrate plaintext AppData owner_private.key into DPAPI-encrypted owner_key.dat
        if self._private_key_file == (self._dir / "owner_private.key"):
            try:
                if len(seed) == 32 and ed25519.public_key_from_seed(seed) == self._public_key:
                    atomic_write_text(
                        self._encrypted_key_file,
                        _protect_bytes(seed.hex().encode("utf-8")),
                        restrict_acl=True,
                    )
                    self._private_key_file.unlink(missing_ok=True)
            except OSError:
                pass
        return seed

    def import_owner_private_key(
        self,
        account: dict[str, Any] | None,
        *,
        hex_seed: str,
    ) -> dict[str, Any]:
        """Validate and DPAPI-encrypt the owner's 32-byte Ed25519 private key on any PC."""
        self.require_admin(account)
        cleaned = "".join(str(hex_seed or "").split()).lower()
        try:
            seed = bytes.fromhex(cleaned)
        except ValueError as exc:
            raise ValueError("Ключ должен состоять из 64 шестнадцатеричных символов (0-9, a-f).") from exc
        if len(seed) != 32:
            raise ValueError("Неверная длина ключа: требуется ровно 64 hex-символа (32 байта).")
        if ed25519.public_key_from_seed(seed) != self._public_key:
            raise PermissionError("Этот приватный ключ не совпадает с публичным ключом, вшитым в GameEdit.")
        with self._lock:
            atomic_write_text(
                self._encrypted_key_file,
                _protect_bytes(seed.hex().encode("utf-8")),
                restrict_acl=True,
            )
        return self.get_admin_dashboard(account)

    def clear_owner_private_key(self, account: dict[str, Any] | None) -> dict[str, Any]:
        """Remove DPAPI-encrypted owner key from this PC (e.g. when leaving a temporary computer)."""
        self.require_admin(account)
        with self._lock:
            try:
                self._encrypted_key_file.unlink(missing_ok=True)
            except OSError:
                pass
            legacy = self._dir / "owner_private.key"
            if legacy.is_file():
                try:
                    legacy.unlink(missing_ok=True)
                except OSError:
                    pass
        return self.get_admin_dashboard(account)

    def get_admin_dashboard(self, account: dict[str, Any] | None) -> dict[str, Any]:
        self.require_admin(account)
        with self._lock:
            pub_creds = self._read_publish_creds()
            has_dpapi_key = self._read_dpapi_seed() is not None
            return {
                "admin_email": str((account or {}).get("email") or ""),
                "can_mint_keys": has_dpapi_key or self._private_key_file.is_file(),
                "key_stored_dpapi": has_dpapi_key,
                "private_key_path": (
                    "DPAPI (зашифровано для текущего пользователя)"
                    if has_dpapi_key
                    else (str(self._private_key_file) if self._private_key_file.is_file() else "")
                ),
                "revision": int(self._config.get("revision") or 1),
                "remote_config_url": str(self._config.get("remote_config_url") or ""),
                "gist_id": str(pub_creds.get("gist_id") or ""),
                "has_github_token": bool(pub_creds.get("github_token")),
                "sync_info": dict(self._last_sync_info),
                "hide_ads_for_pro": bool(self._config.get("hide_ads_for_pro", True)),
                "game_watcher_pro_only": bool(self._config.get("game_watcher_pro_only", False)),
                "plans": [dict(p) for p in self._config.get("plans", [])],
                "ad_slots": [dict(s) for s in self._config.get("ad_slots", [])],
                "issued_keys": self._read_key_log(),
            }

    def update_admin_config(
        self,
        account: dict[str, Any] | None,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        self.require_admin(account)
        with self._lock:
            next_rev = int(self._config.get("revision") or 1) + 1
            remote_url = (
                _validate_https_url(str(payload["remote_config_url"]))
                if payload.get("remote_config_url") is not None
                else str(self._config.get("remote_config_url") or "")
            )
            cfg = {
                "version": 1,
                "revision": next_rev,
                "remote_config_url": remote_url,
                "hide_ads_for_pro": bool(payload.get("hide_ads_for_pro", self._config.get("hide_ads_for_pro", True))),
                "game_watcher_pro_only": bool(
                    payload.get("game_watcher_pro_only", self._config.get("game_watcher_pro_only", False))
                ),
                "plans": list(self._config.get("plans", [])),
                "ad_slots": list(self._config.get("ad_slots", [])),
            }

            if isinstance(payload.get("plans"), list):
                clean_plans: list[dict[str, Any]] = []
                for raw in payload["plans"]:
                    if not isinstance(raw, dict):
                        continue
                    pid = str(raw.get("id") or "")
                    if pid not in PLAN_LABELS:
                        continue
                    clean_plans.append(
                        {
                            "id": pid,
                            "name": str(raw.get("name") or PLAN_LABELS[pid]).strip()[:40] or PLAN_LABELS[pid],
                            "price": str(raw.get("price") or "299 ₽").strip()[:24],
                            "period": str(raw.get("period") or "").strip()[:24],
                            "badge": str(raw.get("badge") or "").strip()[:32],
                            "popular": bool(raw.get("popular", False)),
                            "description": str(raw.get("description") or "").strip()[:180],
                            "payment_url": _validate_https_url(str(raw.get("payment_url") or "")),
                        }
                    )
                if clean_plans:
                    cfg["plans"] = clean_plans

            if isinstance(payload.get("ad_slots"), list):
                clean_slots: list[dict[str, Any]] = []
                for raw in payload["ad_slots"]:
                    if not isinstance(raw, dict) or not raw.get("id"):
                        continue
                    clean_slots.append(
                        {
                            "id": str(raw["id"]).strip()[:32],
                            "placement": str(raw.get("placement") or "").strip()[:80],
                            "enabled": bool(raw.get("enabled", True)),
                            "badge": str(raw.get("badge") or "Реклама").strip()[:28],
                            "title": str(raw.get("title") or "").strip()[:100],
                            "subtitle": str(raw.get("subtitle") or "").strip()[:240],
                            "cta_text": str(raw.get("cta_text") or "Подробнее ↗").strip()[:32],
                            "url": _validate_https_url(str(raw.get("url") or "")),
                            "accent": _sanitize_hex_color(str(raw.get("accent") or "#38bdf8")),
                        }
                    )
                if clean_slots:
                    cfg["ad_slots"] = clean_slots

            self._save_config(cfg)
            return self.get_admin_dashboard(account)

    def export_signed_remote_config(self, account: dict[str, Any] | None) -> dict[str, Any]:
        """Generate an Ed25519-signed JSON file ready to upload to any HTTPS host."""
        self.require_admin(account)
        seed = self._read_private_seed()
        with self._lock:
            next_rev = max(int(self._config.get("revision") or 1), int(time.time()))
            self._config["revision"] = next_rev
            self._save_config(self._config)
            envelope = sign_remote_config(seed, self._config)
            content = json.dumps(envelope, ensure_ascii=False, indent=2)
            return {
                "filename": REMOTE_CONFIG_FILENAME,
                "revision": next_rev,
                "content": content,
            }

    def publish_to_github_gist(
        self,
        account: dict[str, Any] | None,
        *,
        github_token: str = "",
        gist_id: str = "",
    ) -> dict[str, Any]:
        """Sign current config with Ed25519 and publish/update a public GitHub Gist in 1 click."""
        self.require_admin(account)
        seed = self._read_private_seed()

        saved_creds = self._read_publish_creds()
        token = github_token.strip() or str(saved_creds.get("github_token") or "").strip()
        target_gist = gist_id.strip() or str(saved_creds.get("gist_id") or "").strip()
        if not token:
            raise ValueError("Введите GitHub Personal Access Token (с правом gist) для авто-публикации.")

        with self._lock:
            next_rev = max(int(self._config.get("revision") or 1) + 1, int(time.time()))
            payload_cfg = {**self._config, "revision": next_rev}
            envelope = sign_remote_config(seed, payload_cfg)
            content = json.dumps(envelope, ensure_ascii=False, indent=2)

        body = {
            "description": "GameEdit Signed Remote Config (Ed25519 verified)",
            "public": True,
            "files": {
                REMOTE_CONFIG_FILENAME: {
                    "content": content,
                }
            },
        }
        if target_gist:
            resp = self._github_request(
                "PATCH",
                f"https://api.github.com/gists/{urllib.parse.quote(target_gist)}",
                token,
                body,
            )
        else:
            resp = self._github_request(
                "POST",
                "https://api.github.com/gists",
                token,
                body,
            )

        new_gist_id = str(resp.get("id") or target_gist).strip()
        owner_login = str((resp.get("owner") or {}).get("login") or "").strip()
        file_obj = (resp.get("files") or {}).get(REMOTE_CONFIG_FILENAME) or {}
        # Build a permanent commit-independent raw URL so future Gist updates always resolve at the same URL!
        if owner_login and new_gist_id:
            stable_raw_url = f"https://gist.githubusercontent.com/{owner_login}/{new_gist_id}/raw/{REMOTE_CONFIG_FILENAME}"
        else:
            stable_raw_url = str(file_obj.get("raw_url") or "")

        self._write_publish_creds({"github_token": token, "gist_id": new_gist_id})

        with self._lock:
            self._config["revision"] = next_rev
            if stable_raw_url:
                self._config["remote_config_url"] = stable_raw_url
            self._save_config(self._config)
            atomic_write_text(self._remote_cache_file, content, restrict_acl=True)

        return {
            "published": True,
            "gist_id": new_gist_id,
            "remote_config_url": stable_raw_url,
            "revision": next_rev,
            "dashboard": self.get_admin_dashboard(account),
        }

    def mint_keys(
        self,
        account: dict[str, Any] | None,
        *,
        plan: str = "pro_lifetime",
        days: int | None = None,
        email: str = "",
        count: int = 1,
        note: str = "",
        record_in_log: bool = True,
    ) -> dict[str, Any]:
        self.require_admin(account)
        seed = self._read_private_seed()
        safe_count = max(1, min(20, int(count)))
        now_iso = datetime.now(timezone.utc).isoformat()
        created: list[dict[str, Any]] = []
        for _ in range(safe_count):
            key_str = issue_license_key(seed, plan=plan, days=days, email=email)
            created.append(
                {
                    "key": key_str,
                    "plan": plan,
                    "plan_label": PLAN_LABELS.get(plan, plan),
                    "email": email.strip().lower(),
                    "days": days,
                    "note": note.strip()[:80],
                    "created_at": now_iso,
                }
            )
        all_keys = self._append_key_log(created) if record_in_log else self._read_key_log()
        return {"created": created, "issued_keys": all_keys}
