# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN useradd --create-home --uid 10001 helmos

COPY backend/pyproject.toml backend/README.md backend/alembic.ini /app/backend/
COPY backend/helmos /app/backend/helmos
COPY backend/migrations /app/backend/migrations
COPY packs /app/packs
COPY evals /app/evals
RUN pip install -e /app/backend

USER helmos
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["sh", "-c", "helmos migrate && uvicorn helmos.api.app:app --host 0.0.0.0 --port 8000 --proxy-headers"]
