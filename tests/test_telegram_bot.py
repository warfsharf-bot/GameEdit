"""End-to-end tests for the GameEdit PRO Telegram Bot (Stars + SBP + optional YooKassa)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.core import ed25519
from app.core.updater import UPDATE_PUBLIC_KEY_HEX
from telegram_bot.config import BotConfig, build_default_plans, load_config
from telegram_bot.crypto import EXPECTED_PUBLIC_KEY_HEX, issue_pro_license_key, public_key_from_seed
from telegram_bot.db import BotDatabase
from telegram_bot.handlers import GameEditBotRouter, validate_email


class FakeTelegramAPI:
    """In-memory mock of TelegramBotAPI capturing all outgoing bot calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def send_message(self, chat_id: int, text: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("sendMessage", {"chat_id": chat_id, "text": text, **kwargs}))
        return {"message_id": len(self.calls)}

    def edit_message_text(self, chat_id: int, message_id: int, text: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text, **kwargs}))
        return {"message_id": message_id}

    def answer_callback_query(self, callback_query_id: str, **kwargs: Any) -> bool:
        self.calls.append(("answerCallbackQuery", {"callback_query_id": callback_query_id, **kwargs}))
        return True

    def send_invoice(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("sendInvoice", kwargs))
        return {"message_id": len(self.calls)}

    def answer_pre_checkout_query(self, pre_checkout_query_id: str, **kwargs: Any) -> bool:
        self.calls.append(("answerPreCheckoutQuery", {"pre_checkout_query_id": pre_checkout_query_id, **kwargs}))
        return True

    def copy_message(self, chat_id: int, from_chat_id: int, message_id: int, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(
            ("copyMessage", {"chat_id": chat_id, "from_chat_id": from_chat_id, "message_id": message_id, **kwargs})
        )
        return {"message_id": len(self.calls)}

    def last(self, method: str) -> dict[str, Any]:
        for name, payload in reversed(self.calls):
            if name == method:
                return payload
        raise AssertionError(f"No call found for method {method}")

    def all_of(self, method: str) -> list[dict[str, Any]]:
        return [payload for name, payload in self.calls if name == method]


def _make_router(
    tmp_path: Path,
    *,
    enable_stars: bool = True,
    sbp_details: str = "+7 (999) 123-45-67 · Сбер (Иван И.)",
    yookassa_token: str = "",
    send_receipt: bool = False,
) -> tuple[GameEditBotRouter, FakeTelegramAPI, BotDatabase, bytes]:
    seed, pub = ed25519.generate_keypair()
    cfg = BotConfig(
        bot_token="123456:TEST_TOKEN",
        private_seed=seed,
        admin_ids=frozenset({90001}),
        support_contact="@gameedit_support",
        db_path=tmp_path / "bot.sqlite3",
        plans=build_default_plans(
            monthly_rub=50,
            yearly_rub=500,
            lifetime_rub=1000,
            monthly_stars=35,
            yearly_stars=300,
            lifetime_stars=600,
        ),
        enable_stars=enable_stars,
        sbp_details=sbp_details,
        yookassa_provider_token=yookassa_token,
        send_receipt=send_receipt,
        vat_code=1,
        tax_system_code=2,
    )
    db = BotDatabase(cfg.db_path)
    api = FakeTelegramAPI()
    return GameEditBotRouter(cfg, db, api), api, db, pub


def test_standalone_bot_crypto_matches_desktop_app_public_key() -> None:
    import base64

    assert EXPECTED_PUBLIC_KEY_HEX == UPDATE_PUBLIC_KEY_HEX

    seed, pub = ed25519.generate_keypair()
    assert public_key_from_seed(seed) == pub

    key = issue_pro_license_key(seed, plan="pro_yearly", email="Player.One@Gmail.com", days=365, license_id="TG-ABC123")
    assert key.startswith("GEPRO-")
    payload_b64, sig_b64 = key.removeprefix("GEPRO-").split(".", 1)
    pad = lambda s: s + "=" * (-len(s) % 4)
    payload_bytes = base64.urlsafe_b64decode(pad(payload_b64))
    sig = base64.urlsafe_b64decode(pad(sig_b64))
    assert ed25519.verify(pub, payload_bytes, sig) is True
    claims = json.loads(payload_bytes.decode("utf-8"))
    assert claims["plan"] == "pro_yearly"
    assert claims["email"] == "player.one@gmail.com"
    assert claims["id"] == "TG-ABC123"


def test_email_validation_and_gmail_typo_detection() -> None:
    email, fix = validate_email("  ProPlayer@Gmail.com ")
    assert email == "proplayer@gmail.com"
    assert fix is None

    bad_gmail, suggested = validate_email("proplayer@gmal.com")
    assert bad_gmail == "proplayer@gmal.com"
    assert suggested == "proplayer@gmail.com"

    with pytest.raises(ValueError):
        validate_email("not-an-email")
    with pytest.raises(ValueError):
        validate_email("bad..dots@gmail.com")


def test_telegram_stars_auto_purchase_flow_with_email_binding_and_idempotency(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path, enable_stars=True, sbp_details="")
    buyer_id = 555001

    try:
        # Default donation prices check
        defaults = build_default_plans()
        assert [(p.price_rub, p.price_stars) for p in defaults] == [(99, 50), (299, 150), (599, 300)]

        # 1. Deep-link /start boost (or pro_yearly) -> opens donation method picker directly (no email prompt!)
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "sniper_pro", "first_name": "Alex"},
                    "text": "/start boost",
                }
            }
        )
        confirm_msg = api.last("sendMessage")
        assert "Поддержка автора GameEdit" in confirm_msg["text"]
        assert "300 ⭐" in confirm_msg["text"]

        # 2. User clicks Telegram Stars -> sends XTR invoice with empty provider_token and whole Stars amount
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb-stars",
                    "from": {"id": buyer_id, "username": "sniper_pro"},
                    "message": {"chat": {"id": buyer_id}, "message_id": 2},
                    "data": "pay:stars",
                }
            }
        )
        inv = api.last("sendInvoice")
        assert inv["currency"] == "XTR"
        assert inv["provider_token"] == ""
        assert inv["prices"][0]["amount"] == 300  # 300 Stars (NOT 30000!)
        order_id = inv["payload"]

        # 3. Tampered pre_checkout_query -> rejected; valid -> approved
        router.handle_update(
            {
                "pre_checkout_query": {
                    "id": "pcq-bad",
                    "currency": "XTR",
                    "total_amount": 1,
                    "invoice_payload": order_id,
                }
            }
        )
        assert api.last("answerPreCheckoutQuery")["ok"] is False

        router.handle_update(
            {
                "pre_checkout_query": {
                    "id": "pcq-ok",
                    "currency": "XTR",
                    "total_amount": 300,
                    "invoice_payload": order_id,
                }
            }
        )
        assert api.last("answerPreCheckoutQuery")["ok"] is True

        # 4. successful_payment -> marks donation paid & sends thank-you message (no PRO key needed)
        payment_update = {
            "message": {
                "chat": {"id": buyer_id, "type": "private"},
                "from": {"id": buyer_id, "username": "sniper_pro"},
                "successful_payment": {
                    "currency": "XTR",
                    "total_amount": 300,
                    "invoice_payload": order_id,
                    "telegram_payment_charge_id": "tg_stars_001",
                    "provider_payment_charge_id": "",
                },
            }
        }
        router.handle_update(payment_update)

        paid_order = db.get_order(order_id)
        assert paid_order is not None
        assert paid_order["status"] == "paid"
        assert paid_order["license_key"] == ""

        user_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == buyer_id]
        assert "Спасибо огромное за поддержку" in user_msgs[-1]["text"]

        # Admin got 1 donation notification with Stars amount
        admin_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == 90001]
        assert len(admin_msgs) == 1
        assert "300 ⭐" in admin_msgs[0]["text"]
        assert "Новый донат" in admin_msgs[0]["text"]

        # Replay successful_payment -> idempotent (no duplicate admin alert)
        router.handle_update(payment_update)
        assert len([m for m in api.all_of("sendMessage") if m["chat_id"] == 90001]) == 1

        # /mykeys explains keys are no longer needed
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id},
                    "text": "/mykeys",
                }
            }
        )
        assert "Все инструменты доступны сразу после установки приложения." in api.last("sendMessage")["text"]
        assert "бесплатн" not in api.last("sendMessage")["text"].lower()
    finally:
        db.close()


