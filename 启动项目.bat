@echo off
rem ============================================
rem  One-click start: bentiagent API + Web UI
rem  http://127.0.0.1:8000
rem ============================================
cd /d "%~dp0"
start "agent-api" /min .venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
echo Waiting for service to start...
timeout /t 5 /nobreak >nul
start http://127.0.0.1:8000
echo Done. If the page did not open, visit http://127.0.0.1:8000 manually.