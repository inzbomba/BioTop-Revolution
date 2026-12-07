@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 start.py %*
) else (
  where python >nul 2>nul
  if %errorlevel%==0 (
    python start.py %*
  ) else (
    echo [BioTopo ERROR] Python 3.10+ not found in PATH. Install Python 3.11 or 3.12 from https://www.python.org/downloads/
    pause
    exit /b 1
  )
)

if not %errorlevel%==0 (
  echo.
  echo [BioTopo] Launcher exited with error code %errorlevel%.
  pause
)
exit /b %errorlevel%
