@echo off
title Lanbeam - LAN File Drop
cd /d "%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (
  python lanbeam.py --menu
) else (
  where py >nul 2>nul
  if %errorlevel%==0 (
    py -3 lanbeam.py --menu
  ) else (
    echo Python not found. Install Python 3.9+ from https://python.org
    echo.
    pause
    exit /b 1
  )
)
echo.
pause
