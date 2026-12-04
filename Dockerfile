# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# ---- test image: `docker build --target test .` ------------------------------------------------
FROM base AS test
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt
COPY . .
CMD ["pytest"]

# ---- runtime image (default target) -------------------------------------------------------------
FROM base AS runtime
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# Containers are production by default: the app refuses to start with weak/missing configuration.
ENV ENVIRONMENT=production

RUN useradd --create-home --uid 1000 appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
STOPSIGNAL SIGTERM

# Readiness: the API answers AND the database is reachable (503 otherwise).
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# Same image, three roles (see docker-compose.yml):
#   api     : uvicorn (default CMD below)
#   migrate : python -m app.db.migrate     (one-shot, runs before api/worker)
#   worker  : python -m app.worker         (reminder scheduler)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "25"]
