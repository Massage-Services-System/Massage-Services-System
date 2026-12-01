@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run START.cmd once to install the project, then run this file.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m app.bot
pause

