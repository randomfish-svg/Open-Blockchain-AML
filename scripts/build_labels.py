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

from src.database.label_snapshot import ARCHIVE_NAME, CHUNK_SIZE, check_snapshot, zstd
from src.database.labels import DATABASE_PATH, SCHEMA_VERSION

SIGNING_KEY = Path.home() / ".config" / "open-blockchain-aml" / "labels-signing.key"
RELEASES = DATABASE_PATH.parents[1] / "releases"
PART_SIZE = 1024 * CHUNK_SIZE


def describe_file(path: Path) -> dict:
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return {"size": path.stat().st_size, "sha256": digest}


def package_archive(snapshot: Path, package: Path) -> dict:
    archive = snapshot.with_name(ARCHIVE_NAME)
    with snapshot.open("rb") as data, zstd.open(archive, "wb", level=3) as output:
        shutil.copyfileobj(data, output, CHUNK_SIZE)
    info = describe_file(archive)
    if info["size"] <= PART_SIZE:
        archive.rename(package / ARCHIVE_NAME)
        return info

    parts = []
    with archive.open("rb") as data:
        for offset in range(0, info["size"], PART_SIZE):
            part = package / f"{ARCHIVE_NAME}.{len(parts) + 1:03d}"
            size = min(PART_SIZE, info["size"] - offset)
            digest = hashlib.sha256()
            with part.open("xb") as output:
                while output.tell() < size:
                    chunk = data.read(min(CHUNK_SIZE, size - output.tell()))
                    if not chunk:
                        raise EOFError("The compressed archive was truncated during packaging.")
                    output.write(chunk)
                    digest.update(chunk)
            parts.append({"size": size, "sha256": digest.hexdigest()})
    return {**info, "parts": parts}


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
                ("attribution", "Open-Blockchain-AML-Data"),
                ("source_notice", f"https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases/tag/{tag}"),
            ])

        counts = check_snapshot(snapshot, version.isoformat(), lambda: False)
        if not all(counts.values()):
            raise ValueError("Cannot publish an empty labels database.")
        package = Path(folder) / tag
        package.mkdir()
        manifest = {
            "version": version.isoformat(),
            "schema_version": SCHEMA_VERSION,
            "counts": counts,
            "database": describe_file(snapshot),
            "archive": package_archive(snapshot, package),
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
