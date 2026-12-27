import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.database.migrate_labels import create_tag_tables, migrate_labels
from src.services.labels import find_labels
from tests.label_fixtures import create_legacy_labels


class LabelSchemaTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "labels.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        create_legacy_labels(self.db)

    def test_compaction_preserves_address_fields_and_shares_only_identical_details(self):
        self.db.executescript("""
            INSERT INTO addresses VALUES
                (13, 'eth', 'second', 5, 'deposit', 1, 9, NULL, '', 1, NULL, NULL, '2026-01-01', '2026-01-02'),
                (17, 'eth', 'empty', 5, 'deposit', 1, 9, '', '', 1, NULL, NULL, '2026-01-01', '2026-01-02'),
                (21, 'btc', 'inactive', 5, 'hot', 0, 9, 'example', 'note', 0, 75, 'verified', 't1', 't2');
        """)
        original = self.db.execute("SELECT * FROM addresses ORDER BY id").fetchall()
        known = self.db.execute("SELECT * FROM known_addresses ORDER BY id").fetchall()
        migrate_labels(self.path)
        migrate_labels(self.path)
        self.assertEqual(self.db.execute("SELECT * FROM addresses ORDER BY id").fetchall(), original)
        self.assertEqual(self.db.execute("SELECT * FROM known_addresses ORDER BY id").fetchall(), known)
        self.assertEqual(self.db.execute("SELECT count(*) FROM address_details").fetchone(), (3,))
        self.assertIsNone(self.db.execute("PRAGMA foreign_key_check").fetchone())
        with patch("src.database.labels.DATABASE_PATH", self.path):
            self.assertEqual(find_labels("polygon", {"second"})["second"].role, "deposit")
            self.assertEqual(find_labels("btc", {"inactive"}), {})

    def test_address_key_preserves_chain_and_entity_boundaries(self):
        self.db.executescript("""
            INSERT INTO entities VALUES (6, 'other', 1);
            INSERT INTO addresses VALUES
                (13, 'bsc', 'wallet', 6, 'hot', 0, 9, NULL, '', 1, NULL, NULL, 't1', 't2'),
                (14, 'bsc', 'wallet', 5, 'hot', 0, 9, NULL, '', 1, NULL, NULL, 't1', 't2');
        """)
        migrate_labels(self.path)
        with patch("src.database.labels.DATABASE_PATH", self.path):
            self.assertEqual(find_labels("evm", {"wallet"})["wallet"].entity, "example")
            self.assertEqual(find_labels("bsc", {"wallet"}), {})
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("""
                INSERT INTO address_entries (id, chain, address, entity_id, detail_id)
                SELECT 15, chain, address, entity_id, detail_id FROM address_entries WHERE id = 13
            """)

    def test_compaction_rolls_back_if_an_address_has_no_source(self):
        with self.db:
            self.db.execute("UPDATE addresses SET source_id = 1234")
        with self.assertRaises(sqlite3.IntegrityError):
            migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (1,))
        self.assertEqual(self.db.execute("SELECT source_id FROM addresses").fetchone(), (1234,))
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='address_entries'").fetchone())

    def test_compaction_rejects_unexpected_columns_instead_of_losing_data(self):
        self.db.execute("ALTER TABLE addresses ADD COLUMN custom_label TEXT DEFAULT 'local'")
        with self.assertRaisesRegex(RuntimeError, "Unexpected address columns"):
            migrate_labels(self.path)
        self.assertEqual(self.db.execute("SELECT custom_label FROM addresses").fetchone(), ("local",))

    def test_upgrade_preserves_entities_and_assigns_no_tags(self):
        migrate_labels(self.path)
        migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (5,))
        self.assertEqual(self.db.execute("SELECT * FROM entities").fetchall(), [(5, "example", 1)])
        scores = dict(self.db.execute("SELECT name, default_risk_score FROM tags"))
        self.assertEqual(scores, {
            "high_risk": 75, "no_kyc": 65, "scam": 95, "stolen_funds": 100,
            "ofac_sdn": 100, "uk_asset_freeze": 100, "eu_transaction_ban": 100,
            "un_sanctioned": 100,
        })
        self.assertEqual(self.db.execute("SELECT * FROM entity_tags").fetchall(), [])
        categories = dict(self.db.execute("SELECT name, default_risk_score FROM categories"))
        self.assertEqual(categories, {"exchange": None, "darknet_market": 100})

    def test_v3_upgrade_preserves_tags_and_only_seeds_category_risk_once(self):
        with self.db:
            create_tag_tables(self.db)
            self.db.execute("ALTER TABLE tags ADD COLUMN default_risk_score INTEGER")
            self.db.execute("INSERT INTO tags VALUES (12, 'scam', 81)")
            self.db.execute("PRAGMA user_version = 3")
            self.db.execute("UPDATE metadata SET value = '3' WHERE key = 'schema_version'")
        migrate_labels(self.path)
        self.assertEqual(self.db.execute("SELECT * FROM tags").fetchall(), [(12, "scam", 81)])
        query = "SELECT default_risk_score FROM categories WHERE name = 'darknet_market'"
        self.assertEqual(self.db.execute(query).fetchone(), (100,))
        with self.db:
            update = "UPDATE categories SET default_risk_score = ? WHERE name = 'darknet_market'"
            for value in (-1, 101, 2.5, "invalid"):
                with self.subTest(value=value), self.assertRaises(sqlite3.IntegrityError):
                    self.db.execute(update, (value,))
            self.db.execute(update, (None,))
        migrate_labels(self.path)
        self.assertEqual(self.db.execute(query).fetchone(), (None,))

    def test_upgrade_preserves_existing_tag_ids_and_links(self):
        with self.db:
            create_tag_tables(self.db)
            self.db.execute("PRAGMA user_version = 2")
            self.db.execute("UPDATE metadata SET value = '2' WHERE key = 'schema_version'")
            self.db.execute("INSERT INTO tags VALUES (12, 'scam'), (15, 'informational')")
            self.db.execute("INSERT INTO entity_tags VALUES (5, 12, 9)")
        migrate_labels(self.path)
        tags = self.db.execute("SELECT * FROM tags WHERE id IN (12, 15) ORDER BY id")
        self.assertEqual(tags.fetchall(), [(12, "scam", 95), (15, "informational", None)])
        self.assertEqual(self.db.execute("SELECT * FROM entity_tags").fetchall(), [(5, 12, 9)])

    def test_scores_are_optional_integers_and_survive_repeated_migration(self):
        migrate_labels(self.path)
        update = "UPDATE tags SET default_risk_score = ? WHERE name = 'high_risk'"
        with self.db:
            for value in (None, 0, 100, 84):
                self.db.execute(update, (value,))
            for value in (-1, 101, 2.5, "invalid"):
                with self.subTest(value=value), self.assertRaises(sqlite3.IntegrityError):
                    self.db.execute(update, (value,))
        migrate_labels(self.path)
        row = self.db.execute("SELECT default_risk_score FROM tags WHERE name = 'high_risk'")
        self.assertEqual(row.fetchone(), (84,))

    def test_failed_seed_rolls_back_schema_changes(self):
        with self.db:
            self.db.execute("INSERT INTO categories(name) VALUES ('scam')")
        with self.assertRaises(sqlite3.IntegrityError):
            migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (1,))
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='tags'").fetchone())

    def test_links_are_unique_and_refer_to_existing_records(self):
        migrate_labels(self.path)
        self.db.execute("INSERT INTO tags(id, name) VALUES (21, 'test_tag'), (22, 'second_tag')")
        self.db.execute("INSERT INTO entity_tags VALUES (5, 21, 9)")
        for link in [(5, 21, None), (6, 21, 9), (5, 23, 9), (5, 22, 10)]:
            with self.subTest(link=link), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("INSERT INTO entity_tags VALUES (?, ?, ?)", link)
        self.db.execute("INSERT INTO entity_tags VALUES (5, 22, 9)")
        self.db.execute("UPDATE entities SET name = 'renamed' WHERE id = 5")
        self.db.commit()
        migrate_labels(self.path)
        self.assertEqual(self.db.execute("SELECT * FROM entity_tags ORDER BY tag_id").fetchall(),
                         [(5, 21, 9), (5, 22, 9)])

    def test_categories_and_tags_cannot_share_names(self):
        migrate_labels(self.path)
        self.db.execute("INSERT INTO tags(name) VALUES ('test_tag')")
        for name in ("", "Test Tag", "test_tag", "bad__name", "darknet_market"):
            with self.subTest(name=name), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("INSERT INTO tags(name) VALUES (?)", (name,))
        for statement in (
            "INSERT INTO categories(name) VALUES ('TEST_TAG')",
            "UPDATE categories SET name = 'test_tag' WHERE id = 1",
            "UPDATE tags SET name = 'exchange'",
        ):
            with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(statement)

    def test_missing_source_table_blocks_upgrade(self):
        self.db.execute("DROP TABLE sources")
        with self.assertRaisesRegex(RuntimeError, "sources"):
            migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (1,))

    def test_current_version_still_requires_tag_columns(self):
        migrate_labels(self.path)
        self.db.execute("ALTER TABLE entity_tags RENAME COLUMN source_id TO invalid")
        with self.assertRaisesRegex(RuntimeError, "source_id"):
            migrate_labels(self.path)

    def test_schema_versions_must_agree(self):
        with self.db:
            self.db.execute("UPDATE metadata SET value = '2' WHERE key = 'schema_version'")
        with self.assertRaisesRegex(RuntimeError, "Inconsistent"):
            migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (1,))

    def test_failed_upgrade_rolls_back(self):
        self.db.execute("CREATE TABLE entity_tags (id INTEGER)")
        with self.assertRaises(sqlite3.OperationalError):
            migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (1,))
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='tags'").fetchone())
