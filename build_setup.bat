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

echo [2/2] Compiling Windows Setup installer via Inno Setup 6...
set ISCC=
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"

if "%ISCC%"=="" (
    echo [ERROR] Inno Setup 6 (ISCC.exe) not found!
    echo Install via: winget install JRSoftware.InnoSetup
    exit /b 1
)

"%ISCC%" "installer\GameEdit.iss"
if errorlevel 1 (
    echo [ERROR] Inno Setup compilation failed!
    exit /b 1
)

echo.
echo [GameEdit] Setup built successfully! Check dist\installer\GameEdit_Setup_v1.0.0.exe
pause
endlocal
