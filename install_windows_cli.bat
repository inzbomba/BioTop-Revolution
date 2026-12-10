@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where powershell >nul 2>nul
if errorlevel 1 goto :no_powershell

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows.ps1" -Cli %*
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" goto :failed
goto :done

:no_powershell
echo [BioTopo ERROR] PowerShell was not found on PATH.
echo Please run `install_windows.ps1 -Cli` from Windows PowerShell.
set "EXIT_CODE=1"

:failed
echo.
echo [BioTopo] Terminal installer exited with error code %EXIT_CODE%.
pause
exit /b %EXIT_CODE%

:done
exit /b 0
