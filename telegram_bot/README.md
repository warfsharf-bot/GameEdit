# GameEdit PRO — Telegram-бот продаж (Stars + Tribute СБП + Lava.top СБП + Ed25519)

Автономный Telegram-бот на чистом Python (только стандартная библиотека, без `pip install`) для продажи лицензионных ключей **GameEdit PRO** **без ИП и самозанятости**, с обязательной привязкой каждого ключа к **Google email** покупателя.

## Способы оплаты (без ИП и самозанятости)
1. **⚡ Tribute (`TRIBUTE_API_KEY` + `TRIBUTE_URL_*`) — авто-СБП и карты РФ внутри Telegram**
   - Покупатель оплачивает по СБП прямо в мини-приложении `@tribute` → Tribute присылает подписанный HMAC-SHA256 вебхук на `POST /webhook/tribute` → бот мгновенно генерирует и отправляет ключ `GEPRO-...`.
   - Если клиент оплатил в Tribute до диалога с ботом, бот сам напишет ему и попросит Google email, после чего сразу выдаст привязанный ключ.
2. **💳 Lava.top (`LAVA_WEBHOOK_SECRET` + `LAVA_URL_*`) — авто-СБП и карты РФ через браузер**
   - Принимает СБП в рублях и карты РФ, вывод на РФ-карты/СБП/USDT.
   - По вебхуку `POST /webhook/lava` бот мгновенно подписывает ключ на `buyer.email`, присылает его в Telegram (если клиент известен) или выдаёт по команде `/claim user@gmail.com`.
3. **⭐ Telegram Stars (`ENABLE_STARS=1`)** — работает сразу из коробки без регистраций.
4. **💸 Ручной перевод по СБП / карте (`SBP_DETAILS=...`)** — покупатель отправляет чек, владелец нажимает «✅ Подтвердить и выдать ключ».
5. **💳 ЮKassa (`YOOKASSA_PROVIDER_TOKEN=...`)** — опционально, при переходе на НПД/ИП.

## Запуск за 1 минуту
1. Скопируйте `telegram_bot/.env.example` → `telegram_bot/.env` и укажите `BOT_TOKEN` и `ADMIN_TELEGRAM_IDS` (узнать свой ID можно командой `/myid`).
2. Запустите `telegram_bot\run_bot.bat` (или `python -m telegram_bot.bot`).
3. Для автоматических СБП-вебхуков (Tribute / Lava.top):
   - Укажите `WEBHOOK_PORT=8088` в `telegram_bot/.env` и проксируйте HTTPS на порт `8088` (Nginx / Caddy / Cloudflare Tunnel).
   - **Tribute:** вставьте `TRIBUTE_API_KEY`, ссылки `TRIBUTE_URL_*` и ID продуктов `TRIBUTE_PRODUCT_*`, а в настройках Tribute укажите Webhook URL `https://ваш-домен/webhook/tribute`.
   - **Lava.top:** вставьте `LAVA_WEBHOOK_SECRET`, ссылки `LAVA_URL_*` и ID офферов `LAVA_OFFER_*`, а в настройках Lava.top укажите Webhook URL `https://ваш-домен/webhook/lava`.
   - Проверка работы сервера: `GET https://ваш-домен/health` → `{"ok": true, "service": "gameedit-webhooks"}`.

## Команды покупателя
- `/start` — главное меню и выбор тарифа (поддерживаются deep-link: `/start plan_monthly`, `plan_yearly`, `plan_lifetime`)
- `/mykeys` — все оплаченные ключи
- `/claim user@gmail.com` — забрать ключ после оплаты через сайт Lava.top
- `/help` — инструкция по активации в GameEdit

## Команды владельца (только `ADMIN_TELEGRAM_IDS`)
- `/admin` — статистика пользователей, заказов, выручки в ₽ и ⭐
- `/mint monthly user@gmail.com` — выдать ключ вручную (`monthly` / `yearly` / `lifetime`)
- `/orders` — последние 10 оплаченных заказов
- `/find email_или_tg_id` — поиск заказов и ключей клиента
- `/myid` — узнать свой Telegram ID
