import sqlite3
from contextlib import closing
from pathlib import Path

from .labels import DATABASE_PATH, SCHEMA_VERSION, V3_CATEGORY_RISK

DETAIL_COLUMNS = (
    "role", "is_evm_shared", "source_id", "label", "notes", "is_active",
    "confidence", "verified_at", "created_at", "updated_at",
)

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
    if version >= 5:
        required["address_details"] = {"id", *DETAIL_COLUMNS}
        required["address_entries"] = {"id", "chain", "address", "entity_id", "detail_id"}
        required["addresses"] = {"id", "chain", "address", "entity_id", *DETAIL_COLUMNS}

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


def compact_addresses(db: sqlite3.Connection) -> None:
    columns = {row[1] for row in db.execute("PRAGMA table_xinfo(addresses)")}
    if columns != {"id", "chain", "address", "entity_id", *DETAIL_COLUMNS}:
        raise RuntimeError("Unexpected address columns. Check the source database before migrating.")

    db.execute("""
        CREATE TABLE address_details (
            id INTEGER PRIMARY KEY,
            role TEXT NOT NULL CHECK(length(trim(role)) > 0),
            is_evm_shared INTEGER NOT NULL DEFAULT 0 CHECK(is_evm_shared IN (0,1)),
            source_id INTEGER NOT NULL REFERENCES sources(id),
            label TEXT,
            notes TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
            confidence INTEGER CHECK(confidence BETWEEN 0 AND 100),
            verified_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE address_entries (
            id INTEGER NOT NULL,
            chain TEXT NOT NULL CHECK(length(trim(chain)) > 0),
            address TEXT NOT NULL CHECK(length(trim(address)) > 0),
            entity_id INTEGER NOT NULL REFERENCES entities(id),
            detail_id INTEGER NOT NULL REFERENCES address_details(id),
            PRIMARY KEY (address, chain, entity_id)
        ) WITHOUT ROWID
    """)
    details = ", ".join(DETAIL_COLUMNS)
    db.execute(f"INSERT INTO address_details ({details}) SELECT DISTINCT {details} FROM addresses")
    db.execute(f"CREATE INDEX detail_lookup ON address_details ({details})")
    # IS matches two NULLs without conflating missing labels with empty strings.
    match = " AND ".join(f"a.{name} IS d.{name}" for name in DETAIL_COLUMNS)
    db.execute(f"""
        INSERT INTO address_entries (id, chain, address, entity_id, detail_id)
        SELECT a.id, a.chain, a.address, a.entity_id, d.id
        FROM addresses AS a NOT INDEXED
        JOIN address_details AS d INDEXED BY detail_lookup ON {match}
        ORDER BY a.address, a.chain, a.entity_id
    """)
    copied = db.execute("SELECT changes()").fetchone()[0]
    if copied != db.execute("SELECT count(*) FROM addresses").fetchone()[0]:
        raise RuntimeError("Address count changed during migration.")
    db.execute("DROP INDEX detail_lookup")
    db.execute("DROP TABLE addresses")
    db.execute(f"""
        CREATE VIEW addresses AS
        SELECT a.id, a.chain, a.address, a.entity_id, {details}
        FROM address_entries a JOIN address_details d ON d.id = a.detail_id
    """)


def upgrade_schema(db: sqlite3.Connection) -> bool:
    """Upgrade local labels and report whether VACUUM is needed after commit."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if not 1 <= version <= SCHEMA_VERSION:
            raise RuntimeError("Unsupported labels.db schema version.")
        check_label_tables(db, version)
        metadata = db.execute("SELECT value FROM metadata WHERE key = 'schema_version'").fetchone()
        if metadata != (str(version),):
            raise RuntimeError("Inconsistent labels.db schema version.")
        signed = db.execute("SELECT 1 FROM metadata WHERE key = 'data_version'").fetchone()
        if version == SCHEMA_VERSION:
            return not signed and db.execute("PRAGMA freelist_count").fetchone()[0] > 0
        if signed:
            raise RuntimeError("Keep signed releases unchanged. Use the desktop updater instead.")
        if version == 1:
            create_tag_tables(db)

        if version < 3:
            db.execute(f"ALTER TABLE tags ADD COLUMN {RISK_COLUMN}")
            seed = Path(__file__).with_name("seed_tags_v3.sql")
            db.execute(seed.read_text(encoding="utf-8"))

        if version < 4:
            db.execute(f"ALTER TABLE categories ADD COLUMN {RISK_COLUMN}")
            db.execute(f"UPDATE categories AS c SET default_risk_score = {V3_CATEGORY_RISK}")

        compact_addresses(db)
        db.execute("UPDATE metadata SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),))
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        check_label_tables(db, SCHEMA_VERSION)
        return True


def migrate_labels(path: Path = DATABASE_PATH) -> None:
    uri = path.resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA cache_size = -65536")
        if upgrade_schema(db):
            db.execute("PRAGMA page_size = 8192")
            db.execute("VACUUM")


if __name__ == "__main__":
    migrate_labels()
