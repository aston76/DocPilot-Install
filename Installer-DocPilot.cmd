@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Installer-DocPilot.ps1"
set "DocPilotExit=%ERRORLEVEL%"
if not "%DocPilotExit%"=="0" echo Installation interrompue. Consultez le message ci-dessus.
pause
exit /b %DocPilotExit%
