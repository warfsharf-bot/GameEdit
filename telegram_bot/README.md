# GameEdit — Telegram-бот (Поддержка автора + Тикеты + Заявки на рекламу)

Автономный Telegram-бот на чистом Python (только стандартная библиотека, без `pip install`).
Все функции **GameEdit** полностью бесплатны — бот принимает добровольную поддержку автора (донаты), заявки на размещение рекламы и обращения в поддержку.

## Суммы поддержки по умолчанию
- `99 ₽` / `50 ⭐`
- `299 ₽` / `150 ⭐`
- `599 ₽` / `300 ⭐`
- 🧡 **DonationAlerts** — задаётся через `DONATIONALERTS_URL` в `telegram_bot/.env`

## Способы поддержки
1. **⭐ Telegram Stars (`ENABLE_STARS=1`)** — работает сразу из коробки.
2. **🧡 DonationAlerts (`DONATIONALERTS_URL=...`)** — внешняя кнопка доната.
3. **⚡ Tribute / 💳 Lava.top / 💸 СБП / 💳 ЮKassa** — опционально через `.env`.

## Запуск
1. Скопируйте `telegram_bot/.env.example` → `telegram_bot/.env` и укажите `BOT_TOKEN` и `ADMIN_TELEGRAM_IDS` (узнать свой ID можно командой `/myid`).
2. Запустите `telegram_bot\run_bot.bat` (или `python -m telegram_bot.bot`).

## Команды пользователей
- `/start` / `/donate` — главное меню и поддержка автора (поддерживаются deep-link: `/start coffee`, `boost`, `legend`)
- `/download` — скачать GameEdit для Windows
- `/support` — написать в поддержку
- `/help` — о программе и помощь

## Команды владельца (только `ADMIN_TELEGRAM_IDS`)
- `/admin` — статистика пользователей, донатов, тикетов и заявок на рекламу
- `/orders` — последние 10 донатов
- `/find запрос` — поиск донатов по Telegram ID / номеру
- `/ads` — заявки на размещение рекламы
- `/tickets` — обращения в поддержку
- `/myid` — узнать свой Telegram ID
