import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..sanctions.sources import SOURCES
from ..sanctions.storage import DATABASE_PATH, count_addresses_by_source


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


def get_sanctions_summary(database_path: Path = DATABASE_PATH) -> SanctionsSummary:
    try:
        counts = count_addresses_by_source(database_path)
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
