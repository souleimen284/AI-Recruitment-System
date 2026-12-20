@echo off
rem Starts the FastAPI backend (it also serves the web app) and, if Docker Desktop is running, nginx.
cd /d "%~dp0"
start "Recruitment API (port 8000)" cmd /k ".venv\Scripts\python.exe -m uvicorn src.api.main:app --host 0.0.0.0 --port 8000"
docker compose up -d >nul 2>&1
if errorlevel 1 (
  echo nginx not started: start Docker Desktop, then run  docker compose up -d
  echo App:  http://localhost:8000
) else (
  echo App:  http://localhost:8080
  echo API:  http://localhost:8080/api/docs
)
echo Interview links in the Inbox open on http://localhost:8080 ^(needs nginx^)
timeout /t 4 /nobreak >nul
start "" http://localhost:8080
