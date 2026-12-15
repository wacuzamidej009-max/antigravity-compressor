@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

echo ==============================================================
echo   Antigravity Commander v32.0 — Windows 1-Click Installer
echo ==============================================================
echo.

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERROR] Python 3.12+ не найден. Установите Python с https://python.org и повторите запуск.
        pause
        exit /b 1
    )
)

echo [1/4] Проверка версии Python...
%PY_CMD% -c "import sys; assert sys.version_info >= (3, 12), f'Требуется Python 3.12+, найден {sys.version}'; print('OK:', sys.version.split()[0])"
if errorlevel 1 (
    echo [ERROR] Нужен Python 3.12 или новее.
    pause
    exit /b 1
)

echo [2/4] Подготовка локального окружения (.venv)...
if not exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
    %PY_CMD% -m venv "%ROOT_DIR%\.venv"
)

set "VENV_PY=%ROOT_DIR%\.venv\Scripts\python.exe"
set "VENV_PYW=%ROOT_DIR%\.venv\Scripts\pythonw.exe"
if not exist "%VENV_PYW%" set "VENV_PYW=%VENV_PY%"

echo [3/4] Установка пакета antigravity-compressor (Pure-Python, без внешних зависимостей)...
"%VENV_PY%" -m pip install --no-build-isolation --no-deps -e "%ROOT_DIR%" >nul 2>nul
if errorlevel 1 (
    echo [INFO] Устанавливаю без pip-сети — запуск напрямую через PYTHONPATH=src.
)

echo [4/4] Быстрая самопроверка ядра и создание ярлыка на Рабочем столе...
set "PYTHONPATH=%ROOT_DIR%\src"
"%VENV_PY%" -m antigravity_compressor.cli doctor
if errorlevel 1 (
    echo [WARN] Диагностика завершилась с предупреждением, но запуск доступен.
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$Wsh = New-Object -ComObject WScript.Shell; " ^
    "$Desktop = [Environment]::GetFolderPath('Desktop'); " ^
    "$Shortcut = $Wsh.CreateShortcut((Join-Path $Desktop 'Antigravity Commander.lnk')); " ^
    "$Shortcut.TargetPath = '%VENV_PYW%'; " ^
    "$Shortcut.Arguments = '\"%ROOT_DIR%\launch_studio.pyw\"'; " ^
    "$Shortcut.WorkingDirectory = '%ROOT_DIR%'; " ^
    "$Shortcut.IconLocation = '%ROOT_DIR%\assets\antigravity.ico,0'; " ^
    "$Shortcut.Description = 'Antigravity Commander Studio — Умное сжатие и авто-маршрутизация'; " ^
    "$Shortcut.Save()" >nul 2>nul

if %errorlevel%==0 (
    echo [OK] Ярлык «Antigravity Commander» создан на Рабочем столе.
) else (
    echo [INFO] Не удалось создать ярлык автоматически; запускайте launch_studio.pyw вручную.
)

echo.
echo Установка завершена! Запускаю Antigravity Commander Studio...
start "" "%VENV_PYW%" "%ROOT_DIR%\launch_studio.pyw"
endlocal
exit /b 0
