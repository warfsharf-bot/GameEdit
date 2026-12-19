"""Telegram update router and purchase workflow for GameEdit PRO.

Supports:
- Telegram Stars (`XTR`) — 100% automatic instant key delivery, no IP / self-employment needed.
- Manual SBP / Card transfer (`SBP_DETAILS`) — buyer sends receipt, owner approves in 1 click -> auto key mint.
- YooKassa Telegram Payments (`YOOKASSA_PROVIDER_TOKEN`, optional).
"""

from __future__ import annotations

import html
import json
import logging
import re
from typing import Any

from telegram_bot.config import BotConfig, PlanSpec
from telegram_bot.crypto import issue_pro_license_key
from telegram_bot.db import BotDatabase
from telegram_bot.tg_api import TelegramAPIError, TelegramBotAPI

logger = logging.getLogger("gameedit.bot")

EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.[a-zA-Z]{2,24}$")

COMMON_GMAIL_TYPOS: frozenset[str] = frozenset(
    {
        "gmal.com",
        "gmial.com",
        "gamil.com",
        "gnail.com",
        "gmaill.com",
        "gmail.con",
        "gmail.co",
        "gmail.ru",
        "gmail.cm",
        "gmali.com",
        "gimail.com",
        "googlemail.ru",
    }
)


def validate_email(raw: str) -> tuple[str, str | None]:
    """Validate an email string and return `(normalized_email, suggested_typo_fix)`."""
    cleaned = str(raw or "").strip().lower()
    if not cleaned or len(cleaned) > 254 or ".." in cleaned or not EMAIL_RE.match(cleaned):
        raise ValueError(
            "Похоже, это не похоже на корректный email. "
            "Пример: <code>player@gmail.com</code>"
        )
    local, domain = cleaned.rsplit("@", 1)
    if domain in COMMON_GMAIL_TYPOS:
        return cleaned, f"{local}@gmail.com"
    return cleaned, None


def _esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _format_order_amount(order: dict[str, Any]) -> str:
    currency = str(order.get("currency") or "RUB").upper()
    amount = int(order.get("amount_kopeks") or 0)
    if currency == "XTR":
        return f"{amount} ⭐"
    rub = amount // 100
    return f"{rub:,}".replace(",", " ") + " ₽"


