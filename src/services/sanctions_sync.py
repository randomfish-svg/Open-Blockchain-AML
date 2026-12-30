import logging
import sqlite3
import time
from dataclasses import dataclass, replace
from http.client import HTTPException
from pathlib import Path
from threading import Event, Thread
from xml.etree.ElementTree import ParseError

from ..sanctions import storage
from ..sanctions.sources import SOURCES

UPDATE_INTERVAL = 6 * 60 * 60
RETRY_INTERVAL = 5 * 60
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ListStatus:
    records: int
    updated_at: int | None
    syncing: bool = False
    error: str | None = None


class SanctionsSync:
    def __init__(self, path: Path):
        self.path = path
        self._stop = Event()
        self._workers: list[Thread] = []
        self.status: dict[str, ListStatus] = {}

    @property
    def sanctions_lists(self) -> dict[str, ListStatus]:
        # Seizure orders are informational and cannot make sanctions screening available.
        return {code: item for code, item in self.status.items() if code != "NBCTF"}

    @property
    def ready(self) -> bool:
        return any(item.records for item in self.sanctions_lists.values())

    @property
    def failed(self) -> bool:
        lists = self.sanctions_lists
        return bool(lists) and all(item.error and not item.records for item in lists.values())

    def limitations(self) -> tuple[str, ...]:
        warnings = []
        for code, item in self.sanctions_lists.items():
            if not item.records:
                warnings.append(f"{code} sanctions are unavailable. This list was not checked.")
            elif item.error:
                warnings.append(f"{code} sanctions update failed. Checked the last saved list.")
            elif item.syncing:
                warnings.append(f"{code} sanctions are due for an update. Checked the last saved list.")
        return tuple(warnings)

    def start(self) -> None:
        try:
            stored = storage.source_snapshots(self.path)
        except (sqlite3.Error, OSError):
            logger.exception("Could not read the local sanctions lists.")
            stored = {}
        for code in SOURCES:
            records, updated_at = stored.get(code, (0, None))
            delay = 0
            if updated_at is not None:
                age = time.time() - updated_at
                if 0 <= age < UPDATE_INTERVAL:
                    delay = UPDATE_INTERVAL - age
            self.status[code] = ListStatus(records, updated_at, syncing=delay == 0)
            worker = Thread(target=self._refresh, args=(code, delay), name=f"sanctions-{code}")
            worker.start()
            self._workers.append(worker)

    def stop(self) -> None:
        self._stop.set()
        for worker in self._workers:
            worker.join()

    def _refresh(self, code: str, delay: float) -> None:
        source = SOURCES[code]
        while not self._stop.wait(delay):
            previous = self.status[code]
            self.status[code] = replace(previous, syncing=True, error=None)
            try:
                records, _ = source.download(self._stop.is_set)
                if self._stop.is_set():
                    return
                timestamp = storage.save_addresses(records, self.path, snapshot_source=code)
            except (OSError, HTTPException, ParseError, ValueError, sqlite3.Error) as error:
                if self._stop.is_set():
                    return
                logger.warning("Could not update %s sanctions: %s", code, error)
                self.status[code] = replace(
                    previous, syncing=False, error="Update failed. Retrying in five minutes.",
                )
                delay = RETRY_INTERVAL
            except Exception:
                self.status[code] = replace(previous, syncing=False, error="Update stopped. Check server logs.")
                raise
            else:
                self.status[code] = ListStatus(len(records), timestamp)
                delay = UPDATE_INTERVAL
                logger.info("Updated %s sanctions (%d addresses).", code, len(records))
