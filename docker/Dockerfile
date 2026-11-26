# PostgreSQL and TimescaleDB are supplied together by the upstream database image.
# Database creation is performed by its entrypoint at runtime using POSTGRES_*.
FROM timescale/timescaledb:latest-pg17 AS database
COPY docker/initdb/010-timescaledb.sql /docker-entrypoint-initdb.d/010-timescaledb.sql

# Separate one-shot worker: Python dependencies are not database installations.
FROM ghcr.io/astral-sh/uv:0.12.19 AS uv
FROM python:3.14-slim AS ingestion
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
RUN uv pip install --system --no-cache \
    "SQLAlchemy==2.1.6" "psycopg[binary]==3.3.6" "python-dotenv==1.2.4"
COPY src/ai_drought_agent/__init__.py /app/src/ai_drought_agent/__init__.py
COPY src/ai_drought_agent/app/database/models.py src/ai_drought_agent/app/database/configuration.py /app/src/ai_drought_agent/app/database/
COPY scripts/ingestion_common.py scripts/create_tables.py scripts/import_historical.py scripts/download_gap_data.py scripts/bootstrap_database.py /app/scripts/
COPY scripts/sql/002_historical.sql /app/scripts/sql/002_historical.sql
CMD ["python", "scripts/bootstrap_database.py"]
