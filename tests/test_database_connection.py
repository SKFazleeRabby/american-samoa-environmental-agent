import os
import unittest
from pathlib import Path

import psycopg
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env", override=True)


class DatabaseConnectionTest(unittest.TestCase):
    def test_database_connection(self):
        database_url = os.getenv("DATABASE_URL")
        self.assertTrue(database_url, "DATABASE_URL is missing from .env")

        with psycopg.connect(database_url, connect_timeout=10) as connection:
            result = connection.execute("SELECT 1").fetchone()

        self.assertEqual(result, (1,))


if __name__ == "__main__":
    unittest.main()