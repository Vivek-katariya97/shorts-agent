@echo off
title Shorts Agent
cd /d "%~dp0"
rem Installs what is missing, then opens the app. A copy of requirements.txt shows what is installed.
if not exist ".venv\Scripts\python.exe" goto install
fc /b requirements.txt ".venv\installed.txt" >nul 2>nul
if errorlevel 1 goto packages
goto open

:install
echo Setting up Shorts Agent for the first time. This takes a few minutes and needs the internet.
set "PY=python"
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
%PY% -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>nul
if errorlevel 1 (
  echo.
  echo Python is missing or has the wrong version. The download page opens now.
  echo Install Python 3.12, 3.13 or 3.14, tick "Add to PATH", then double-click this file again.
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)
%PY% -m venv .venv
if errorlevel 1 goto failed

:packages
echo Installing what the app needs...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt ".venv\installed.txt" >nul
if not exist .env copy .env.example .env >nul
if not exist secrets mkdir secrets

:open
echo Opening Shorts Agent. This window closes by itself.
start "" ".venv\Scripts\pythonw.exe" -m agent.app
exit /b 0

:failed
echo.
echo The installation did not work. The lines above say why. Check the internet connection and try again.
pause
exit /b 1
