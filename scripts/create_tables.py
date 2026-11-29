"""Create application/RAG tables and the TimescaleDB observations hypertable (rerunnable)."""
import argparse
from pathlib import Path

from sqlalchemy import create_engine, text

from ingestion_common import ROOT, configure, database_url, setting
from ai_drought_agent.app.database.models import Base


def create_tables():
    engine = create_engine(database_url(), connect_args={
        'connect_timeout': int(setting('DATABASE_CONNECT_TIMEOUT_SECONDS', '5')),
    })
    try:
        with engine.begin() as connection:
            connection.execute(text('CREATE EXTENSION IF NOT EXISTS timescaledb'))
            Base.metadata.create_all(connection)
            rag_migration = (ROOT / 'scripts/sql/001_rag.sql').read_text(encoding='utf-8')
            for statement in rag_migration.split(';'):
                if statement.strip():
                    connection.exec_driver_sql(statement)
            migration = (ROOT / 'scripts/sql/002_historical.sql').read_text(encoding='utf-8')
            for statement in migration.split(';'):
                if statement.strip():
                    connection.exec_driver_sql(statement)
            connection.execute(text("SELECT create_hypertable('observations', 'observed_at', "
                                    "if_not_exists => TRUE, migrate_data => TRUE)"))
            # Execute as one script: PL/pgSQL function bodies contain semicolons.
            connection.exec_driver_sql((ROOT / 'scripts/sql/003_dashboard_reads.sql').read_text(encoding='utf-8'))
            connection.exec_driver_sql((ROOT / 'scripts/sql/004_explorer_pairs.sql').read_text(encoding='utf-8'))
            connection.exec_driver_sql((ROOT / 'scripts/sql/005_partial_observations.sql').read_text(encoding='utf-8'))
            connection.exec_driver_sql((ROOT / 'scripts/sql/006_available_daily.sql').read_text(encoding='utf-8'))
        print('Application tables, RAG schema and observations hypertable are ready.')
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    args = parser.parse_args()
    configure(args.env_file)
    create_tables()


if __name__ == '__main__':
    main()
