"""GameEdit PRO Licensing Engine backed by asymmetric RFC 8032 Ed25519 signatures.

Security model:
- Only the 32-byte Ed25519 PUBLIC key is bundled in GameEdit.exe.
- License keys (`GEPRO-<payload_b64>.<sig_b64>`) can ONLY be minted using the owner's
  private seed in `owner_tools/ed25519_private.key` (never shipped with the app).
- Active keys are stored encrypted with Windows DPAPI in %APPDATA%/GameEdit/license.dat
  and cryptographically re-verified on every entitlement check.
"""

from __future__ import annotations

import base64
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core import ed25519
from app.core.google_auth import _protect_bytes, _unprotect_bytes
from app.core.security import atomic_write_text

# Embedded 32-byte Ed25519 PUBLIC key (safe to embed; cannot sign/forge keys!)
PRO_PUBLIC_KEY_HEX = "b001f0db0e22d17700ceadc992b713f2b87b8a0a9fa1a8a8af91bc722aaddf83"

# Owner checkout / storefront link (Telegram Sales Bot)
PRO_PAYMENT_URL = "https://t.me/GameEdit_Bot"

LICENSE_PREFIX = "GEPRO-"

FREE_MAX_PRESETS = 3
FREE_MAX_SAVED_CROSSHAIRS = 3

PRO_PLANS: tuple[dict[str, Any], ...] = (
    {
        "id": "pro_monthly",
        "name": "PRO Месяц",
        "price": "299 ₽",
        "period": "/ мес",
        "badge": "",
        "description": "Полный доступ ко всем инструментам PRO на 30 дней.",
    },
    {
        "id": "pro_yearly",
        "name": "PRO Год",
        "price": "1 990 ₽",
        "period": "/ год",
        "badge": "Выгода 45%",
        "popular": True,
        "description": "Выгодный годовой доступ + все новые игры и пресеты.",
    },
    {
        "id": "pro_lifetime",
        "name": "PRO Навсегда",
        "price": "3 990 ₽",
        "period": "навсегда",
        "badge": "Разовый платёж",
        "description": "Пожизненная лицензия без продлений и подписок.",
    },
)

PLAN_LABELS: dict[str, str] = {p["id"]: p["name"] for p in PRO_PLANS}

PRO_FEATURES: dict[str, dict[str, str]] = {
    "game_optimizer": {
        "title": "Авто-оптимизация 14 игр в 1 клик",
        "description": "4 тира настроек (Слабый / Средний / Мощный ПК / Киберспорт) с бэкапом и откатом конфигов.",
    },
    "pro_crosshairs_catalog": {
        "title": "Каталог 18 про-прицелов",
        "description": "Готовые прицелы donk, ZywOo, s1mple, TenZ, Demon1 и тактические оверлеи в 1 клик.",
    },
    "windows_tweaks": {
        "title": "Игровые твики Windows",
        "description": "Отключение акселерации и Game DVR, план питания, HAGS, очистка TEMP/DNS и точка восстановления.",
    },
    "unlimited_storage": {
        "title": "Безлимит профилей и прицелов",
        "description": "До 200 профилей сенсы и 200 сохранённых прицелов на каждый аккаунт (в Free — до 3).",
    },
    "game_watcher": {
        "title": "Game Watcher (авто-профили при запуске игр)",
        "description": "Автоматическое переключение прицела и включение оверлея прицела при запуске и выходе из 17 поддерживаемых игр.",
    },
}


class LicenseError(ValueError):
    """Raised when a license key is malformed, invalid, expired, or mismatched."""


