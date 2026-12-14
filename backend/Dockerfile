# Debian 13 base: its postgresql-client (pg_dump 17) can back up PostgreSQL 13–17 servers.
FROM python:3.12-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client fontconfig \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN useradd --create-home --uid 10001 oak && mkdir -p /data && chown -R oak:oak /data /app
USER oak
ENV DATA_DIR=/data
EXPOSE 8000
# API by default; the worker service overrides the command (see docker-compose.yml)
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --workers 2"]
