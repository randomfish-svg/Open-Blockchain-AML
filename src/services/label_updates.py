import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable
from datetime import date
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ..database import labels
from ..database.label_snapshot import (
    CHUNK_SIZE,
    check_snapshot,
    read_version,
    unpack_snapshot,
    zstd,
)

RELEASES = "https://github.com/randomfish-svg/Open-Blockchain-AML-Data/releases"
PUBLIC_KEY = Ed25519PublicKey.from_public_bytes(bytes.fromhex(
    "33724050e2fe5aed26993bcaad704555983e4c1d8280cacb298fadc9fcaae77f"
))


def load_manifest(url: str, cancelled: Callable[[], bool]) -> dict:
    with urlopen(f"{url}/manifest.json", timeout=15) as response:
        payload = response.read(16384)
    if cancelled():
        raise InterruptedError
    with urlopen(f"{url}/manifest.sig", timeout=15) as response:
        signature = response.read(65)
    try:
        PUBLIC_KEY.verify(signature, payload)
    except InvalidSignature as error:
        raise RuntimeError("The wallet label release signature is invalid.") from error
    try:
        manifest = json.loads(payload)
        schema = manifest["schema_version"]
        if type(schema) is not int or schema not in labels.SUPPORTED_SCHEMAS:
            raise RuntimeError("Update the app to use this wallet label release.")
        if date.fromisoformat(manifest["version"]).isoformat() != manifest["version"]:
            raise ValueError
        for item in (manifest["archive"], manifest["database"]):
            if type(item["size"]) is not int or item["size"] <= 0 or len(item["sha256"]) != 64:
                raise ValueError
        counts = manifest["counts"]
        if not isinstance(counts, dict):
            raise TypeError
        if set(counts) != {"addresses", "entities"} or any(
            type(count) is not int or count <= 0 for count in counts.values()
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Invalid wallet label release details.") from error
    return manifest


def download_archive(
    url: str, path: Path, info: dict, progress: Callable[[str], None], cancelled: Callable[[], bool],
) -> None:
    checksum = hashlib.sha256()
    size = info["size"]
    with urlopen(url, timeout=20) as response, path.open("xb") as output:
        while chunk := response.read(CHUNK_SIZE):
            if cancelled():
                raise InterruptedError
            if output.tell() + len(chunk) > size:
                raise RuntimeError("Wallet label download exceeds its declared size.")
            checksum.update(chunk)
            output.write(chunk)
            progress(f"Downloading wallet labels… {output.tell() * 100 // size}%")
        if output.tell() != size or checksum.hexdigest() != info["sha256"]:
            raise RuntimeError("Wallet label download is incomplete or damaged.")


def update_labels(
    progress: Callable[[str], None] = print,
    cancelled: Callable[[], bool] = lambda: False,
) -> None:
    path = labels.DATABASE_PATH
    try:
        original = path.stat() if path.exists() else None
        current = read_version(path) if original else None
        if original and not current:
            return

        progress("Checking wallet label updates…")
        manifest = load_manifest(f"{RELEASES}/latest/download", cancelled)
        version = manifest["version"]
        if cancelled() or (current and version <= current):
            return
        if current:
            previous = date.fromisoformat(current).strftime("v%Y.%m.%d")
            installed = load_manifest(f"{RELEASES}/download/{previous}", cancelled)
            with path.open("rb") as file:
                checksum = hashlib.file_digest(file, "sha256").hexdigest()
            if installed["version"] != current or installed["database"]["sha256"] != checksum:
                raise RuntimeError("Local wallet labels were edited. Automatic updates are paused.")

        if cancelled():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        database = manifest["database"]
        required = database["size"] + manifest["archive"]["size"] + 64 * CHUNK_SIZE
        if shutil.disk_usage(path.parent).free < required:
            raise RuntimeError(f"Free up {required / 1e9:.2f} GB for wallet labels and retry.")

        with TemporaryDirectory(prefix=".labels-", dir=path.parent) as folder:
            archive = Path(folder) / "labels.db.zst"
            snapshot = Path(folder) / "labels.db"
            tag = date.fromisoformat(version).strftime("v%Y.%m.%d")
            url = f"{RELEASES}/download/{tag}/labels.db.zst"
            download_archive(url, archive, manifest["archive"], progress, cancelled)
            progress("Unpacking wallet labels…")
            unpack_snapshot(archive, snapshot, database["size"], database["sha256"], cancelled)
            progress("Verifying wallet labels…")
            counts = check_snapshot(snapshot, version, cancelled, manifest["schema_version"])
            if counts != manifest["counts"]:
                raise RuntimeError("Wallet label counts do not match the release.")
            if cancelled():
                return
            if (path.stat() if path.exists() else None) != original or any(path.parent.glob("labels.db-*")):
                raise RuntimeError("The local labels database changed. Retry the update.")
            snapshot.replace(path)
    except InterruptedError:
        if not cancelled():
            raise
    except HTTPError as error:
        raise RuntimeError(f"Wallet label release unavailable (HTTP {error.code}). Retry later.") from error
    except (URLError, HTTPException, TimeoutError, ConnectionError) as error:
        raise RuntimeError("Cannot download wallet labels. Check your connection and retry.") from error
    except (sqlite3.Error, zstd.ZstdError, ValueError, EOFError) as error:
        raise RuntimeError("Cannot verify the wallet labels database.") from error
    except OSError as error:
        raise RuntimeError("Cannot install wallet labels. Check disk space and permissions.") from error
