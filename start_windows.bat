@echo off
setlocal
chcp 65001 >nul
title BioTop Studio
cd /d "%~dp0"

echo.
echo   ╔══════════════════════════════════════════════════════╗
echo   ║   BioTop Studio — 3D Bionic Topology Optimization    ║
echo   ╚══════════════════════════════════════════════════════╝
echo.

set "VENV_PY=%~dp0..\.venv\Scripts\python.exe"
if exist "%~dp0..\install_manifest.json" if exist "%VENV_PY%" goto :check_venv_py
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" goto :find_system_py

:check_venv_py
"%VENV_PY%" -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<(3,14) else 1)" >nul 2>nul
if errorlevel 1 goto :find_system_py
"%VENV_PY%" "%~dp0start.py" %*
set "EXIT_CODE=%errorlevel%"
goto :check_exit

:find_system_py
where py >nul 2>nul
if errorlevel 1 goto :try_path_python

for %%V in (3.12 3.11 3.13 3.10) do (
  py -%%V -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<(3,14) else 1)" >nul 2>nul
  if not errorlevel 1 (
    set "PY_TAG=%%V"
    goto :run_with_py_tag
  )
)
goto :try_path_python

:run_with_py_tag
py -%PY_TAG% "%~dp0start.py" %*
set "EXIT_CODE=%errorlevel%"
goto :check_exit

:try_path_python
where python >nul 2>nul
if errorlevel 1 goto :run_installer
python -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<(3,14) and 'WindowsApps' not in sys.executable else 1)" >nul 2>nul
if errorlevel 1 goto :run_installer
python "%~dp0start.py" %*
set "EXIT_CODE=%errorlevel%"
goto :check_exit

:run_installer
echo [BioTopo] Compatible Python 3.10-3.13 was not found. Starting guided Windows installer...
where powershell >nul 2>nul
if errorlevel 1 goto :no_powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_windows.ps1"
set "EXIT_CODE=%errorlevel%"
goto :check_exit

:no_powershell
echo [BioTopo ERROR] Python 3.10-3.13 (recommended 3.12) not found and PowerShell is unavailable.
echo Please install Python 3.12 from https://www.python.org/downloads/release/python-31210/
set "EXIT_CODE=1"

:check_exit
if not "%EXIT_CODE%"=="0" goto :failed
exit /b 0

:failed
echo.
echo [BioTopo] Launcher exited with error code %EXIT_CODE%.
if not defined BIOTOP_NO_PAUSE pause
exit /b %EXIT_CODE%
