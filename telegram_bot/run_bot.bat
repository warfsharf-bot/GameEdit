@echo off
chcp 65001 >nul
cd /d "%~dp0.."

if not exist "telegram_bot\.env" (
    echo [!] Файл telegram_bot\.env не найден.
    echo     Скопируйте telegram_bot\.env.example в telegram_bot\.env и заполните BOT_TOKEN и YOOKASSA_PROVIDER_TOKEN.
    pause
    exit /b 1
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m telegram_bot.bot
) else (
    python -m telegram_bot.bot
)
pause
