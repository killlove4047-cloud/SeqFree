@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONHOME="
set "PYTHONPATH=%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "runtime\python.exe" (
    echo 请先完整解压 SeqFree 3.2.0 完整便携包目录。
    pause
    exit /b 1
)
"runtime\python.exe" -s -m app.wsl_check
set "checkcode=%errorlevel%"
pause
exit /b %checkcode%