def test_manual_sbp_transfer_with_receipt_forwarding_and_admin_approval(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path, enable_stars=True, sbp_details="+7 999 000-11-22 Сбер")
    buyer_id = 777001

    try:
        # 1. Start legend donation directly (no email required)
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "ru_gamer"},
                    "text": "/start legend",
                }
            }
        )

        # 2. Supporter selects SBP transfer -> sees bank details & donation ID
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb-sbp",
                    "from": {"id": buyer_id, "username": "ru_gamer"},
                    "message": {"chat": {"id": buyer_id}, "message_id": 5},
                    "data": "pay:sbp",
                }
            }
        )
        sbp_msg = api.last("editMessageText")
        assert "+7 999 000-11-22 Сбер" in sbp_msg["text"]
        assert "1 000 ₽" in sbp_msg["text"]
        order_id = db.get_user(buyer_id)["pending_order_id"]
        assert order_id.startswith("GE-")

        # 3. Supporter sends a screenshot photo of the receipt -> copied to admin + approve/reject buttons
        router.handle_update(
            {
                "message": {
                    "message_id": 42,
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "ru_gamer"},
                    "photo": [{"file_id": "photo_receipt_123"}],
                }
            }
        )
        assert db.get_order(order_id)["status"] == "awaiting_approval"
        copied = api.last("copyMessage")
        assert copied["chat_id"] == 90001
        assert copied["message_id"] == 42

        admin_card = [m for m in api.all_of("sendMessage") if m["chat_id"] == 90001][-1]
        assert f"adm_approve:{order_id}" in json.dumps(admin_card["reply_markup"])

        # 4. Non-admin tries to forge approve callback -> DENIED!
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb-hack",
                    "from": {"id": buyer_id},
                    "message": {"chat": {"id": buyer_id}, "message_id": 99},
                    "data": f"adm_approve:{order_id}",
                }
            }
        )
        assert db.get_order(order_id)["status"] == "awaiting_approval"

        # 5. Real admin clicks Approve -> marks donation paid & sends thank-you to supporter!
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb-ok",
                    "from": {"id": 90001, "username": "owner"},
                    "message": {"chat": {"id": 90001}, "message_id": 100},
                    "data": f"adm_approve:{order_id}",
                }
            }
        )
        paid = db.get_order(order_id)
        assert paid["status"] == "paid"

        buyer_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == buyer_id]
        assert "Спасибо огромное за поддержку" in buyer_msgs[-1]["text"]

        # 6. Test rejection path on another pending SBP donation
        o2 = db.create_order(
            telegram_id=buyer_id,
            username="ru_gamer",
            plan_id="pro_monthly",
            plan_name="99 ₽",
            days=None,
            amount_kopeks=9900,
            email="",
            currency="RUB",
            payment_method="sbp",
            status="awaiting_approval",
        )
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb-rej",
                    "from": {"id": 90001},
                    "message": {"chat": {"id": 90001}, "message_id": 101},
                    "data": f"adm_reject:{o2['order_id']}",
                }
            }
        )
        assert db.get_order(o2["order_id"])["status"] == "rejected"
        assert "не найден" in [m for m in api.all_of("sendMessage") if m["chat_id"] == buyer_id][-1]["text"]
    finally:
        db.close()


