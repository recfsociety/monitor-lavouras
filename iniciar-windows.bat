@echo off
chcp 65001 >nul
title Monitor de Lavouras
cd /d "%~dp0"

where docker >nul 2>nul
if errorlevel 1 goto python
echo Iniciando com Docker...
docker compose up -d --build
if not errorlevel 1 goto abrir

:python
echo Docker nao encontrado ou parado. Tentando com Python...
where python >nul 2>nul
if errorlevel 1 (
  echo Instale o Docker Desktop ou o Python 3.10+ e rode de novo.
  pause
  exit /b 1
)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
start "Monitor de Lavouras" /min cmd /c ".venv\Scripts\python -m uvicorn app.main:app --port 8000"
timeout /t 5 >nul

:abrir
start "" http://localhost:8000
echo Monitor de Lavouras rodando em http://localhost:8000
pause
