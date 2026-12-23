"""Persistent SQLite snapshot of the fictional sample KB only."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def save_sample(path: Path, records: list[dict]) -> int:
    if not records:
        raise ValueError("Refusing to replace the sample with an empty set.")
    rows = [(r["id"], json.dumps(r["values"], allow_nan=False),
             json.dumps(r["metadata"], allow_nan=False)) for r in records]
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS sample_vectors
                      (id TEXT PRIMARY KEY, embedding TEXT NOT NULL, metadata TEXT NOT NULL)""")
        db.execute("DELETE FROM sample_vectors")
        db.executemany("INSERT INTO sample_vectors VALUES (?, ?, ?)", rows)
        if sorted(rows) != db.execute("SELECT id, embedding, metadata FROM sample_vectors ORDER BY id").fetchall():
            raise RuntimeError("Local verification failed. Rolling back.")
    return len(rows)