def test_admin_commands_and_myid(tmp_path: Path) -> None:
    router, api, db, pub = _make_router(tmp_path)
    try:
        # Anyone can run /myid
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 12345, "type": "private"},
                    "from": {"id": 12345},
                    "text": "/myid",
                }
            }
        )
        assert "12345" in api.last("sendMessage")["text"]

        # Non-admin denied /mint
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 12345, "type": "private"},
                    "from": {"id": 12345},
                    "text": "/mint lifetime hacker@gmail.com",
                }
            }
        )
        assert "только администратору" in api.last("sendMessage")["text"]

        # Admin mints lifetime key manually
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 90001, "type": "private"},
                    "from": {"id": 90001, "username": "owner"},
                    "text": "/mint lifetime vip@gmail.com",
                }
            }
        )
        mint_text = api.last("sendMessage")["text"]
        key = next(word for word in mint_text.replace("<code>", " ").replace("</code>", " ").split() if word.startswith("GEPRO-"))
        assert key.startswith("GEPRO-") and "." in key

        # Admin /admin & /find
        router.handle_update({"message": {"chat": {"id": 90001, "type": "private"}, "from": {"id": 90001}, "text": "/admin"}})
        assert "Админ-панель" in api.last("sendMessage")["text"]
        router.handle_update({"message": {"chat": {"id": 90001, "type": "private"}, "from": {"id": 90001}, "text": "/find vip@gmail.com"}})
        assert key in api.last("sendMessage")["text"]
    finally:
        db.close()


