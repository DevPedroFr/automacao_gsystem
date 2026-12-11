import unittest
from unittest.mock import patch

from sqlalchemy import create_engine

from app.db import database


class DatabaseInitTests(unittest.TestCase):
    def test_postgres_urls_use_the_installed_psycopg2_driver(self):
        cases = {
            "postgres://user:pass@db:5432/app": "postgresql+psycopg2://user:pass@db:5432/app",
            "postgresql://user:pass@db:5432/app": "postgresql+psycopg2://user:pass@db:5432/app",
            "postgresql+psycopg://user:pass@db:5432/app": "postgresql+psycopg2://user:pass@db:5432/app",
        }

        for configured_url, expected_url in cases.items():
            with self.subTest(configured_url=configured_url):
                self.assertEqual(database._normalize_database_url(configured_url), expected_url)

    def test_database_initialization_does_not_replace_failed_database_with_sqlite(self):
        configured_engine = create_engine("sqlite://")

        with (
            patch.object(database, "engine", configured_engine),
            patch.object(
                database.Base.metadata,
                "create_all",
                side_effect=RuntimeError("database unavailable"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                database.init_db()
            self.assertIs(database.engine, configured_engine)

        configured_engine.dispose()


if __name__ == "__main__":
    unittest.main()
