@echo off
setlocal
cd /d "%~dp0"
title TD Radar Control Panel

set "INSTALLED=%LOCALAPPDATA%\Programs\TD Radar\tdradar.exe"

if exist "%~dp0dist\tdradar\tdradar.exe" (
    wscript "%~dp0run_panel.vbs"
    exit /b 0
)

if exist "%INSTALLED%" (
    wscript "%~dp0run_panel.vbs"
    exit /b 0
)

where python >nul 2>nul
if errorlevel 1 (
    echo TD Radar was not found.
    echo Expected dist\tdradar\tdradar.exe or an installed TD Radar.
    pause
    exit /b 1
)

set "TD_RADAR_DATA=%~dp0data"
start "" /min python "%~dp0app\tdradar.py" panel --hide-console
exit /b 0