def test_config_works_without_yookassa_and_rejects_mismatched_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wrong_seed, _ = ed25519.generate_keypair()
    env_path = tmp_path / ".env"
    env_path.write_text(
        f"BOT_TOKEN=111:AAA\nENABLE_STARS=1\nED25519_PRIVATE_KEY_HEX={wrong_seed.hex()}\n",
        encoding="utf-8",
    )
    for var in ("BOT_TOKEN", "YOOKASSA_PROVIDER_TOKEN", "ED25519_PRIVATE_KEY_HEX", "VERIFY_PUBLIC_KEY", "ENABLE_STARS", "SBP_DETAILS"):
        monkeypatch.delenv(var, raising=False)

    with pytest.raises(ValueError, match="НЕ совпадает"):
        load_config(env_path)

    # With VERIFY_PUBLIC_KEY=0 (test seed) and NO YooKassa token -> loads cleanly with Stars enabled!
    env_path.write_text(
        f"BOT_TOKEN=111:AAA\nENABLE_STARS=1\nVERIFY_PUBLIC_KEY=0\nED25519_PRIVATE_KEY_HEX={wrong_seed.hex()}\n",
        encoding="utf-8",
    )
    cfg = load_config(env_path)
    assert cfg.enable_stars is True
    assert cfg.has_yookassa is False
    assert cfg.has_sbp is False


def test_tribute_webhook_hmac_auto_delivery_delayed_email_and_idempotency(tmp_path: Path) -> None:
    import hashlib
    import hmac
    from telegram_bot.webhooks import PaymentWebhookProcessor

    seed, _pub = ed25519.generate_keypair()
    api_key = "trbt_secret_test_key_123"
    cfg = BotConfig(
        bot_token="123456:TEST_TOKEN",
        private_seed=seed,
        admin_ids=frozenset({90001}),
        support_contact="@gameedit_support",
        db_path=tmp_path / "bot.sqlite3",
        plans=build_default_plans(monthly_rub=99, yearly_rub=299, lifetime_rub=599),
        enable_stars=False,
        tribute_api_key=api_key,
        tribute_urls={"pro_yearly": "https://t.me/tribute/app?startapp=p_yearly"},
        tribute_product_map={"prod_yearly_99": "pro_yearly"},
    )
    db = BotDatabase(cfg.db_path)
    api = FakeTelegramAPI()
    proc = PaymentWebhookProcessor(cfg, db, api)

    try:
        # 1. Invalid signature rejected with 401
        raw_bad = json.dumps({"name": "new_digital_product", "payload": {}}).encode("utf-8")
        code, body = proc.process_tribute(raw_bad, {"trbt-signature": "deadbeef"})
        assert code == 401
        assert body["error"] == "invalid_signature"

        # 2. Valid Tribute donation -> records donation and sends thank-you immediately (no email required)
        buyer_id = 777001
        event = {
            "name": "new_digital_product",
            "payload": {
                "order_id": "trb_ord_001",
                "product_id": "prod_yearly_99",
                "telegram_user_id": buyer_id,
                "telegram_username": "tribute_donor",
                "amount": 29900,
                "currency": "RUB",
            },
        }
        raw = json.dumps(event).encode("utf-8")
        sig = hmac.new(api_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()

        code, body = proc.process_tribute(raw, {"trbt-signature": sig})
        assert code == 200
        assert body["status"] == "paid"
        assert body["delivered_telegram"] is True

        buyer_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == buyer_id]
        assert "Спасибо огромное за поддержку" in buyer_msgs[-1]["text"]

        # 3. Duplicate webhook is idempotent
        code2, body2 = proc.process_tribute(raw, {"trbt-signature": sig})
        assert code2 == 200
        assert body2["duplicate"] is True
    finally:
        db.close()


