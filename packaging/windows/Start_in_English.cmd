@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0runs" mkdir "%~dp0runs"
> "%~dp0runs\.ui-language" echo en
if errorlevel 1 (
  echo Cannot save the language setting. Extract SeqFree to a writable folder.
  pause
  exit /b 1
)
start "" "%~dp0SeqFree.exe"
