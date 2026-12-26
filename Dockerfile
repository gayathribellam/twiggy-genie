FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m genie && mkdir /state && chown genie /state
COPY cutover.py storage.py planner.py catalogue.py server.py index.html ./
COPY data ./data
COPY assets ./assets
USER genie
ENV GENIE_DB=/state/genie.db
EXPOSE 8000
CMD ["sh","-c","exec uvicorn cutover:app --host 0.0.0.0 --port ${PORT:-8000}"]

