@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [GameEdit] Run run.bat first or create .venv.
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean GameEdit.spec

echo.
echo [GameEdit] Build complete! Check dist\GameEdit\GameEdit.exe
pause
endlocal
