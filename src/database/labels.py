import sqlite3
from contextlib import closing
from pathlib import Path

DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "labels.db"
SCHEMA_VERSION = 4
SUPPORTED_SCHEMAS = (3, SCHEMA_VERSION)
BATCH_SIZE = 900
V3_CATEGORY_RISK = "CASE WHEN c.name = 'darknet_market' THEN 100 END"


def load_labels(
    chain: str, addresses: set[str], *, include_shared_evm: bool,
) -> list[tuple[str, str, str, str, str]]:
    wallets = sorted(addresses)
    labels = []
    try:
        uri = DATABASE_PATH.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as database:
            for start in range(0, len(wallets), BATCH_SIZE):
                batch = wallets[start:start + BATCH_SIZE]
                placeholders = ",".join("?" for _ in batch)
                rows = database.execute(
                    f"""
                    SELECT a.address, a.chain, e.name, c.name, a.role
                    FROM addresses a
                    JOIN entities e ON e.id = a.entity_id
                    JOIN categories c ON c.id = e.category_id
                    WHERE a.address IN ({placeholders}) AND a.is_active = 1
                      AND (a.chain = ? OR (? AND a.is_evm_shared = 1))
                    """,
                    (*batch, chain, include_shared_evm),
                )
                labels.extend(rows)
    except sqlite3.Error as error:
        raise RuntimeError("Wallet labels unavailable. Check data/databases/labels.db.") from error
    return labels
