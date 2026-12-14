#!/bin/bash
# Monitor de Lavouras — dê dois cliques (Mac) ou rode: bash iniciar-mac-linux.command
cd "$(dirname "$0")"
abrir() { (command -v open >/dev/null && open "$1") || (command -v xdg-open >/dev/null && xdg-open "$1") || echo "Abra $1"; }
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  echo "Iniciando com Docker…"
  docker compose up -d --build && { abrir http://localhost:8000; echo "Rodando em http://localhost:8000 (parar: docker compose down)"; exit 0; }
fi
echo "Docker não encontrado ou parado. Usando Python…"
PY=$(command -v python3 || command -v python) || { echo "Instale o Docker Desktop ou o Python 3.10+."; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
. .venv/bin/activate && pip install -q -r requirements.txt
( sleep 3; abrir http://localhost:8000 ) &
exec python -m uvicorn app.main:app --port 8000
