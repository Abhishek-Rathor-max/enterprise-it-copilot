import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock
from app.rag.local_store import save_sample
from app.rag.vectorstore import prepare_records
from app.services.ingestion import ingest_directory


class LocalTest(TestCase):
    def test_roundtrip_and_rollback(self):
        chunks = ingest_directory(Path(__file__).resolve().parents[1] / "data/sample_kb")
        encoder = Mock()
        encoder.embed.return_value = [1] * 768
        records = prepare_records(chunks, encoder)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.db"
            for _ in range(2):
                self.assertEqual(save_sample(path, records), 8)
            with self.assertRaises(sqlite3.IntegrityError):
                save_sample(path, records[:1] * 2)
            with closing(sqlite3.connect(path)) as db:
                rows = db.execute("SELECT id, embedding, metadata FROM sample_vectors").fetchall()
                self.assertEqual(len(rows), 8)
                self.assertEqual({i: (json.loads(v), json.loads(m)) for i,v,m in rows},
                                 {r["id"]: (r["values"], r["metadata"]) for r in records})
