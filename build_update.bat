@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [GameEdit] Create .venv first via run.bat.
    exit /b 1
)

echo [1/2] Building GameEdit.exe via PyInstaller...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean GameEdit.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed!
    exit /b 1
)

echo [2/2] Packaging portable update ZIP + Ed25519 manifest (no Setup required)...
".venv\Scripts\python.exe" "owner_tools\package_update.py" %*
if errorlevel 1 (
    echo [ERROR] Update packaging failed!
    exit /b 1
)

echo.
echo [GameEdit] Done! Upload files from dist\updates\ to your GitHub Release.
pause
endlocal
