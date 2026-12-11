import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.db.models import AuthStoreMigration, AuthUser, Campaign, Lead, Setting
from scripts.migrate_sqlite_to_postgres import migrate_sqlite_database


class SqliteToPostgresMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.source_path = Path(self.temp_dir.name) / "legacy.sqlite"
        self.source_engine = create_engine(f"sqlite:///{self.source_path}")
        Base.metadata.create_all(self.source_engine)
        self.target_engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.target_engine)
        self.addCleanup(self.source_engine.dispose)
        self.addCleanup(self.target_engine.dispose)

    def test_migrates_leads_and_password_hash_state_and_is_idempotent(self):
        source_session = sessionmaker(bind=self.source_engine)()
        source_session.add_all([
            Campaign(
                id="campaign-1",
                niche="dentistas",
                location="São Paulo, SP",
                status="completed",
            ),
            AuthUser(
                username_key="user",
                username="user",
                password_hash="test-hash",
                access_level="g_system",
                must_change_password=False,
                auth_version=3,
            ),
            AuthStoreMigration(key="users-json-to-database-v1"),
        ])
        source_session.add(
            Lead(
                id="lead-1",
                campaign_id="campaign-1",
                name="Empresa Exemplo",
                place_id="ChIJ-example",
            )
        )
        source_session.commit()
        source_session.close()

        result = migrate_sqlite_database(self.source_path, self.target_engine)
        target_session = sessionmaker(bind=self.target_engine)()
        user = target_session.query(AuthUser).one()
        lead = target_session.query(Lead).one()
        marker = target_session.query(AuthStoreMigration).one()
        target_session.close()

        self.assertFalse(result["already_migrated"])
        self.assertEqual(result["row_counts"]["leads"], 1)
        self.assertEqual(user.password_hash, "test-hash")
        self.assertFalse(user.must_change_password)
        self.assertEqual(user.auth_version, 3)
        self.assertEqual(lead.place_id, "ChIJ-example")
        self.assertEqual(marker.key, "users-json-to-database-v1")
        self.assertTrue(
            migrate_sqlite_database(self.source_path, self.target_engine)["already_migrated"]
        )

    def test_refuses_to_copy_over_existing_destination_data(self):
        target_session = sessionmaker(bind=self.target_engine)()
        target_session.add(Setting(key="existing", value="keep"))
        target_session.commit()
        target_session.close()

        with self.assertRaisesRegex(RuntimeError, "já contém dados"):
            migrate_sqlite_database(self.source_path, self.target_engine)

        target_session = sessionmaker(bind=self.target_engine)()
        self.assertEqual(target_session.query(Setting).one().value, "keep")
        target_session.close()


if __name__ == "__main__":
    unittest.main()
