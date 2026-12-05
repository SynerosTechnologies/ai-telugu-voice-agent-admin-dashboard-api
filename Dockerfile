FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# /data holds the SQLite auth database (users, roles, sessions). It is a named
# volume in deploy/docker-compose.yml, so it survives redeploys.
RUN useradd --system --uid 10010 --no-create-home appuser \
    && mkdir /data && chown appuser /data

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

USER appuser

ENV ENVIRONMENT=production \
    BACKEND_HOST=0.0.0.0 \
    BACKEND_PORT=8010 \
    AUTH_DB_PATH=/data/auth.db

EXPOSE 8010

# Healthy only when the read-only Postgres session works (/api/health is 503 otherwise).
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=6 \
    CMD python -c "import sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:8010/api/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
