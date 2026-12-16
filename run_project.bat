@echo off
rem Starts the FastAPI backend and the Streamlit app in two windows.
cd /d "%~dp0"
start "Recruitment API (port 8000)" cmd /k ".venv\Scripts\python.exe -m uvicorn src.api.main:app --port 8000"
timeout /t 5 /nobreak >nul
start "Recruitment App (port 8501)" cmd /k ".venv\Scripts\python.exe -m streamlit run app.py --server.headless true"
echo Backend: http://localhost:8000/docs
echo App:     http://localhost:8501
