@echo off
title Chess Training System - Desktop GUI
cd /d "%~dp0"

echo.
echo  Checking Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo  [ERROR] Python not found. Install from https://www.python.org/downloads/
    pause & exit /b 1
)

echo  Checking dependencies...
python -c "import chess, tkinter, edge_tts, pygame" >nul 2>&1
if %errorlevel% neq 0 (
    echo  [INFO] Installing missing packages...
    pip install python-chess edge-tts pygame anthropic
)

echo  Starting Desktop GUI...
echo.
python ui_desktop.py
if %errorlevel% neq 0 (
    echo.
    echo  [ERROR] Something went wrong. Check error above.
    pause
)
