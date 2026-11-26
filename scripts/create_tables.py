"""Create application tables and the TimescaleDB observations hypertable (rerunnable)."""
import argparse
from pathlib import Path

from sqlalchemy import create_engine, text

from ingestion_common import ROOT, configure, database_url
from ai_drought_agent.app.database.models import Base


def create_tables():
    engine = create_engine(database_url())
    try:
        with engine.begin() as connection:
            connection.execute(text('CREATE EXTENSION IF NOT EXISTS timescaledb'))
            Base.metadata.create_all(connection)
            migration = (ROOT / 'scripts/sql/002_historical.sql').read_text(encoding='utf-8')
            for statement in migration.split(';'):
                if statement.strip():
                    connection.exec_driver_sql(statement)
            connection.execute(text("SELECT create_hypertable('observations', 'observed_at', "
                                    "if_not_exists => TRUE, migrate_data => TRUE)"))
        print('Application tables and observations hypertable are ready.')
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
