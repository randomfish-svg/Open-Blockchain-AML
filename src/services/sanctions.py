import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..sanctions.storage import DATABASE_PATH, count_addresses_by_source


LIST_NAMES = {
    "OFAC": "OFAC SDN",
    "EU": "European Union",
    "UK": "United Kingdom",
}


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

    records_by_source = dict.fromkeys(LIST_NAMES, 0)
    records_by_source.update(counts)
    lists = [
        SanctionsList(source, LIST_NAMES.get(source, source), records)
        for source, records in records_by_source.items()
    ]
    return SanctionsSummary(
        lists=lists,
        loaded_lists=len(counts),
        total_records=sum(counts.values()),
    )
