import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "history.db"


@dataclass(frozen=True)
class CheckEntry:
    id: int
    checked_at: datetime
    address: str
    network: str
    score: int | None
    status: str


@contextmanager
def history_database() -> Iterator[sqlite3.Connection]:
    try:
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not DATABASE_PATH.exists():
            DATABASE_PATH.touch(mode=0o600)
        with closing(sqlite3.connect(DATABASE_PATH, timeout=2)) as database, database:
            database.execute(
                """
                CREATE TABLE IF NOT EXISTS wallet_checks (
                    id INTEGER PRIMARY KEY,
                    checked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    address TEXT NOT NULL,
                    network TEXT NOT NULL,
                    score INTEGER CHECK (score BETWEEN 0 AND 100),
                    status TEXT NOT NULL,
                    report TEXT
                )
                """
            )
            yield database
    except (OSError, sqlite3.Error) as error:
        raise RuntimeError("Cannot access history.db. Check file permissions and disk space.") from error


def insert_check(
    address: str, network: str, score: int | None, status: str, report: str | None,
) -> None:
    with history_database() as database:
        database.execute(
            "INSERT INTO wallet_checks (address, network, score, status, report) VALUES (?, ?, ?, ?, ?)",
            (address, network, score, status, report),
        )


def list_checks(limit: int, offset: int) -> tuple[list[CheckEntry], int]:
    with history_database() as database:
        database.execute("BEGIN")
        total = database.execute("SELECT COUNT(*) FROM wallet_checks").fetchone()[0]
        rows = database.execute(
            """
            SELECT id, checked_at, address, network, score, status
            FROM wallet_checks ORDER BY id DESC LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        entries = [
            CheckEntry(key, datetime.fromisoformat(timestamp), address, network, score, status)
            for key, timestamp, address, network, score, status in rows
        ]
    return entries, total


def read_report(check_id: int) -> str:
    with history_database() as database:
        row = database.execute(
            "SELECT report FROM wallet_checks WHERE id = ?", (check_id,)
        ).fetchone()
    if not row or not row[0]:
        raise RuntimeError("This check has no saved report.")
    return row[0]
