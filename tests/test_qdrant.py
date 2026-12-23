import importlib.util
import tempfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from app.rag.qdrant_store import connect, ensure_collection, save_verified
from app.rag.vectorstore import prepare_records
from app.services.ingestion import ingest_directory


class QdrantTests(TestCase):
    def setUp(self):
        chunks = ingest_directory(Path(__file__).resolve().parents[1] / "data/sample_kb")
        encoder = Mock()
        encoder.embed.return_value = [1.0] * 768
        self.records = prepare_records(chunks, encoder)

    def test_incompatible_collection(self):
        client = Mock()
        client.get_collection.return_value.config.params.vectors = SimpleNamespace(size=384)
        with self.assertRaises(ValueError):
            ensure_collection(client, "demo")
        client.create_collection.assert_not_called()

    @patch.dict("sys.modules", {"qdrant_client.models": SimpleNamespace(PointStruct=SimpleNamespace)})
    def test_idempotent_and_missing(self):
        client = Mock()
        client.retrieve.side_effect = lambda **kw: client.upsert.call_args.kwargs["points"]
        self.assertEqual(save_verified(client, "demo", self.records), 8)
        points = client.upsert.call_args.kwargs["points"]
        self.assertEqual(len({p.id for p in points}), 8)
        self.assertEqual(points[0].payload["chunk_id"], self.records[0]["id"])
        client.retrieve.side_effect = lambda **kw: []
        with self.assertRaises(RuntimeError):
            save_verified(client, "demo", self.records)
        self.assertEqual(client.upsert.call_args.kwargs["points"], points)

    @skipUnless(importlib.util.find_spec("qdrant_client"), "Install qdrant-client for disk integration")
    def test_real_disk_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(2):
                with closing(connect(Path(folder))) as client:
                    ensure_collection(client, "demo")
                    self.assertEqual(save_verified(client, "demo", self.records), 8)
            with closing(connect(Path(folder))) as client:
                self.assertEqual(client.count(collection_name="demo", exact=True).count, 8)
