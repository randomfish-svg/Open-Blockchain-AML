from collections.abc import Callable
from dataclasses import dataclass
from threading import Event, Thread

from filelock import FileLock, Timeout

from ..database import labels
from ..database.label_snapshot import labels_available, labels_empty
from .label_updates import update_labels


@dataclass(frozen=True)
class LabelStatus:
    ready: bool
    syncing: bool
    message: str
    percent: int | None = None
    error: str | None = None


class LabelSync:
    def __init__(self, notify: Callable[[LabelStatus], None]):
        self.notify = notify
        self.status = LabelStatus(False, False, "Wallet labels have not been checked.")
        self._stop = Event()
        self._worker: Thread | None = None

    def start(self) -> None:
        if self.status.syncing or self._stop.is_set():
            return
        ready = labels_available(labels.DATABASE_PATH)
        message = "Checking wallet label updates…" if ready else "Preparing wallet labels…"
        self._publish(LabelStatus(ready, True, message))
        self._worker = Thread(target=self._run, name="wallet-label-sync")
        self._worker.start()

    def stop(self) -> None:
        self._stop.set()
        if self._worker:
            self._worker.join()

    def _publish(self, status: LabelStatus) -> None:
        if not self._stop.is_set() and self.status != status:
            self.status = status
            self.notify(status)

    def _progress(self, message: str, percent: int | None = None) -> None:
        self._publish(LabelStatus(self.status.ready, True, message, percent))

    def _sync_database(self) -> None:
        path = labels.DATABASE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(path.parent / ".labels-update.lock")
        while not self._stop.is_set():
            try:
                with lock.acquire(timeout=0.25):
                    # The other process may have completed the first install while we waited.
                    if not self.status.ready and path.exists() and not labels_empty(path):
                        return
                    update_labels(
                        self._progress, self._stop.is_set,
                        download_progress=lambda percent: self._progress("Downloading wallet labels", percent),
                    )
                    return
            except Timeout:
                self._progress("Another instance is syncing wallet labels…")

    def _run(self) -> None:
        try:
            self._sync_database()
            if self._stop.is_set():
                return
            if not labels_available(labels.DATABASE_PATH):
                raise RuntimeError("Cannot read labels.db. Check file permissions or restore a supported database.")
        except OSError:
            error = "Check data folder permissions and free space."
        except RuntimeError as exc:
            error = str(exc)
        except Exception:
            self._publish(LabelStatus(self.status.ready, False, "Label sync failed.", error="Unexpected error."))
            raise
        else:
            self._publish(LabelStatus(True, False, "Wallet labels are ready."))
            return
        self._publish(LabelStatus(labels_available(labels.DATABASE_PATH), False, "Label sync failed.", error=error))
