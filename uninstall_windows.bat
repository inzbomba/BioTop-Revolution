@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where powershell >nul 2>nul
if errorlevel 1 goto :no_ps

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows.ps1" -Mode uninstall %*
set "EC=%errorlevel%"
if not "%EC%"=="0" (
  echo.
  echo [BioTop Studio] Uninstaller exited with code %EC%.
  pause
  exit /b %EC%
)
exit /b 0

:no_ps
echo [BioTop Studio ERROR] PowerShell was not found on PATH.
pause
exit /b 1
