@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run START.cmd first to prepare Python.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m app.owner_setup %*
set "registration_result=%errorlevel%"
pause
exit /b %registration_result%
