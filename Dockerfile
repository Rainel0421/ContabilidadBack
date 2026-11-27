FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY backend ./backend
COPY frontend ./frontend
ENV PYTHONUNBUFFERED=1
RUN useradd --create-home appuser
USER appuser
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --preload --workers 2 --threads 4 --timeout 60 app:application"]
