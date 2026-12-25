"""Telegram update router and voluntary author-support workflow for GameEdit.

All GameEdit features are 100% free — this bot handles:
- Voluntary author support (Telegram Stars, DonationAlerts link, Tribute, Lava.top, manual SBP, YooKassa).
- In-bot support tickets and ad placement inquiry forms.
- Owner admin panel (donation stats, tickets, ad requests, broadcasts).
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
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


SUPPORT_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("donate", "❤️ Поддержка автора / донат"),
    ("bug", "🛠 Ошибка / вопрос по программе"),
    ("idea", "💡 Идея / предложение"),
    ("other", "❓ Другое"),
)
SUPPORT_CATEGORY_MAP: dict[str, str] = dict(SUPPORT_CATEGORIES)


def _format_rub(amount_rub: int) -> str:
    return f"{int(amount_rub):,}".replace(",", " ") + " ₽"


def _apply_discount(amount: int, discount_percent: int) -> int:
    if discount_percent <= 0:
        return int(amount)
    return max(1, int(round(amount * (100 - discount_percent) / 100.0)))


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
        if self._cfg.donation_alerts_url:
            methods.append("🧡 DonationAlerts")
        if self._cfg.has_tribute:
            methods.append("⚡ СБП / карта РФ (Tribute)")
        if self._cfg.has_lava:
            methods.append("💳 СБП / карта РФ (Lava.top)")
        if self._cfg.enable_stars:
            methods.append("⭐ Telegram Stars")
        if self._cfg.has_sbp:
            methods.append("💸 перевод по СБП / карте (₽)")
        if self._cfg.has_yookassa:
            methods.append("💳 ЮKassa")
        return ", ".join(methods)

    def _main_menu_text(self) -> str:
        plan_lines = "\n".join(
            f"• ❤️ <b>{_esc(self._plan_price_label(p))}</b>"
            for p in self._cfg.plans
        )
        da_note = (
            "🧡 Также доступна прямая поддержка через <b>DonationAlerts</b>.\n"
            if self._cfg.donation_alerts_url
            else "🧡 <i>Поддержка через DonationAlerts скоро появится.</i>\n"
        )
        return (
            "🎮 <b>GameEdit — официальный бот проекта</b>\n\n"
            "Если программа помогает, вы можете <b>добровольно поддержать автора</b> ❤️\n\n"
            "<b>Суммы поддержки:</b>\n"
            f"{plan_lines}\n\n"
            f"💳 Способы: {_esc(self._payment_methods_summary())}.\n"
            f"{da_note}\n"
            "Выберите сумму ниже:"
        )

    def _main_menu_markup(self, tg_id: int | None = None) -> dict[str, Any]:
        rows: list[list[dict[str, str]]] = []
        for p in self._cfg.plans:
            rows.append(
                [
                    {
                        "text": f"❤️ Поддержать — {self._plan_price_label(p)}",
                        "callback_data": f"plan:{p.id}",
                    }
                ]
            )
        if self._cfg.donation_alerts_url:
            rows.append([{"text": "🧡 Поддержать через DonationAlerts", "url": self._cfg.donation_alerts_url}])
        rows.append(
            [
                {"text": "💬 Поддержка", "callback_data": "support"},
                {"text": "📣 Реклама", "callback_data": "ads"},
            ]
        )
        rows.append(
            [
                {"text": "📖 О программе", "callback_data": "help"},
                *(
                    [{"text": "⬇️ Скачать GameEdit", "url": self._cfg.download_url}]
                    if self._cfg.download_url
                    else []
                ),
            ]
        )
        if tg_id is not None and self.is_admin(tg_id):
            rows.append([{"text": "⚙️ Админ-панель", "callback_data": "adm:home"}])
        return {"inline_keyboard": rows}

    def _help_text(self) -> str:
        return (
            "📖 <b>О программе GameEdit</b>\n\n"
            "GameEdit — приложение для Windows для настройки игр, сенсы, прицелов и оптимизации системы.\n\n"
            "Что внутри:\n"
            "• Конвертер чувствительности и PSA-подбор\n"
            "• Гейм Хаб для 15 игр: бинды, оценка профита, аудит, авто-оптимизация и конструктор конфигов\n"
            "• Лаборатория прицелов с оверлеем и каталогом про-прицелов\n"
            "• Оптимизация Windows, DNS, автозагрузка, анализатор диска и удаление UWP\n"
            "• Mouse Lab: Polling Rate, дабл-клик, реакция, реальный DPI и 3D Аим-разминка\n\n"
            "❤️ Если проект полезен — вы всегда можете поддержать автора в главном меню (/donate).\n"
            "💬 Есть вопрос или нашли баг? Нажмите <b>«Поддержка»</b> или /support — ответим прямо в этом чате."
        )

    def _help_markup(self) -> dict[str, Any]:
        rows: list[list[dict[str, str]]] = [
            [{"text": "💬 Написать в поддержку", "callback_data": "support"}],
        ]
        if self._cfg.download_url:
            rows.append([{"text": "⬇️ Скачать GameEdit", "url": self._cfg.download_url}])
        rows.append([{"text": "⬅️ В главное меню", "callback_data": "menu"}])
        return {"inline_keyboard": rows}

    def _download_text(self) -> str:
        return (
            "⬇️ <b>Скачать GameEdit для Windows</b>\n\n"
            "Актуальная версия установщика и список изменений доступны на официальной странице релизов.\n\n"
            "• Поддержка Windows 10 / 11 (x64)\n"
            "• Автообновление с Ed25519-подписью\n"
            "• Быстрый старт сразу после установки"
        )

    def _download_markup(self) -> dict[str, Any]:
        rows: list[list[dict[str, str]]] = []
        if self._cfg.download_url:
            rows.append([{"text": "⬇️ Перейти к скачиванию", "url": self._cfg.download_url}])
        rows.append([{"text": "⬅️ В главное меню", "callback_data": "menu"}])
        return {"inline_keyboard": rows}

    def _ads_text(self) -> str:
        return (
            "📣 <b>Реклама в GameEdit</b>\n\n"
            "GameEdit — приложение для геймеров: конвертер чувствительности, "
            "хаб 15 игр с аудитом и конструктором конфигов, прицелы, Mouse Lab и оптимизация Windows. "
            "В интерфейсе приложения показываются аккуратные рекламные баннеры.\n\n"
            "Что можно разместить:\n"
            "• баннер в боковой панели или основных разделах приложения\n"
            "• свой заголовок, текст, кнопку и ссылку\n"
            "• цвет акцента под ваш бренд\n\n"
            "Чтобы обсудить размещение и условия, заполните короткую заявку — ответим прямо здесь в боте."
        )

    def _ads_markup(self) -> dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": "📝 Заполнить заявку на рекламу", "callback_data": "ads:form"}],
                [{"text": "⬅️ В главное меню", "callback_data": "menu"}],
            ]
        }

    def _get_kv_json(self, key: str) -> dict[str, Any]:
        raw = self._db.get_kv(key, "")
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def _set_kv_json(self, key: str, payload: dict[str, Any]) -> None:
        self._db.set_kv(key, json.dumps(payload, ensure_ascii=False))

    def _get_ad_draft(self, tg_id: int) -> dict[str, str]:
        data = self._get_kv_json(f"ad_draft:{tg_id}")
        return {str(k): str(v) for k, v in data.items()}

    def _save_ad_draft(self, tg_id: int, draft: dict[str, str]) -> None:
        self._set_kv_json(f"ad_draft:{tg_id}", draft)

    def _clear_ad_draft(self, tg_id: int) -> None:
        self._db.delete_kv(f"ad_draft:{tg_id}")

    def _clear_temp_drafts(self, tg_id: int) -> None:
        self._db.delete_kv(f"ad_draft:{tg_id}")
        self._db.delete_kv(f"support_draft:{tg_id}")
        self._db.delete_kv(f"adm_draft:{tg_id}")

    def _get_user_promo_code(self, tg_id: int) -> str:
        return self._db.get_kv(f"user_promo:{tg_id}", "").strip().upper()

    def _set_user_promo_code(self, tg_id: int, code: str) -> None:
        self._db.set_kv(f"user_promo:{tg_id}", code.strip().upper())

    def _clear_user_promo_code(self, tg_id: int) -> None:
        self._db.delete_kv(f"user_promo:{tg_id}")

    def _resolve_active_promo(self, tg_id: int, plan_id: str) -> dict[str, Any] | None:
        code = self._get_user_promo_code(tg_id)
        if not code:
            return None
        promo, _err = self._db.validate_promo_code(code, plan_id=plan_id, telegram_id=tg_id)
        return promo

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
        state = str(user.get("state") or "idle")

        # Receipt screenshot / document / confirmation text during manual SBP transfer
        if state == "awaiting_sbp_receipt" and not text.startswith("/"):
            if msg.get("photo") or msg.get("document") or text:
                self._submit_sbp_receipt(chat_id, tg_id, user, msg)
                return

        # Support ticket message (accepts text, photo, or document with optional caption)
        if state == "support_message" and not text.startswith("/"):
            if msg.get("photo") or msg.get("document") or text or msg.get("caption"):
                self._submit_support_ticket(chat_id, tg_id, user, msg)
                return

        if not text:
            return

        if text.startswith("/"):
            self._handle_command(chat_id, tg_id, user, text)
            return

        if state == "awaiting_email":
            self._handle_email_input(chat_id, tg_id, user, text)
            return

        if state == "awaiting_postpay_email":
            self._handle_postpay_email_input(chat_id, tg_id, user, text)
            return

        if state == "awaiting_promo":
            self._handle_promo_input(chat_id, tg_id, user, text)
            return

        if state in {"ads_project", "ads_details", "ads_contact"}:
            self._handle_ads_form_input(chat_id, tg_id, user, text)
            return

        if self.is_admin(tg_id) and state in {
            "adm_reply_ticket",
            "adm_reply_ad",
            "adm_mint_email",
            "adm_promo_create",
            "adm_broadcast_text",
            "adm_find_query",
        }:
            self._handle_admin_text_input(chat_id, tg_id, state, text)
            return

        self._api.send_message(
            chat_id,
            "Выберите нужный раздел в меню ниже 👇",
            reply_markup=self._main_menu_markup(tg_id),
        )

    def _handle_command(self, chat_id: int, tg_id: int, user: dict[str, Any], text: str) -> None:
        parts = text.split(maxsplit=1)
        cmd = parts[0].split("@", 1)[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/start":
            self._clear_temp_drafts(tg_id)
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
                reply_markup=self._main_menu_markup(tg_id),
            )
            return

        if cmd in {"/donate", "/buy", "/plans", "/pro"}:
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle", pending_email="", pending_order_id="")
            self._api.send_message(
                chat_id,
                self._main_menu_text(),
                reply_markup=self._main_menu_markup(tg_id),
            )
            return

        if cmd in {"/mykeys", "/keys"}:
            self._api.send_message(
                chat_id,
                "🎮 <b>GameEdit</b>\n\n"
                "Все инструменты доступны сразу после установки приложения.",
                reply_markup=self._main_menu_markup(tg_id),
            )
            return

        if cmd == "/download":
            self._api.send_message(
                chat_id,
                self._download_text(),
                reply_markup=self._download_markup(),
            )
            return

        if cmd == "/claim":
            self._handle_claim_by_email(chat_id, tg_id, user, arg)
            return

        if cmd == "/support":
            self._start_support_flow(chat_id, tg_id)
            return

        if cmd == "/help":
            self._api.send_message(
                chat_id,
                self._help_text(),
                reply_markup=self._help_markup(),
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

        if cmd == "/ads":
            self._handle_admin_ads(chat_id, tg_id)
            return

        if cmd == "/tickets":
            self._handle_admin_tickets(chat_id, tg_id)
            return

        if cmd == "/promo":
            self._handle_admin_promo_command(chat_id, tg_id, arg)
            return

        self._api.send_message(
            chat_id,
            "Неизвестная команда. Нажмите /start чтобы открыть главное меню GameEdit.",
            reply_markup=self._main_menu_markup(tg_id),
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
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle", pending_email="", pending_order_id="")
            self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
            return

        if data == "help":
            self._send_or_edit(
                chat_id,
                message_id,
                self._help_text(),
                self._help_markup(),
            )
            return

        if data == "support":
            self._start_support_flow(chat_id, tg_id, edit_message_id=message_id)
            return

        if data.startswith("sup:cat:"):
            cat_key = data.split(":", 2)[2]
            self._choose_support_category(chat_id, tg_id, cat_key, edit_message_id=message_id)
            return

        if data.startswith("sup:reply:"):
            ticket_id = data.split(":", 2)[2]
            self._begin_admin_ticket_reply(chat_id, tg_id, ticket_id)
            return

        if data.startswith("sup:close:"):
            ticket_id = data.split(":", 2)[2]
            self._handle_admin_ticket_close(chat_id, tg_id, ticket_id, edit_message_id=message_id)
            return

        if data == "ads":
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle")
            self._send_or_edit(chat_id, message_id, self._ads_text(), self._ads_markup())
            return

        if data == "ads:form":
            self._start_ads_form(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "ads:use_tg":
            if user.get("state") == "ads_contact":
                uname = str(user.get("username") or "").strip()
                contact = f"@{uname}" if uname else f"Telegram ID: {tg_id}"
                self._submit_ad_request(chat_id, tg_id, user, contact)
            else:
                self._send_or_edit(chat_id, message_id, self._ads_text(), self._ads_markup())
            return

        if data.startswith("ads:reply:"):
            req_id = data.split(":", 2)[2]
            self._begin_admin_ad_reply(chat_id, tg_id, req_id)
            return

        if data.startswith("ads:done:"):
            req_id = data.split(":", 2)[2]
            self._handle_admin_ad_done(chat_id, tg_id, req_id, edit_message_id=message_id)
            return

        if data == "promo:enter":
            self._start_promo_entry(chat_id, tg_id, user, edit_message_id=message_id)
            return

        if data == "promo:clear":
            self._clear_user_promo_code(tg_id)
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
            if plan is not None and email and "@" in email:
                self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=email)
                self._show_checkout_confirmation(chat_id, plan, email, tg_id=tg_id, edit_message_id=message_id)
            else:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
            return

        if data.startswith("adm:"):
            self._handle_admin_callback(chat_id, tg_id, message_id, data)
            return

        if data == "mykeys":
            self._send_my_keys(chat_id, tg_id)
            return

        if data.startswith("plan:"):
            plan_id = data.split(":", 1)[1]
            plan = self._cfg.get_plan(plan_id)
            if plan is None:
                self._api.send_message(chat_id, "Вариант поддержки не найден. Выберите из меню:", reply_markup=self._main_menu_markup(tg_id))
                return
            self._begin_plan_checkout(chat_id, tg_id, user, plan, edit_message_id=message_id)
            return

        if data == "email:enter":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            if plan is None:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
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
            saved_email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
            if plan is None or not saved_email or "@" not in saved_email:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
                return
            self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=saved_email)
            self._show_checkout_confirmation(chat_id, plan, saved_email, tg_id=tg_id, edit_message_id=message_id)
            return

        if data == "email:fix_typo":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            raw_pending = str(user.get("pending_email") or "")
            if plan is None or "@" not in raw_pending:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
                return
            fixed = f"{raw_pending.rsplit('@', 1)[0]}@gmail.com"
            self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=fixed)
            self._show_checkout_confirmation(chat_id, plan, fixed, tg_id=tg_id, edit_message_id=message_id)
            return

        if data == "email:keep_raw":
            plan = self._cfg.get_plan(user.get("selected_plan", ""))
            raw_pending = str(user.get("pending_email") or "")
            if plan is None or "@" not in raw_pending:
                self._send_or_edit(chat_id, message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
                return
            self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=raw_pending)
            self._show_checkout_confirmation(chat_id, plan, raw_pending, tg_id=tg_id, edit_message_id=message_id)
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

    # --- Voluntary Donation Checkout Flow (no email / no license keys needed) ---

    def _begin_plan_checkout(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        plan: PlanSpec,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        self._db.update_user_state(tg_id, state="confirm_checkout", selected_plan=plan.id, pending_email="")
        self._show_checkout_confirmation(chat_id, plan, "", tg_id=tg_id, edit_message_id=edit_message_id)

    def _show_checkout_confirmation(
        self,
        chat_id: int,
        plan: PlanSpec,
        email: str = "",
        *,
        tg_id: int | None = None,
        edit_message_id: int | None = None,
    ) -> None:
        pay_buttons: list[list[dict[str, str]]] = []
        if self._cfg.donation_alerts_url:
            pay_buttons.append(
                [{"text": "🧡 Поддержать через DonationAlerts", "url": self._cfg.donation_alerts_url}]
            )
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
                [{"text": f"⭐ Поддержать {plan.formatted_stars}", "callback_data": "pay:stars"}]
            )
        if self._cfg.has_sbp:
            pay_buttons.append(
                [{"text": f"💸 Перевод по СБП / карте — {plan.formatted_rub}", "callback_data": "pay:sbp"}]
            )
        if self._cfg.has_yookassa:
            pay_buttons.append(
                [{"text": f"💳 Поддержать через ЮKassa — {plan.formatted_rub}", "callback_data": "pay:yookassa"}]
            )
        pay_buttons.append([{"text": "⬅️ Выбрать другую сумму", "callback_data": "menu"}])

        text = (
            "❤️ <b>Поддержка автора GameEdit</b>\n\n"
            f"• Сумма: <b>{_esc(self._plan_price_label(plan))}</b>\n\n"
            "<i>Добровольная благодарность автору на развитие проекта.</i>\n\n"
            "Выберите удобный способ:"
        )
        self._send_or_edit(chat_id, edit_message_id, text, {"inline_keyboard": pay_buttons})

    def _start_promo_entry(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        *,
        edit_message_id: int | None = None,
    ) -> None:
        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
        if plan is None or not email or "@" not in email:
            self._send_or_edit(chat_id, edit_message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
            return
        self._db.update_user_state(tg_id, state="awaiting_promo")
        self._send_or_edit(
            chat_id,
            edit_message_id,
            (
                "🎟 <b>Введите промокод</b>\n\n"
                "Отправьте промокод в чат (например <code>GAME20</code>)."
            ),
            {"inline_keyboard": [[{"text": "⬅️ Вернуться к оплате", "callback_data": "email:use_saved"}]]},
        )

    def _handle_promo_input(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        raw_text: str,
    ) -> None:
        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        email = str(user.get("pending_email") or user.get("email") or "").strip().lower()
        if plan is None or not email or "@" not in email:
            self._db.update_user_state(tg_id, state="idle")
            self._api.send_message(chat_id, self._main_menu_text(), reply_markup=self._main_menu_markup(tg_id))
            return

        code = raw_text.strip().upper()
        promo, err = self._db.validate_promo_code(code, plan_id=plan.id, telegram_id=tg_id)
        if promo is None:
            self._api.send_message(
                chat_id,
                f"❌ {_esc(err)}\n\nПопробуйте другой код или вернитесь к оплате.",
                reply_markup={"inline_keyboard": [[{"text": "⬅️ Вернуться к оплате", "callback_data": "email:use_saved"}]]},
            )
            return

        self._set_user_promo_code(tg_id, promo["code"])
        self._db.update_user_state(tg_id, state="confirm_checkout", pending_email=email)
        self._api.send_message(
            chat_id,
            f"✅ Промокод <code>{_esc(promo['code'])}</code> применён! Скидка <b>-{promo['discount_percent']}%</b>.",
        )
        self._show_checkout_confirmation(chat_id, plan, email, tg_id=tg_id)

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
        if plan is None:
            self._send_or_edit(chat_id, edit_message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
            return

        url = self._cfg.get_tribute_url(plan.id) if provider == "tribute" else self._cfg.get_lava_url(plan.id)
        if not url:
            self._api.send_message(chat_id, "Этот способ поддержки временно недоступен.", reply_markup=self._main_menu_markup(tg_id))
            return

        self._db.update_user_state(tg_id, state="awaiting_payment", selected_plan=plan.id)

        if provider == "tribute":
            title = "⚡ <b>Поддержка через Tribute (СБП / карта РФ)</b>"
            note = "Нажмите кнопку ниже, чтобы поддержать автора GameEdit в Telegram через <b>Tribute</b>."
            btn_label = f"⚡ Поддержать {plan.formatted_rub} в Tribute"
        else:
            sep = "&" if "?" in url else "?"
            if "utm_content=" not in url:
                url = f"{url}{sep}utm_content=tg_{tg_id}"
            title = "💳 <b>Поддержка через Lava.top (СБП / карта РФ)</b>"
            note = "Перейдите по кнопке ниже, чтобы поддержать разработку GameEdit."
            btn_label = f"💳 Поддержать {plan.formatted_rub} (Lava.top)"

        text = (
            f"{title}\n\n"
            f"• Сумма: <b>{_esc(plan.formatted_rub)}</b>\n\n"
            f"{note}"
        )
        markup = {
            "inline_keyboard": [
                [{"text": btn_label, "url": url}],
                [{"text": "⬅️ Выбрать другой способ", "callback_data": f"plan:{plan.id}"}],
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
            self._api.send_message(chat_id, "Поддержка через Telegram Stars сейчас отключена.", reply_markup=self._main_menu_markup(tg_id))
            return

        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        if plan is None:
            self._api.send_message(
                chat_id,
                "Выберите вариант поддержки заново:",
                reply_markup=self._main_menu_markup(tg_id),
            )
            return

        final_stars = plan.price_stars
        order = self._db.create_order(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            plan_id=plan.id,
            plan_name=plan.name,
            days=None,
            amount_kopeks=final_stars,  # XTR uses whole Stars (no kopeks)
            email="",
            currency="XTR",
            payment_method="stars",
            promo_code="",
        )
        self._db.update_user_state(
            tg_id,
            state="awaiting_payment",
            pending_order_id=order["order_id"],
        )

        invoice_markup = {
            "inline_keyboard": [
                [{"text": f"⭐ Поддержать {final_stars} ⭐", "pay": True}],
                [{"text": "⬅️ В главное меню", "callback_data": "menu"}],
            ]
        }
        try:
            self._api.send_invoice(
                chat_id=chat_id,
                title="Поддержка автора GameEdit",
                description=plan.description,
                payload=order["order_id"],
                provider_token="",  # Empty string required for Telegram Stars (XTR)
                currency="XTR",
                prices=[{"label": "Поддержка автора GameEdit", "amount": final_stars}],
                start_parameter=plan.short_alias,
                reply_markup=invoice_markup,
            )
        except TelegramAPIError as exc:
            logger.error("sendInvoice (Stars) failed for donation %s: %s", order["order_id"], exc)
            self._api.send_message(
                chat_id,
                "⚠️ Не удалось выставить счёт в Telegram Stars. Попробуйте снова через минуту или напишите в поддержку через /support.",
                reply_markup=self._main_menu_markup(tg_id),
            )

    # --- Payment Method 2: Manual SBP / Card Transfer + Admin Confirmation ---

    def _start_sbp_transfer(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self._cfg.has_sbp:
            self._api.send_message(chat_id, "Поддержка по СБП сейчас не настроена.", reply_markup=self._main_menu_markup(tg_id))
            return

        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        if plan is None:
            self._send_or_edit(chat_id, edit_message_id, self._main_menu_text(), self._main_menu_markup(tg_id))
            return

        final_rub = plan.price_rub
        order = self._db.create_order(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            plan_id=plan.id,
            plan_name=plan.name,
            days=None,
            amount_kopeks=final_rub * 100,
            email="",
            currency="RUB",
            payment_method="sbp",
            promo_code="",
        )
        self._db.update_user_state(
            tg_id,
            state="awaiting_sbp_receipt",
            pending_order_id=order["order_id"],
        )

        text = (
            "💸 <b>Поддержка автора переводом (СБП / карта)</b>\n\n"
            f"• Номер: <code>{_esc(order['order_id'])}</code>\n"
            f"• Сумма: <b>{_esc(_format_rub(final_rub))}</b>\n\n"
            f"🏦 <b>Реквизиты:</b>\n<code>{_esc(self._cfg.sbp_details)}</code>\n\n"
            "📸 После перевода можете отправить скриншот чека или нажать кнопку ниже, чтобы автор получил уведомление."
        )
        markup = {
            "inline_keyboard": [
                [{"text": "✅ Я перевёл — уведомить автора", "callback_data": "sbp:paid"}],
                [{"text": "⬅️ Вернуться в меню", "callback_data": "menu"}],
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
                "Активный перевод не найден. Откройте меню через /start.",
                reply_markup=self._main_menu_markup(tg_id),
            )
            return

        self._db.update_order_status(order["order_id"], "awaiting_approval")
        self._db.update_user_state(tg_id, state="idle", pending_order_id="")

        self._api.send_message(
            chat_id,
            (
                "❤️ <b>Спасибо! Уведомление отправлено автору.</b>\n\n"
                f"• Номер: <code>{_esc(order['order_id'])}</code>\n"
                f"• Вариант: <b>{_esc(order['plan_name'])}</b> ({_esc(_format_order_amount(order))})\n\n"
                "Спасибо за поддержку развития GameEdit!"
            ),
            reply_markup={"inline_keyboard": [[{"text": "🏠 В главное меню", "callback_data": "menu"}]]},
        )

        user_ref = f"@{order['username']}" if order.get("username") else f"id:{order['telegram_id']}"
        admin_text = (
            "❤️ <b>Новый донат СБП на проверку!</b>\n\n"
            f"• Номер: <code>{_esc(order['order_id'])}</code>\n"
            f"• Вариант: <b>{_esc(order['plan_name'])}</b>\n"
            f"• Сумма: <b>{_esc(_format_order_amount(order))}</b>\n"
            f"• От: {_esc(user_ref)} (<code>{order['telegram_id']}</code>)\n\n"
            "Подтвердите получение перевода:"
        )
        admin_markup = {
            "inline_keyboard": [
                [{"text": "✅ Подтвердить донат", "callback_data": f"adm_approve:{order['order_id']}"}],
                [{"text": "❌ Отклонить", "callback_data": f"adm_reject:{order['order_id']}"}],
            ]
        }
        for admin_id in self._cfg.admin_ids:
            try:
                if receipt_msg and receipt_msg.get("message_id"):
                    self._api.copy_message(
                        admin_id,
                        chat_id,
                        int(receipt_msg["message_id"]),
                        caption=f"📎 Чек доната <code>{_esc(order['order_id'])}</code> от {_esc(user_ref)}",
                    )
                self._api.send_message(admin_id, admin_text, reply_markup=admin_markup)
            except TelegramAPIError as exc:
                logger.warning("Failed to forward SBP donation %s to admin %s: %s", order["order_id"], admin_id, exc)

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
                self._api.answer_callback_query(cb_id, text="Запись не найдена", show_alert=True)
            except TelegramAPIError:
                pass
            return

        if order["status"] == "paid":
            try:
                self._api.answer_callback_query(cb_id, text="Донат уже подтверждён ранее")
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
                self._api.answer_callback_query(cb_id, text="Донат подтверждён! Благодарность отправлена.")
            except TelegramAPIError:
                pass
            if newly_paid:
                self._send_paid_key_to_buyer(paid_order)
            self._send_or_edit(
                chat_id,
                message_id,
                (
                    f"✅ <b>Донат подтверждён!</b>\n\n"
                    f"• Номер: <code>{_esc(paid_order['order_id'])}</code>\n"
                    f"• Вариант: <b>{_esc(paid_order['plan_name'])}</b> ({_esc(_format_order_amount(paid_order))})"
                ),
            )
            return

        # Reject
        self._db.update_order_status(order_id, "rejected")
        try:
            self._api.answer_callback_query(cb_id, text="Запись отклонена")
        except TelegramAPIError:
            pass
        try:
            self._api.send_message(
                int(order["telegram_id"]),
                (
                    f"❌ <b>Перевод <code>{_esc(order['order_id'])}</code> не найден</b> "
                    f"({_esc(_format_order_amount(order))}).\n"
                    "Если вы действительно делали перевод, напишите через /support."
                ),
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "💬 Написать в поддержку", "callback_data": "support"}],
                        [{"text": "🏠 В главное меню", "callback_data": "menu"}],
                    ]
                },
            )
        except TelegramAPIError as exc:
            logger.warning("Failed to notify user %s about rejection: %s", order["telegram_id"], exc)

        self._send_or_edit(
            chat_id,
            message_id,
            (
                f"❌ <b>Донат отклонён</b>\n\n"
                f"• Номер: <code>{_esc(order['order_id'])}</code>\n"
                f"• Сумма: {_esc(_format_order_amount(order))}"
            ),
        )

    # --- Payment Method 3: YooKassa Telegram Payments (Optional) ---

    def _send_yookassa_invoice(self, chat_id: int, tg_id: int, user: dict[str, Any]) -> None:
        if not self._cfg.has_yookassa:
            self._api.send_message(chat_id, "Поддержка через ЮKassa не настроена.", reply_markup=self._main_menu_markup(tg_id))
            return

        plan = self._cfg.get_plan(user.get("selected_plan", ""))
        if plan is None:
            self._api.send_message(
                chat_id,
                "Выберите вариант поддержки заново:",
                reply_markup=self._main_menu_markup(tg_id),
            )
            return

        final_rub = plan.price_rub
        order = self._db.create_order(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            plan_id=plan.id,
            plan_name=plan.name,
            days=None,
            amount_kopeks=final_rub * 100,
            email="",
            currency="RUB",
            payment_method="yookassa",
            promo_code="",
        )
        self._db.update_user_state(
            tg_id,
            state="awaiting_payment",
            pending_order_id=order["order_id"],
        )

        provider_data = self._build_receipt_provider_data(order, plan)
        invoice_markup = {
            "inline_keyboard": [
                [{"text": f"💳 Поддержать {_format_rub(final_rub)}", "pay": True}],
                [{"text": "⬅️ В главное меню", "callback_data": "menu"}],
            ]
        }
        try:
            self._api.send_invoice(
                chat_id=chat_id,
                title="Поддержка автора GameEdit",
                description=plan.description,
                payload=order["order_id"],
                provider_token=self._cfg.yookassa_provider_token,
                currency="RUB",
                prices=[{"label": "Поддержка автора GameEdit", "amount": final_rub * 100}],
                start_parameter=plan.short_alias,
                provider_data=provider_data,
                need_email=False,
                send_email_to_provider=False,
                reply_markup=invoice_markup,
            )
        except TelegramAPIError as exc:
            logger.error("sendInvoice (YooKassa) failed for donation %s: %s", order["order_id"], exc)
            self._api.send_message(
                chat_id,
                "⚠️ Не удалось выставить счёт. Попробуйте снова через минуту или напишите в поддержку через /support.",
                reply_markup=self._main_menu_markup(tg_id),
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
        paid_order, newly_paid = self._db.mark_order_paid(
            order["order_id"],
            license_key="",
            telegram_payment_charge_id=tg_charge_id,
            provider_payment_charge_id=prov_charge_id,
        )
        self._db.update_user_state(
            int(order["telegram_id"]),
            state="idle",
            pending_email="",
            pending_order_id="",
        )
        return paid_order, newly_paid

    def _send_paid_key_to_buyer(self, paid_order: dict[str, Any]) -> None:
        self._api.send_message(
            int(paid_order["telegram_id"]),
            (
                "❤️ <b>Спасибо огромное за поддержку GameEdit!</b>\n\n"
                f"🎁 Вариант: <b>{_esc(paid_order['plan_name'])}</b>\n"
                f"💰 Сумма: <b>{_esc(_format_order_amount(paid_order))}</b>\n"
                f"🧾 Номер: <code>{_esc(paid_order['order_id'])}</code>\n\n"
                "Ваша поддержка помогает развивать проект, добавлять новые игры и выпускать обновления!"
            ),
            reply_markup={
                "inline_keyboard": [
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
                    f"Сохраните ID платежа <code>{_esc(tg_charge_id)}</code> и напишите в поддержку через /support."
                ),
                reply_markup={"inline_keyboard": [[{"text": "💬 Написать в поддержку", "callback_data": "support"}]]},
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
            "❤️ <b>Новый донат в поддержку GameEdit!</b>\n\n"
            f"• Вариант: <b>{_esc(order['plan_name'])}</b>\n"
            f"• Сумма: <b>{_esc(_format_order_amount(order))}</b> ({_esc(order.get('payment_method', ''))})\n"
            f"• От: {_esc(user_ref)} (<code>{order['telegram_id']}</code>)\n"
            f"• Номер: <code>{_esc(order['order_id'])}</code>"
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

    # --- In-Bot Support Ticket Flow (no personal support contact exposed) ---

    def _start_support_flow(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        self._clear_temp_drafts(tg_id)
        self._db.update_user_state(tg_id, state="idle")
        text = (
            "💬 <b>Поддержка GameEdit</b>\n\n"
            "Вся переписка с поддержкой проходит <b>прямо здесь в боте</b> — ответ придёт в этот чат.\n\n"
            "Выберите тему обращения:"
        )
        rows = [
            [{"text": label, "callback_data": f"sup:cat:{key}"}]
            for key, label in SUPPORT_CATEGORIES
        ]
        rows.append([{"text": "⬅️ В главное меню", "callback_data": "menu"}])
        self._send_or_edit(chat_id, edit_message_id, text, {"inline_keyboard": rows})

    def _choose_support_category(
        self,
        chat_id: int,
        tg_id: int,
        cat_key: str,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        category = SUPPORT_CATEGORY_MAP.get(cat_key, "❓ Другое")
        self._set_kv_json(f"support_draft:{tg_id}", {"category": category})
        self._db.update_user_state(tg_id, state="support_message")
        text = (
            f"💬 <b>Обращение в поддержку</b>\n"
            f"Тема: <b>{_esc(category)}</b>\n\n"
            "Опишите ваш вопрос или проблему одним сообщением "
            "(можно приложить скриншот с подписью)."
        )
        markup = {"inline_keyboard": [[{"text": "❌ Отменить", "callback_data": "menu"}]]}
        self._send_or_edit(chat_id, edit_message_id, text, markup)

    def _submit_support_ticket(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        msg: dict[str, Any],
    ) -> None:
        draft = self._get_kv_json(f"support_draft:{tg_id}")
        category = str(draft.get("category") or "❓ Другое")
        raw_text = str(msg.get("text") or msg.get("caption") or "").strip()
        has_media = bool(msg.get("photo") or msg.get("document"))
        if not raw_text and has_media:
            raw_text = "[Прикреплён скриншот / файл]"
        if not raw_text:
            self._api.send_message(chat_id, "Пожалуйста, напишите текст обращения или приложите скриншот.")
            return

        ticket = self._db.create_support_ticket(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            first_name=str(user.get("first_name") or ""),
            category=category,
            message=raw_text[:2000],
        )
        self._db.delete_kv(f"support_draft:{tg_id}")
        self._db.update_user_state(tg_id, state="idle")

        self._api.send_message(
            chat_id,
            (
                f"✅ <b>Обращение принято!</b>\n"
                f"Номер: <code>{_esc(ticket['ticket_id'])}</code>\n"
                f"Тема: <b>{_esc(category)}</b>\n\n"
                "Ответ поддержки придёт прямо сюда в этот чат."
            ),
            reply_markup={"inline_keyboard": [[{"text": "⬅️ В главное меню", "callback_data": "menu"}]]},
        )
        self._notify_admins_about_ticket(ticket, source_msg=msg if has_media else None)

    def _notify_admins_about_ticket(
        self,
        ticket: dict[str, Any],
        *,
        source_msg: dict[str, Any] | None = None,
    ) -> None:
        if not self._cfg.admin_ids:
            return
        uname = str(ticket.get("username") or "").strip()
        first_name = str(ticket.get("first_name") or "").strip()
        tg_id = int(ticket["telegram_id"])
        sender_label = (
            f"{first_name} (@{uname})"
            if uname and first_name
            else (f"@{uname}" if uname else (first_name or f"ID {tg_id}"))
        )
        text = (
            f"🆘 <b>Новое обращение в поддержку</b> <code>{_esc(ticket['ticket_id'])}</code>\n\n"
            f"👤 <b>От:</b> {_esc(sender_label)} (<code>{tg_id}</code>)\n"
            f"🏷 <b>Тема:</b> {_esc(ticket['category'])}\n"
            f"📝 <b>Сообщение:</b>\n{_esc(ticket['message'])}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {"text": "✉️ Ответить в бот", "callback_data": f"sup:reply:{ticket['ticket_id']}"},
                    {"text": "✅ Закрыть", "callback_data": f"sup:close:{ticket['ticket_id']}"},
                ],
                [{"text": "📋 Все тикеты", "callback_data": "adm:tickets"}],
            ]
        }
        src_chat_id = int(((source_msg or {}).get("chat") or {}).get("id") or 0)
        src_msg_id = int((source_msg or {}).get("message_id") or 0)
        for admin_id in self._cfg.admin_ids:
            try:
                self._api.send_message(admin_id, text, reply_markup=markup)
                if src_chat_id and src_msg_id:
                    self._api.copy_message(
                        admin_id,
                        src_chat_id,
                        src_msg_id,
                        caption=f"📎 Вложение к тикету {ticket['ticket_id']}",
                    )
            except TelegramAPIError as exc:
                logger.warning("Failed to notify admin %s about ticket: %s", admin_id, exc)

    def _begin_admin_ticket_reply(self, chat_id: int, tg_id: int, ticket_id: str) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        ticket = self._db.get_support_ticket(ticket_id)
        if ticket is None:
            self._api.send_message(chat_id, f"❌ Тикет <code>{_esc(ticket_id)}</code> не найден.")
            return
        self._set_kv_json(f"adm_draft:{tg_id}", {"ticket_id": ticket_id})
        self._db.update_user_state(tg_id, state="adm_reply_ticket")
        self._api.send_message(
            chat_id,
            (
                f"✉️ <b>Ответ по обращению</b> <code>{_esc(ticket_id)}</code>\n"
                f"Тема: {_esc(ticket['category'])}\n"
                f"Вопрос клиента: <i>{_esc(ticket['message'][:400])}</i>\n\n"
                "Напишите текст ответа — он будет отправлен клиенту <b>от имени бота</b>."
            ),
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm:tickets"}]]},
        )

    def _handle_admin_ticket_close(
        self,
        chat_id: int,
        tg_id: int,
        ticket_id: str,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        ticket = self._db.close_support_ticket(ticket_id)
        if ticket is None:
            self._api.send_message(chat_id, f"❌ Тикет <code>{_esc(ticket_id)}</code> не найден.")
            return
        self._api.send_message(
            chat_id,
            f"✅ Обращение <code>{_esc(ticket_id)}</code> закрыто.",
            reply_markup={"inline_keyboard": [[{"text": "📋 К тикетам", "callback_data": "adm:tickets"}]]},
        )

    def _begin_admin_ad_reply(self, chat_id: int, tg_id: int, req_id: str) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        req = self._db.get_ad_request(req_id)
        if req is None:
            self._api.send_message(chat_id, f"❌ Заявка <code>{_esc(req_id)}</code> не найдена.")
            return
        self._set_kv_json(f"adm_draft:{tg_id}", {"request_id": req_id})
        self._db.update_user_state(tg_id, state="adm_reply_ad")
        self._api.send_message(
            chat_id,
            (
                f"✉️ <b>Ответ по заявке на рекламу</b> <code>{_esc(req_id)}</code>\n"
                f"Проект: <b>{_esc(req['project'])}</b>\n\n"
                "Напишите текст ответа — он будет отправлен рекламодателю <b>от имени бота</b>."
            ),
            reply_markup={"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm:ads"}]]},
        )

    def _handle_admin_ad_done(
        self,
        chat_id: int,
        tg_id: int,
        req_id: str,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        req = self._db.update_ad_request_status(req_id, "done")
        if req is None:
            self._api.send_message(chat_id, f"❌ Заявка <code>{_esc(req_id)}</code> не найдена.")
            return
        self._api.send_message(
            chat_id,
            f"✅ Заявка <code>{_esc(req_id)}</code> отмечена как обработанная.",
            reply_markup={"inline_keyboard": [[{"text": "📣 К заявкам", "callback_data": "adm:ads"}]]},
        )

    # --- Owner Admin Panel & Commands ---

    def _deny_non_admin(self, chat_id: int) -> None:
        self._api.send_message(chat_id, "⛔ Эта команда доступна только администратору бота.")

    def _admin_dashboard_markup(self, stats: dict[str, Any]) -> dict[str, Any]:
        open_tickets = int(stats.get("open_tickets_count", 0))
        new_ads = int(stats.get("new_ads_count", 0))
        t_badge = f" ({open_tickets})" if open_tickets else ""
        a_badge = f" ({new_ads})" if new_ads else ""
        return {
            "inline_keyboard": [
                [
                    {"text": "❤️ Донаты", "callback_data": "adm:orders"},
                    {"text": "📢 Рассылка", "callback_data": "adm:broadcast"},
                ],
                [
                    {"text": f"💬 Тикеты{t_badge}", "callback_data": "adm:tickets"},
                    {"text": f"📣 Реклама{a_badge}", "callback_data": "adm:ads"},
                ],
                [
                    {"text": "🔎 Поиск", "callback_data": "adm:find"},
                    {"text": "⚡ Tribute СБП", "callback_data": "adm:tribute"},
                ],
                [
                    {"text": "🔄 Обновить", "callback_data": "adm:home"},
                    {"text": "🏠 Меню бота", "callback_data": "menu"},
                ],
            ]
        }

    def _handle_admin_dashboard(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        self._clear_temp_drafts(tg_id)
        self._db.update_user_state(tg_id, state="idle")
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
            plan_lines.append(f"• {plan.formatted_rub} / {plan.formatted_stars}: <b>{pstat['count']}</b> ({rev_str})")
        revenue_rub_fmt = f"{stats['revenue_rub']:,}".replace(",", " ")
        pending_line = (
            f"\n⏳ Ожидают проверки СБП: <b>{stats['pending_approvals']}</b>"
            if stats.get("pending_approvals")
            else ""
        )
        tribute_status = "✅ активен" if (self._cfg.has_tribute and self._cfg.tribute_api_key and self._cfg.has_webhooks) else "⚙️ не подключён"
        da_status = "✅ подключён" if self._cfg.donation_alerts_url else "⏳ скоро"
        text = (
            "🛡 <b>Админ-панель GameEdit Bot</b>\n\n"
            f"👥 Пользователей: <b>{stats['users_count']}</b>\n"
            f"❤️ Поддержали (донатов): <b>{stats['paid_orders']}</b>{pending_line}\n"
            f"💬 Открытых тикетов: <b>{stats.get('open_tickets_count', 0)}</b> · "
            f"📣 Новых заявок на рекламу: <b>{stats.get('new_ads_count', 0)}</b>\n"
            f"🧡 DonationAlerts: {da_status} · ⚡ Tribute: {tribute_status}\n"
            f"💰 Собрано: <b>{revenue_rub_fmt} ₽</b> + <b>{stats['revenue_stars']} ⭐</b>\n\n"
            "<b>По вариантам поддержки:</b>\n"
            + "\n".join(plan_lines)
        )
        self._send_or_edit(chat_id, edit_message_id, text, self._admin_dashboard_markup(stats))

    def _handle_admin_callback(
        self,
        chat_id: int,
        tg_id: int,
        message_id: int | None,
        data: str,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return

        if data == "adm:home":
            self._handle_admin_dashboard(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:orders":
            self._handle_admin_orders(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:tickets":
            self._handle_admin_tickets(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:ads":
            self._handle_admin_ads(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:mint":
            rows = [
                [{"text": f"{p.button_emoji} {p.name}", "callback_data": f"adm:mint_plan:{p.id}"}]
                for p in self._cfg.plans
            ]
            rows.append([{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}])
            self._send_or_edit(
                chat_id,
                message_id,
                "🔑 <b>Выдача PRO-ключа вручную</b>\n\nВыберите тариф:",
                {"inline_keyboard": rows},
            )
            return

        if data.startswith("adm:mint_plan:"):
            plan_id = data.split(":", 2)[2]
            plan = self._cfg.get_plan(plan_id)
            if plan is None:
                self._handle_admin_dashboard(chat_id, tg_id, edit_message_id=message_id)
                return
            self._set_kv_json(f"adm_draft:{tg_id}", {"plan_id": plan.id})
            self._db.update_user_state(tg_id, state="adm_mint_email")
            self._send_or_edit(
                chat_id,
                message_id,
                (
                    f"🔑 <b>Выдача ключа: {_esc(plan.name)}</b>\n\n"
                    "Отправьте <b>Google email</b> получателя (например <code>player@gmail.com</code>):"
                ),
                {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm:home"}]]},
            )
            return

        if data == "adm:promos":
            self._handle_admin_promos(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:promo_new":
            self._db.update_user_state(tg_id, state="adm_promo_create")
            self._send_or_edit(
                chat_id,
                message_id,
                (
                    "🎟 <b>Создание промокода</b>\n\n"
                    "Отправьте одной строкой:\n"
                    "<code>КОД СКИДКА% [лимит_активаций] [тариф]</code>\n\n"
                    "<b>Примеры:</b>\n"
                    "• <code>GAME20 20</code> — скидка 20% без лимита на все тарифы\n"
                    "• <code>START30 30 50</code> — скидка 30%, максимум 50 активаций\n"
                    "• <code>LIFE25 25 10 lifetime</code> — скидка 25%, 10 шт., только «Навсегда»"
                ),
                {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm:promos"}]]},
            )
            return

        if data.startswith("adm:promo_toggle:"):
            code = data.split(":", 2)[2]
            self._db.toggle_promo_code(code)
            self._handle_admin_promos(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:broadcast":
            users_count = len(self._db.list_all_user_ids())
            self._db.update_user_state(tg_id, state="adm_broadcast_text")
            self._send_or_edit(
                chat_id,
                message_id,
                (
                    f"📢 <b>Рассылка пользователям</b> (в базе: <b>{users_count}</b> чел.)\n\n"
                    "Отправьте текст сообщения (поддерживается HTML: <code>&lt;b&gt;жирный&lt;/b&gt;</code>, "
                    "<code>&lt;code&gt;код&lt;/code&gt;</code>).\n"
                    "Перед отправкой вы увидите превью и кнопку подтверждения."
                ),
                {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm:home"}]]},
            )
            return

        if data == "adm:broadcast_send":
            self._execute_admin_broadcast(chat_id, tg_id, edit_message_id=message_id)
            return

        if data == "adm:find":
            self._db.update_user_state(tg_id, state="adm_find_query")
            self._send_or_edit(
                chat_id,
                message_id,
                "🔎 <b>Поиск клиента / заказа</b>\n\nОтправьте email, Telegram ID, @username или номер заказа:",
                {"inline_keyboard": [[{"text": "❌ Отмена", "callback_data": "adm:home"}]]},
            )
            return

        if data == "adm:tribute":
            self._handle_admin_tribute_status(chat_id, tg_id, edit_message_id=message_id)
            return

    def _handle_admin_text_input(self, chat_id: int, tg_id: int, state: str, raw_text: str) -> None:
        draft = self._get_kv_json(f"adm_draft:{tg_id}")
        value = raw_text.strip()

        if state == "adm_reply_ticket":
            ticket_id = str(draft.get("ticket_id") or "")
            ticket = self._db.reply_support_ticket(ticket_id, value[:2000]) if ticket_id else None
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle")
            if ticket is None:
                self._api.send_message(chat_id, "❌ Тикет не найден.")
                return
            delivered = True
            try:
                self._api.send_message(
                    int(ticket["telegram_id"]),
                    (
                        f"💬 <b>Ответ поддержки</b> (обращение <code>{_esc(ticket_id)}</code>)\n\n"
                        f"{_esc(value[:2000])}"
                    ),
                    reply_markup={
                        "inline_keyboard": [
                            [{"text": "💬 Написать ещё раз", "callback_data": "support"}],
                            [{"text": "🏠 Главное меню", "callback_data": "menu"}],
                        ]
                    },
                )
            except TelegramAPIError as exc:
                delivered = False
                logger.warning("Failed to deliver ticket reply %s: %s", ticket_id, exc)
            status_note = "✅ Ответ отправлен клиенту в бот." if delivered else "⚠️ Ответ сохранён, но доставить клиенту не удалось (возможно, он заблокировал бота)."
            self._api.send_message(
                chat_id,
                f"{status_note}\nТикет: <code>{_esc(ticket_id)}</code>",
                reply_markup={"inline_keyboard": [[{"text": "📋 К тикетам", "callback_data": "adm:tickets"}]]},
            )
            return

        if state == "adm_reply_ad":
            req_id = str(draft.get("request_id") or "")
            req = self._db.get_ad_request(req_id) if req_id else None
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle")
            if req is None:
                self._api.send_message(chat_id, "❌ Заявка на рекламу не найдена.")
                return
            self._db.update_ad_request_status(req_id, "done")
            delivered = True
            try:
                self._api.send_message(
                    int(req["telegram_id"]),
                    (
                        f"📣 <b>Ответ по заявке на рекламу</b> (<code>{_esc(req_id)}</code>)\n\n"
                        f"{_esc(value[:2000])}"
                    ),
                    reply_markup={
                        "inline_keyboard": [
                            [{"text": "💬 Ответить через поддержку", "callback_data": "support"}],
                            [{"text": "🏠 Главное меню", "callback_data": "menu"}],
                        ]
                    },
                )
            except TelegramAPIError as exc:
                delivered = False
                logger.warning("Failed to deliver ad reply %s: %s", req_id, exc)
            status_note = "✅ Ответ отправлен рекламодателю в бот." if delivered else "⚠️ Заявка помечена обработанной, но доставить сообщение не удалось."
            self._api.send_message(
                chat_id,
                f"{status_note}\nЗаявка: <code>{_esc(req_id)}</code>",
                reply_markup={"inline_keyboard": [[{"text": "📣 К заявкам", "callback_data": "adm:ads"}]]},
            )
            return

        if state == "adm_mint_email":
            plan_id = str(draft.get("plan_id") or "")
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle")
            self._handle_admin_mint(chat_id, tg_id, f"{plan_id} {value}")
            return

        if state == "adm_promo_create":
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle")
            self._handle_admin_promo_command(chat_id, tg_id, f"create {value}")
            return

        if state == "adm_broadcast_text":
            users_count = len(self._db.list_all_user_ids())
            self._set_kv_json(f"adm_draft:{tg_id}", {"broadcast_text": value[:3500]})
            self._db.update_user_state(tg_id, state="idle")
            self._api.send_message(
                chat_id,
                (
                    f"📢 <b>Превью рассылки</b> (получателей: <b>{users_count}</b>)\n"
                    "───────────────\n"
                    f"{value[:3500]}\n"
                    "───────────────\n"
                    "Отправить это сообщение всем пользователям бота?"
                ),
                reply_markup={
                    "inline_keyboard": [
                        [{"text": f"✅ Отправить всем ({users_count} чел.)", "callback_data": "adm:broadcast_send"}],
                        [{"text": "❌ Отменить", "callback_data": "adm:home"}],
                    ]
                },
            )
            return

        if state == "adm_find_query":
            self._clear_temp_drafts(tg_id)
            self._db.update_user_state(tg_id, state="idle")
            self._handle_admin_find(chat_id, tg_id, value)
            return

    def _execute_admin_broadcast(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        draft = self._get_kv_json(f"adm_draft:{tg_id}")
        text = str(draft.get("broadcast_text") or "").strip()
        self._clear_temp_drafts(tg_id)
        if not text:
            self._send_or_edit(
                chat_id,
                edit_message_id,
                "⚠️ Черновик рассылки не найден. Создайте рассылку заново.",
                {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
            )
            return

        user_ids = self._db.list_all_user_ids()
        sent = 0
        failed = 0
        throttle = len(user_ids) >= 5
        for uid in user_ids:
            try:
                self._api.send_message(uid, text)
                sent += 1
            except TelegramAPIError:
                failed += 1
            if throttle:
                time.sleep(0.04)

        self._send_or_edit(
            chat_id,
            edit_message_id,
            (
                "✅ <b>Рассылка завершена!</b>\n\n"
                f"• Всего в базе: <b>{len(user_ids)}</b>\n"
                f"• Доставлено: <b>{sent}</b>\n"
                f"• Не доставлено (заблокировали бота / ошибки): <b>{failed}</b>"
            ),
            {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
        )

    def _handle_admin_tickets(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        tickets = self._db.list_support_tickets(limit=8)
        if not tickets:
            self._send_or_edit(
                chat_id,
                edit_message_id,
                "💬 Обращений в поддержку пока нет.",
                {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
            )
            return

        lines = ["💬 <b>Обращения в поддержку</b>\n"]
        buttons: list[list[dict[str, str]]] = []
        status_icons = {"open": "🔴 Открыт", "answered": "🟢 Отвечен", "closed": "⚪ Закрыт"}
        for t in tickets:
            st = status_icons.get(str(t["status"]), str(t["status"]))
            uname = f"@{t['username']}" if t.get("username") else f"id:{t['telegram_id']}"
            snippet = str(t["message"]).replace("\n", " ")[:120]
            lines.append(
                f"• <code>{_esc(t['ticket_id'])}</code> [{st}] · {_esc(uname)}\n"
                f"  {_esc(t['category'])}: <i>{_esc(snippet)}</i>"
            )
            if t["status"] == "open":
                buttons.append(
                    [
                        {"text": f"✉️ Ответить {t['ticket_id'][-4:]}", "callback_data": f"sup:reply:{t['ticket_id']}"},
                        {"text": f"✅ Закрыть {t['ticket_id'][-4:]}", "callback_data": f"sup:close:{t['ticket_id']}"},
                    ]
                )
        buttons.append([{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}])
        self._send_or_edit(chat_id, edit_message_id, "\n\n".join(lines), {"inline_keyboard": buttons})

    def _handle_admin_promos(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        promos = self._db.list_promo_codes(limit=15)
        lines = ["🎟 <b>Промокоды GameEdit PRO</b>\n"]
        buttons: list[list[dict[str, str]]] = [
            [{"text": "➕ Создать промокод", "callback_data": "adm:promo_new"}],
        ]
        if not promos:
            lines.append("Промокодов пока нет. Нажмите «➕ Создать промокод».")
        else:
            for p in promos:
                state_icon = "🟢" if int(p["active"]) else "🔴"
                limit_str = f"{p['uses_count']}/{p['max_uses']}" if int(p["max_uses"]) > 0 else f"{p['uses_count']}/∞"
                plan_str = f" · {p['plan_id']}" if p.get("plan_id") else " · все тарифы"
                lines.append(
                    f"{state_icon} <code>{_esc(p['code'])}</code> — <b>-{p['discount_percent']}%</b> ({limit_str}{_esc(plan_str)})"
                )
                toggle_lbl = f"⏸ Выкл {p['code']}" if int(p["active"]) else f"▶️ Вкл {p['code']}"
                buttons.append([{"text": toggle_lbl, "callback_data": f"adm:promo_toggle:{p['code']}"}])
        buttons.append([{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}])
        self._send_or_edit(chat_id, edit_message_id, "\n".join(lines), {"inline_keyboard": buttons})

    def _handle_admin_promo_command(self, chat_id: int, tg_id: int, arg: str) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        tokens = arg.split()
        if not tokens:
            self._handle_admin_promos(chat_id, tg_id)
            return
        sub = tokens[0].lower()
        if sub == "create" and len(tokens) >= 3:
            code = tokens[1].upper()
            try:
                pct = int(tokens[2].rstrip("%"))
                max_uses = int(tokens[3]) if len(tokens) >= 4 else 0
            except ValueError:
                self._api.send_message(
                    chat_id,
                    "❌ Неверный формат. Пример: <code>/promo create GAME20 20 50 lifetime</code>",
                )
                return
            plan_id = ""
            if len(tokens) >= 5:
                plan = self._cfg.get_plan(tokens[4])
                if plan is None:
                    self._api.send_message(chat_id, "❌ Неизвестный тариф (monthly / yearly / lifetime).")
                    return
                plan_id = plan.id
            try:
                promo = self._db.create_promo_code(
                    code=code,
                    discount_percent=pct,
                    max_uses=max_uses,
                    plan_id=plan_id,
                )
            except ValueError as exc:
                self._api.send_message(chat_id, f"❌ {_esc(exc)}")
                return
            limit_str = f"{promo['max_uses']} шт." if int(promo["max_uses"]) > 0 else "без лимита"
            self._api.send_message(
                chat_id,
                (
                    f"✅ <b>Промокод создан!</b>\n\n"
                    f"• Код: <code>{_esc(promo['code'])}</code>\n"
                    f"• Скидка: <b>-{promo['discount_percent']}%</b>\n"
                    f"• Лимит: <b>{limit_str}</b>\n"
                    f"• Тариф: <b>{_esc(promo['plan_id'] or 'все тарифы')}</b>"
                ),
                reply_markup={"inline_keyboard": [[{"text": "🎟 Все промокоды", "callback_data": "adm:promos"}]]},
            )
            return
        if sub == "toggle" and len(tokens) >= 2:
            res = self._db.toggle_promo_code(tokens[1])
            if res is None:
                self._api.send_message(chat_id, "❌ Промокод не найден.")
                return
            st = "включён" if int(res["active"]) else "отключён"
            self._api.send_message(chat_id, f"✅ Промокод <code>{_esc(res['code'])}</code> {st}.")
            return
        self._api.send_message(
            chat_id,
            "Использование:\n"
            "• <code>/promo</code> — список промокодов\n"
            "• <code>/promo create GAME20 20 [лимит] [monthly|yearly|lifetime]</code>\n"
            "• <code>/promo toggle GAME20</code>",
        )

    def _handle_admin_tribute_status(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        ok_key = "✅" if self._cfg.tribute_api_key else "❌"
        ok_wh = "✅" if self._cfg.has_webhooks else "❌"
        url_lines = []
        for plan in self._cfg.plans:
            has_u = "✅" if self._cfg.get_tribute_url(plan.id) else "❌"
            url_lines.append(f"  {has_u} {_esc(plan.short_alias)} ({plan.formatted_rub})")
        wh_url = (
            f"{self._cfg.webhook_public_url}/webhook/tribute"
            if self._cfg.webhook_public_url
            else "https://ВАШ-ДОМЕН/webhook/tribute"
        )
        text = (
            "⚡ <b>Статус Tribute (авто-СБП и карты РФ)</b>\n\n"
            f"• <code>TRIBUTE_API_KEY</code>: {ok_key}\n"
            f"• <code>WEBHOOK_PORT</code> ({self._cfg.webhook_port}): {ok_wh}\n"
            "• Ссылки товаров:\n"
            + "\n".join(url_lines)
            + f"\n\n🌐 <b>Webhook URL для @tribute:</b>\n<code>{_esc(wh_url)}</code>\n\n"
            "После создания цифровых товаров в @tribute и указания Webhook URL оплаты по СБП и картам РФ "
            "автоматически выдают PRO-ключ в этом боте."
        )
        self._send_or_edit(
            chat_id,
            edit_message_id,
            text,
            {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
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
            reply_markup={"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
        )

    def _handle_admin_orders(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        orders = self._db.list_recent_paid_orders(limit=10)
        if not orders:
            self._send_or_edit(
                chat_id,
                edit_message_id,
                "Оплаченных заказов пока нет.",
                {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
            )
            return
        lines = ["🧾 <b>Последние 10 заказов</b>\n"]
        for o in orders:
            date_s = str(o.get("paid_at") or o.get("created_at") or "")[:16].replace("T", " ")
            promo_tag = f" · 🎟{o['promo_code']}" if o.get("promo_code") else ""
            lines.append(
                f"• <code>{_esc(o['order_id'])}</code> | <b>{_esc(_format_order_amount(o))}</b>{_esc(promo_tag)}\n"
                f"  {_esc(o['plan_name'])} · <code>{_esc(o['email'])}</code> · {_esc(date_s)}"
            )
        self._send_or_edit(
            chat_id,
            edit_message_id,
            "\n".join(lines),
            {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
        )

    def _handle_admin_find(self, chat_id: int, tg_id: int, arg: str) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        if not arg:
            self._api.send_message(chat_id, "Использование: <code>/find user@gmail.com</code> или <code>/find 123456789</code>")
            return
        orders = self._db.find_orders(arg, limit=10)
        if not orders:
            self._api.send_message(
                chat_id,
                f"По запросу <code>{_esc(arg)}</code> ничего не найдено.",
                reply_markup={"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
            )
            return
        lines = [f"🔍 <b>Найдено заказов: {len(orders)}</b>\n"]
        for o in orders:
            key_line = f"\n  🔑 <code>{_esc(o['license_key'])}</code>" if o.get("license_key") else ""
            lines.append(
                f"• <code>{_esc(o['order_id'])}</code> [{_esc(o['status'])}] · {_esc(_format_order_amount(o))}\n"
                f"  {_esc(o['plan_name'])} · <code>{_esc(o['email'])}</code> · tg:<code>{o['telegram_id']}</code>{key_line}"
            )
        self._api.send_message(
            chat_id,
            "\n\n".join(lines),
            reply_markup={"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
        )

    # --- Ads Request Form Flow ---

    def _start_ads_form(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        self._save_ad_draft(tg_id, {})
        self._db.update_user_state(tg_id, state="ads_project")
        text = (
            "📝 <b>Заявка на рекламу — шаг 1 из 3</b>\n\n"
            "Напишите <b>название проекта / бренда</b> и <b>ссылку</b> "
            "(сайт, Telegram-канал, бот, YouTube и т.п.)."
        )
        markup = {"inline_keyboard": [[{"text": "❌ Отменить", "callback_data": "menu"}]]}
        self._send_or_edit(chat_id, edit_message_id, text, markup)

    def _handle_ads_form_input(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        raw_text: str,
    ) -> None:
        state = str(user.get("state") or "")
        value = raw_text.strip()
        if not value:
            self._api.send_message(chat_id, "Пожалуйста, отправьте текстовое сообщение.")
            return

        draft = self._get_ad_draft(tg_id)

        if state == "ads_project":
            draft["project"] = value[:500]
            self._save_ad_draft(tg_id, draft)
            self._db.update_user_state(tg_id, state="ads_details")
            self._api.send_message(
                chat_id,
                (
                    "📝 <b>Заявка на рекламу — шаг 2 из 3</b>\n\n"
                    "Опишите <b>текст баннера / пожелания</b> и укажите <b>желаемый срок или бюджет</b> "
                    "(например: баннер в боковой панели на 30 дней, бюджет 5 000 ₽)."
                ),
                reply_markup={"inline_keyboard": [[{"text": "❌ Отменить", "callback_data": "menu"}]]},
            )
            return

        if state == "ads_details":
            draft["details"] = value[:1500]
            self._save_ad_draft(tg_id, draft)
            self._db.update_user_state(tg_id, state="ads_contact")
            uname = str(user.get("username") or "").strip()
            tg_btn_label = f"✅ Использовать @{uname}" if uname else "✅ Использовать мой Telegram"
            self._api.send_message(
                chat_id,
                (
                    "📝 <b>Заявка на рекламу — шаг 3 из 3</b>\n\n"
                    "Укажите <b>контакт для связи</b> (Telegram, email или другой способ) "
                    "или нажмите кнопку ниже."
                ),
                reply_markup={
                    "inline_keyboard": [
                        [{"text": tg_btn_label, "callback_data": "ads:use_tg"}],
                        [{"text": "❌ Отменить", "callback_data": "menu"}],
                    ]
                },
            )
            return

        if state == "ads_contact":
            self._submit_ad_request(chat_id, tg_id, user, value[:300])

    def _submit_ad_request(
        self,
        chat_id: int,
        tg_id: int,
        user: dict[str, Any],
        contact: str,
    ) -> None:
        draft = self._get_ad_draft(tg_id)
        project = str(draft.get("project") or "—").strip()
        details = str(draft.get("details") or "—").strip()
        clean_contact = contact.strip() or f"Telegram ID: {tg_id}"

        req = self._db.create_ad_request(
            telegram_id=tg_id,
            username=str(user.get("username") or ""),
            first_name=str(user.get("first_name") or ""),
            project=project,
            details=details,
            contact=clean_contact,
        )
        self._clear_ad_draft(tg_id)
        self._db.update_user_state(tg_id, state="idle")

        self._api.send_message(
            chat_id,
            (
                f"✅ <b>Заявка на рекламу принята!</b>\n"
                f"Номер заявки: <code>{_esc(req['request_id'])}</code>\n\n"
                f"🏷 <b>Проект:</b> {_esc(project)}\n"
                f"📋 <b>Детали:</b> {_esc(details)}\n"
                f"📞 <b>Контакт:</b> {_esc(clean_contact)}\n\n"
                "Мы рассмотрим заявку и ответим вам прямо здесь в боте."
            ),
            reply_markup={"inline_keyboard": [[{"text": "⬅️ В главное меню", "callback_data": "menu"}]]},
        )
        self._notify_admins_about_ad_request(req)

    def _notify_admins_about_ad_request(self, req: dict[str, Any]) -> None:
        if not self._cfg.admin_ids:
            return
        uname = str(req.get("username") or "").strip()
        first_name = str(req.get("first_name") or "").strip()
        tg_id = int(req["telegram_id"])
        sender_label = f"{first_name} (@{uname})" if uname and first_name else (f"@{uname}" if uname else (first_name or f"ID {tg_id}"))
        profile_url = f"https://t.me/{uname}" if uname else f"tg://user?id={tg_id}"

        text = (
            f"📣 <b>Новая заявка на рекламу</b> <code>{_esc(req['request_id'])}</code>\n\n"
            f"👤 <b>От:</b> {_esc(sender_label)} (<code>{tg_id}</code>)\n"
            f"🏷 <b>Проект / ссылка:</b> {_esc(req['project'])}\n"
            f"📋 <b>Детали и условия:</b> {_esc(req['details'])}\n"
            f"📞 <b>Контакт:</b> {_esc(req['contact'])}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {"text": "✉️ Ответить в бот", "callback_data": f"ads:reply:{req['request_id']}"},
                    {"text": "✅ Обработано", "callback_data": f"ads:done:{req['request_id']}"},
                ],
                [{"text": "💬 Написать клиенту", "url": profile_url}],
            ]
        }
        for admin_id in self._cfg.admin_ids:
            try:
                self._api.send_message(admin_id, text, reply_markup=markup)
            except TelegramAPIError as exc:
                logger.warning("Failed to notify admin %s about ad request: %s", admin_id, exc)

    def _handle_admin_ads(
        self,
        chat_id: int,
        tg_id: int,
        *,
        edit_message_id: int | None = None,
    ) -> None:
        if not self.is_admin(tg_id):
            self._deny_non_admin(chat_id)
            return
        reqs = self._db.list_recent_ad_requests(limit=8)
        if not reqs:
            self._send_or_edit(
                chat_id,
                edit_message_id,
                "Заявок на рекламу пока нет.",
                {"inline_keyboard": [[{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}]]},
            )
            return
        lines = ["📣 <b>Последние заявки на рекламу</b>\n"]
        buttons: list[list[dict[str, str]]] = []
        for r in reqs:
            date_s = str(r.get("created_at") or "")[:16].replace("T", " ")
            uname = f"@{r['username']}" if r.get("username") else f"id:{r['telegram_id']}"
            st = "🆕" if r.get("status", "new") == "new" else "✅"
            lines.append(
                f"{st} <code>{_esc(r['request_id'])}</code> ({_esc(date_s)}) · {_esc(uname)}\n"
                f"  🏷 {_esc(r['project'])}\n"
                f"  📋 {_esc(r['details'])}\n"
                f"  📞 {_esc(r['contact'])}"
            )
            if r.get("status", "new") == "new":
                buttons.append(
                    [
                        {"text": f"✉️ Ответить {r['request_id'][-4:]}", "callback_data": f"ads:reply:{r['request_id']}"},
                        {"text": f"✅ Готово {r['request_id'][-4:]}", "callback_data": f"ads:done:{r['request_id']}"},
                    ]
                )
        buttons.append([{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}])
        self._send_or_edit(chat_id, edit_message_id, "\n\n".join(lines), {"inline_keyboard": buttons})
