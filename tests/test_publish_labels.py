import io
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import publish_labels
from scripts.build_labels import describe_file
from src.database.migrate_labels import migrate_labels
from src.services import label_updates
from tests.label_fixtures import create_legacy_labels


class AssetUploadTests(unittest.TestCase):
    def test_upload_sends_the_file_with_a_fixed_length_to_github(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / "labels.db.zst.001"
        path.write_bytes(b"wallet labels")
        with patch("scripts.publish_labels.HTTPSConnection") as connect:
            connection = connect.return_value
            response = connection.getresponse.return_value
            response.status = 201
            response.read.return_value = b'{"state":"uploaded"}'
            sent = bytearray()

            def receive(method, endpoint, body, headers):
                self.assertEqual(method, "POST")
                self.assertEqual(endpoint, "/repos/randomfish-svg/Open-Blockchain-AML-Data/"
                                 "releases/25/assets?name=labels.db.zst.001")
                self.assertEqual(headers["Content-Length"], str(path.stat().st_size))
                for chunk in body:
                    sent.extend(chunk)

            connection.request.side_effect = receive
            with patch("scripts.publish_labels.CHUNK_SIZE", 4), redirect_stdout(io.StringIO()):
                publish_labels.GitHub("test").request("POST", "/25/assets", asset=path)
            self.assertEqual(connect.call_args.args[0], "uploads.github.com")
            self.assertEqual(sent, path.read_bytes())


class GitHubDraft:
    def __init__(self):
        self.release = None
        self.uploads = []
        self.failure = None

    def request(self, method, path, *, data=None, asset=None):
        if method == "GET":
            if path == "/25":
                return self.release
            return [self.release] if self.release else []
        if method == "POST" and not path:
            self.release = dict(data, id=25, assets=[], prerelease=False, html_url="release-url")
        elif method == "POST" and path == "/25/assets":
            if self.failure == asset.name:
                raise TimeoutError
            info = describe_file(asset)
            self.uploads.append(asset.name)
            self.release["assets"].append({
                "name": asset.name, "size": info["size"], "state": "uploaded",
                "digest": "sha256:" + info["sha256"],
            })
        elif method == "PATCH" and path == "/25":
            self.release.update(data)
        else:
            raise AssertionError((method, path))
        return self.release


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.api = GitHubDraft()
        self.enterContext(redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.object(publish_labels, "RELEASES", self.root))
        self.enterContext(patch.object(publish_labels, "github_token", return_value="test"))
        self.enterContext(patch.object(publish_labels, "GitHub", return_value=self.api))
        self.version = date(2026, 1, 1)
        self.folder = self.root / "v2026.01.01"
        self.folder.mkdir()
        (self.folder / "manifest.json").write_bytes(b"manifest")
        (self.folder / "manifest.sig").write_bytes(b"signature")
        path = self.folder / "labels.db.zst"
        path.write_bytes(b"archive")
        self.manifest = {
            "version": self.version.isoformat(), "schema_version": 5,
            "archive": describe_file(path), "database": {"size": 100},
            "counts": {"addresses": 90, "entities": 10},
        }
        self.verify = self.enterContext(
            patch.object(publish_labels, "verify_manifest", return_value=self.manifest)
        )

    def run_cli(self, *args):
        with patch("sys.argv", ["publish_labels", self.version.isoformat(), *args]):
            publish_labels.main()

    def test_local_mode_draft_and_publication(self):
        self.run_cli()
        self.assertIsNone(self.api.release)
        self.run_cli("--draft")
        self.assertTrue(self.api.release["draft"])
        self.assertEqual(len(self.api.uploads), 3)
        self.run_cli("--publish")
        self.assertFalse(self.api.release["draft"])
        self.assertEqual(len(self.api.uploads), 3)
        with self.assertRaises(SystemExit):
            self.run_cli("--publish")
        self.assertIn("already published", self.errors.getvalue())

    def test_build_sign_and_publish_multiple_parts_from_the_working_database(self):
        source = self.root / "source.db"
        with closing(sqlite3.connect(source)) as db:
            create_legacy_labels(db)
        migrate_labels(source)
        key = Ed25519PrivateKey.generate()
        key_file = self.root / "signing.key"
        key_file.write_bytes(key.private_bytes_raw())
        self.verify.side_effect = label_updates.verify_manifest
        with (
            patch.object(publish_labels, "SOURCE", source),
            patch.object(publish_labels, "SIGNING_KEY", key_file),
            patch.object(publish_labels, "PUBLIC_KEY", key.public_key()),
            patch.object(label_updates, "PUBLIC_KEY", key.public_key()),
            patch("scripts.build_labels.PART_SIZE", 300),
        ):
            publish_labels.publish_release(
                self.api, *publish_labels.prepare_release(date(2026, 1, 2)), draft=False,
            )
        self.assertIn("labels.db.zst.002", self.api.uploads)
        self.assertEqual(self.api.uploads[-2:], ["manifest.json", "manifest.sig"])
        self.assertFalse(self.api.release["draft"])

    def test_interrupted_upload_resumes_without_replacing_assets(self):
        self.api.failure = "manifest.json"
        with self.assertRaises(SystemExit):
            self.run_cli("--publish")
        self.assertTrue(self.api.release["draft"])
        self.api.failure = None
        self.run_cli("--publish")
        self.assertEqual(self.api.uploads, ["labels.db.zst", "manifest.json", "manifest.sig"])
        self.assertFalse(self.api.release["draft"])

    def test_changed_remote_asset_blocks_publication(self):
        self.run_cli("--draft")
        self.api.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        with self.assertRaises(SystemExit):
            self.run_cli("--publish")
        self.assertIn("No assets were overwritten", self.errors.getvalue())
        self.assertTrue(self.api.release["draft"])

    def test_local_damage_is_detected_before_upload(self):
        (self.folder / "labels.db.zst").write_bytes(b"corrupt")
        with self.assertRaises(SystemExit):
            self.run_cli("--publish")
        self.assertIn("Invalid release asset", self.errors.getvalue())
        self.assertIsNone(self.api.release)