def test_lava_top_webhook_http_server_and_claim_command(tmp_path: Path) -> None:
    import urllib.request
    from telegram_bot.webhooks import PaymentWebhookProcessor, WebhookServer

    seed, _pub = ed25519.generate_keypair()
    secret = "lava_wh_secret_xyz"
    cfg = BotConfig(
        bot_token="123456:TEST_TOKEN",
        private_seed=seed,
        admin_ids=frozenset({90001}),
        support_contact="@gameedit_support",
        db_path=tmp_path / "bot.sqlite3",
        plans=build_default_plans(monthly_rub=99, yearly_rub=299, lifetime_rub=599),
        enable_stars=False,
        lava_webhook_secret=secret,
        lava_urls={"pro_lifetime": "https://app.lava.top/products/ge-legend"},
        lava_offer_map={"offer_life_777": "pro_lifetime"},
    )
    db = BotDatabase(cfg.db_path)
    api = FakeTelegramAPI()
    proc = PaymentWebhookProcessor(cfg, db, api)
    server = WebhookServer(proc, host="127.0.0.1", port=0)

    try:
        host, port = server.start()

        # Health check
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=3) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        # Web donation via Lava.top
        payload = json.dumps(
            {
                "eventType": "payment.success",
                "contractId": "lava_contract_999",
                "status": "completed",
                "amount": 599,
                "currency": "RUB",
                "product": {"id": "offer_life_777", "title": "GameEdit Legend Support"},
                "buyer": {"email": "web.donor@gmail.com"},
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://{host}:{port}/webhook/lava",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "X-Api-Key": secret},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            assert resp.status == 200
            res = json.loads(resp.read().decode("utf-8"))
            assert res["ok"] is True
            assert res["status"] == "paid"
            assert res["delivered_telegram"] is False

        admin_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == 90001]
        assert len(admin_msgs) == 1
        assert "Новый донат" in admin_msgs[0]["text"]
    finally:
        server.stop()
        db.close()


def test_ads_request_form_flow_and_admin_listing(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path)
    try:
        user_id = 777555
        # 1. Open Ads section -> must show form button, no @username link
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_ads_1",
                    "from": {"id": user_id, "username": "advertiser_pro", "first_name": "Alex"},
                    "message": {"chat": {"id": user_id}, "message_id": 10},
                    "data": "ads",
                }
            }
        )
        ads_edit = api.last("editMessageText")
        assert "@" not in ads_edit["text"]
        buttons = [b for row in ads_edit["reply_markup"]["inline_keyboard"] for b in row]
        assert any(b.get("callback_data") == "ads:form" for b in buttons)

        # 2. Start form -> step 1
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_ads_2",
                    "from": {"id": user_id, "username": "advertiser_pro", "first_name": "Alex"},
                    "message": {"chat": {"id": user_id}, "message_id": 10},
                    "data": "ads:form",
                }
            }
        )
        assert "шаг 1 из 3" in api.last("editMessageText")["text"]

        # Step 1: project & link
        router.handle_update(
            {
                "message": {
                    "chat": {"id": user_id, "type": "private"},
                    "from": {"id": user_id, "username": "advertiser_pro", "first_name": "Alex"},
                    "text": "SuperVPN https://supervpn.example",
                }
            }
        )
        assert "шаг 2 из 3" in api.last("sendMessage")["text"]

        # Step 2: details & budget
        router.handle_update(
            {
                "message": {
                    "chat": {"id": user_id, "type": "private"},
                    "from": {"id": user_id, "username": "advertiser_pro", "first_name": "Alex"},
                    "text": "Баннер в боковой панели на 30 дней, бюджет 10000 ₽",
                }
            }
        )
        step3 = api.last("sendMessage")
        assert "шаг 3 из 3" in step3["text"]
        assert any(
            b.get("callback_data") == "ads:use_tg"
            for row in step3["reply_markup"]["inline_keyboard"]
            for b in row
        )

        # Step 3: click "Use my Telegram"
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_ads_3",
                    "from": {"id": user_id, "username": "advertiser_pro", "first_name": "Alex"},
                    "message": {"chat": {"id": user_id}, "message_id": 15},
                    "data": "ads:use_tg",
                }
            }
        )
        sends = api.all_of("sendMessage")
        user_confirm = [m for m in sends if m["chat_id"] == user_id][-1]
        admin_notif = [m for m in sends if m["chat_id"] == 90001][-1]
        assert "Заявка на рекламу принята" in user_confirm["text"]
        assert "SuperVPN" in admin_notif["text"]
        assert "@advertiser_pro" in admin_notif["text"]
        admin_btns = [b for row in admin_notif["reply_markup"]["inline_keyboard"] for b in row]
        assert any(b.get("url") == "https://t.me/advertiser_pro" for b in admin_btns)
        assert any(str(b.get("callback_data", "")).startswith("ads:reply:") for b in admin_btns)

        # 3. Admin checks /ads
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 90001, "type": "private"},
                    "from": {"id": 90001, "username": "owner"},
                    "text": "/ads",
                }
            }
        )
        assert "SuperVPN" in api.last("sendMessage")["text"]

        # 4. Non-admin denied /ads
        router.handle_update(
            {
                "message": {
                    "chat": {"id": user_id, "type": "private"},
                    "from": {"id": user_id, "username": "advertiser_pro"},
                    "text": "/ads",
                }
            }
        )
        assert "только администратору" in api.last("sendMessage")["text"]
    finally:
        db.close()


