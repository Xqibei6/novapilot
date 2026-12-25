@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0start.ps1" -Mode prod -OpenBrowser
if errorlevel 1 pause
