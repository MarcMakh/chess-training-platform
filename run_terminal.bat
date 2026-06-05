@echo off
title Chess Training System - Terminal UI
cd /d "%~dp0"

echo.
echo  Checking Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo  [ERROR] Python not found. Install from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo  Checking dependencies...
python -c "import chess, rich" >nul 2>&1
if %errorlevel% neq 0 (
    echo  [INFO] Installing missing packages...
    pip install python-chess rich
)

echo  Starting Terminal UI...
echo.
python ui_terminal.py
if %errorlevel% neq 0 (
    echo.
    echo  [ERROR] Something went wrong. Check error above.
    pause
)
