# GameEdit v1.0.0 — Gaming Sensitivity, Utilities & Windows Tweaks Suite

Десктопное приложение для Windows (`Python` + `PyWebView`), объединяющее инструменты настройки аима, конфигов и оптимизации Windows.

## Скачать
- **[GameEdit 1.0.0 — установщик для Windows](https://github.com/warfsharf-bot/GameEdit/releases/latest)**
- Все версии и исходники: [GitHub Releases](https://github.com/warfsharf-bot/GameEdit/releases)

## Модули
1. **Конвертер сенсы (20 игр)**: CS2, VALORANT, Apex Legends, Overwatch 2, Warzone / BO6, Fortnite, Rainbow Six Siege, PUBG, Marvel Rivals, THE FINALS, Deadlock, Rust, Escape from Tarkov, Minecraft (Java), TF2, Quake, Destiny 2, Halo Infinite, KovaaK's, Aimlabs. Поддержка линейных, FOV-зависимых, экспоненциальных и кубических формул, `cm/360°`, `eDPI`, разного DPI и перевода сразу во все игры.
2. **Windows tweaks (15 твиков + обслуживание)**: игровые твики мыши и производительности (отключение акселерации, 6/11 1:1, залипание Shift, Game Mode, отключение Game DVR, схема питания, HAGS, Win32PrioritySeparation, NetworkThrottlingIndex) и базовые системные твики (телеметрия, Bing-поиск, прозрачность, автозагрузка, расширения файлов, меню Windows 11). Безопасный откат, запуск от администратора, очистка TEMP, сброс DNS, перезапуск Проводника и точка восстановления Windows.
3. **Профили и пресеты**: создание и хранение профилей (игра, сенса, DPI, мышь, коврик, заметки) + экспорт/импорт JSON.
4. **Игровые утилиты**:
   - Калькулятор ADS / прицелов (Focal Length 0% MD и произвольный Monitor Distance %).
   - Генератор прицелов (Crosshair Lab) с живым превью и экспортом в CS2 / VALORANT.
   - Генератор `autoexec.cfg` для CS2 с сохранением файла.
   - Калькулятор 4:3 / 16:10 Stretch (FOV, ширина моделей, нагрузка GPU, `m_yaw`).
5. **Настройки про-игроков**: база 32 киберспортсменов с поиском, фильтрами, живым сравнением с вашим `cm/360°` и переносом в конвертер.

## Запуск и сборка
- **Быстрый запуск**: [run.bat](run.bat) или `.\.venv\Scripts\python.exe main.py`
- **Готовый `.exe`**: `dist\GameEdit\GameEdit.exe` (пересборка через `build_exe.bat`)
- **Тесты**: `.\.venv\Scripts\pytest.exe -v`
