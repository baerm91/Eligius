@echo off
setlocal
title Eligius - Fotoliste aktualisieren
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\update-photo-index.ps1"
set "result=%errorlevel%"
pause
exit /b %result%
