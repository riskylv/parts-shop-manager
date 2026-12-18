@echo off
cd /d "%~dp0"
title Shop App - start with Windows
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Shop App.lnk"
if exist "%LNK%" (
  del "%LNK%"
  echo The shop app will NO LONGER start by itself when this computer is switched on.
  echo Double-click this file again to switch that back on.
  pause
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $s.TargetPath=(Join-Path (Get-Location) '2 Start Shop App.bat'); $s.WorkingDirectory=(Get-Location).Path; $s.WindowStyle=7; $s.Save()"
if exist "%LNK%" (
  echo Done. From now on the shop app starts by itself when this computer is switched on,
  echo and the browser opens on the screen where staff tap their name.
  echo Double-click this file again to switch that off.
) else (
  echo That did not work on this computer. Start the app with "2 Start Shop App.bat" each morning instead.
)
pause
