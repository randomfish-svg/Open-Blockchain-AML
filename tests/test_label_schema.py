import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from src.database.migrate_labels import create_tag_tables, migrate_labels


class LabelSchemaTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "labels.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            PRAGMA user_version = 1;
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE);
            CREATE TABLE entities (id INTEGER PRIMARY KEY, name TEXT, category_id INTEGER);
            CREATE TABLE addresses (
                address TEXT, chain TEXT, entity_id INTEGER, role TEXT,
                is_active INTEGER, is_evm_shared INTEGER
            );
            CREATE TABLE sources (id INTEGER PRIMARY KEY);
            INSERT INTO metadata VALUES ('schema_version', '1');
            INSERT INTO categories VALUES (1, 'exchange');
            INSERT INTO entities VALUES (5, 'example', 1);
            INSERT INTO sources VALUES (9);
        """)

    def test_upgrade_preserves_entities_and_assigns_no_tags(self):
        migrate_labels(self.path)
        migrate_labels(self.path)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (4,))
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
