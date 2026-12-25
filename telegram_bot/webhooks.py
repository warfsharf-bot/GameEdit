"""Zero-dependency HTTP webhook receiver for Tribute and Lava.top support donations.

Endpoints:
- `GET  /health`           — liveness check
- `POST /webhook/tribute`  — Tribute (`@tribute`) HMAC-SHA256 verified webhook
- `POST /webhook/lava`     — Lava.top (`lava.top`) shared-secret verified webhook
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from telegram_bot.config import BotConfig
from telegram_bot.db import BotDatabase
from telegram_bot.handlers import _format_order_amount
from telegram_bot.tg_api import TelegramAPIError, TelegramBotAPI

logger = logging.getLogger("gameedit.webhooks")

MAX_WEBHOOK_BODY_BYTES = 256 * 1024


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _header_ci(headers: dict[str, str], name: str) -> str:
    target = name.lower()
    for k, v in headers.items():
        if str(k).lower() == target:
            return str(v or "").strip()
    return ""


def verify_tribute_signature(raw_body: bytes, signature: str, api_key: str) -> bool:
    """Verify Tribute's `trbt-signature` header (HMAC-SHA256 hex digest using TRIBUTE_API_KEY)."""
    if not api_key or not signature:
        return False
    expected = hmac.new(api_key.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature.strip().lower()
    if provided.startswith("sha256="):
        provided = provided.split("=", 1)[1].strip()
    return hmac.compare_digest(expected, provided)


def verify_lava_signature(headers: dict[str, str], secret: str) -> bool:
    """Verify Lava.top webhook secret from `X-Api-Key`, `X-Webhook-Secret`, or `Authorization`."""
    if not secret:
        return False
    candidates = [
        _header_ci(headers, "X-Api-Key"),
        _header_ci(headers, "X-Webhook-Secret"),
    ]
    auth = _header_ci(headers, "Authorization")
    if auth:
        candidates.append(auth)
        if auth.lower().startswith("bearer "):
            candidates.append(auth[7:].strip())
    for cand in candidates:
        if cand and hmac.compare_digest(cand, secret):
            return True
    return False


class PaymentWebhookProcessor:
    """Processes verified Tribute and Lava.top donation webhooks and sends thank-you alerts."""

    def __init__(self, config: BotConfig, db: BotDatabase, api: TelegramBotAPI) -> None:
        self._cfg = config
        self._db = db
        self._api = api

    def _send_thanks_to_telegram(self, order: dict[str, Any], *, provider_label: str) -> bool:
        tg_id = int(order.get("telegram_id") or 0)
        if tg_id <= 0:
            return False
        try:
            self._api.send_message(
                tg_id,
                (
                    f"❤️ <b>Спасибо огромное за поддержку GameEdit ({_esc(provider_label)})!</b>\n\n"
                    f"🎁 Вариант: <b>{_esc(order['plan_name'])}</b>\n"
                    f"💰 Сумма: <b>{_esc(_format_order_amount(order))}</b>\n"
                    f"🧾 Номер: <code>{_esc(order['order_id'])}</code>\n\n"
                    "Ваша поддержка помогает развивать GameEdit, добавлять новые игры и выпускать обновления!"
                ),
                reply_markup={"inline_keyboard": [[{"text": "🏠 В главное меню", "callback_data": "menu"}]]},
            )
            return True
        except TelegramAPIError as exc:
            logger.warning("Failed to DM thanks for donation %s to tg_id=%s: %s", order["order_id"], tg_id, exc)
            return False

    def _notify_admins(self, order: dict[str, Any], *, provider_label: str, note: str = "") -> None:
        if not self._cfg.admin_ids:
            return
        user_ref = (
            f"@{order['username']}"
            if order.get("username")
            else (f"id:{order['telegram_id']}" if order.get("telegram_id") else "web-donation")
        )
        note_line = f"\nℹ️ {_esc(note)}" if note else ""
        text = (
            f"❤️ <b>Новый донат в поддержку GameEdit ({_esc(provider_label)})!</b>\n\n"
            f"• Вариант: <b>{_esc(order['plan_name'])}</b>\n"
            f"• Сумма: <b>{_esc(_format_order_amount(order))}</b>\n"
            f"• От: {_esc(user_ref)}\n"
            f"• Номер: <code>{_esc(order['order_id'])}</code>{note_line}"
        )
        for admin_id in self._cfg.admin_ids:
            try:
                self._api.send_message(admin_id, text)
            except TelegramAPIError as exc:
                logger.warning("Failed to notify admin %s: %s", admin_id, exc)

    def _tribute_amount_to_rub(self, raw_amount: Any) -> float:
        try:
            amount = float(raw_amount)
        except (TypeError, ValueError):
            return 0.0
        if amount <= 0:
            return 0.0
        kopek_prices = {p.amount_kopeks for p in self._cfg.plans}
        ruble_prices = {p.price_rub for p in self._cfg.plans}
        if int(amount) in kopek_prices:
            return amount / 100.0
        if int(amount) in ruble_prices:
            return amount
        return amount / 100.0

    # --- Tribute Webhook (`@tribute`) ---

    def process_tribute(
        self,
        raw_body: bytes,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, Any]]:
        if not self._cfg.tribute_api_key:
            return 503, {"ok": False, "error": "tribute_not_configured"}

        sig = _header_ci(headers, "trbt-signature")
        if not verify_tribute_signature(raw_body, sig, self._cfg.tribute_api_key):
            logger.warning("Rejected Tribute webhook: invalid trbt-signature")
            return 401, {"ok": False, "error": "invalid_signature"}

        try:
            event = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 400, {"ok": False, "error": "invalid_json"}

        name = str(event.get("name") or "").strip().lower()
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}

        if name not in {"new_digital_product", "new_subscription", "new_donation"}:
            return 200, {"ok": True, "ignored": True, "event": name}

        tg_id = int(payload.get("telegram_user_id") or 0)
        tg_username = str(payload.get("telegram_username") or "").lstrip("@")
        product_id = str(
            payload.get("product_id")
            or payload.get("subscription_id")
            or payload.get("channel_id")
            or ""
        ).strip()

        raw_amount = payload.get("amount") or payload.get("price") or 0
        currency = str(payload.get("currency") or "RUB").upper()
        amount_rub = self._tribute_amount_to_rub(raw_amount)

        charge_id = str(
            payload.get("order_id")
            or payload.get("purchase_id")
            or payload.get("id")
            or hashlib.sha256(raw_body).hexdigest()[:24]
        ).strip()

        existing = self._db.get_order_by_provider_charge("tribute", charge_id)
        if existing is not None:
            return 200, {
                "ok": True,
                "duplicate": True,
                "order_id": existing["order_id"],
                "status": existing["status"],
            }

        plan = self._cfg.resolve_plan_by_external(
            product_id,
            mapping=self._cfg.tribute_product_map,
            amount_rub=amount_rub if currency == "RUB" else None,
        )
        plan_id = plan.id if plan is not None else "support_custom"
        plan_name = plan.name if plan is not None else "Поддержка автора"
        amount_kopeks = (
            int(round(amount_rub * 100))
            if currency == "RUB" and amount_rub > 0
            else (plan.amount_kopeks if plan is not None else 0)
        )

        if tg_id > 0:
            self._db.upsert_user(tg_id, username=tg_username)

        order = self._db.create_order(
            telegram_id=tg_id,
            username=tg_username,
            plan_id=plan_id,
            plan_name=plan_name,
            days=None,
            amount_kopeks=amount_kopeks,
            email=str(payload.get("email") or "").strip().lower(),
            currency="RUB",
            payment_method="tribute",
            status="paid",
            license_key="",
            telegram_payment_charge_id=f"tribute:{charge_id}",
            provider_payment_charge_id=charge_id,
        )
        if tg_id > 0:
            self._db.update_user_state(tg_id, state="idle", pending_email="", pending_order_id="")
        delivered = self._send_thanks_to_telegram(order, provider_label="Tribute")
        self._notify_admins(order, provider_label="Tribute")
        return 200, {
            "ok": True,
            "order_id": order["order_id"],
            "status": "paid",
            "delivered_telegram": delivered,
        }

    # --- Lava.top Webhook (`lava.top`) ---

    def process_lava(
        self,
        raw_body: bytes,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, Any]]:
        if not self._cfg.lava_webhook_secret:
            return 503, {"ok": False, "error": "lava_not_configured"}

        if not verify_lava_signature(headers, self._cfg.lava_webhook_secret):
            logger.warning("Rejected Lava.top webhook: invalid API key / secret")
            return 401, {"ok": False, "error": "invalid_signature"}

        try:
            data = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 400, {"ok": False, "error": "invalid_json"}

        event_type = str(data.get("eventType") or data.get("event") or "").strip().lower()
        status_raw = str(data.get("status") or "").strip().lower()
        valid_events = {"payment.success", "subscription.recurring.payment.success"}
        valid_statuses = {"completed", "success", "paid"}
        if not event_type and not status_raw:
            return 200, {"ok": True, "ignored": True, "reason": "missing_event_and_status"}
        if event_type and event_type not in valid_events:
            return 200, {"ok": True, "ignored": True, "event": event_type}
        if status_raw and status_raw not in valid_statuses:
            return 200, {"ok": True, "ignored": True, "status": status_raw}

        contract_id = str(
            data.get("contractId")
            or data.get("invoiceId")
            or data.get("id")
            or hashlib.sha256(raw_body).hexdigest()[:24]
        ).strip()

        existing = self._db.get_order_by_provider_charge("lava", contract_id)
        if existing is not None:
            return 200, {
                "ok": True,
                "duplicate": True,
                "order_id": existing["order_id"],
                "status": existing["status"],
            }

        product = data.get("product") if isinstance(data.get("product"), dict) else {}
        offer_id = str(
            data.get("offerId")
            or product.get("id")
            or data.get("productId")
            or ""
        ).strip()
        amount = float(data.get("amount") or 0)
        currency = str(data.get("currency") or "RUB").upper()

        plan = self._cfg.resolve_plan_by_external(
            offer_id,
            mapping=self._cfg.lava_offer_map,
            amount_rub=amount if currency == "RUB" else None,
        )
        plan_id = plan.id if plan is not None else "support_custom"
        plan_name = plan.name if plan is not None else "Поддержка автора"

        buyer = data.get("buyer") if isinstance(data.get("buyer"), dict) else {}
        raw_email = str(buyer.get("email") or data.get("email") or "").strip().lower()

        utm = data.get("clientUtm") if isinstance(data.get("clientUtm"), dict) else {}
        tg_id_raw = utm.get("utm_content") or utm.get("telegram_id") or data.get("telegram_id") or 0
        try:
            tg_id = int(str(tg_id_raw).removeprefix("tg_")) if str(tg_id_raw).strip() else 0
        except ValueError:
            tg_id = 0

        tg_username = ""
        if tg_id <= 0 and raw_email:
            matched_user = self._db.find_user_by_email(raw_email)
            if matched_user:
                tg_id = int(matched_user["telegram_id"])
                tg_username = str(matched_user.get("username") or "")

        order = self._db.create_order(
            telegram_id=tg_id,
            username=tg_username,
            plan_id=plan_id,
            plan_name=plan_name,
            days=None,
            amount_kopeks=int(round(amount * 100)) if currency == "RUB" and amount > 0 else (plan.amount_kopeks if plan else 0),
            email=raw_email,
            currency="RUB",
            payment_method="lava",
            status="paid",
            license_key="",
            telegram_payment_charge_id=f"lava:{contract_id}",
            provider_payment_charge_id=contract_id,
        )
        delivered = self._send_thanks_to_telegram(order, provider_label="Lava.top")
        self._notify_admins(order, provider_label="Lava.top")
        return 200, {
            "ok": True,
            "order_id": order["order_id"],
            "status": "paid",
            "delivered_telegram": delivered,
        }


