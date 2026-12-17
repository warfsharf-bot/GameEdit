@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0\.."

echo ===========================================
echo   GameEdit PRO — Генератор ключей (Owner)
echo ===========================================
echo   1. PRO Месяц (30 дней)
echo   2. PRO Год (365 дней)
echo   3. PRO Навсегда (Lifetime)
echo ===========================================
set /p CHOICE="Выберите тариф (1-3): "
set PLAN=lifetime
if "%CHOICE%"=="1" set PLAN=monthly
if "%CHOICE%"=="2" set PLAN=yearly
if "%CHOICE%"=="3" set PLAN=lifetime

set /p EMAIL="Привязать к Gmail (Enter = универсальный ключ): "
set /p COUNT="Сколько ключей сгенерировать (Enter = 1): "
if "%COUNT%"=="" set COUNT=1

if "%EMAIL%"=="" (
    ".venv\Scripts\python.exe" owner_tools\generate_license.py --plan %PLAN% --count %COUNT%
) else (
    ".venv\Scripts\python.exe" owner_tools\generate_license.py --plan %PLAN% --count %COUNT% --email "%EMAIL%"
)

pause
endlocal
