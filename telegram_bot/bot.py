"""Main long-polling entry point for the GameEdit Telegram Bot (Support Author, Support Tickets & Ads).

Usage:
  python telegram_bot/bot.py
  python -m telegram_bot.bot
"""

from __future__ import annotations

import logging
import signal
import sys
import time
from pathlib import Path

# Allow running both `python telegram_bot/bot.py` and `python -m telegram_bot.bot`
_THIS_DIR = Path(__file__).resolve().parent
_PARENT_DIR = _THIS_DIR.parent
if str(_PARENT_DIR) not in sys.path:
    sys.path.insert(0, str(_PARENT_DIR))

from telegram_bot.config import load_config  # noqa: E402
from telegram_bot.db import BotDatabase  # noqa: E402
from telegram_bot.handlers import GameEditBotRouter  # noqa: E402
from telegram_bot.tg_api import TelegramAPIError, TelegramBotAPI  # noqa: E402
from telegram_bot.webhooks import PaymentWebhookProcessor, WebhookServer  # noqa: E402


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def run_forever(env_file: Path | None = None) -> int:
    _setup_logging()
    logger = logging.getLogger("gameedit.bot")

    try:
        cfg = load_config(env_file)
    except ValueError as exc:
        logger.error("Ошибка конфигурации: %s", exc)
        return 1

    db = BotDatabase(cfg.db_path)
    api = TelegramBotAPI(cfg.bot_token)
    router = GameEditBotRouter(cfg, db, api)
    webhook_server: WebhookServer | None = None
    if cfg.has_webhooks:
        processor = PaymentWebhookProcessor(cfg, db, api)
        webhook_server = WebhookServer(processor, host=cfg.webhook_host, port=cfg.webhook_port)
        webhook_server.start()

    stop_requested = False

    def _on_signal(signum: int, _frame: object) -> None:
        nonlocal stop_requested
        logger.info("Получен сигнал %s — завершаем работу бота...", signum)
        stop_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_signal)

    try:
        me = api.get_me()
        bot_username = me.get("username", "unknown")
        methods = []
        if cfg.has_tribute:
            methods.append("Tribute(СБП)")
        if cfg.has_lava:
            methods.append("Lava.top(СБП)")
        if cfg.enable_stars:
            methods.append("Stars")
        if cfg.has_sbp:
            methods.append("СБП(ручной)")
        if cfg.has_yookassa:
            methods.append("ЮKassa")
        logger.info(
            "Бот @%s запущен! Способы поддержки: %s | Варианты: %s | Админы: %s | БД: %s",
            bot_username,
            "+".join(methods) or "DonationAlerts",
            ", ".join(f"{p.short_alias}={p.price_rub}₽/{p.price_stars}⭐" for p in cfg.plans),
            sorted(cfg.admin_ids) or "не заданы",
            cfg.db_path,
        )
        try:
            api.set_my_commands(
                [
                    {"command": "start", "description": "Главное меню и поддержка автора"},
                    {"command": "donate", "description": "Поддержать автора GameEdit"},
                    {"command": "download", "description": "Скачать GameEdit для Windows"},
                    {"command": "support", "description": "Написать в поддержку"},
                    {"command": "help", "description": "О программе и помощь"},
                ]
            )
        except TelegramAPIError as exc:
            logger.warning("setMyCommands failed: %s", exc)

        offset = db.get_last_update_id() + 1 if db.get_last_update_id() > 0 else None
        backoff = 1.0

        while not stop_requested:
            try:
                updates = api.get_updates(offset=offset, timeout=cfg.poll_timeout)
                backoff = 1.0
            except TelegramAPIError as exc:
                logger.warning("Ошибка getUpdates (%s). Повтор через %.1fс...", exc, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue
            except Exception as exc:
                logger.exception("Неожиданная ошибка polling: %s", exc)
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue

            for upd in updates:
                upd_id = int(upd.get("update_id") or 0)
                try:
                    router.handle_update(upd)
                except Exception:
                    logger.exception("Ошибка при обработке update_id=%s", upd_id)
                if upd_id > 0:
                    offset = upd_id + 1
                    db.set_last_update_id(upd_id)
    finally:
        if webhook_server is not None:
            webhook_server.stop()
        db.close()
        logger.info("Бот остановлен.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_forever())
