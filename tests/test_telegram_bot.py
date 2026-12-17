"""End-to-end tests for the GameEdit PRO Telegram Bot (Stars + SBP + optional YooKassa)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.core import ed25519
from app.core.licensing import LicenseError, LicenseManager, PRO_PUBLIC_KEY_HEX, verify_license_key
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


def test_standalone_bot_crypto_matches_desktop_app_licensing() -> None:
    assert EXPECTED_PUBLIC_KEY_HEX == PRO_PUBLIC_KEY_HEX

    seed, pub = ed25519.generate_keypair()
    assert public_key_from_seed(seed) == pub

    key = issue_pro_license_key(seed, plan="pro_yearly", email="Player.One@Gmail.com", days=365, license_id="TG-ABC123")
    claims = verify_license_key(key, public_key=pub, active_email="player.one@gmail.com")
    assert claims["plan"] == "pro_yearly"
    assert claims["bound_email"] == "player.one@gmail.com"
    assert claims["license_id"] == "TG-ABC123"
    assert claims["days_left"] == 365

    with pytest.raises(LicenseError):
        verify_license_key(key, public_key=pub, active_email="")
    with pytest.raises(LicenseError):
        verify_license_key(key, public_key=pub, active_email="hacker@gmail.com")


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
    router, api, db, pub = _make_router(tmp_path, enable_stars=True, sbp_details="")
    buyer_id = 555001

    try:
        # 1. Deep-link /start pro_yearly -> asks for Google email
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "sniper_pro", "first_name": "Alex"},
                    "text": "/start pro_yearly",
                }
            }
        )
        assert "Google email" in api.last("sendMessage")["text"]

        # 2. Gmail typo -> suggestion -> fix
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "sniper_pro"},
                    "text": "sniper@gmal.com",
                }
            }
        )
        assert "sniper@gmail.com" in api.last("sendMessage")["text"]

        router.handle_update(
            {
                "callback_query": {
                    "id": "cb-fix",
                    "from": {"id": buyer_id, "username": "sniper_pro"},
                    "message": {"chat": {"id": buyer_id}, "message_id": 2},
                    "data": "email:fix_typo",
                }
            }
        )
        confirm = api.last("editMessageText")
        assert "sniper@gmail.com" in confirm["text"]

        # 3. User clicks Telegram Stars -> sends XTR invoice with empty provider_token and whole Stars amount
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

        # 4. Tampered pre_checkout_query -> rejected; valid -> approved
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

        # 5. successful_payment -> auto-mints key bound to sniper@gmail.com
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
        minted_key = paid_order["license_key"]
        assert minted_key.startswith("GEPRO-")

        # Desktop LicenseManager accepts ONLY sniper@gmail.com
        lic_mgr = LicenseManager(data_dir=tmp_path / "client_app", public_key_hex=pub.hex())
        with pytest.raises(LicenseError):
            lic_mgr.activate(minted_key, active_email="other@gmail.com")
        status = lic_mgr.activate(minted_key, active_email="sniper@gmail.com")
        assert status["is_pro"] is True
        assert status["plan"] == "pro_yearly"

        # Admin got 1 sale notification with Stars amount
        admin_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == 90001]
        assert len(admin_msgs) == 1
        assert "300 ⭐" in admin_msgs[0]["text"]

        # Replay successful_payment -> idempotent (exact same key, no duplicate admin alert)
        router.handle_update(payment_update)
        assert db.get_order(order_id)["license_key"] == minted_key
        assert len([m for m in api.all_of("sendMessage") if m["chat_id"] == 90001]) == 1

        # /mykeys returns customer's key
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id},
                    "text": "/mykeys",
                }
            }
        )
        assert minted_key in api.last("sendMessage")["text"]
    finally:
        db.close()


def test_manual_sbp_transfer_with_receipt_forwarding_and_admin_approval(tmp_path: Path) -> None:
    router, api, db, pub = _make_router(tmp_path, enable_stars=True, sbp_details="+7 999 000-11-22 Сбер")
    buyer_id = 777001

    try:
        # 1. Start lifetime checkout & enter Google email
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "ru_gamer"},
                    "text": "/start pro_lifetime",
                }
            }
        )
        router.handle_update(
            {
                "message": {
                    "chat": {"id": buyer_id, "type": "private"},
                    "from": {"id": buyer_id, "username": "ru_gamer"},
                    "text": "rugamer@gmail.com",
                }
            }
        )

        # 2. Buyer selects SBP transfer -> sees bank details & order ID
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

        # 3. Buyer sends a screenshot photo of the bank receipt -> copied to admin + approve/reject buttons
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

        # 5. Real admin clicks Approve -> auto-mints lifetime key bound to rugamer@gmail.com and sends to buyer!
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
        claims = verify_license_key(paid["license_key"], public_key=pub, active_email="rugamer@gmail.com")
        assert claims["is_lifetime"] is True

        buyer_msgs = [m for m in api.all_of("sendMessage") if m["chat_id"] == buyer_id]
        assert paid["license_key"] in buyer_msgs[-1]["text"]

        # 6. Test rejection path on another pending SBP order
        o2 = db.create_order(
            telegram_id=buyer_id,
            username="ru_gamer",
            plan_id="pro_monthly",
            plan_name="GameEdit PRO — Месяц",
            days=30,
            amount_kopeks=5000,
            email="rugamer@gmail.com",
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
        assert "отклонён" in [m for m in api.all_of("sendMessage") if m["chat_id"] == buyer_id][-1]["text"]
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
        assert verify_license_key(key, public_key=pub, active_email="vip@gmail.com")["is_lifetime"] is True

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
