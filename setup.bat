@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)"
if errorlevel 1 (
  echo Please install Python 3.12 or newer, up to 3.14, from python.org, tick "Add to PATH", then run this again.
  pause
  exit /b 1
)
if not exist .venv %PY% -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Installation failed. Read the last lines above for the cause.
  pause
  exit /b 1
)
if not exist .env copy .env.example .env >nul
if not exist secrets mkdir secrets
echo.
echo Done. Put your two keys in .env, and put the OAuth file at secrets\client_secret.json
notepad .env
pause
