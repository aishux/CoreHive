# CoreHive web dashboard + voice agent, for Google Cloud Run.
FROM python:3.12-slim

WORKDIR /app

# System certs are already present in slim; install deps first for caching.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

# App code + the pre-seeded corehive.db snapshot (dashboard reads it).
COPY . .

# Cloud Run provides $PORT (usually 8080). One worker keeps the SQLite store
# and Flask session key consistent; threads handle the background DM/post work.
ENV PORT=8080
CMD exec gunicorn -b :$PORT -w 1 --threads 8 --timeout 120 web.server:app
