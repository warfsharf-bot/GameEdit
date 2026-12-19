# GameEdit v1.1.0 — Gaming Sensitivity, Utilities & Windows Tweaks Suite

Десктопное приложение для Windows (`Python 3.12` + `PyWebView`), объединяющее инструменты настройки аима, авто-оптимизации игр, прицелов, диагностики мыши и твиков Windows.

## Скачать
- **[GameEdit v1.1.0 — установщик для Windows](https://github.com/warfsharf-bot/GameEdit/releases/latest)**
- Все версии и исходники: [GitHub Releases](https://github.com/warfsharf-bot/GameEdit/releases)

## Модули
1. **Конвертер сенсы, ADS, 4:3 Stretch и CS2 Autoexec (20 игр)**:
   - Точный перенос сенсы (`cm/360°`, `eDPI`, разный DPI, матрица всех игр, история, FOV-зависимые/экспоненциальные/кубические формулы).
   - **Авто-чтение и запись сенсы напрямую в локальные конфиги 10 игр** (CS2 `.cfg`/`.vcfg`, Apex, Rust, R6S, PUBG, Warzone, Minecraft, Tarkov, Deadlock, TF2) с авто-бэкапом `.bak` и откатом.
   - Калькулятор ADS / прицелов (Focal Length 0% MD и Monitor Distance).
   - Калькулятор 4:3 / 16:10 Stretch (`m_yaw`, hFOV, нагрузка GPU) + конструктор `autoexec.cfg` для CS2 с установкой в папку игры.
2. **Хаб игр (14 шутеров)**: проверенные про-бинды, авто-оптимизация конфигов в 4 тирах (Слабый / Средний / Мощный ПК / Киберспорт) с бэкапом и откатом, а также база 32 про-игроков с живым сравнением `cm/360°`.
3. **Прицелы и Win32-оверлей**: редактор прицелов с 12 игровыми фонами, экспортом в CS2/VALORANT, каталогом 18 про-прицелов, глобальными хоткеями и бесплатным click-through Win32-оверлеем.
4. **Mouse Lab и Game Watcher**:
   - Тестер частоты опроса мыши (`Polling Rate Hz`) с live-графиком стабильности.
   - Детектор дабл-клика и износа свитчей (ЛКМ / ПКМ / СКМ).
   - 5-раундовый тест реакции (мс) и калибровка реального DPI сенсора.
   - **Game Watcher** — фоновый Win32-монитор 17 игр с авто-переключением прицела и авто-включением/выключением оверлея.
5. **Windows Tweaks**: 15 игровых и системных твиков с откатом, очисткой TEMP/DNS и точкой восстановления.
6. **Профили, темы и автообновление**: Google OAuth (PKCE), Конструктор тем, Ed25519 PRO-лицензии, обновление без сетапа и Telegram-бот продаж (`Stars` + `Tribute СБП` + `Lava.top СБП`).

## Запуск и сборка
- **Быстрый запуск**: [run.bat](run.bat) или `.\.venv\Scripts\python.exe main.py`
- **Веб-режим отладки**: `.\.venv\Scripts\python.exe main.py --web --port 8765 --no-elevate`
- **Сборка релиза (EXE + Setup + Update ZIP)**: [build_setup.bat](build_setup.bat)
- **Тесты**: `.\.venv\Scripts\python.exe -m pytest -q`
