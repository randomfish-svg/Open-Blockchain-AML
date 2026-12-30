import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..sanctions import storage
from ..sanctions.sources import SOURCES


@dataclass(frozen=True)
class SanctionsList:
    source: str
    name: str
    records: int


@dataclass(frozen=True)
class SanctionsSummary:
    lists: list[SanctionsList]
    loaded_lists: int
    total_records: int


def load_sanctions(chain: str, database_path: Path = storage.DATABASE_PATH) -> dict[str, set[str]]:
    # The supported lists can all be current without containing a single TON address.
    return storage.load_sanctions(chain, database_path, allow_empty=chain == "ton")


def get_sanctions_summary(database_path: Path = storage.DATABASE_PATH) -> SanctionsSummary:
    try:
        counts = storage.count_addresses_by_source(database_path)
    except (OSError, sqlite3.Error) as error:
        raise RuntimeError("Could not read the sanctions database.") from error

    lists = [
        SanctionsList(code, source.name, counts.get(code, 0))
        for code, source in SOURCES.items()
    ]
    return SanctionsSummary(
        lists=lists,
        loaded_lists=sum(bool(item.records) for item in lists),
        total_records=sum(item.records for item in lists),
    )
