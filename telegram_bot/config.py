"""Configuration loader and voluntary donation tiers for the GameEdit Telegram Bot.

GameEdit is 100% free — the bot handles voluntary author support (donations),
in-bot support tickets, ad placement inquiries, and release downloads.

Supported donation methods:
- Telegram Stars (`ENABLE_STARS=1`) — instant in-Telegram support.
- DonationAlerts (`DONATIONALERTS_URL`) — external donation link (optional, ready when connected).
- Tribute (`TRIBUTE_API_KEY` + `TRIBUTE_URL_*`) — SBP / RU-card inside Telegram.
- Lava.top (`LAVA_WEBHOOK_SECRET` + `LAVA_URL_*`) — SBP / RU-card web checkout.
- Manual SBP / Card transfer (`SBP_DETAILS=...`) — supporter sends receipt, owner confirms in Telegram.
- YooKassa Telegram Payments (`YOOKASSA_PROVIDER_TOKEN=...`, optional).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from telegram_bot.crypto import EXPECTED_PUBLIC_KEY_HEX, public_key_from_seed

BOT_DIR = Path(__file__).resolve().parent
REPO_ROOT = BOT_DIR.parent


@dataclass(frozen=True)
class PlanSpec:
    id: str
    short_alias: str
    name: str
    button_emoji: str
    price_rub: int
    price_stars: int
    days: int | None
    period_label: str
    description: str

    @property
    def amount_kopeks(self) -> int:
        return self.price_rub * 100

    @property
    def formatted_rub(self) -> str:
        return f"{self.price_rub:,}".replace(",", " ") + " ₽"

    @property
    def formatted_stars(self) -> str:
        return f"{self.price_stars} ⭐"


@dataclass(frozen=True)
class BotConfig:
    bot_token: str
    private_seed: bytes
    admin_ids: frozenset[int]
    support_contact: str
    db_path: Path
    plans: tuple[PlanSpec, ...]
    enable_stars: bool = True
    sbp_details: str = ""
    yookassa_provider_token: str = ""
    send_receipt: bool = False
    vat_code: int = 1
    tax_system_code: int = 2
    poll_timeout: int = 25
    ads_contact: str = ""
    download_url: str = "https://github.com/warfsharf-bot/GameEdit/releases/latest"
    donation_alerts_url: str = ""
    webhook_public_url: str = ""
    webhook_host: str = "0.0.0.0"
    webhook_port: int = 0
    tribute_api_key: str = ""
    tribute_urls: dict[str, str] = field(default_factory=dict)
    tribute_product_map: dict[str, str] = field(default_factory=dict)
    lava_api_key: str = ""
    lava_webhook_secret: str = ""
    lava_urls: dict[str, str] = field(default_factory=dict)
    lava_offer_map: dict[str, str] = field(default_factory=dict)

    @property
    def has_sbp(self) -> bool:
        return bool(self.sbp_details.strip())

    @property
    def has_yookassa(self) -> bool:
        return bool(self.yookassa_provider_token.strip())

    @property
    def has_tribute(self) -> bool:
        return any(bool(v.strip()) for v in self.tribute_urls.values())

    @property
    def has_lava(self) -> bool:
        return any(bool(v.strip()) for v in self.lava_urls.values())

    @property
    def has_webhooks(self) -> bool:
        return int(self.webhook_port) > 0

    def get_tribute_url(self, plan_id: str) -> str:
        return str(self.tribute_urls.get(plan_id, "") or "").strip()

    def get_lava_url(self, plan_id: str) -> str:
        return str(self.lava_urls.get(plan_id, "") or "").strip()

    def resolve_plan_by_external(
        self,
        external_id: str | None,
        *,
        mapping: dict[str, str],
        amount_rub: float | None = None,
    ) -> PlanSpec | None:
        ext = str(external_id or "").strip()
        if ext and ext in mapping:
            found = self.get_plan(mapping[ext])
            if found is not None:
                return found
        if ext:
            found = self.get_plan(ext)
            if found is not None:
                return found
        if amount_rub is not None and amount_rub > 0:
            rounded = int(round(float(amount_rub)))
            matches = [p for p in self.plans if p.price_rub == rounded]
            if len(matches) == 1:
                return matches[0]
        return None

    def get_plan(self, plan_key: str) -> PlanSpec | None:
        key = str(plan_key or "").strip().lower()
        alias_map = {
            "coffee": "pro_monthly",
            "small": "pro_monthly",
            "monthly": "pro_monthly",
            "boost": "pro_yearly",
            "medium": "pro_yearly",
            "yearly": "pro_yearly",
            "legend": "pro_lifetime",
            "large": "pro_lifetime",
            "lifetime": "pro_lifetime",
        }
        canonical = alias_map.get(key, key)
        for plan in self.plans:
            if key in {plan.id, plan.short_alias} or canonical == plan.id:
                return plan
        return None


def parse_dotenv(path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file without third-party dependencies."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _env(key: str, dotenv: dict[str, str], default: str = "") -> str:
    val = os.environ.get(key)
    if val is not None and val.strip() != "":
        return val.strip()
    return dotenv.get(key, default).strip()


def _parse_int(value: str, *, name: str, minimum: int = 1) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"Параметр {name} должен быть целым числом, получено: {value!r}") from exc
    if parsed < minimum:
        raise ValueError(f"Параметр {name} должен быть >= {minimum}, получено: {parsed}")
    return parsed


def _parse_admin_ids(raw: str) -> frozenset[int]:
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        token = part.strip()
        if not token:
            continue
        try:
            ids.add(int(token))
        except ValueError as exc:
            raise ValueError(f"Некорректный ADMIN_TELEGRAM_IDS элемент: {token!r}") from exc
    return frozenset(ids)


def _load_private_seed(dotenv: dict[str, str], *, verify_public_key: bool) -> bytes:
    hex_seed = _env("ED25519_PRIVATE_KEY_HEX", dotenv)
    if not hex_seed:
        key_file_raw = _env("ED25519_PRIVATE_KEY_FILE", dotenv)
        if key_file_raw:
            key_path = Path(key_file_raw)
            if not key_path.is_absolute():
                key_path = (BOT_DIR / key_path).resolve()
        else:
            key_path = REPO_ROOT / "owner_tools" / "ed25519_private.key"
        if not key_path.is_file():
            return b""
        hex_seed = key_path.read_text(encoding="utf-8").strip()

    try:
        seed = bytes.fromhex(hex_seed)
    except ValueError as exc:
        raise ValueError("ED25519 приватный ключ должен быть валидной hex-строкой (64 символа).") from exc

    if len(seed) != 32:
        raise ValueError(f"ED25519 приватный ключ должен быть 32 байта (64 hex-символа), получено {len(seed)} байт.")

    if verify_public_key:
        derived_pub = public_key_from_seed(seed).hex()
        if derived_pub != EXPECTED_PUBLIC_KEY_HEX:
            raise ValueError(
                "Приватный ключ Ed25519 НЕ совпадает с публичным ключом, вшитым в GameEdit.exe! "
                "Проверьте ключ в .env или owner_tools/ed25519_private.key."
            )
    return seed


def build_default_plans(
    *,
    monthly_rub: int = 99,
    yearly_rub: int = 299,
    lifetime_rub: int = 599,
    monthly_stars: int = 50,
    yearly_stars: int = 150,
    lifetime_stars: int = 300,
) -> tuple[PlanSpec, ...]:
    return (
        PlanSpec(
            id="pro_monthly",
            short_alias="coffee",
            name=f"{monthly_rub} ₽",
            button_emoji="❤️",
            price_rub=monthly_rub,
            price_stars=monthly_stars,
            days=None,
            period_label="разово",
            description="Добровольная поддержка автора GameEdit.",
        ),
        PlanSpec(
            id="pro_yearly",
            short_alias="boost",
            name=f"{yearly_rub} ₽",
            button_emoji="❤️",
            price_rub=yearly_rub,
            price_stars=yearly_stars,
            days=None,
            period_label="разово",
            description="Добровольная поддержка автора GameEdit.",
        ),
        PlanSpec(
            id="pro_lifetime",
            short_alias="legend",
            name=f"{lifetime_rub} ₽",
            button_emoji="❤️",
            price_rub=lifetime_rub,
            price_stars=lifetime_stars,
            days=None,
            period_label="разово",
            description="Добровольная поддержка автора GameEdit.",
        ),
    )


def load_config(env_file: Path | None = None) -> BotConfig:
    dotenv = parse_dotenv(env_file or (BOT_DIR / ".env"))

    bot_token = _env("BOT_TOKEN", dotenv)
    if not bot_token or ":" not in bot_token:
        raise ValueError("Не указан BOT_TOKEN в telegram_bot/.env (получите токен у @BotFather).")

    enable_stars = _env("ENABLE_STARS", dotenv, "1").lower() not in {"0", "false", "no", "off"}
    sbp_details = _env("SBP_DETAILS", dotenv, "")
    provider_token = _env("YOOKASSA_PROVIDER_TOKEN", dotenv, "")

    webhook_host = _env("WEBHOOK_HOST", dotenv, "127.0.0.1") or "127.0.0.1"
    webhook_port_raw = _env("WEBHOOK_PORT", dotenv, "0")
    webhook_port = _parse_int(webhook_port_raw, name="WEBHOOK_PORT", minimum=0) if webhook_port_raw else 0

    tribute_api_key = _env("TRIBUTE_API_KEY", dotenv, "")
    tribute_urls = {
        k: v
        for k, v in {
            "pro_monthly": _env("TRIBUTE_URL_MONTHLY", dotenv, ""),
            "pro_yearly": _env("TRIBUTE_URL_YEARLY", dotenv, ""),
            "pro_lifetime": _env("TRIBUTE_URL_LIFETIME", dotenv, ""),
        }.items()
        if v
    }
    tribute_product_map = {
        ext: pid
        for pid, ext in (
            ("pro_monthly", _env("TRIBUTE_PRODUCT_MONTHLY", dotenv, "")),
            ("pro_yearly", _env("TRIBUTE_PRODUCT_YEARLY", dotenv, "")),
            ("pro_lifetime", _env("TRIBUTE_PRODUCT_LIFETIME", dotenv, "")),
        )
        if ext
    }

    lava_api_key = _env("LAVA_API_KEY", dotenv, "")
    lava_webhook_secret = _env("LAVA_WEBHOOK_SECRET", dotenv, "")
    lava_urls = {
        k: v
        for k, v in {
            "pro_monthly": _env("LAVA_URL_MONTHLY", dotenv, ""),
            "pro_yearly": _env("LAVA_URL_YEARLY", dotenv, ""),
            "pro_lifetime": _env("LAVA_URL_LIFETIME", dotenv, ""),
        }.items()
        if v
    }
    lava_offer_map = {
        ext: pid
        for pid, ext in (
            ("pro_monthly", _env("LAVA_OFFER_MONTHLY", dotenv, "")),
            ("pro_yearly", _env("LAVA_OFFER_YEARLY", dotenv, "")),
            ("pro_lifetime", _env("LAVA_OFFER_LIFETIME", dotenv, "")),
        )
        if ext
    }

    donation_alerts_url = _env("DONATIONALERTS_URL", dotenv, "")
    if (
        not enable_stars
        and not sbp_details
        and not provider_token
        and not tribute_urls
        and not lava_urls
        and not donation_alerts_url
    ):
        raise ValueError(
            "Не включён ни один способ поддержки! Включите ENABLE_STARS=1, укажите DONATIONALERTS_URL, "
            "настройте Tribute / Lava.top, SBP_DETAILS или YOOKASSA_PROVIDER_TOKEN в telegram_bot/.env."
        )

    admin_ids = _parse_admin_ids(_env("ADMIN_TELEGRAM_IDS", dotenv))
    if sbp_details and not admin_ids:
        raise ValueError(
            "Для переводов по СБП (SBP_DETAILS) нужно указать ADMIN_TELEGRAM_IDS "
            "(ваш Telegram ID из @userinfobot), чтобы вам приходили уведомления о переводах."
        )

    verify_pub = _env("VERIFY_PUBLIC_KEY", dotenv, "1").lower() not in {"0", "false", "no"}
    seed = _load_private_seed(dotenv, verify_public_key=verify_pub)

    monthly_rub = _parse_int(
        _env("PRICE_COFFEE_RUB", dotenv) or _env("PRICE_MONTHLY_RUB", dotenv, "99"),
        name="PRICE_COFFEE_RUB",
        minimum=1,
    )
    yearly_rub = _parse_int(
        _env("PRICE_BOOST_RUB", dotenv) or _env("PRICE_YEARLY_RUB", dotenv, "299"),
        name="PRICE_BOOST_RUB",
        minimum=1,
    )
    lifetime_rub = _parse_int(
        _env("PRICE_LEGEND_RUB", dotenv) or _env("PRICE_LIFETIME_RUB", dotenv, "599"),
        name="PRICE_LEGEND_RUB",
        minimum=1,
    )

    monthly_stars = _parse_int(
        _env("PRICE_COFFEE_STARS", dotenv) or _env("PRICE_MONTHLY_STARS", dotenv, "50"),
        name="PRICE_COFFEE_STARS",
        minimum=1,
    )
    yearly_stars = _parse_int(
        _env("PRICE_BOOST_STARS", dotenv) or _env("PRICE_YEARLY_STARS", dotenv, "150"),
        name="PRICE_BOOST_STARS",
        minimum=1,
    )
    lifetime_stars = _parse_int(
        _env("PRICE_LEGEND_STARS", dotenv) or _env("PRICE_LIFETIME_STARS", dotenv, "300"),
        name="PRICE_LEGEND_STARS",
        minimum=1,
    )

    db_raw = _env("DB_PATH", dotenv)
    if db_raw:
        db_path = Path(db_raw)
        if not db_path.is_absolute():
            db_path = (BOT_DIR / db_path).resolve()
    else:
        db_path = BOT_DIR / "bot_data" / "bot.sqlite3"

    send_receipt = _env("YOOKASSA_SEND_RECEIPT", dotenv, "0").lower() in {"1", "true", "yes", "on"}
    vat_code = _parse_int(_env("YOOKASSA_VAT_CODE", dotenv, "1"), name="YOOKASSA_VAT_CODE", minimum=1)
    tax_system_code = _parse_int(
        _env("YOOKASSA_TAX_SYSTEM_CODE", dotenv, "2"),
        name="YOOKASSA_TAX_SYSTEM_CODE",
        minimum=1,
    )
    poll_timeout = _parse_int(_env("POLL_TIMEOUT", dotenv, "25"), name="POLL_TIMEOUT", minimum=5)

    support_contact = _env("SUPPORT_CONTACT", dotenv, "")
    ads_contact = _env("ADS_CONTACT", dotenv, "") or support_contact
    download_url = _env(
        "DOWNLOAD_URL",
        dotenv,
        "https://github.com/warfsharf-bot/GameEdit/releases/latest",
    )
    webhook_public_url = _env("WEBHOOK_PUBLIC_URL", dotenv, "").rstrip("/")

    return BotConfig(
        bot_token=bot_token,
        private_seed=seed,
        admin_ids=admin_ids,
        support_contact=support_contact,
        ads_contact=ads_contact,
        download_url=download_url,
        donation_alerts_url=donation_alerts_url,
        webhook_public_url=webhook_public_url,
        db_path=db_path,
        plans=build_default_plans(
            monthly_rub=monthly_rub,
            yearly_rub=yearly_rub,
            lifetime_rub=lifetime_rub,
            monthly_stars=monthly_stars,
            yearly_stars=yearly_stars,
            lifetime_stars=lifetime_stars,
        ),
        enable_stars=enable_stars,
        sbp_details=sbp_details,
        yookassa_provider_token=provider_token,
        send_receipt=send_receipt,
        vat_code=vat_code,
        tax_system_code=tax_system_code,
        poll_timeout=poll_timeout,
        webhook_host=webhook_host,
        webhook_port=webhook_port,
        tribute_api_key=tribute_api_key,
        tribute_urls=tribute_urls,
        tribute_product_map=tribute_product_map,
        lava_api_key=lava_api_key,
        lava_webhook_secret=lava_webhook_secret,
        lava_urls=lava_urls,
        lava_offer_map=lava_offer_map,
    )
