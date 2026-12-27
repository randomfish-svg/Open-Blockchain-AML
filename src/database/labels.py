import sqlite3
from contextlib import closing
from pathlib import Path

DATABASE_PATH = Path(__file__).resolve().parents[2] / "data" / "databases" / "labels.db"
SCHEMA_VERSION = 4
SUPPORTED_SCHEMAS = (3, SCHEMA_VERSION)
BATCH_SIZE = 900
V3_CATEGORY_RISK = "CASE WHEN c.name = 'darknet_market' THEN 100 END"


class LabelsUnavailableError(RuntimeError):
    """Wallet labels cannot be read from the local data set."""


def load_labels(
    chain: str, addresses: set[str], *, include_shared_evm: bool,
) -> list[tuple[str, str, str, str, str, int | None, dict[str, int | None]]]:
    wallets = sorted(addresses)
    labels = {}
    try:
        uri = DATABASE_PATH.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as database:
            # Signed v3 releases must stay byte-for-byte unchanged for future updates.
            version = database.execute("PRAGMA user_version").fetchone()[0]
            if version not in SUPPORTED_SCHEMAS:
                raise LabelsUnavailableError("Unsupported labels.db version. Update the app and wallet labels.")
            risk = V3_CATEGORY_RISK if version == 3 else "c.default_risk_score"
            for start in range(0, len(wallets), BATCH_SIZE):
                batch = wallets[start:start + BATCH_SIZE]
                placeholders = ",".join("?" for _ in batch)
                rows = database.execute(
                    f"""
                    SELECT a.address, a.chain, e.name, c.name, a.role, {risk},
                           t.name, t.default_risk_score
                    FROM addresses a
                    JOIN entities e ON e.id = a.entity_id
                    JOIN categories c ON c.id = e.category_id
                    LEFT JOIN entity_tags et ON et.entity_id = e.id
                    LEFT JOIN tags t ON t.id = et.tag_id
                    WHERE a.address IN ({placeholders}) AND a.is_active = 1
                      AND (a.chain = ? OR (? AND a.is_evm_shared = 1))
                    """,
                    (*batch, chain, include_shared_evm),
                )
                for row in rows:
                    tags = labels.setdefault(row[:6], {})
                    tag, score = row[6:]
                    if tag is not None:
                        tags[tag] = score
    except sqlite3.Error as error:
        raise LabelsUnavailableError(
            "Wallet labels unavailable. Check data/databases/labels.db or retry the label update in Desktop."
        ) from error
    return [(*label, tags) for label, tags in labels.items()]
