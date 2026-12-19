@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [GameEdit] Create .venv first via run.bat.
    exit /b 1
)

for /f "usebackq delims=" %%v in (`".venv\Scripts\python.exe" -c "from app import __version__; print(__version__)"`) do set "APP_VER=%%v"
if "%APP_VER%"=="" set "APP_VER=1.1.0"

echo [1/3] Building GameEdit.exe v%APP_VER% via PyInstaller...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean GameEdit.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed!
    exit /b 1
)

echo [2/3] Compiling Windows Setup installer (with in-place upgrade support) via Inno Setup 6...
set ISCC=
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"

if "%ISCC%"=="" (
    echo [ERROR] Inno Setup 6 (ISCC.exe) not found!
    echo Install via: winget install JRSoftware.InnoSetup
    exit /b 1
)

"%ISCC%" /DMyAppVersion=%APP_VER% "installer\GameEdit.iss"
if errorlevel 1 (
    echo [ERROR] Inno Setup compilation failed!
    exit /b 1
)

echo [3/3] Packaging portable no-Setup update ZIP + Ed25519 manifest...
".venv\Scripts\python.exe" "owner_tools\package_update.py" --version %APP_VER%
if errorlevel 1 (
    echo [ERROR] Portable update packaging failed!
    exit /b 1
)

echo.
echo [GameEdit] Build complete!
echo   Setup (install/upgrade): dist\installer\GameEdit_Setup_v%APP_VER%.exe
echo   In-app update package:   dist\updates\GameEdit_Update_v%APP_VER%.zip
pause
endlocal
