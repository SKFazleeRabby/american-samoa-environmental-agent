# Only the ingestion worker needs a custom image; infrastructure images are in compose.yaml.
FROM ghcr.io/astral-sh/uv:0.12.19 AS uv
FROM python:3.14-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
RUN uv pip install --system --no-cache \
    "SQLAlchemy==2.1.6" "psycopg[binary]==3.3.6" "python-dotenv==1.2.4"
COPY src/ai_drought_agent/__init__.py /app/src/ai_drought_agent/__init__.py
COPY src/ai_drought_agent/app/database/models.py src/ai_drought_agent/app/database/configuration.py /app/src/ai_drought_agent/app/database/
COPY scripts/ingestion_common.py scripts/create_tables.py scripts/import_historical.py scripts/download_gap_data.py scripts/gap_pipeline.py scripts/noaa_awc.py scripts/noaa_gml.py scripts/fetch_noaa_weather.py scripts/bootstrap_database.py /app/scripts/
COPY scripts/sql/002_historical.sql /app/scripts/sql/002_historical.sql
COPY scripts/sql/001_rag.sql /app/scripts/sql/001_rag.sql
COPY scripts/sql/003_dashboard_reads.sql /app/scripts/sql/003_dashboard_reads.sql
COPY scripts/sql/004_explorer_pairs.sql /app/scripts/sql/004_explorer_pairs.sql
COPY scripts/sql/005_partial_observations.sql /app/scripts/sql/005_partial_observations.sql
COPY scripts/sql/006_available_daily.sql /app/scripts/sql/006_available_daily.sql
CMD ["python", "scripts/bootstrap_database.py"]
