FROM python:3.12-slim AS base
LABEL authors="thanh"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FLASK_APP=wsgi.py

WORKDIR /app

COPY requirements.txt requirements-dev.txt requirements.lock ./
RUN pip install -r requirements.lock

# --- Dev: thêm pytest/ruff. Code được bind mount lúc chạy, không COPY ---
FROM base AS dev
RUN pip install -r requirements-dev.txt -c requirements.lock

# --- Production: stage cuối, là mặc định khi build không chỉ định target ---
FROM base AS prod
COPY . .
RUN useradd --create-home --uid 10001 appuser
USER appuser
EXPOSE 5000
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "wsgi:app"]