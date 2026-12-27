import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from ..blockchain.addresses import normalize_address
from ..blockchain.evm import EVM_NETWORKS
from . import SanctionsUnavailableError
from .common import SanctionAddress

DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "sanctions.db"


def count_addresses_by_source(database_path: Path = DATABASE_PATH) -> dict[str, int]:
    if not database_path.exists():
        return {}

    uri = database_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as database:
        return dict(database.execute(
            "SELECT source, COUNT(*) FROM sanction_addresses GROUP BY source"
        ))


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
        raise SanctionsUnavailableError("Load sanctions lists for this network before checking a wallet.")
    return sanctions


def is_address_sanctioned(address: str, chain: str, database_path: Path = DATABASE_PATH) -> bool:
    return normalize_address(address, chain) in load_sanctions(chain, database_path)


def save_addresses(
    records: Iterable[SanctionAddress], database_path: Path = DATABASE_PATH,
) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path, timeout=30)) as database, database:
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
