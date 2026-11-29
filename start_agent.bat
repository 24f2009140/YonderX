@echo off
REM YonderX Local Agent Startup Script
REM Run this from the local_agent directory
cd /d "%~dp0local_agent"
echo Starting YonderX Local Agent...
python agent.py run
pause
