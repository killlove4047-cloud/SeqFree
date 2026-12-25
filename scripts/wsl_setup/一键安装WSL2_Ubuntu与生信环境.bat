@echo off
chcp 65001 >nul
title SeqFree - 重启后一键部署 WSL2 Ubuntu 与生信环境
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0post_reboot_setup_wsl.ps1"
echo.
pause
