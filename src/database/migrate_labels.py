import sqlite3
from contextlib import closing
from pathlib import Path

from .labels import DATABASE_PATH, SCHEMA_VERSION, V3_CATEGORY_RISK

RISK_COLUMN = """
    default_risk_score INTEGER CHECK (
        default_risk_score IS NULL OR (
            typeof(default_risk_score) = 'integer' AND default_risk_score BETWEEN 0 AND 100
        )
    )
"""


def check_label_tables(db: sqlite3.Connection, version: int) -> None:
    required = {
        "metadata": {"key", "value"},
        "categories": {"id", "name"},
        "entities": {"id", "name", "category_id"},
        "sources": {"id"},
        "addresses": {"address", "chain", "entity_id", "role", "is_active", "is_evm_shared"},
    }
    if version >= 2:
        required["tags"] = {"id", "name"}
        required["entity_tags"] = {"entity_id", "tag_id", "source_id"}

    if version >= 3:
        required["tags"].add("default_risk_score")
    if version >= 4:
        required["categories"].add("default_risk_score")

    for table, columns in required.items():
        rows = db.execute("SELECT name FROM pragma_table_info(?)", (table,))
        missing = columns.difference(name for name, in rows)
        if missing:
            raise RuntimeError(f"Invalid labels.db table {table}. Missing {', '.join(sorted(missing))}.")


def create_tag_tables(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE tags (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE CHECK (
                name GLOB '[a-z]*' AND name NOT GLOB '*[^a-z0-9_]*'
                AND instr(name, '__') = 0 AND substr(name, -1) != '_'
            )
        )
    """)
    db.execute("""
        CREATE TABLE entity_tags (
            entity_id INTEGER NOT NULL REFERENCES entities(id),
            tag_id INTEGER NOT NULL REFERENCES tags(id),
            source_id INTEGER REFERENCES sources(id),
            PRIMARY KEY (entity_id, tag_id)
        ) WITHOUT ROWID
    """)
    db.execute("CREATE INDEX entity_tags_by_tag ON entity_tags(tag_id)")
    db.execute("""
        INSERT INTO categories(name) VALUES ('darknet_market') ON CONFLICT(name) DO NOTHING
    """)

    for table, other in (("tags", "categories"), ("categories", "tags")):
        for event in ("INSERT", "UPDATE"):
            db.execute(f"""
                CREATE TRIGGER {table}_check_name_on_{event.lower()}
                BEFORE {event} ON {table}
                WHEN EXISTS (
                    SELECT 1 FROM {other} WHERE trim(name) = trim(NEW.name) COLLATE NOCASE
                )
                BEGIN
                    SELECT RAISE(ABORT, 'A name cannot be both a category and a tag');
                END
            """)


def migrate_labels(path: Path = DATABASE_PATH) -> None:
    uri = path.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if not 1 <= version <= SCHEMA_VERSION:
            raise RuntimeError("Unsupported labels.db schema version.")
        check_label_tables(db, version)
        metadata = db.execute("SELECT value FROM metadata WHERE key = 'schema_version'").fetchone()
        if metadata != (str(version),):
            raise RuntimeError("Inconsistent labels.db schema version.")
        if version == SCHEMA_VERSION:
            return
        if version == 1:
            create_tag_tables(db)

        if version < 3:
            db.execute(f"ALTER TABLE tags ADD COLUMN {RISK_COLUMN}")
            seed = Path(__file__).with_name("seed_tags_v3.sql")
            db.execute(seed.read_text(encoding="utf-8"))

        db.execute(f"ALTER TABLE categories ADD COLUMN {RISK_COLUMN}")
        db.execute(f"UPDATE categories AS c SET default_risk_score = {V3_CATEGORY_RISK}")
        db.execute("UPDATE metadata SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),))
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


if __name__ == "__main__":
    migrate_labels()
