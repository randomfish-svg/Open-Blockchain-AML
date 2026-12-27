import io
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.build_labels import build_release
from src.database import labels
from src.database.label_snapshot import check_snapshot, read_version
from src.database.migrate_labels import migrate_labels
from src.services import label_updates
from src.services.labels import find_labels


class LabelUpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "source.db"
        self.path = self.root / "install" / "labels.db"
        with closing(sqlite3.connect(self.source)) as db:
            db.executescript("""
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
                INSERT INTO addresses VALUES ('wallet', 'eth', 5, 'deposit', 1, 1);
            """)
        migrate_labels(self.source)
        self.key = Ed25519PrivateKey.generate()
        self.enterContext(patch.object(labels, "DATABASE_PATH", self.path))
        self.enterContext(patch.object(label_updates, "PUBLIC_KEY", self.key.public_key()))
        self.enterContext(patch.object(label_updates, "urlopen", self.download))
        self.requests = []
        self.publish(1)

    def publish(self, day):
        self.latest = build_release(self.source, self.root, date(2026, 1, day), self.key)

    def download(self, url, timeout):
        self.requests.append(url)
        folder, name = url.rsplit("/", 2)[-2:]
        release = self.latest if folder == "download" else self.root / folder
        return io.BytesIO((release / name).read_bytes())

    def test_first_install_updates_and_skips_unchanged_release(self):
        label_updates.update_labels(self.assertTrue)
        self.assertEqual(find_labels("polygon", {"wallet"})["wallet"].entity, "example")
        self.assertIsNone(read_version(self.source))
        self.assertEqual(read_version(self.path), "2026-01-01")
        self.assertTrue(self.requests[-1].endswith("/download/v2026.01.01/labels.db.zst"))
        self.requests.clear()
        label_updates.update_labels(self.assertTrue)
        self.assertEqual(len(self.requests), 2)
        self.publish(2)
        label_updates.update_labels(self.assertTrue)
        self.assertEqual(read_version(self.path), "2026-01-02")
        self.latest = self.root / "v2026.01.01"
        label_updates.update_labels(self.assertTrue)
        self.assertEqual(read_version(self.path), "2026-01-02")

    def test_unmanaged_database_never_contacts_github(self):
        with patch.object(labels, "DATABASE_PATH", self.source):
            label_updates.update_labels(self.fail)
        self.assertEqual(self.requests, [])

    def test_signed_v3_category_risk_survives_upgrade_to_v4(self):
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("""
                UPDATE entities SET category_id = (SELECT id FROM categories WHERE name = 'darknet_market')
            """)
            db.execute("ALTER TABLE categories DROP COLUMN default_risk_score")
            db.execute("PRAGMA user_version = 3")
            db.execute("UPDATE metadata SET value = '3' WHERE key = 'schema_version'")
        with patch("scripts.build_labels.SCHEMA_VERSION", 3), patch(
            "scripts.build_labels.check_snapshot", partial(check_snapshot, schema=3)
        ):
            self.publish(2)
        label_updates.update_labels(self.assertTrue)
        self.assertEqual(find_labels("evm", {"wallet"})["wallet"].category_risk_score, 100)
        migrate_labels(self.source)
        self.publish(3)
        label_updates.update_labels(self.assertTrue)
        self.assertEqual(read_version(self.path), "2026-01-03")
        self.assertEqual(find_labels("evm", {"wallet"})["wallet"].category_risk_score, 100)

    def test_local_edits_survive_an_update(self):
        label_updates.update_labels(self.assertTrue)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE entities SET name='local'")
        self.publish(2)
        with self.assertRaisesRegex(RuntimeError, "edited"):
            label_updates.update_labels(self.assertTrue)
        self.assertEqual(find_labels("evm", {"wallet"})["wallet"].entity, "local")

    def test_signature_is_checked_before_downloading(self):
        (self.latest / "manifest.json").write_bytes(b"{}")
        with self.assertRaisesRegex(RuntimeError, "signature"):
            label_updates.update_labels(self.assertTrue)
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.path.exists())

    def test_cancelled_install_leaves_no_partial_database(self):
        messages = []
        label_updates.update_labels(messages.append, lambda: "Unpacking wallet labels…" in messages)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_bad_release_or_network_failure_preserves_previous_snapshot(self):
        label_updates.update_labels(self.assertTrue)
        original = self.path.read_bytes()
        self.publish(2)
        with (
            patch.object(label_updates, "urlopen", side_effect=URLError("offline")),
            self.assertRaisesRegex(RuntimeError, "connection"),
        ):
            label_updates.update_labels(self.assertTrue)
        archive = self.latest / "labels.db.zst"
        compressed = archive.read_bytes()
        archive.write_bytes(compressed[:-5])
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            label_updates.update_labels(self.assertTrue)
        archive.write_bytes(compressed)
        for field in ("database", "counts", "schema_version"):
            with self.subTest(field=field):
                manifest = json.loads((self.latest / "manifest.json").read_bytes())
                original_manifest = manifest.copy()
                manifest[field] = {
                    "database": dict(manifest["database"], sha256="0" * 64),
                    "counts": {"addresses": 122, "entities": 1},
                    "schema_version": 9,
                }[field]
                self.sign(manifest)
                with self.assertRaises(RuntimeError):
                    label_updates.update_labels(self.assertTrue)
                self.sign(original_manifest)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def sign(self, manifest):
        payload = json.dumps(manifest).encode()
        (self.latest / "manifest.json").write_bytes(payload)
        (self.latest / "manifest.sig").write_bytes(self.key.sign(payload))

    def test_builder_rejects_unexpected_tables(self):
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("CREATE TABLE user_settings (key TEXT)")
        with self.assertRaisesRegex(RuntimeError, "schema"):
            self.publish(2)
        self.assertFalse((self.root / "v2026.01.02").exists())