class ProRequiredError(PermissionError):
    """Raised when a Free user calls a PRO-only capability."""

    def __init__(self, feature_id: str, message: str | None = None) -> None:
        meta = PRO_FEATURES.get(feature_id, {"title": "PRO-функция"})
        self.feature_id = feature_id
        super().__init__(
            message or f"Функция «{meta['title']}» доступна в GameEdit PRO. Активируйте лицензионный ключ."
        )


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue_license_key(
    private_seed: bytes,
    *,
    plan: str = "pro_lifetime",
    days: int | None = None,
    email: str = "",
    license_id: str | None = None,
    issued_at: int | None = None,
) -> str:
    """Mint a cryptographically signed Ed25519 GameEdit PRO license key (owner-side only)."""
    if plan not in PLAN_LABELS:
        raise LicenseError(f"Неизвестный тариф: {plan}")
    now = int(issued_at if issued_at is not None else time.time())
    exp: int | None = None
    if plan != "pro_lifetime":
        effective_days = days if days is not None else (30 if plan == "pro_monthly" else 365)
        if effective_days <= 0:
            raise LicenseError("Срок действия в днях должен быть > 0.")
        exp = now + int(effective_days) * 86400
    elif days is not None and days > 0:
        exp = now + int(days) * 86400

    payload = {
        "v": 1,
        "id": (license_id or f"LIC-{secrets.token_hex(4).upper()}"),
        "plan": plan,
        "email": email.strip().lower(),
        "iat": now,
        "exp": exp,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = ed25519.sign(private_seed, payload_bytes)
    return f"{LICENSE_PREFIX}{_b64url_encode(payload_bytes)}.{_b64url_encode(sig)}"


def verify_license_key(
    raw_key: str,
    *,
    public_key: bytes,
    active_email: str = "",
    now: int | None = None,
) -> dict[str, Any]:
    """Verify an Ed25519-signed license key and return its decoded claims."""
    cleaned = "".join(str(raw_key or "").split())
    if not cleaned.startswith(LICENSE_PREFIX):
        raise LicenseError("Неверный формат ключа. Ключ GameEdit PRO начинается с GEPRO-.")

    body = cleaned.removeprefix(LICENSE_PREFIX)
    if "." not in body:
        raise LicenseError("Ключ лицензии повреждён или неполный.")

    payload_b64, sig_b64 = body.split(".", 1)
    try:
        payload_bytes = _b64url_decode(payload_b64)
        signature = _b64url_decode(sig_b64)
    except Exception as exc:
        raise LicenseError("Некорректная кодировка ключа лицензии.") from exc

    if not ed25519.verify(public_key, payload_bytes, signature):
        raise LicenseError("Подпись ключа недействительна. Проверьте правильность ввода ключа.")

    try:
        claims = json.loads(payload_bytes.decode("utf-8"))
    except Exception as exc:
        raise LicenseError("Повреждённые данные внутри лицензионного ключа.") from exc

    if not isinstance(claims, dict) or claims.get("v") != 1:
        raise LicenseError("Неподдерживаемая версия лицензионного ключа.")

    plan = str(claims.get("plan") or "")
    if plan not in PLAN_LABELS:
        raise LicenseError("Неизвестный тариф в лицензионном ключе.")

    current_ts = int(now if now is not None else time.time())
    exp = claims.get("exp")
    if exp is not None:
        exp_ts = int(exp)
        if current_ts > exp_ts:
            exp_date = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%d.%m.%Y")
            raise LicenseError(f"Срок действия лицензии истёк {exp_date}.")
    else:
        exp_ts = None

    bound_email = str(claims.get("email") or "").strip().lower()
    if bound_email:
        user_email = active_email.strip().lower()
        if not user_email:
            raise LicenseError(
                f"Этот ключ привязан к Google-аккаунту {bound_email}. Сначала войдите в него через Google."
            )
        if user_email != bound_email:
            raise LicenseError(
                f"Этот ключ привязан к другому Google-аккаунту ({bound_email})."
            )

    days_left: int | None = None
    expires_at_iso: str | None = None
    if exp_ts is not None:
        days_left = max(0, int((exp_ts - current_ts + 86399) // 86400))
        expires_at_iso = datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat()

    return {
        "license_id": str(claims.get("id") or "LIC-PRO"),
        "plan": plan,
        "plan_label": PLAN_LABELS[plan],
        "bound_email": bound_email,
        "issued_at": int(claims.get("iat") or 0),
        "expires_at": expires_at_iso,
        "days_left": days_left,
        "is_lifetime": exp_ts is None,
    }


class LicenseManager:
    """Manages DPAPI-encrypted PRO license storage and cryptographic entitlement checks."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        public_key_hex: str = PRO_PUBLIC_KEY_HEX,
        payment_url: str = PRO_PAYMENT_URL,
        open_browser: Any = None,
    ) -> None:
        self._dir = data_dir or CONFIG.user_data_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._file = self._dir / "license.dat"
        self._public_key = bytes.fromhex(public_key_hex)
        self._payment_url = payment_url
        self._open_browser = open_browser or webbrowser.open
        self._lock = threading.RLock()
        self._status_cache: tuple[int, str, float, dict[str, Any]] | None = None

    def _license_mtime_ns(self) -> int:
        try:
            return self._file.stat().st_mtime_ns
        except OSError:
            return -1

    def _read_stored_key(self) -> str:
        with self._lock:
            if not self._file.exists():
                return ""
            try:
                blob = self._file.read_text(encoding="utf-8").strip()
                if not blob:
                    return ""
                return _unprotect_bytes(blob).decode("utf-8").strip()
            except Exception:
                return ""

    def _write_stored_key(self, raw_key: str) -> None:
        with self._lock:
            protected = _protect_bytes(raw_key.encode("utf-8"))
            atomic_write_text(self._file, protected, restrict_acl=True)

    @staticmethod
    def _mask_key(raw_key: str) -> str:
        if len(raw_key) <= 18:
            return raw_key
        return f"{raw_key[:12]}…{raw_key[-6:]}"

    def _base_payload(self) -> dict[str, Any]:
        return {
            "is_pro": False,
            "plan": "free",
            "plan_label": "Free",
            "license_id": "",
            "bound_email": "",
            "expires_at": None,
            "days_left": None,
            "is_lifetime": False,
            "key_preview": "",
            "error": "",
            "limits": {
                "free_max_presets": FREE_MAX_PRESETS,
                "free_max_crosshairs": FREE_MAX_SAVED_CROSSHAIRS,
            },
            "plans": list(PRO_PLANS),
            "features": PRO_FEATURES,
            "payment_url": self._payment_url,
        }

    def get_status(self, *, active_email: str = "", now: int | None = None) -> dict[str, Any]:
        email_key = str(active_email or "").strip().lower()
        if now is None:
            mtime = self._license_mtime_ns()
            mono = time.monotonic()
            with self._lock:
                if self._status_cache is not None:
                    c_mtime, c_email, c_ts, c_val = self._status_cache
                    if c_mtime == mtime and c_email == email_key and (mono - c_ts) < 60.0:
                        return {**c_val, "plans": list(c_val["plans"]), "limits": dict(c_val["limits"])}

        status = self._base_payload()
        stored_key = self._read_stored_key()
        if not stored_key:
            if now is None:
                with self._lock:
                    self._status_cache = (self._license_mtime_ns(), email_key, time.monotonic(), dict(status))
            return status

        try:
            claims = verify_license_key(
                stored_key,
                public_key=self._public_key,
                active_email=active_email,
                now=now,
            )
            status.update(
                {
                    "is_pro": True,
                    "plan": claims["plan"],
                    "plan_label": claims["plan_label"],
                    "license_id": claims["license_id"],
                    "bound_email": claims["bound_email"],
                    "expires_at": claims["expires_at"],
                    "days_left": claims["days_left"],
                    "is_lifetime": claims["is_lifetime"],
                    "key_preview": self._mask_key(stored_key),
                }
            )
        except LicenseError as exc:
            status["error"] = str(exc)
        if now is None:
            with self._lock:
                self._status_cache = (self._license_mtime_ns(), email_key, time.monotonic(), dict(status))
        return status

    def is_pro(self, *, active_email: str = "") -> bool:
        return bool(self.get_status(active_email=active_email)["is_pro"])

    def require_pro(self, feature_id: str, *, active_email: str = "") -> None:
        if not self.is_pro(active_email=active_email):
            raise ProRequiredError(feature_id)

    def activate(self, raw_key: str, *, active_email: str = "") -> dict[str, Any]:
        cleaned = "".join(str(raw_key or "").split())
        verify_license_key(cleaned, public_key=self._public_key, active_email=active_email)
        self._write_stored_key(cleaned)
        with self._lock:
            self._status_cache = None
        return self.get_status(active_email=active_email)

    def deactivate(self, *, active_email: str = "") -> dict[str, Any]:
        with self._lock:
            self._status_cache = None
            try:
                self._file.unlink(missing_ok=True)
            except OSError:
                pass
        return self.get_status(active_email=active_email)

    def open_payment_page(self) -> bool:
        parsed = urllib.parse.urlparse(self._payment_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise LicenseError("Некорректная ссылка на страницу оплаты.")
        return bool(self._open_browser(self._payment_url))
