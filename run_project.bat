@echo off
rem Starts the FastAPI backend, the Streamlit app and (if Docker Desktop is running) nginx.
cd /d "%~dp0"
start "Recruitment API (port 8000)" cmd /k ".venv\Scripts\python.exe -m uvicorn src.api.main:app --host 0.0.0.0 --port 8000"
timeout /t 5 /nobreak >nul
start "Recruitment App (port 8501)" cmd /k ".venv\Scripts\python.exe -m streamlit run app.py --server.headless true"
docker compose up -d >nul 2>&1
if errorlevel 1 (
  echo nginx not started: start Docker Desktop, then run  docker compose up -d
) else (
  echo nginx running:   http://localhost:8080   ^(app^)   http://localhost:8080/api/docs   ^(API^)
)
echo Backend: http://localhost:8000/docs
echo App:     http://localhost:8501
echo Mailbox invitation links open on http://localhost:8080 ^(needs nginx^)
