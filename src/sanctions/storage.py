import json
import sqlite3
import time
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from ..blockchain.addresses import normalize_address
from ..blockchain.evm import EVM_NETWORKS
from . import SanctionsUnavailableError
from .common import SanctionAddress

DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "sanctions.db"


def source_snapshots(database_path: Path) -> dict[str, tuple[int, int | None]]:
    if not database_path.exists():
        return {}

    uri = database_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as database:
        tables = {name for name, in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "sanction_addresses" not in tables:
            return {}
        timestamps = {}
        if "sanction_updates" in tables:
            timestamps = dict(database.execute("SELECT source, updated_at FROM sanction_updates"))
        return {
            source: (count, timestamps.get(source))
            for source, count in database.execute("SELECT source, COUNT(*) FROM sanction_addresses GROUP BY source")
        }


def count_addresses_by_source(database_path: Path = DATABASE_PATH) -> dict[str, int]:
    return {source: count for source, (count, _) in source_snapshots(database_path).items()}


def load_sanctions(
    chain: str, database_path: Path = DATABASE_PATH,
) -> dict[str, set[str]]:
    if not database_path.exists():
        raise SanctionsUnavailableError("Load a sanctions list with python -m src.sanctions ofac --download.")

    network = EVM_NETWORKS.get(chain)
    chains = sorted({chain, "evm", network.label_chain}) if network else [chain]
    sanctions: dict[str, set[str]] = {}
    placeholders = ", ".join("?" for _ in chains)
    uri = database_path.resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as database:
            rows = database.execute(
                f"SELECT address, source FROM sanction_addresses WHERE chain IN ({placeholders})",
                chains,
            )
            for address, source in rows:
                sanctions.setdefault(normalize_address(address, chain), set()).add(source)
    except (OSError, sqlite3.Error) as error:
        raise SanctionsUnavailableError(
            "Cannot read the sanctions database. Check file access and retry."
        ) from error
    if not sanctions:
        raise SanctionsUnavailableError(
            "No sanctions addresses are available for this network. Check the loaded lists and retry."
        )
    return sanctions


def is_address_sanctioned(address: str, chain: str, database_path: Path = DATABASE_PATH) -> bool:
    return normalize_address(address, chain) in load_sanctions(chain, database_path)


def save_addresses(
    records: Iterable[SanctionAddress], database_path: Path = DATABASE_PATH,
    *, snapshot_source: str | None = None,
) -> int:
    if snapshot_source is not None:
        records = list(records)
        if not records or any(record.source != snapshot_source for record in records):
            raise ValueError(f"Empty or mismatched {snapshot_source} sanctions list.")
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path, timeout=30)) as database, database:
        database.execute("BEGIN IMMEDIATE")
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS sanction_addresses (
                source TEXT NOT NULL,
                chain TEXT NOT NULL,
                address TEXT NOT NULL,
                category TEXT NOT NULL,
                severity INTEGER NOT NULL,
                confidence INTEGER NOT NULL,
                source_ref TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                PRIMARY KEY (source, chain, address)
            )
            """
        )
        if snapshot_source is not None:
            database.execute("DELETE FROM sanction_addresses WHERE source = ?", (snapshot_source,))
        database.executemany(
            """
            INSERT INTO sanction_addresses (
                source, chain, address, category, severity, confidence, source_ref, evidence_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source, chain, address) DO UPDATE SET
                category = excluded.category,
                severity = excluded.severity,
                confidence = excluded.confidence,
                source_ref = excluded.source_ref,
                evidence_json = excluded.evidence_json
            """,
            (
                (
                    record.source,
                    record.chain,
                    record.address,
                    record.category,
                    record.severity,
                    record.confidence,
                    record.source_ref,
                    json.dumps(record.evidence, ensure_ascii=False, sort_keys=True),
                )
                for record in records
            ),
        )
        updated_at = int(time.time())
        if snapshot_source is not None:
            database.execute("""
                CREATE TABLE IF NOT EXISTS sanction_updates (
                    source TEXT PRIMARY KEY, updated_at INTEGER NOT NULL
                )
            """)
            database.execute("""
                INSERT INTO sanction_updates (source, updated_at) VALUES (?, ?)
                ON CONFLICT(source) DO UPDATE SET updated_at = excluded.updated_at
            """, (snapshot_source, updated_at))
    return updated_at