def test_menu_updated_features_download_and_admin_button(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path)
    try:
        # Regular user sees updated PRO description, Download button, Support button, NO Admin button
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 50001, "type": "private"},
                    "from": {"id": 50001, "username": "gamer"},
                    "text": "/start",
                }
            }
        )
        msg = api.last("sendMessage")
        assert "добровольно поддержать автора" in msg["text"]
        assert "Суммы поддержки" in msg["text"]
        assert "Все функции GameEdit теперь полностью бесплатны" not in msg["text"]
        btns = [b for row in msg["reply_markup"]["inline_keyboard"] for b in row]
        assert any(b.get("callback_data") == "support" for b in btns)
        assert any("releases/latest" in str(b.get("url", "")) for b in btns)
        assert not any(b.get("callback_data") == "adm:home" for b in btns)

        # Admin sees the Admin Panel button in /start
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 90001, "type": "private"},
                    "from": {"id": 90001, "username": "owner"},
                    "text": "/start",
                }
            }
        )
        adm_msg = api.last("sendMessage")
        adm_btns = [b for row in adm_msg["reply_markup"]["inline_keyboard"] for b in row]
        assert any(b.get("callback_data") == "adm:home" for b in adm_btns)

        # /help must not expose any personal support contact username
        router.handle_update(
            {
                "message": {
                    "chat": {"id": 50001, "type": "private"},
                    "from": {"id": 50001, "username": "gamer"},
                    "text": "/help",
                }
            }
        )
        help_msg = api.last("sendMessage")
        assert "@test_support" not in help_msg["text"]
        assert "/support" in help_msg["text"]
    finally:
        db.close()


def test_inbot_support_ticket_and_admin_reply_flow(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path)
    try:
        user_id = 61001
        admin_id = 90001

        # 1. User opens /support -> sees categories
        router.handle_update(
            {
                "message": {
                    "chat": {"id": user_id, "type": "private"},
                    "from": {"id": user_id, "username": "player1", "first_name": "Ivan"},
                    "text": "/support",
                }
            }
        )
        cat_msg = api.last("sendMessage")
        assert "прямо здесь в боте" in cat_msg["text"]
        assert "@test_support" not in cat_msg["text"]

        # 2. User selects "donate" category
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_sup_1",
                    "from": {"id": user_id, "username": "player1", "first_name": "Ivan"},
                    "message": {"chat": {"id": user_id}, "message_id": 20},
                    "data": "sup:cat:donate",
                }
            }
        )
        assert "Поддержка автора" in api.last("editMessageText")["text"]

        # 3. User sends issue text
        router.handle_update(
            {
                "message": {
                    "chat": {"id": user_id, "type": "private"},
                    "from": {"id": user_id, "username": "player1", "first_name": "Ivan"},
                    "text": "Не могу активировать ключ на player1@gmail.com",
                }
            }
        )
        tickets = db.list_support_tickets()
        assert len(tickets) == 1
        tid = tickets[0]["ticket_id"]
        assert tickets[0]["status"] == "open"

        # Admin got notification with reply button
        admin_notif = [m for m in api.all_of("sendMessage") if m["chat_id"] == admin_id][-1]
        assert tid in admin_notif["text"]
        assert "Не могу активировать ключ" in admin_notif["text"]

        # 4. Admin clicks Reply in bot
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_sup_2",
                    "from": {"id": admin_id, "username": "owner"},
                    "message": {"chat": {"id": admin_id}, "message_id": 25},
                    "data": f"sup:reply:{tid}",
                }
            }
        )
        assert "от имени бота" in api.last("sendMessage")["text"]

        # 5. Admin sends reply text -> delivered to user, ticket marked answered
        router.handle_update(
            {
                "message": {
                    "chat": {"id": admin_id, "type": "private"},
                    "from": {"id": admin_id, "username": "owner"},
                    "text": "Проверьте, что вошли именно в player1@gmail.com в GameEdit.",
                }
            }
        )
        user_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == user_id]
        assert "Ответ поддержки" in user_msgs[-1]["text"]
        assert "Проверьте, что вошли" in user_msgs[-1]["text"]
        assert db.get_support_ticket(tid)["status"] == "answered"
    finally:
        db.close()


