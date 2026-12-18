@echo off
cd /d "%~dp0"
title Shop App (other devices allowed) - keep this window open
set PY=py
where py >nul 2>nul || set PY=python
%PY% -c "import flask, waitress, reportlab, pypdf, openpyxl, cryptography, xlsxwriter, msoffcrypto" >nul 2>nul
if errorlevel 1 (
  echo The app is not installed yet. Double-click "1 Install (first time only).bat" first.
  pause
  exit /b
)
%PY% run.py --lan
pause