class GameEditBotRouter:
    """Handles Telegram messages, inline callbacks, pre_checkout_query, and successful_payment."""

    def __init__(self, config: BotConfig, db: BotDatabase, api: TelegramBotAPI) -> None:
        self._cfg = config
        self._db = db
        self._api = api

    def is_admin(self, telegram_id: int) -> bool:
        return telegram_id in self._cfg.admin_ids

    # --- UI Builders ---

    def _plan_price_label(self, plan: PlanSpec) -> str:
        parts: list[str] = []
        if self._cfg.has_sbp or self._cfg.has_yookassa or self._cfg.has_tribute or self._cfg.has_lava:
            parts.append(plan.formatted_rub)
        if self._cfg.enable_stars:
            parts.append(plan.formatted_stars)
        return " / ".join(parts) if parts else plan.formatted_stars

    def _payment_methods_summary(self) -> str:
        methods: list[str] = []
        if self._cfg.has_tribute:
            methods.append("⚡ СБП / карта РФ через Tribute (автовыдача)")
        if self._cfg.has_lava:
            methods.append("💳 СБП / карта РФ через Lava.top (автовыдача)")
        if self._cfg.enable_stars:
            methods.append("⭐ Telegram Stars (автовыдача за 1 сек)")
        if self._cfg.has_sbp:
            methods.append("💸 перевод по СБП / карте (₽)")
        if self._cfg.has_yookassa:
            methods.append("💳 ЮKassa (карта / СБП)")
        return ", ".join(methods)

    def _main_menu_text(self) -> str:
        plan_lines = "\n".join(
            f"• {p.button_emoji} <b>{_esc(p.name)}</b> — <b>{_esc(self._plan_price_label(p))}</b> ({_esc(p.period_label)})"
            for p in self._cfg.plans
        )
        return (
            "🎮 <b>GameEdit PRO — официальный бот выдачи лицензий</b>\n\n"
            "Что открывает <b>PRO</b>:\n"
            "• ⚡ Авто-оптимизация <b>14 игр</b> в 1 клик с бэкапом и откатом\n"
            "• 🎯 Каталог <b>18 про-прицелов</b> (donk, ZywOo, s1mple, TenZ и др.)\n"
            "• 🛠 Игровые <b>Windows Tweaks</b> и точка восстановления\n"
            "• ♾ Безлимит профилей сенсы и прицелов (вместо 3 в Free)\n"
            "• 🚫 Полное отключение рекламы\n\n"
            "<i>Оверлей прицела уже бесплатен в Free-версии.</i>\n\n"
            "<b>Тарифы:</b>\n"
            f"{plan_lines}\n\n"
            f"💳 Оплата: {_esc(self._payment_methods_summary())}.\n"
            "🔑 Ключ привязывается к вашему Google-аккаунту из GameEdit.\n\n"
            "Выберите тариф ниже:"
        )

    def _main_menu_markup(self) -> dict[str, Any]:
        rows: list[list[dict[str, str]]] = []
        for p in self._cfg.plans:
            rows.append(
                [
                    {
                        "text": f"{p.button_emoji} {p.name.replace('GameEdit ', '')} — {self._plan_price_label(p)}",
                        "callback_data": f"plan:{p.id}",
                    }
                ]
            )
        rows.append(
            [
                {"text": "🔑 Мои ключи", "callback_data": "mykeys"},
                {"text": "📖 Как активировать", "callback_data": "help"},
                {"text": "📣 Реклама", "callback_data": "ads"},
            ]
        )
        return {"inline_keyboard": rows}

    def _help_text(self) -> str:
        support_line = (
            f"\n\n💬 Поддержка: {_esc(self._cfg.support_contact)}"
            if self._cfg.support_contact
            else ""
        )
        return (
            "📖 <b>Как активировать GameEdit PRO</b>\n\n"
            "1️⃣ Откройте приложение <b>GameEdit</b> на ПК.\n"
            "2️⃣ Войдите в тот самый <b>Google-аккаунт</b>, который указали при покупке "
            "(раздел <i>Настройки → Аккаунт Google</i>).\n"
            "3️⃣ Нажмите <b>«★ Перейти на PRO»</b> в левом меню (или в Настройках).\n"
            "4️⃣ Вставьте полученный ключ вида <code>GEPRO-...</code> и нажмите <b>«Активировать»</b>.\n\n"
            "💡 Потеряли ключ? Нажмите /mykeys — бот всегда хранит все ваши оплаченные ключи."
            f"{support_line}"
        )

    def _ads_contact_url(self) -> str | None:
        contact = self._cfg.ads_contact.strip()
        if not contact:
            return None
        low = contact.lower()
        if low.startswith(("http://", "https://")):
            return contact
        if low.startswith(("t.me/", "telegram.me/")):
            return f"https://{contact}"
        if contact.startswith("@") and " " not in contact:
            return f"https://t.me/{contact[1:]}"
        if "@" in contact and " " not in contact:
            return f"mailto:{contact}"
        return None

    def _ads_text(self) -> str:
        contact = self._cfg.ads_contact.strip()
        contact_line = (
            f"\n\n✉️ Связаться по рекламе: <b>{_esc(contact)}</b>"
            if contact
            else "\n\n✉️ Контакт для связи по рекламе скоро появится."
        )
        return (
            "📣 <b>Реклама в GameEdit</b>\n\n"
            "GameEdit — приложение для геймеров: конвертер чувствительности, "
            "хаб игр, прицелы и Windows-твики. В бесплатной версии показываются "
            "рекламные баннеры.\n\n"
            "Что можно разместить:\n"
            "• баннер в интерфейсе Free-версии приложения\n"
            "• свой заголовок, текст, кнопку и ссылку\n"
            "• цвет акцента под ваш бренд\n\n"
            "Чтобы обсудить размещение и условия, напишите нам."
            f"{contact_line}"
        )

    def _ads_markup(self) -> dict[str, Any]:
        rows: list[list[dict[str, str]]] = []
        url = self._ads_contact_url()
        if url:
            rows.append([{"text": "✉️ Написать по рекламе", "url": url}])
        rows.append([{"text": "⬅️ К тарифам", "callback_data": "menu"}])
        return {"inline_keyboard": rows}

    def _build_receipt_provider_data(self, order: dict[str, Any], plan: PlanSpec) -> str | None:
        if not self._cfg.send_receipt:
            return None
        amount_value = f"{int(order['amount_kopeks']) / 100:.2f}"
        receipt_payload = {
            "receipt": {
                "customer": {"email": order["email"]},
                "items": [
                    {
                        "description": f"Лицензия {plan.name} ({plan.period_label})",
                        "quantity": 1,
                        "amount": {"value": amount_value, "currency": "RUB"},
                        "vat_code": self._cfg.vat_code,
                        "payment_mode": "full_payment",
                        "payment_subject": "service",
                    }
                ],
                "tax_system_code": self._cfg.tax_system_code,
            }
        }
        return json.dumps(receipt_payload, ensure_ascii=False)

    # --- Top-level Dispatcher ---

    def handle_update(self, update: dict[str, Any]) -> None:
        if "pre_checkout_query" in update:
            self._handle_pre_checkout(update["pre_checkout_query"])
            return
        if "callback_query" in update:
            self._handle_callback(update["callback_query"])
            return
        msg = update.get("message")
        if isinstance(msg, dict):
            if "successful_payment" in msg:
                self._handle_successful_payment(msg)
                return
            self._handle_message(msg)

    # --- Message Handlers ---

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        if chat.get("type") not in {None, "private"}:
            return
        sender = msg.get("from") or {}
        tg_id = int(sender.get("id") or chat.get("id") or 0)
        chat_id = int(chat.get("id") or tg_id)
        if not tg_id or not chat_id:
            return

        username = str(sender.get("username") or "")
        first_name = str(sender.get("first_name") or "")
        user = self._db.upsert_user(tg_id, username=username, first_name=first_name)

        text = str(msg.get("text") or "").strip()

        # Receipt screenshot / document / confirmation text during manual SBP transfer
        if user.get("state") == "awaiting_sbp_receipt" and not text.startswith("/"):
            if msg.get("photo") or msg.get("document") or text:
                self._submit_sbp_receipt(chat_id, tg_id, user, msg)
                return

        if not text:
            return

        if text.startswith("/"):
            self._handle_command(chat_id, tg_id, user, text)
            return

        if user.get("state") == "awaiting_email":
            self._handle_email_input(chat_id, tg_id, user, text)
            return

        if user.get("state") == "awaiting_postpay_email":
            self._handle_postpay_email_input(chat_id, tg_id, user, text)
            return

        self._api.send_message(
            chat_id,
            "Выберите нужный тариф из меню ниже 👇",
            reply_markup=self._main_menu_markup(),
        )

    def _handle_command(self, chat_id: int, tg_id: int, user: dict[str, Any], text: str) -> None:
        parts = text.split(maxsplit=1)
        cmd = parts[0].split("@", 1)[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/start":
            self._db.update_user_state(tg_id, state="idle", pending_email="", pending_order_id="")
            if arg:
                cleaned_arg = arg.removeprefix("plan_").strip().lower()
                plan = self._cfg.get_plan(cleaned_arg)
                if plan is not None:
                    self._begin_plan_checkout(chat_id, tg_id, user, plan)
                    return
            self._api.send_message(
                chat_id,
                self._main_menu_text(),
                reply_markup=self._main_menu_markup(),
            )
            return

        if cmd in {"/buy", "/plans", "/pro"}:
            self._db.update_user_state(tg_id, state="idle", pending_email="", pending_order_id="")
            self._api.send_message(
                chat_id,
                self._main_menu_text(),
                reply_markup=self._main_menu_markup(),
            )
            return

        if cmd in {"/mykeys", "/keys"}:
            self._send_my_keys(chat_id, tg_id)
            return

        if cmd == "/claim":
            self._handle_claim_by_email(chat_id, tg_id, user, arg)
            return

        if cmd in {"/help", "/support"}:
            self._api.send_message(
                chat_id,
                self._help_text(),
                reply_markup={"inline_keyboard": [[{"text": "⬅️ К тарифам", "callback_data": "menu"}]]},
            )
            return

        if cmd == "/myid":
            self._api.send_message(
                chat_id,
                f"🆔 Ваш Telegram ID: <code>{tg_id}</code>",
            )
            return

        if cmd == "/admin":
            self._handle_admin_dashboard(chat_id, tg_id)
            return

        if cmd == "/mint":
            self._handle_admin_mint(chat_id, tg_id, arg)
            return

        if cmd == "/orders":
            self._handle_admin_orders(chat_id, tg_id)
            return

        if cmd == "/find":
            self._handle_admin_find(chat_id, tg_id, arg)
            return

        self._api.send_message(
            chat_id,
            "Неизвестная команда. Нажмите /start чтобы открыть меню тарифов GameEdit PRO.",
            reply_markup=self._main_menu_markup(),
        )

    # --- Callback Handlers ---

    def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = str(cb.get("id") or "")
        sender = cb.get("from") or {}
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        tg_id = int(sender.get("id") or 0)
        chat_id = int(chat.get("id") or tg_id)
        message_id = msg.get("message_id")
        data = str(cb.get("data") or "")

        if not tg_id or not chat_id:
            return

        user = self._db.upsert_user(
            tg_id,
            username=str(sender.get("username") or ""),
            first_name=str(sender.get("first_name") or ""),
        )

        # Admin SBP approval/rejection callbacks
        if data.startswith("adm_approve:") or data.startswith("adm_reject:"):
            self._handle_admin_sbp_decision(cb_id, chat_id, tg_id, message_id, data)
            return

        try:
            self._api.answer_callback_query(cb_id)
        except TelegramAPIError:
            pass

        if data == "menu":
            self._db.update_user_state(tg_id, state="idle", pending_email="", pending_order_id="")
            self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup())
            return

        if data == "help":
            self._send_or_edit(
                chat_id,
                message_id,
                self._help_text(),
                {"inline_keyboard": [[{"text": "⬅️ К тарифам", "callback_data": "menu"}]]},
            )
            return

        if data == "ads":
            self._send_or_edit(chat_id, message_id, self._ads_text(), self._ads_markup())
            return

        if data == "mykeys":
            self._send_my_keys(chat_id, tg_id)
            return

        if data.startswith("plan:"):
            plan_id = data.split(":", 1)[1]
            plan = self._cfg.get_plan(plan_id)
            if plan is None:
                self._api.send_message(chat_id, "Тариф не найден. Выберите из меню:", reply_markup=self._main_menu_markup())
                return
            self._begin_plan_checkout(chat_id, tg_id, user, plan, edit_message_id=message_id)
            return

        if data == "email:enter":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            if plan is None:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup())
                return
            self._db.update_user_state(tg_id, state="awaiting_email", selected_plan=plan.id, pending_email="")
            self._send_or_edit(
                chat_id,
                message_id,
                (
                    f"{plan.button_emoji} <b>{_esc(plan.name)}</b> — <b>{_esc(self._plan_price_label(plan))}</b>\n\n"
                    "📧 Отправьте ваш <b>Google email</b> (почту, через которую вы входите в GameEdit).\n"
                    "Пример: <code>player@gmail.com</code>\n\n"
                    "<i>Ключ будет криптографически привязан именно к этому Google-аккаунту.</i>"
                ),
                {"inline_keyboard": [[{"text": "⬅️ Выбрать другой тариф", "callback_data": "menu"}]]},
            )
            return

        if data == "email:use_saved":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            saved_email = str(user.get("email") or "").strip().lower()
            if plan is None or not saved_email:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup())
                return
            self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=saved_email)
            self._show_checkout_confirmation(chat_id, plan, saved_email, edit_message_id=message_id)
            return

        if data == "email:fix_typo":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            raw_pending = str(user.get("pending_email") or "")
            if plan is None or "@" not in raw_pending:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup())
                return
            fixed = f"{raw_pending.rsplit('@', 1)[0]}@gmail.com"
            self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=fixed)
            self._show_checkout_confirmation(chat_id, plan, fixed, edit_message_id=message_id)
            return

        if data == "email:keep_raw":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            raw_pending = str(user.get("pending_email") or "")
            if plan is None or "@" not in raw_pending:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup())
                return
            self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=raw_pending)
            self._show_checkout_confirmation(chat_id, plan, raw_pending, edit_message_id=message_id)
            return

        if data == "pay:stars":
            self._send_stars_invoice(chat_id, tg_id, user)
            return

        if data == "pay:sbp":
            self._start_sbp_transfer(chat_id, tg_id, user, edit_message_id=message_id)
            return

        if data == "sbp:paid":
            self._submit_sbp_receipt(chat_id, tg_id, user, None)
            return

        if data in {"pay:yookassa", "pay:send_invoice"}:
            self._send_yookassa_invoice(chat_id, tg_id, user)
            return

        if data == "pay:tribute":
            self._show_external_sbp_link(chat_id, tg_id, user, provider="tribute", edit_message_id=message_id)
            return

        if data == "pay:lava":
            self._show_external_sbp_link(chat_id, tg_id, user, provider="lava", edit_message_id=message_id)
            return

    def _send_or_edit(
        self,
        chat_id: int,
        message_id: int | None,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> None:
        if message_id is not None:
            try:
                self._api.edit_message_text(chat_id, int(message_id), text, reply_markup=reply_markup)
                return
            except TelegramAPIError:
                pass
        self._api.send_message(chat_id, text, reply_markup=reply_markup)

    # --- Checkout & Email Flow ---

    def _begin_plan_checkout(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        plan: PlanSpec,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        saved_email = str(user.get("email") or "").strip().lower()
        price_str = self._plan_price_label(plan)
        if saved_email:
            self._db.update_user_state(tg_id, state="choose_email", selected_plan=plan.id, pending_email=saved_email)
            text = (
                f"{plan.button_emoji} Выбран тариф: <b>{_esc(plan.name)}</b> ({_esc(plan.period_label)})\n"
                f"💰 Стоимость: <b>{_esc(price_str)}</b>\n\n"
                f"📧 Привязать ключ к вашему сохранённому Google email <code>{_esc(saved_email)}</code> "
                "или ввести другой?"
            )
            markup = {
                "inline_keyboard": [
                    [{"text": f"✅ Использовать {saved_email}", "callback_data": "email:use_saved"}],
                    [{"text": "✏️ Ввести другой Google email", "callback_data": "email:enter"}],
                    [{"text": "⬅️ Назад к тарифам", "callback_data": "menu"}],
                ]
            }
            self._send_or_edit(chat_id, edit_message_id, text, markup)
            return

        self._db.update_user_state(tg_id, state="awaiting_email", selected_plan=plan.id, pending_email="")
        text = (
            f"{plan.button_emoji} Выбран тариф: <b>{_esc(plan.name)}</b> ({_esc(plan.period_label)})\n"
            f"💰 Стоимость: <b>{_esc(price_str)}</b>\n\n"
            "📧 <b>Введите ваш Google email</b>, через который вы входите в GameEdit.\n"
            "Например: <code>player@gmail.com</code>\n\n"
            "⚠️ <i>Лицензионный ключ будет привязан именно к этому Google-аккаунту — проверьте почту на опечатки.</i>"
        )
        markup = {"inline_keyboard": [[{"text": "⬅️ Выбрать другой тариф", "callback_data": "menu"}]]}
        self._send_or_edit(chat_id, edit_message_id, text, markup)

    def _handle_email_input(self, chat_id: int, tg_id: int, user: dict[str, Any], raw_text: str) -> None:
        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        if plan is None:
            self._db.update_user_state(tg_id, state="idle")
            self._api.send_message(chat_id, self._main_menu_text(), reply_markup=self._main_menu_markup())
            return

        try:
            clean_email, suggestion = validate_email(raw_text)
        except ValueError as exc:
            self._api.send_message(
                chat_id,
                f"❌ {exc}\n\nОтправьте корректный Google email или нажмите «Назад».",
                reply_markup={"inline_keyboard": [[{"text": "⬅️ Назад к тарифам", "callback_data": "menu"}]]},
            )
            return

        if suggestion:
            self._db.update_user_state(tg_id, state="confirm_typo", pending_email=clean_email)
            self._api.send_message(
                chat_id,
                (
                    f"⚠️ Возможно, в адресе <code>{_esc(clean_email)}</code> есть опечатка.\n"
                    f"Вы имели в виду <code>{_esc(suggestion)}</code>?"
                ),
                reply_markup={
                    "inline_keyboard": [
                        [{"text": f"✅ Да, исправить на {suggestion}", "callback_data": "email:fix_typo"}],
                        [{"text": f"Оставить {clean_email}", "callback_data": "email:keep_raw"}],
                        [{"text": "✏️ Ввести заново", "callback_data": "email:enter"}],
                    ]
                },
            )
            return

        self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=clean_email)
        self._show_checkout_confirmation(chat_id, plan, clean_email)

    def _show_checkout_confirmation(
        self,
        chat_id: int,
        plan: PlanSpec,
        email: str,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        pay_buttons: list[list[dict[str, str]]] = []
        if self._cfg.get_tribute_url(plan.id):
            pay_buttons.append(
                [{"text": f"⚡ СБП / Карта РФ (Tribute) — {plan.formatted_rub}", "callback_data": "pay:tribute"}]
            )
        if self._cfg.get_lava_url(plan.id):
            pay_buttons.append(
                [{"text": f"💳 СБП / Карта РФ (Lava.top) — {plan.formatted_rub}", "callback_data": "pay:lava"}]
            )
        if self._cfg.enable_stars:
            pay_buttons.append(
                [{"text": f"⭐ Оплатить {plan.formatted_stars} (автовыдача сразу)", "callback_data": "pay:stars"}]
            )
        if self._cfg.has_sbp:
            pay_buttons.append(
                [{"text": f"💸 Перевод по СБП / карте — {plan.formatted_rub}", "callback_data": "pay:sbp"}]
            )
        if self._cfg.has_yookassa:
            pay_buttons.append(
                [{"text": f"💳 Оплатить через ЮKassa — {plan.formatted_rub}", "callback_data": "pay:yookassa"}]
            )
        pay_buttons.append([{"text": "✏️ Изменить email", "callback_data": "email:enter"}])
        pay_buttons.append([{"text": "⬅️ Выбрать другой тариф", "callback_data": "menu"}])

        text = (
            "🧾 <b>Проверьте данные и выберите способ оплаты</b>\n\n"
            f"• Тариф: <b>{_esc(plan.name)}</b> ({_esc(plan.period_label)})\n"
            f"• Google-аккаунт: <code>{_esc(email)}</code>\n\n"
            "⚠️ <i>Убедитесь, что email указан верно — ключ активируется только в этом Google-аккаунте GameEdit.</i>"
        )
        self._send_or_edit(chat_id, edit_message_id, text, {"inline_keyboard": pay_buttons})

    def _show_external_sbp_link(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        *,
        provider: str,
        edit_message_id: int | None = None,
    ) -> None:
        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
        if plan is None or not email or "@" not in email:
            self._send_or_edit(chat_id, edit_message_id, self._main_menu_text(), self._main_menu_markup())
            return

        url = self._cfg.get_tribute_url(plan.id) if provider == "tribute" else self._cfg.get_lava_url(plan.id)
        if not url:
            self._api.send_message(chat_id, "Этот способ оплаты временно недоступен.", reply_markup=self._main_menu_markup())
            return

        # Persist email on user so the incoming webhook immediately knows which Google email to bind!
        self._db.update_user_state(
            tg_id,
            state="awaiting_payment",
            selected_plan=plan.id,
            email=email,
            pending_email=email,
        )

        if provider == "tribute":
            title = "⚡ <b>Автоматическая оплата по СБП / карте (Tribute)</b>"
            note = (
                "Нажмите кнопку ниже для оплаты в Telegram через <b>Tribute</b> (СБП или карта РФ).\n"
                "Сразу после оплаты бот <b>автоматически пришлёт ключ</b>, привязанный к "
                f"<code>{_esc(email)}</code>."
            )
            btn_label = f"⚡ Оплатить {plan.formatted_rub} в Tribute"
        else:
            sep = "&" if "?" in url else "?"
            if "utm_content=" not in url:
                url = f"{url}{sep}utm_content=tg_{tg_id}"
            title = "💳 <b>Автоматическая оплата по СБП / карте (Lava.top)</b>"
            note = (
                "Перейдите по кнопке ниже и укажите при оплате этот же Google email "
                f"(<code>{_esc(email)}</code>).\n"
                "Сразу после подтверждения СБП бот <b>автоматически пришлёт PRO-ключ</b> прямо сюда "
                "(или вы сможете забрать его командой <code>/claim "
                f"{_esc(email)}</code>)."
            )
            btn_label = f"💳 Оплатить {plan.formatted_rub} по СБП (Lava.top)"

        text = (
            f"{title}\n\n"
            f"• Тариф: <b>{_esc(plan.name)}</b> ({_esc(plan.period_label)})\n"
            f"• Сумма: <b>{_esc(plan.formatted_rub)}</b>\n"
            f"• Google-аккаунт: <code>{_esc(email)}</code>\n\n"
            f"{note}"
        )
        markup = {
            "inline_keyboard": [
                [{"text": btn_label, "url": url}],
                [{"text": "🔑 Проверить мои ключи", "callback_data": "mykeys"}],
                [{"text": "⬅️ Выбрать другой способ оплаты", "callback_data": "email:use_saved"}],
            ]
        }
        self._send_or_edit(chat_id, edit_message_id, text, markup)

    def _handle_postpay_email_input(self, chat_id: int, tg_id: int, user: dict[str, Any], raw_text: str) -> None:
        order_id = str(user.get("pending_order_id") or "").strip()
        order = self._db.get_order(order_id) if order_id else self._db.get_latest_awaiting_email_order(tg_id)
        if (
            order is None
            or order.get("status") != "paid_awaiting_email"
            or int(order.get("telegram_id") or 0) != tg_id
        ):
            self._db.update_user_state(tg_id, state="idle", pending_order_id="")
            self._api.send_message(chat_id, self._main_menu_text(), reply_markup=self._main_menu_markup())
            return

        try:
            clean_email, _suggestion = validate_email(raw_text)
        except ValueError as exc:
            self._api.send_message(
                chat_id,
                f"❌ {exc}\n\nОтправьте корректный Google email из GameEdit, чтобы получить ваш оплаченный PRO-ключ.",
            )
            return

        short_suffix = order["order_id"].rsplit("-", 1)[-1]
        key = issue_pro_license_key(
            self._cfg.private_seed,
            plan=order["plan_id"],
            email=clean_email,
            days=order["days"],
            license_id=f"TRB-{short_suffix}",
        )
        paid_order, newly_paid = self._db.bind_email_and_mark_paid(
            order["order_id"],
            email=clean_email,
            license_key=key,
        )
        self._db.update_user_state(
            tg_id,
            state="idle",
            email=clean_email,
            pending_email="",
            pending_order_id="",
        )
        self._send_paid_key_to_buyer(paid_order)
        if newly_paid:
            self._notify_admins_about_sale(paid_order)

    def _handle_claim_by_email(self, chat_id: int, tg_id: int, user: dict[str, Any], raw_arg: str) -> None:
        parts = raw_arg.strip().split()
        raw_email = parts[0] if parts else str(user.get("email") or "").strip()
        proof_id = parts[1].strip() if len(parts) >= 2 else ""
        if not raw_email:
            self._api.send_message(
                chat_id,
                "Использование: <code>/claim player@gmail.com ID_ЗАКАЗА</code>\n"
                "Укажите Google email и номер заказа/инвойса (Contract ID из чека Lava.top).",
            )
            return
        try:
            clean_email, _ = validate_email(raw_email)
        except ValueError as exc:
            self._api.send_message(chat_id, f"❌ {exc}")
            return

        attached = 0
        if proof_id:
            attached = self._db.attach_orders_by_email(
                clean_email,
                tg_id,
                username=str(user.get("username") or ""),
                proof_id=proof_id,
            )

        orders = self._db.list_paid_orders_by_email(clean_email, telegram_id=tg_id, limit=10)
        if not orders:
            hint = (
                "Если вы оплатили через сайт/Lava.top, укажите также номер заказа из чека:\n"
                f"<code>/claim {_esc(clean_email)} ID_ЗАКАЗА</code>"
                if not proof_id
                else "Проверьте правильность email и номера заказа (Contract ID из письма Lava.top)."
            )
            self._api.send_message(
                chat_id,
                f"Оплаченных лицензий для <code>{_esc(clean_email)}</code>, привязанных к вашему аккаунту, не найдено.\n"
                f"{hint}",
                reply_markup=self._main_menu_markup(),
            )
            return

        if attached > 0:
            self._db.update_user_state(tg_id, email=clean_email)
        blocks: list[str] = [f"🔑 <b>Найденные ключи для <code>{_esc(clean_email)}</code></b>\n"]
        for idx, o in enumerate(orders, start=1):
            date_short = str(o.get("paid_at") or o.get("created_at") or "")[:10]
            blocks.append(
                f"<b>{idx}. {_esc(o['plan_name'])}</b> ({_esc(date_short)})\n"
                f"<code>{_esc(o['license_key'])}</code>"
            )
        self._api.send_message(
            chat_id,
            "\n\n".join(blocks),
            reply_markup={"inline_keyboard": [[{"text": "⬅️ К тарифам", "callback_data": "menu"}]]},
        )

    # --- Payment Method 1: Telegram Stars (XTR, 100% Automatic) ---

    def _send_stars_invoice(self, chat_id: int, tg_id: int, user: dict[str, Any]) -> None:
        if not self._cfg.enable_stars:
            self._api.send_message(chat_id, "Оплата Telegram Stars сейчас отключена.", reply_markup=self._main_menu_markup())
            return

        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
        if plan is None or not email or "@" not in email:
            self._api.send_message(
                chat_id,
                "Сессия оформления устарела. Выберите тариф заново:",
                reply_markup=self._main_menu_markup(),
            )
            return

        order = self._db.create_order(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            plan_id=plan.id,
            plan_name=plan.name,
            days=plan.days,
            amount_kopeks=plan.price_stars,  # XTR uses whole Stars (no kopeks)
            email=email,
            currency="XTR",
            payment_method="stars",
        )
        self._db.update_user_state(
            tg_id,
            state="awaiting_payment",
            email=email,
            pending_email=email,
            pending_order_id=order["order_id"],
        )

        invoice_markup = {
            "inline_keyboard": [
                [{"text": f"⭐ Оплатить {plan.formatted_stars}", "pay": True}],
                [{"text": "⬅️ Изменить тариф или email", "callback_data": "menu"}],
            ]
        }
        try:
            self._api.send_invoice(
                chat_id=chat_id,
                title=plan.name,
                description=f"{plan.description}\nПривязка к Google-аккаунту: {email}",
                payload=order["order_id"],
                provider_token="",  # Empty string required for Telegram Stars (XTR)
                currency="XTR",
                prices=[{"label": f"{plan.name} ({plan.period_label})", "amount": plan.price_stars}],
                start_parameter=plan.id,
                reply_markup=invoice_markup,
            )
        except TelegramAPIError as exc:
            logger.error("sendInvoice (Stars) failed for order %s: %s", order["order_id"], exc)
            self._api.send_message(
                chat_id,
                (
                    "⚠️ Не удалось выставить счёт в Telegram Stars. Попробуйте снова через минуту"
                    + (f" или напишите в поддержку: {_esc(self._cfg.support_contact)}" if self._cfg.support_contact else ".")
                ),
                reply_markup=self._main_menu_markup(),
            )

    # --- Payment Method 2: Manual SBP / Card Transfer + Admin 1-Click Approval ---

    def _start_sbp_transfer(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self._cfg.has_sbp:
            self._api.send_message(chat_id, "Оплата по СБП сейчас не настроена.", reply_markup=self._main_menu_markup())
            return

        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
        if plan is None or not email or "@" not in email:
            self._send_or_edit(chat_id, edit_message_id, self._main_menu_text(), self._main_menu_markup())
            return

        order = self._db.create_order(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            plan_id=plan.id,
            plan_name=plan.name,
            days=plan.days,
            amount_kopeks=plan.amount_kopeks,
            email=email,
            currency="RUB",
            payment_method="sbp",
        )
        self._db.update_user_state(
            tg_id,
            state="awaiting_sbp_receipt",
            email=email,
            pending_email=email,
            pending_order_id=order["order_id"],
        )

        text = (
            "💸 <b>Оплата переводом (СБП / карта)</b>\n\n"
            f"• Заказ: <code>{_esc(order['order_id'])}</code>\n"
            f"• Тариф: <b>{_esc(plan.name)}</b> ({_esc(plan.period_label)})\n"
            f"• Google-аккаунт: <code>{_esc(email)}</code>\n"
            f"• Сумма к переводу: <b>{_esc(plan.formatted_rub)}</b>\n\n"
            f"🏦 <b>Реквизиты:</b>\n<code>{_esc(self._cfg.sbp_details)}</code>\n\n"
            "📸 <b>После перевода отправьте сюда скриншот чека</b> (или нажмите кнопку ниже) — "
            "владелец проверит перевод, и бот автоматически пришлёт ваш PRO-ключ."
        )
        markup = {
            "inline_keyboard": [
                [{"text": "✅ Я перевёл — отправить на проверку", "callback_data": "sbp:paid"}],
                [{"text": "⬅️ Отменить и вернуться к тарифам", "callback_data": "menu"}],
            ]
        }
        self._send_or_edit(chat_id, edit_message_id, text, markup)

    def _submit_sbp_receipt(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        receipt_msg: dict[str, Any] | None,
    ) -> None:
        order_id = str(user.get("pending_order_id") or "").strip()
        order = self._db.get_order(order_id) if order_id else None
        if order is None or order["status"] not in {"pending", "awaiting_approval"}:
            self._db.update_user_state(tg_id, state="idle", pending_order_id="")
            self._api.send_message(
                chat_id,
                "Активный заказ на перевод не найден. Оформите заказ заново через /start.",
                reply_markup=self._main_menu_markup(),
            )
            return

        self._db.update_order_status(order["order_id"], "awaiting_approval")
        self._db.update_user_state(tg_id, state="idle", pending_order_id="")

        self._api.send_message(
            chat_id,
            (
                "⏳ <b>Заявка отправлена на проверку!</b>\n\n"
                f"• Заказ: <code>{_esc(order['order_id'])}</code>\n"
                f"• Тариф: <b>{_esc(order['plan_name'])}</b> ({_esc(_format_order_amount(order))})\n"
                f"• Google email: <code>{_esc(order['email'])}</code>\n\n"
                "Как только владелец подтвердит поступление перевода, бот <b>автоматически пришлёт вам PRO-ключ</b> прямо в этот чат."
            ),
            reply_markup={"inline_keyboard": [[{"text": "🏠 В главное меню", "callback_data": "menu"}]]},
        )

        # Forward receipt (if sent) + Approve/Reject card to all admins
        user_ref = f"@{order['username']}" if order.get("username") else f"id:{order['telegram_id']}"
        admin_text = (
            "💸 <b>Новый перевод СБП на проверку!</b>\n\n"
            f"• Заказ: <code>{_esc(order['order_id'])}</code>\n"
            f"• Тариф: <b>{_esc(order['plan_name'])}</b>\n"
            f"• Сумма: <b>{_esc(_format_order_amount(order))}</b>\n"
            f"• Google email: <code>{_esc(order['email'])}</code>\n"
            f"• Покупатель: {_esc(user_ref)} (<code>{order['telegram_id']}</code>)\n\n"
            "Проверьте поступление в банке и нажмите кнопку:"
        )
        admin_markup = {
            "inline_keyboard": [
                [{"text": "✅ Подтвердить и выдать ключ", "callback_data": f"adm_approve:{order['order_id']}"}],
                [{"text": "❌ Отклонить перевод", "callback_data": f"adm_reject:{order['order_id']}"}],
            ]
        }
        for admin_id in self._cfg.admin_ids:
            try:
                if receipt_msg and receipt_msg.get("message_id"):
                    self._api.copy_message(
                        admin_id,
                        chat_id,
                        int(receipt_msg["message_id"]),
                        caption=f"📎 Чек по заказу <code>{_esc(order['order_id'])}</code> от {_esc(user_ref)}",
                    )
                self._api.send_message(admin_id, admin_text, reply_markup=admin_markup)
            except TelegramAPIError as exc:
                logger.warning("Failed to forward SBP order %s to admin %s: %s", order["order_id"], admin_id, exc)

    def _handle_admin_sbp_decision(
        self,
        cb_id: str,
        chat_id: int,
        tg_id: int,
        message_id: int | None,
        data: str,
    ) -> None:
        if not self.is_admin(tg_id):
            try:
                self._api.answer_callback_query(cb_id, text="Только для администратора", show_alert=True)
            except TelegramAPIError:
                pass
            return

        action, order_id = data.split(":", 1)
        order = self._db.get_order(order_id)
        if order is None:
            try:
                self._api.answer_callback_query(cb_id, text="Заказ не найден", show_alert=True)
            except TelegramAPIError:
                pass
            return

        if order["status"] == "paid":
            try:
                self._api.answer_callback_query(cb_id, text="Заказ уже подтверждён ранее")
            except TelegramAPIError:
                pass
            return

        if action == "adm_approve":
            paid_order, newly_paid = self._fulfill_order(
                order,
                tg_charge_id=f"sbp_admin_{tg_id}",
                prov_charge_id="manual_sbp",
            )
            try:
                self._api.answer_callback_query(cb_id, text="Ключ сгенерирован и отправлен покупателю!")
            except TelegramAPIError:
                pass
            if newly_paid:
                self._send_paid_key_to_buyer(paid_order)
            self._send_or_edit(
                chat_id,
                message_id,
                (
                    f"✅ <b>Одобрено! Ключ выдан покупателю.</b>\n\n"
                    f"• Заказ: <code>{_esc(paid_order['order_id'])}</code>\n"
                    f"• Тариф: <b>{_esc(paid_order['plan_name'])}</b> ({_esc(_format_order_amount(paid_order))})\n"
                    f"• Google email: <code>{_esc(paid_order['email'])}</code>\n"
                    f"• Ключ: <code>{_esc(paid_order['license_key'])}</code>"
                ),
            )
            return

        # Reject
        self._db.update_order_status(order_id, "rejected")
        try:
            self._api.answer_callback_query(cb_id, text="Заказ отклонён")
        except TelegramAPIError:
            pass
        support_hint = (
            f"\nЕсли вы действительно перевели деньги, напишите в поддержку: {_esc(self._cfg.support_contact)}"
            if self._cfg.support_contact
            else ""
        )
        try:
            self._api.send_message(
                int(order["telegram_id"]),
                (
                    f"❌ <b>Заказ <code>{_esc(order['order_id'])}</code> отклонён</b> — "
                    f"перевод на сумму {_esc(_format_order_amount(order))} не найден.{support_hint}"
                ),
                reply_markup={"inline_keyboard": [[{"text": "🏠 К тарифам", "callback_data": "menu"}]]},
            )
        except TelegramAPIError as exc:
            logger.warning("Failed to notify buyer %s about rejection: %s", order["telegram_id"], exc)

        self._send_or_edit(
            chat_id,
            message_id,
            (
                f"❌ <b>Заказ отклонён</b>\n\n"
                f"• Заказ: <code>{_esc(order['order_id'])}</code>\n"
                f"• Google email: <code>{_esc(order['email'])}</code>\n"
                f"• Сумма: {_esc(_format_order_amount(order))}"
            ),
        )

    # --- Payment Method 3: YooKassa Telegram Payments (Optional) ---

    def _send_yookassa_invoice(self, chat_id: int, tg_id: int, user: dict[str, Any]) -> None:
        if not self._cfg.has_yookassa:
            self._api.send_message(chat_id, "Оплата через ЮKassa не настроена.", reply_markup=self._main_menu_markup())
            return

        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
        if plan is None or not email or "@" not in email:
            self._api.send_message(
                chat_id,
                "Сессия оформления устарела. Выберите тариф заново:",
                reply_markup=self._main_menu_markup(),
            )
            return

        order = self._db.create_order(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            plan_id=plan.id,
            plan_name=plan.name,
            days=plan.days,
            amount_kopeks=plan.amount_kopeks,
            email=email,
            currency="RUB",
            payment_method="yookassa",
        )
        self._db.update_user_state(
            tg_id,
            state="awaiting_payment",
            email=email,
            pending_email=email,
            pending_order_id=order["order_id"],
        )

        provider_data = self._build_receipt_provider_data(order, plan)
        invoice_markup = {
            "inline_keyboard": [
                [{"text": f"💳 Оплатить {plan.formatted_rub}", "pay": True}],
                [{"text": "⬅️ Изменить тариф или email", "callback_data": "menu"}],
            ]
        }
        try:
            self._api.send_invoice(
                chat_id=chat_id,
                title=plan.name,
                description=f"{plan.description}\nПривязка к Google-аккаунту: {email}",
                payload=order["order_id"],
                provider_token=self._cfg.yookassa_provider_token,
                currency="RUB",
                prices=[{"label": f"{plan.name} ({plan.period_label})", "amount": plan.amount_kopeks}],
                start_parameter=plan.id,
                provider_data=provider_data,
                need_email=False,
                send_email_to_provider=False,
                reply_markup=invoice_markup,
            )
        except TelegramAPIError as exc:
            logger.error("sendInvoice (YooKassa) failed for order %s: %s", order["order_id"], exc)
            self._api.send_message(
                chat_id,
                (
                    "⚠️ Не удалось выставить счёт на оплату. Попробуйте снова через минуту"
                    + (f" или напишите в поддержку: {_esc(self._cfg.support_contact)}" if self._cfg.support_contact else ".")
                ),
                reply_markup=self._main_menu_markup(),
            )

    # --- Telegram Payments Callbacks (Stars XTR & YooKassa RUB) ---

    def _handle_pre_checkout(self, query: dict[str, Any]) -> None:
        query_id = str(query.get("id") or "")
        order_id = str(query.get("invoice_payload") or "")
        currency = str(query.get("currency") or "")
        total_amount = int(query.get("total_amount") or 0)

        order = self._db.get_order(order_id)
        if order is None:
            self._api.answer_pre_checkout_query(
                query_id,
                ok=False,
                error_message="Заказ не найден. Пожалуйста, оформите покупку заново через /start.",
            )
            return

        if order["status"] == "paid":
            self._api.answer_pre_checkout_query(
                query_id,
                ok=False,
                error_message="Этот заказ уже оплачен! Посмотрите ваш ключ в /mykeys.",
            )
            return

        if currency != order["currency"] or total_amount != int(order["amount_kopeks"]):
            self._api.answer_pre_checkout_query(
                query_id,
                ok=False,
                error_message="Сумма или валюта заказа изменилась. Пожалуйста, сформируйте новый счёт через /start.",
            )
            return

        self._api.answer_pre_checkout_query(query_id, ok=True)

    def _fulfill_order(
        self,
        order: dict[str, Any],
        *,
        tg_charge_id: str,
        prov_charge_id: str,
    ) -> tuple[dict[str, Any], bool]:
        short_suffix = order["order_id"].rsplit("-", 1)[-1]
        candidate_key = issue_pro_license_key(
            self._cfg.private_seed,
            plan=order["plan_id"],
            email=order["email"],
            days=order["days"],
            license_id=f"TG-{short_suffix}",
        )
        paid_order, newly_paid = self._db.mark_order_paid(
            order["order_id"],
            license_key=candidate_key,
            telegram_payment_charge_id=tg_charge_id,
            provider_payment_charge_id=prov_charge_id,
        )
        self._db.update_user_state(
            int(order["telegram_id"]),
            state="idle",
            email=paid_order["email"],
            pending_email="",
            pending_order_id="",
        )
        return paid_order, newly_paid

    def _send_paid_key_to_buyer(self, paid_order: dict[str, Any]) -> None:
        period_info = (
            "Навсегда (пожизненная)"
            if paid_order["days"] is None
            else f"{paid_order['days']} дн."
        )
        self._api.send_message(
            int(paid_order["telegram_id"]),
            (
                "🎉 <b>Оплата прошла успешно! Спасибо за покупку GameEdit PRO!</b>\n\n"
                f"📦 Тариф: <b>{_esc(paid_order['plan_name'])}</b> ({_esc(period_info)})\n"
                f"📧 Привязан к Google-аккаунту: <code>{_esc(paid_order['email'])}</code>\n"
                f"🧾 Номер заказа: <code>{_esc(paid_order['order_id'])}</code>\n\n"
                "🔑 <b>Ваш лицензионный ключ</b> (нажмите, чтобы скопировать):\n"
                f"<code>{_esc(paid_order['license_key'])}</code>\n\n"
                "<b>Как активировать:</b>\n"
                f"1. Откройте GameEdit и войдите в Google-аккаунт <code>{_esc(paid_order['email'])}</code>.\n"
                "2. Нажмите «★ Перейти на PRO» → вставьте ключ → «Активировать».\n\n"
                "💡 Ключ также сохранён в разделе /mykeys."
            ),
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🔑 Мои ключи", "callback_data": "mykeys"}],
                    [{"text": "🏠 В главное меню", "callback_data": "menu"}],
                ]
            },
        )

    def _handle_successful_payment(self, msg: dict[str, Any]) -> None:
        chat_id = int((msg.get("chat") or {}).get("id") or 0)
        sender = msg.get("from") or {}
        tg_id = int(sender.get("id") or chat_id)
        payment = msg.get("successful_payment") or {}

        order_id = str(payment.get("invoice_payload") or "")
        tg_charge_id = str(payment.get("telegram_payment_charge_id") or "")
        prov_charge_id = str(payment.get("provider_payment_charge_id") or "")

        order = self._db.get_order(order_id)
        if order is None:
            logger.error("CRITICAL: successful_payment for unknown order_id=%s tg_id=%s", order_id, tg_id)
            self._api.send_message(
                chat_id,
                (
                    "⚠️ Оплата прошла, но заказ не найден в базе. "
                    f"Сохраните ID платежа <code>{_esc(tg_charge_id)}</code> и обратитесь в поддержку"
                    + (f" ({_esc(self._cfg.support_contact)})" if self._cfg.support_contact else "")
                    + "."
                ),
            )
            return

        pay_currency = str(payment.get("currency") or "").upper()
        pay_amount = int(payment.get("total_amount") or 0)
        if pay_currency != str(order.get("currency") or "").upper() or pay_amount != int(order.get("amount_kopeks") or 0):
            logger.error(
                "CRITICAL: successful_payment mismatch for order_id=%s got=(%s,%s) expected=(%s,%s)",
                order_id,
                pay_currency,
                pay_amount,
                order.get("currency"),
                order.get("amount_kopeks"),
            )
            self._api.send_message(
                chat_id,
                "⚠️ Сумма или валюта платежа не совпала с заказом. Обратитесь в поддержку.",
            )
            return

        paid_order, newly_paid = self._fulfill_order(
            order,
            tg_charge_id=tg_charge_id,
            prov_charge_id=prov_charge_id,
        )
        self._send_paid_key_to_buyer(paid_order)

        if newly_paid:
            self._notify_admins_about_sale(paid_order)

    def _notify_admins_about_sale(self, order: dict[str, Any]) -> None:
        if not self._cfg.admin_ids:
            return
        user_ref = f"@{order['username']}" if order.get("username") else f"id:{order['telegram_id']}"
        text = (
            "💰 <b>Новая продажа GameEdit PRO!</b>\n\n"
            f"• Тариф: <b>{_esc(order['plan_name'])}</b>\n"
            f"• Сумма: <b>{_esc(_format_order_amount(order))}</b> ({_esc(order.get('payment_method', ''))})\n"
            f"• Email: <code>{_esc(order['email'])}</code>\n"
            f"• Покупатель: {_esc(user_ref)} (<code>{order['telegram_id']}</code>)\n"
            f"• Заказ: <code>{_esc(order['order_id'])}</code>"
        )
        for admin_id in self._cfg.admin_ids:
            try:
                self._api.send_message(admin_id, text)
            except TelegramAPIError as exc:
                logger.warning("Failed to notify admin %s: %s", admin_id, exc)

    # --- Customer Keys History ---

    def _send_my_keys(self, chat_id: int, tg_id: int) -> None:
        orders = self._db.list_user_paid_orders(tg_id, limit=10)
        if not orders:
            self._api.send_message(
                chat_id,
                "У вас пока нет оплаченных лицензий GameEdit PRO.\nВыберите тариф ниже 👇",
                reply_markup=self._main_menu_markup(),
            )
            return

        blocks: list[str] = ["🔑 <b>Ваши ключи GameEdit PRO</b>\n"]
        for idx, o in enumerate(orders, start=1):
            date_short = str(o.get("paid_at") or o.get("created_at") or "")[:10]
            blocks.append(
                f"<b>{idx}. {_esc(o['plan_name'])}</b> ({_esc(date_short)})\n"
                f"📧 Google: <code>{_esc(o['email'])}</code>\n"
                f"<code>{_esc(o['license_key'])}</code>"
            )
        self._api.send_message(
            chat_id,
            "\n\n".join(blocks),
            reply_markup={"inline_keyboard": [[{"text": "⬅️ К тарифам", "callback_data": "menu"}]]},
        )

    # --- Owner Admin Commands ---

    def _deny_non_admin(self, chat_id: int) -> None:
        self._api.send_message(chat_id, "⛔ Эта команда доступна только администратору бота.")

    def _handle_admin_dashboard(self, chat_id: int, tg_id: int) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        stats = self._db.get_stats()
        plan_lines = []
        for plan in self._cfg.plans:
            pstat = stats["by_plan"].get(plan.id, {"count": 0, "revenue_rub": 0, "revenue_stars": 0})
            rev_parts = []
            if pstat["revenue_rub"]:
                rev_parts.append(f"{pstat['revenue_rub']:,} ₽".replace(",", " "))
            if pstat["revenue_stars"]:
                rev_parts.append(f"{pstat['revenue_stars']} ⭐")
            rev_str = " + ".join(rev_parts) if rev_parts else "0"
            plan_lines.append(f"• {_esc(plan.name)}: <b>{pstat['count']}</b> шт. ({rev_str})")
        revenue_rub_fmt = f"{stats['revenue_rub']:,}".replace(",", " ")
        pending_line = (
            f"\n⏳ Ожидают проверки СБП: <b>{stats['pending_approvals']}</b>"
            if stats.get("pending_approvals")
            else ""
        )
        self._api.send_message(
            chat_id,
            (
                "🛡 <b>Админ-панель GameEdit PRO Bot</b>\n\n"
                f"👥 Пользователей: <b>{stats['users_count']}</b>\n"
                f"🧾 Оплаченных/выданных заказов: <b>{stats['paid_orders']}</b>{pending_line}\n"
                f"💰 Выручка: <b>{revenue_rub_fmt} ₽</b> + <b>{stats['revenue_stars']} ⭐</b>\n\n"
                "<b>По тарифам:</b>\n"
                + "\n".join(plan_lines)
                + "\n\n<b>Команды владельца:</b>\n"
                "• <code>/mint monthly user@gmail.com</code> — выдать ключ вручную\n"
                "• <code>/mint yearly user@gmail.com</code>\n"
                "• <code>/mint lifetime user@gmail.com</code>\n"
                "• <code>/orders</code> — последние 10 продаж\n"
                "• <code>/find email_или_id</code> — поиск заказов клиента"
            ),
        )

    def _handle_admin_mint(self, chat_id: int, tg_id: int, arg: str) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        tokens = arg.split()
        if len(tokens) < 2:
            self._api.send_message(
                chat_id,
                "Использование: <code>/mint &lt;monthly|yearly|lifetime&gt; &lt;google_email&gt;</code>",
            )
            return
        plan = self._cfg.get_plan(tokens[0])
        if plan is None:
            self._api.send_message(chat_id, "❌ Неизвестный тариф. Используйте: monthly, yearly или lifetime.")
            return
        try:
            clean_email, _ = validate_email(tokens[1])
        except ValueError as exc:
            self._api.send_message(chat_id, f"❌ {exc}")
            return

        key = issue_pro_license_key(
            self._cfg.private_seed,
            plan=plan.id,
            email=clean_email,
            days=plan.days,
        )
        order = self._db.create_order(
            telegram_id=tg_id,
            username="admin_mint",
            plan_id=plan.id,
            plan_name=f"{plan.name} (Admin)",
            days=plan.days,
            amount_kopeks=0,
            email=clean_email,
            currency="RUB",
            payment_method="admin",
            status="paid",
            license_key=key,
        )
        self._api.send_message(
            chat_id,
            (
                "✅ <b>Ключ выдан вручную</b>\n\n"
                f"• Тариф: <b>{_esc(plan.name)}</b> ({_esc(plan.period_label)})\n"
                f"• Google email: <code>{_esc(clean_email)}</code>\n"
                f"• Заказ: <code>{_esc(order['order_id'])}</code>\n\n"
                f"<code>{_esc(key)}</code>"
            ),
        )

    def _handle_admin_orders(self, chat_id: int, tg_id: int) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        orders = self._db.list_recent_paid_orders(limit=10)
        if not orders:
            self._api.send_message(chat_id, "Оплаченных заказов пока нет.")
            return
        lines = ["🧾 <b>Последние 10 заказов</b>\n"]
        for o in orders:
            date_s = str(o.get("paid_at") or o.get("created_at") or "")[:16].replace("T", " ")
            lines.append(
                f"• <code>{_esc(o['order_id'])}</code> | <b>{_esc(_format_order_amount(o))}</b>\n"
                f"  {_esc(o['plan_name'])} · <code>{_esc(o['email'])}</code> · {_esc(date_s)}"
            )
        self._api.send_message(chat_id, "\n".join(lines))

    def _handle_admin_find(self, chat_id: int, tg_id: int, arg: str) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        if not arg:
            self._api.send_message(chat_id, "Использование: <code>/find user@gmail.com</code> или <code>/find 123456789</code>")
            return
        orders = self._db.find_orders(arg, limit=10)
        if not orders:
            self._api.send_message(chat_id, f"По запросу <code>{_esc(arg)}</code> ничего не найдено.")
            return
        lines = [f"🔍 <b>Найдено заказов: {len(orders)}</b>\n"]
        for o in orders:
            key_line = f"\n  🔑 <code>{_esc(o['license_key'])}</code>" if o.get("license_key") else ""
            lines.append(
                f"• <code>{_esc(o['order_id'])}</code> [{_esc(o['status'])}] · {_esc(_format_order_amount(o))}\n"
                f"  {_esc(o['plan_name'])} · <code>{_esc(o['email'])}</code> · tg:<code>{o['telegram_id']}</code>{key_line}"
            )
        self._api.send_message(chat_id, "\n\n".join(lines))