class WebhookServer:
    """Background HTTP server listening for Tribute and Lava.top donation webhooks."""

    def __init__(self, processor: PaymentWebhookProcessor, *, host: str = "127.0.0.1", port: int = 8088) -> None:
        self._processor = processor
        self._host = host
        self._port = int(port)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int] | None:
        if self._httpd is None:
            return None
        host, port = self._httpd.server_address[:2]
        return str(host), int(port)

    def start(self) -> tuple[str, int]:
        processor = self._processor

        class _Handler(BaseHTTPRequestHandler):
            timeout = 10.0

            def log_message(self, fmt: str, *args: Any) -> None:
                logger.info("webhook %s - " + fmt, self.address_string(), *args)

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/") in {"", "/health"}:
                    self._send_json(200, {"ok": True, "service": "gameedit-webhooks"})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "bad_content_length"})
                    return
                if length <= 0 or length > MAX_WEBHOOK_BODY_BYTES:
                    self._send_json(413, {"ok": False, "error": "body_size_invalid"})
                    return

                raw_body = self.rfile.read(length)
                hdrs = {k: v for k, v in self.headers.items()}
                path = self.path.split("?", 1)[0].rstrip("/")

                if path == "/webhook/tribute":
                    code, payload = processor.process_tribute(raw_body, hdrs)
                    self._send_json(code, payload)
                    return
                if path == "/webhook/lava":
                    code, payload = processor.process_lava(raw_body, hdrs)
                    self._send_json(code, payload)
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

        self._httpd = ThreadingHTTPServer((self._host, self._port), _Handler)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.5},
            daemon=True,
            name="gameedit-webhook-server",
        )
        self._thread.start()
        addr = self.address
        assert addr is not None
        logger.info("Webhook server listening on http://%s:%s", addr[0], addr[1])
        return addr

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
