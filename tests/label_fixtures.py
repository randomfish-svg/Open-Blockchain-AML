import sqlite3


def create_legacy_labels(db: sqlite3.Connection) -> None:
    db.executescript("""
        PRAGMA foreign_keys = ON;
        PRAGMA user_version = 1;
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE);
        CREATE TABLE entities (id INTEGER PRIMARY KEY, name TEXT, category_id INTEGER);
        CREATE TABLE sources (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE addresses (
            id INTEGER PRIMARY KEY, chain TEXT, address TEXT, entity_id INTEGER, role TEXT,
            is_evm_shared INTEGER, source_id INTEGER, label TEXT, notes TEXT, is_active INTEGER,
            confidence INTEGER, verified_at TEXT, created_at TEXT, updated_at TEXT
        );
        CREATE UNIQUE INDEX addresses_lookup ON addresses(address, chain, entity_id);
        CREATE VIEW known_addresses AS
            SELECT a.id, a.address, e.name, coalesce(a.label, s.name, '') AS label
            FROM addresses a JOIN entities e ON a.entity_id = e.id JOIN sources s ON a.source_id = s.id;
        INSERT INTO metadata VALUES ('schema_version', '1');
        INSERT INTO categories VALUES (1, 'exchange');
        INSERT INTO entities VALUES (5, 'example', 1);
        INSERT INTO sources VALUES (9, 'example source');
        INSERT INTO addresses VALUES (
            12, 'eth', 'wallet', 5, 'deposit', 1, 9, NULL, '', 1, NULL, NULL, '2026-01-01', '2026-01-02'
        );
    """)
