@echo off
setlocal enabledelayedexpansion
title YonderX Launcher
cd /d "%~dp0"

echo === YonderX ===

REM 1. Ensure backend/.env exists
if not exist "backend\.env" (
    copy "backend\.env.example" "backend\.env" >nul
)

REM 2. Start backend in background if port 5000 is not listening
netstat -ano | findstr ":5000 " | findstr "LISTENING" >nul
if errorlevel 1 (
    echo Starting YonderX Backend...
    start "YonderX Backend" /min cmd /c "cd /d "%~dp0backend" && python run.py"
    timeout /t 2 /nobreak >nul
) else (
    echo YonderX Backend already running on port 5000.
)

REM 3. Open Web UI
start "" "http://localhost:5000"

REM 4. If not paired yet, prompt once for pairing code & main workspace folder
if not exist "local_agent\yonderx_agent.json" (
    echo.
    echo First-time setup:
    echo   In the browser that just opened:
    echo   Sign in ^> Devices ^> + Add Device ^> copy the 8-character code.
    echo.
    set /p PAIR_CODE=Enter 8-character pairing code: 
    cd /d "%~dp0local_agent"
    python agent.py pair --code "!PAIR_CODE!" --server http://localhost:5000
    if errorlevel 1 (
        echo Pairing failed. Re-run YonderX.bat to try again.
        pause
        exit /b 1
    )
)

REM 5. Start Local Agent in the background (detached, singleton-locked)
echo Starting YonderX Local Agent in background...
cd /d "%~dp0local_agent"
python agent.py start

echo.
echo YonderX is running in the background. You can close this window.
echo Web UI: http://localhost:5000
timeout /t 4 >nul
