"""Shared configuration and database helpers; independent of model-provider settings."""
from __future__ import annotations

import math
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row
from sqlalchemy.engine import URL
from ai_drought_agent.app.database.configuration import connection_url

ROOT = Path(__file__).resolve().parents[1]


def configure(env_file: Path | None = None):
    load_dotenv(env_file or ROOT / '.env', override=False)


def setting(name: str, default: str = '') -> str:
    return os.getenv(name, os.getenv(name.lower(), default))


def database_url() -> URL:
    url = connection_url(setting('DATABASE_URL'), user=setting('DB_USER', setting('DB_UUSER', 'drought')),
                         password=setting('DB_PASSWORD'), host=setting('DB_HOST', 'localhost'),
                         port=setting('DB_PORT', '5432'), name=setting('DB_NAME', 'drought'))
    if url.get_backend_name() != 'postgresql':
        raise ValueError('Ingestion requires PostgreSQL / TimescaleDB')
    return url.set(drivername='postgresql+psycopg')


def connect():
    url = database_url()
    return psycopg.connect(url.set(drivername='postgresql').render_as_string(hide_password=False),
                          connect_timeout=int(setting('DATABASE_CONNECT_TIMEOUT_SECONDS', '5')),
                          row_factory=dict_row)


def number(value) -> float | None:
    if value is None or str(value).strip().lower() in {'', 'nan', 'na', 'null', 'none', 'm'}:
        return None
    result = float(value)
    if not math.isfinite(result):
        return None
    return result


def station_code(name: str) -> str:
    # Preserve the canonical names already used by application aliases and CSVs.
    return name.strip()


OBSERVATION_INSERT = '''
INSERT INTO observations
    (station_id, variable_id, interval_seconds, observed_at, local_date, value,
     quality_flag, completeness_pct, ingestion_source)
VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
ON CONFLICT (station_id, variable_id, interval_seconds, observed_at) DO NOTHING
'''

# Fill missing historical keys without replacing an existing measurement.
OBSERVATION_FILL = OBSERVATION_INSERT.replace('DO NOTHING', '''DO UPDATE SET
    value=EXCLUDED.value, quality_flag=EXCLUDED.quality_flag,
    completeness_pct=EXCLUDED.completeness_pct, ingestion_source=EXCLUDED.ingestion_source,
    local_date=EXCLUDED.local_date
WHERE (observations.value IS NULL OR observations.quality_flag IN ('missing','invalid'))
    AND EXCLUDED.value IS NOT NULL''')

# Gap acquisition keeps partial values and explicit empty outcomes. Better
# completeness may replace a partial value; complete existing values are retained.
OBSERVATION_GAP_FILL = OBSERVATION_INSERT.replace('DO NOTHING', '''DO UPDATE SET
    value=EXCLUDED.value, quality_flag=EXCLUDED.quality_flag,
    completeness_pct=EXCLUDED.completeness_pct, ingestion_source=EXCLUDED.ingestion_source,
    local_date=EXCLUDED.local_date
WHERE (
    ((observations.value IS NULL OR observations.quality_flag IN ('missing','invalid'))
      AND (EXCLUDED.value IS NOT NULL OR observations.value IS NULL))
    OR (observations.quality_flag='partial' AND EXCLUDED.value IS NOT NULL
        AND EXCLUDED.completeness_pct > COALESCE(observations.completeness_pct,0))
)
AND (observations.value, observations.quality_flag, observations.completeness_pct,
     observations.ingestion_source, observations.local_date)
    IS DISTINCT FROM
    (EXCLUDED.value, EXCLUDED.quality_flag, EXCLUDED.completeness_pct,
     EXCLUDED.ingestion_source, EXCLUDED.local_date)''')