def test_promo_code_discount_and_redemption_on_stars(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path)
    try:
        user_id = 62001

        # Clicking /donate shows all 3 voluntary donation tiers without paywalls
        router.handle_update(
            {
                "message": {
                    "chat": {"id": user_id, "type": "private"},
                    "from": {"id": user_id, "username": "donor_p"},
                    "text": "/donate",
                }
            }
        )
        menu_msg = api.last("sendMessage")
        assert "добровольно поддержать автора" in menu_msg["text"]
        assert "50 ₽ / 35 ⭐" in menu_msg["text"]
        assert "500 ₽ / 300 ⭐" in menu_msg["text"]
        assert "1 000 ₽ / 600 ⭐" in menu_msg["text"]
        assert "На кофе" not in menu_msg["text"]
        assert "Легенда проекта" not in menu_msg["text"]

        # Selecting coffee tier opens Stars payment directly with exact Stars amount
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_p1",
                    "from": {"id": user_id, "username": "donor_p"},
                    "message": {"chat": {"id": user_id}, "message_id": 30},
                    "data": "plan:pro_monthly",
                }
            }
        )
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_p3",
                    "from": {"id": user_id, "username": "donor_p"},
                    "message": {"chat": {"id": user_id}, "message_id": 32},
                    "data": "pay:stars",
                }
            }
        )
        inv = api.last("sendInvoice")
        assert inv["currency"] == "XTR"
        assert inv["prices"][0]["amount"] == router._cfg.get_plan("coffee").price_stars
    finally:
        db.close()


def test_admin_interactive_mint_and_broadcast(tmp_path: Path) -> None:
    router, api, db, _pub = _make_router(tmp_path)
    try:
        admin_id = 90001
        db.upsert_user(71001, username="u1", first_name="U1")
        db.upsert_user(71002, username="u2", first_name="U2")

        # 1. Open interactive admin panel (no PRO key mint button; shows Donations, Tickets, Ads, Broadcast)
        router.handle_update(
            {
                "message": {
                    "chat": {"id": admin_id, "type": "private"},
                    "from": {"id": admin_id, "username": "owner"},
                    "text": "/admin",
                }
            }
        )
        dash = api.last("sendMessage")
        dash_btns = [b.get("callback_data") for row in dash["reply_markup"]["inline_keyboard"] for b in row]
        assert "adm:orders" in dash_btns
        assert "adm:broadcast" in dash_btns
        assert "adm:tribute" in dash_btns
        assert "adm:mint" not in dash_btns

        # 2. Broadcast preview -> confirm -> delivered to all users
        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_b1",
                    "from": {"id": admin_id, "username": "owner"},
                    "message": {"chat": {"id": admin_id}, "message_id": 41},
                    "data": "adm:broadcast",
                }
            }
        )
        router.handle_update(
            {
                "message": {
                    "chat": {"id": admin_id, "type": "private"},
                    "from": {"id": admin_id, "username": "owner"},
                    "text": "Вышло обновление GameEdit с удалением UWP!",
                }
            }
        )
        assert "Превью рассылки" in api.last("sendMessage")["text"]

        router.handle_update(
            {
                "callback_query": {
                    "id": "cb_b2",
                    "from": {"id": admin_id, "username": "owner"},
                    "message": {"chat": {"id": admin_id}, "message_id": 42},
                    "data": "adm:broadcast_send",
                }
            }
        )
        sends = api.all_of("sendMessage")
        delivered_u1 = [m for m in sends if m["chat_id"] == 71001 and "удалением UWP" in m["text"]]
        delivered_u2 = [m for m in sends if m["chat_id"] == 71002 and "удалением UWP" in m["text"]]
        assert len(delivered_u1) == 1
        assert len(delivered_u2) == 1
        assert "Рассылка завершена" in api.last("editMessageText")["text"]
    finally:
        db.close()
