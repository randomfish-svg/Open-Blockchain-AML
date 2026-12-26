import argparse
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.database.label_snapshot import CHUNK_SIZE, SCHEMA_VERSION, check_snapshot, zstd
from src.database.labels import DATABASE_PATH


SIGNING_KEY = Path.home() / ".config" / "open-blockchain-aml" / "labels-signing.key"
RELEASES = DATABASE_PATH.parents[1] / "releases"


def describe_file(path: Path) -> dict:
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return {"size": path.stat().st_size, "sha256": digest}


def build_release(source: Path, destination: Path, version: date, key: Ed25519PrivateKey) -> Path:
    tag = version.strftime("v%Y.%m.%d")
    release = destination / tag
    if release.exists():
        raise FileExistsError(f"Release {tag} already exists.")
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination) as folder:
        snapshot = Path(folder) / "labels.db"
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("VACUUM INTO ?", (str(snapshot),))
        with closing(sqlite3.connect(snapshot)) as db, db:
            db.executemany("INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)", [
                ("data_version", version.isoformat()),
                ("attribution", "Open-Blockchain-AML-Data by CitrusAML"),
                ("source_notice", f"https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases/tag/{tag}"),
            ])

        counts = check_snapshot(snapshot, version.isoformat(), lambda: False)
        if not all(counts.values()):
            raise ValueError("Cannot publish an empty labels database.")
        package = Path(folder) / tag
        package.mkdir()
        archive = package / "labels.db.zst"
        with snapshot.open("rb") as data, zstd.open(archive, "wb", level=3) as output:
            shutil.copyfileobj(data, output, CHUNK_SIZE)
        manifest = {
            "version": version.isoformat(),
            "schema_version": SCHEMA_VERSION,
            "counts": counts,
            "database": describe_file(snapshot),
            "archive": describe_file(archive),
        }
        payload = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
        (package / "manifest.json").write_bytes(payload)
        (package / "manifest.sig").write_bytes(key.sign(payload))
        package.rename(release)
    return release


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build a signed wallet label release.")
    parser.add_argument("version", type=date.fromisoformat, help="Release date in YYYY-MM-DD format")
    args = parser.parse_args()
    signing_key = Ed25519PrivateKey.from_private_bytes(SIGNING_KEY.read_bytes())
    print(build_release(DATABASE_PATH, RELEASES, args.version, signing_key))
