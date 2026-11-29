@echo off
REM YonderX Backend Startup Script
cd /d "%~dp0backend"
echo Starting YonderX Backend on port 5000...
python run.py
pause
