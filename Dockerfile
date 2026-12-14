# Monitor de Lavouras — imagem única para Windows, Mac (Intel e Apple Silicon) e Linux
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/status')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
