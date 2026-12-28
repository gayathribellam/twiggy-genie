FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m genie && mkdir /state && chown genie /state
COPY backend ./backend
COPY data ./data
COPY frontend ./frontend
USER genie
ENV GENIE_DB=/state/genie.db
EXPOSE 8000
CMD ["sh","-c","exec uvicorn backend.server:app --host 0.0.0.0 --port ${PORT:-8000}"]

