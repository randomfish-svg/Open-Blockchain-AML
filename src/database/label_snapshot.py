import hashlib
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from .labels import SCHEMA_VERSION, SUPPORTED_SCHEMAS
from .migrate_labels import check_label_tables

if sys.version_info >= (3, 14):
    from compression import zstd
else:
    from backports import zstd


COMMON_TABLES = {"metadata", "categories", "entities", "sources", "tags", "entity_tags"}
CHUNK_SIZE = 1024 * 1024
ARCHIVE_NAME = "labels.db.zst"


def archive_files(archive: dict) -> dict[str, dict]:
    if "parts" not in archive:
        return {ARCHIVE_NAME: archive}
    return {
        f"{ARCHIVE_NAME}.{index:03d}": part
        for index, part in enumerate(archive["parts"], start=1)
    }


def read_version(path: Path) -> str | None:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value FROM metadata WHERE key = 'data_version'").fetchone()
        return row[0] if row else None


def labels_empty(path: Path) -> bool:
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            if not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                return True
            schema = db.execute("PRAGMA user_version").fetchone()[0]
            if schema not in SUPPORTED_SCHEMAS:
                raise RuntimeError("Unsupported labels.db schema. Restore a supported database.")
            check_label_tables(db, schema)
            table = "address_entries" if schema >= 5 else "addresses"
            return db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is None
    except sqlite3.Error as error:
        raise RuntimeError("Cannot read labels.db. Check file access and database integrity.") from error


def labels_available(path: Path) -> bool:
    try:
        return path.is_file() and not labels_empty(path)
    except RuntimeError:
        return False


def check_snapshot(
    path: Path, version: str, cancelled: Callable[[], bool], schema: int = SCHEMA_VERSION,
) -> dict[str, int]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.set_progress_handler(cancelled, 100000)
        tables = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        stored_schema = db.execute("PRAGMA user_version").fetchone()[0]
        if schema not in SUPPORTED_SCHEMAS or stored_schema != schema:
            raise RuntimeError("Unexpected labels database schema.")
        address_tables = {"address_entries", "address_details"} if schema >= 5 else {"addresses"}
        if tables != COMMON_TABLES | address_tables:
            raise RuntimeError("Unexpected labels database schema.")
        check_label_tables(db, schema)
        metadata = dict(db.execute("SELECT key, value FROM metadata"))
        if metadata.get("schema_version") != str(schema) or metadata.get("data_version") != version:
            raise RuntimeError("Incorrect labels database version.")
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise RuntimeError("Labels database failed the SQLite integrity check.")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Labels database has broken references.")
        address_table = "address_entries" if schema >= 5 else "addresses"
        return {
            "addresses": db.execute(f"SELECT count(*) FROM {address_table}").fetchone()[0],
            "entities": db.execute("SELECT count(*) FROM entities").fetchone()[0],
        }


def unpack_snapshot(
    archive: Path, target: Path, size: int, digest: str, cancelled: Callable[[], bool],
) -> None:
    checksum = hashlib.sha256()
    with zstd.open(archive, "rb") as source, target.open("xb") as output:
        while chunk := source.read(CHUNK_SIZE):
            if cancelled():
                raise InterruptedError
            if output.tell() + len(chunk) > size:
                raise RuntimeError("Labels database exceeds its declared size.")
            output.write(chunk)
            checksum.update(chunk)
        if output.tell() != size or checksum.hexdigest() != digest:
            raise RuntimeError("Labels database checksum failed.")
