import os
import unittest
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from ai_drought_agent.app.database.configuration import connection_url


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env", override=True)


class DatabaseConnectionTest(unittest.TestCase):
    def test_database_connection(self):
        def setting(name, default=''):
            return os.getenv(name, os.getenv(name.lower(), default))
        database_url = connection_url(setting('DATABASE_URL'), name=setting('DB_NAME', 'drought'),
            user=setting('DB_USER', setting('DB_UUSER', 'drought')), password=setting('DB_PASSWORD'),
            host=setting('DB_HOST', 'localhost'), port=setting('DB_PORT', '5432'))
        database_url = database_url.set(drivername='postgresql').render_as_string(hide_password=False)

        with psycopg.connect(database_url, connect_timeout=10) as connection:
            result = connection.execute("SELECT 1").fetchone()

        self.assertEqual(result, (1,))


if __name__ == "__main__":
    unittest.main()
