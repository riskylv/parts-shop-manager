@echo off
cd /d "%~dp0"
title Shop App - first-time install
set PY=py
where py >nul 2>nul || set PY=python
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo.
  echo Python is not installed on this computer.
  echo 1. Go to https://www.python.org/downloads/ and install Python.
  echo 2. On the first install screen, tick "Add python.exe to PATH".
  echo 3. Then double-click this file again.
  echo.
  pause
  exit /b
)
echo Installing what the app needs. This takes a minute and needs internet once...
%PY% -m pip install --upgrade pip >nul 2>nul
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Something went wrong. Check the internet connection and try again.
  pause
  exit /b
)
echo.
echo Done. Now double-click "2 Start Shop App.bat".
pause
