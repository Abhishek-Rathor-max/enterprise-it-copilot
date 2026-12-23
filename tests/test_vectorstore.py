"""Offline contract tests. These do not measure Gemini quality or access Qdrant."""
import json
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from app.rag.vectorstore import GeminiEncoder, prepare_records
from app.services.ingestion import ingest_directory


class VectorTests(TestCase):
    def setUp(self):
        self.chunks = ingest_directory(Path(__file__).resolve().parents[1] / "data/sample_kb")
        self.encoder = Mock()
        self.encoder.embed.return_value = [2.0] + [0.0] * 767

    def test_preserve_text_and_heading(self):
        records = prepare_records(self.chunks, self.encoder)
        self.assertEqual(len(records), 8)
        self.assertEqual(records[0]["metadata"]["text"], self.chunks[0].text)
        self.assertEqual(self.encoder.embed.call_args_list[0].args[0], self.chunks[0].embedding_text)
        self.assertEqual(records[0]["id"], self.chunks[0].id)

        self.assertEqual(records[0]["values"][0], 1.0)
        self.assertEqual(self.encoder.embed.call_count, 8)

    @patch("app.rag.vectorstore.urlopen")
    def test_gemini_request(self, send):
        send.return_value = BytesIO(json.dumps({"embedding": {"values": [1]*768}}).encode())
        result = prepare_records(self.chunks[:1], GeminiEncoder("test-secret"))
        request = send.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/gemini-embedding-2:embedContent"))
        self.assertNotIn("test-secret", request.full_url)
        payload = json.loads(request.data)
        self.assertEqual(payload["outputDimensionality"], 768)
        self.assertIn("VPN Access | text:", payload["content"]["parts"][0]["text"])
        self.assertEqual(result[0]["metadata"]["embedding_model"], "gemini-embedding-2")

    def test_no_empty_key(self):
        with self.assertRaises(ValueError):
            GeminiEncoder("  ")

    def test_bad_vectors(self):
        for bad in ([1], [0]*768, [float("nan")]*768):
            self.encoder.embed.return_value = bad
            with self.assertRaises(ValueError):
                prepare_records(self.chunks, self.encoder)
