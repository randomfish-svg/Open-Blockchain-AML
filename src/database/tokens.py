import sqlite3
from contextlib import closing
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "tokens.db"


def last_check() -> int | None:
    if not DATABASE_PATH.exists():
        return None
    with closing(sqlite3.connect(DATABASE_PATH.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'token_list'").fetchone():
            return None
        row = db.execute("SELECT checked_at FROM token_list").fetchone()
        return row[0] if row else None


def load_symbols(chain_id: int) -> dict[str, str]:
    if not DATABASE_PATH.exists():
        return {}
    with closing(sqlite3.connect(DATABASE_PATH.as_uri() + "?mode=ro", uri=True)) as db:
        return dict(db.execute(
            "SELECT contract, symbol FROM tokens WHERE chain_id = ?", (chain_id,)
        ))


def save_tokens(
    version: tuple[int, int, int], tokens: list[tuple[int, str, str]], checked_at: int,
) -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DATABASE_PATH)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS token_list (
                major INTEGER, minor INTEGER, patch INTEGER, checked_at INTEGER NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS tokens (
                chain_id INTEGER NOT NULL, contract TEXT NOT NULL, symbol TEXT NOT NULL,
                PRIMARY KEY (chain_id, contract)
            ) WITHOUT ROWID
        """)
        current = db.execute("SELECT major, minor, patch FROM token_list").fetchone()
        if current and version < current:
            raise ValueError("Token list version went backwards.")
        if current == version:
            installed = db.execute("SELECT chain_id, contract, symbol FROM tokens")
            if set(installed) != set(tokens):
                raise ValueError("Token list changed without a new version.")
            db.execute("UPDATE token_list SET checked_at = ?", (checked_at,))
            return
        db.execute("DELETE FROM tokens")
        db.executemany("INSERT INTO tokens VALUES (?, ?, ?)", tokens)
        db.execute("DELETE FROM token_list")
        db.execute("INSERT INTO token_list VALUES (?, ?, ?, ?)", (*version, checked_at))
