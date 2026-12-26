import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "settings.db"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
KEY_PATH = CONFIG_DIR / "open-blockchain-aml" / "settings.key"


@contextmanager
def settings_database() -> Iterator[sqlite3.Connection]:
    try:
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not DATABASE_PATH.exists():
            DATABASE_PATH.touch(mode=0o600)
        with closing(sqlite3.connect(DATABASE_PATH, timeout=2)) as database, database:
            database.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    provider TEXT PRIMARY KEY NOT NULL,
                    nonce BLOB NOT NULL,
                    ciphertext BLOB NOT NULL
                )
                """
            )
            yield database
    except sqlite3.Error as error:
        raise RuntimeError("Cannot access settings.db. Check access and retry.") from error
    except OSError as error:
        raise RuntimeError("Cannot access local settings. Check your file permissions.") from error


def settings_cipher(*, create: bool = False) -> AESGCM:
    if create and not KEY_PATH.exists():
        KEY_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Publish only a complete key, without replacing one created by another process.
        with NamedTemporaryFile(dir=KEY_PATH.parent) as temp:
            temp.write(AESGCM.generate_key(bit_length=256))
            temp.flush()
            os.fsync(temp.fileno())
            try:
                os.link(temp.name, KEY_PATH)
            except FileExistsError:
                pass

    if not KEY_PATH.is_file() or KEY_PATH.is_symlink():
        raise RuntimeError("Restore settings.key or remove the saved keys and re-enter them.")
    if os.name == "posix" and KEY_PATH.stat().st_mode & 0o077:
        raise RuntimeError("Restrict settings.key permissions to your account and retry.")
    key = KEY_PATH.read_bytes()
    if len(key) != 32:
        raise RuntimeError("The settings.key file is damaged. Restore it and retry.")
    return AESGCM(key)


def configured_providers() -> set[str]:
    with settings_database() as database:
        return {row[0] for row in database.execute("SELECT provider FROM api_keys")}


def read_api_key(provider: str) -> str | None:
    with settings_database() as database:
        row = database.execute(
            "SELECT nonce, ciphertext FROM api_keys WHERE provider = ?", (provider,)
        ).fetchone()
        if row is None:
            return None
        nonce, ciphertext = row
        try:
            return settings_cipher().decrypt(nonce, ciphertext, provider.encode()).decode()
        except (InvalidTag, ValueError, TypeError) as error:
            raise RuntimeError(
                f"Cannot decrypt the {provider} key. Enter it again in Settings."
            ) from error


def write_api_key(provider: str, api_key: str) -> None:
    with settings_database() as database:
        database.execute("BEGIN IMMEDIATE")
        empty = database.execute("SELECT 1 FROM api_keys LIMIT 1").fetchone() is None
        cipher = settings_cipher(create=empty)
        nonce = os.urandom(12)
        encrypted = cipher.encrypt(nonce, api_key.encode(), provider.encode())
        database.execute(
            """
            INSERT INTO api_keys (provider, nonce, ciphertext) VALUES (?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                nonce = excluded.nonce, ciphertext = excluded.ciphertext
            """,
            (provider, nonce, encrypted),
        )


def delete_api_key(provider: str) -> None:
    with settings_database() as database:
        database.execute("DELETE FROM api_keys WHERE provider = ?", (provider,))
