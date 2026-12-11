@echo off
REM YonderX Local Agent Startup Script (detached background)
cd /d "%~dp0local_agent"
echo Starting YonderX Local Agent in background...
python agent.py start
pause
