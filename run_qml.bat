@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_qml.ps1"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo Launch failed or app exited abnormally ^(exit code %RC%^). See messages above.
  pause
  exit /b %RC%
)
exit /b 0
